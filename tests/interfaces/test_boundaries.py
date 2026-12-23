"""用模拟模型和独立浏览器验证写入权限与数据隔离。"""
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from runtime.agent import AgentError
from runtime.session import Session
from runtime.verify import check_request
from scenarios.demo import request_tool
from scenarios.tutorial import tutorial_model
from webapp import create_app


class BoundaryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.db"

    def post(self, client, action="load", text=""):
        return client.post("/api", json=dict(window="same", scene="device", action=action, text=text))

    def test_read_only_blocks_writes_even_in_a_batch(self):
        call = request_tool("list", "todo", action="list")
        for extra in [request_tool("add", "todo", action="add", content="误写"),
                      request_tool("update", "todo", action="update", id=1, status="done")]:
            call["tool_calls"].extend(extra["tool_calls"])
        model = Mock(side_effect=[call, {"role": "assistant", "content": "已查询"}])
        client = create_app(self.db, model=model).test_client()
        client.get("/")
        data = self.post(client, "send", "只查看待办列表，不要新增或修改。").json
        self.assertEqual(data["todos"], [])
        receipts = [json.loads(m["content"]) for m in model.call_args.args[0] if m["role"] == "tool"]
        self.assertTrue(receipts[0]["ok"])
        self.assertEqual([r["error"] for r in receipts[1:]], ["intent_mismatch"] * 2)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM operations").fetchone()[0], 0)

    def test_writes_require_matching_request(self):
        add = request_tool("a", "todo", action="add", content="测试")["tool_calls"][0]["function"]
        done = request_tool("d", "todo", action="update", id=2, status="done")["tool_calls"][0]["function"]
        for text in ["不要添加待办", "只查看已完成的待办", "列出待办", "你好", "如何添加待办？",
                     "不需要新增任务", "不要把 2 标记为完成", "只查，不要做任何改动",
                     "列出已添加的待办", "请别创建待办", "我不希望你添加待办", "看看昨天记录的待办"]:
            with self.subTest(text=text):
                self.assertEqual(check_request(text, add), "intent_mismatch")
                self.assertEqual(check_request(text, done), "intent_mismatch")
        for text in ["算 17 × 23 并记入待办", "查设备 A 的理论续航，再创建实测待办", "添加 读书",
                     "算一下 17 乘 23，把结果记到待办", "帮我把买牛奶加入待办"]:
            self.assertIsNone(check_request(text, add))
            self.assertEqual(check_request(text, done), "intent_mismatch")
        self.assertIsNone(check_request("请完成待办 #2", done))
        self.assertEqual(check_request("完成 2", add), "intent_mismatch")
        self.assertEqual(check_request("取消 2", done), "intent_mismatch")
        self.assertEqual(check_request("请完成待办 #3", done), "intent_mismatch")
        cancel = request_tool("c", "todo", action="update", id=2, status="cancelled")["tool_calls"][0]["function"]
        self.assertIsNone(check_request("取消 2", cancel))

    def test_sidebar_key_changes_with_cookie(self):
        client = create_app(self.db, model=tutorial_model).test_client()

        def sidebar():
            page = client.get("/").get_data(as_text=True)
            self.assertNotIn(client.get_cookie("mh_profile").value, page)
            return re.search(r'data-sidebar="([a-f0-9]+)"', page)[1]

        initial = sidebar()
        self.assertEqual(sidebar(), initial)
        client.delete_cookie("mh_profile")
        self.assertNotEqual(sidebar(), initial)

    def test_same_window_different_browsers(self):
        app = create_app(self.db, model=tutorial_model)
        a, b = app.test_client(), app.test_client()
        a.get("/")
        b.get("/")
        original = self.post(a, "send", "添加 读书").json
        self.assertEqual(len(original["todos"]), 1)
        self.assertEqual(self.post(b).json["messages"], [])
        self.assertEqual(self.post(b).json["todos"], [])
        self.post(b, "send", "完成 1")
        self.post(b, "send", "添加 跑步")
        a.get("/")
        self.assertEqual(self.post(a).json, original)
        self.assertEqual([t["content"] for t in self.post(b).json["todos"]], ["跑步"])

    def test_cannot_resume_or_stop_another_browser(self):
        model = Mock(side_effect=AgentError("模拟中断"))
        app = create_app(self.db, model=model)
        a, b = app.test_client(), app.test_client()
        a.get("/")
        b.get("/")
        self.assertEqual(self.post(a, "send", "测试中断").json["active"], "测试中断")
        self.assertIsNone(self.post(b, "resume").json["active"])
        self.assertIsNone(self.post(b, "stop").json["active"])
        self.assertEqual(self.post(a).json["active"], "测试中断")
        self.assertEqual(model.call_count, 1)

    def test_cookie_required_and_no_legacy_fallback(self):
        with closing(Session(self.db, "web", "same", "live:device")) as old:
            old.start("旧窗口")
        client = create_app(self.db, model=tutorial_model).test_client()
        self.assertEqual(self.post(client).status_code, 400)
        client.get("/")
        self.assertIsNone(self.post(client).json["active"])
        with closing(Session(self.db, "web", "same", "live:device")) as old:
            self.assertIsNotNone(old.active())
