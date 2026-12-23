"""检查同一对话的延续性、跨对话隔离和旧库兼容性。"""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from context import build_context, cost
from session import Session, encode
from webapp import create_app


class MemoryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.sqlite3"
        self.model = Mock(return_value={"role": "assistant", "content": "收到"})
        config = patch("webapp.live_config", return_value=("fixture", "test-model"))
        config.start()
        self.addCleanup(config.stop)
        self.web = create_app(self.db, model=self.model).test_client()
        self.page = self.web.get("/").get_data(as_text=True)

    def ask(self, text, window="one", scene="shop"):
        reply = self.web.post("/api", json=dict(action="send", scene=scene, window=window, text=text))
        self.assertEqual(reply.status_code, 200)
        self.assertIsNone(reply.json["error"])
        return [m["content"] for m in self.model.call_args.args[0]]

    def test_only_same_conversation_recalls_name_after_restart(self):
        intro = "我叫小夜灯"
        self.ask(intro)
        owner = self.web.get_cookie("mh_profile").value
        self.web = create_app(self.db, model=self.model).test_client()
        self.web.set_cookie("mh_profile", owner)
        question = "我叫什么名字？"
        self.assertIn(intro, self.ask(question))
        self.assertNotIn(intro, self.ask(question, window="two"))
        self.assertNotIn(intro, self.ask(question, scene="device"))
        self.assertIn(intro, self.ask(question))

    def test_old_profile_is_ignored_and_preserved(self):
        owner = encode(["web", "live", self.web.get_cookie("mh_profile").value])
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE profiles(owner TEXT PRIMARY KEY, nickname TEXT, style TEXT)")
            db.execute("INSERT INTO profiles VALUES(?, '旧昵称测试', '简洁')", (owner,))
            db.commit()
            self.assertNotIn("旧昵称测试", str(self.ask("我叫什么名字？")))
            self.assertEqual(db.execute("SELECT nickname FROM profiles").fetchone()[0], "旧昵称测试")

    def test_no_shared_profile_ui_api_or_new_table(self):
        self.assertNotIn("memoryButton", self.page)
        self.assertNotIn("跨对话记忆", self.page)
        for data in [dict(action="load"), dict(action="save", nickname="测试", style="")]:
            self.assertEqual(self.web.post("/api/memory", json=data).status_code, 404)
        with closing(Session(self.db, "u", "a", "live:shop")) as session:
            self.assertIsNone(session.db.execute("SELECT 1 FROM sqlite_master WHERE name='profiles'").fetchone())

    def test_budget_keeps_current_request(self):
        current = [{"role": "user", "content": "你好"}]
        history = [[{"role": "user", "content": "旧" * 800},
                    {"role": "assistant", "content": "收到"}]]
        ctx = build_context("test", history, current, 600)
        self.assertLessEqual(cost(ctx), 600)
        self.assertEqual(ctx[-1], current[0])
