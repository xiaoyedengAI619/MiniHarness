"""用本地 HTTP 替身检查 SDK 的序列化与解析，不连接服务商。"""
import importlib.util
import json
import os
import unittest
from unittest.mock import patch

from test_support import run_shop
from llm import make_live_model


@unittest.skipUnless(importlib.util.find_spec("openai"), "未安装可选 SDK")
class ClientTests(unittest.TestCase):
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
            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-placeholder"}):
                with patch("openai.OpenAI", side_effect=lambda **kw: OpenAI(http_client=http, **kw)):
                    model = make_live_model()
                    self.assertEqual(run_shop("两件单价129元的商品一共多少钱？", model), "共 258 元")
        self.assertEqual(len(requests), 2)
        self.assertEqual([t["function"]["name"] for t in requests[0]["tools"]], ["calculator", "search"])
        self.assertEqual(requests[0]["thinking"], {"type": "disabled"})
        self.assertEqual(requests[1]["messages"][-2]["tool_calls"][0]["id"], "price")
