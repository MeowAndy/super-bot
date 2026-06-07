from __future__ import annotations

import argparse
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from superbot.control import external_evidence_capture

WRAPPER_PATH = Path(__file__).resolve().parents[1] / "tools" / "capture_external_evidence.py"
SPEC = importlib.util.spec_from_file_location("capture_external_evidence_wrapper", WRAPPER_PATH)
assert SPEC is not None and SPEC.loader is not None
capture_external_evidence_wrapper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture_external_evidence_wrapper)


class ExternalEvidenceCaptureToolTests(unittest.TestCase):
    def test_summary_links_real_connection_framework_scan_and_dispatch_traces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            napcat_log = Path(tmp) / "napcat-send.jsonl"
            napcat_log.write_text(
                '{"action":"send_group_msg","params":{"group_id":"30000"},"status":"ok"}\n',
                encoding="utf-8",
            )
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=[" 10000 "],
                expect_framework_root=[f" yunzai={root} "],
                expect_capability_id=["yunzai.paint"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log=str(napcat_log),
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )
            snapshots = self._snapshots(root)

            summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )
            report = external_evidence_capture.render_report(summary)

        self.assertEqual(summary["expected"]["onebot_self_ids"], ["10000"])
        self.assertTrue(summary["capture_ok"])
        self.assertEqual(summary["capture_failures"], [])
        self.assertEqual(summary["observed"]["connected_self_ids"], ["10000"])
        self.assertTrue(summary["checks"]["expected_self_ids_visible"]["10000"])
        self.assertTrue(summary["checks"]["expected_framework_roots_configured"]["yunzai"])
        self.assertTrue(summary["checks"]["expected_framework_scan_has_output"]["yunzai"])
        self.assertTrue(summary["checks"]["dispatch_traces_present"])
        self.assertTrue(summary["checks"]["send_trace_candidates_present"])
        self.assertTrue(summary["checks"]["bridge_trace_command_rendered"])
        self.assertTrue(summary["checks"]["bridge_trace_capability_present"])
        self.assertTrue(summary["checks"]["expected_capability_trace_present"]["yunzai.paint"])
        self.assertTrue(summary["checks"]["delivery_trace_target_matches_trigger"])
        self.assertTrue(summary["checks"]["same_dispatch_id_closed_loop"])
        self.assertTrue(summary["checks"]["napcat_action_log_exists"])
        self.assertTrue(summary["checks"]["napcat_action_log_readable"])
        self.assertTrue(summary["checks"]["napcat_send_action_present"])
        self.assertTrue(summary["checks"]["napcat_send_action_success_present"])
        self.assertTrue(summary["checks"]["napcat_send_action_target_matches_trigger"])
        self.assertEqual(summary["observed"]["napcat_send_actions"], ["send_group_msg"])
        self.assertEqual(summary["observed"]["napcat_send_action_count"], 1)
        self.assertEqual(summary["observed"]["napcat_structured_send_action_count"], 1)
        self.assertEqual(summary["observed"]["napcat_successful_send_action_count"], 1)
        self.assertEqual(summary["observed"]["napcat_target_match_count"], 1)
        self.assertEqual(summary["observed"]["napcat_successful_target_match_count"], 1)
        self.assertEqual(summary["observed"]["bridge_command_trace_count"], 1)
        self.assertEqual(summary["observed"]["bridge_capability_trace_count"], 1)
        self.assertEqual(summary["observed"]["expected_capability_trace_count"], 1)
        self.assertEqual(summary["observed"]["delivery_target_match_trace_count"], 1)
        self.assertEqual(summary["observed"]["closed_loop_dispatch_ids"], ["dispatch-1"])
        self.assertEqual(summary["bridge_trace_commands"], ["#draw kitten"])
        self.assertEqual(summary["delivery_trace_targets"], [{"type": "group", "group_id": "30000"}])
        self.assertEqual(
            summary["napcat_action_log_evidence"]["matched_targets"],
            [{"action": "send_group_msg", "target_type": "group", "target_id": "30000"}],
        )
        self.assertEqual(summary["napcat_action_log_evidence"]["sample_lines"][0], '{"action":"send_group_msg","params":{"group_id":"30000"},"status":"ok"}')
        self.assertIn("$env:SUPERBOT_API_TOKEN", report)
        self.assertIn("Capture gate: `pass`", report)
        self.assertIn("`pass` `expected_self_id_visible:10000`", report)
        self.assertIn("NapCat send actions: `send_group_msg`", report)
        self.assertIn("Rendered bridge commands: `1`", report)
        self.assertIn("Delivery target matches: `1`", report)
        self.assertIn("Successful NapCat send actions: `1`", report)
        self.assertNotIn("change-me", report)

    def test_baseline_traces_require_new_post_trigger_trace_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            snapshots = self._snapshots(root)
            baseline = Path(tmp) / "before-traces.json"
            baseline.write_text(
                json.dumps({"body": snapshots["traces"]["body"]}),
                encoding="utf-8",
            )
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                expect_capability_id=["yunzai.paint"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log="",
                baseline_traces=str(baseline),
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            stale_summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

            after_snapshots = self._snapshots(root)
            after_snapshots["traces"]["body"]["traces"].extend(
                [
                    {
                        "trace_id": "after-1",
                        "stage": "trigger",
                        "message": "llm_selected",
                        "data": {"dispatch_id": "dispatch-2", "intent": "paint"},
                    },
                    {
                        "trace_id": "after-2",
                        "stage": "bridge",
                        "message": "built",
                        "data": {
                            "dispatch_id": "dispatch-2",
                            "capability_id": "yunzai.paint",
                            "payload": {
                                "type": "message_command",
                                "command": "#draw kitten",
                                "capability_id": "yunzai.paint",
                                "session": {"group_id": "30000", "user_id": "20000"},
                            },
                        },
                    },
                    {
                        "trace_id": "after-3",
                        "stage": "delivery",
                        "message": "superbot_send",
                        "data": {"dispatch_id": "dispatch-2", "action": "send_group_msg", "group_id": "30000"},
                    },
                ]
            )
            after_summary = external_evidence_capture.build_summary(
                args,
                after_snapshots,
                generated_at="2026-06-06T00:01:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(stale_summary["capture_ok"])
        self.assertTrue(stale_summary["checks"]["baseline_traces_readable"])
        self.assertFalse(stale_summary["checks"]["new_dispatch_traces_present"])
        self.assertFalse(stale_summary["checks"]["new_send_trace_candidates_present"])
        self.assertFalse(stale_summary["checks"]["new_bridge_trace_command_rendered"])
        self.assertFalse(stale_summary["checks"]["new_bridge_trace_capability_present"])
        self.assertFalse(stale_summary["checks"]["new_expected_capability_trace_present"]["yunzai.paint"])
        self.assertFalse(stale_summary["checks"]["new_delivery_trace_target_matches_trigger"])
        self.assertFalse(stale_summary["checks"]["new_same_dispatch_id_closed_loop"])
        self.assertIn("new_dispatch_traces_present", stale_summary["capture_failures"])
        self.assertIn("new_send_trace_candidates_present", stale_summary["capture_failures"])
        self.assertIn("new_bridge_trace_command_rendered", stale_summary["capture_failures"])
        self.assertIn("new_bridge_trace_capability_present", stale_summary["capture_failures"])
        self.assertIn("new_expected_capability_trace_present:yunzai.paint", stale_summary["capture_failures"])
        self.assertIn("new_delivery_trace_target_matches_trigger", stale_summary["capture_failures"])
        self.assertIn("new_same_dispatch_id_closed_loop", stale_summary["capture_failures"])
        self.assertTrue(after_summary["capture_ok"])
        self.assertEqual(after_summary["observed"]["baseline_trace_count"], 3)
        self.assertEqual(after_summary["observed"]["new_dispatch_trace_count"], 3)
        self.assertEqual(after_summary["observed"]["new_send_trace_candidate_count"], 1)
        self.assertEqual(after_summary["observed"]["new_bridge_command_trace_count"], 1)
        self.assertEqual(after_summary["observed"]["new_bridge_capability_trace_count"], 1)
        self.assertEqual(after_summary["observed"]["new_expected_capability_trace_count"], 1)
        self.assertEqual(after_summary["observed"]["new_delivery_target_match_trace_count"], 1)
        self.assertEqual(after_summary["observed"]["new_closed_loop_dispatch_ids"], ["dispatch-2"])
        self.assertEqual(after_summary["capture_failures"], [])

    def test_closed_loop_dispatch_id_requires_real_trigger_bridge_and_delivery_stages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            snapshots = self._snapshots(root)
            baseline = Path(tmp) / "before-traces.json"
            baseline.write_text(json.dumps({"body": snapshots["traces"]["body"]}), encoding="utf-8")
            snapshots["traces"]["body"]["traces"].extend(
                [
                    {
                        "trace_id": "after-bridge",
                        "stage": "bridge",
                        "message": "built",
                        "data": {
                            "dispatch_id": "dispatch-missing-trigger",
                            "capability_id": "yunzai.paint",
                            "payload": {
                                "type": "message_command",
                                "command": "#draw kitten",
                                "capability_id": "yunzai.paint",
                                "session": {"group_id": "30000", "user_id": "20000"},
                            },
                        },
                    },
                    {
                        "trace_id": "after-delivery",
                        "stage": "delivery",
                        "message": "superbot_send",
                        "data": {
                            "dispatch_id": "dispatch-missing-trigger",
                            "action": "send_group_msg",
                            "group_id": "30000",
                        },
                    },
                ]
            )
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                expect_capability_id=["yunzai.paint"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log="",
                baseline_traces=str(baseline),
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:01:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertTrue(summary["checks"]["new_dispatch_traces_present"])
        self.assertTrue(summary["checks"]["new_send_trace_candidates_present"])
        self.assertTrue(summary["checks"]["new_bridge_trace_command_rendered"])
        self.assertTrue(summary["checks"]["new_delivery_trace_target_matches_trigger"])
        self.assertFalse(summary["checks"]["new_same_dispatch_id_closed_loop"])
        self.assertEqual(summary["observed"]["new_closed_loop_dispatch_ids"], [])
        self.assertIn("new_same_dispatch_id_closed_loop", summary["capture_failures"])

    def test_invalid_framework_root_expectation_is_reported_by_helper_summary(self) -> None:
        parsed = external_evidence_capture.parse_framework_roots(["yunzai=C:\\bots\\Yunzai", "", "missing_equals"])
        invalid = external_evidence_capture.invalid_framework_root_expectations(["yunzai=C:\\bots\\Yunzai", "", "missing_equals"])

        self.assertEqual(parsed, [("yunzai", "C:\\bots\\Yunzai")])
        self.assertEqual(invalid, ["missing_equals"])

        args = argparse.Namespace(
            control_url="http://control.test",
            expect_onebot_self_id=[],
            expect_framework_root=["missing_equals"],
            expect_capability_id=[],
            trigger_message="",
            qq_group_id="",
            qq_user_id="",
            napcat_action_log="",
            napcat_action_screenshot=[],
            baseline_traces="",
            allow_workspace_framework_root=False,
            allow_smoke_self_id=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            summary = external_evidence_capture.build_summary(
                args,
                self._snapshots(Path(tmp) / "Yunzai"),
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertIn("missing_equals", summary["expected"]["invalid_framework_roots"])
        self.assertIn("expected_framework_root_valid:missing_equals", summary["capture_failures"])

    def test_repository_wrapper_exposes_packaged_main(self) -> None:
        self.assertIs(capture_external_evidence_wrapper.main, external_evidence_capture.main)

    def test_missing_napcat_action_log_is_reported_without_false_positive(self) -> None:
        missing = str(Path("C:/captures/missing-napcat-log.json"))

        evidence = external_evidence_capture.inspect_napcat_action_log(missing)

        self.assertTrue(evidence["provided"])
        self.assertFalse(evidence["exists"])
        self.assertFalse(evidence["readable"])
        self.assertFalse(evidence["send_action_present"])

    def test_napcat_action_screenshot_is_recorded_as_human_review_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            screenshot = Path(tmp) / "napcat-send.png"
            screenshot.write_bytes(b"png bytes")
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                expect_capability_id=["yunzai.paint"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log="",
                napcat_action_screenshot=[str(screenshot)],
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                self._snapshots(root),
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )
            report = external_evidence_capture.render_report(summary)

        self.assertTrue(summary["capture_ok"])
        self.assertEqual(summary["trigger"]["napcat_action_screenshots"], [str(screenshot)])
        self.assertTrue(summary["checks"]["napcat_action_screenshot_provided"])
        self.assertTrue(summary["checks"]["napcat_action_screenshots_exist"])
        self.assertTrue(summary["checks"]["napcat_action_screenshots_are_files"])
        self.assertTrue(summary["checks"]["napcat_action_screenshots_non_empty"])
        self.assertEqual(summary["observed"]["napcat_action_screenshot_count"], 1)
        self.assertEqual(summary["observed"]["napcat_action_screenshot_valid_count"], 1)
        self.assertIn("napcat_action_screenshots_non_empty", [item["name"] for item in summary["required_checks"]])
        self.assertIn(str(screenshot), report)
        self.assertIn("Valid NapCat action screenshots: `1`", report)

    def test_missing_napcat_action_screenshot_fails_capture_gate_when_declared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            missing = Path(tmp) / "missing-napcat-send.png"
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log="",
                napcat_action_screenshot=[str(missing)],
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                self._snapshots(root),
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertIn("napcat_action_screenshots_exist", summary["capture_failures"])
        self.assertIn("napcat_action_screenshots_are_files", summary["capture_failures"])
        self.assertIn("napcat_action_screenshots_non_empty", summary["capture_failures"])

    def test_structured_napcat_log_must_succeed_and_match_trigger_target_when_declared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            napcat_log = Path(tmp) / "napcat-send.jsonl"
            napcat_log.write_text(
                '{"action":"send_group_msg","params":{"group_id":"99999"},"status":"failed","retcode":1400}\n',
                encoding="utf-8",
            )
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log=str(napcat_log),
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )
            snapshots = self._snapshots(root)
            snapshots["traces"]["body"]["traces"][1]["data"]["payload"]["session"] = {"user_id": "20000"}
            snapshots["traces"]["body"]["traces"][2]["data"]["output"]["target"] = {
                "type": "private",
                "user_id": "20000",
            }

            summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertTrue(summary["checks"]["napcat_send_action_present"])
        self.assertFalse(summary["checks"]["napcat_send_action_success_present"])
        self.assertFalse(summary["checks"]["napcat_send_action_target_matches_trigger"])
        self.assertEqual(summary["observed"]["napcat_structured_send_action_count"], 1)
        self.assertEqual(summary["observed"]["napcat_successful_send_action_count"], 0)
        self.assertEqual(summary["observed"]["napcat_target_match_count"], 0)
        self.assertEqual(summary["observed"]["napcat_successful_target_match_count"], 0)
        self.assertIn("napcat_send_action_success_present", summary["capture_failures"])
        self.assertIn("napcat_send_action_target_matches_trigger", summary["capture_failures"])

    def test_structured_napcat_log_requires_success_and_target_on_same_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            napcat_log = Path(tmp) / "napcat-send.jsonl"
            napcat_log.write_text(
                "\n".join(
                    [
                        '{"action":"send_group_msg","params":{"group_id":"99999"},"status":"ok","retcode":0}',
                        '{"action":"send_group_msg","params":{"group_id":"30000"},"status":"failed","retcode":1400}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log=str(napcat_log),
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )
            snapshots = self._snapshots(root)
            snapshots["traces"]["body"]["traces"][1]["data"]["payload"]["session"] = {"user_id": "20000"}
            snapshots["traces"]["body"]["traces"][2]["data"]["output"]["target"] = {
                "type": "private",
                "user_id": "20000",
            }

            summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertTrue(summary["checks"]["napcat_send_action_success_present"])
        self.assertFalse(summary["checks"]["napcat_send_action_target_matches_trigger"])
        self.assertEqual(summary["observed"]["napcat_successful_send_action_count"], 1)
        self.assertEqual(summary["observed"]["napcat_target_match_count"], 1)
        self.assertEqual(summary["observed"]["napcat_successful_target_match_count"], 0)
        self.assertIn("napcat_send_action_target_matches_trigger", summary["capture_failures"])

    def test_baseline_napcat_log_requires_new_send_action_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            baseline_log = Path(tmp) / "napcat-before.jsonl"
            old_line = '{"action":"send_group_msg","params":{"group_id":"30000"},"status":"ok","retcode":0}'
            new_line = '{"action":"send_group_msg","params":{"group_id":"30000"},"status":"ok","retcode":0,"message_id":42}'
            baseline_log.write_text(old_line + "\n", encoding="utf-8")
            napcat_log = Path(tmp) / "napcat-after.jsonl"
            napcat_log.write_text(old_line + "\n" + new_line + "\n", encoding="utf-8")
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                expect_capability_id=["yunzai.paint"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log=str(napcat_log),
                baseline_napcat_action_log=str(baseline_log),
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                self._snapshots(root),
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertTrue(summary["capture_ok"])
        self.assertTrue(summary["checks"]["napcat_action_log_baseline_exists"])
        self.assertTrue(summary["checks"]["napcat_action_log_baseline_readable"])
        self.assertTrue(summary["checks"]["new_napcat_send_action_present"])
        self.assertTrue(summary["checks"]["new_napcat_send_action_success_present"])
        self.assertTrue(summary["checks"]["new_napcat_send_action_target_matches_trigger"])
        self.assertEqual(summary["observed"]["new_napcat_send_action_count"], 1)
        self.assertEqual(summary["observed"]["new_napcat_structured_send_action_count"], 1)
        self.assertEqual(summary["observed"]["new_napcat_successful_target_match_count"], 1)
        required_names = [item["name"] for item in summary["required_checks"]]
        self.assertIn("new_napcat_send_action_present", required_names)
        self.assertIn("new_napcat_send_action_target_matches_trigger", required_names)

    def test_baseline_napcat_log_rejects_only_old_send_action_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            baseline_log = Path(tmp) / "napcat-before.jsonl"
            old_line = '{"action":"send_group_msg","params":{"group_id":"30000"},"status":"ok","retcode":0}'
            baseline_log.write_text(old_line + "\n", encoding="utf-8")
            napcat_log = Path(tmp) / "napcat-after.jsonl"
            napcat_log.write_text(old_line + "\n", encoding="utf-8")
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                expect_capability_id=["yunzai.paint"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log=str(napcat_log),
                baseline_napcat_action_log=str(baseline_log),
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                self._snapshots(root),
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertTrue(summary["checks"]["napcat_send_action_present"])
        self.assertTrue(summary["checks"]["napcat_send_action_target_matches_trigger"])
        self.assertFalse(summary["checks"]["new_napcat_send_action_present"])
        self.assertFalse(summary["checks"]["new_napcat_send_action_success_present"])
        self.assertFalse(summary["checks"]["new_napcat_send_action_target_matches_trigger"])
        self.assertEqual(summary["observed"]["new_napcat_send_action_count"], 0)
        self.assertIn("new_napcat_send_action_present", summary["capture_failures"])
        self.assertIn("new_napcat_send_action_success_present", summary["capture_failures"])
        self.assertIn("new_napcat_send_action_target_matches_trigger", summary["capture_failures"])

    def test_structured_private_napcat_log_can_match_user_target_from_json_array(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            napcat_log = Path(tmp) / "napcat-send.json"
            napcat_log.write_text(
                json.dumps(
                    [
                        {
                            "action": "send_private_msg",
                            "params": {"user_id": 20000},
                            "retcode": "0",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                trigger_message="superbot help",
                qq_group_id="",
                qq_user_id="20000",
                napcat_action_log=str(napcat_log),
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )
            snapshots = self._snapshots(root)
            snapshots["traces"]["body"]["traces"][1]["data"]["payload"]["session"] = {"user_id": "20000"}
            snapshots["traces"]["body"]["traces"][2]["data"]["output"]["target"] = {
                "type": "private",
                "user_id": "20000",
            }

            summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertTrue(summary["capture_ok"])
        self.assertTrue(summary["checks"]["napcat_send_action_success_present"])
        self.assertTrue(summary["checks"]["napcat_send_action_target_matches_trigger"])
        self.assertEqual(summary["observed"]["napcat_structured_send_action_count"], 1)
        self.assertEqual(summary["observed"]["napcat_successful_target_match_count"], 1)

    def test_summary_fails_capture_gate_when_expected_external_evidence_is_missing(self) -> None:
        args = argparse.Namespace(
            control_url="http://control.test",
            expect_onebot_self_id=["10000"],
            expect_framework_root=["yunzai=C:\\bots\\Yunzai"],
            trigger_message="superbot draw kitten",
            qq_group_id="30000",
            qq_user_id="20000",
            napcat_action_log="C:\\captures\\missing.jsonl",
            allow_workspace_framework_root=False,
            allow_smoke_self_id=False,
        )
        snapshots = {
            "connections": {"ok": True, "status": 200, "body": {"connections": []}},
            "scanners": {"ok": True, "status": 200, "body": {"scanners": []}},
            "scan_all": {"ok": True, "status": 200, "body": {"scans": []}},
            "capabilities": {"ok": True, "status": 200, "body": {"capabilities": []}},
            "traces": {"ok": True, "status": 200, "body": {"traces": []}},
        }

        summary = external_evidence_capture.build_summary(
            args,
            snapshots,
            generated_at="2026-06-06T00:00:00+00:00",
            gate_command=external_evidence_capture.build_gate_command(args),
        )
        report = external_evidence_capture.render_report(summary)

        self.assertFalse(summary["capture_ok"])
        self.assertIn("expected_self_id_visible:10000", summary["capture_failures"])
        self.assertIn("expected_framework_root_configured:yunzai", summary["capture_failures"])
        self.assertIn("expected_framework_scan_has_output:yunzai", summary["capture_failures"])
        self.assertIn("dispatch_traces_present", summary["capture_failures"])
        self.assertIn("send_trace_candidates_present", summary["capture_failures"])
        self.assertIn("bridge_trace_command_rendered", summary["capture_failures"])
        self.assertIn("bridge_trace_capability_present", summary["capture_failures"])
        self.assertIn("delivery_trace_target_matches_trigger", summary["capture_failures"])
        self.assertIn("napcat_action_log_exists", summary["capture_failures"])
        self.assertIn("Capture gate: `fail`", report)

    def test_delivery_trace_target_must_match_declared_trigger_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            snapshots = self._snapshots(root)
            delivery_trace = snapshots["traces"]["body"]["traces"][2]
            delivery_trace["data"]["output"]["target"] = {"type": "group", "group_id": "99999"}
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log="",
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertTrue(summary["checks"]["bridge_trace_command_rendered"])
        self.assertFalse(summary["checks"]["delivery_trace_target_matches_trigger"])
        self.assertIn("delivery_trace_target_matches_trigger", summary["capture_failures"])

    def test_bridge_trace_command_must_be_rendered_without_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            snapshots = self._snapshots(root)
            bridge_trace = snapshots["traces"]["body"]["traces"][1]
            bridge_trace["data"]["payload"]["command"] = "#draw {prompt}"
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                trigger_message="superbot draw kitten",
                qq_group_id="30000",
                qq_user_id="20000",
                napcat_action_log="",
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                snapshots,
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertFalse(summary["checks"]["bridge_trace_command_rendered"])
        self.assertTrue(summary["checks"]["bridge_trace_capability_present"])
        self.assertTrue(summary["checks"]["delivery_trace_target_matches_trigger"])
        self.assertIn("bridge_trace_command_rendered", summary["capture_failures"])

    def test_expected_capability_id_requires_trigger_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=[],
                expect_framework_root=[],
                expect_capability_id=["yunzai.paint"],
                trigger_message="",
                qq_group_id="",
                qq_user_id="",
                napcat_action_log="",
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            summary = external_evidence_capture.build_summary(
                args,
                self._snapshots(root),
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertFalse(summary["capture_ok"])
        self.assertIn("expected_capability_requires_trigger_metadata", summary["capture_failures"])

    def test_empty_capture_expectations_fail_instead_of_looking_like_external_evidence(self) -> None:
        args = argparse.Namespace(
            control_url="http://control.test",
            expect_onebot_self_id=[],
            expect_framework_root=[],
            trigger_message="",
            qq_group_id="",
            qq_user_id="",
            napcat_action_log="",
            baseline_traces="",
            allow_workspace_framework_root=False,
            allow_smoke_self_id=False,
        )
        snapshots = {
            "connections": {"ok": True, "status": 200, "body": {"connections": []}},
            "scanners": {"ok": True, "status": 200, "body": {"scanners": []}},
            "scan_all": {"ok": True, "status": 200, "body": {"scans": []}},
            "capabilities": {"ok": True, "status": 200, "body": {"capabilities": []}},
            "traces": {"ok": True, "status": 200, "body": {"traces": []}},
        }

        summary = external_evidence_capture.build_summary(
            args,
            snapshots,
            generated_at="2026-06-06T00:00:00+00:00",
            gate_command=external_evidence_capture.build_gate_command(args),
        )
        report = external_evidence_capture.render_report(summary)

        self.assertFalse(summary["capture_ok"])
        self.assertIn("external_capture_expectation_declared", summary["capture_failures"])
        self.assertIn("Capture gate: `fail`", report)
        self.assertIn("`fail` `external_capture_expectation_declared`", report)

    def test_pre_trigger_capture_with_declared_external_expectations_can_pass_without_trigger_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            args = argparse.Namespace(
                control_url="http://control.test",
                expect_onebot_self_id=["10000"],
                expect_framework_root=[f"yunzai={root}"],
                trigger_message="",
                qq_group_id="",
                qq_user_id="",
                napcat_action_log="",
                baseline_traces="",
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )
            summary = external_evidence_capture.build_summary(
                args,
                self._snapshots(root),
                generated_at="2026-06-06T00:00:00+00:00",
                gate_command=external_evidence_capture.build_gate_command(args),
            )

        self.assertTrue(summary["capture_ok"])
        self.assertEqual(summary["capture_failures"], [])
        self.assertNotIn("dispatch_traces_present", [check["name"] for check in summary["required_checks"]])

    def test_run_fails_when_snapshots_succeed_but_expected_evidence_is_missing(self) -> None:
        def fake_control_request(method: str, base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
            bodies = {
                "/health": {"ok": True},
                "/api/status": {"ok": True},
                "/api/connections": {"connections": []},
                "/api/scanners": {"scanners": []},
                "/api/capabilities": {"capabilities": []},
                "/api/policies": {"policies": {}},
                "/api/traces?redacted=false": {"traces": []},
                "/api/scanners/scan-all": {"scans": []},
            }
            return {"ok": True, "status": 200, "body": bodies[path]}

        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(
                control_url="http://control.test",
                api_token="secret",
                timeout=0.1,
                expect_onebot_self_id=["10000"],
                expect_framework_root=[],
                trigger_message="",
                qq_group_id="",
                qq_user_id="",
                napcat_action_log="",
                output_dir=str(Path(tmp) / "capture"),
                run_gate=False,
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )
            with patch.object(external_evidence_capture, "_control_request", side_effect=fake_control_request):
                payload = external_evidence_capture.run(args)

        self.assertFalse(payload["ok"])
        self.assertFalse(payload["summary"]["capture_ok"])
        self.assertEqual(payload["summary"]["capture_failures"], ["expected_self_id_visible:10000"])

    def test_run_can_wait_until_capture_evidence_arrives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            output_dir = Path(tmp) / "capture"
            good_snapshots = self._snapshots(root)
            attempts = {"count": 0}

            def fake_control_request(method: str, base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
                del method, base_url, token, timeout
                if path == "/health":
                    attempts["count"] += 1
                    return {"ok": True, "status": 200, "body": {"ok": True}}
                bodies = {
                    "/api/status": {"ok": True},
                    "/api/connections": (
                        {"connections": []}
                        if attempts["count"] == 1
                        else good_snapshots["connections"]["body"]
                    ),
                    "/api/scanners": good_snapshots["scanners"]["body"],
                    "/api/capabilities": good_snapshots["capabilities"]["body"],
                    "/api/policies": {"policies": {}},
                    "/api/traces?redacted=false": good_snapshots["traces"]["body"],
                    "/api/scanners/scan-all": good_snapshots["scan_all"]["body"],
                }
                return {"ok": True, "status": 200, "body": bodies[path]}

            args = argparse.Namespace(
                control_url="http://control.test",
                api_token="secret",
                timeout=0.1,
                expect_onebot_self_id=["10000"],
                expect_framework_root=[],
                expect_capability_id=[],
                trigger_message="",
                qq_group_id="",
                qq_user_id="",
                napcat_action_log="",
                baseline_napcat_action_log="",
                napcat_action_screenshot=[],
                baseline_traces="",
                output_dir=str(output_dir),
                run_gate=False,
                wait_for_capture_ok=True,
                wait_deadline=1.0,
                wait_interval=0.05,
                allow_workspace_framework_root=False,
                allow_smoke_self_id=False,
            )

            with (
                patch.object(external_evidence_capture, "_control_request", side_effect=fake_control_request),
                patch.object(external_evidence_capture.time, "sleep", return_value=None),
            ):
                payload = external_evidence_capture.run(args)

            attempts_payload = json.loads((output_dir / "wait-attempts.json").read_text(encoding="utf-8"))
            summary_payload = json.loads((output_dir / "capture-summary.json").read_text(encoding="utf-8"))

        self.assertTrue(payload["ok"], payload)
        self.assertTrue(payload["summary"]["capture_ok"])
        self.assertEqual(payload["summary"]["capture_failures"], [])
        self.assertEqual(payload["wait"]["attempt_count"], 2)
        self.assertFalse(payload["wait"]["attempts"][0]["capture_ok"])
        self.assertEqual(payload["wait"]["attempts"][0]["capture_failures"], ["expected_self_id_visible:10000"])
        self.assertTrue(payload["wait"]["attempts"][1]["capture_ok"])
        self.assertEqual(attempts_payload["attempt_count"], 2)
        self.assertTrue(summary_payload["wait"]["satisfied"])

    def test_run_gate_uses_current_python_module_entrypoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(
                control_url="http://control.test",
                api_token="api-secret",
                expect_onebot_self_id=["10000"],
                expect_framework_root=["yunzai=C:\\bots\\Yunzai"],
                allow_workspace_framework_root=True,
                allow_smoke_self_id=False,
            )
            completed = subprocess_completed(
                returncode=0,
                stdout='{"ok": true}\n',
                stderr="",
            )

            with patch.object(external_evidence_capture.subprocess, "run", return_value=completed) as run:
                result = external_evidence_capture._run_gate(args, Path(tmp))

        command = run.call_args.args[0]
        self.assertTrue(result["ok"])
        self.assertIn("-m", command)
        self.assertIn("superbot.control.evidence", command)
        self.assertIn("--api-token", command)
        self.assertIn("api-secret", command)
        self.assertIn("--allow-workspace-framework-root", command)

    def _snapshots(self, root: Path) -> dict[str, dict[str, Any]]:
        return {
            "connections": {"ok": True, "status": 200, "body": {"connections": [{"self_id": "10000"}]}},
            "scanners": {
                "ok": True,
                "status": 200,
                "body": {"scanners": [{"framework": "yunzai", "root_path": str(root), "enabled": True}]},
            },
            "scan_all": {
                "ok": True,
                "status": 200,
                "body": {
                    "scans": [
                        {
                            "framework": "yunzai",
                            "scanned_plugins": 2,
                            "learned_capabilities": 1,
                            "error": "",
                            "skipped": False,
                        }
                    ]
                },
            },
            "capabilities": {
                "ok": True,
                "status": 200,
                "body": {"capabilities": [{"capability_id": "yunzai.paint", "framework": "yunzai"}]},
            },
            "traces": {
                "ok": True,
                "status": 200,
                "body": {
                    "traces": [
                        {
                            "stage": "trigger",
                            "message": "prefix_matched",
                            "data": {"dispatch_id": "dispatch-1", "intent": "paint"},
                        },
                        {
                            "stage": "bridge",
                            "message": "built",
                            "data": {
                                "dispatch_id": "dispatch-1",
                                "capability_id": "yunzai.paint",
                                "payload": {
                                    "type": "message_command",
                                    "command": "#draw kitten",
                                    "capability_id": "yunzai.paint",
                                    "session": {"group_id": "30000", "user_id": "20000"},
                                },
                            },
                        },
                        {
                            "stage": "delivery",
                            "message": "framework_direct_send",
                            "data": {
                                "dispatch_id": "dispatch-1",
                                "capability_id": "yunzai.paint",
                                "output": {
                                    "result": "#draw kitten",
                                    "target": {"type": "group", "group_id": "30000"},
                                },
                            },
                        },
                    ]
                },
            },
        }


def subprocess_completed(*, returncode: int, stdout: str, stderr: str) -> object:
    return type("Completed", (), {"returncode": returncode, "stdout": stdout, "stderr": stderr})()


if __name__ == "__main__":
    unittest.main()
