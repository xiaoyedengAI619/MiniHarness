"""使用模拟响应与临时库检查失败重放、批处理和恢复。"""
import json
from contextlib import closing
from unittest import TestCase
from unittest.mock import Mock, patch

from runtime.agent import AgentError, ModelTimeout, run_turn
from runtime.session import Session
from tests.helpers import call, request
from tools.registry import calculator_registry
from tools.todo import register_todo


BAD = '{"op":"div","a":1,"b":0}'
REORDERED = '{ "b": 0, "a": 1, "op": "div" }'
GOOD = '{"op":"mul","a":17,"b":23}'
ANSWER = {"role": "assistant", "content": "完成"}


class RetryTests(TestCase):
    def setUp(self):
        self.registry = calculator_registry()
        self.registry.execute = Mock(wraps=self.registry.execute)

    def ask(self, model, text="测试", **options):
        return run_turn(text, model, registry=self.registry, system_prompt="test", **options)

    def test_repeated_error_keeps_new_call_id_and_valid_sibling(self):
        model = Mock(side_effect=[request(call(BAD, call_id="a")),
                                  request(call(REORDERED, call_id="b"), call(GOOD, call_id="c")),
                                  ANSWER])
        self.assertEqual(self.ask(model), "完成")
        self.assertEqual(self.registry.execute.call_count, 2)
        replies = [m for m in model.call_args.args[0] if m["role"] == "tool"]
        self.assertEqual([m["tool_call_id"] for m in replies], ["a", "b", "c"])
        first, second, third = [json.loads(m["content"]) for m in replies]
        self.assertEqual(first["error"], second["error"])
        self.assertTrue(second["reused"])
        self.assertEqual(third["data"]["value"], "391")

    def test_all_repeated_stops_after_saving_every_receipt(self):
        model = Mock(side_effect=[request(call(BAD), call("{}", call_id="b")),
                                  request(call("{}", call_id="c"), call(BAD, call_id="d")),
                                  ANSWER])
        with closing(Session(":memory:", "u", "w", "test")) as session:
            with self.assertRaisesRegex(AgentError, "重复"):
                self.ask(model, session=session)
            row = session.db.execute("SELECT state,messages FROM turns").fetchone()
            self.assertEqual(row["state"], "stopped")
            self.assertEqual([m["tool_call_id"] for m in json.loads(row["messages"])
                              if m["role"] == "tool"], ["c1", "b", "c", "d"])
            self.assertEqual(model.call_count, 2)
            self.assertEqual(self.registry.execute.call_count, 2)

    def test_same_batch_corrections_and_new_turn(self):
        invalid = '{"op":"mul","a":"17","b":23}'
        model = Mock(side_effect=[request(call(invalid), call(invalid, call_id="b"),
                                          call(GOOD, call_id="c")), ANSWER])
        self.ask(model)
        self.assertEqual(self.registry.execute.call_count, 2)
        self.assertEqual(json.loads(model.call_args.args[0][-1]["content"])["data"]["value"], "391")
        self.ask(Mock(side_effect=[request(call(invalid)), ANSWER]))
        self.assertEqual(self.registry.execute.call_count, 3)

    def test_transient_failure_does_not_poison_next_call(self):
        self.registry.execute.side_effect = [{"ok": False, "error": "weather_unavailable"},
                                             {"ok": True, "data": {"city": "广州"}}]
        model = Mock(side_effect=[request(call("{}", "weather")), request(call("{}", "weather", "b")), ANSWER])
        self.assertEqual(self.ask(model), "完成")
        self.assertEqual(self.registry.execute.call_count, 2)

    def test_resume_mid_batch_keeps_failure_and_executes_remaining_work(self):
        with closing(Session(":memory:", "u", "w", "test")) as session:
            batch = request(call(BAD), call(REORDERED, call_id="b"), call(GOOD, call_id="c"))
            turn = session.start("测试")
            messages = json.loads(turn["messages"]) + [batch, {
                "role": "tool", "tool_call_id": "c1",
                "content": json.dumps({"ok": False, "error": "division_by_zero"})}]
            session.save(turn["id"], messages, 1)
            self.ask(Mock(return_value=ANSWER), text=None, session=session)
            self.registry.execute.assert_called_once()
            self.assertEqual(self.registry.execute.call_args.kwargs["call"], "c")

    def test_timeout_after_write_never_repeats_write(self):
        with closing(Session(":memory:", "u", "w", "test")) as session, patch("runtime.agent.sleep"):
            register_todo(self.registry, session)
            add = request(call('{"action":"add","content":"学习"}', "todo"))
            model = Mock(side_effect=[add, ModelTimeout("timeout"), ANSWER])
            self.assertEqual(self.ask(model, session=session, max_steps=3), "完成")
            self.assertEqual(len(session.todos()), 1)
            self.registry.execute.assert_called_once()
            self.assertEqual(session.db.execute("SELECT steps FROM turns").fetchone()[0], 3)

    def test_timeout_retry_is_bounded_by_steps(self):
        with patch("runtime.agent.sleep"):
            for limit, expected in [(1, 1), (8, 2)]:
                model = Mock(side_effect=ModelTimeout("timeout"))
                with self.assertRaises(ModelTimeout):
                    self.ask(model, max_steps=limit)
                self.assertEqual(model.call_count, expected)

    def test_reused_receipts_still_consume_budget(self):
        model = Mock(side_effect=[request(call(BAD), call(BAD, call_id="b")),
                                  request(call(GOOD, call_id="c")), ANSWER])
        with self.assertRaisesRegex(AgentError, "工具调用预算不足"):
            self.ask(model, max_tools=2)
        self.registry.execute.assert_called_once()

    def test_alternating_errors_stop_even_after_resume(self):
        with closing(Session(":memory:", "u", "w", "test")) as session:
            model = Mock(side_effect=[request(call(BAD)), request(call("{}", call_id="b")),
                                      request(call(BAD, call_id="c"))])
            save = session.save

            def interrupt(turn, messages, steps, state="active"):
                save(turn, messages, steps, state)
                if messages[-1].get("tool_call_id") == "c":
                    raise InterruptedError

            with patch.object(session, "save", side_effect=interrupt), self.assertRaises(InterruptedError):
                self.ask(model, session=session)
            with self.assertRaisesRegex(AgentError, "重复"):
                self.ask(model, text=None, session=session)
            self.assertEqual(model.call_count, 3)
            self.assertEqual(self.registry.execute.call_count, 2)
            self.assertIsNone(session.active())
