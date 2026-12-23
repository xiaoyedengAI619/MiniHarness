"""客服场景。订单查询沿用电商工具，验证码仅做模拟。"""
import json

from runtime.agent import AgentError
from runtime.verify import requested_sms_role
from tools import sms
from tools.registry import Arguments
from . import shop
from .demo import request_tool

HELP = "请检查信号和短信拦截记录，确认登录的是正确的客户端。请勿提供手机号或验证码。"
PROMPT = ("你是客服助手。" + shop.ORDER_RULES + " 你还负责登录问题。收不到验证码时只提供排查建议：" + HELP +
          f" 仅支持模拟短信。明确要求模拟时调用 simulate_sms，角色限{'、'.join(sms.ROLES)}。"
          "缺少角色先询问。需要演示时可提示输入“模拟给骑手发送验证码”。"
          "成功后注明仅为预览，未发送真实短信。禁止索取或复述真实手机号和验证码。")
QUESTIONS = ["订单 123456 一共多少钱？", "没收到验证码怎么办？", "模拟给骑手发送验证码"]


class SmsRequest(Arguments):
    role: sms.Role


def build_registry():
    registry = shop.build_registry()
    registry.register("simulate_sms", "仅预览指定角色的模拟登录短信，不实际发送。",
                      SmsRequest, lambda args: sms.simulate_sms(args.role))
    return registry


def demo_model(messages, tools):
    last = messages[-1]
    if last["role"] == "user":
        if last["content"] == "没收到验证码怎么办？":
            return {"role": "assistant", "content": HELP}
        role = requested_sms_role(last["content"])
        if role:
            return request_tool("sms1", "simulate_sms", role=role)
    elif last["tool_call_id"] == "sms1":
        result = json.loads(last["content"])
        if not result["ok"]:
            raise AgentError(result["error"])
        return {"role": "assistant", "content": "仅模拟，未发送真实短信。预览：" + result["data"]["preview"]}
    return shop.demo_model(messages, tools)
