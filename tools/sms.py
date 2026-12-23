"""客服演示用的短信服务。只生成预览，不接收手机号或生成真实验证码。"""
from typing import Literal, get_args

Role = Literal["用户", "商家", "骑手"]
ROLES = get_args(Role)


def simulate_sms(role: Role):
    """三个入口复用相同的模板和回执格式，无网络请求或外部写入。"""
    # 类型注解在运行时不生效，入口统一校验；拒绝 str 子类以免重载比较绕过白名单。
    if type(role) is not str or role not in ROLES:
        raise ValueError("不支持的短信角色")
    return {
        "role": role,
        "simulated": True,
        "preview": f"【MiniHarness】您正在登录{role}端，验证码为 ******，请勿转发。",
    }
