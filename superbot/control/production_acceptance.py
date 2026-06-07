"""Prepare and preflight a super-bot production acceptance run.

This helper intentionally delegates production posture checks to the same
``sb run --require-production-config`` path used by production startup. It only
prepares persistent store files and prints repeatable commands for startup and
evidence capture.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


DEFAULT_ARTIFACT_DIR = ".superbot/acceptance"
LAB_METADATA_KEYS = frozenset(("lab_only", "production_evidence", "warning"))
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from superbot.adapters.onebot.v11 import DEFAULT_ONEBOT_V11_WS_PATH, DEFAULT_ONEBOT_V11_WS_PORT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare and preflight super-bot production acceptance.")
    parser.add_argument(
        "action",
        choices=("prepare", "commands", "preflight", "verify"),
        help="prepare stores, print commands, run validation, or verify saved acceptance artifacts.",
    )
    parser.add_argument("--config-dir", default=".superbot", help="Persistent store directory.")
    parser.add_argument(
        "--llm-provider",
        default="",
        help="LLM provider store file. Defaults to CONFIG_DIR/llm-provider.json.",
    )
    parser.add_argument("--control-host", default="127.0.0.1")
    parser.add_argument("--control-port", type=int, default=8612)
    parser.add_argument("--onebot-host", default="127.0.0.1")
    parser.add_argument("--onebot-port", type=int, default=DEFAULT_ONEBOT_V11_WS_PORT)
    parser.add_argument("--onebot-path", default=DEFAULT_ONEBOT_V11_WS_PATH)
    parser.add_argument("--api-token", default="", help="Control API token. Defaults to SUPERBOT_API_TOKEN.")
    parser.add_argument("--onebot-token", default="", help="OneBot WS token. Defaults to SUPERBOT_ONEBOT_TOKEN.")
    parser.add_argument("--owner", action="append", default=[], help="Expected owner QQ/user ID. May repeat.")
    parser.add_argument("--scanner", action="append", default=[], help="Scanner framework name, for example yunzai.")
    parser.add_argument(
        "--scanner-root",
        action="append",
        default=[],
        metavar="FRAMEWORK=PATH",
        help="Scanner root mapping. May repeat.",
    )
    parser.add_argument("--self-id", action="append", default=[], help="Expected real OneBot self_id. May repeat.")
    parser.add_argument(
        "--framework-root",
        action="append",
        default=[],
        metavar="FRAMEWORK=PATH",
        help="Expected real framework root for superbot-evidence. May repeat.",
    )
    parser.add_argument("--trigger-message", default="", help="QQ message text for the post-trigger capture command.")
    parser.add_argument("--qq-group-id", default="", help="QQ group ID for the post-trigger capture command.")
    parser.add_argument("--qq-user-id", default="", help="QQ user ID for the post-trigger capture command.")
    parser.add_argument(
        "--expect-capability-id",
        action="append",
        default=[],
        help="Capability ID expected in post-trigger bridge traces. May repeat.",
    )
    parser.add_argument("--napcat-action-log", default="", help="NapCat action log path for the post-trigger capture command.")
    parser.add_argument(
        "--napcat-action-screenshot",
        action="append",
        default=[],
        help="NapCat action screenshot path for the post-trigger capture command. May repeat.",
    )
    parser.add_argument(
        "--artifact-dir",
        default=DEFAULT_ARTIFACT_DIR,
        help="Directory for acceptance JSON artifacts. Defaults to CONFIG_DIR/acceptance.",
    )
    parser.add_argument(
        "--with-scan",
        action="store_true",
        help=(
            "With preflight, run scan-once first and save the machine-readable scan artifact. "
            "With verify, require that scan artifact."
        ),
    )
    parser.add_argument(
        "--capture-summary",
        action="append",
        default=[],
        help="Capture-summary JSON file to include in verify. May repeat.",
    )
    parser.add_argument(
        "--require-capture-summary",
        action="store_true",
        help="With verify, require a capture-summary JSON artifact.",
    )
    parser.add_argument(
        "--allow-lab-artifacts",
        action="store_true",
        help="With verify, allow artifacts marked lab_only. Intended for superbot-lab-acceptance only.",
    )
    parser.add_argument("--python", default=sys.executable, help="Python executable used for module commands.")
    parser.add_argument("--print-json", action="store_true", help="Print machine-readable JSON instead of text.")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.action == "prepare":
        payload = prepare(args)
        _emit(payload, args.print_json)
        return
    if args.action == "commands":
        payload = commands_payload(args)
        _emit(payload, args.print_json)
        return
    if args.action == "verify":
        payload = verify_artifacts(args)
        _emit(payload, True)
        if not payload["ok"]:
            raise SystemExit(2)
        return
    payload = run_preflight(args)
    _emit(payload, True)
    if not payload["ok"]:
        raise SystemExit(payload.get("returncode", 2) or 2)


def prepare(args: argparse.Namespace) -> dict[str, Any]:
    config_dir = Path(args.config_dir)
    created = _init_config(config_dir)
    scanner_roots = _parse_pairs(args.scanner_root, "--scanner-root")
    scanners = sorted(set(_clean_values(args.scanner)) | set(scanner_roots))
    scanner_updates = _merge_scanners(config_dir / "scanners.json", scanners, scanner_roots)
    owners = _clean_values(args.owner)
    policy_updates = _merge_policy(config_dir / "policies.json", owners)
    artifact_dir = artifact_dir_path(args)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    return {
        "ok": True,
        "config_dir": str(config_dir),
        "artifact_dir": str(artifact_dir),
        "files": created,
        "scanners": scanner_updates,
        "policies": policy_updates,
        "next": [
            "Run the preflight action and keep its JSON output.",
            "Start the generated production command.",
            "Run the generated smoke and external evidence commands against the live service.",
        ],
    }


def commands_payload(args: argparse.Namespace) -> dict[str, Any]:
    paths = store_paths(Path(args.config_dir))
    control_url = f"http://{args.control_host}:{args.control_port}"
    onebot_url = f"ws://{args.onebot_host}:{args.onebot_port}{_slash_path(args.onebot_path)}"
    api_token = _token_arg_or_env(args.api_token, "SUPERBOT_API_TOKEN")
    onebot_token = _token_arg_or_env(args.onebot_token, "SUPERBOT_ONEBOT_TOKEN")
    scanner_names = _expected_names(args.scanner, args.scanner_root)
    framework_roots = _parse_pairs(args.framework_root, "--framework-root")
    owners = _clean_values(args.owner)
    self_ids = _clean_values(args.self_id)
    capability_ids = _clean_values(args.expect_capability_id)
    artifact_dir = artifact_dir_path(args)

    validate = sb_run_command(args, include_validate=True)
    start = sb_run_command(args)
    smoke = [
        args.python,
        "-m",
        "superbot.control.smoke",
        "--control-url",
        control_url,
        "--api-token",
        api_token,
        "--require-control-api-token",
        "--require-loopback-control-host",
        "--require-task-orchestrator",
        "--require-high-risk-owner-policy",
        "--require-persistent-stores",
        "--require-writable-stores",
        "--require-capabilities",
        "--require-enabled-capability",
        "--require-scanners",
        "--require-enabled-scanner",
        "--require-clean-scan",
        "--require-onebot-connection",
        "--expect-delivery-mode",
        "superbot_send",
        "--require-app-started",
    ]
    for owner in owners:
        smoke.extend(["--expect-owner", owner])
    for scanner in scanner_names:
        smoke.extend(["--expect-scanner", scanner, "--expect-enabled-scanner", scanner])
        smoke.extend(["--expect-framework", scanner, "--expect-enabled-framework", scanner])
    for self_id in self_ids:
        smoke.extend(["--expect-self-id", self_id])
    smoke.extend(["--expect-trace", "scanner:scan_all_completed"])

    onebot_smoke = smoke + [
        "--onebot-ws-url",
        onebot_url,
        "--onebot-token",
        onebot_token,
        "--onebot-self-id",
        "superbot-smoke",
        "--require-onebot-smoke-connection",
        "--expect-self-id",
        "superbot-smoke",
        "--expect-trace",
        "onebot:connection_registered",
    ]
    evidence = [
        args.python,
        "-m",
        "superbot.control.evidence",
        "--control-url",
        control_url,
        "--api-token",
        api_token,
    ]
    for self_id in self_ids:
        evidence.extend(["--expect-onebot-self-id", self_id])
    for framework, root in framework_roots.items():
        evidence.extend(["--expect-framework-root", f"{framework}={root}"])

    capture_base = [
        args.python,
        "-m",
        "superbot.control.external_evidence_capture",
        "--control-url",
        control_url,
        "--api-token",
        api_token,
    ]
    for self_id in self_ids:
        capture_base.extend(["--expect-onebot-self-id", self_id])
    for framework, root in framework_roots.items():
        capture_base.extend(["--expect-framework-root", f"{framework}={root}"])
    capture_before_dir = artifact_dir / "before"
    capture_after_dir = artifact_dir / "after"
    napcat_log_baseline = _napcat_action_log_baseline_path(args, artifact_dir)
    capture_before = [*capture_base, "--output-dir", str(capture_before_dir)]
    capture_after = [*capture_base]
    for capability_id in capability_ids:
        capture_after.extend(["--expect-capability-id", capability_id])
    for option, value in (
        ("--trigger-message", args.trigger_message),
        ("--qq-group-id", args.qq_group_id),
        ("--qq-user-id", args.qq_user_id),
        ("--napcat-action-log", args.napcat_action_log),
    ):
        value = str(value or "").strip()
        if value:
            capture_after.extend([option, value])
    if str(args.napcat_action_log or "").strip():
        capture_after.extend(["--baseline-napcat-action-log", str(napcat_log_baseline)])
    for screenshot in _clean_values(getattr(args, "napcat_action_screenshot", [])):
        capture_after.extend(["--napcat-action-screenshot", screenshot])
    capture_after.extend(
        [
            "--baseline-traces",
            str(capture_before_dir / "traces.json"),
            "--output-dir",
            str(capture_after_dir),
            "--wait-for-capture-ok",
            "--wait-deadline",
            "30",
            "--wait-interval",
            "2",
            "--run-gate",
        ]
    )
    artifact_commands = {
        "preflight": _redirect_command(
            acceptance_preflight_command(args),
            artifact_dir / "preflight.json",
        ),
        "smoke": _redirect_command(smoke, artifact_dir / "smoke.json"),
        "onebot_smoke": _redirect_command(onebot_smoke, artifact_dir / "onebot-smoke.json"),
        "external_evidence": _redirect_command(evidence, artifact_dir / "external-evidence.json"),
        "capture_before": _redirect_command(capture_before, artifact_dir / "capture-before-result.json"),
    }
    if str(args.napcat_action_log or "").strip():
        artifact_commands["napcat_action_log_baseline"] = _copy_artifact_command(
            str(args.napcat_action_log),
            napcat_log_baseline,
        )
    artifact_commands.update(
        {
            "capture_after": _redirect_command(capture_after, artifact_dir / "capture-after-result.json"),
            "verify": _redirect_command(acceptance_verify_command(args), artifact_dir / "verify.json"),
        }
    )
    commands = {
        "validate": _quote_cmd(validate),
        "start": _quote_cmd(start),
        "smoke": _quote_cmd(smoke),
        "onebot_smoke": _quote_cmd(onebot_smoke),
        "external_evidence": _quote_cmd(evidence),
        "capture_before": _quote_cmd(capture_before),
        "capture_after": _quote_cmd(capture_after),
    }
    artifacts = {
        "preflight": str(artifact_dir / "preflight.json"),
        "smoke": str(artifact_dir / "smoke.json"),
        "onebot_smoke": str(artifact_dir / "onebot-smoke.json"),
        "external_evidence": str(artifact_dir / "external-evidence.json"),
        "capture_before_result": str(artifact_dir / "capture-before-result.json"),
        "capture_after_result": str(artifact_dir / "capture-after-result.json"),
        "capture_before": str(capture_before_dir),
        "capture_after": str(capture_after_dir),
        "capture_summary": str(capture_after_dir / "capture-summary.json"),
        "wait_attempts": str(capture_after_dir / "wait-attempts.json"),
        "verify": str(artifact_dir / "verify.json"),
        **(
            {"napcat_action_log_baseline": str(napcat_log_baseline)}
            if str(args.napcat_action_log or "").strip()
            else {}
        ),
    }
    readiness_gaps = _acceptance_input_gaps(args, self_ids=self_ids, framework_roots=framework_roots)

    return {
        "ok": True,
        "readiness": {"ok": not readiness_gaps, "gaps": readiness_gaps},
        "readiness_gaps": readiness_gaps,
        "stores": {key: str(value) for key, value in paths.items()},
        "commands": commands,
        "artifact_commands": artifact_commands,
        "acceptance_steps": _acceptance_steps(
            args,
            commands=commands,
            artifact_commands=artifact_commands,
            artifacts=artifacts,
            onebot_url=onebot_url,
        ),
        "artifacts": artifacts,
    }


def _acceptance_input_gaps(
    args: argparse.Namespace,
    *,
    self_ids: list[str],
    framework_roots: dict[str, str],
) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []

    def add(identifier: str, label: str, detail: str, next_action: str) -> None:
        gaps.append(
            {
                "id": identifier,
                "label": label,
                "detail": detail,
                "next_action": next_action,
                "required_for": "production_verify",
            }
        )

    if not self_ids:
        add(
            "self_id",
            "真实 OneBot self_id",
            "最终验收需要证明真实 NapCat 或兼容 OneBot 连接已经进入控制台连接表。",
            "在真实 NapCat 连接成功后，把 QQ self_id 作为 --self-id 传给 superbot-acceptance commands。",
        )
    if not framework_roots:
        add(
            "framework_root",
            "真实外部框架根目录",
            "最终验收需要证明 scanner 指向 SuperBot 仓库外部的真实机器人框架 checkout。",
            "传入 --framework-root 框架名=真实目录，例如 --framework-root yunzai=C:\\bots\\Yunzai。",
        )
    if not str(getattr(args, "trigger_message", "") or "").strip():
        add(
            "trigger_message",
            "真实 QQ 触发消息",
            "后置 capture 需要用本次真实 QQ 消息作为触发基线，避免旧 trace 被误当作证据。",
            "传入 --trigger-message，并在验收窗口里从 QQ 群或私聊发送同一条消息。",
        )
    if not _clean_values([getattr(args, "qq_group_id", ""), getattr(args, "qq_user_id", "")]):
        add(
            "qq_target",
            "真实 QQ 目标",
            "最终 verify 会要求 delivery 目标和本次 QQ 群或私聊用户匹配。",
            "群聊验收传 --qq-group-id；私聊验收传 --qq-user-id，至少提供一个。",
        )
    if not str(getattr(args, "napcat_action_log", "") or "").strip():
        add(
            "napcat_action_log",
            "NapCat 原始发送日志",
            "最终生产 verify 要求 raw log 证明本次 send_group_msg 或 send_private_msg 成功发出，截图只能作为辅助复核。",
            "传入 --napcat-action-log 指向 NapCat action JSON/JSONL 日志，并在 QQ 触发前复制 baseline。",
        )
    return gaps


def _acceptance_steps(
    args: argparse.Namespace,
    *,
    commands: dict[str, str],
    artifact_commands: dict[str, str],
    artifacts: dict[str, str],
    onebot_url: str,
) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []

    def add(
        name: str,
        *,
        kind: str,
        note: str,
        command: str = "",
        artifacts_used: list[str] | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        item: dict[str, Any] = {
            "order": len(steps) + 1,
            "name": name,
            "kind": kind,
            "note": note,
        }
        if command:
            item["command"] = command
        if artifacts_used:
            item["artifacts"] = {key: artifacts[key] for key in artifacts_used if key in artifacts}
        if data:
            item["data"] = data
        steps.append(item)

    add(
        "preflight",
        kind="command",
        command=artifact_commands["preflight"],
        artifacts_used=["preflight"],
        note="Run before opening the acceptance window; this validates production posture and optional scan output.",
    )
    add(
        "start_service",
        kind="long_running_command",
        command=commands["start"],
        note="Start this in a dedicated terminal and keep it running through the capture window.",
    )
    add(
        "connect_onebot",
        kind="manual",
        note="Configure NapCat or a compatible OneBot client to connect to the reverse WebSocket URL.",
        data={
            "onebot_url": onebot_url,
            "onebot_token_required": bool(_token_arg_or_env(args.onebot_token, "SUPERBOT_ONEBOT_TOKEN")),
        },
    )
    add(
        "smoke",
        kind="command",
        command=artifact_commands["smoke"],
        artifacts_used=["smoke"],
        note="Run after the service and real OneBot connection are up; saves deployment smoke evidence.",
    )
    add(
        "onebot_smoke",
        kind="command",
        command=artifact_commands["onebot_smoke"],
        artifacts_used=["onebot_smoke"],
        note="Run a temporary OneBot smoke handshake and connection visibility check.",
    )
    add(
        "external_evidence",
        kind="command",
        command=artifact_commands["external_evidence"],
        artifacts_used=["external_evidence"],
        note="Confirm the real self_id and framework root are visible before sending the QQ trigger.",
    )
    add(
        "capture_before",
        kind="command",
        command=artifact_commands["capture_before"],
        artifacts_used=["capture_before_result", "capture_before"],
        note="Capture pre-trigger baseline traces and runtime state.",
    )
    if "napcat_action_log_baseline" in artifact_commands:
        add(
            "napcat_action_log_baseline",
            kind="command",
            command=artifact_commands["napcat_action_log_baseline"],
            artifacts_used=["napcat_action_log_baseline"],
            note="Copy the raw NapCat action log before the QQ trigger so post-trigger send evidence must be new.",
        )
    add(
        "trigger_qq",
        kind="manual",
        note="Send the real QQ trigger message after baseline capture is saved.",
        data={
            "trigger_message": str(args.trigger_message or ""),
            "qq_group_id": str(args.qq_group_id or ""),
            "qq_user_id": str(args.qq_user_id or ""),
            "expected_capability_ids": _clean_values(args.expect_capability_id),
        },
    )
    add(
        "capture_after",
        kind="command",
        command=artifact_commands["capture_after"],
        artifacts_used=["capture_after_result", "capture_after", "capture_summary", "wait_attempts"],
        note="Capture post-trigger state, wait for evidence, run the embedded evidence gate, and save the capture summary.",
    )
    add(
        "verify",
        kind="command",
        command=artifact_commands["verify"],
        artifacts_used=["verify"],
        note="Run after all artifacts are saved; this is the final machine-readable acceptance gate.",
    )
    return steps


def run_preflight(args: argparse.Namespace) -> dict[str, Any]:
    prepare_payload = prepare(args)
    scan_payload = run_preflight_scan(args) if getattr(args, "with_scan", False) else None
    command = sb_module_command(args, include_validate=True)
    completed = subprocess.run(command, capture_output=True, text=True)
    parsed_stdout, validation_parse_error = _parse_json_stdout(completed.stdout, "validation")
    validation_ok = completed.returncode == 0 and _payload_ok(parsed_stdout)
    scan_ok = scan_payload is None or scan_payload["ok"] is True
    returncode = _preflight_returncode(scan_payload, completed.returncode)
    return {
        "ok": scan_ok and validation_ok,
        "returncode": returncode,
        "command": _quote_cmd(command),
        "prepare": prepare_payload,
        **({"scan": scan_payload} if scan_payload is not None else {}),
        "validation": parsed_stdout,
        "validation_parse_error": validation_parse_error,
        "stderr": completed.stderr,
    }


def run_preflight_scan(args: argparse.Namespace) -> dict[str, Any]:
    command = sb_scan_once_command(args)
    completed = subprocess.run(command, capture_output=True, text=True)
    parsed_stdout, scan_parse_error = _parse_json_stdout(completed.stdout, "scan")
    scan_ok = completed.returncode == 0 and not scan_parse_error and not _scan_payload_has_errors(parsed_stdout)
    artifact_path = scan_artifact_path(args)
    payload: dict[str, Any] = {
        "ok": scan_ok,
        "returncode": completed.returncode,
        "command": _quote_cmd(command),
        "artifact": str(artifact_path),
        "scan": parsed_stdout,
        "scan_parse_error": scan_parse_error,
        "stderr": completed.stderr,
    }
    if isinstance(parsed_stdout, dict) and "scans" in parsed_stdout:
        payload["scans"] = parsed_stdout.get("scans")
    _write_json(artifact_path, payload)
    return payload


def verify_artifacts(args: argparse.Namespace) -> dict[str, Any]:
    artifact_dir = artifact_dir_path(args)
    checks: list[dict[str, Any]] = []
    artifacts: dict[str, Any] = {}
    for name, filename in (
        ("preflight", "preflight.json"),
        ("smoke", "smoke.json"),
        ("onebot_smoke", "onebot-smoke.json"),
        ("external_evidence", "external-evidence.json"),
    ):
        path = artifact_dir / filename
        payload = _read_artifact_payload(path, name, checks)
        artifacts[name] = _artifact_summary(path, payload)
        if payload is not None:
            _add_production_artifact_checks(checks, name, path, payload, args)
            _add_check(
                checks,
                f"{name}:ok",
                _payload_declares_ok(payload),
                "artifact top-level ok is true",
                path=str(path),
            )
            _add_check(
                checks,
                f"{name}:summary_failed_zero",
                _payload_summary_has_no_failures(payload),
                "artifact summary has no failed checks or errors",
                path=str(path),
            )
            _add_check(
                checks,
                f"{name}:checks_all_ok",
                _payload_checks_all_ok(payload),
                "artifact embedded checks are all ok when present",
                path=str(path),
            )

    scan_path = scan_artifact_path(args)
    if getattr(args, "with_scan", False) or scan_path.exists():
        payload = _read_artifact_payload(scan_path, "scan", checks)
        artifacts["scan"] = _artifact_summary(scan_path, payload)
        if payload is not None:
            _add_production_artifact_checks(checks, "scan", scan_path, payload, args)
            _add_check(
                checks,
                "scan:ok",
                _payload_declares_ok(payload),
                "scan artifact top-level ok is true",
                path=str(scan_path),
            )
            _add_check(
                checks,
                "scan:no_errors",
                not _scan_payload_has_errors(payload),
                "scan artifact contains scanner results without errors",
                path=str(scan_path),
            )

    capture_result_paths = _capture_result_paths(args, artifact_dir)
    capture_result_payloads: dict[str, Any] = {}
    for name, path in capture_result_paths:
        payload = _read_artifact_payload(path, name, checks)
        if payload is not None:
            capture_result_payloads[name] = payload
        artifacts[name] = _artifact_summary(path, payload)
        if payload is not None:
            _add_production_artifact_checks(checks, name, path, payload, args)
            _add_check(
                checks,
                f"{name}:ok",
                _payload_declares_ok(payload),
                "capture command result top-level ok is true",
                path=str(path),
            )
            _add_check(
                checks,
                f"{name}:summary_failed_zero",
                _payload_summary_has_no_failures(payload),
                "capture command result summary has no failed checks or errors",
                path=str(path),
            )
            _add_check(
                checks,
                f"{name}:checks_all_ok",
                _payload_checks_all_ok(payload),
                "capture command result embedded checks are all ok when present",
                path=str(path),
            )
            if name == "capture_after_result":
                _add_check(
                    checks,
                    f"{name}:summary_present",
                    _capture_result_summary_declared(payload),
                    "post-trigger capture command result embeds the capture summary",
                    path=str(path),
                )

    capture_paths = _capture_summary_paths(args, artifact_dir)
    if not capture_paths and getattr(args, "require_capture_summary", False):
        _add_check(
            checks,
            "capture_summary:required",
            False,
            "at least one capture-summary artifact is required",
            artifact_dir=str(artifact_dir),
        )
    capture_artifacts: list[dict[str, Any]] = []
    for path in capture_paths:
        payload = _read_artifact_payload(path, "capture_summary", checks)
        capture_artifacts.append(_artifact_summary(path, payload))
        if payload is not None:
            _add_production_artifact_checks(checks, "capture_summary", path, payload, args)
            _add_check(
                checks,
                f"capture_summary:{path.name}:capture_ok",
                isinstance(payload, dict) and payload.get("capture_ok") is True,
                "capture-summary capture_ok is true",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:capture_failures_empty",
                isinstance(payload, dict) and payload.get("capture_failures") == [],
                "capture-summary capture_failures is empty",
                path=str(path),
            )
            if "capture_after_result" in capture_result_payloads:
                _add_check(
                    checks,
                    f"capture_summary:{path.name}:matches_capture_after_result",
                    _capture_summary_matches_result(payload, capture_result_payloads["capture_after_result"]),
                    "capture-summary matches the embedded summary from capture-after-result.json",
                    path=str(path),
                )
            _add_check(
                checks,
                f"capture_summary:{path.name}:required_checks_present",
                _capture_required_checks_declared(payload),
                "capture-summary records the required capture checks used for the gate",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:required_checks_all_ok",
                _capture_required_checks_all_ok(payload),
                "capture-summary required checks are all ok",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:trigger_declared",
                _capture_trigger_declared(payload),
                "capture-summary records the QQ trigger message and target metadata",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:dispatch_trace_closed_loop",
                _capture_any_check_ok(payload, ("new_dispatch_traces_present", "dispatch_traces_present")),
                "capture-summary has post-trigger dispatch trace evidence",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:send_trace_closed_loop",
                _capture_any_check_ok(payload, ("new_send_trace_candidates_present", "send_trace_candidates_present")),
                "capture-summary has post-trigger send trace evidence",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:capability_trace_closed_loop",
                _capture_any_check_ok(
                    payload,
                    (
                        "new_bridge_trace_capability_present",
                        "bridge_trace_capability_present",
                        "new_expected_capability_trace_present",
                        "expected_capability_trace_present",
                    ),
                ),
                "capture-summary trace evidence records the selected capability",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:bridge_command_rendered",
                _capture_any_check_ok(
                    payload,
                    ("new_bridge_trace_command_rendered", "bridge_trace_command_rendered"),
                ),
                "capture-summary trace evidence records a rendered bridge command",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:delivery_target_closed_loop",
                _capture_any_check_ok(
                    payload,
                    ("new_delivery_trace_target_matches_trigger", "delivery_trace_target_matches_trigger"),
                ),
                "capture-summary delivery trace target matches the trigger group or user",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:same_dispatch_id_closed_loop",
                _capture_any_check_ok(
                    payload,
                    ("new_same_dispatch_id_closed_loop", "same_dispatch_id_closed_loop"),
                ),
                "capture-summary trigger, bridge, and delivery evidence shares one dispatch_id",
                path=str(path),
            )
            _add_check(
                checks,
                f"capture_summary:{path.name}:napcat_action_evidence_declared",
                _capture_napcat_action_log_declared(payload),
                "capture-summary records a raw NapCat action log evidence path; screenshots are supplementary only",
                path=str(path),
            )
            if _capture_napcat_action_log_declared(payload):
                _add_check(
                    checks,
                    f"capture_summary:{path.name}:napcat_action_log_verified",
                    _capture_all_checks_ok(
                        payload,
                        (
                            "napcat_action_log_exists",
                            "napcat_action_log_readable",
                            "napcat_send_action_present",
                        ),
                    ),
                    "capture-summary verifies the declared NapCat action log",
                    path=str(path),
                )
                if _capture_napcat_action_log_baseline_declared(payload):
                    _add_check(
                        checks,
                        f"capture_summary:{path.name}:napcat_action_log_baseline_verified",
                        _capture_all_checks_ok(
                            payload,
                            (
                                "napcat_action_log_baseline_exists",
                                "napcat_action_log_baseline_readable",
                                "new_napcat_send_action_present",
                            ),
                        ),
                        "capture-summary verifies the declared pre-trigger NapCat action log baseline and new send action",
                        path=str(path),
                    )
                if _capture_log_success_required(payload):
                    _add_check(
                        checks,
                        f"capture_summary:{path.name}:napcat_action_log_success_verified",
                        _capture_check_ok(payload, "napcat_send_action_success_present"),
                        "capture-summary verifies a successful NapCat send action",
                        path=str(path),
                    )
                    if _capture_napcat_action_log_baseline_declared(payload):
                        _add_check(
                            checks,
                            f"capture_summary:{path.name}:napcat_action_log_new_success_verified",
                            _capture_check_ok(payload, "new_napcat_send_action_success_present"),
                            "capture-summary verifies a new successful NapCat send action",
                            path=str(path),
                        )
                if _capture_target_metadata_declared(payload):
                    _add_check(
                        checks,
                        f"capture_summary:{path.name}:napcat_action_log_target_verified",
                        _capture_check_ok(payload, "napcat_send_action_target_matches_trigger"),
                        "capture-summary verifies the NapCat send target matches the QQ trigger",
                        path=str(path),
                    )
                    if _capture_napcat_action_log_baseline_declared(payload):
                        _add_check(
                            checks,
                            f"capture_summary:{path.name}:napcat_action_log_new_target_verified",
                            _capture_check_ok(payload, "new_napcat_send_action_target_matches_trigger"),
                            "capture-summary verifies a new NapCat send target matches the QQ trigger",
                            path=str(path),
                        )
            if _capture_napcat_action_screenshots_declared(payload):
                _add_check(
                    checks,
                    f"capture_summary:{path.name}:napcat_action_screenshots_verified",
                    _capture_all_checks_ok(
                        payload,
                        (
                            "napcat_action_screenshots_exist",
                            "napcat_action_screenshots_are_files",
                            "napcat_action_screenshots_non_empty",
                        ),
                    ),
                    "capture-summary verifies the declared NapCat action screenshots",
                    path=str(path),
                )
            if getattr(args, "require_capture_summary", False):
                _add_check(
                    checks,
                    f"capture_summary:{path.name}:gate_result_declared",
                    _capture_gate_result_declared(payload),
                    "capture-summary records the embedded superbot-evidence gate result",
                    path=str(path),
                )
            if _capture_gate_result_declared(payload):
                _add_check(
                    checks,
                    f"capture_summary:{path.name}:gate_result_ok",
                    _capture_gate_result_ok(payload),
                    "capture-summary embedded superbot-evidence gate result is ok",
                    path=str(path),
                )
                _add_check(
                    checks,
                    f"capture_summary:{path.name}:gate_result_body_ok",
                    _capture_gate_result_body_ok(payload),
                    "capture-summary embedded superbot-evidence body is ok and has no failed checks",
                    path=str(path),
                )
    if capture_artifacts:
        artifacts["capture_summary"] = capture_artifacts

    failed = sum(1 for check in checks if not check["ok"])
    return {
        "ok": failed == 0,
        "artifact_dir": str(artifact_dir),
        "summary": {"passed": len(checks) - failed, "failed": failed},
        "artifacts": artifacts,
        "checks": checks,
    }


def sb_module_command(args: argparse.Namespace, *, include_validate: bool) -> list[str]:
    return [
        args.python,
        "-m",
        "superbot.cli",
        *sb_run_arguments(args, include_validate=include_validate),
    ]


def sb_run_command(args: argparse.Namespace, *, include_validate: bool = False) -> list[str]:
    return ["sb", *sb_run_arguments(args, include_validate=include_validate)]


def sb_scan_once_command(args: argparse.Namespace) -> list[str]:
    return [
        args.python,
        "-m",
        "superbot.cli",
        "run",
        *runtime_arguments(args),
        "--scan-once",
    ]


def acceptance_preflight_command(args: argparse.Namespace) -> list[str]:
    command = [
        "superbot-acceptance",
        "preflight",
        "--config-dir",
        str(args.config_dir),
        "--llm-provider",
        str(_llm_provider_path(args)),
        "--control-host",
        str(args.control_host),
        "--control-port",
        str(args.control_port),
        "--onebot-host",
        str(args.onebot_host),
        "--onebot-port",
        str(args.onebot_port),
        "--onebot-path",
        _slash_path(args.onebot_path),
        "--api-token",
        _token_arg_or_env(args.api_token, "SUPERBOT_API_TOKEN"),
        "--onebot-token",
        _token_arg_or_env(args.onebot_token, "SUPERBOT_ONEBOT_TOKEN"),
        "--artifact-dir",
        str(artifact_dir_path(args)),
    ]
    for owner in _clean_values(args.owner):
        command.extend(["--owner", owner])
    for scanner in _clean_values(args.scanner):
        command.extend(["--scanner", scanner])
    for scanner_root in _clean_values(args.scanner_root):
        command.extend(["--scanner-root", scanner_root])
    if getattr(args, "with_scan", False):
        command.append("--with-scan")
    command.append("--print-json")
    return command


def acceptance_verify_command(args: argparse.Namespace) -> list[str]:
    command = [
        "superbot-acceptance",
        "verify",
        "--config-dir",
        str(args.config_dir),
        "--artifact-dir",
        str(artifact_dir_path(args)),
        "--require-capture-summary",
    ]
    if getattr(args, "with_scan", False):
        command.append("--with-scan")
    for capture_summary in _clean_values(getattr(args, "capture_summary", [])):
        command.extend(["--capture-summary", capture_summary])
    return command


def sb_run_arguments(args: argparse.Namespace, *, include_validate: bool) -> list[str]:
    command = [
        "run",
        *runtime_arguments(args),
        "--enable-task-orchestrator",
        "--require-production-config",
    ]
    if include_validate:
        command.extend(["--validate-config"])
    else:
        command.append("--scan-on-start")
    return command


def runtime_arguments(args: argparse.Namespace) -> list[str]:
    paths = store_paths(Path(args.config_dir))
    return [
        "--host",
        args.control_host,
        "--port",
        str(args.control_port),
        "--capabilities",
        str(paths["capabilities"]),
        "--policies",
        str(paths["policies"]),
        "--scanners",
        str(paths["scanners"]),
        "--llm-provider",
        str(_llm_provider_path(args)),
        "--api-token",
        _token_arg_or_env(args.api_token, "SUPERBOT_API_TOKEN"),
        "--onebot-ws",
        "--onebot-host",
        args.onebot_host,
        "--onebot-port",
        str(args.onebot_port),
        "--onebot-path",
        _slash_path(args.onebot_path),
        "--onebot-token",
        _token_arg_or_env(args.onebot_token, "SUPERBOT_ONEBOT_TOKEN"),
    ]


def store_paths(config_dir: Path) -> dict[str, Path]:
    return {
        "capabilities": config_dir / "capabilities.json",
        "policies": config_dir / "policies.json",
        "scanners": config_dir / "scanners.json",
        "llm_provider": config_dir / "llm-provider.json",
    }


def _llm_provider_path(args: argparse.Namespace) -> Path:
    configured = str(getattr(args, "llm_provider", "") or "").strip()
    if configured:
        return Path(configured)
    return store_paths(Path(args.config_dir))["llm_provider"]


def artifact_dir_path(args: argparse.Namespace) -> Path:
    artifact_dir = str(args.artifact_dir or "").strip()
    if artifact_dir == DEFAULT_ARTIFACT_DIR:
        return Path(args.config_dir) / "acceptance"
    return Path(artifact_dir)


def scan_artifact_path(args: argparse.Namespace) -> Path:
    return artifact_dir_path(args) / "scan.json"


def _init_config(config_dir: Path) -> list[dict[str, str]]:
    from superbot.control.__main__ import init_config

    payload = init_config(config_dir)
    return list(payload.get("files", []))


def _merge_scanners(path: Path, frameworks: list[str], roots: dict[str, str]) -> dict[str, Any]:
    payload = _read_json(path, {"scanners": []})
    items = payload.get("scanners", [])
    if not isinstance(items, list):
        raise ValueError("scanners.json must contain a scanners list")
    by_framework: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("scanner entries must be objects")
        framework = str(item.get("framework", "")).strip()
        if framework:
            by_framework[framework] = dict(item)
    for framework in frameworks:
        item = by_framework.get(framework, {"framework": framework, "root_path": "", "enabled": True, "metadata": {}})
        if framework in roots:
            item["root_path"] = roots[framework]
        item["enabled"] = True
        item.setdefault("metadata", {})
        by_framework[framework] = item
    next_items = [by_framework[key] for key in sorted(by_framework)]
    _write_json(path, {"scanners": next_items})
    return {"configured": next_items}


def _merge_policy(path: Path, owners: list[str]) -> dict[str, Any]:
    payload = _read_json(path, {})
    permissions = payload.setdefault("permissions", {})
    if not isinstance(permissions, dict):
        raise ValueError("policies.json permissions must be an object")
    existing_owners = _clean_values(permissions.get("owners", []))
    permissions["owners"] = sorted(set(existing_owners) | set(owners))
    permissions["high_risk_requires_owner"] = True
    _write_json(path, payload)
    return {"owners": permissions["owners"], "high_risk_requires_owner": True}


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _parse_pairs(values: list[str], label: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"{label} must use FRAMEWORK=PATH")
        key, item = value.split("=", 1)
        key = key.strip()
        item = item.strip()
        if not key or not item:
            raise ValueError(f"{label} must use non-empty FRAMEWORK=PATH")
        pairs[key] = item
    return pairs


def _expected_names(names: list[str], pairs: list[str]) -> list[str]:
    pair_names = [value.split("=", 1)[0] for value in pairs if "=" in value]
    return sorted(set(_clean_values(names + pair_names)))


def _clean_values(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        candidates = [values]
    else:
        candidates = list(values)
    cleaned = [str(value).strip() for value in candidates]
    return [value for value in cleaned if value]


def _slash_path(path: str) -> str:
    value = str(path or "").strip()
    if not value:
        raise ValueError("OneBot path must not be empty")
    if not value.startswith("/"):
        value = "/" + value
    return value


def _token_arg_or_env(value: str, env_name: str) -> str:
    token = str(value or "").strip()
    if token:
        return token
    return os.environ.get(env_name, "").strip()


def _payload_ok(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("ok") is True


def _scan_payload_has_errors(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return True
    if payload.get("ok") is False:
        return True
    scans = payload.get("scans")
    if not isinstance(scans, list):
        return True
    return any(not isinstance(item, dict) or bool(item.get("error")) for item in scans)


def _parse_json_stdout(stdout: str, label: str) -> tuple[Any, str]:
    if stdout.strip():
        try:
            return json.loads(stdout), ""
        except json.JSONDecodeError:
            parse_error = f"{label} stdout is not JSON"
            return {
                "ok": False,
                "error": parse_error,
                "raw_stdout": stdout,
            }, parse_error
    return None, f"{label} stdout is empty"


def _preflight_returncode(scan_payload: dict[str, Any] | None, validation_returncode: int) -> int:
    if scan_payload is not None and scan_payload.get("ok") is not True:
        scan_returncode = _int_value(scan_payload.get("returncode"))
        return scan_returncode if scan_returncode > 0 else 2
    return validation_returncode


def _capture_summary_paths(args: argparse.Namespace, artifact_dir: Path) -> list[Path]:
    explicit = [Path(value) for value in _clean_values(getattr(args, "capture_summary", []))]
    if explicit:
        return explicit
    default_paths = [artifact_dir / "capture-summary.json", artifact_dir / "after" / "capture-summary.json"]
    existing = [path for path in default_paths if path.exists()]
    if existing:
        return existing
    if getattr(args, "require_capture_summary", False):
        return [artifact_dir / "after" / "capture-summary.json"]
    return []


def _capture_result_paths(args: argparse.Namespace, artifact_dir: Path) -> list[tuple[str, Path]]:
    before_path = artifact_dir / "capture-before-result.json"
    after_path = artifact_dir / "capture-after-result.json"
    paths: list[tuple[str, Path]] = []
    if before_path.exists() or getattr(args, "require_capture_summary", False):
        paths.append(("capture_before_result", before_path))
    if after_path.exists() or getattr(args, "require_capture_summary", False):
        paths.append(("capture_after_result", after_path))
    return paths


def _read_artifact_payload(path: Path, name: str, checks: list[dict[str, Any]]) -> Any | None:
    exists = path.exists() and path.is_file()
    _add_check(checks, f"{name}:exists:{path.name}", exists, "artifact file exists", path=str(path))
    if not exists:
        return None
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        _add_check(
            checks,
            f"{name}:json:{path.name}",
            False,
            "artifact file is readable JSON",
            path=str(path),
            error=str(exc),
        )
        return None
    _add_check(checks, f"{name}:json:{path.name}", True, "artifact file is readable JSON", path=str(path))
    return payload


def _add_production_artifact_checks(
    checks: list[dict[str, Any]],
    name: str,
    path: Path,
    payload: Any,
    args: argparse.Namespace,
) -> None:
    if getattr(args, "allow_lab_artifacts", False):
        return
    _add_check(
        checks,
        f"{name}:not_lab_only:{path.name}",
        not _artifact_is_lab_only(payload),
        "production verify rejects artifacts marked lab_only",
        path=str(path),
    )
    _add_check(
        checks,
        f"{name}:not_declared_non_production:{path.name}",
        not _artifact_declares_non_production(payload),
        "production verify rejects artifacts marked production_evidence false",
        path=str(path),
    )


def _artifact_is_lab_only(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("lab_only") is True


def _artifact_declares_non_production(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("production_evidence") is False


def _payload_declares_ok(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("ok") is True


def _payload_summary_has_no_failures(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    summaries = _payload_summary_candidates(payload)
    if not summaries:
        return True
    for summary in summaries:
        if not isinstance(summary, dict):
            return False
        if "failed" in summary and _int_value(summary.get("failed")) != 0:
            return False
        if "errors" in summary and _int_value(summary.get("errors")) != 0:
            return False
    return True


def _payload_summary_candidates(payload: dict[str, Any]) -> list[Any]:
    candidates: list[Any] = []
    if "summary" in payload:
        candidates.append(payload.get("summary"))
    validation = payload.get("validation")
    if isinstance(validation, dict) and "summary" in validation:
        candidates.append(validation.get("summary"))
    body = payload.get("body")
    if isinstance(body, dict) and "summary" in body:
        candidates.append(body.get("summary"))
    return candidates


def _payload_checks_all_ok(payload: Any) -> bool:
    if not isinstance(payload, dict) or "checks" not in payload:
        return isinstance(payload, dict)
    return _checks_value_all_ok(payload.get("checks"))


def _checks_value_all_ok(value: Any) -> bool:
    if isinstance(value, list):
        return all(isinstance(item, dict) and item.get("ok") is True for item in value)
    if isinstance(value, dict):
        return all(_check_leaf_ok(item) for item in value.values())
    return False


def _check_leaf_ok(value: Any) -> bool:
    if isinstance(value, dict):
        return all(_check_leaf_ok(item) for item in value.values())
    if isinstance(value, list):
        return all(_check_leaf_ok(item) for item in value)
    return bool(value)


def _capture_trigger_declared(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    trigger = payload.get("trigger")
    if not isinstance(trigger, dict):
        return False
    return bool(_clean_values([trigger.get("message", "")])) and _capture_target_metadata_declared(payload)


def _capture_any_check_ok(payload: Any, names: tuple[str, ...]) -> bool:
    if not isinstance(payload, dict):
        return False
    checks = payload.get("checks")
    if not isinstance(checks, dict):
        return False
    for name in names:
        value = checks.get(name)
        if value is True:
            return True
        if isinstance(value, dict) and any(bool(item) for item in value.values()):
            return True
    return False


def _capture_all_checks_ok(payload: Any, names: tuple[str, ...]) -> bool:
    return all(_capture_check_ok(payload, name) for name in names)


def _capture_check_ok(payload: Any, name: str) -> bool:
    if not isinstance(payload, dict):
        return False
    checks = payload.get("checks")
    if not isinstance(checks, dict):
        return False
    return checks.get(name) is True


def _capture_napcat_action_log_declared(payload: Any) -> bool:
    trigger = _capture_trigger(payload)
    return bool(_clean_values([trigger.get("napcat_action_log", "")]))


def _capture_napcat_action_log_baseline_declared(payload: Any) -> bool:
    trigger = _capture_trigger(payload)
    return bool(_clean_values([trigger.get("baseline_napcat_action_log", "")]))


def _capture_napcat_action_screenshots_declared(payload: Any) -> bool:
    trigger = _capture_trigger(payload)
    screenshots = trigger.get("napcat_action_screenshots", [])
    if isinstance(screenshots, list):
        return bool(_clean_values(screenshots))
    return bool(_clean_values([screenshots]))


def _capture_log_success_required(payload: Any) -> bool:
    return _capture_check_ok(payload, "napcat_structured_send_action_present") or _capture_target_metadata_declared(payload)


def _capture_target_metadata_declared(payload: Any) -> bool:
    trigger = _capture_trigger(payload)
    return bool(_clean_values([trigger.get("qq_group_id", ""), trigger.get("qq_user_id", "")]))


def _capture_gate_result_declared(payload: Any) -> bool:
    return isinstance(payload, dict) and "gate_result" in payload


def _capture_required_checks_declared(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    required_checks = payload.get("required_checks")
    return isinstance(required_checks, list) and bool(required_checks)


def _capture_required_checks_all_ok(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    required_checks = payload.get("required_checks")
    if not isinstance(required_checks, list) or not required_checks:
        return False
    return all(isinstance(item, dict) and item.get("ok") is True for item in required_checks)


def _capture_result_summary_declared(payload: Any) -> bool:
    return isinstance(payload, dict) and isinstance(payload.get("summary"), dict)


def _capture_summary_matches_result(summary_payload: Any, result_payload: Any) -> bool:
    if not isinstance(summary_payload, dict) or not isinstance(result_payload, dict):
        return False
    embedded = result_payload.get("summary")
    if not isinstance(embedded, dict):
        return False
    return _without_lab_metadata(embedded) == _without_lab_metadata(summary_payload)


def _without_lab_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in LAB_METADATA_KEYS}


def _capture_gate_result_ok(payload: Any) -> bool:
    gate_result = _capture_gate_result(payload)
    return gate_result.get("ok") is True


def _capture_gate_result_body_ok(payload: Any) -> bool:
    body = _capture_gate_result(payload).get("body")
    if not isinstance(body, dict):
        return False
    return _payload_declares_ok(body) and _payload_summary_has_no_failures(body) and _payload_checks_all_ok(body)


def _capture_gate_result(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    gate_result = payload.get("gate_result")
    return gate_result if isinstance(gate_result, dict) else {}


def _capture_trigger(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    trigger = payload.get("trigger")
    return trigger if isinstance(trigger, dict) else {}


def _int_value(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def _artifact_summary(path: Path, payload: Any) -> dict[str, Any]:
    summary: dict[str, Any] = {"path": str(path), "loaded": payload is not None}
    if isinstance(payload, dict):
        summary["ok"] = payload.get("ok")
        if "summary" in payload:
            summary["summary"] = payload.get("summary")
        if "capture_ok" in payload:
            summary["capture_ok"] = payload.get("capture_ok")
        if "capture_failures" in payload:
            summary["capture_failures"] = payload.get("capture_failures")
    return summary


def _add_check(checks: list[dict[str, Any]], name: str, ok: bool, message: str, **data: Any) -> None:
    item: dict[str, Any] = {"name": name, "ok": bool(ok), "message": message}
    if data:
        item["data"] = data
    checks.append(item)


def _napcat_action_log_baseline_path(args: argparse.Namespace, artifact_dir: Path) -> Path:
    suffix = Path(str(getattr(args, "napcat_action_log", "") or "")).suffix or ".log"
    return artifact_dir / "before" / f"napcat-action-log.baseline{suffix}"


def _copy_artifact_command(source: str, destination: Path) -> str:
    return (
        f"New-Item -ItemType Directory -Force {_quote_part(str(destination.parent))} | Out-Null; "
        f"Copy-Item -LiteralPath {_quote_part(source)} -Destination {_quote_part(str(destination))} -Force"
    )


def _quote_cmd(command: list[str]) -> str:
    return " ".join(_quote_part(part) for part in command)


def _redirect_command(command: list[str], output_path: Path) -> str:
    return f"{_quote_cmd(command)} > {_quote_part(str(output_path))}"


def _quote_part(part: str) -> str:
    text = str(part)
    if not text:
        return '""'
    if any(char.isspace() for char in text) or any(char in text for char in '"&|<>'):
        return '"' + text.replace('"', '\\"') + '"'
    return text


def _emit(payload: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if "commands" in payload:
        for name, command in payload["commands"].items():
            print(f"{name}:")
            print(f"  {command}")
        if "artifact_commands" in payload:
            print("artifact_commands:")
            for name, command in payload["artifact_commands"].items():
                print(f"  {name}:")
                print(f"    {command}")
        if "acceptance_steps" in payload:
            print("acceptance_steps:")
            for step in payload["acceptance_steps"]:
                print(f"  {step['order']}. {step['name']} ({step['kind']})")
                print(f"     {step['note']}")
                if step.get("command"):
                    print(f"     command: {step['command']}")
        return
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
