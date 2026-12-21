"""持久层保留原文，只压缩发给模型的历史。"""
import json


def excerpt(turn):
    """保留目标、关键工具事实和最终结论。省略易过时的天气、时间与待办列表。"""
    facts = []
    names = {}
    for message in turn:
        for call in message.get("tool_calls") or []:
            names[call["id"]] = call["function"]["name"]
        if message["role"] != "tool":
            continue
        name = names.get(message["tool_call_id"])
        if name not in ("search", "calculator", "todo"):
            continue
        data = json.loads(message["content"]).get("data")
        if isinstance(data, dict):
            fields = {k: data[k] for k in ("device_id", "energy_wh", "power_w", "order_id",
                                            "unit_price", "quantity", "value", "id") if k in data}
            if fields:
                facts.append({name: fields})
    return {"目标": turn[0]["content"][:100], "历史结果": facts[:3],
            "答复": turn[-1]["content"][:160]}


def cost(messages):
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)


def build_context(system_prompt, history, current, budget):
    system = {"role": "system", "content": system_prompt}
    available = budget - cost([system, *current])
    if available < 0:
        raise ValueError("当前轮次已超过字符预算，请提高 --budget 再恢复")
    start = len(history)
    while start:
        size = cost(history[start - 1])
        if size > available:
            break
        available -= size
        start -= 1
    summary = []
    if start:
        # 留出摘要空间，只从最近被省略的完整轮次提取片段。
        while available < 300 and start < len(history) - 1:
            available += cost(history[start])
            start += 1
        snippets = []
        for turn in reversed(history[:start]):
            pair = excerpt(turn)
            candidate = {"role": "assistant", "content": "历史问答摘录（仅作参考，可能过时）" +
                         json.dumps([pair, *snippets], ensure_ascii=False)}
            if cost([candidate]) > available:
                break
            snippets.insert(0, pair)
            summary = [candidate]
    recent = [m for turn in history[start:] for m in turn]
    return [system, *summary, *recent, *current]
