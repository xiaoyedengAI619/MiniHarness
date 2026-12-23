"""用户、窗口、轮次和调用编号均由运行时注入。"""
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from tools.registry import Arguments


class Todo(Arguments):
    action: Literal["add", "list", "update"]
    content: str | None = Field(default=None, min_length=1, max_length=500)
    id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    status: Literal["done", "cancelled"] | None = None

    @field_validator("id", mode="before")
    @classmethod
    def integer_id(cls, value):
        # 通用工具解析器为保留精度将 JSON 数值读成 Decimal。
        if isinstance(value, Decimal) and 0 < value < 2**63 and value == value.to_integral_value():
            return int(value)
        return value

    @model_validator(mode="after")
    def check_action(self):
        fields = {"add": {"content"}, "list": set(), "update": {"id", "status"}}
        if self.model_fields_set - {"action"} != fields[self.action]:
            raise ValueError("操作字段不匹配")
        if self.action == "add":
            self.content = (self.content or "").strip()
            if not self.content:
                raise ValueError("内容不能为空")
        if self.action == "update" and (self.id is None or self.status is None):
            raise ValueError("缺少待办编号或状态")
        return self


def register_todo(registry, session):
    def handle(args, turn, call):
        if args.action == "list":
            return {"ok": True, "data": session.todos()}
        if not turn or not call:
            return {"ok": False, "error": "missing_context"}
        return session.write(turn, call, args.model_dump(exclude_none=True))

    registry.register("todo", "本窗口待办。add 只带 content，list 不带其他参数，"
                      "update 只带整数 id 和 status (done/cancelled)。省略无关字段。",
                      Todo, handle, contextual=True)
