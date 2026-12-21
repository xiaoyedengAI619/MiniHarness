import argparse
import json
import sqlite3
from contextlib import closing

from agent import AgentError, run_turn
from llm import make_live_model
from scenarios import shop, device
from session import Session
from todo import register_todo
from tutorial import scenario_tutorial

SCENARIOS = {"shop": shop, "device": device}
RULES = (" 只在用户要求时修改待办。查询状态须用 todo.list（action=list），"
         "以最新回执为准。possible_duplicate 表示未再次写入，请核实意图。")


def main():
    parser = argparse.ArgumentParser(description="MiniHarness · 工具调用与持久会话")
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
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--budget", type=int, default=16000)
    args = parser.parse_args()
    scenario = SCENARIOS[args.scenario]
    registry = scenario.build_registry()
    options = dict(registry=registry, system_prompt=scenario.PROMPT, max_steps=args.steps,
                   budget=args.budget, trace=print)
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
        options.update(session=session, system_prompt=scenario.PROMPT + RULES)
        if args.chat:
            print("真实模型模式，输入 /exit 退出，/resume 恢复本窗口。")
            while True:
                try:
                    text = input("用户 > ").strip()
                except EOFError:
                    return
                if text == "/exit":
                    return
                if text:
                    print("助手 >", run_turn(None if text == "/resume" else text, model, **options))
        else:
            text = args.offline if offline else args.live
            print("助手 >", run_turn(text, model, **options))


if __name__ == "__main__":
    try:
        main()
    except (AgentError, sqlite3.Error, ValueError) as exc:
        raise SystemExit(f"本轮停止：{exc}。若有中断，先核实待办状态，再恢复原轮次。")
