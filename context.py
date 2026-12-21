"""持久层保留原文，只压缩发给模型的历史。"""
import json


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
            pair = [turn[0]["content"][:100], turn[-1]["content"][:160]]
            candidate = {"role": "assistant", "content": "历史问答摘录（仅作参考，可能过时）" +
                         json.dumps([pair, *snippets], ensure_ascii=False)}
            if cost([candidate]) > available:
                break
            snippets.insert(0, pair)
            summary = [candidate]
    recent = [m for turn in history[start:] for m in turn]
    return [system, *summary, *recent, *current]
