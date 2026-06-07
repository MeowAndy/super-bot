import contextlib
import io
import json
import unittest
from unittest import mock

import superbot.control.__main__ as control_cli
import superbot.__main__ as superbot_module
import superbot.cli as sb_cli


class SbCliTests(unittest.TestCase):
    def test_top_level_help_lists_run_command(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), self.assertRaises(SystemExit) as raised:
            sb_cli.main(["--help"])

        self.assertEqual(raised.exception.code, 0)
        output = stdout.getvalue()
        self.assertIn("usage: sb", output)
        self.assertIn("run", output)

    def test_python_m_superbot_delegates_to_sb_cli(self):
        self.assertIs(superbot_module.main, sb_cli.main)

    def test_run_help_reuses_control_options(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), self.assertRaises(SystemExit) as raised:
            sb_cli.main(["run", "--help"])

        self.assertEqual(raised.exception.code, 0)
        output = stdout.getvalue()
        self.assertIn("usage: sb run", output)
        self.assertIn("--host", output)
        self.assertIn("--port", output)
        self.assertIn("--api-token", output)
        self.assertIn("--validate-config", output)
        self.assertIn("--require-production-config", output)
        self.assertIn("--scan-on-start", output)
        self.assertIn("--onebot-ws", output)

    def test_run_forwards_control_arguments(self):
        args = [
            "run",
            "--host",
            "0.0.0.0",
            "--port",
            "8765",
            "--api-token",
            "secret",
            "--onebot-ws",
            "--onebot-path",
            "/onebot",
            "--scan-on-start",
        ]
        with mock.patch.object(sb_cli, "control_main") as control_main:
            sb_cli.main(args)

        control_main.assert_called_once_with(args[1:], prog="sb run")

    def test_unknown_command_errors_clearly(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            sb_cli.main(["launch"])

        self.assertEqual(raised.exception.code, 2)
        self.assertIn("unknown command: launch", stderr.getvalue())

    def test_run_argument_errors_use_sb_run_prog(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            sb_cli.main(["run", "--onebot-ws", "--onebot-path", "missing-leading-slash"])

        self.assertEqual(raised.exception.code, 2)
        message = stderr.getvalue()
        self.assertIn("usage: sb run", message)
        self.assertIn("sb run: error", message)
        self.assertIn("OneBot WebSocket path must start with '/'", message)

    def test_run_require_production_config_weak_gate_exits_2(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), self.assertRaises(SystemExit) as raised:
            sb_cli.main(["run", "--validate-config", "--require-production-config"])

        self.assertEqual(raised.exception.code, 2)
        payload = json.loads(stdout.getvalue())
        self.assertFalse(payload["ok"])
        codes = {item["code"] for item in payload["diagnostics"]}
        self.assertIn("production_control_api_token_required", codes)

    def test_run_validate_config_short_startup_path(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            sb_cli.main(["run", "--port", "0", "--validate-config"])

        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["summary"]["errors"], 0)

    def test_run_starts_control_server_and_stops_on_interrupt(self):
        started = []
        stopped = []
        lifecycle = []

        async def fake_app_startup(app):
            lifecycle.append(("startup", app.started))

        async def fake_app_shutdown(app):
            lifecycle.append(("shutdown", app.started))

        def fake_start(server):
            started.append((server.host, server.port))

        def fake_stop(server):
            stopped.append((server.host, server.port))

        def fake_sleep_forever():
            raise KeyboardInterrupt

        with (
            mock.patch.object(control_cli.SuperBot, "startup", fake_app_startup),
            mock.patch.object(control_cli.SuperBot, "shutdown", fake_app_shutdown),
            mock.patch.object(control_cli.ControlServer, "start", fake_start),
            mock.patch.object(control_cli.ControlServer, "stop", fake_stop),
            mock.patch.object(control_cli, "_sleep_forever", fake_sleep_forever),
        ):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                sb_cli.main(["run", "--host", "127.0.0.1", "--port", "0"])

        self.assertEqual(lifecycle, [("startup", False), ("shutdown", False)])
        self.assertEqual(started, [("127.0.0.1", 0)])
        self.assertEqual(stopped, [("127.0.0.1", 0)])
        self.assertIn("super-bot control listening", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
