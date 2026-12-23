"""由程序控制错误分类与拆解上限。没有明确处理策略的错误一律停止。"""

_CORRECT = {"invalid_arguments", "invalid_json", "division_by_zero", "invalid_input",
            "validation_error", "syntax_error", "type_error", "value_error"}
_TRANSIENT = {"weather_unavailable", "network_error", "timeout", "rate_limited",
              "service_unavailable", "temporarily_unavailable"}
_CLARIFY = {"city_required", "ambiguous_city", "missing_city", "city_not_found",
            "ambiguous_location", "missing_information", "need_clarification"}


def classify_error(code: str) -> str:
    if not isinstance(code, str):
        return "stop"
    if code in _CORRECT:
        return "correct"
    if code in _TRANSIENT:
        return "transient"
    if code in _CLARIFY:
        return "clarify"
    if code == "task_too_complex":
        return "split"
    return "stop"


def can_split(depth: int, total: int, children: int, *, max_depth=3, max_tasks=20) -> bool:
    """根深度为 0。total 不含根，包含拆开后被替代的父任务。"""
    values = (depth, total, children, max_depth, max_tasks)
    # bool 是 int 的子类，不能把 True 当作任务数量。
    if any(type(n) is not int or n < 0 for n in values):
        return False
    return depth < max_depth and children >= 2 and total + children <= max_tasks
