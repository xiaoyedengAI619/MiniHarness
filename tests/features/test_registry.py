import json
import unittest
from unittest.mock import Mock

from runtime.agent import run_turn
from tests.helpers import call, request
from tools.registry import ToolRegistry, Calculation, calculate


class RegistryTests(unittest.TestCase):
    def test_only_advertised_tools_can_run(self):
        calc = ToolRegistry()
        calc.register("calculator", "计算", Calculation, calculate)
        lookup = ToolRegistry()
        from scenarios.shop import Search
        handler = Mock(return_value={"text": "找到了"})
        lookup.register("search", "查询", Search, handler)

        # 模型即使自行拼出合法的查询请求，也不能使用另一个实例的工具。
        query = request(call('{"kind":"order","query":"123456"}', "search"))
        for registry, name, prompt in [(calc, "calculator", "甲"), (lookup, "search", "乙")]:
            model = Mock(side_effect=[query, {"role": "assistant", "content": "结束"}])
            run_turn("查询", model, registry=registry, system_prompt=prompt)
            messages, schemas = model.call_args.args
            self.assertEqual(messages[0]["content"], prompt)
            self.assertEqual([s["function"]["name"] for s in schemas], [name])
            result = json.loads(messages[-1]["content"])
            if registry is calc:
                handler.assert_not_called()
                self.assertEqual(result, {"ok": False, "error": "unknown_tool"})
            else:
                handler.assert_called_once()
                self.assertTrue(result["ok"])

    def test_duplicate_registration(self):
        registry = ToolRegistry()
        registry.register("calculator", "计算", Calculation, calculate)
        with self.assertRaises(ValueError):
            registry.register("calculator", "覆盖", Calculation, Mock())

class ScenarioTests(unittest.TestCase):
    def test_device_uses_actual_power_or_asks(self):
        from scenarios import device
        from unittest.mock import patch
        for index, expected, calls in [(0, "8 小时", 2), (1, "缺少平均功耗", 1)]:
            trace = []
            with patch.dict(device.DEVICES["A"], power_w=3):
                answer = run_turn(device.QUESTIONS[index], device.demo_model,
                                  registry=device.build_registry(), system_prompt=device.PROMPT,
                                  trace=trace.append)
            self.assertIn(expected, answer)
            self.assertEqual(sum(line.startswith("[工具") for line in trace), calls)

    def test_same_name_different_contracts(self):
        from scenarios import device, shop
        query = {"name": "search", "arguments": '{"device_id":"A"}'}
        self.assertEqual(shop.build_registry().execute(query)["error"], "invalid_arguments")
        self.assertEqual(device.build_registry().execute(query)["data"]["power_w"], 6)
