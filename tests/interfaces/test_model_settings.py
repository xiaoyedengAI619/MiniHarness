"""用模拟的 DeepSeek 模型列表测试首次连接、切换和本地演示。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from runtime.agent import AgentError
from runtime.llm import list_models
from webapp import create_app


class ModelSettingsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "demo.db"
        self.local = self.enterContext(patch("webapp.live_config", return_value=(None, "default")))
        self.fetch = self.enterContext(patch("httpx.get", return_value=httpx.Response(
            200, json={"data": [{"id": "model-a"}, {"id": "model-b"}]})))
        self.app = create_app(self.db, direct=True)
        self.client = self.app.test_client()
        self.client.get("/")

    def settings(self, action, **args):
        return self.client.post("/api/model", json=dict(action=action, **args))

    def test_key_verified_only_with_fixed_model_endpoint(self):
        result = self.settings("verify", key="fixture-key")
        self.assertEqual(result.json, {"models": ["model-a", "model-b"]})
        self.fetch.assert_called_once_with("https://api.deepseek.com/models",
                                           headers={"Authorization": "Bearer fixture-key"},
                                           timeout=10, trust_env=False, follow_redirects=False)
        self.assertFalse(self.settings("status").json["configured"])
        self.assertEqual(self.settings("apply", key="different", model="model-a").status_code, 400)
        self.assertEqual(self.settings("apply", key="fixture-key", model="unknown").status_code, 400)
        self.assertFalse(self.db.exists())

    def test_switch_changes_real_call_configuration_and_reset_clears_it(self):
        self.settings("verify", key="fixture-key")
        with patch("webapp.make_live_model") as factory:
            factory.return_value.return_value = {"role": "assistant", "content": "ok"}
            for name in ("model-a", "model-b"):
                response = self.settings("apply", key="fixture-key", model=name)
                self.assertEqual(response.json["model"], name)
                self.assertNotIn(b"fixture-key", response.data + self.client.get("/").data)
                answer = self.client.post("/api", json=dict(scene="device", window="w", action="send", text="hello"))
                self.assertIsNone(answer.json["error"])
                factory.assert_called_with(direct=True, config=("fixture-key", name))
        self.assertEqual(len(answer.json["messages"]), 2)
        self.assertNotIn(b"fixture-key", self.db.read_bytes())
        self.assertFalse(self.settings("reset").json["configured"])
        self.assertEqual(self.settings("apply", key="fixture-key", model="model-a").status_code, 400)

    def test_other_browser_and_new_service_cannot_use_override(self):
        self.settings("verify", key="fixture-key")
        self.settings("apply", key="fixture-key", model="model-b")
        for other in (self.app.test_client(), create_app(self.db).test_client()):
            other.get("/")
            self.assertFalse(other.post("/api/model", json={"action": "status"}).json["configured"])
            denied = other.post("/api/model", json=dict(action="apply", key="fixture-key", model="model-b"))
            self.assertEqual(denied.status_code, 400)

    def test_local_key_stays_private_and_failed_change_preserves_choice(self):
        self.local.return_value = ("server-secret", "default")
        self.assertNotIn(b"server-secret", self.client.get("/").data)
        self.settings("verify")
        self.assertEqual(self.settings("apply", model="model-a").json["model"], "model-a")
        self.fetch.return_value = httpx.Response(401, text="do not echo this")
        result = self.settings("verify", key="bad-key")
        self.assertEqual(result.status_code, 400)
        self.assertNotIn(b"do not echo", result.data)
        self.assertEqual(self.settings("status").json["model"], "model-a")
        self.assertEqual(self.settings("reset").json["model"], "default")

    def test_failures_are_safe(self):
        for response in [httpx.Response(403), httpx.Response(429), httpx.Response(503),
                         httpx.Response(200, text="invalid"), httpx.Response(200, json={"data":[]})]:
            self.fetch.return_value = response
            with self.assertRaises(AgentError):
                list_models("fixture")
        self.fetch.side_effect = httpx.ConnectTimeout("sensitive input")
        result = self.settings("verify", key="fixture")
        self.assertEqual(result.status_code, 400)
        self.assertNotIn(b"sensitive", result.data)

    def test_injected_model_cannot_reuse_machine_credentials(self):
        self.local.return_value = ("server-secret", "default")
        self.local.reset_mock()
        client = create_app(self.db, model=lambda *_: {"role": "assistant", "content": "ok"}).test_client()
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.post("/api/model", json={"action": "verify"}).status_code, 400)
        explicit = client.post("/api/model", json={"action": "verify", "key": "fixture"})
        self.assertEqual(explicit.status_code, 400)
        self.local.assert_not_called()
        self.fetch.assert_not_called()

    def test_offline_demo_is_isolated(self):
        with patch("webapp.make_live_model") as factory:
            for scene, expected in [("device", "4 小时"), ("shop", "258 元"), ("support", "未发送真实短信")]:
                demo = self.client.post("/api/demo", json={"scene": scene}).json
                self.assertIn(expected, demo["answer"])
                self.assertTrue(any(line.startswith("[工具") for line in demo["trace"]))
            factory.assert_not_called()
        self.fetch.assert_not_called()
        self.assertFalse(self.db.exists())

    def test_pasting_a_key_in_chat_does_not_create_history(self):
        response = self.client.post("/api", json=dict(action="send", scene="device", window="w",
                                                      text="sk-" + "x" * 20))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.db.exists())
