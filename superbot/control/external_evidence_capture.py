"""Capture external OneBot/framework evidence from a live super-bot control API.

This helper does not replace ``superbot-evidence``. It saves the surrounding
artifacts that operators need for a real QQ end-to-end acceptance record and
prints the exact gate command to run with the same expectations.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import error, request


CONTROL_GETS = {
    "health": "/health",
    "status": "/api/status",
    "connections": "/api/connections",
    "scanners": "/api/scanners",
    "capabilities": "/api/capabilities",
    "policies": "/api/policies",
    "traces": "/api/traces?redacted=false",
}
CONTROL_POSTS = {"scan_all": "/api/scanners/scan-all"}
DISPATCH_STAGES = {"trigger", "confirmation", "permission", "bridge", "delivery", "dispatch"}
SEND_MARKERS = ("send_group_msg", "send_private_msg", "framework_direct_send", "superbot_send")
NAPCAT_SEND_ACTIONS = ("send_group_msg", "send_private_msg")
COMMAND_PLACEHOLDER_PATTERN = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
MAX_LOG_SAMPLE_LINES = 5
MAX_LOG_SAMPLE_CHARS = 240


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Capture real external super-bot evidence artifacts.")
    parser.add_argument("--control-url", default="http://127.0.0.1:8612", help="Base URL of the control server.")
    parser.add_argument("--api-token", default="", help="Control API token. Defaults to SUPERBOT_API_TOKEN.")
    parser.add_argument("--timeout", type=float, default=5.0, help="Network timeout in seconds.")
    parser.add_argument(
        "--expect-onebot-self-id",
        action="append",
        default=[],
        help="Real NapCat/OneBot self_id expected in /api/connections.",
    )
    parser.add_argument(
        "--expect-framework-root",
        action="append",
        default=[],
        metavar="FRAMEWORK=PATH",
        help="Real framework root expected by superbot-evidence.",
    )
    parser.add_argument("--trigger-message", default="", help="QQ message text sent for the end-to-end dispatch check.")
    parser.add_argument("--qq-group-id", default="", help="QQ group used for the trigger, when applicable.")
    parser.add_argument("--qq-user-id", default="", help="QQ user used for the trigger, when applicable.")
    parser.add_argument(
        "--expect-capability-id",
        action="append",
        default=[],
        help="Capability ID expected in post-trigger dispatch/delivery traces. May repeat.",
    )
    parser.add_argument(
        "--napcat-action-log",
        default="",
        help=(
            "Optional saved NapCat/OneBot action log. JSON/JSONL records are checked for "
            "successful send_group_msg/send_private_msg and trigger target match when IDs are provided."
        ),
    )
    parser.add_argument(
        "--baseline-napcat-action-log",
        default="",
        help=(
            "Optional pre-trigger NapCat/OneBot action log snapshot. When provided, "
            "post-trigger send evidence must be new relative to this baseline."
        ),
    )
    parser.add_argument(
        "--napcat-action-screenshot",
        action="append",
        default=[],
        help=(
            "Optional NapCat/OneBot action screenshot path. May repeat. "
            "Screenshots are checked for existence and recorded as human-review evidence."
        ),
    )
    parser.add_argument(
        "--baseline-traces",
        default="",
        help="Optional pre-trigger traces.json capture. When provided with trigger metadata, dispatch/send evidence must be new.",
    )
    parser.add_argument(
        "--output-dir",
        default="external-evidence-capture",
        help="Directory where JSON snapshots and the report are written.",
    )
    parser.add_argument(
        "--run-gate",
        action="store_true",
        help="Run superbot-evidence after writing the capture artifacts.",
    )
    parser.add_argument(
        "--wait-for-capture-ok",
        action="store_true",
        help="Poll until snapshots and capture-summary checks pass, or until --wait-deadline is reached.",
    )
    parser.add_argument(
        "--wait-deadline",
        type=float,
        default=30.0,
        help="Maximum seconds to wait when --wait-for-capture-ok is used.",
    )
    parser.add_argument(
        "--wait-interval",
        type=float,
        default=2.0,
        help="Seconds between capture attempts when --wait-for-capture-ok is used.",
    )
    parser.add_argument(
        "--allow-workspace-framework-root",
        action="store_true",
        help="Pass through to superbot-evidence for lab captures only.",
    )
    parser.add_argument(
        "--allow-smoke-self-id",
        action="store_true",
        help="Pass through to superbot-evidence for lab captures only.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    result = run(args)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["ok"]:
        raise SystemExit(2)


def run(args: argparse.Namespace) -> dict[str, Any]:
    token = str(args.api_token or os.environ.get("SUPERBOT_API_TOKEN") or "").strip()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    wait_enabled = bool(getattr(args, "wait_for_capture_ok", False))
    wait_deadline = max(0.0, float(getattr(args, "wait_deadline", 30.0) or 0.0))
    wait_interval = max(0.05, float(getattr(args, "wait_interval", 2.0) or 0.0))
    started = time.monotonic()
    deadline = started + wait_deadline
    attempts: list[dict[str, Any]] = []
    snapshots: dict[str, dict[str, Any]] = {}
    summary: dict[str, Any] = {}
    snapshots_ok = False

    while True:
        snapshots, summary, snapshots_ok = _capture_once(args, token, output_dir)
        attempt = {
            "attempt": len(attempts) + 1,
            "generated_at": summary.get("generated_at", ""),
            "snapshots_ok": snapshots_ok,
            "snapshot_failures": [name for name, payload in snapshots.items() if not payload.get("ok")],
            "capture_ok": bool(summary.get("capture_ok")),
            "capture_failures": list(summary.get("capture_failures", [])),
        }
        attempts.append(attempt)
        if not wait_enabled or (snapshots_ok and bool(summary.get("capture_ok"))):
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(wait_interval, remaining))

    if wait_enabled:
        wait_result = {
            "enabled": True,
            "attempts": attempts,
            "attempt_count": len(attempts),
            "deadline_seconds": wait_deadline,
            "interval_seconds": wait_interval,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "satisfied": snapshots_ok and bool(summary.get("capture_ok")),
            "timed_out": not (snapshots_ok and bool(summary.get("capture_ok"))),
        }
        summary["wait"] = wait_result
        _write_json(output_dir / "wait-attempts.json", {"attempts": attempts, **wait_result})
        _write_json(output_dir / "capture-summary.json", summary)

    report = render_report(summary)
    (output_dir / "capture-report.md").write_text(report, encoding="utf-8")

    gate_result: dict[str, Any] | None = None
    if args.run_gate:
        gate_result = _run_gate(args, output_dir)
        _write_json(output_dir / "superbot-evidence.json", gate_result)
        summary["gate_result"] = gate_result
        _write_json(output_dir / "capture-summary.json", summary)

    capture_ok = bool(summary.get("capture_ok"))
    gate_ok = gate_result is None or bool(gate_result.get("ok"))
    return {
        "ok": snapshots_ok and capture_ok and gate_ok,
        "output_dir": str(output_dir),
        "report": str(output_dir / "capture-report.md"),
        "summary": summary,
        **({"wait": summary["wait"]} if wait_enabled else {}),
    }


def _capture_once(
    args: argparse.Namespace,
    token: str,
    output_dir: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], bool]:
    snapshots: dict[str, dict[str, Any]] = {}
    for name, path in CONTROL_GETS.items():
        snapshots[name] = _control_request("GET", args.control_url, path, token, timeout=args.timeout)
    for name, path in CONTROL_POSTS.items():
        snapshots[name] = _control_request("POST", args.control_url, path, token, timeout=args.timeout)

    for name, payload in snapshots.items():
        _write_json(output_dir / f"{name}.json", payload)

    summary = build_summary(
        args,
        snapshots,
        generated_at=datetime.now(timezone.utc).isoformat(),
        gate_command=build_gate_command(args),
    )
    _write_json(output_dir / "capture-summary.json", summary)
    snapshots_ok = all(item.get("ok") for item in snapshots.values())
    return snapshots, summary, snapshots_ok


def build_summary(
    args: argparse.Namespace,
    snapshots: dict[str, dict[str, Any]],
    *,
    generated_at: str,
    gate_command: list[str],
) -> dict[str, Any]:
    connections = _body_list(snapshots.get("connections", {}), "connections")
    scanners = _body_list(snapshots.get("scanners", {}), "scanners")
    scans = _body_list(snapshots.get("scan_all", {}), "scans")
    capabilities = _body_list(snapshots.get("capabilities", {}), "capabilities")
    traces = _body_list(snapshots.get("traces", {}), "traces")
    expected_self_ids = [_normalize(item) for item in args.expect_onebot_self_id if _normalize(item)]
    expected_roots = parse_framework_roots(args.expect_framework_root)
    invalid_expected_roots = invalid_framework_root_expectations(args.expect_framework_root)
    expected_capability_ids = [
        _normalize(item) for item in getattr(args, "expect_capability_id", []) if _normalize(item)
    ]
    scanner_roots = {str(item.get("framework", "")).strip(): str(item.get("root_path", "")).strip() for item in scanners}
    connected_self_ids = [str(item.get("self_id", "")).strip() for item in connections if str(item.get("self_id", "")).strip()]
    baseline_traces = inspect_baseline_traces(str(getattr(args, "baseline_traces", "") or ""))
    baseline_trace_keys = set(baseline_traces["trace_keys"])
    new_traces = [item for item in traces if _trace_identity(item) not in baseline_trace_keys]

    dispatch_traces = [item for item in traces if str(item.get("stage", "")).strip() in DISPATCH_STAGES]
    send_candidates = [item for item in traces if _contains_any(item, SEND_MARKERS)]
    bridge_traces = _traces_for_stage(traces, "bridge")
    delivery_traces = _traces_for_stage(traces, "delivery")
    new_dispatch_traces = [item for item in new_traces if str(item.get("stage", "")).strip() in DISPATCH_STAGES]
    new_send_candidates = [item for item in new_traces if _contains_any(item, SEND_MARKERS)]
    new_bridge_traces = _traces_for_stage(new_traces, "bridge")
    new_delivery_traces = _traces_for_stage(new_traces, "delivery")
    bridge_command_traces = [item for item in bridge_traces if _bridge_trace_has_rendered_command(item)]
    bridge_capability_traces = [item for item in bridge_traces if _trace_capability_id(item)]
    expected_capability_traces = [
        item for item in bridge_capability_traces if _trace_capability_id(item) in expected_capability_ids
    ]
    delivery_target_match_traces = [
        item
        for item in delivery_traces
        if _delivery_trace_target_matches_trigger(
            item,
            qq_group_id=str(getattr(args, "qq_group_id", "") or ""),
            qq_user_id=str(getattr(args, "qq_user_id", "") or ""),
        )
    ]
    new_bridge_command_traces = [item for item in new_bridge_traces if _bridge_trace_has_rendered_command(item)]
    new_bridge_capability_traces = [item for item in new_bridge_traces if _trace_capability_id(item)]
    new_expected_capability_traces = [
        item for item in new_bridge_capability_traces if _trace_capability_id(item) in expected_capability_ids
    ]
    new_delivery_target_match_traces = [
        item
        for item in new_delivery_traces
        if _delivery_trace_target_matches_trigger(
            item,
            qq_group_id=str(getattr(args, "qq_group_id", "") or ""),
            qq_user_id=str(getattr(args, "qq_user_id", "") or ""),
        )
    ]
    closed_loop_dispatch_ids = _closed_loop_dispatch_ids(
        traces,
        expected_capability_ids=expected_capability_ids,
        qq_group_id=str(getattr(args, "qq_group_id", "") or ""),
        qq_user_id=str(getattr(args, "qq_user_id", "") or ""),
    )
    new_closed_loop_dispatch_ids = _closed_loop_dispatch_ids(
        new_traces,
        expected_capability_ids=expected_capability_ids,
        qq_group_id=str(getattr(args, "qq_group_id", "") or ""),
        qq_user_id=str(getattr(args, "qq_user_id", "") or ""),
    )
    scan_by_framework = {str(item.get("framework", "")).strip(): item for item in scans}
    capability_frameworks = sorted({str(item.get("framework", "")).strip() for item in capabilities if item.get("framework")})
    napcat_action_log = inspect_napcat_action_log(
        str(args.napcat_action_log or ""),
        baseline_path=str(getattr(args, "baseline_napcat_action_log", "") or ""),
        qq_group_id=str(args.qq_group_id or ""),
        qq_user_id=str(args.qq_user_id or ""),
    )
    napcat_action_screenshots = inspect_napcat_action_screenshots(
        list(getattr(args, "napcat_action_screenshot", []) or [])
    )

    checks = {
        "expected_self_ids_visible": {
            self_id: self_id in connected_self_ids for self_id in expected_self_ids
        },
        "expected_framework_roots_configured": {
            framework: _same_path(scanner_roots.get(framework, ""), root_path)
            for framework, root_path in expected_roots
        },
        "expected_framework_scan_has_output": {
            framework: _scan_has_output(scan_by_framework.get(framework)) for framework, _root_path in expected_roots
        },
        "expected_framework_roots_valid": {value: False for value in invalid_expected_roots},
        "dispatch_traces_present": bool(dispatch_traces),
        "send_trace_candidates_present": bool(send_candidates),
        "bridge_trace_command_rendered": bool(bridge_command_traces),
        "bridge_trace_capability_present": bool(bridge_capability_traces),
        "expected_capability_trace_present": {
            capability_id: any(_trace_capability_id(item) == capability_id for item in bridge_capability_traces)
            for capability_id in expected_capability_ids
        },
        "delivery_trace_target_matches_trigger": bool(delivery_target_match_traces),
        "baseline_traces_provided": baseline_traces["provided"],
        "baseline_traces_exists": baseline_traces["exists"],
        "baseline_traces_readable": baseline_traces["readable"],
        "new_dispatch_traces_present": bool(new_dispatch_traces),
        "new_send_trace_candidates_present": bool(new_send_candidates),
        "new_bridge_trace_command_rendered": bool(new_bridge_command_traces),
        "new_bridge_trace_capability_present": bool(new_bridge_capability_traces),
        "new_expected_capability_trace_present": {
            capability_id: any(_trace_capability_id(item) == capability_id for item in new_bridge_capability_traces)
            for capability_id in expected_capability_ids
        },
        "new_delivery_trace_target_matches_trigger": bool(new_delivery_target_match_traces),
        "same_dispatch_id_closed_loop": bool(closed_loop_dispatch_ids),
        "new_same_dispatch_id_closed_loop": bool(new_closed_loop_dispatch_ids),
        "napcat_action_log_provided": napcat_action_log["provided"],
        "napcat_action_log_exists": napcat_action_log["exists"],
        "napcat_action_log_readable": napcat_action_log["readable"],
        "napcat_send_action_present": napcat_action_log["send_action_present"],
        "napcat_structured_send_action_present": napcat_action_log["structured_send_action_count"] > 0,
        "napcat_send_action_success_present": napcat_action_log["successful_send_action_count"] > 0,
        "napcat_send_action_target_matches_trigger": napcat_action_log["successful_target_match_count"] > 0,
        "napcat_action_log_baseline_provided": napcat_action_log["baseline_provided"],
        "napcat_action_log_baseline_exists": napcat_action_log["baseline_exists"],
        "napcat_action_log_baseline_readable": napcat_action_log["baseline_readable"],
        "new_napcat_send_action_present": napcat_action_log["new_send_action_present"],
        "new_napcat_send_action_success_present": napcat_action_log["new_successful_send_action_count"] > 0,
        "new_napcat_send_action_target_matches_trigger": napcat_action_log[
            "new_successful_target_match_count"
        ]
        > 0,
        "napcat_action_screenshot_provided": napcat_action_screenshots["provided"],
        "napcat_action_screenshots_exist": napcat_action_screenshots["all_exist"],
        "napcat_action_screenshots_are_files": napcat_action_screenshots["all_files"],
        "napcat_action_screenshots_non_empty": napcat_action_screenshots["all_non_empty"],
    }
    required_checks = build_required_capture_checks(args, expected_self_ids, expected_roots, expected_capability_ids, checks)
    capture_ok = all(check["ok"] for check in required_checks)

    return {
        "generated_at": generated_at,
        "capture_ok": capture_ok,
        "capture_failures": [check["name"] for check in required_checks if not check["ok"]],
        "control_url": str(args.control_url),
        "trigger": {
            "message": str(args.trigger_message or ""),
            "qq_group_id": str(args.qq_group_id or ""),
            "qq_user_id": str(args.qq_user_id or ""),
            "napcat_action_log": str(args.napcat_action_log or ""),
            "baseline_napcat_action_log": str(getattr(args, "baseline_napcat_action_log", "") or ""),
            "napcat_action_screenshots": napcat_action_screenshots["paths"],
        },
        "expected": {
            "onebot_self_ids": expected_self_ids,
            "framework_roots": [{"framework": item[0], "root_path": item[1]} for item in expected_roots],
            "invalid_framework_roots": invalid_expected_roots,
            "capability_ids": expected_capability_ids,
        },
        "observed": {
            "connected_self_ids": connected_self_ids,
            "scanner_roots": scanner_roots,
            "capability_frameworks": capability_frameworks,
            "dispatch_trace_count": len(dispatch_traces),
            "send_trace_candidate_count": len(send_candidates),
            "bridge_trace_count": len(bridge_traces),
            "delivery_trace_count": len(delivery_traces),
            "bridge_command_trace_count": len(bridge_command_traces),
            "bridge_capability_trace_count": len(bridge_capability_traces),
            "expected_capability_trace_count": len(expected_capability_traces),
            "delivery_target_match_trace_count": len(delivery_target_match_traces),
            "baseline_trace_count": baseline_traces["trace_count"],
            "new_trace_count": len(new_traces),
            "new_dispatch_trace_count": len(new_dispatch_traces),
            "new_send_trace_candidate_count": len(new_send_candidates),
            "new_bridge_command_trace_count": len(new_bridge_command_traces),
            "new_bridge_capability_trace_count": len(new_bridge_capability_traces),
            "new_expected_capability_trace_count": len(new_expected_capability_traces),
            "new_delivery_target_match_trace_count": len(new_delivery_target_match_traces),
            "closed_loop_dispatch_ids": closed_loop_dispatch_ids,
            "new_closed_loop_dispatch_ids": new_closed_loop_dispatch_ids,
            "napcat_send_action_count": napcat_action_log["matching_line_count"],
            "napcat_send_actions": napcat_action_log["matched_actions"],
            "napcat_structured_send_action_count": napcat_action_log["structured_send_action_count"],
            "napcat_successful_send_action_count": napcat_action_log["successful_send_action_count"],
            "napcat_target_match_count": napcat_action_log["target_match_count"],
            "napcat_successful_target_match_count": napcat_action_log["successful_target_match_count"],
            "new_napcat_send_action_count": napcat_action_log["new_matching_line_count"],
            "new_napcat_send_actions": napcat_action_log["new_matched_actions"],
            "new_napcat_structured_send_action_count": napcat_action_log["new_structured_send_action_count"],
            "new_napcat_successful_send_action_count": napcat_action_log["new_successful_send_action_count"],
            "new_napcat_target_match_count": napcat_action_log["new_target_match_count"],
            "new_napcat_successful_target_match_count": napcat_action_log["new_successful_target_match_count"],
            "napcat_action_screenshot_count": napcat_action_screenshots["count"],
            "napcat_action_screenshot_valid_count": napcat_action_screenshots["valid_count"],
        },
        "checks": checks,
        "required_checks": required_checks,
        "napcat_action_log_evidence": napcat_action_log,
        "napcat_action_screenshot_evidence": napcat_action_screenshots,
        "baseline_traces_evidence": {
            key: value for key, value in baseline_traces.items() if key != "trace_keys"
        },
        "dispatch_traces": dispatch_traces[-20:],
        "send_trace_candidates": send_candidates[-20:],
        "bridge_trace_commands": [_bridge_trace_command(item) for item in bridge_command_traces[-20:]],
        "delivery_trace_targets": [_delivery_trace_target(item) for item in delivery_target_match_traces[-20:]],
        "new_dispatch_traces": new_dispatch_traces[-20:],
        "new_send_trace_candidates": new_send_candidates[-20:],
        "new_bridge_trace_commands": [_bridge_trace_command(item) for item in new_bridge_command_traces[-20:]],
        "new_delivery_trace_targets": [
            _delivery_trace_target(item) for item in new_delivery_target_match_traces[-20:]
        ],
        "gate_command": gate_command,
        "snapshot_files": sorted(f"{name}.json" for name in snapshots),
    }


def parse_framework_roots(values: list[Any]) -> list[tuple[str, str]]:
    parsed: list[tuple[str, str]] = []
    for raw in values:
        value = _normalize(raw)
        if not value or "=" not in value:
            continue
        framework, root_path = (part.strip() for part in value.split("=", 1))
        if framework and root_path:
            parsed.append((framework, root_path))
    return parsed


def invalid_framework_root_expectations(values: list[Any]) -> list[str]:
    invalid: list[str] = []
    for raw in values:
        value = _normalize(raw)
        if not value:
            continue
        if "=" not in value:
            invalid.append(value)
            continue
        framework, root_path = (part.strip() for part in value.split("=", 1))
        if not framework or not root_path:
            invalid.append(value)
    return invalid


def build_required_capture_checks(
    args: argparse.Namespace,
    expected_self_ids: list[str],
    expected_roots: list[tuple[str, str]],
    expected_capability_ids: list[str],
    checks: dict[str, Any],
) -> list[dict[str, Any]]:
    required: list[dict[str, Any]] = []
    if (
        not expected_self_ids
        and not expected_roots
        and not expected_capability_ids
        and not _trigger_metadata_provided(args)
        and not checks.get("napcat_action_log_provided")
        and not checks.get("napcat_action_screenshot_provided")
    ):
        required.append(
            {
                "name": "external_capture_expectation_declared",
                "ok": False,
                "message": "at least one external capture expectation must be declared",
            }
        )
    if expected_capability_ids and not _trigger_metadata_provided(args):
        required.append(
            {
                "name": "expected_capability_requires_trigger_metadata",
                "ok": False,
                "message": "expected capability trace checks require QQ trigger metadata",
            }
        )
    for value in invalid_framework_root_expectations(getattr(args, "expect_framework_root", [])):
        required.append(
            {
                "name": f"expected_framework_root_valid:{value}",
                "ok": False,
                "message": "expected framework root must use non-empty FRAMEWORK=PATH",
            }
        )
    for self_id in expected_self_ids:
        visible = bool(checks.get("expected_self_ids_visible", {}).get(self_id))
        required.append(
            {
                "name": f"expected_self_id_visible:{self_id}",
                "ok": visible,
                "message": "expected real OneBot self_id is visible in /api/connections",
            }
        )
    for framework, root_path in expected_roots:
        root_configured = bool(checks.get("expected_framework_roots_configured", {}).get(framework))
        scan_has_output = bool(checks.get("expected_framework_scan_has_output", {}).get(framework))
        required.append(
            {
                "name": f"expected_framework_root_configured:{framework}",
                "ok": root_configured,
                "message": "expected framework root matches the enabled scanner configuration",
                "root_path": root_path,
            }
        )
        required.append(
            {
                "name": f"expected_framework_scan_has_output:{framework}",
                "ok": scan_has_output,
                "message": "live scan discovered plugins and learned capabilities for the expected framework",
                "root_path": root_path,
            }
        )
    capability_check_name = (
        "new_expected_capability_trace_present"
        if _trigger_metadata_provided(args) and checks.get("baseline_traces_provided")
        else "expected_capability_trace_present"
    )
    capability_checks = checks.get(capability_check_name, {})
    if not isinstance(capability_checks, dict):
        capability_checks = {}
    for capability_id in expected_capability_ids:
        required.append(
            {
                "name": f"{capability_check_name}:{capability_id}",
                "ok": bool(capability_checks.get(capability_id)),
                "message": "expected capability id is present in post-trigger bridge traces",
            }
        )
    if _trigger_metadata_provided(args):
        if checks.get("baseline_traces_provided"):
            required.extend(
                [
                    {
                        "name": "baseline_traces_exists",
                        "ok": bool(checks.get("baseline_traces_exists")),
                        "message": "pre-trigger traces baseline file exists",
                    },
                    {
                        "name": "baseline_traces_readable",
                        "ok": bool(checks.get("baseline_traces_readable")),
                        "message": "pre-trigger traces baseline file is readable JSON",
                    },
                    {
                        "name": "new_dispatch_traces_present",
                        "ok": bool(checks.get("new_dispatch_traces_present")),
                        "message": "post-trigger capture has dispatch-related traces not present in the baseline",
                    },
                    {
                        "name": "new_send_trace_candidates_present",
                        "ok": bool(checks.get("new_send_trace_candidates_present")),
                        "message": "post-trigger capture has delivery/send traces not present in the baseline",
                    },
                    {
                        "name": "new_bridge_trace_command_rendered",
                        "ok": bool(checks.get("new_bridge_trace_command_rendered")),
                        "message": "post-trigger bridge trace has a rendered command not present in the baseline",
                    },
                    {
                        "name": "new_bridge_trace_capability_present",
                        "ok": bool(checks.get("new_bridge_trace_capability_present")),
                        "message": "post-trigger bridge trace records the selected capability id",
                    },
                    {
                        "name": "new_same_dispatch_id_closed_loop",
                        "ok": bool(checks.get("new_same_dispatch_id_closed_loop")),
                        "message": "post-trigger trigger, bridge, and delivery traces share one dispatch_id",
                    },
                ]
            )
            if _napcat_target_metadata_provided(args):
                required.append(
                    {
                        "name": "new_delivery_trace_target_matches_trigger",
                        "ok": bool(checks.get("new_delivery_trace_target_matches_trigger")),
                        "message": "post-trigger delivery trace target matches the captured QQ group or user",
                    }
                )
        else:
            required.append(
                {
                    "name": "dispatch_traces_present",
                    "ok": bool(checks.get("dispatch_traces_present")),
                    "message": "post-trigger capture has dispatch-related audit traces",
                }
            )
            required.append(
                {
                    "name": "send_trace_candidates_present",
                    "ok": bool(checks.get("send_trace_candidates_present")),
                    "message": "post-trigger capture has delivery/send trace evidence",
                }
            )
            required.append(
                {
                    "name": "bridge_trace_command_rendered",
                    "ok": bool(checks.get("bridge_trace_command_rendered")),
                    "message": "bridge trace has a rendered command without unreplaced placeholders",
                }
            )
            required.append(
                {
                    "name": "bridge_trace_capability_present",
                    "ok": bool(checks.get("bridge_trace_capability_present")),
                    "message": "bridge trace records the selected capability id",
                }
            )
            required.append(
                {
                    "name": "same_dispatch_id_closed_loop",
                    "ok": bool(checks.get("same_dispatch_id_closed_loop")),
                    "message": "trigger, bridge, and delivery traces share one dispatch_id",
                }
            )
            if _napcat_target_metadata_provided(args):
                required.append(
                    {
                        "name": "delivery_trace_target_matches_trigger",
                        "ok": bool(checks.get("delivery_trace_target_matches_trigger")),
                        "message": "delivery trace target matches the captured QQ group or user",
                    }
                )
    if checks.get("napcat_action_log_provided"):
        required.extend(
            [
                {
                    "name": "napcat_action_log_exists",
                    "ok": bool(checks.get("napcat_action_log_exists")),
                    "message": "provided NapCat action log file exists",
                },
                {
                    "name": "napcat_action_log_readable",
                    "ok": bool(checks.get("napcat_action_log_readable")),
                    "message": "provided NapCat action log file is readable",
                },
                {
                    "name": "napcat_send_action_present",
                    "ok": bool(checks.get("napcat_send_action_present")),
                    "message": "provided NapCat action log contains send_group_msg or send_private_msg",
                },
            ]
        )
        if checks.get("napcat_action_log_baseline_provided"):
            required.extend(
                [
                    {
                        "name": "napcat_action_log_baseline_exists",
                        "ok": bool(checks.get("napcat_action_log_baseline_exists")),
                        "message": "pre-trigger NapCat action log baseline file exists",
                    },
                    {
                        "name": "napcat_action_log_baseline_readable",
                        "ok": bool(checks.get("napcat_action_log_baseline_readable")),
                        "message": "pre-trigger NapCat action log baseline file is readable",
                    },
                    {
                        "name": "new_napcat_send_action_present",
                        "ok": bool(checks.get("new_napcat_send_action_present")),
                        "message": "provided NapCat action log contains a send action not present in the baseline",
                    },
                ]
            )
        if checks.get("napcat_structured_send_action_present") or _napcat_target_metadata_provided(args):
            required.append(
                {
                    "name": "napcat_send_action_success_present",
                    "ok": bool(checks.get("napcat_send_action_success_present")),
                    "message": "provided NapCat action log contains a successful send_group_msg or send_private_msg record",
                }
            )
            if checks.get("napcat_action_log_baseline_provided"):
                required.append(
                    {
                        "name": "new_napcat_send_action_success_present",
                        "ok": bool(checks.get("new_napcat_send_action_success_present")),
                        "message": "provided NapCat action log contains a new successful send action",
                    }
                )
        if _napcat_target_metadata_provided(args):
            required.append(
                {
                    "name": "napcat_send_action_target_matches_trigger",
                    "ok": bool(checks.get("napcat_send_action_target_matches_trigger")),
                    "message": "provided NapCat action log send target matches the captured QQ group or user",
                }
            )
            if checks.get("napcat_action_log_baseline_provided"):
                required.append(
                    {
                        "name": "new_napcat_send_action_target_matches_trigger",
                        "ok": bool(checks.get("new_napcat_send_action_target_matches_trigger")),
                        "message": "provided NapCat action log contains a new successful send action for the trigger target",
                    }
                )
    if checks.get("napcat_action_screenshot_provided"):
        required.extend(
            [
                {
                    "name": "napcat_action_screenshots_exist",
                    "ok": bool(checks.get("napcat_action_screenshots_exist")),
                    "message": "provided NapCat action screenshot files exist",
                },
                {
                    "name": "napcat_action_screenshots_are_files",
                    "ok": bool(checks.get("napcat_action_screenshots_are_files")),
                    "message": "provided NapCat action screenshot paths are files",
                },
                {
                    "name": "napcat_action_screenshots_non_empty",
                    "ok": bool(checks.get("napcat_action_screenshots_non_empty")),
                    "message": "provided NapCat action screenshot files are non-empty",
                },
            ]
        )
    return required


def _trigger_metadata_provided(args: argparse.Namespace) -> bool:
    return any(
        _normalize(value)
        for value in (
            getattr(args, "trigger_message", ""),
            getattr(args, "qq_group_id", ""),
            getattr(args, "qq_user_id", ""),
        )
    )


def _napcat_target_metadata_provided(args: argparse.Namespace) -> bool:
    return bool(_normalize(getattr(args, "qq_group_id", "")) or _normalize(getattr(args, "qq_user_id", "")))


def inspect_napcat_action_log(
    path: str,
    *,
    baseline_path: str = "",
    qq_group_id: str = "",
    qq_user_id: str = "",
) -> dict[str, Any]:
    value = _normalize(path)
    baseline_value = _normalize(baseline_path)
    evidence: dict[str, Any] = {
        "path": value,
        "provided": bool(value),
        "exists": False,
        "readable": False,
        "send_action_present": False,
        "matching_line_count": 0,
        "matched_actions": [],
        "structured_record_count": 0,
        "structured_send_action_count": 0,
        "successful_send_action_count": 0,
        "target_match_count": 0,
        "successful_target_match_count": 0,
        "matched_targets": [],
        "baseline_path": baseline_value,
        "baseline_provided": bool(baseline_value),
        "baseline_exists": False,
        "baseline_readable": False,
        "baseline_line_count": 0,
        "baseline_error": "",
        "new_send_action_present": False,
        "new_matching_line_count": 0,
        "new_matched_actions": [],
        "new_structured_send_action_count": 0,
        "new_successful_send_action_count": 0,
        "new_target_match_count": 0,
        "new_successful_target_match_count": 0,
        "new_matched_targets": [],
        "new_sample_lines": [],
        "parse_error_count": 0,
        "parse_errors": [],
        "sample_lines": [],
        "error": "",
    }
    if not value:
        return evidence

    log_path = Path(value).expanduser()
    evidence["exists"] = log_path.exists()
    if not log_path.exists():
        evidence["error"] = "NapCat action log file does not exist."
        return evidence
    if not log_path.is_file():
        evidence["error"] = "NapCat action log path is not a file."
        return evidence

    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        evidence["error"] = str(exc)
        return evidence

    evidence["readable"] = True
    baseline_text = ""
    if baseline_value:
        baseline_log_path = Path(baseline_value).expanduser()
        evidence["baseline_exists"] = baseline_log_path.exists()
        if not baseline_log_path.exists():
            evidence["baseline_error"] = "Baseline NapCat action log file does not exist."
        elif not baseline_log_path.is_file():
            evidence["baseline_error"] = "Baseline NapCat action log path is not a file."
        else:
            try:
                baseline_text = baseline_log_path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                evidence["baseline_error"] = str(exc)
            else:
                evidence["baseline_readable"] = True
                evidence["baseline_line_count"] = len(baseline_text.splitlines())

    matched_actions: set[str] = set()
    matched_targets: list[dict[str, str]] = []
    sample_lines: list[str] = []
    matching_line_count = 0
    structured_records: list[dict[str, Any]] = []
    parse_errors: list[str] = []
    whole_payload = _json_or_none(text.strip()) if text.strip() else None
    if whole_payload is not None:
        structured_records.extend(_iter_dicts(whole_payload))
    lines = text.splitlines() or ([text] if text else [])
    for raw_line in lines:
        line = raw_line.strip()
        lowered = line.casefold()
        actions = [action for action in NAPCAT_SEND_ACTIONS if action in lowered]
        if not actions:
            continue
        matching_line_count += 1
        matched_actions.update(actions)
        if len(sample_lines) < MAX_LOG_SAMPLE_LINES:
            sample_lines.append(_truncate_sample(line))
        if whole_payload is not None:
            continue
        payload = _json_or_none(line)
        if payload is None:
            if line.startswith(("{", "[")) and len(parse_errors) < MAX_LOG_SAMPLE_LINES:
                parse_errors.append(_truncate_sample(line))
            continue
        structured_records.extend(_iter_dicts(payload))

    structured_send_actions = [
        item for item in structured_records if _structured_send_action(item) in NAPCAT_SEND_ACTIONS
    ]
    successful_send_actions = [item for item in structured_send_actions if _structured_send_succeeded(item)]
    target_matches = [
        item
        for item in structured_send_actions
        if _structured_send_target_matches(item, qq_group_id=qq_group_id, qq_user_id=qq_user_id)
    ]
    successful_target_matches = [item for item in target_matches if _structured_send_succeeded(item)]
    for item in target_matches[:MAX_LOG_SAMPLE_LINES]:
        action = _structured_send_action(item)
        target_type, target_id = _structured_send_target(item)
        if action and target_type and target_id:
            matched_targets.append({"action": action, "target_type": target_type, "target_id": target_id})

    evidence["matching_line_count"] = matching_line_count
    evidence["matched_actions"] = sorted(matched_actions)
    evidence["structured_record_count"] = len(structured_records)
    evidence["structured_send_action_count"] = len(structured_send_actions)
    evidence["successful_send_action_count"] = len(successful_send_actions)
    evidence["target_match_count"] = len(target_matches)
    evidence["successful_target_match_count"] = len(successful_target_matches)
    evidence["matched_targets"] = matched_targets
    evidence["parse_error_count"] = len(parse_errors)
    evidence["parse_errors"] = parse_errors
    evidence["sample_lines"] = sample_lines
    evidence["send_action_present"] = bool(matched_actions)
    if evidence["baseline_readable"]:
        evidence.update(
            _new_napcat_action_log_evidence(
                text,
                baseline_text,
                qq_group_id=qq_group_id,
                qq_user_id=qq_user_id,
            )
        )
    return evidence


def _new_napcat_action_log_evidence(
    text: str,
    baseline_text: str,
    *,
    qq_group_id: str = "",
    qq_user_id: str = "",
) -> dict[str, Any]:
    baseline_line_counts = Counter(_send_action_line_identity(line) for line in _send_action_lines(baseline_text))
    new_lines: list[str] = []
    for line in _send_action_lines(text):
        identity = _send_action_line_identity(line)
        if baseline_line_counts[identity] > 0:
            baseline_line_counts[identity] -= 1
            continue
        new_lines.append(line)

    baseline_record_counts = Counter(
        _structured_record_identity(item)
        for item in _structured_records_from_text(baseline_text)
        if _structured_send_action(item) in NAPCAT_SEND_ACTIONS
    )
    new_structured_records: list[dict[str, Any]] = []
    for item in _structured_records_from_text(text):
        if _structured_send_action(item) not in NAPCAT_SEND_ACTIONS:
            continue
        identity = _structured_record_identity(item)
        if baseline_record_counts[identity] > 0:
            baseline_record_counts[identity] -= 1
            continue
        new_structured_records.append(item)

    matched_actions = {
        action
        for line in new_lines
        for action in _napcat_send_actions_in_line(line)
    } | {
        action
        for action in (_structured_send_action(item) for item in new_structured_records)
        if action
    }
    successful_send_actions = [item for item in new_structured_records if _structured_send_succeeded(item)]
    target_matches = [
        item
        for item in new_structured_records
        if _structured_send_target_matches(item, qq_group_id=qq_group_id, qq_user_id=qq_user_id)
    ]
    successful_target_matches = [item for item in target_matches if _structured_send_succeeded(item)]
    matched_targets: list[dict[str, str]] = []
    for item in target_matches[:MAX_LOG_SAMPLE_LINES]:
        action = _structured_send_action(item)
        target_type, target_id = _structured_send_target(item)
        if action and target_type and target_id:
            matched_targets.append({"action": action, "target_type": target_type, "target_id": target_id})

    return {
        "new_send_action_present": bool(matched_actions),
        "new_matching_line_count": len(new_lines),
        "new_matched_actions": sorted(matched_actions),
        "new_structured_send_action_count": len(new_structured_records),
        "new_successful_send_action_count": len(successful_send_actions),
        "new_target_match_count": len(target_matches),
        "new_successful_target_match_count": len(successful_target_matches),
        "new_matched_targets": matched_targets,
        "new_sample_lines": [_truncate_sample(line) for line in new_lines[:MAX_LOG_SAMPLE_LINES]],
    }


def _send_action_lines(text: str) -> list[str]:
    lines = text.splitlines() or ([text] if text else [])
    return [line.strip() for line in lines if _napcat_send_actions_in_line(line.strip())]


def _send_action_line_identity(line: str) -> str:
    return line.strip()


def _napcat_send_actions_in_line(line: str) -> list[str]:
    lowered = line.casefold()
    return [action for action in NAPCAT_SEND_ACTIONS if action in lowered]


def _structured_records_from_text(text: str) -> list[dict[str, Any]]:
    stripped = text.strip()
    structured_records: list[dict[str, Any]] = []
    whole_payload = _json_or_none(stripped) if stripped else None
    if whole_payload is not None:
        structured_records.extend(_iter_dicts(whole_payload))
        return structured_records
    for raw_line in text.splitlines() or ([text] if text else []):
        payload = _json_or_none(raw_line.strip())
        if payload is not None:
            structured_records.extend(_iter_dicts(payload))
    return structured_records


def _structured_record_identity(item: dict[str, Any]) -> str:
    return json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def inspect_napcat_action_screenshots(paths: list[Any]) -> dict[str, Any]:
    normalized = [_normalize(item) for item in paths]
    normalized = [item for item in normalized if item]
    items: list[dict[str, Any]] = []
    for value in normalized:
        screenshot_path = Path(value).expanduser()
        exists = screenshot_path.exists()
        is_file = exists and screenshot_path.is_file()
        size = 0
        error_message = ""
        if is_file:
            try:
                size = screenshot_path.stat().st_size
            except OSError as exc:
                error_message = str(exc)
        item: dict[str, Any] = {
            "path": value,
            "exists": exists,
            "is_file": is_file,
            "non_empty": is_file and size > 0,
            "size": size,
        }
        if error_message:
            item["error"] = error_message
        items.append(item)
    provided = bool(items)
    return {
        "provided": provided,
        "paths": normalized,
        "count": len(items),
        "valid_count": sum(1 for item in items if item["exists"] and item["is_file"] and item["non_empty"]),
        "all_exist": all(item["exists"] for item in items) if provided else False,
        "all_files": all(item["is_file"] for item in items) if provided else False,
        "all_non_empty": all(item["non_empty"] for item in items) if provided else False,
        "items": items,
    }


def inspect_baseline_traces(path: str) -> dict[str, Any]:
    value = _normalize(path)
    evidence: dict[str, Any] = {
        "path": value,
        "provided": bool(value),
        "exists": False,
        "readable": False,
        "trace_count": 0,
        "trace_keys": [],
        "error": "",
    }
    if not value:
        return evidence

    trace_path = Path(value).expanduser()
    evidence["exists"] = trace_path.exists()
    if not trace_path.exists():
        evidence["error"] = "Baseline traces file does not exist."
        return evidence
    if not trace_path.is_file():
        evidence["error"] = "Baseline traces path is not a file."
        return evidence

    try:
        payload = json.loads(trace_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        evidence["error"] = str(exc)
        return evidence

    traces = _extract_trace_items(payload)
    evidence["readable"] = True
    evidence["trace_count"] = len(traces)
    evidence["trace_keys"] = [_trace_identity(item) for item in traces]
    return evidence


def build_gate_command(args: argparse.Namespace) -> list[str]:
    command = [
        "superbot-evidence",
        "--control-url",
        str(args.control_url),
        "--api-token",
        "$env:SUPERBOT_API_TOKEN",
    ]
    for self_id in [_normalize(item) for item in args.expect_onebot_self_id if _normalize(item)]:
        command.extend(["--expect-onebot-self-id", self_id])
    for framework, root_path in parse_framework_roots(args.expect_framework_root):
        command.extend(["--expect-framework-root", f"{framework}={root_path}"])
    if getattr(args, "allow_workspace_framework_root", False):
        command.append("--allow-workspace-framework-root")
    if getattr(args, "allow_smoke_self_id", False):
        command.append("--allow-smoke-self-id")
    return command


def render_report(summary: dict[str, Any]) -> str:
    napcat_evidence = summary.get("napcat_action_log_evidence", {})
    screenshot_evidence = summary.get("napcat_action_screenshot_evidence", {})
    screenshot_paths = screenshot_evidence.get("paths", []) if isinstance(screenshot_evidence, dict) else []
    lines = [
        "# External Evidence Capture",
        "",
        f"- Generated at: `{summary['generated_at']}`",
        f"- Capture gate: `{'pass' if summary.get('capture_ok') else 'fail'}`",
        f"- Control URL: `{summary['control_url']}`",
        f"- QQ trigger message: `{summary['trigger']['message'] or 'not recorded'}`",
        f"- QQ group/user: `{summary['trigger']['qq_group_id'] or '-'} / {summary['trigger']['qq_user_id'] or '-'}`",
        f"- NapCat action log: `{summary['trigger']['napcat_action_log'] or 'not provided'}`",
        f"- Baseline NapCat action log: `{summary['trigger'].get('baseline_napcat_action_log') or 'not provided'}`",
        f"- NapCat action screenshots: `{', '.join(screenshot_paths) or 'not provided'}`",
        "",
        "## Expected",
        "",
        f"- OneBot self_id values: `{', '.join(summary['expected']['onebot_self_ids']) or 'none'}`",
        "- Framework roots:",
    ]
    roots = summary["expected"]["framework_roots"]
    if roots:
        lines.extend(f"  - `{item['framework']}={item['root_path']}`" for item in roots)
    else:
        lines.append("  - `none`")
    lines.append(f"- Capability IDs: `{', '.join(summary['expected'].get('capability_ids', [])) or 'none'}`")
    wait_result = summary.get("wait")
    if isinstance(wait_result, dict) and wait_result.get("enabled"):
        lines.extend(
            [
                f"- Wait attempts: `{wait_result.get('attempt_count', 0)}`",
                f"- Wait satisfied: `{'yes' if wait_result.get('satisfied') else 'no'}`",
            ]
        )
    lines.extend(
        [
            "",
            "## Observed",
            "",
            f"- Connected self_id values: `{', '.join(summary['observed']['connected_self_ids']) or 'none'}`",
            f"- Capability frameworks: `{', '.join(summary['observed']['capability_frameworks']) or 'none'}`",
            f"- Dispatch trace count: `{summary['observed']['dispatch_trace_count']}`",
            f"- send_group_msg/send_private_msg trace candidates: `{summary['observed']['send_trace_candidate_count']}`",
            f"- Bridge trace count: `{summary['observed']['bridge_trace_count']}`",
            f"- Rendered bridge commands: `{summary['observed']['bridge_command_trace_count']}`",
            f"- Bridge capability traces: `{summary['observed']['bridge_capability_trace_count']}`",
            f"- Expected capability traces: `{summary['observed'].get('expected_capability_trace_count', 0)}`",
            f"- Delivery trace count: `{summary['observed']['delivery_trace_count']}`",
            f"- Delivery target matches: `{summary['observed']['delivery_target_match_trace_count']}`",
            f"- Baseline trace count: `{summary['observed']['baseline_trace_count']}`",
            f"- New trace count: `{summary['observed']['new_trace_count']}`",
            f"- New dispatch trace count: `{summary['observed']['new_dispatch_trace_count']}`",
            f"- New send trace candidates: `{summary['observed']['new_send_trace_candidate_count']}`",
            f"- New rendered bridge commands: `{summary['observed']['new_bridge_command_trace_count']}`",
            f"- New expected capability traces: `{summary['observed'].get('new_expected_capability_trace_count', 0)}`",
            f"- New delivery target matches: `{summary['observed']['new_delivery_target_match_trace_count']}`",
            f"- Closed-loop dispatch IDs: `{', '.join(summary['observed'].get('closed_loop_dispatch_ids', [])) or 'none'}`",
            f"- New closed-loop dispatch IDs: `{', '.join(summary['observed'].get('new_closed_loop_dispatch_ids', [])) or 'none'}`",
            f"- NapCat send action log lines: `{summary['observed']['napcat_send_action_count']}`",
            f"- NapCat send actions: `{', '.join(summary['observed']['napcat_send_actions']) or 'none'}`",
            f"- Structured NapCat send actions: `{summary['observed']['napcat_structured_send_action_count']}`",
            f"- Successful NapCat send actions: `{summary['observed']['napcat_successful_send_action_count']}`",
            f"- NapCat send target matches: `{summary['observed']['napcat_target_match_count']}`",
            f"- Successful NapCat target matches: `{summary['observed']['napcat_successful_target_match_count']}`",
            f"- New NapCat send action log lines: `{summary['observed'].get('new_napcat_send_action_count', 0)}`",
            f"- New NapCat send actions: `{', '.join(summary['observed'].get('new_napcat_send_actions', [])) or 'none'}`",
            f"- New successful NapCat send actions: `{summary['observed'].get('new_napcat_successful_send_action_count', 0)}`",
            f"- New successful NapCat target matches: `{summary['observed'].get('new_napcat_successful_target_match_count', 0)}`",
            f"- NapCat action screenshots: `{summary['observed'].get('napcat_action_screenshot_count', 0)}`",
            f"- Valid NapCat action screenshots: `{summary['observed'].get('napcat_action_screenshot_valid_count', 0)}`",
            "",
            "## Required Checks",
            "",
        ]
    )
    required_checks = summary.get("required_checks", [])
    if required_checks:
        for check in required_checks:
            status = "pass" if check.get("ok") else "fail"
            lines.append(f"- `{status}` `{check.get('name')}` - {check.get('message', '')}")
    else:
        lines.append(
            "- `fail` `external_capture_expectation_declared` - no expected self_id, "
            "framework root, trigger, raw log, or screenshot was provided"
        )
    lines.extend(
        [
            "",
            "## Gate Command",
            "",
            "```powershell",
            _powershell_command(summary["gate_command"]),
            "```",
            "",
            "## Acceptance Notes",
            "",
            "- Attach `superbot-evidence.json` from the gate command or run this tool with `--run-gate`.",
            "- Require rendered bridge-command traces, selected capability traces, and delivery target matches for post-trigger captures.",
            "- Attach a NapCat/OneBot action log line or screenshot that shows the matching `send_group_msg` or `send_private_msg` response.",
            "- If a raw action log was provided, require `napcat_send_action_present` to be `true` in `capture-summary.json`.",
            "- If a baseline action log was provided, require the `new_napcat_*` checks to prove the send action is post-trigger evidence.",
            "- If screenshots were provided, require their screenshot checks to pass and keep the files with the JSON artifacts.",
            "- Keep the raw `*.json` files in this directory with the deployment notes.",
        ]
    )
    sample_lines = napcat_evidence.get("sample_lines") if isinstance(napcat_evidence, dict) else None
    if sample_lines:
        lines.extend(["", "## NapCat Action Log Samples", ""])
        lines.extend(f"- `{line}`" for line in sample_lines)
    new_sample_lines = napcat_evidence.get("new_sample_lines") if isinstance(napcat_evidence, dict) else None
    if new_sample_lines:
        lines.extend(["", "## New NapCat Action Log Samples", ""])
        lines.extend(f"- `{line}`" for line in new_sample_lines)
    return "\n".join(lines) + "\n"


def _run_gate(args: argparse.Namespace, output_dir: Path) -> dict[str, Any]:
    token = str(args.api_token or os.environ.get("SUPERBOT_API_TOKEN") or "").strip()
    command = _gate_subprocess_command(args, token)
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        return {"ok": False, "returncode": None, "command": command, "body": {"ok": False, "error": str(exc)}}
    (output_dir / "superbot-evidence.stdout.txt").write_text(completed.stdout, encoding="utf-8")
    (output_dir / "superbot-evidence.stderr.txt").write_text(completed.stderr, encoding="utf-8")
    try:
        body = json.loads(completed.stdout)
    except json.JSONDecodeError:
        body = {"ok": False, "error": "superbot-evidence did not emit JSON"}
    return {
        "ok": completed.returncode == 0 and bool(body.get("ok")),
        "returncode": completed.returncode,
        "command": command,
        "body": body,
    }


def _gate_subprocess_command(args: argparse.Namespace, token: str) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "superbot.control.evidence",
        "--control-url",
        str(args.control_url),
        "--api-token",
        token,
    ]
    for self_id in [_normalize(item) for item in args.expect_onebot_self_id if _normalize(item)]:
        command.extend(["--expect-onebot-self-id", self_id])
    for framework, root_path in parse_framework_roots(args.expect_framework_root):
        command.extend(["--expect-framework-root", f"{framework}={root_path}"])
    if getattr(args, "allow_workspace_framework_root", False):
        command.append("--allow-workspace-framework-root")
    if getattr(args, "allow_smoke_self_id", False):
        command.append("--allow-smoke-self-id")
    return command


def _control_request(method: str, base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
    url = str(base_url).rstrip("/") + path
    data = b"{}" if method == "POST" else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-SuperBot-Token"] = token
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return {"ok": 200 <= response.status < 300, "status": response.status, "body": json.loads(raw)}
    except error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return {"ok": False, "status": exc.code, "body": _json_or_text(raw)}
    except (OSError, TimeoutError) as exc:
        return {"ok": False, "status": None, "error": str(exc)}
    except json.JSONDecodeError as exc:
        return {"ok": False, "status": None, "error": f"invalid JSON response: {exc}"}


def _body_list(response: dict[str, Any], key: str) -> list[dict[str, Any]]:
    body = response.get("body", {})
    if isinstance(body, dict) and isinstance(body.get(key), list):
        return [item for item in body[key] if isinstance(item, dict)]
    return []


def _extract_trace_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    body = payload.get("body")
    if isinstance(body, dict) and isinstance(body.get("traces"), list):
        return [item for item in body["traces"] if isinstance(item, dict)]
    traces = payload.get("traces")
    if isinstance(traces, list):
        return [item for item in traces if isinstance(item, dict)]
    return []


def _traces_for_stage(traces: list[dict[str, Any]], stage: str) -> list[dict[str, Any]]:
    expected = stage.strip().casefold()
    return [item for item in traces if str(item.get("stage", "")).strip().casefold() == expected]


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _json_or_text(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _json_or_none(raw: str) -> Any | None:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _iter_dicts(value: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if isinstance(value, dict):
        items.append(value)
        for child in value.values():
            items.extend(_iter_dicts(child))
    elif isinstance(value, list):
        for child in value:
            items.extend(_iter_dicts(child))
    return items


def _structured_send_action(item: dict[str, Any]) -> str:
    action = _normalize(item.get("action")).casefold()
    if action in NAPCAT_SEND_ACTIONS:
        return action
    return ""


def _structured_send_succeeded(item: dict[str, Any]) -> bool:
    status = item.get("status")
    retcode = item.get("retcode")
    for key in ("data", "response", "result"):
        nested = item.get(key)
        if isinstance(nested, dict):
            status = status if status is not None else nested.get("status")
            retcode = retcode if retcode is not None else nested.get("retcode")
    status_ok = status is None or str(status).strip().casefold() in {"ok", "success", "succeeded"}
    if retcode is None:
        retcode_ok = True
    else:
        try:
            retcode_ok = int(retcode) == 0
        except (TypeError, ValueError):
            retcode_ok = str(retcode).strip() == "0"
    return status_ok and retcode_ok and (status is not None or retcode is not None)


def _structured_send_target_matches(item: dict[str, Any], *, qq_group_id: str, qq_user_id: str) -> bool:
    target_type, target_id = _structured_send_target(item)
    if target_type == "group" and _normalize(qq_group_id):
        return target_id == _normalize(qq_group_id)
    if target_type == "private" and _normalize(qq_user_id):
        return target_id == _normalize(qq_user_id)
    return False


def _structured_send_target(item: dict[str, Any]) -> tuple[str, str]:
    action = _structured_send_action(item)
    params = item.get("params")
    if not isinstance(params, dict):
        params = item.get("data") if isinstance(item.get("data"), dict) else {}
    if action == "send_group_msg":
        return "group", _normalize(_nested_value(item, params, "group_id"))
    if action == "send_private_msg":
        return "private", _normalize(_nested_value(item, params, "user_id"))
    return "", ""


def _nested_value(item: dict[str, Any], params: dict[str, Any], key: str) -> Any:
    if key in params:
        return params.get(key)
    return item.get(key)


def _contains_any(value: Any, markers: tuple[str, ...]) -> bool:
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True).casefold()
    return any(marker.casefold() in serialized for marker in markers)


def _bridge_trace_has_rendered_command(item: dict[str, Any]) -> bool:
    command = _bridge_trace_command(item)
    return bool(command) and COMMAND_PLACEHOLDER_PATTERN.search(command) is None


def _bridge_trace_command(item: dict[str, Any]) -> str:
    data = _trace_data(item)
    payload = data.get("payload")
    candidates = []
    if isinstance(payload, dict):
        candidates.append(payload.get("command"))
    candidates.extend([data.get("command"), item.get("command")])
    for candidate in candidates:
        command = _normalize(candidate)
        if command:
            return command
    return ""


def _trace_capability_id(item: dict[str, Any]) -> str:
    data = _trace_data(item)
    candidates = [
        data.get("capability_id"),
        data.get("target_capability"),
        item.get("capability_id"),
        item.get("target_capability"),
    ]
    for key in ("payload", "output"):
        nested = data.get(key)
        if isinstance(nested, dict):
            candidates.append(nested.get("capability_id"))
            candidates.append(nested.get("target_capability"))
    for candidate in candidates:
        capability_id = _normalize(candidate)
        if capability_id:
            return capability_id
    return ""


def _delivery_trace_target_matches_trigger(item: dict[str, Any], *, qq_group_id: str, qq_user_id: str) -> bool:
    target_type, target_id = _delivery_trace_target_tuple(item)
    if target_type == "group" and _normalize(qq_group_id):
        return target_id == _normalize(qq_group_id)
    if target_type == "private" and _normalize(qq_user_id):
        return target_id == _normalize(qq_user_id)
    return False


def _delivery_trace_target(item: dict[str, Any]) -> dict[str, str]:
    target_type, target_id = _delivery_trace_target_tuple(item)
    if not target_type or not target_id:
        return {}
    if target_type == "group":
        return {"type": "group", "group_id": target_id}
    return {"type": "private", "user_id": target_id}


def _delivery_trace_target_tuple(item: dict[str, Any]) -> tuple[str, str]:
    data = _trace_data(item)
    candidates: list[dict[str, Any]] = [data, item]
    output = data.get("output")
    if isinstance(output, dict):
        candidates.append(output)
        target = output.get("target")
        if isinstance(target, dict):
            candidates.append(target)
    target = data.get("target")
    if isinstance(target, dict):
        candidates.append(target)

    for candidate in candidates:
        target_type, target_id = _target_from_mapping(candidate)
        if target_type and target_id:
            return target_type, target_id
    return "", ""


def _closed_loop_dispatch_ids(
    traces: list[dict[str, Any]],
    *,
    expected_capability_ids: list[str],
    qq_group_id: str,
    qq_user_id: str,
) -> list[str]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in traces:
        dispatch_id = _trace_dispatch_id(item)
        if dispatch_id:
            grouped.setdefault(dispatch_id, []).append(item)

    closed: list[str] = []
    for dispatch_id, items in grouped.items():
        if _dispatch_group_is_closed_loop(
            items,
            expected_capability_ids=expected_capability_ids,
            qq_group_id=qq_group_id,
            qq_user_id=qq_user_id,
        ):
            closed.append(dispatch_id)
    return sorted(closed)


def _dispatch_group_is_closed_loop(
    traces: list[dict[str, Any]],
    *,
    expected_capability_ids: list[str],
    qq_group_id: str,
    qq_user_id: str,
) -> bool:
    stages = {_normalize(item.get("stage")).casefold() for item in traces}
    has_trigger = "trigger" in stages
    has_bridge = "bridge" in stages
    has_delivery = "delivery" in stages
    has_bridge_command = any(
        _normalize(item.get("stage")).casefold() == "bridge" and _bridge_trace_has_rendered_command(item)
        for item in traces
    )
    bridge_capability_ids = [
        _trace_capability_id(item)
        for item in traces
        if _normalize(item.get("stage")).casefold() == "bridge" and _trace_capability_id(item)
    ]
    has_bridge_capability = bool(bridge_capability_ids)
    expected_capability_ok = not expected_capability_ids or any(
        capability_id in expected_capability_ids for capability_id in bridge_capability_ids
    )
    has_send_trace = any(_contains_any(item, SEND_MARKERS) for item in traces)
    target_required = bool(_normalize(qq_group_id) or _normalize(qq_user_id))
    target_ok = not target_required or any(
        _normalize(item.get("stage")).casefold() == "delivery"
        and _delivery_trace_target_matches_trigger(item, qq_group_id=qq_group_id, qq_user_id=qq_user_id)
        for item in traces
    )
    return (
        has_trigger
        and has_bridge
        and has_delivery
        and has_bridge_command
        and has_bridge_capability
        and expected_capability_ok
        and has_send_trace
        and target_ok
    )


def _target_from_mapping(value: dict[str, Any]) -> tuple[str, str]:
    target_type = _normalize(value.get("type")).casefold()
    action = _normalize(value.get("action")).casefold()
    if target_type == "group" or action == "send_group_msg" or value.get("group_id") is not None:
        return "group", _normalize(value.get("group_id"))
    if target_type in {"private", "user"} or action == "send_private_msg" or value.get("user_id") is not None:
        return "private", _normalize(value.get("user_id"))
    return "", ""


def _trace_data(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data")
    return data if isinstance(data, dict) else {}


def _trace_dispatch_id(item: dict[str, Any]) -> str:
    data = _trace_data(item)
    for candidate in (data.get("dispatch_id"), item.get("dispatch_id")):
        dispatch_id = _normalize(candidate)
        if dispatch_id:
            return dispatch_id
    return ""


def _trace_identity(item: dict[str, Any]) -> str:
    trace_id = _normalize(item.get("trace_id"))
    if trace_id:
        return f"id:{trace_id}"
    return "body:" + json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)


def _scan_has_output(scan: dict[str, Any] | None) -> bool:
    if not scan or scan.get("skipped") or scan.get("error"):
        return False
    return _nonnegative_int(scan.get("scanned_plugins")) > 0 and _nonnegative_int(scan.get("learned_capabilities")) > 0


def _same_path(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return os.path.normcase(os.path.abspath(os.path.expanduser(left))) == os.path.normcase(
        os.path.abspath(os.path.expanduser(right))
    )


def _nonnegative_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _normalize(value: Any) -> str:
    return str(value or "").strip()


def _truncate_sample(value: str) -> str:
    if len(value) <= MAX_LOG_SAMPLE_CHARS:
        return value
    return value[: MAX_LOG_SAMPLE_CHARS - 3] + "..."


def _powershell_command(parts: list[str]) -> str:
    return " ".join(_ps_quote(part) for part in parts)


def _ps_quote(value: str) -> str:
    if value == "$env:SUPERBOT_API_TOKEN":
        return value
    if value and all(ch.isalnum() or ch in "-_./:=\\" for ch in value):
        return value
    return "'" + value.replace("'", "''") + "'"


if __name__ == "__main__":
    main(sys.argv[1:])
