"""只对能确定判断的输入约束做检查，不猜测复杂自然语言。"""
import json
import re
from decimal import Decimal, DecimalException

from tools import OPS

NUMBER = r"([+-]?\d+(?:\.\d+)?)"
BINARY = re.compile(rf"\s*{NUMBER}\s*([+\-*/×÷])\s*{NUMBER}\s*[=？?]?\s*")


def expression(text):
    match = BINARY.fullmatch(text)
    if match:
        a, sign, b = match.groups()
        op = {"+": "add", "-": "sub", "*": "mul", "×": "mul", "/": "div", "÷": "div"}[sign]
        return {"op": op, "a": Decimal(a), "b": Decimal(b)}


def check_request(text, fn):
    try:
        args = json.loads(fn["arguments"], parse_int=Decimal, parse_float=Decimal)
    except (ValueError, RecursionError, DecimalException):
        return None  # 注册表负责返回格式错误。
    if not isinstance(args, dict):
        return None
    if fn["name"] == "weather":
        city = args.get("city")
        if not isinstance(city, str) or not city.strip() or city.strip().casefold() not in text.casefold():
            return "city_required"
    expected = expression(text)
    if expected and (fn["name"] != "calculator" or args != expected):
        return "intent_mismatch"
    if fn["name"] == "todo" and args.get("action") == "update":
        target = re.fullmatch(r"\s*(?:完成|取消)\s*(\d+)\s*", text)
        if target and (str(args.get("id")) != target[1] or
                       args.get("status") != ("done" if text.strip().startswith("完成") else "cancelled")):
            return "intent_mismatch"
    return None


def checked_answer(text, answer):
    args = expression(text)
    if not args:
        return answer
    if args["op"] == "div" and not args["b"]:
        return "除数不能为零。"
    try:
        return str(OPS[args["op"]](args["a"], args["b"]))
    except DecimalException:
        return "运算超出支持范围。"
