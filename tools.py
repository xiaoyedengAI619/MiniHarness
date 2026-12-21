"""工具注册、参数校验与本地客服示例。"""
import json
import operator
from decimal import Decimal, DecimalException
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Calculation(Arguments):
    op: Literal["add", "sub", "mul", "div"]
    a: Decimal
    b: Decimal


class Search(Arguments):
    kind: Literal["order", "policy"]
    query: str = Field(min_length=1, max_length=100, pattern=r"\S")


OPS = {"add": operator.add, "sub": operator.sub, "mul": operator.mul, "div": operator.truediv}
ORDERS = {
    "123456": {"status": "待发货", "unit_price": 129, "quantity": 2},
    "654321": {"status": "已发货", "unit_price": 88, "quantity": 1},
}
POLICIES = {"退货": "演示规则：未使用的商品可在签收后七天内申请退货。"}


class ToolError(Exception):
    """仅用于可公开的业务错误码。"""


def calculate(args: Calculation):
    if args.op == "div" and args.b == 0:
        raise ToolError("division_by_zero")
    return {"value": str(OPS[args.op](args.a, args.b))}


def search(args: Search):
    key = args.query.strip()
    if args.kind == "order" and key in ORDERS:
        return {"order_id": key, **ORDERS[key]}
    if args.kind == "policy" and key in POLICIES:
        return {"text": POLICIES[key]}
    raise ToolError("NOT_FOUND")


REGISTRY = {
    "calculator": ("对两个数字执行加、减、乘、除。", Calculation, calculate),
    "search": ("order 按订单号查询，policy 按规则名查询，如退货。", Search, search),
}


def schema_for(model):
    schema = model.model_json_schema()
    # Decimal 默认也公布字符串格式，本工具只接收 JSON 数字。
    for key, field in model.model_fields.items():
        if field.annotation is Decimal:
            schema["properties"][key] = {"type": "number"}
    return schema


TOOLS = [{"type": "function", "function": {
    "name": name, "description": description, "parameters": schema_for(model),
}} for name, (description, model, _) in REGISTRY.items()]


def execute(function):
    entry = REGISTRY.get(function["name"])
    if entry is None:
        return {"ok": False, "error": "unknown_tool"}
    _, model, handler = entry
    try:
        raw = json.loads(function["arguments"], parse_int=Decimal, parse_float=Decimal)
    except (ValueError, DecimalException, RecursionError):
        return {"ok": False, "error": "invalid_json"}
    try:
        args = model.model_validate(raw)
    except ValidationError:
        return {"ok": False, "error": "invalid_arguments"}
    try:
        return {"ok": True, "data": handler(args)}
    except ToolError as exc:
        return {"ok": False, "error": str(exc)}
    except DecimalException:
        return {"ok": False, "error": "arithmetic_error"}
    except Exception:
        return {"ok": False, "error": "tool_failed"}
