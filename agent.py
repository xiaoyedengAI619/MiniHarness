"""运行时只负责循环和校验。选择工具的是模型，执行工具的是 Python。"""
import json
from time import monotonic

from context import build_context
from tools import ToolRegistry
from verify import check_request, checked_answer, weather_requested


class AgentError(Exception):
    """本轮需要停止，消息可直接展示给用户。"""


def validate_calls(calls):
    seen = set()
    for call in calls:
        if not isinstance(call, dict) or call.get("type") != "function":
            raise AgentError("工具调用结构不正确")
        cid, fn = call.get("id"), call.get("function")
        if not isinstance(cid, str) or not cid.strip() or cid in seen:
            raise AgentError("调用编号缺失或重复")
        seen.add(cid)
        if not isinstance(fn, dict) or not all(isinstance(fn.get(k), str) for k in ("name", "arguments")):
            raise AgentError("缺少工具名或参数字符串")


def pending_calls(messages):
    """检查点可能位于一批调用的中间，跳过已有回执的前缀。"""
    index = len(messages) - 1
    while messages[index]["role"] == "tool":
        index -= 1
    calls = messages[index].get("tool_calls", [])
    return calls[len(messages) - 1 - index:]


def run_turn(text, model, *, registry: ToolRegistry, system_prompt: str,
             max_steps=8, max_tools=12, trace=None, session=None, budget=16000, verify=False):
    """text=None 表示从当前窗口的持久检查点恢复。"""
    if max_steps < 1 or max_tools < 0:
        raise AgentError("模型请求上限必须为正，工具上限不能为负")
    turn, steps, history = None, 0, []
    if session:
        row = session.active()
        if text is not None:
            if row:
                raise AgentError("存在未完成轮次，请先恢复或放弃")
            row = session.start(text)
        if not row:
            raise AgentError("本窗口没有未完成轮次")
        turn, steps = row["id"], row["steps"]
        messages = json.loads(row["messages"])
        history = session.history()
    elif text is not None:
        messages = [{"role": "user", "content": text}]
    else:
        raise AgentError("恢复需要指定会话")

    def save(state="active"):
        if session:
            session.save(turn, messages, steps, state)

    def stop(reason):
        save("stopped")
        raise AgentError(reason)

    used = sum(m["role"] == "tool" for m in messages)
    while True:
        pending = pending_calls(messages)
        if steps >= max_steps:
            stop(f"模型请求达到上限，已调用工具 {used} 次，最后一批未执行")
        if pending:
            if used + len(pending) > max_tools:
                stop(f"工具调用预算不足，已调用 {used} 次，本批未执行")
            for call in pending:
                fn = call["function"]
                started = monotonic()
                error = check_request(messages[0]["content"], fn, history) if verify else None
                result = ({"ok": False, "error": error} if error
                          else registry.execute(fn, turn=turn, call=call["id"]))
                used += 1
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(result, ensure_ascii=False)})
                save()
                if trace:
                    status = "成功" if result["ok"] else result["error"]
                    trace(f"[工具 {used}] {call['id']} {fn['name']} → {status} "
                          f"({(monotonic() - started)*1000:.1f} ms)")
            continue

        try:
            context = build_context(system_prompt, history, messages, budget,
                                    profile=session.profile() if session else None)
        except ValueError as exc:
            raise AgentError(str(exc)) from exc
        steps += 1
        save()  # 网络超时也要消耗一次请求预算。
        if trace:
            trace(f"[模型请求 {steps}] 当前消息数 {len(context)}")
        schemas = registry.schemas()
        if verify and not weather_requested(messages[0]["content"], history):
            schemas = [s for s in schemas if s["function"]["name"] != "weather"]
        reply = model(context, schemas)
        if not isinstance(reply, dict) or reply.get("role") != "assistant":
            stop("模型响应格式不正确")
        if reply.get("_has_reasoning"):
            reply = {k: v for k, v in reply.items() if k != "_has_reasoning"}
            if trace:
                trace("[模型响应] 含可选推理字段，已略去")
        calls = reply.get("tool_calls")
        if calls is None or calls == []:
            answer = reply.get("content")
            if not isinstance(answer, str) or not answer.strip():
                stop("模型没有返回答案或工具调用")
            if verify:
                answer = checked_answer(messages[0]["content"], answer)
                reply = dict(reply, content=answer)
            messages.append(reply)
            save("done")
            return answer.strip()
        if not isinstance(calls, list):
            stop("工具调用应为列表")
        try:
            validate_calls(calls)
        except AgentError:
            save("stopped")
            raise
        if steps == max_steps:
            stop(f"模型请求达到上限，已调用工具 {used} 次，最后一批未执行")
        previous = {m["tool_call_id"] for m in messages if m["role"] == "tool"}
        if any(c["id"] in previous for c in calls):
            stop("本轮工具调用编号重复")
        messages.append(reply)
        save()  # 在执行任何写操作前固定模型请求及其编号。
