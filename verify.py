"""只对能确定判断的输入约束做检查，不猜测复杂自然语言。"""
import json
import re
from decimal import Decimal, DecimalException
from typing import get_args

from sms import Role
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


def requested_sms_role(text):
    """只识别单独的模拟指令，咨询、否定和引用不会触发。"""
    match = re.fullmatch(r"(?:请)?模拟给(.+?)发送(?:短信)?验证码[。！!]?", text.strip())
    return match[1] if match and match[1] in get_args(Role) else None


def visible_schemas(schemas, text, history):
    """工具可见性与执行前检查放在同一个策略模块内。"""
    hidden = set()
    if not weather_requested(text, history):
        hidden.add("weather")
    if not requested_sms_role(text):
        hidden.add("simulate_sms")
    return [s for s in schemas if s["function"]["name"] not in hidden]


READ_ONLY = re.compile(r"不要|不许|不准|不需|不用|不想|不希望|禁止|别|无需|不得|"
                       r"只(?:能|需|要|想)?(?:查|看|读|列|显示|展示)|如何|怎么|[?？]")
# 新增动词必须出现在指令开头或新分句里，避免把“列出已添加的待办”当作授权。
ADD_TODO = re.compile(
    r"(?:^|[，,。；;\n]|并且?|然后|再|就)\s*(?:请)?(?:帮我)?"
    r"(?:(?:添加|新增|新建|创建)(?:\s|[:：])|"
    r"(?:(?:把|将)[^，。；\n]{1,80}?)?(?:添加|新增|加入|新建|创建|保存|写入|记|放入|加到|加个)"
    r"[^，。；\n]{0,16}待办)"
)
UPDATE_TODO = re.compile(r"(?:请|帮我|请帮我)?(完成|取消)\s*(?:待办|任务)?\s*#?\s*([0-9]{1,19})[。！!]?")


def todo_write_allowed(text, args):
    """只允许本条指令明确请求的写操作。无法判定时请用户换用明确指令。"""
    text = text.strip()
    if READ_ONLY.search(text):
        return False
    if args["action"] == "add":
        return bool(ADD_TODO.search(text))
    target = UPDATE_TODO.fullmatch(text)
    return bool(target and args.get("id") == int(target[2]) and
                args.get("status") == ("done" if target[1] == "完成" else "cancelled"))


def check_request(text, fn, history=()):
    try:
        args = json.loads(fn["arguments"], parse_int=Decimal, parse_float=Decimal)
    except (ValueError, RecursionError, DecimalException):
        return None  # 注册表负责返回格式错误。
    if not isinstance(args, dict):
        return None
    if fn["name"] == "simulate_sms":
        role = requested_sms_role(text)
        if not role or args.get("role") != role:
            return "intent_mismatch"
    if fn["name"] == "weather":
        city = args.get("city")
        if not isinstance(city, str) or not city.strip() or city.strip().casefold() not in text.casefold():
            return "city_required"
        if not weather_requested(text, history):
            return "weather_intent_required"
    expected = expression(text)
    if expected and (fn["name"] != "calculator" or args != expected):
        return "intent_mismatch"
    if fn["name"] == "todo" and args.get("action") in ("add", "update"):
        if not todo_write_allowed(text, args):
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
