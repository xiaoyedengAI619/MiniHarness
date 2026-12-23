import argparse
import json
import sqlite3
import sys
from contextlib import closing

from runtime.agent import AgentError, run_turn
from runtime.llm import make_live_model
from runtime.planner import run_request
from runtime.session import Session
from scenarios.config import RULES, SCENARIOS
from scenarios.tutorial import scenario_tutorial
from tools.everyday import register_everyday
from tools.todo import register_todo


def main():
    if len(sys.argv) == 1:
        from webapp import serve
        return serve(direct=True)

    parser = argparse.ArgumentParser(description="MiniHarness · 不带参数运行时自动打开本地网页")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", metavar="问题", help="真实模型，可能计费")
    mode.add_argument("--chat", action="store_true", help="真实模型交互模式，可能计费")
    mode.add_argument("--resume", action="store_true", help="真实模型恢复未完成轮次，可能计费")
    mode.add_argument("--offline", metavar="指令", help="离线教学脚本，如 添加 学习 Python")
    mode.add_argument("--retry-offline", action="store_true", help="恢复离线教学轮次")
    mode.add_argument("--abandon", choices=["offline", "live"], help="停止指定模式的未完成轮次，保留已提交的待办")
    parser.add_argument("--scenario", choices=SCENARIOS, default="shop")
    parser.add_argument("--user", default="local")
    parser.add_argument("--window", default="default")
    parser.add_argument("--db", default="miniharness.sqlite3")
    parser.add_argument("--direct", action="store_true", help="本次模型请求忽略环境代理，直连 DeepSeek")
    parser.add_argument("--verbose", action="store_true", help="显示模型请求和工具执行日志")
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--budget", type=int, default=16000)
    args = parser.parse_args()
    scenario = SCENARIOS[args.scenario]
    registry = scenario.build_registry()
    options = dict(registry=registry, system_prompt=scenario.PROMPT, max_steps=args.steps,
                   budget=args.budget, trace=print if args.verbose else None)
    if not (args.live is not None or args.chat or args.resume or args.offline is not None
            or args.retry_offline or args.abandon):
        print("离线演示 · 模型响应为预设，查询和计算由 Python 执行")
        for question in scenario.QUESTIONS:
            print(f"用户 > {question}")
            print("助手 >", run_turn(question, scenario.demo_model, **options))
        return

    offline = args.offline is not None or args.retry_offline or args.abandon == "offline"
    scope = ("offline:" if offline else "live:") + args.scenario
    with closing(Session(args.db, args.user, args.window, scope)) as session:
        if args.abandon:
            row = session.active()
            if row:
                session.save(row["id"], json.loads(row["messages"]), row["steps"], "stopped")
            print("当前窗口无活动轮次，已提交的待办保持不变。")
            return
        if offline:
            print("离线教学脚本 · 不调用大模型")
        model = scenario_tutorial(args.scenario) if offline else make_live_model(direct=args.direct)
        register_todo(registry, session)
        if not offline:
            register_everyday(registry, args.direct)
        options.update(session=session, system_prompt=scenario.PROMPT + RULES, verify=not offline)
        if args.chat:
            print("联网聊天 · /plan 分步任务 · /exit 退出 · /resume 续跑 · /trace 日志")
            while True:
                try:
                    text = input("用户 > ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return
                if text == "/exit":
                    return
                if text == "/trace":
                    options["trace"] = print if options["trace"] is None else None
                    print("日志已开启" if options["trace"] else "日志已关闭")
                    continue
                if not text:
                    continue
                # 旧命令可能带有个人信息，不能当作普通聊天发送。
                if text.split()[0] in ("/memory", "/forget"):
                    print("已移除跨对话设置，这条命令未发送给模型。")
                    continue
                if text == "/resume" and not session.active():
                    print("没有中断的任务，直接输入问题即可继续聊天。")
                    continue
                try:
                    print("助手 >", run_request(None if text == "/resume" else text, model, **options))
                except AgentError as exc:
                    print(f"本轮停止：{exc}")
                    if session.active():
                        print("输入 /resume 续跑，或 /exit 退出。")
        else:
            text = args.offline if offline else args.live
            print("助手 >", run_request(text, model, **options))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已中断。持久化会话可重启后用 /resume 续跑未完成任务。")
    except (AgentError, sqlite3.Error, ValueError) as exc:
        raise SystemExit(f"本轮停止：{exc}。若有中断，先核实待办状态，再恢复原轮次。")
