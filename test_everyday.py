import json
import tempfile
import unittest
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

from agent import run_turn
from context import build_context
from everyday import ClockArgs, current_time, register_everyday
from llm import parse_message
from scenarios.demo import request_tool
from tools import calculator_registry
from tutorial import tutorial_model
from verify import check_request, checked_answer
from webapp import create_app


class EverydayTests(unittest.TestCase):
    def setUp(self):
        self.registry = calculator_registry()
        register_everyday(self.registry)

    def execute(self, name, **args):
        return self.registry.execute({"name": name, "arguments": json.dumps(args)})

    def test_clock(self):
        clock = current_time(ClockArgs())
        self.assertEqual(datetime.fromisoformat(clock["time"]).utcoffset().total_seconds(), 28800)
        self.assertEqual(self.execute("current_time", timezone="UTC")["data"]["timezone"], "UTC")
        self.assertEqual(self.execute("current_time", timezone="../x")["error"], "unknown_timezone")

    @patch("everyday.httpx.Client")
    def test_city_only_uses_current_window_clarification(self, client):
        from session import Session
        with tempfile.TemporaryDirectory() as folder:
            from contextlib import closing
            path = Path(folder) / "test.sqlite3"
            def ask(session, text, model):
                return run_turn(text, model, registry=self.registry, system_prompt="test",
                                session=session, verify=True)

            with closing(Session(path, "u", "a", "device")) as a, closing(Session(path, "u", "b", "device")) as b:
                ask(a, "今天天气怎么样", Mock(return_value={"role": "assistant", "content": "请问你想查询哪个城市的天气？"}))
                ask(b, "我叫什么名字", Mock(return_value={"role": "assistant", "content": "你没说过名字。"}))
                for session, allowed in [(b, False), (a, True)]:
                    model = Mock(side_effect=[request_tool("w", "weather", city="上海"),
                                              {"role": "assistant", "content": "收到"}])
                    with patch("everyday.weather", return_value={"city": "上海"}) as lookup:
                        registry = calculator_registry()
                        register_everyday(registry)
                        run_turn("上海", model, registry=registry, session=session, verify=True, system_prompt="test")
                        self.assertEqual(lookup.call_count, int(allowed))
                    ctx, schemas = model.call_args.args
                    self.assertEqual("weather" in [s["function"]["name"] for s in schemas], allowed)
                    self.assertEqual(json.loads(ctx[-1]["content"])["ok"], allowed)
                    self.assertEqual(any("哪个城市" in (m.get("content") or "") for m in ctx), allowed)
        client.assert_not_called()

    @patch("everyday.httpx.Client")
    def test_never_guess_city(self, client):
        fake = Mock(side_effect=[request_tool("w", "weather", city="广州"),
                                 {"role": "assistant", "content": "哪个城市？"}])
        answer = run_turn("现在天气怎么样？", fake, registry=self.registry,
                          system_prompt="test", verify=True)
        self.assertEqual(answer, "哪个城市？")
        self.assertIn("city_required", fake.call_args.args[0][-1]["content"])
        self.assertFalse(self.execute("weather", city="街道123号")["ok"])
        client.assert_not_called()

    @patch("everyday.sleep")
    @patch("everyday.httpx.Client")
    def test_weather_and_errors(self, client, wait):
        get = client.return_value.__enter__.return_value.get
        place = dict(name="广州", latitude=23, longitude=113, feature_code="PPLA")
        body = {"timezone": "Asia/Shanghai", "current": {
            "time": "2026-12-22T01:00", "temperature_2m": 9, "weather_code": 3,
            "relative_humidity_2m": 70, "wind_speed_10m": 5}}
        def response(payload):
            return httpx.Response(200, request=httpx.Request("GET", "https://example.org"), json=payload)
        get.side_effect = [response({"results": [place]}), httpx.ReadTimeout("slow"), response(body),
                           response({}), response({"results": [place, place]}),
                           httpx.ReadTimeout("offline"), httpx.ReadTimeout("offline")]
        self.assertEqual(self.execute("weather", city="广州")["data"]["sky"], "阴")
        for error in ["city_not_found", "ambiguous_city", "weather_unavailable"]:
            self.assertEqual(self.execute("weather", city="广州")["error"], error)
        self.assertEqual(get.call_count, 7)
        self.assertEqual(wait.call_count, 2)

    def test_guard_and_numeric_result(self):
        fn = request_tool("c", "calculator", op="div", a=17, b=2)["tool_calls"][0]["function"]
        self.assertEqual(check_request("17 / 0", fn), "intent_mismatch")
        self.assertIsNone(check_request("17 / 2", fn))
        self.assertEqual(checked_answer("17 / 2", "42"), "8.5")
        self.assertEqual(checked_answer("17 / 0", "42"), "除数不能为零。")
        fn = request_tool("u", "todo", action="update", id=3, status="done")["tool_calls"][0]["function"]
        self.assertEqual(check_request("完成 2", fn), "intent_mismatch")

    def test_optional_provider_field_not_forwarded(self):
        message = Mock(reasoning_content="private")
        message.model_dump.return_value = {"role": "assistant", "content": "ok"}
        result = parse_message(message)
        self.assertTrue(result["_has_reasoning"])
        self.assertNotIn("private", str(result))
        trace = []
        history = run_turn("hi", lambda *_: result, system_prompt="", registry=self.registry, trace=trace.append)
        self.assertEqual(history, "ok")
        self.assertNotIn("private", str(trace))

    def test_old_facts_survive_compression(self):
        turn = [{"role": "user", "content": "设备 A"},
                request_tool("d", "search", device_id="A"),
                {"role": "tool", "tool_call_id": "d", "content": json.dumps(
                    {"ok": True, "data": {"energy_wh": 24, "power_w": 6, "extra": "x"*2500}})},
                {"role": "assistant", "content": "已查询"}]
        context = build_context("test", [turn], [{"role": "user", "content": "续航？"}], 700)
        self.assertIn("power_w", context[1]["content"])
        self.assertNotIn("extra", context[1]["content"])


class PageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.client = create_app(Path(folder.name) / "test.db", model=tutorial_model).test_client()

    def post(self, action, text="", window="w"):
        return self.client.post("/api", json=dict(window=window, scene="device", action=action, text=text)).get_json()

    @patch("webapp.live_config", return_value=("", "fixture"))
    def test_agents_have_desktop_and_mobile_bars(self, _):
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

    @patch("webapp.live_config", return_value=("", "fixture"))
    def test_history_toggles_pair_with_desktop_navs(self, _):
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

    @patch("webapp.live_config", return_value=("private-test-secret", "test-model"))
    def test_page_and_reload(self, config):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("MiniHarness", html)
        self.assertNotIn("private-test-secret", html)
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
