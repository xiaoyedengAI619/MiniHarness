"""真实模型适配器。"""
import os
import re
from pathlib import Path

from runtime.agent import AgentError, ModelTimeout


def parse_message(message):
    """兼容可选字段。只标记提供方是否返回该字段，不保存或传递原始推理。"""
    reply = message.model_dump(exclude_none=True, include={"role", "content", "tool_calls"})
    if getattr(message, "reasoning_content", None):
        reply["_has_reasoning"] = True
    return reply


def live_config():
    from dotenv import dotenv_values

    values = dotenv_values(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig", interpolate=False)
    key = os.getenv("DEEPSEEK_API_KEY") or values.get("DEEPSEEK_API_KEY")
    model = os.getenv("DEEPSEEK_MODEL") or values.get("DEEPSEEK_MODEL") or "deepseek-flash"
    return key, model


def list_models(key, *, direct=False):
    """只向固定的 DeepSeek 地址验证凭据，不发送聊天内容或生成回答。"""
    import httpx

    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,256}", key):
        raise AgentError("请填写有效的 DeepSeek API Key，不能包含空格或换行。")
    try:
        response = httpx.get("https://api.deepseek.com/models",
                             headers={"Authorization": "Bearer " + key},
                             trust_env=not direct, follow_redirects=False, timeout=10)
    except (httpx.HTTPError, ImportError):
        raise AgentError("连接 DeepSeek 失败，请检查网络后重试。") from None
    if response.status_code in (401, 403):
        raise AgentError("验证失败，请检查 Key 是否有效、是否具有访问权限。")
    if response.status_code == 429:
        raise AgentError("请求过于频繁，请稍后再试。")
    if response.status_code != 200:
        raise AgentError("暂时无法读取模型列表，请稍后重试。")
    try:
        payload = response.json()
    except (ValueError, RecursionError):
        raise AgentError("模型列表响应格式异常。") from None
    rows = payload.get("data") if isinstance(payload, dict) else None
    names = []
    if isinstance(rows, list):
        for row in rows:
            name = row.get("id") if isinstance(row, dict) else None
            if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) and name != key:
                names.append(name)
    if not names:
        raise AgentError("没有获取到可用模型，请检查账号权限。")
    return list(dict.fromkeys(names))


def make_live_model(*, direct=False, config=None):
    try:
        key, model = config if config is not None else live_config()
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
