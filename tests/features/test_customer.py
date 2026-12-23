import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from runtime.agent import run_turn
from scenarios import device, shop, support
from scenarios.demo import request_tool
from scenarios.tutorial import scenario_tutorial
from tools import sms
from webapp import create_app


class CustomerTests(unittest.TestCase):
    def test_sms_rejects_invalid_role_and_non_string_without_echo(self):
        invalid_role = "管理员-敏感输入"
        for role in (invalid_role, 987654321):
            with self.subTest(role=role):
                with self.assertRaises(ValueError) as caught:
                    sms.simulate_sms(role)
                self.assertNotIn(str(role), str(caught.exception))

    def test_assistant_names_match_the_selected_scenario(self):
        for scene, name in [(device, "设备助手"), (shop, "电商助手"), (support, "客服助手")]:
            with self.subTest(scene=scene.__name__):
                self.assertTrue(scene.PROMPT.startswith(f"你是{name}。"))

    def test_three_roles_use_the_same_service(self):
        with patch("tools.sms.simulate_sms", wraps=sms.simulate_sms) as service:
            for role in ("用户", "商家", "骑手"):
                answer = run_turn(f"模拟给{role}发送验证码", scenario_tutorial("support"),
                                  registry=support.build_registry(), system_prompt=support.PROMPT,
                                  verify=True)
                service.assert_called_with(role)
                self.assertIn(role + "端", answer)
                self.assertIn("未发送真实短信", answer)
            self.assertEqual(service.call_count, 3)

    def test_registry_isolation_and_strict_arguments(self):
        registry = support.build_registry()
        fn = {"name": "simulate_sms", "arguments": '{"role":"商家"}'}
        for other in (shop, device):
            self.assertEqual(other.build_registry().execute(fn)["error"], "unknown_tool")
        for args in ({"role": "管理员"}, {"role": "骑手", "phone": "test"}, {"role": "用户", "code": "test"}):
            fn["arguments"] = json.dumps(args)
            self.assertEqual(registry.execute(fn)["error"], "invalid_arguments")
        policy = registry.execute({"name": "search", "arguments": '{"kind":"policy","query":"退货"}'})
        self.assertIn("七天", policy["data"]["text"])

    @patch("tools.sms.simulate_sms")
    def test_unrequested_or_wrong_role_blocked_even_if_model_calls_tool(self, service):
        for text in ("没收到验证码怎么办？", "不要模拟给商家发送验证码", "模拟给骑手发送验证码"):
            model = Mock(side_effect=[request_tool("m1", "simulate_sms", role="商家"),
                                      {"role": "assistant", "content": "未执行"}])
            run_turn(text, model, registry=support.build_registry(), system_prompt=support.PROMPT, verify=True)
            messages, schemas = model.call_args.args
            visible = [s["function"]["name"] for s in schemas]
            self.assertEqual("simulate_sms" in visible, text == "模拟给骑手发送验证码")
            self.assertEqual(json.loads(messages[-1]["content"])["error"], "intent_mismatch")
        service.assert_not_called()

    @patch("tools.sms.simulate_sms", wraps=sms.simulate_sms)
    def test_wrong_sms_role_is_corrected_before_the_only_real_call(self, service):
        model = Mock(side_effect=[
            request_tool("wrong", "simulate_sms", role="商家"),
            request_tool("right", "simulate_sms", role="骑手"),
            {"role": "assistant", "content": "仅模拟，未发送真实短信。"},
        ])
        answer = run_turn("模拟给骑手发送验证码", model,
                          registry=support.build_registry(), system_prompt=support.PROMPT,
                          verify=True)
        self.assertIn("未发送真实短信", answer)
        service.assert_called_once_with("骑手")
        receipts = {m["tool_call_id"]: json.loads(m["content"])
                    for m in model.call_args.args[0] if m["role"] == "tool"}
        self.assertEqual(receipts["wrong"], {"ok": False, "error": "intent_mismatch"})
        self.assertTrue(receipts["right"]["ok"])
        self.assertEqual(receipts["right"]["data"]["role"], "骑手")
        self.assertTrue(receipts["right"]["data"]["simulated"])

    def test_web_support_and_shop_keep_separate_histories(self):
        with tempfile.TemporaryDirectory() as folder:
            client = create_app(Path(folder) / "web.db", model=support.demo_model).test_client()
            self.assertIn('value="support"', client.get("/").get_data(as_text=True))
            data = dict(window="one", scene="support", action="send")
            for text in support.QUESTIONS:
                result = client.post("/api", json=dict(data, text=text)).get_json()
                self.assertIsNone(result["error"])
            order, help_reply, preview = result["messages"]
            self.assertIn("258", order["answer"])
            self.assertEqual(help_reply["steps"], [])
            self.assertEqual(preview["steps"], [{"name": "simulate_sms", "ok": True}])
            other = client.post("/api", json=dict(data, scene="shop", action="load"))
            self.assertEqual(other.get_json()["messages"], [])
