"""工具注册、参数校验与计算器。"""
import json
import operator
from decimal import Decimal, DecimalException
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Calculation(Arguments):
    op: Literal["add", "sub", "mul", "div"]
    a: Decimal
    b: Decimal


OPS = {"add": operator.add, "sub": operator.sub, "mul": operator.mul, "div": operator.truediv}


class ToolError(Exception):
    """仅用于可公开的业务错误码。"""


def calculate(args: Calculation):
    if args.op == "div" and args.b == 0:
        raise ToolError("division_by_zero")
    return {"value": str(OPS[args.op](args.a, args.b))}


def schema_for(model):
    schema = model.model_json_schema()
    # Decimal 默认也公布字符串格式，本工具只接收 JSON 数字。
    for key, field in model.model_fields.items():
        if field.annotation is Decimal:
            schema["properties"][key] = {"type": "number"}
    return schema


class ToolRegistry:
    """每个实例只管理当前场景允许的工具。"""

    def __init__(self):
        self._entries = {}

    def register(self, name, description, model, handler):
        if name in self._entries:
            raise ValueError(f"重复注册工具 {name}")
        self._entries[name] = (description, model, handler)

    def schemas(self):
        functions = []
        for name, (description, model, _) in self._entries.items():
            functions.append({"type": "function", "function": {
                "name": name, "description": description, "parameters": schema_for(model),
            }})
        return functions

    def execute(self, function):
        entry = self._entries.get(function["name"])
        if entry is None:
            return {"ok": False, "error": "unknown_tool"}
        _, model, handler = entry
        return invoke(model, handler, function["arguments"])


def invoke(model, handler, arguments):
    try:
        raw = json.loads(arguments, parse_int=Decimal, parse_float=Decimal)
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



def calculator_registry():
    registry = ToolRegistry()
    registry.register("calculator", "对两个数字执行加、减、乘、除。", Calculation, calculate)
    return registry
