from agent import run_turn
from scenarios import shop


def run_shop(text, model, **options):
    return run_turn(text, model, registry=shop.build_registry(), system_prompt=shop.PROMPT, **options)
