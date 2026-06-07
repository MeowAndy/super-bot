"""External deployment evidence checks for a running super-bot control server."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .smoke import (
    _add_check,
    _append_response_check,
    _control_get,
    _control_post,
    _expectation_args,
    _payload_list,
    _str_arg,
    _token_arg_or_env,
)
from . import diagnostics as runtime_diagnostics

RESERVED_SMOKE_SELF_IDS = {"superbot-smoke", "smoke-self"}


@dataclass(frozen=True, slots=True)
class ExpectedFrameworkRoot:
    framework: str
    root_path: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect super-bot external deployment evidence.")
    parser.add_argument("--control-url", default="http://127.0.0.1:8612", help="Base URL of the control server.")
    parser.add_argument("--api-token", default="", help="Control API token. Defaults to SUPERBOT_API_TOKEN.")
    parser.add_argument("--timeout", type=float, default=5.0, help="Network timeout in seconds.")
    parser.add_argument(
        "--expect-onebot-self-id",
        action="append",
        default=[],
        help="Require a real connected NapCat/OneBot self_id. The built-in smoke self_id is rejected by default.",
    )
    parser.add_argument(
        "--expect-framework-root",
        action="append",
        default=[],
        metavar="FRAMEWORK=PATH",
        help="Require an enabled scanner for a real framework root and a successful live scan.",
    )
    parser.add_argument(
        "--allow-smoke-self-id",
        action="store_true",
        help="Allow reserved smoke self_id values. Intended only for local harness tests.",
    )
    parser.add_argument(
        "--allow-workspace-framework-root",
        action="store_true",
        help="Allow framework roots under the current workspace. Intended only for fixtures or lab tests.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    payload = run(args)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not payload["ok"]:
        raise SystemExit(2)


def run(args: argparse.Namespace) -> dict[str, Any]:
    token = _token_arg_or_env(args.api_token, "SUPERBOT_API_TOKEN")
    control_url = _str_arg(args.control_url)
    checks: list[dict[str, Any]] = []
    expected_self_ids = _expectation_args(args.expect_onebot_self_id, "expect_onebot_self_id", checks)
    expected_roots = _framework_root_args(args.expect_framework_root, checks)

    if not expected_self_ids:
        _add_check(
            checks,
            "onebot_external_expectation_declared",
            False,
            "at least one real NapCat/OneBot self_id must be provided",
        )
    if not expected_roots:
        _add_check(
            checks,
            "framework_root_expectation_declared",
            False,
            "at least one real external framework root must be provided",
        )

    health = _control_get(control_url, "/health", "", timeout=args.timeout)
    _append_response_check(checks, "control_health", health, lambda body: body.get("ok") is True)

    status = _control_get(control_url, "/api/status", token, timeout=args.timeout)
    _append_response_check(checks, "control_status", status, lambda body: body.get("ok") is True)

    scanners = _control_get(control_url, "/api/scanners", token, timeout=args.timeout)
    _append_response_check(checks, "control_scanners", scanners, lambda body: isinstance(body.get("scanners"), list))

    connections = _control_get(control_url, "/api/connections", token, timeout=args.timeout)
    _append_response_check(checks, "control_connections", connections, lambda body: isinstance(body.get("connections"), list))

    scan_all = _control_post(control_url, "/api/scanners/scan-all", token, timeout=args.timeout)
    _append_response_check(checks, "scanner_scan_all", scan_all, lambda body: isinstance(body.get("scans"), list))

    capabilities = _control_get(control_url, "/api/capabilities", token, timeout=args.timeout)
    _append_response_check(checks, "control_capabilities", capabilities, lambda body: isinstance(body.get("capabilities"), list))

    traces = _control_get(control_url, "/api/traces?redacted=false", token, timeout=args.timeout)
    _append_response_check(checks, "control_traces", traces, lambda body: isinstance(body.get("traces"), list))

    scanner_items = _payload_list(scanners, "scanners")
    connection_items = _payload_list(connections, "connections")
    scan_items = _payload_list(scan_all, "scans")
    capability_items = _payload_list(capabilities, "capabilities")
    trace_items = _payload_list(traces, "traces")

    scan_errors = [
        {"framework": str(item.get("framework", "")), "error": str(item.get("error", ""))}
        for item in scan_items
        if str(item.get("error", ""))
    ]
    _add_check(
        checks,
        "scanner_scan_all_clean",
        bool(scan_all.get("ok")) and not scan_errors,
        "live scan-all ran without scanner errors",
        errors=scan_errors,
    )

    _check_onebot_evidence(
        checks,
        expected_self_ids,
        connection_items,
        trace_items,
        allow_smoke_self_id=bool(args.allow_smoke_self_id),
    )
    _check_framework_evidence(
        checks,
        expected_roots,
        scanner_items,
        scan_items,
        capability_items,
        trace_items,
        allow_workspace_root=bool(args.allow_workspace_framework_root),
    )

    failed = sum(1 for check in checks if not check["ok"])
    passed = len(checks) - failed
    return {
        "ok": failed == 0,
        "summary": {"passed": passed, "failed": failed},
        "evidence": {
            "connections": runtime_diagnostics.redact_value(connection_items),
            "scanners": runtime_diagnostics.redact_value(scanner_items),
            "scans": runtime_diagnostics.redact_value(scan_items),
            "capabilities": runtime_diagnostics.redact_value(capability_items),
            "traces": [_trace_evidence_brief(item) for item in trace_items],
        },
        "checks": checks,
    }


def _framework_root_args(values: list[Any], checks: list[dict[str, Any]]) -> list[ExpectedFrameworkRoot]:
    expected: list[ExpectedFrameworkRoot] = []
    seen: set[str] = set()
    for raw in values:
        value = _str_arg(raw)
        if not value:
            _add_check(checks, "expect_framework_root:empty", False, "expect-framework-root value must not be empty")
            continue
        if "=" not in value:
            _add_check(
                checks,
                f"expect_framework_root:{value}",
                False,
                "expect-framework-root must use FRAMEWORK=PATH",
            )
            continue
        framework, root_path = (part.strip() for part in value.split("=", 1))
        if not framework or not root_path:
            _add_check(
                checks,
                f"expect_framework_root:{value}",
                False,
                "expect-framework-root framework and path must not be empty",
            )
            continue
        if framework in seen:
            _add_check(
                checks,
                f"expect_framework_root:{framework}:duplicate",
                False,
                "only one expected root may be provided per framework",
            )
            continue
        seen.add(framework)
        expected.append(ExpectedFrameworkRoot(framework=framework, root_path=root_path))
    return expected


def _check_onebot_evidence(
    checks: list[dict[str, Any]],
    expected_self_ids: list[str],
    connection_items: list[dict[str, Any]],
    trace_items: list[dict[str, Any]],
    *,
    allow_smoke_self_id: bool,
) -> None:
    connection_self_ids = {str(item.get("self_id", "")).strip() for item in connection_items}
    for self_id in expected_self_ids:
        reserved = _is_reserved_smoke_self_id(self_id)
        _add_check(
            checks,
            f"expect_real_self_id:{self_id}",
            allow_smoke_self_id or not reserved,
            "expected OneBot self_id is not a reserved smoke identity",
            self_id=self_id,
            reserved_smoke_self_ids=sorted(RESERVED_SMOKE_SELF_IDS),
        )
        _add_check(
            checks,
            f"onebot_connection_visible:{self_id}",
            self_id in connection_self_ids,
            "expected OneBot self_id is visible in /api/connections",
            self_id=self_id,
            connection_self_ids=sorted(connection_self_ids),
        )
        _add_check(
            checks,
            f"onebot_connection_trace:{self_id}",
            _has_onebot_connection_trace(trace_items, self_id),
            "OneBot connection_registered trace exists for the expected self_id",
            self_id=self_id,
        )


def _check_framework_evidence(
    checks: list[dict[str, Any]],
    expected_roots: list[ExpectedFrameworkRoot],
    scanner_items: list[dict[str, Any]],
    scan_items: list[dict[str, Any]],
    capability_items: list[dict[str, Any]],
    trace_items: list[dict[str, Any]],
    *,
    allow_workspace_root: bool,
) -> None:
    scanners_by_framework = {str(item.get("framework", "")).strip(): item for item in scanner_items}
    scans_by_framework = {str(item.get("framework", "")).strip(): item for item in scan_items}
    workspace = Path.cwd()
    for expected in expected_roots:
        root = Path(expected.root_path).expanduser()
        scanner = scanners_by_framework.get(expected.framework)
        scan = scans_by_framework.get(expected.framework)
        configured_root = str(scanner.get("root_path", "")) if scanner else ""
        root_exists = root.exists() and root.is_dir()
        root_inside_workspace = _path_inside(root, workspace)
        root_matches_config = bool(scanner) and _same_path(configured_root, expected.root_path)
        scan_error = str(scan.get("error", "")) if scan else ""
        scanned_plugins = _nonnegative_int(scan.get("scanned_plugins", 0)) if scan else 0
        learned_capabilities = _nonnegative_int(scan.get("learned_capabilities", 0)) if scan else 0

        _add_check(
            checks,
            f"framework_root_exists:{expected.framework}",
            root_exists,
            "expected framework root exists and is a directory",
            framework=expected.framework,
            root_path=expected.root_path,
        )
        _add_check(
            checks,
            f"framework_root_outside_workspace:{expected.framework}",
            allow_workspace_root or not root_inside_workspace,
            "expected framework root is outside the current workspace",
            framework=expected.framework,
            root_path=expected.root_path,
            workspace=str(workspace),
        )
        _add_check(
            checks,
            f"framework_scanner_configured:{expected.framework}",
            bool(scanner) and root_matches_config,
            "enabled scanner config points at the expected framework root",
            framework=expected.framework,
            expected_root=expected.root_path,
            configured_root=configured_root,
        )
        _add_check(
            checks,
            f"framework_scanner_enabled:{expected.framework}",
            bool(scanner) and bool(scanner.get("enabled")),
            "scanner is enabled for the expected framework",
            framework=expected.framework,
        )
        _add_check(
            checks,
            f"framework_scan_result:{expected.framework}",
            bool(scan) and not bool(scan.get("skipped")) and not scan_error,
            "live scan-all returned a non-skipped result without errors for the expected framework",
            framework=expected.framework,
            scan=scan or {},
        )
        _add_check(
            checks,
            f"framework_scan_learned:{expected.framework}",
            scanned_plugins > 0 and learned_capabilities > 0,
            "live scan discovered plugins and learned capabilities for the expected framework",
            framework=expected.framework,
            scanned_plugins=scanned_plugins,
            learned_capabilities=learned_capabilities,
        )
        _add_check(
            checks,
            f"framework_capability_loaded:{expected.framework}",
            any(str(item.get("framework", "")) == expected.framework for item in capability_items),
            "capability index contains learned capabilities from the expected framework",
            framework=expected.framework,
        )
        _add_check(
            checks,
            f"framework_scan_trace:{expected.framework}",
            _has_scan_all_trace(trace_items, expected.framework),
            "scanner scan_all_completed trace includes the expected framework",
            framework=expected.framework,
        )


def _is_reserved_smoke_self_id(value: str) -> bool:
    normalized = str(value or "").strip().casefold()
    return normalized in RESERVED_SMOKE_SELF_IDS or normalized.startswith("superbot-smoke")


def _has_onebot_connection_trace(trace_items: list[dict[str, Any]], self_id: str) -> bool:
    for item in trace_items:
        if str(item.get("stage", "")) != "onebot" or str(item.get("message", "")) != "connection_registered":
            continue
        data = item.get("data", {})
        if isinstance(data, dict) and str(data.get("self_id", "")).strip() == self_id:
            return True
    return False


def _has_scan_all_trace(trace_items: list[dict[str, Any]], framework: str) -> bool:
    for item in trace_items:
        if str(item.get("stage", "")) != "scanner" or str(item.get("message", "")) != "scan_all_completed":
            continue
        data = item.get("data", {})
        if not isinstance(data, dict):
            continue
        results = data.get("results", [])
        if not isinstance(results, list):
            continue
        for result in results:
            if isinstance(result, dict) and str(result.get("framework", "")).strip() == framework:
                return True
    return False


def _trace_evidence_brief(item: dict[str, Any]) -> dict[str, Any]:
    brief: dict[str, Any] = {}
    for key in ("trace_id", "created_at", "stage", "message"):
        if key in item:
            brief[key] = item.get(key)
    data = item.get("data", {})
    if isinstance(data, dict):
        safe_data = _trace_safe_data(data)
        if safe_data:
            brief["data"] = safe_data
    return runtime_diagnostics.redact_value(brief)


def _trace_safe_data(data: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key in (
        "dispatch_id",
        "self_id",
        "capability_id",
        "framework",
        "action",
        "delivery_mode",
        "risk_level",
    ):
        value = data.get(key)
        if _has_value(value):
            safe[key] = value
    target = _safe_target(data)
    if target:
        safe["target"] = target
    payload = data.get("payload")
    if isinstance(payload, dict):
        if _has_value(payload.get("capability_id")) and "capability_id" not in safe:
            safe["capability_id"] = payload.get("capability_id")
        if _has_value(payload.get("framework")) and "framework" not in safe:
            safe["framework"] = payload.get("framework")
        if _has_value(payload.get("command")):
            safe["has_rendered_command"] = True
        payload_target = _safe_target(payload)
        if payload_target and "target" not in safe:
            safe["target"] = payload_target
    results = data.get("results")
    if isinstance(results, list):
        frameworks = [
            str(result.get("framework", "")).strip()
            for result in results
            if isinstance(result, dict) and str(result.get("framework", "")).strip()
        ]
        if frameworks:
            safe["frameworks"] = sorted(set(frameworks))
    return safe


def _safe_target(value: dict[str, Any]) -> dict[str, Any]:
    target = value.get("target")
    if isinstance(target, dict):
        return {
            key: target.get(key)
            for key in ("type", "group_id", "user_id")
            if _has_value(target.get(key))
        }
    session = value.get("session")
    if isinstance(session, dict):
        target = {
            key: session.get(key)
            for key in ("group_id", "user_id")
            if _has_value(session.get(key))
        }
        if target:
            return target
    target = {
        key: value.get(key)
        for key in ("group_id", "user_id")
        if _has_value(value.get(key))
    }
    return target


def _has_value(value: Any) -> bool:
    return str(value or "").strip() != ""


def _same_path(left: str, right: str) -> bool:
    return _normalized_path(left) == _normalized_path(right)


def _path_inside(child: Path, parent: Path) -> bool:
    try:
        return os.path.commonpath([_normalized_path(child), _normalized_path(parent)]) == _normalized_path(parent)
    except ValueError:
        return False


def _normalized_path(value: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(os.fspath(value))))


def _nonnegative_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


if __name__ == "__main__":  # pragma: no cover
    main()
