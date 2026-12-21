"""两种模型共用 model(messages, tools) 接口。"""
import json
import os

from agent import AgentError


def request_tool(cid, name, **args):
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": cid, "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }]}


def demo_model(messages, tools):
    """离线脚本只处理固定场景，第二步的算式取自查询结果。"""
    last = messages[-1]
    if last["role"] == "user":
        question = last["content"]
        if question == "你好":
            return {"role": "assistant", "content": "你好！有什么可以帮你？"}
        if question == "17 × 23":
            return request_tool("c1", "calculator", op="mul", a=17, b=23)
        if question in ("订单 123456 一共多少钱？", "订单 000000 一共多少钱？"):
            return request_tool("s1", "search", kind="order", query=question.split()[1])
        raise AgentError("离线模式只演示预设问题")

    cid = last["tool_call_id"]
    if cid != messages[-2]["tool_calls"][0]["id"]:
        raise AgentError("演示回执编号不匹配")
    result = json.loads(last["content"])
    if not result["ok"]:
        if cid == "s1" and result["error"] == "NOT_FOUND":
            return {"role": "assistant", "content": "没有查到该订单，请核对订单号。"}
        raise AgentError(result["error"])
    data = result["data"]
    if cid == "s1":
        return request_tool("c2", "calculator", op="mul", a=data["unit_price"], b=data["quantity"])
    value = data["value"]
    answer = f"订单总额为 {value} 元。" if cid == "c2" else f"计算结果是 {value}。"
    return {"role": "assistant", "content": answer}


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
