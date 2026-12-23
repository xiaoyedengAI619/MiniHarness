import json
import unittest
from unittest.mock import patch

from scenarios.shop import ORDERS, Search, build_registry
from scenarios.shop import demo_model
from tests.helpers import run_shop
from tools.registry import ToolRegistry


def invoke(name, **args):
    return build_registry().execute({"name": name, "arguments": json.dumps(args)})


class ToolTests(unittest.TestCase):
    def test_schema_matches_registry(self):
        functions = {t["function"]["name"]: t["function"]["parameters"] for t in build_registry().schemas()}
        self.assertEqual(set(functions), {"calculator", "search"})
        self.assertEqual(functions["calculator"]["properties"]["a"]["type"], "number")
        for schema in functions.values():
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), set(schema["properties"]))

    def test_search(self):
        order = invoke("search", kind="order", query=" 654321 ")
        self.assertEqual(order["data"]["status"], "已发货")
        self.assertIn("七天", invoke("search", kind="policy", query="退货")["data"]["text"])
        self.assertEqual(invoke("search", kind="policy", query="123456")["error"], "NOT_FOUND")

    def test_strict_inputs(self):
        for args in ({"kind": "order"}, {"kind": "order", "query": " "},
                     {"kind": "other", "query": "123456"},
                     {"kind": "order", "query": 123456},
                     {"kind": "order", "query": "123456", "user": "other"}):
            with self.subTest(args=args):
                self.assertEqual(invoke("search", **args), {"ok": False, "error": "invalid_arguments"})
        for value in ("12", True, float("inf"), float("nan")):
            self.assertFalse(invoke("calculator", op="add", a=value, b=1)["ok"])

    def test_order_uses_returned_values(self):
        question = "订单 123456 一共多少钱？"
        self.assertEqual(run_shop(question, demo_model), "订单总额为 258 元。")
        with patch.dict(ORDERS["123456"], unit_price=19, quantity=3):
            self.assertEqual(run_shop(question, demo_model), "订单总额为 57 元。")

    def test_missing_order_stops_before_calculation(self):
        trace = []
        answer = run_shop("订单 000000 一共多少钱？", demo_model, trace=trace.append)
        self.assertIn("核对订单号", answer)
        self.assertNotIn("calculator", str(trace))

    def test_unexpected_error_does_not_leak_details(self):
        def broken(args):
            raise RuntimeError("private")
        registry = ToolRegistry()
        registry.register("search", "查询", Search, broken)
        result = registry.execute({"name": "search", "arguments": '{"kind":"order","query":"123456"}'})
        self.assertEqual(result, {"ok": False, "error": "tool_failed"})
