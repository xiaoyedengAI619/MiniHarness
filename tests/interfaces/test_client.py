"""用本地 HTTP 替身检查 SDK 的序列化与解析，不连接服务商。"""
import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from runtime.llm import live_config, make_live_model
from tests.helpers import run_shop


@unittest.skipUnless(importlib.util.find_spec("dotenv"), "未安装可选配置依赖")
class ConfigTests(unittest.TestCase):
    def test_dotenv_path_is_the_project_root(self):
        with patch("dotenv.dotenv_values", return_value={}) as load:
            live_config()
        self.assertEqual(load.call_args.args[0], Path(__file__).resolve().parents[2] / ".env")

    def test_local_config_and_environment_precedence(self):
        fake = {"DEEPSEEK_API_KEY": "fixture", "DEEPSEEK_MODEL": "test-model"}
        with patch("dotenv.dotenv_values", return_value=fake), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(live_config(), ("fixture", "test-model"))
            self.assertNotIn("DEEPSEEK_API_KEY", os.environ)
            os.environ["DEEPSEEK_API_KEY"] = "from-env"
            self.assertEqual(live_config(), ("from-env", "test-model"))


@unittest.skipUnless(importlib.util.find_spec("openai") and importlib.util.find_spec("dotenv"),
                     "未安装可选联网依赖")
class ClientTests(unittest.TestCase):
    def test_sdk_timeout_retries_once_but_http_error_does_not(self):
        import httpx
        from openai import OpenAI
        from runtime.agent import AgentError, ModelTimeout

        def respond(request):
            calls.append(request)
            if timeout:
                raise httpx.ReadTimeout("slow", request=request)
            return httpx.Response(503, json={"error": {"message": "offline"}})

        for timeout, error, count in [(True, ModelTimeout, 2), (False, AgentError, 1)]:
            calls = []
            with (self.subTest(timeout=timeout), httpx.Client(transport=httpx.MockTransport(respond)) as http,
                  patch("runtime.llm.live_config", return_value=("fixture", "test")),
                  patch("openai.OpenAI", side_effect=lambda **kw: OpenAI(http_client=http, **kw)),
                  patch("runtime.agent.sleep")):
                with self.assertRaises(error):
                    run_shop("测试", make_live_model())
                self.assertEqual(len(calls), count)

    def test_round_trip(self):
        import httpx
        from openai import OpenAI

        requests = []

        def respond(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                message = {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "price", "type": "function",
                    "function": {"name": "calculator", "arguments": '{"op":"mul","a":129,"b":2}'}
                }]}
                reason = "tool_calls"
            else:
                result = body["messages"][-1]
                self.assertEqual(result["tool_call_id"], "price")
                self.assertEqual(json.loads(result["content"]), {"ok": True, "data": {"value": "258"}})
                message = {"role": "assistant", "content": "共 258 元"}
                reason = "stop"
            return httpx.Response(200, json={
                "id": "offline", "created": 0, "model": "offline", "object": "chat.completion",
                "choices": [{"index": 0, "message": message, "finish_reason": reason}],
            })

        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            with patch("runtime.llm.live_config", return_value=("offline-placeholder", "deepseek-flash")):
                with patch("openai.OpenAI", side_effect=lambda **kw: OpenAI(http_client=http, **kw)):
                    model = make_live_model()
                    self.assertEqual(run_shop("两件单价129元的商品一共多少钱？", model), "共 258 元")
        self.assertEqual(len(requests), 2)
        self.assertEqual([t["function"]["name"] for t in requests[0]["tools"]], ["calculator", "search"])
        self.assertEqual(requests[0]["thinking"], {"type": "disabled"})
        self.assertEqual(requests[1]["messages"][-2]["tool_calls"][0]["id"], "price")
