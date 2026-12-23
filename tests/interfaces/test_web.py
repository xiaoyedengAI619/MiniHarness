import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from scenarios.tutorial import tutorial_model
from webapp import create_app


class PageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.client = create_app(Path(folder.name) / "test.db", model=tutorial_model).test_client()

    def post(self, action, text="", window="w"):
        return self.client.post("/api", json=dict(window=window, scene="device", action=action, text=text)).get_json()

    def test_template_and_static_assets(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        for name in ("style.css", "model_settings.css", "chat.js", "model_settings.js"):
            path = "/static/" + name
            with self.subTest(path=path), self.client.get(path) as response:
                self.assertIn(path, page.get_data(as_text=True))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.data)

    def test_agents_have_desktop_and_mobile_bars(self):
        parser = _AgentButtons()
        parser.feed(self.client.get("/").get_data(as_text=True))
        labels = {"device": "设备助手", "shop": "电商助手", "support": "客服助手"}
        for bar in ("agents", "mobileAgents"):
            with self.subTest(bar=bar):
                buttons = parser.bars[bar]
                self.assertEqual(len(buttons), 3)
                self.assertEqual({attrs["value"] for attrs, _ in buttons}, set(labels))
                self.assertEqual(sum(attrs["aria-pressed"] == "true" for attrs, _ in buttons), 1)
                for attrs, text in buttons:
                    self.assertIn(labels[attrs["value"]], "".join(text))

    def test_history_toggles_pair_with_desktop_navs(self):
        parser = _AgentButtons()
        parser.feed(self.client.get("/").get_data(as_text=True))
        controls = {f"history-{role}" for role in ("device", "shop", "support")}
        toggles = parser.toggles["agents"]
        self.assertEqual(len(toggles), 3)
        self.assertEqual({attrs.get("aria-controls") for attrs in toggles}, controls)
        self.assertTrue(all(attrs.get("aria-expanded") == "false" for attrs in toggles))
        self.assertEqual(len(parser.navs["agents"]), 3)
        self.assertEqual(set(parser.navs["agents"]), controls)
        self.assertEqual(parser.toggles["mobileAgents"], [])
        self.assertEqual(parser.navs["mobileAgents"], [])
        self.assertNotIn("history", parser.ids)
        self.assertTrue(all(parser.ids.count(control) == 1 for control in controls))

    def test_page_and_reload(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("MiniHarness", html)
        self.assertIn("本地模拟模型", html)
        data = self.post("send", "添加 读书")
        self.assertEqual(data["messages"][0]["steps"], [{"name": "todo", "ok": True}])
        self.assertEqual(data["todos"][0]["content"], "读书")
        self.assertEqual(self.post("load"), data)
        self.assertEqual(self.post("load", window="b")["messages"], [])
        self.assertEqual(self.post("load", window="b")["todos"], [])
        self.assertIn("没有", self.post("resume")["error"])

    def test_refuse_invalid_posts(self):
        self.assertEqual(self.client.post("/api", json={}, headers={"Origin": "https://other.test"}).status_code, 403)
        self.assertEqual(self.client.post("/api", data="hi").status_code, 415)
        self.assertEqual(self.client.post("/api", json={"window": "../"}).status_code, 400)


class _AgentButtons(HTMLParser):
    """只收集两个助手栏里的按钮和可见文字。"""
    def __init__(self):
        super().__init__()
        self.bars = {"agents": [], "mobileAgents": []}
        self.toggles = {"agents": [], "mobileAgents": []}
        self.navs = {"agents": [], "mobileAgents": []}
        self.ids = []
        self.bar = self.bar_name = self.text = None
        self.div_depth = self.bar_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "div":
            self.div_depth += 1
            if attrs.get("id") in self.bars:
                self.bar_name = attrs["id"]
                self.bar = self.bars[self.bar_name]
                self.bar_depth = self.div_depth
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "button" and self.bar is not None:
            classes = attrs.get("class", "").split()
            if "agent" in classes:
                self.text = []
                self.bar.append((attrs, self.text))
            if "history-toggle" in classes:
                self.toggles[self.bar_name].append(attrs)
        if tag == "nav" and self.bar is not None:
            self.navs[self.bar_name].append(attrs.get("id"))

    def handle_data(self, data):
        if self.text is not None:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "button":
            self.text = None
        elif tag == "div":
            if self.bar is not None and self.div_depth == self.bar_depth:
                self.bar = self.bar_name = None
            self.div_depth = max(0, self.div_depth - 1)
