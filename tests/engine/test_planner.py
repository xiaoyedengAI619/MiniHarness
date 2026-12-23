"""计划模式用固定模型回复，工具和 SQLite 真实运行。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from runtime.agent import AgentError
from runtime.planner import run_request
from runtime.session import Session
from scenarios.demo import request_tool
from tools.registry import calculator_registry
from tools.todo import register_todo
from webapp import create_app


def answer(text):
    return {"role": "assistant", "content": text}


def split(*tasks, failed=False):
    data = {"tasks": tasks}
    if failed:
        data["status"] = "task_too_complex"
    return answer(json.dumps(data, ensure_ascii=False))


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "plan.db"
        self.open()

    def open(self):
        self.session = Session(self.path, "u", "w", "live:device")
        self.addCleanup(self.session.close)
        self.registry = calculator_registry()
        register_todo(self.registry, self.session)

    def run_plan(self, model, text="/plan 算乘积，再加9", **kwargs):
        return run_request(text, model, registry=self.registry, session=self.session,
                           system_prompt="测试", verify=True, **kwargs)

    def test_split_only_failed_step_and_pass_prior_result(self):
        model = Mock(side_effect=[
            split("乘法", "后续计算"), request_tool("a", "calculator", op="mul", a=17, b=23),
            answer("391"), split("加法", "解释", failed=True),
            request_tool("a", "calculator", op="add", a=391, b=9), answer("400"), answer("解释完成")])
        result = self.run_plan(model)
        self.assertEqual(model.call_args_list[0].args[1], [])
        self.assertIn("391", str(model.call_args_list[4].args[0]))
        self.assertIn("400", result)
        self.assertEqual(result.count("391"), 1)
        self.assertEqual(model.call_count, 7)
        self.assertEqual(len(self.session.history()), 1)
        self.assertIsNone(self.session.active())

    def test_plan_cannot_authorize_writes(self):
        model = Mock(side_effect=[split("添加 误写", "查询"),
                                  request_tool("a", "todo", action="add", content="误写")])
        result = self.run_plan(model, "/plan 只查待办和时间")
        self.assertIn("intent_mismatch", result)
        self.assertEqual(self.session.todos(), [])
        self.assertEqual(model.call_count, 2)

    def test_plan_cannot_expand_write_permission(self):
        model = Mock(side_effect=[split("读书", "其他"),
                                  request_tool("a", "todo", action="add", content="读书"), answer("已记录"),
                                  request_tool("a", "todo", action="add", content="其他")])
        self.assertIn("intent_mismatch", self.run_plan(model, "/plan 添加 读书"))
        self.assertEqual([t["content"] for t in self.session.todos()], ["读书"])

    def test_explicit_writes_can_share_provider_call_id(self):
        model = Mock(side_effect=[split("第一项", "第二项"),
                                  request_tool("a", "todo", action="add", content="读书"), answer("已记录"),
                                  request_tool("a", "todo", action="add", content="跑步"), answer("已记录")])
        self.run_plan(model, "/plan 添加 读书；添加 跑步")
        self.assertEqual([t["content"] for t in self.session.todos()], ["读书", "跑步"])

    def test_transient_error_preserves_completed_steps(self):
        model = Mock(side_effect=[split("写入", "查询"),
                                  request_tool("a", "todo", action="add", content="读书"), answer("已记录"),
                                  request_tool("b", "search", device_id="A")])
        original = self.registry.execute

        def flaky(fn, **kwargs):
            if fn["name"] == "search":
                return {"ok": False, "error": "weather_unavailable"}
            return original(fn, **kwargs)

        with patch.object(self.registry, "execute", side_effect=flaky), self.assertRaises(AgentError):
            self.run_plan(model, "/plan 添加 读书；查询设备 A")
        self.assertIsNotNone(self.session.active())
        self.session.close()
        self.open()
        resume = Mock(side_effect=[request_tool("c", "calculator", op="add", a=2, b=3), answer("5")])
        self.assertIn("已记录", self.run_plan(resume, None))
        self.assertEqual(len(self.session.todos()), 1)

    def test_no_split_after_tool_error_or_success(self):
        for divisor in (0, 1):
            model = Mock(side_effect=[split("第一项", "第二项"),
                                      request_tool("a", "calculator", op="div", a=2, b=divisor),
                                      split("细分甲", "细分乙", failed=True)])
            self.assertIn("未完成", self.run_plan(model))
            self.assertEqual(model.call_count, 3)

    def test_cannot_recreate_completed_step(self):
        model = Mock(side_effect=[split("甲", "乙"), answer("第一步结果"), split("甲", "丙", failed=True)])
        self.assertIn("重复", self.run_plan(model))

    def test_clarification_ends_without_replanning(self):
        model = Mock(side_effect=[split("天气", "比较"), request_tool("w", "weather", city="南京")])
        self.assertIn("补充", self.run_plan(model, "/plan 查天气再比较"))
        self.assertIsNone(self.session.active())

    def test_crash_after_commit_reuses_receipt_and_skips_finished_task(self):
        add = request_tool("same", "todo", action="add", content="读书")
        model = Mock(side_effect=[split("准备", "写入"), answer("已准备"), add])
        save = self.session.save

        def crash(*args, **kwargs):
            if self.session.todos():
                raise InterruptedError
            save(*args, **kwargs)

        with patch.object(self.session, "save", side_effect=crash), self.assertRaises(InterruptedError):
            self.run_plan(model, "/plan 添加 读书")
        self.session.close()
        self.open()
        resume = Mock(return_value=answer("已添加"))
        with patch.object(self.session, "_mutate", side_effect=AssertionError("重复写入")):
            result = self.run_plan(resume, None)
        self.assertEqual(resume.call_count, 1)
        self.assertEqual(len(self.session.todos()), 1)
        self.assertIn("已准备", result)

    def test_global_steps_survive_resume(self):
        model = Mock(side_effect=[split("一步", "二步"), AgentError("断网")])
        with self.assertRaisesRegex(AgentError, "断网"):
            self.run_plan(model, max_total_steps=2)
        result = self.run_plan(model, None)
        self.assertIn("预算", result)
        self.assertEqual(model.call_count, 2)

    def test_five_steps_get_separate_per_task_budgets(self):
        replies = [split("第一", "第二", "第三", "第四", "第五")]
        for i in range(5):
            replies.extend([request_tool("x", "calculator", op="add", a=i, b=1), answer(str(i + 1))])
        model = Mock(side_effect=replies)
        result = self.run_plan(model, max_steps=2, max_tools=1)
        self.assertIn("第五：5", result)
        self.assertEqual(model.call_count, 11)
        self.assertEqual(self.session.db.execute("SELECT steps FROM turns").fetchone()[0], 11)

    def test_failed_arguments_can_be_corrected(self):
        model = Mock(side_effect=[split("除法", "收尾"),
                                  request_tool("c", "calculator", op="div", a=4, b=0),
                                  request_tool("d", "calculator", op="div", a=4, b=2),
                                  answer("2"), answer("完成")])
        result = self.run_plan(model, "/plan 算4除以2并总结")
        self.assertIn("除法：2", result)

    def test_mixed_batch_requires_correction_before_completion(self):
        batch = request_tool("bad", "calculator", op="div", a=4, b=0)
        batch["tool_calls"].extend(request_tool("ok", "calculator", op="add", a=2, b=3)["tool_calls"])
        goal = "/plan 分别计算4除以2和2加3，再汇总"
        incomplete = Mock(side_effect=[split("计算", "汇总"), batch, answer("5")])
        self.assertIn("工具错误尚未纠正", self.run_plan(incomplete, goal))
        corrected = Mock(side_effect=[split("计算", "汇总"), batch,
                                      request_tool("fixed", "calculator", op="div", a=4, b=2),
                                      answer("2 和 5"), answer("完成")])
        with patch.object(self.registry, "execute", wraps=self.registry.execute) as execute:
            self.assertIn("汇总：完成", self.run_plan(corrected, goal))
            self.assertEqual(execute.call_count, 3)

    def test_global_tool_limit_applies_across_tasks(self):
        model = Mock(side_effect=[split("一", "二"), request_tool("a", "calculator", op="mul", a=17, b=23),
                                  answer("391"), request_tool("a", "calculator", op="add", a=391, b=9)])
        with patch.object(self.registry, "execute", wraps=self.registry.execute) as execute:
            result = self.run_plan(model, max_total_tools=1)
            self.assertEqual(execute.call_count, 1)
        self.assertIn("391", result)
        self.assertIn("预算", result)

    def test_invalid_or_oversized_plan_never_executes(self):
        for reply in [answer("不是计划"), split("A", "A"), split(*map(str, range(21))),
                      request_tool("bad", "todo", action="add", content="误写")]:
            model = Mock(return_value=reply)
            self.assertIn("未完成", self.run_plan(model))
            self.assertEqual(model.call_count, 1)
            self.assertEqual(self.session.todos(), [])

    def test_nested_split_stops_at_max_depth(self):
        model = Mock(side_effect=[split("一", "二"), split("三", "四", failed=True),
                                  split("五", "六", failed=True), split("七", "八", failed=True)])
        self.assertIn("深度", self.run_plan(model))
        self.assertEqual(model.call_count, 4)

    def test_web_and_normal_turn(self):
        model = Mock(side_effect=[answer("普通回复"), split("前半", "后半"),
                                  request_tool("a", "calculator", op="add", a=1, b=1), answer("甲"), answer("乙")])
        client = create_app(self.path, model=model).test_client()
        client.get("/")
        for text in ["你好", "/plan 先回答甲再回答乙"]:
            data = client.post("/api", json=dict(window="one", scene="device", action="send", text=text)).json
        self.assertEqual(model.call_count, 5)
        self.assertEqual(data["messages"][0]["answer"], "普通回复")
        self.assertIn("乙", data["messages"][1]["answer"])
        self.assertEqual(data["messages"][1]["steps"], [{"name": "calculator", "ok": True}])
