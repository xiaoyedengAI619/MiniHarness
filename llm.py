"""真实模型适配器。"""
import os

from agent import AgentError


def make_live_model():
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise AgentError("未设置 DEEPSEEK_API_KEY。离线演示请运行 python main.py")
    try:
        from openai import APIError, OpenAI
    except ImportError:
        raise AgentError("请先运行 python -m pip install -r requirements.txt") from None
    client = OpenAI(api_key=key, base_url="https://api.deepseek.com", timeout=30, max_retries=0)

    def call(messages, tools):
        try:
            response = client.chat.completions.create(
                model=os.getenv("DEEPSEEK_MODEL") or "deepseek-flash",
                messages=messages, tools=tools, extra_body={"thinking": {"type": "disabled"}},
            )
        except APIError as exc:
            raise AgentError(f"模型请求失败（{type(exc).__name__}），请检查网络、账户和配置") from None
        if not response.choices or response.choices[0].finish_reason not in ("stop", "tool_calls"):
            raise AgentError("模型没有返回完整响应")
        return response.choices[0].message.model_dump(exclude_none=True, include={"role","content","tool_calls"})

    return call
