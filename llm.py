"""真实模型适配器。"""
import os
from pathlib import Path

from agent import AgentError, ModelTimeout


def parse_message(message):
    """兼容可选字段。只标记提供方是否返回该字段，不保存或传递原始推理。"""
    reply = message.model_dump(exclude_none=True, include={"role", "content", "tool_calls"})
    if getattr(message, "reasoning_content", None):
        reply["_has_reasoning"] = True
    return reply


def live_config():
    from dotenv import dotenv_values

    values = dotenv_values(Path(__file__).with_name(".env"), encoding="utf-8-sig", interpolate=False)
    key = os.getenv("DEEPSEEK_API_KEY") or values.get("DEEPSEEK_API_KEY")
    model = os.getenv("DEEPSEEK_MODEL") or values.get("DEEPSEEK_MODEL") or "deepseek-flash"
    return key, model


def make_live_model(*, direct=False):
    try:
        key, model = live_config()
        from openai import APIError, APITimeoutError, OpenAI
    except ImportError:
        raise AgentError("请先运行 python -m pip install -r requirements.txt") from None
    if not key:
        raise AgentError("未设置 DEEPSEEK_API_KEY。离线演示请运行 python main.py --scenario device")
    try:
        options = {}
        if direct:
            from openai import DefaultHttpxClient
            options["http_client"] = DefaultHttpxClient(trust_env=False)
        client = OpenAI(api_key=key, base_url="https://api.deepseek.com", timeout=30,
                        max_retries=0, **options)
    except ImportError:
        raise AgentError("代理依赖缺失，请安装 httpx[socks] 或在允许直连时使用 --direct") from None

    def call(messages, tools):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages, **({"tools": tools} if tools else {}),
                extra_body={"thinking": {"type": "disabled"}},
            )
        except APITimeoutError:
            raise ModelTimeout("模型请求超时，请检查网络后恢复本轮") from None
        except APIError as exc:
            raise AgentError(f"模型请求失败（{type(exc).__name__}），请检查网络、账户和配置") from None
        if not response.choices or response.choices[0].finish_reason not in ("stop", "tool_calls"):
            raise AgentError("模型没有返回完整响应")
        return parse_message(response.choices[0].message)

    return call
