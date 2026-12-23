"""虚构设备数据。单位分别为瓦时和瓦。"""
import json

from pydantic import Field

from runtime.agent import AgentError
from tools.registry import Arguments, ToolError, calculator_registry
from .demo import request_tool

PROMPT = ("你是设备助手。用 search 查设备，用 calculator 计算理论续航（Wh 除以 W）。"
          "假定平均功耗恒定，忽略转换损耗。信息不足时追问，不虚构测量结果。")
QUESTIONS = ["设备 A 理论续航多久？", "设备 B 理论续航多久？"]
DEVICES = {"A": {"energy_wh": 24, "power_w": 6}, "B": {"energy_wh": 24}}


class DeviceQuery(Arguments):
    device_id: str = Field(min_length=1, max_length=40)


def search(args: DeviceQuery):
    key = args.device_id.strip().upper()
    if key not in DEVICES:
        raise ToolError("NOT_FOUND")
    return {"device_id": key, **DEVICES[key]}


def build_registry():
    registry = calculator_registry()
    registry.register("search", "按设备编号查询可用能量 Wh 和已知平均功耗 W。", DeviceQuery, search)
    return registry


def demo_model(messages, tools):
    """固定的离线响应，用于检验数据如何在两次调用之间传递。"""
    last = messages[-1]
    if last["role"] == "user":
        if last["content"] not in QUESTIONS:
            raise AgentError("离线模式只演示预设问题")
        return request_tool("s1", "search", device_id=last["content"].split()[1])

    result = json.loads(last["content"])
    if not result["ok"]:
        raise AgentError(result["error"])
    data = result["data"]
    if last["tool_call_id"] == "s1":
        if "power_w" not in data:
            return {"role": "assistant", "content": "缺少平均功耗，请提供功耗（W）。"}
        return request_tool("c2", "calculator", op="div", a=data["energy_wh"], b=data["power_w"])
    if last["tool_call_id"] != "c2":
        raise AgentError("演示回执编号不匹配")
    return {"role": "assistant", "content": f"理论续航约 {data['value']} 小时（忽略转换损耗）。"}
