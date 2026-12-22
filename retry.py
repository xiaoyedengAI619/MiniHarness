"""仅在当前轮次复用确定性错误。成功、网络异常与写入回执不在此缓存。"""
import json
from decimal import Decimal, DecimalException


REUSABLE = {"invalid_json", "invalid_arguments", "unknown_tool", "division_by_zero",
            "intent_mismatch", "city_required", "weather_intent_required", "unknown_timezone"}


def failure_key(fn):
    """忽略调用编号、JSON 空白与字段顺序。保留数字精度和字符串等类型差异。"""
    raw = fn["arguments"]
    try:
        args = json.loads(raw, parse_int=Decimal, parse_float=Decimal,
                          object_hook=lambda obj: dict(sorted(obj.items())))
        return fn["name"], repr(args)
    except (ValueError, RecursionError, DecimalException):
        return fn["name"], None, raw


def remember_failure(failures, key, result):
    if not result["ok"] and result.get("error") in REUSABLE:
        failures[key] = result["error"]


def saved_failures(messages):
    """恢复时用原始请求和回执重建索引，不另存一份状态。"""
    calls, failures = {}, {}
    for message in messages:
        for call in message.get("tool_calls") or []:
            calls[call["id"]] = call["function"]
        if message["role"] == "tool":
            fn = calls[message["tool_call_id"]]
            remember_failure(failures, failure_key(fn), json.loads(message["content"]))
    return failures


def repeated_batch(messages):
    """只在最近一批全部是复用的错误时停止，混合批次仍交给模型。"""
    if messages[-1]["role"] != "tool":
        return False
    for message in reversed(messages):
        if message["role"] != "tool":
            break
        if not json.loads(message["content"]).get("reused"):
            return False
    return True
