import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from runtime.agent import AgentError, run_turn
from runtime.context import build_context, cost
from runtime.session import Session
from scenarios.demo import request_tool
from scenarios.tutorial import tutorial_model, scenario_tutorial
from tools.registry import calculator_registry
from tools.todo import register_todo


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demo.sqlite3"
        self.open()

    def open(self, user="a", window="one", scene="shop"):
        self.s = Session(self.path, user, window, scene)
        self.addCleanup(self.s.close)
        self.registry = calculator_registry()
        register_todo(self.registry, self.s)

    def ask(self, text, model=tutorial_model, **options):
        return run_turn(text, model, registry=self.registry, session=self.s,
                        system_prompt="test", **options)

    def test_isolation_and_restart(self):
        self.ask("添加 学习 Python")
        self.s.close()
        for args in [("a", "two"), ("b", "one"), ("a", "one", "device")]:
            self.open(*args)
            self.assertEqual(self.s.history(), [])
            self.assertEqual(self.ask("列表"), "暂无待办")
            self.assertIn("not_found_or_closed", self.ask("完成 1"))
        self.open()
        self.assertEqual(self.ask("刚才说了什么"), "添加 学习 Python")
        self.assertIn("done", self.ask("完成 1"))
        self.assertIn("done", self.ask("列表"))
        self.assertIn("not_found_or_closed", self.ask("取消 1"))

    def test_combined_scenarios(self):
        from scenarios import device, shop
        for name, scenario in [("device", device), ("shop", shop)]:
            self.open(scene=name)
            self.registry = scenario.build_registry()
            register_todo(self.registry, self.s)
            model = scenario_tutorial(name)
            if name == "device":
                self.assertIn("缺少平均功耗", self.ask("估算 B 并记待办", model))
                self.assertEqual(self.s.todos(), [])
                self.assertIn("4 小时", self.ask("估算 A 并记待办", model))
            else:
                self.assertIn("已发货", self.ask("未发货就记待办 654321", model))
                self.assertIn("NOT_FOUND", self.ask("未发货就记待办 000000", model))
                self.assertEqual(self.s.todos(), [])
                self.assertIn("催发货", self.ask("未发货就记待办 123456", model))
            self.assertEqual(len(self.s.todos()), 1)

    def test_replay_conflict_and_new_intent(self):
        args = dict(action="add", content="x")
        turn = self.s.start("记录")["id"]
        first = self.s.write(turn, "c1", args)
        self.assertEqual(first, self.s.write(turn, "c1", args))
        conflict = self.s.write(turn, "c1", dict(args, content="y"))
        self.assertEqual(conflict["error"], "operation_conflict")
        duplicate = self.s.write(turn, "c2", args)
        self.assertEqual(duplicate["error"], "possible_duplicate")
        self.assertEqual(duplicate["operation_id"], first["operation_id"])
        self.assertEqual(len(self.s.todos()), 1)
        self.s.save(turn, [], 1, "stopped")
        self.ask("添加 x")
        self.assertEqual(len(self.s.todos()), 2)

    def test_crash_after_commit_before_checkpoint(self):
        save = self.s.save

        def interrupt(turn, messages, steps, state="active"):
            if messages[-1]["role"] == "tool":
                raise InterruptedError("模拟回执丢失")
            save(turn, messages, steps, state)

        with patch.object(self.s, "save", side_effect=interrupt):
            with self.assertRaises(InterruptedError):
                self.ask("添加 测试设备")
        self.assertEqual(len(self.s.todos()), 1)
        self.s.close()
        self.open()
        with self.assertRaises(AgentError):
            self.ask("添加 测试设备")
        with patch.object(self.s, "_mutate", side_effect=AssertionError("重复写入")):
            self.assertIn("测试设备", self.ask(None))
        self.assertEqual(len(self.s.todos()), 1)
        self.assertIsNone(self.s.active())

    def test_receipt_failure_rolls_back_and_reuses_id(self):
        self.s.db.execute("""CREATE TRIGGER fail_receipt BEFORE UPDATE OF result ON operations
                             BEGIN SELECT RAISE(ABORT,'fail'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.ask("添加 检查设备")
        self.assertEqual(self.s.todos(), [])
        op = self.s.db.execute("SELECT id,result FROM operations").fetchone()
        self.assertIsNone(op["result"])
        self.s.db.execute("DROP TRIGGER fail_receipt")
        self.ask(None)
        receipt = json.loads(self.s.history()[0][-2]["content"])
        self.assertEqual(op["id"], receipt["operation_id"])

    def test_readback_rejects_wrong_data(self):
        self.s.db.execute("""CREATE TRIGGER corrupt AFTER INSERT ON todos
                             BEGIN UPDATE todos SET content='wrong' WHERE id=new.id; END""")
        with self.assertRaisesRegex(ValueError, "回读"):
            self.ask("添加 原始内容")
        self.assertEqual(self.s.todos(), [])

    def test_busy_retry_limit(self):
        turn = self.s.start("添加")["id"]
        self.s.db.execute("PRAGMA busy_timeout=1")
        other = sqlite3.connect(self.path)
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")
        with patch("runtime.session.time.sleep") as wait:
            with self.assertRaises(sqlite3.OperationalError):
                self.s.write(turn, "t", dict(action="add", content="x"))
            self.assertEqual(wait.call_count, 2)
        other.rollback()
        self.assertEqual(self.s.todos(), [])

    def test_bad_fields_rejected(self):
        for args in [dict(action="add", content="   "), dict(action="list", user="b"),
                     dict(action="update", id=True, status="done"),
                     dict(action="add", content="x", operation_id="forged"),
                     dict(action="update", id=1, status=None)]:
            result = self.registry.execute({"name": "todo", "arguments": json.dumps(args)})
            self.assertEqual(result["error"], "invalid_arguments")

    def test_resume_partial_batch(self):
        first = request_tool("a", "todo", action="add", content="test")
        first["tool_calls"] += request_tool("b", "todo", action="list")["tool_calls"]
        original = self.registry.execute

        def crash(fn, **kw):
            if kw["call"] == "b":
                raise InterruptedError
            return original(fn, **kw)

        with patch.object(self.registry, "execute", side_effect=crash):
            with self.assertRaises(InterruptedError):
                self.ask("两个请求", Mock(return_value=first))
        self.assertIn("test", self.ask(None))
        replies = [m["tool_call_id"] for m in self.s.history()[0] if m["role"] == "tool"]
        self.assertEqual(replies, ["a", "b"])

    def test_compression_preserves_recent_tool_pair_and_full_history(self):
        self.ask("旧" * 1500)
        self.ask("添加 设备 A")
        before = self.s.history()
        current = [{"role": "user", "content": "继续"}]
        ctx = build_context("test", before, current, 1100)
        self.assertLessEqual(cost(ctx), 1100)
        self.assertIn("历史问答摘录", ctx[1]["content"])
        self.assertEqual(ctx[2:], before[-1] + current)
        self.assertEqual(before, self.s.history())
        with self.assertRaises(ValueError):
            build_context("test", before, current, 1)

    def test_budget_and_timeout_survive_resume(self):
        model = Mock(side_effect=AgentError("timeout"))
        with self.assertRaisesRegex(AgentError, "timeout"):
            self.ask("添加 x", model, max_steps=1)
        with self.assertRaisesRegex(AgentError, "上限"):
            self.ask(None, model, max_steps=1)
        model.assert_called_once()
        self.assertEqual(self.s.todos(), [])
