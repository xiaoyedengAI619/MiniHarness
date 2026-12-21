import json
import unittest
from unittest.mock import Mock

from agent import AgentError
from test_support import run_shop
from scenarios.shop import demo_model


def call(args, name="calculator", call_id="c1"):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": args}}


def request(*calls):
    return {"role": "assistant", "content": None, "tool_calls": list(calls)}


class LoopTests(unittest.TestCase):
    def test_direct(self):
        model = Mock(return_value={"role": "assistant", "content": "你好！"})
        self.assertEqual(run_shop("你好", model), "你好！")
        self.assertEqual(model.call_count, 1)

    def test_demo(self):
        self.assertEqual(run_shop("17 × 23", demo_model), "计算结果是 391。")

    def test_results_are_paired_and_returned_to_model(self):
        first = request(call('{"op":"add","a":0.1,"b":0.2}'),
                        call('{"op":"sub","a":10,"b":4}', call_id="c2"))
        first["content"] = "我先算一下"
        model = Mock(side_effect=[first, {"role": "assistant", "content": "算完了"}])
        self.assertEqual(run_shop("算两笔", model), "算完了")
        messages, tools = model.call_args.args
        self.assertEqual(tools[0]["function"]["name"], "calculator")
        self.assertEqual(messages[-3], first)
        self.assertEqual([(m["tool_call_id"], json.loads(m["content"])["data"]["value"])
                          for m in messages[-2:]], [("c1", "0.3"), ("c2", "6")])

    def test_tool_errors_return_to_model(self):
        for item in [call("{"), call("{}","unknown"), call("[]"),
                     call('{"op":"div","a":1,"b":0}'),
                     call('{"op":"mul","a":true,"b":2}'),
                     call('{"op":"add","a":NaN,"b":2}')]:
            with self.subTest(item=item):
                model = Mock(side_effect=[request(item), {"role":"assistant","content":"无法执行"}])
                run_shop("测试", model)
                result = model.call_args.args[0][-1]
                self.assertEqual(result["tool_call_id"], "c1")
                self.assertIn("error", json.loads(result["content"]))

    def test_stop_on_limits(self):
        item = call('{"op":"mul","a":17,"b":23}')
        model = Mock(return_value=request(item))
        with self.assertRaisesRegex(AgentError, "模型请求"):
            run_shop("测试", model, max_steps=2)
        self.assertEqual(model.call_count, 2)
        with self.assertRaisesRegex(AgentError, "工具"):
            run_shop("测试", Mock(return_value=request(item)), max_tools=0)

    def test_invalid_responses(self):
        for response in [None, {}, {"role":"assistant","content":" "},
                         request(call("{}",call_id="")), request(call("{}"),call("{}"))]:
            with self.assertRaises(AgentError):
                run_shop("测试", Mock(return_value=response))
