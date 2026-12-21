import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from main import main
from scenarios.shop import demo_model


class ChatTests(unittest.TestCase):
    def chat(self, *inputs, verbose=False):
        argv = ["main.py", "--chat", "--db", ":memory:"]
        if verbose:
            argv.append("--verbose")
        out = io.StringIO()
        with patch("sys.argv", argv), patch("main.make_live_model", return_value=demo_model):
            with patch("builtins.input", side_effect=[*inputs, "/exit"]), redirect_stdout(out):
                main()
        return out.getvalue()

    def test_quiet_by_default(self):
        output = self.chat("17 × 23")
        self.assertIn("391", output)
        self.assertNotIn("[模型请求", output)
        self.assertNotIn("[工具", output)

    def test_resume_after_completed_turn_keeps_chat_open(self):
        output = self.chat("你好", "/resume", "17 × 23")
        self.assertIn("没有中断的任务", output)
        self.assertIn("391", output)

    def test_interrupt_at_prompt(self):
        output = self.chat("你好", KeyboardInterrupt())
        self.assertNotIn("Traceback", output)

    def test_trace_toggle(self):
        output = self.chat("17 × 23", "/trace", "17 × 23", verbose=True)
        self.assertEqual(output.count("391"), 2)
        self.assertEqual(output.count("[工具"), 1)
        self.assertEqual(output.count("[模型请求"), 2)
