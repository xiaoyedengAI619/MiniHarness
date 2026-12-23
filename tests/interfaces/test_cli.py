import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from main import main
from scenarios.shop import demo_model
from webapp import serve


class ChatTests(unittest.TestCase):
    def test_no_arguments_opens_web(self):
        with patch("sys.argv", ["main.py"]), patch("webapp.serve") as serve:
            main()
        serve.assert_called_once_with(direct=True)

    def test_explicit_scenario_keeps_offline_demo(self):
        with patch("sys.argv", ["main.py", "--scenario", "device"]), redirect_stdout(io.StringIO()) as out:
            main()
        self.assertIn("离线演示", out.getvalue())

    def test_reopen_existing_page_without_starting_server(self):
        with (patch("webapp.already_running", return_value=True), patch("webapp.make_server") as server,
              patch("webapp.webbrowser.open_new_tab") as open_tab, redirect_stdout(io.StringIO())):
            serve()
        server.assert_not_called()
        open_tab.assert_called_once_with("http://127.0.0.1:8765/")

    def test_no_browser_starts_only_server(self):
        with (patch("webapp.make_server") as server, patch("webapp.Thread") as thread,
              redirect_stdout(io.StringIO())):
            serve(browser=False)
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        thread.assert_not_called()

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

    def test_removed_commands_stay_local(self):
        with patch("main.run_request") as run:
            self.chat("/memory 昵称 小灯", "/forget 昵称")
        run.assert_not_called()

    def test_trace_toggle(self):
        output = self.chat("17 × 23", "/trace", "17 × 23", verbose=True)
        self.assertEqual(output.count("391"), 2)
        self.assertEqual(output.count("[工具"), 1)
        self.assertEqual(output.count("[模型请求"), 2)
