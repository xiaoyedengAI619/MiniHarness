"""验收关键路径。临时数据库，模拟模型，工具实际执行。"""
import json
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from runtime.agent import AgentError, run_turn
from runtime.context import build_context, cost
from runtime.session import Session
from scenarios.demo import request_tool
from tools.registry import calculator_registry
from tools.todo import register_todo


def answer(text):
    return {"role": "assistant", "content": text}


def result(messages):
    return json.loads(messages[-1]["content"])["data"]


class AcceptanceTests(unittest.TestCase):
    def test_calculate_save_switch_and_follow_up(self):
        """A 算得 391 并保存，B 看不到，重新打开 A 后加 9 得 400。"""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "demo.sqlite3"

        def ask(window, question, model):
            with closing(Session(path, "user", window, "offline:test")) as session:
                registry = calculator_registry()
                register_todo(registry, session)
                return run_turn(question, model, session=session, registry=registry, system_prompt="测试")

        def save_product(messages, tools):
            last = messages[-1]
            if last["role"] == "user":
                return request_tool("mul", "calculator", op="mul", a=17, b=23)
            if last["tool_call_id"] == "mul":
                return request_tool("write", "todo", action="add", content=result(messages)["value"])
            return answer(result(messages)["content"])

        def follow_up(messages, tools):
            if messages[-1]["role"] == "user":
                self.assertEqual(messages[-2]["role"], "assistant")
                return request_tool("add", "calculator", op="add", a=int(messages[-2]["content"]), b=9)
            return answer(result(messages)["value"])

        def list_items(messages, tools):
            if messages[-1]["role"] == "user":
                return request_tool("list", "todo", action="list")
            return answer(str([t["content"] for t in result(messages)]))

        self.assertEqual(ask("A", "算 17 × 23 并记入待办", save_product), "391")
        self.assertEqual(ask("B", "待办列表", list_items), "[]")
        self.assertEqual(ask("A", "之前的结果加 9", follow_up), "400")
        self.assertEqual(ask("A", "待办列表", list_items), "['391']")

    def test_200_turns_keep_goal_recent_and_tool_result(self):
        """长历史在预算内保留最初目标、最近工具事实和最后一轮。"""
        history = [[{"role": "user", "content": f"第{i}轮记录"}, answer("已记录" * 20)]
                   for i in range(200)]
        history[0][0]["content"] = "目标是测量样机功耗"
        history[50] = [{"role": "user", "content": "算基准值"},
                       request_tool("c", "calculator", op="mul", a=17, b=23),
                       {"role": "tool", "tool_call_id": "c",
                        "content": json.dumps({"ok": True, "data": {"value": "391"}})},
                       answer("算好了")]
        current = [{"role": "user", "content": "基准值是多少？"}]
        context = build_context("测试", history, current, budget=3000)
        self.assertLessEqual(cost(context), 3000)
        self.assertEqual(context[-3:], history[-1] + current)
        self.assertIn("测量样机功耗", context[1]["content"])
        self.assertIn("391", context[1]["content"])
        self.assertFalse(any(m["role"] == "tool" for m in context))

    def test_last_step_does_not_write(self):
        """最后一步没有回传预算，待办和操作记录都不能新增。"""
        with closing(Session(":memory:", "user", "A", "offline:test")) as session:
            registry = calculator_registry()
            register_todo(registry, session)
            model = Mock(return_value=request_tool("w", "todo", action="add", content="不可写入"))
            with self.assertRaisesRegex(AgentError, "未执行"):
                run_turn("创建待办", model, registry=registry, system_prompt="测试",
                         session=session, max_steps=1)
            self.assertEqual(session.todos(), [])
            self.assertEqual(session.db.execute("SELECT COUNT(*) FROM operations").fetchone()[0], 0)
            self.assertIsNone(session.active())
