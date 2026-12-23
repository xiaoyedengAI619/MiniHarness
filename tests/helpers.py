from runtime.agent import run_turn
from scenarios import shop


def run_shop(text, model, **options):
    return run_turn(text, model, registry=shop.build_registry(), system_prompt=shop.PROMPT, **options)


def call(args, name="calculator", call_id="c1"):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": args}}


def request(*calls):
    return {"role": "assistant", "content": None, "tool_calls": list(calls)}
