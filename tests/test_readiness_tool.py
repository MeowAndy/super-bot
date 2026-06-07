from __future__ import annotations

import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from superbot.control import readiness

WRAPPER_PATH = Path(__file__).resolve().parents[1] / "tools" / "readiness.py"
SPEC = importlib.util.spec_from_file_location("readiness_wrapper", WRAPPER_PATH)
assert SPEC is not None
readiness_wrapper = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(readiness_wrapper)


class ReadinessToolTests(unittest.TestCase):
    def test_readiness_runs_core_checks_entrypoints_lab_and_optional_ws_extra(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            calls: list[list[str]] = []

            def fake_run(command, **kwargs):
                del kwargs
                calls.append([str(part) for part in command])
                if "-m" in command and "wheel" in command:
                    wheel_dir = Path(command[command.index("--wheel-dir") + 1])
                    wheel_dir.mkdir(parents=True, exist_ok=True)
                    (wheel_dir / "super_bot-0.1.0-py3-none-any.whl").write_bytes(b"fake wheel")
                return subprocess.CompletedProcess(args=command, returncode=0, stdout="ok\n", stderr="")

            args = readiness.build_parser().parse_args(
                [
                    "--output-dir",
                    str(Path(tmp) / "readiness"),
                    "--python",
                    "py",
                    "--timeout",
                    "1",
                    "--with-onebot-ws-extra",
                    "--skip-startup-smoke",
                    "--no-clean",
                ]
            )
            with mock.patch.object(readiness.subprocess, "run", side_effect=fake_run):
                payload = readiness.run(args)

        self.assertTrue(payload["ok"], json.dumps(payload, ensure_ascii=False, indent=2))
        self.assertEqual(payload["summary"]["failed"], 0)
        names = {check["name"] for check in payload["checks"]}
        self.assertIn("unit_tests", names)
        self.assertIn("compileall", names)
        self.assertIn("wheel", names)
        self.assertIn("entrypoint_sb_run_validate", names)
        self.assertIn("entrypoint_python_m_superbot_help", names)
        self.assertIn("entrypoint_control_help", names)
        self.assertIn("entrypoint_capture_evidence_help", names)
        self.assertIn("entrypoint_evidence_help", names)
        self.assertIn("entrypoint_lab_acceptance_help", names)
        self.assertIn("entrypoint_readiness_help", names)
        self.assertIn("entrypoint_sb_run_startup_smoke", names)
        self.assertIn("wheel_entrypoint_sb_run_validate", names)
        self.assertIn("wheel_entrypoint_python_m_superbot_help", names)
        self.assertIn("wheel_entrypoint_capture_evidence_help", names)
        self.assertIn("wheel_entrypoint_sb_run_startup_smoke", names)
        self.assertIn("lab_acceptance", names)
        self.assertIn("onebot_ws_extra_tests", names)
        flat_commands = [" ".join(command) for command in calls]
        self.assertTrue(any("-m unittest discover -s tests" in command for command in flat_commands))
        self.assertTrue(any("-m compileall -q superbot tests tools" in command for command in flat_commands))
        self.assertTrue(any("-m pip wheel . --wheel-dir" in command for command in flat_commands))
        self.assertTrue(any("-m superbot.control.lab_acceptance" in command for command in flat_commands))
        self.assertTrue(any("pip install -q" in command and ".whl" in command for command in flat_commands))
        self.assertTrue(any("-e .[onebot-ws]" in command for command in flat_commands))
        self.assertTrue(
            any("sb" in command and "run --api-token readiness-api-token --validate-config" in command for command in flat_commands)
        )

    def test_readiness_fails_when_required_check_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            calls = 0

            def fake_run(command, **kwargs):
                nonlocal calls
                del kwargs
                calls += 1
                return subprocess.CompletedProcess(
                    args=command,
                    returncode=1 if calls == 1 else 0,
                    stdout="",
                    stderr="boom\n",
                )

            args = readiness.build_parser().parse_args(
                [
                    "--output-dir",
                    str(Path(tmp) / "readiness"),
                    "--python",
                    "py",
                    "--skip-wheel",
                    "--skip-entrypoints",
                    "--skip-wheel-entrypoints",
                    "--skip-startup-smoke",
                    "--skip-lab",
                    "--no-clean",
                ]
            )
            with (
                mock.patch.object(readiness.subprocess, "run", side_effect=fake_run),
                mock.patch.object(readiness.importlib.util, "find_spec", return_value=None),
            ):
                payload = readiness.run(args)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["summary"]["failed"], 1)
        failed = [check for check in payload["checks"] if not check["ok"]]
        self.assertEqual(failed[0]["name"], "unit_tests")

    def test_optional_ws_tests_skip_without_dependency_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = readiness.build_parser().parse_args(
                [
                    "--output-dir",
                    str(Path(tmp) / "readiness"),
                    "--skip-tests",
                    "--skip-compileall",
                    "--skip-wheel",
                    "--skip-entrypoints",
                    "--skip-lab",
                    "--no-clean",
                ]
            )
            with mock.patch.object(readiness.importlib.util, "find_spec", return_value=None):
                payload = readiness.run(args)

        self.assertTrue(payload["ok"])
        check = next(item for item in payload["checks"] if item["name"] == "onebot_ws_extra_tests")
        self.assertTrue(check["skipped"])
        self.assertEqual(payload["summary"]["skipped"], len(payload["checks"]))

    def test_repository_wrapper_exposes_packaged_main(self) -> None:
        self.assertIs(readiness_wrapper.main, readiness.main)


if __name__ == "__main__":
    unittest.main()
