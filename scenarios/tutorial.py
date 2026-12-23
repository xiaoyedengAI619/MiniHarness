"""固定指令测试替身，仅用于本地学习工具调用和恢复。"""
import json

from runtime.verify import requested_sms_role
from scenarios import device, support
from scenarios.demo import request_tool


def scenario_tutorial(name):
    """按查询结果决定是否创建待办，只在教学模式使用。"""
    def respond(messages, tools):
        last = messages[-1]
        question = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if name == "support" and (question in support.QUESTIONS or requested_sms_role(question)):
            return support.demo_model(messages, tools)
        if name == "device" and question in ("估算 A 并记待办", "估算 B 并记待办"):
            key = question.split()[1]
            if last["role"] == "user":
                return request_tool("s1", "search", device_id=key)
            if last["tool_call_id"] in ("s1", "c2"):
                if not json.loads(last["content"])["ok"]:
                    return tutorial_model(messages, tools)
                answer = device.demo_model(messages, tools)
                if last["tool_call_id"] == "s1":
                    return answer
                return request_tool("t1", "todo", action="add",
                                    content=f"实测设备 {key}。{answer['content']}")
        if name == "shop" and question.startswith("未发货就记待办 "):
            order_id = question.split()[-1]
            if last["role"] == "user":
                return request_tool("s1", "search", kind="order", query=order_id)
            if last["tool_call_id"] == "s1":
                result = json.loads(last["content"])
                if not result["ok"]:
                    return tutorial_model(messages, tools)
                if result["data"]["status"] == "待发货":
                    return request_tool("t1", "todo", action="add", content=f"催发货 {order_id}")
                return {"role": "assistant", "content": "已发货，未添加待办。"}
        return tutorial_model(messages, tools)
    return respond


def tutorial_model(messages, tools):
    last = messages[-1]
    if last["role"] == "tool":
        result = json.loads(last["content"])
        if not result["ok"]:
            return {"role": "assistant", "content": "操作未完成 " + result["error"]}
        data = result["data"]
        if isinstance(data, list):
            answer = "；".join(f"{t['id']} {t['content']} ({t['status']})" for t in data) or "暂无待办"
        else:
            answer = f"待办 {data['id']} {data['content']} ({data['status']})"
        return {"role": "assistant", "content": answer}
    text = last["content"].strip()
    action, _, detail = text.partition(" ")
    if action == "添加" and detail:
        return request_tool("t1", "todo", action="add", content=detail)
    if text == "列表":
        return request_tool("t1", "todo", action="list")
    if action in ("完成", "取消") and detail.isdecimal() and len(detail) <= 19:
        return request_tool("t1", "todo", action="update", id=int(detail),
                            status="done" if action == "完成" else "cancelled")
    if text == "刚才说了什么":
        previous = [m["content"] for m in messages[:-1] if m["role"] == "user"]
        answer = previous[-1] if previous else "没有可用的上一条输入"
    else:
        answer = "已收到：" + text
    return {"role": "assistant", "content": answer}
