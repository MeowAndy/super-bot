from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from argparse import Namespace
from pathlib import Path

from superbot.control import production_acceptance

WRAPPER_PATH = Path(__file__).resolve().parents[1] / "tools" / "production_acceptance.py"
SPEC = importlib.util.spec_from_file_location("production_acceptance_wrapper", WRAPPER_PATH)
assert SPEC is not None
production_acceptance_wrapper = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(production_acceptance_wrapper)


class ProductionAcceptanceToolTests(unittest.TestCase):
    def test_prepare_creates_persistent_stores_and_merges_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            args = self._args(
                config_dir=str(config_dir),
                owner=[" 10000 "],
                scanner_root=["yunzai=" + str(Path(tmp) / "Yunzai")],
            )

            payload = production_acceptance.prepare(args)

            self.assertTrue(payload["ok"])
            self.assertEqual(payload["artifact_dir"], str(config_dir / "acceptance"))
            self.assertTrue((config_dir / "capabilities.json").exists())
            self.assertTrue((config_dir / "policies.json").exists())
            self.assertTrue((config_dir / "scanners.json").exists())
            self.assertTrue((config_dir / "llm-provider.json").exists())
            policies = json.loads((config_dir / "policies.json").read_text(encoding="utf-8"))
            scanners = json.loads((config_dir / "scanners.json").read_text(encoding="utf-8"))
            self.assertEqual(policies["permissions"]["owners"], ["10000"])
            self.assertIs(policies["permissions"]["high_risk_requires_owner"], True)
            self.assertEqual(scanners["scanners"][0]["framework"], "yunzai")
            self.assertIs(scanners["scanners"][0]["enabled"], True)

    def test_commands_include_production_gate_and_acceptance_checks(self) -> None:
        args = self._args(
            api_token="api-secret",
            onebot_token="ws-secret",
            owner=["10000"],
            scanner=["yunzai"],
            self_id=["10000"],
            framework_root=["yunzai=C:\\bots\\Yunzai"],
            trigger_message="superbot draw kitten",
            qq_group_id="30000",
            qq_user_id="20000",
            expect_capability_id=["yunzai.paint"],
            napcat_action_log="C:\\captures\\napcat-send.jsonl",
            napcat_action_screenshot=["C:\\captures\\napcat-send.png"],
            with_scan=True,
        )

        payload = production_acceptance.commands_payload(args)

        validate = payload["commands"]["validate"]
        start = payload["commands"]["start"]
        smoke = payload["commands"]["smoke"]
        evidence = payload["commands"]["external_evidence"]
        capture_before = payload["commands"]["capture_before"]
        capture_after = payload["commands"]["capture_after"]
        self.assertTrue(validate.startswith("sb run "), validate)
        self.assertIn("--validate-config", validate)
        self.assertIn("--require-production-config", validate)
        self.assertIn("--llm-provider .superbot\\llm-provider.json", validate)
        self.assertNotIn("--scan-on-start", validate)
        self.assertNotIn("superbot-control", validate)
        self.assertNotIn("python -m superbot.control ", validate)
        self.assertTrue(start.startswith("sb run "), start)
        self.assertIn("--scan-on-start", start)
        self.assertIn("--enable-task-orchestrator", start)
        self.assertIn("--llm-provider .superbot\\llm-provider.json", start)
        self.assertNotIn("superbot-control", start)
        self.assertNotIn("python -m superbot.control ", start)
        self.assertIn("--require-high-risk-owner-policy", smoke)
        self.assertIn("--expect-enabled-scanner yunzai", smoke)
        self.assertIn("--expect-onebot-self-id 10000", evidence)
        self.assertIn("--expect-framework-root yunzai=C:\\bots\\Yunzai", evidence)
        self.assertIn("-m superbot.control.external_evidence_capture", capture_before)
        self.assertIn("--output-dir .superbot\\acceptance\\before", capture_before)
        self.assertIn("--baseline-traces .superbot\\acceptance\\before\\traces.json", capture_after)
        self.assertIn("--output-dir .superbot\\acceptance\\after", capture_after)
        self.assertIn("--expect-capability-id yunzai.paint", capture_after)
        self.assertIn('--trigger-message "superbot draw kitten"', capture_after)
        self.assertIn("--qq-group-id 30000", capture_after)
        self.assertIn("--qq-user-id 20000", capture_after)
        self.assertIn("--napcat-action-log C:\\captures\\napcat-send.jsonl", capture_after)
        self.assertIn("--baseline-napcat-action-log .superbot\\acceptance\\before\\napcat-action-log.baseline.jsonl", capture_after)
        self.assertIn("--napcat-action-screenshot C:\\captures\\napcat-send.png", capture_after)
        self.assertIn("--wait-for-capture-ok", capture_after)
        self.assertIn("--wait-deadline 30", capture_after)
        self.assertIn("--wait-interval 2", capture_after)
        self.assertIn("--run-gate", capture_after)
        artifact_commands = payload["artifact_commands"]
        self.assertTrue(artifact_commands["preflight"].startswith("superbot-acceptance preflight "), artifact_commands["preflight"])
        self.assertIn("--llm-provider .superbot\\llm-provider.json", artifact_commands["preflight"])
        self.assertIn("--with-scan", artifact_commands["preflight"])
        self.assertIn("--print-json", artifact_commands["preflight"])
        self.assertIn("> .superbot\\acceptance\\preflight.json", artifact_commands["preflight"])
        self.assertIn("> .superbot\\acceptance\\smoke.json", artifact_commands["smoke"])
        self.assertIn("> .superbot\\acceptance\\onebot-smoke.json", artifact_commands["onebot_smoke"])
        self.assertIn("> .superbot\\acceptance\\external-evidence.json", artifact_commands["external_evidence"])
        self.assertIn("> .superbot\\acceptance\\capture-before-result.json", artifact_commands["capture_before"])
        self.assertIn("Copy-Item -LiteralPath C:\\captures\\napcat-send.jsonl", artifact_commands["napcat_action_log_baseline"])
        self.assertIn("-Destination .superbot\\acceptance\\before\\napcat-action-log.baseline.jsonl", artifact_commands["napcat_action_log_baseline"])
        self.assertIn("> .superbot\\acceptance\\capture-after-result.json", artifact_commands["capture_after"])
        self.assertIn("--require-capture-summary", artifact_commands["verify"])
        self.assertIn("--with-scan", artifact_commands["verify"])
        self.assertIn("> .superbot\\acceptance\\verify.json", artifact_commands["verify"])
        steps = payload["acceptance_steps"]
        self.assertTrue(payload["readiness"]["ok"])
        self.assertEqual(payload["readiness_gaps"], [])
        self.assertEqual(payload["stores"]["llm_provider"], ".superbot\\llm-provider.json")
        self.assertEqual(
            [step["name"] for step in steps],
            [
                "preflight",
                "start_service",
                "connect_onebot",
                "smoke",
                "onebot_smoke",
                "external_evidence",
                "capture_before",
                "napcat_action_log_baseline",
                "trigger_qq",
                "capture_after",
                "verify",
            ],
        )
        self.assertEqual([step["order"] for step in steps], list(range(1, len(steps) + 1)))
        step_by_name = {step["name"]: step for step in steps}
        self.assertEqual(step_by_name["connect_onebot"]["data"]["onebot_url"], "ws://127.0.0.1:4612/onebot/v11/ws")
        self.assertIs(step_by_name["connect_onebot"]["data"]["onebot_token_required"], True)
        self.assertEqual(step_by_name["trigger_qq"]["kind"], "manual")
        self.assertEqual(step_by_name["trigger_qq"]["data"]["trigger_message"], "superbot draw kitten")
        self.assertEqual(step_by_name["trigger_qq"]["data"]["qq_group_id"], "30000")
        self.assertEqual(step_by_name["trigger_qq"]["data"]["qq_user_id"], "20000")
        self.assertEqual(step_by_name["trigger_qq"]["data"]["expected_capability_ids"], ["yunzai.paint"])
        self.assertIn("capture-summary.json", step_by_name["capture_after"]["artifacts"]["capture_summary"])
        self.assertIn("wait-attempts.json", step_by_name["capture_after"]["artifacts"]["wait_attempts"])
        self.assertIn("verify.json", step_by_name["verify"]["artifacts"]["verify"])
        self.assertEqual(payload["artifacts"]["capture_before_result"], ".superbot\\acceptance\\capture-before-result.json")
        self.assertEqual(payload["artifacts"]["capture_after_result"], ".superbot\\acceptance\\capture-after-result.json")
        self.assertEqual(payload["artifacts"]["capture_summary"], ".superbot\\acceptance\\after\\capture-summary.json")
        self.assertEqual(payload["artifacts"]["wait_attempts"], ".superbot\\acceptance\\after\\wait-attempts.json")
        self.assertEqual(payload["artifacts"]["napcat_action_log_baseline"], ".superbot\\acceptance\\before\\napcat-action-log.baseline.jsonl")
        self.assertEqual(payload["artifacts"]["verify"], ".superbot\\acceptance\\verify.json")

    def test_commands_report_missing_production_acceptance_inputs(self) -> None:
        payload = production_acceptance.commands_payload(self._args())

        gap_ids = {gap["id"] for gap in payload["readiness_gaps"]}
        self.assertFalse(payload["readiness"]["ok"])
        self.assertEqual(
            gap_ids,
            {
                "self_id",
                "framework_root",
                "trigger_message",
                "qq_target",
                "napcat_action_log",
            },
        )
        self.assertEqual(payload["readiness"]["gaps"], payload["readiness_gaps"])
        self.assertIn("最终验收", json.dumps(payload["readiness_gaps"], ensure_ascii=False))
        self.assertIn("commands", payload)
        self.assertIn("artifact_commands", payload)

    def test_preflight_executes_sb_run_module_path_without_requiring_console_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            args = self._args(
                config_dir=str(config_dir),
                api_token="api-secret",
                onebot_token="ws-secret",
                scanner_root=["yunzai=" + str(Path(tmp) / "Yunzai")],
                python=sys.executable,
            )
            completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout='{"ok": true}\n',
                stderr="",
            )

            with mock.patch.object(production_acceptance.subprocess, "run", return_value=completed) as run:
                payload = production_acceptance.run_preflight(args)

        command = run.call_args.args[0]
        self.assertTrue(payload["ok"])
        self.assertEqual(command[:4], [sys.executable, "-m", "superbot.cli", "run"])
        self.assertIn("--validate-config", command)
        self.assertIn("--require-production-config", command)
        self.assertNotIn("--scan-on-start", command)

    def test_preflight_with_scan_runs_scan_once_before_validation_and_writes_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            args = self._args(
                config_dir=str(config_dir),
                api_token="api-secret",
                onebot_token="ws-secret",
                scanner_root=["yunzai=" + str(Path(tmp) / "Yunzai")],
                python=sys.executable,
                with_scan=True,
            )
            scan_completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout='{"scans": [{"framework": "yunzai", "error": ""}]}\n',
                stderr="",
            )
            validation_completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout='{"ok": true}\n',
                stderr="",
            )

            with mock.patch.object(
                production_acceptance.subprocess,
                "run",
                side_effect=[scan_completed, validation_completed],
            ) as run:
                payload = production_acceptance.run_preflight(args)

            scan_command = run.call_args_list[0].args[0]
            validation_command = run.call_args_list[1].args[0]
            scan_artifact = config_dir / "acceptance" / "scan.json"
            saved_scan = json.loads(scan_artifact.read_text(encoding="utf-8"))
            self.assertTrue(payload["ok"])
            self.assertEqual(scan_command[:4], [sys.executable, "-m", "superbot.cli", "run"])
            self.assertIn("--scan-once", scan_command)
            self.assertNotIn("--validate-config", scan_command)
            self.assertIn("--validate-config", validation_command)
            self.assertTrue(payload["scan"]["ok"])
            self.assertEqual(payload["scan"]["artifact"], str(scan_artifact))
            self.assertEqual(saved_scan["scans"][0]["framework"], "yunzai")
            self.assertEqual(saved_scan["scan"]["scans"][0]["framework"], "yunzai")

    def test_preflight_with_scan_error_fails_even_when_validation_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            args = self._args(
                config_dir=str(config_dir),
                api_token="api-secret",
                onebot_token="ws-secret",
                with_scan=True,
            )
            scan_completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout='{"scans": [{"framework": "yunzai", "error": "boom"}]}\n',
                stderr="",
            )
            validation_completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout='{"ok": true}\n',
                stderr="",
            )

            with mock.patch.object(
                production_acceptance.subprocess,
                "run",
                side_effect=[scan_completed, validation_completed],
            ):
                payload = production_acceptance.run_preflight(args)

            saved_scan = json.loads((config_dir / "acceptance" / "scan.json").read_text(encoding="utf-8"))
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["returncode"], 2)
            self.assertFalse(payload["scan"]["ok"])
            self.assertFalse(saved_scan["ok"])
            self.assertEqual(payload["validation"], {"ok": True})

    def test_preflight_requires_machine_readable_validation_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self._args(config_dir=str(Path(tmp) / ".superbot"), python=sys.executable)
            completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="validation passed\n",
                stderr="",
            )

            with mock.patch.object(production_acceptance.subprocess, "run", return_value=completed):
                payload = production_acceptance.run_preflight(args)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["validation_parse_error"], "validation stdout is not JSON")
        self.assertEqual(payload["validation"]["error"], "validation stdout is not JSON")

    def test_verify_acceptance_artifacts_passes_when_required_outputs_are_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                encoding = "utf-8-sig" if filename == "preflight.json" else "utf-8"
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding=encoding)
            (artifact_dir / "capture-before-result.json").write_text(
                json.dumps({"ok": True, "summary": {"capture_ok": True, "capture_failures": []}}) + "\n",
                encoding="utf-8",
            )
            capture_summary = {
                "capture_ok": True,
                "capture_failures": [],
                "trigger": {
                    "message": "superbot draw kitten",
                    "qq_group_id": "30000",
                    "qq_user_id": "20000",
                    "napcat_action_log": "C:\\captures\\napcat-send.jsonl",
                    "napcat_action_screenshots": ["C:\\captures\\napcat-send.png"],
                },
                "checks": {
                    "new_dispatch_traces_present": True,
                    "new_send_trace_candidates_present": True,
                    "new_bridge_trace_command_rendered": True,
                    "new_bridge_trace_capability_present": True,
                    "new_delivery_trace_target_matches_trigger": True,
                    "new_same_dispatch_id_closed_loop": True,
                    "napcat_action_log_exists": True,
                    "napcat_action_log_readable": True,
                    "napcat_send_action_present": True,
                    "napcat_send_action_success_present": True,
                    "napcat_send_action_target_matches_trigger": True,
                    "napcat_action_screenshots_exist": True,
                    "napcat_action_screenshots_are_files": True,
                    "napcat_action_screenshots_non_empty": True,
                },
                "required_checks": [
                    {"name": "new_dispatch_traces_present", "ok": True},
                    {"name": "new_send_trace_candidates_present", "ok": True},
                    {"name": "new_bridge_trace_command_rendered", "ok": True},
                    {"name": "new_bridge_trace_capability_present", "ok": True},
                    {"name": "new_delivery_trace_target_matches_trigger", "ok": True},
                    {"name": "new_same_dispatch_id_closed_loop", "ok": True},
                    {"name": "napcat_action_log_exists", "ok": True},
                    {"name": "napcat_action_log_readable", "ok": True},
                    {"name": "napcat_send_action_present", "ok": True},
                    {"name": "napcat_send_action_success_present", "ok": True},
                    {"name": "napcat_send_action_target_matches_trigger", "ok": True},
                    {"name": "napcat_action_screenshots_exist", "ok": True},
                    {"name": "napcat_action_screenshots_are_files", "ok": True},
                    {"name": "napcat_action_screenshots_non_empty", "ok": True},
                ],
                "gate_result": {
                    "ok": True,
                    "returncode": 0,
                    "body": {
                        "ok": True,
                        "summary": {"failed": 0},
                        "checks": [{"name": "external", "ok": True}],
                    },
                },
            }
            (artifact_dir / "capture-after-result.json").write_text(
                json.dumps({"ok": True, "summary": capture_summary}) + "\n",
                encoding="utf-8",
            )
            (artifact_dir / "capture-summary.json").write_text(
                json.dumps(capture_summary) + "\n",
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        self.assertTrue(payload["ok"])
        self.assertEqual(payload["summary"]["failed"], 0)
        self.assertIn("capture_summary", payload["artifacts"])
        self.assertIn("capture_before_result", payload["artifacts"])
        self.assertIn("capture_after_result", payload["artifacts"])
        self.assertTrue(all(check["ok"] for check in payload["checks"]))

    def test_verify_acceptance_artifacts_rejects_baseline_log_without_new_send_action(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            capture_summary = {
                "capture_ok": True,
                "capture_failures": [],
                "trigger": {
                    "message": "superbot draw kitten",
                    "qq_group_id": "30000",
                    "napcat_action_log": "C:\\captures\\napcat-send.jsonl",
                    "baseline_napcat_action_log": "C:\\captures\\napcat-before.jsonl",
                },
                "checks": {
                    "new_dispatch_traces_present": True,
                    "new_send_trace_candidates_present": True,
                    "new_bridge_trace_capability_present": True,
                    "new_delivery_trace_target_matches_trigger": True,
                    "new_same_dispatch_id_closed_loop": True,
                    "napcat_action_log_exists": True,
                    "napcat_action_log_readable": True,
                    "napcat_send_action_present": True,
                    "napcat_send_action_success_present": True,
                    "napcat_send_action_target_matches_trigger": True,
                    "napcat_action_log_baseline_exists": True,
                    "napcat_action_log_baseline_readable": True,
                    "new_napcat_send_action_present": False,
                    "new_napcat_send_action_success_present": False,
                    "new_napcat_send_action_target_matches_trigger": False,
                },
                "required_checks": [
                    {"name": "new_dispatch_traces_present", "ok": True},
                    {"name": "new_send_trace_candidates_present", "ok": True},
                    {"name": "new_bridge_trace_capability_present", "ok": True},
                    {"name": "new_delivery_trace_target_matches_trigger", "ok": True},
                    {"name": "new_same_dispatch_id_closed_loop", "ok": True},
                    {"name": "napcat_send_action_present", "ok": True},
                ],
                "gate_result": {
                    "ok": True,
                    "returncode": 0,
                    "body": {"ok": True, "summary": {"failed": 0}, "checks": [{"name": "external", "ok": True}]},
                },
            }
            (artifact_dir / "capture-before-result.json").write_text('{"ok": true}\n', encoding="utf-8")
            (artifact_dir / "capture-after-result.json").write_text(
                json.dumps({"ok": True, "summary": capture_summary}) + "\n",
                encoding="utf-8",
            )
            (artifact_dir / "capture-summary.json").write_text(json.dumps(capture_summary) + "\n", encoding="utf-8")
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:napcat_action_log_baseline_verified", failed)
        self.assertIn("capture_summary:capture-summary.json:napcat_action_log_new_success_verified", failed)
        self.assertIn("capture_summary:capture-summary.json:napcat_action_log_new_target_verified", failed)

    def test_verify_acceptance_artifacts_requires_embedded_gate_result_for_final_capture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            (artifact_dir / "capture-before-result.json").write_text('{"ok": true}\n', encoding="utf-8")
            (artifact_dir / "capture-after-result.json").write_text('{"ok": true}\n', encoding="utf-8")
            (artifact_dir / "capture-summary.json").write_text(
                json.dumps(
                    {
                        "capture_ok": True,
                        "capture_failures": [],
                        "trigger": {
                            "message": "superbot draw kitten",
                            "qq_group_id": "30000",
                            "napcat_action_screenshots": ["C:\\captures\\napcat-send.png"],
                        },
                        "checks": {
                            "new_dispatch_traces_present": True,
                            "new_send_trace_candidates_present": True,
                            "new_bridge_trace_capability_present": True,
                            "new_delivery_trace_target_matches_trigger": True,
                            "new_same_dispatch_id_closed_loop": True,
                            "napcat_action_screenshots_exist": True,
                            "napcat_action_screenshots_are_files": True,
                            "napcat_action_screenshots_non_empty": True,
                        },
                        "required_checks": [
                            {"name": "new_dispatch_traces_present", "ok": True},
                            {"name": "new_send_trace_candidates_present", "ok": True},
                            {"name": "new_bridge_trace_capability_present", "ok": True},
                            {"name": "new_delivery_trace_target_matches_trigger", "ok": True},
                            {"name": "new_same_dispatch_id_closed_loop", "ok": True},
                            {"name": "napcat_action_screenshots_exist", "ok": True},
                            {"name": "napcat_action_screenshots_are_files", "ok": True},
                            {"name": "napcat_action_screenshots_non_empty", "ok": True},
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:gate_result_declared", failed)

    def test_verify_acceptance_artifacts_requires_qq_target_for_declared_trigger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            summary = {
                "capture_ok": True,
                "capture_failures": [],
                "trigger": {
                    "message": "superbot draw kitten",
                    "qq_group_id": "",
                    "qq_user_id": "",
                    "napcat_action_log": "C:\\captures\\napcat-send.jsonl",
                },
                "checks": {
                    "new_dispatch_traces_present": True,
                    "new_send_trace_candidates_present": True,
                    "new_bridge_trace_command_rendered": True,
                    "new_bridge_trace_capability_present": True,
                    "new_delivery_trace_target_matches_trigger": True,
                    "new_same_dispatch_id_closed_loop": True,
                    "napcat_action_log_exists": True,
                    "napcat_action_log_readable": True,
                    "napcat_send_action_present": True,
                    "napcat_send_action_success_present": True,
                    "napcat_send_action_target_matches_trigger": True,
                },
                "required_checks": [
                    {"name": "new_dispatch_traces_present", "ok": True},
                    {"name": "new_send_trace_candidates_present", "ok": True},
                    {"name": "new_bridge_trace_command_rendered", "ok": True},
                    {"name": "new_bridge_trace_capability_present", "ok": True},
                    {"name": "new_delivery_trace_target_matches_trigger", "ok": True},
                    {"name": "new_same_dispatch_id_closed_loop", "ok": True},
                    {"name": "napcat_action_log_exists", "ok": True},
                    {"name": "napcat_action_log_readable", "ok": True},
                    {"name": "napcat_send_action_present", "ok": True},
                    {"name": "napcat_send_action_success_present", "ok": True},
                    {"name": "napcat_send_action_target_matches_trigger", "ok": True},
                ],
                "gate_result": {
                    "ok": True,
                    "returncode": 0,
                    "body": {"ok": True, "summary": {"failed": 0}, "checks": [{"name": "external", "ok": True}]},
                },
            }
            (artifact_dir / "capture-before-result.json").write_text(
                json.dumps({"ok": True, "summary": {"capture_ok": True, "capture_failures": []}}) + "\n",
                encoding="utf-8",
            )
            (artifact_dir / "capture-after-result.json").write_text(
                json.dumps({"ok": True, "summary": summary}) + "\n",
                encoding="utf-8",
            )
            (artifact_dir / "capture-summary.json").write_text(json.dumps(summary) + "\n", encoding="utf-8")
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:trigger_declared", failed)

    def test_verify_acceptance_artifacts_rejects_mismatched_capture_result_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            summary = {
                "capture_ok": True,
                "capture_failures": [],
                "trigger": {
                    "message": "superbot draw kitten",
                    "qq_group_id": "30000",
                    "napcat_action_screenshots": ["C:\\captures\\napcat-send.png"],
                },
                "checks": {
                    "new_dispatch_traces_present": True,
                    "new_send_trace_candidates_present": True,
                    "new_bridge_trace_capability_present": True,
                    "new_delivery_trace_target_matches_trigger": True,
                    "new_same_dispatch_id_closed_loop": True,
                    "napcat_action_screenshots_exist": True,
                    "napcat_action_screenshots_are_files": True,
                    "napcat_action_screenshots_non_empty": True,
                },
                "required_checks": [
                    {"name": "new_dispatch_traces_present", "ok": True},
                    {"name": "new_send_trace_candidates_present", "ok": True},
                    {"name": "new_bridge_trace_capability_present", "ok": True},
                    {"name": "new_delivery_trace_target_matches_trigger", "ok": True},
                    {"name": "new_same_dispatch_id_closed_loop", "ok": True},
                    {"name": "napcat_action_screenshots_exist", "ok": True},
                    {"name": "napcat_action_screenshots_are_files", "ok": True},
                    {"name": "napcat_action_screenshots_non_empty", "ok": True},
                ],
                "gate_result": {
                    "ok": True,
                    "returncode": 0,
                    "body": {"ok": True, "summary": {"failed": 0}, "checks": [{"name": "external", "ok": True}]},
                },
            }
            embedded_summary = dict(summary)
            embedded_summary["trigger"] = dict(summary["trigger"], message="superbot stale trigger")
            (artifact_dir / "capture-before-result.json").write_text('{"ok": true}\n', encoding="utf-8")
            (artifact_dir / "capture-after-result.json").write_text(
                json.dumps({"ok": True, "summary": embedded_summary}) + "\n",
                encoding="utf-8",
            )
            (artifact_dir / "capture-summary.json").write_text(json.dumps(summary) + "\n", encoding="utf-8")
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:matches_capture_after_result", failed)

    def test_verify_acceptance_artifacts_rejects_lab_only_outputs_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text(
                    '{"ok": true, "summary": {"failed": 0}, "lab_only": true, "production_evidence": false}\n',
                    encoding="utf-8",
                )
            args = self._args(artifact_dir=str(artifact_dir))

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("preflight:not_lab_only:preflight.json", failed)
        self.assertIn("preflight:not_declared_non_production:preflight.json", failed)

    def test_verify_acceptance_artifacts_requires_napcat_action_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            (artifact_dir / "capture-summary.json").write_text(
                json.dumps(
                    {
                        "capture_ok": True,
                        "capture_failures": [],
                        "trigger": {
                            "message": "superbot draw kitten",
                            "qq_group_id": "30000",
                        },
                        "checks": {
                            "new_dispatch_traces_present": True,
                            "new_send_trace_candidates_present": True,
                            "new_bridge_trace_capability_present": True,
                            "new_delivery_trace_target_matches_trigger": True,
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:napcat_action_evidence_declared", failed)

    def test_verify_acceptance_artifacts_rejects_screenshot_only_napcat_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            (artifact_dir / "capture-summary.json").write_text(
                json.dumps(
                    {
                        "capture_ok": True,
                        "capture_failures": [],
                        "trigger": {
                            "message": "superbot draw kitten",
                            "qq_group_id": "30000",
                            "napcat_action_screenshots": ["C:\\captures\\napcat-send.png"],
                        },
                        "checks": {
                            "new_dispatch_traces_present": True,
                            "new_send_trace_candidates_present": True,
                            "new_bridge_trace_capability_present": True,
                            "new_delivery_trace_target_matches_trigger": True,
                            "new_same_dispatch_id_closed_loop": True,
                            "napcat_action_screenshots_exist": True,
                            "napcat_action_screenshots_are_files": True,
                            "napcat_action_screenshots_non_empty": True,
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:napcat_action_evidence_declared", failed)
        self.assertNotIn("capture_summary:capture-summary.json:napcat_action_screenshots_verified", failed)

    def test_verify_acceptance_artifacts_requires_rendered_bridge_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            capture_summary = {
                "capture_ok": True,
                "capture_failures": [],
                "trigger": {
                    "message": "superbot draw kitten",
                    "qq_group_id": "30000",
                    "napcat_action_log": "C:\\captures\\napcat-send.jsonl",
                },
                "checks": {
                    "new_dispatch_traces_present": True,
                    "new_send_trace_candidates_present": True,
                    "new_bridge_trace_capability_present": True,
                    "new_delivery_trace_target_matches_trigger": True,
                    "new_same_dispatch_id_closed_loop": True,
                    "napcat_action_log_exists": True,
                    "napcat_action_log_readable": True,
                    "napcat_send_action_present": True,
                    "napcat_send_action_success_present": True,
                    "napcat_send_action_target_matches_trigger": True,
                },
                "required_checks": [
                    {"name": "new_dispatch_traces_present", "ok": True},
                    {"name": "new_send_trace_candidates_present", "ok": True},
                    {"name": "new_bridge_trace_capability_present", "ok": True},
                    {"name": "new_delivery_trace_target_matches_trigger", "ok": True},
                    {"name": "new_same_dispatch_id_closed_loop", "ok": True},
                    {"name": "napcat_send_action_present", "ok": True},
                ],
                "gate_result": {
                    "ok": True,
                    "returncode": 0,
                    "body": {
                        "ok": True,
                        "summary": {"failed": 0},
                        "checks": [{"name": "external", "ok": True}],
                    },
                },
            }
            (artifact_dir / "capture-summary.json").write_text(json.dumps(capture_summary) + "\n", encoding="utf-8")
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:bridge_command_rendered", failed)

    def test_verify_acceptance_artifacts_rejects_declared_screenshot_with_failed_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            (artifact_dir / "capture-summary.json").write_text(
                json.dumps(
                    {
                        "capture_ok": True,
                        "capture_failures": [],
                        "trigger": {
                            "message": "superbot draw kitten",
                            "qq_group_id": "30000",
                            "napcat_action_screenshots": ["C:\\captures\\missing.png"],
                        },
                        "checks": {
                            "new_dispatch_traces_present": True,
                            "new_send_trace_candidates_present": True,
                            "new_bridge_trace_capability_present": True,
                            "new_delivery_trace_target_matches_trigger": True,
                            "napcat_action_screenshots_exist": False,
                            "napcat_action_screenshots_are_files": False,
                            "napcat_action_screenshots_non_empty": False,
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:napcat_action_screenshots_verified", failed)

    def test_verify_acceptance_artifacts_rejects_failed_embedded_gate_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            (artifact_dir / "capture-summary.json").write_text(
                json.dumps(
                    {
                        "capture_ok": True,
                        "capture_failures": [],
                        "trigger": {
                            "message": "superbot draw kitten",
                            "qq_group_id": "30000",
                            "napcat_action_screenshots": ["C:\\captures\\napcat-send.png"],
                        },
                        "checks": {
                            "new_dispatch_traces_present": True,
                            "new_send_trace_candidates_present": True,
                            "new_bridge_trace_capability_present": True,
                            "new_delivery_trace_target_matches_trigger": True,
                            "napcat_action_screenshots_exist": True,
                            "napcat_action_screenshots_are_files": True,
                            "napcat_action_screenshots_non_empty": True,
                        },
                        "gate_result": {
                            "ok": False,
                            "returncode": 2,
                            "body": {
                                "ok": False,
                                "summary": {"failed": 1},
                                "checks": [{"name": "external", "ok": False}],
                            },
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:gate_result_ok", failed)
        self.assertIn("capture_summary:capture-summary.json:gate_result_body_ok", failed)

    def test_verify_acceptance_artifacts_fails_on_missing_or_failed_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            (artifact_dir / "preflight.json").write_text('{"ok": true}\n', encoding="utf-8")
            (artifact_dir / "smoke.json").write_text('{"ok": false, "summary": {"failed": 1}}\n', encoding="utf-8")
            (artifact_dir / "onebot-smoke.json").write_text('{"ok": true}\n', encoding="utf-8")
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True, with_scan=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("smoke:ok", failed)
        self.assertIn("scan:exists:scan.json", failed)
        self.assertIn("external_evidence:exists:external-evidence.json", failed)
        self.assertIn("capture_summary:exists:capture-summary.json", failed)

    def test_verify_acceptance_artifacts_rejects_scan_artifact_with_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            (artifact_dir / "scan.json").write_text(
                '{"ok": false, "scans": [{"framework": "yunzai", "error": "missing plugin root"}]}\n',
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir))

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("scan:ok", failed)
        self.assertIn("scan:no_errors", failed)
        self.assertIn("scan", payload["artifacts"])

    def test_verify_acceptance_artifacts_rejects_ok_artifacts_with_failed_summaries_or_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            (artifact_dir / "preflight.json").write_text(
                '{"ok": true, "validation": {"ok": true, "summary": {"errors": 1}}}\n',
                encoding="utf-8",
            )
            (artifact_dir / "smoke.json").write_text(
                '{"ok": true, "summary": {"failed": 1}, "checks": [{"name": "bad", "ok": false}]}\n',
                encoding="utf-8",
            )
            (artifact_dir / "onebot-smoke.json").write_text(
                '{"ok": true, "summary": {"failed": 0}, "checks": [{"name": "ok", "ok": true}]}\n',
                encoding="utf-8",
            )
            (artifact_dir / "external-evidence.json").write_text(
                '{"ok": true, "summary": {"failed": 0}, "checks": [{"name": "ok", "ok": true}]}\n',
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir))

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("preflight:summary_failed_zero", failed)
        self.assertIn("smoke:summary_failed_zero", failed)
        self.assertIn("smoke:checks_all_ok", failed)

    def test_verify_acceptance_artifacts_rejects_capture_summary_without_closed_loop_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "acceptance"
            artifact_dir.mkdir()
            for filename in ("preflight.json", "smoke.json", "onebot-smoke.json", "external-evidence.json"):
                (artifact_dir / filename).write_text('{"ok": true, "summary": {"failed": 0}}\n', encoding="utf-8")
            (artifact_dir / "capture-summary.json").write_text(
                '{"capture_ok": true, "capture_failures": [], "checks": {}}\n',
                encoding="utf-8",
            )
            args = self._args(artifact_dir=str(artifact_dir), require_capture_summary=True)

            payload = production_acceptance.verify_artifacts(args)

        failed = {check["name"] for check in payload["checks"] if not check["ok"]}
        self.assertFalse(payload["ok"])
        self.assertIn("capture_summary:capture-summary.json:trigger_declared", failed)
        self.assertIn("capture_summary:capture-summary.json:capability_trace_closed_loop", failed)
        self.assertIn("capture_summary:capture-summary.json:delivery_target_closed_loop", failed)

    def test_script_can_run_directly_from_tools_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(WRAPPER_PATH),
                    "prepare",
                    "--config-dir",
                    str(config_dir),
                    "--owner",
                    "10000",
                    "--scanner-root",
                    f"yunzai={Path(tmp) / 'Yunzai'}",
                    "--print-json",
                ],
                capture_output=True,
                text=True,
                cwd=str(WRAPPER_PATH.parent),
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            payload = json.loads(completed.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["artifact_dir"], str(config_dir / "acceptance"))
            self.assertTrue((config_dir / "capabilities.json").exists())

    def test_repository_wrapper_exposes_packaged_main(self) -> None:
        self.assertIs(production_acceptance_wrapper.main, production_acceptance.main)

    def _args(self, **overrides: object) -> Namespace:
        defaults = {
            "config_dir": ".superbot",
            "control_host": "127.0.0.1",
            "control_port": 8612,
            "onebot_host": "127.0.0.1",
            "onebot_port": 4612,
            "onebot_path": "/onebot/v11/ws",
            "api_token": "",
            "onebot_token": "",
            "owner": [],
            "scanner": [],
            "scanner_root": [],
            "self_id": [],
            "framework_root": [],
            "trigger_message": "",
            "qq_group_id": "",
            "qq_user_id": "",
            "expect_capability_id": [],
            "napcat_action_log": "",
            "napcat_action_screenshot": [],
            "artifact_dir": ".superbot/acceptance",
            "capture_summary": [],
            "require_capture_summary": False,
            "allow_lab_artifacts": False,
            "with_scan": False,
            "llm_provider": "",
            "python": "python",
            "print_json": False,
        }
        defaults.update(overrides)
        return Namespace(**defaults)


if __name__ == "__main__":
    unittest.main()
