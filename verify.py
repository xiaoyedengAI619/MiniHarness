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


WEATHER = re.compile(r"天气|气温|温度|降雨|下雨|下雪|风力|风速|湿度|冷不冷|热不热|带伞|weather|temperature", re.I)
CITY_QUESTION = re.compile(r"哪个城市|哪座城市|什么城市|哪个地区|哪个地方|哪里|哪儿|"
                           r"(?:告诉|提供|输入|想查|查询|所在).{0,10}(?:城市|地名|地区|地点)|which city|what city", re.I)


def weather_requested(text, history=()):
    """单独的城市名只能接续当前窗口紧邻的天气追问。"""
    if re.search(r"(?:不要|不想|不用|别|没说|没让|为什么|怎么知道).{0,12}(?:天气|气温|下雨|温度)", text):
        return False
    if WEATHER.search(text):
        return True
    if not history:
        return False
    previous = history[-1]
    return bool(WEATHER.search(previous[0]["content"]) and
                CITY_QUESTION.search(previous[-1]["content"]) and
                not any(m["role"] == "tool" for m in previous) and
                re.fullmatch(r"[\w .·'\-]{2,48}[。！!]?", text.strip()))


def visible_schemas(schemas, text, history):
    """工具可见性与执行前检查放在同一个策略模块内。"""
    if weather_requested(text, history):
        return schemas
    return [s for s in schemas if s["function"]["name"] != "weather"]


def check_request(text, fn, history=()):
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
        if not weather_requested(text, history):
            return "weather_intent_required"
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
