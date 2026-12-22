"""客服演示用的短信服务。只生成预览，不接收手机号或生成真实验证码。"""
from typing import Literal

Role = Literal["用户", "商家", "骑手"]


def simulate_sms(role: Role):
    """三个入口复用相同的模板和回执格式，无网络请求或外部写入。"""
    return {
        "role": role,
        "simulated": True,
        "preview": f"【MiniHarness】您正在登录{role}端，验证码为 ******，请勿转发。",
    }
