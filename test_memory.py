"""跨窗口资料的边界。全程使用临时库和模拟模型。"""
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from agent import run_turn
from context import build_context, cost
from main import memory_command
from session import Session
from tools import calculator_registry
from webapp import create_app


class MemoryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.sqlite3"

    def test_explicit_only_and_separate_scopes(self):
        model = Mock(return_value={"role": "assistant", "content": "你好"})
        with closing(Session(self.db, "a", "1", "live:shop")) as a:
            run_turn("我叫匿名测试", model, registry=calculator_registry(), system_prompt="", session=a)
            self.assertEqual(a.profile(), {})
            memory_command(a, "/memory 昵称 星星")
            memory_command(a, "/memory 风格 分步骤")
            self.assertNotIn("星星", str(a.history()))
        for user, mode in [("b", "live:shop"), ("a", "offline:shop")]:
            with closing(Session(self.db, user, "1", mode)) as other:
                self.assertEqual(other.profile(), {})
        with closing(Session(self.db, "a", "2", "live:device")) as b:
            self.assertEqual(b.history(), [])
            self.assertEqual(b.todos(), [])
            self.assertEqual(b.profile(), {"nickname": "星星", "style": "分步骤"})
            memory_command(b, "/forget 昵称")
            self.assertEqual(b.profile(), {"style": "分步骤"})
            memory_command(b, "/forget 风格")
            self.assertEqual(b.profile(), {})

    def test_budget_and_validation(self):
        current = [{"role": "user", "content": "你好"}]
        history = [[{"role": "user", "content": "旧" * 800},
                    {"role": "assistant", "content": "收到"}]]
        ctx = build_context("test", history, current, 600, profile={"nickname": "小灯"})
        self.assertLessEqual(cost(ctx), 600)
        self.assertIn("小灯", ctx[1]["content"])
        self.assertEqual(ctx[-1], current[0])
        with closing(Session(self.db, "u", "1", "live:shop")) as session:
            session.set_profile("小灯")
            for args in [("小灯", "未知"), ("x"*25, ""), ("a\nb", "")]:
                with self.assertRaises(ValueError):
                    session.set_profile(*args)
            self.assertEqual(session.profile(), {"nickname": "小灯"})

    @patch("webapp.live_config", return_value=("fixture", "test-model"))
    def test_browser_memory_and_deletion(self, _config):
        model = Mock(return_value={"role": "assistant", "content": "收到"})
        app = create_app(self.db, model=model)
        web, other = app.test_client(), app.test_client()
        web.get("/")
        other.get("/")

        def save(name, style):
            return web.post("/api/memory", json=dict(action="save", nickname=name, style=style))

        def ask(window, question):
            reply = web.post("/api", json=dict(action="send", scene="device", window=window, text=question))
            self.assertEqual(reply.status_code, 200)
            return json.dumps(model.call_args.args[0], ensure_ascii=False)

        ask("one", "不要跨窗口的对话内容")
        self.assertEqual(save("样例昵称", "详细").status_code, 200)
        self.assertEqual(web.post("/api/memory", json={"action":"load"}).json["profile"]["nickname"], "样例昵称")
        self.assertEqual(other.post("/api/memory", json={"action":"load"}).json["profile"], {})
        self.assertEqual(web.post("/api/memory", json={"action":"save", "city":"上海"}).status_code, 400)
        ctx = ask("two", "怎么称呼我")
        self.assertIn("样例昵称", ctx)
        self.assertNotIn("不要跨窗口的对话内容", ctx)
        save("新昵称", "简洁")
        ctx = ask("two", "再说一次")
        self.assertNotIn("样例昵称", ctx)
        self.assertIn("新昵称", ctx)
        self.assertEqual(save("", "").json["profile"], {})
        self.assertNotIn("新昵称", ask("two", "清空后"))
        self.assertEqual(model.call_count, 4)
