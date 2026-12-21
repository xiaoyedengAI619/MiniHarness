import argparse

from agent import AgentError, run_turn
from llm import make_live_model
from scenarios import shop, device

SCENARIOS = {'shop': shop, 'device': device}


def main():
    parser = argparse.ArgumentParser(description="MiniHarness · 工具调用演示")
    parser.add_argument("--live", metavar="问题", help="使用真实 DeepSeek 接口，可能产生费用")
    parser.add_argument("--steps", type=int, default=8, help="单轮模型请求上限")
    parser.add_argument("--scenario", choices=SCENARIOS, default="shop")
    args = parser.parse_args()
    scenario = SCENARIOS[args.scenario]
    registry = scenario.build_registry()
    if args.live is None:
        print("离线演示 · 模型响应为预设，查询和计算由 Python 执行")
        model = scenario.demo_model
        questions = scenario.QUESTIONS
    else:
        model = make_live_model()
        questions = [args.live]
    for question in questions:
        print(f"\n用户 > {question}")
        answer = run_turn(question, model, registry=registry, system_prompt=scenario.PROMPT,
                          max_steps=args.steps, trace=print)
        print(f"助手 > {answer}")


if __name__ == "__main__":
    try:
        main()
    except AgentError as exc:
        raise SystemExit(f"本轮停止：{exc}")
