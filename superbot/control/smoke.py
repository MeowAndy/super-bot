"""Deployment smoke checks for a running super-bot control server."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Any
from urllib import error, request
from urllib.parse import urlparse

from superbot.capabilities import CapabilityCard
from superbot.llm import DecisionProviderError, decision_from_response_payload, decision_request_payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run super-bot deployment smoke checks.")
    parser.add_argument("--control-url", default="http://127.0.0.1:8612", help="Base URL of the control server.")
    parser.add_argument("--api-token", default="", help="Control API token. Defaults to SUPERBOT_API_TOKEN.")
    parser.add_argument("--timeout", type=float, default=5.0, help="Network timeout in seconds.")
    parser.add_argument("--expect-self-id", action="append", default=[], help="Require a connected OneBot self_id.")
    parser.add_argument("--expect-capability", action="append", default=[], help="Require a learned capability ID.")
    parser.add_argument("--expect-enabled-capability", action="append", default=[], help="Require a learned capability ID that is enabled.")
    parser.add_argument("--expect-framework", action="append", default=[], help="Require at least one capability from a framework.")
    parser.add_argument(
        "--expect-enabled-framework",
        action="append",
        default=[],
        help="Require at least one enabled capability from a framework.",
    )
    parser.add_argument("--expect-scanner", action="append", default=[], help="Require a configured scanner framework.")
    parser.add_argument(
        "--expect-enabled-scanner",
        action="append",
        default=[],
        help="Require a configured scanner framework that is enabled.",
    )
    parser.add_argument(
        "--expect-delivery-mode",
        action="append",
        default=[],
        help="Require the policy delivery.default_mode value.",
    )
    parser.add_argument("--expect-owner", action="append", default=[], help="Require a permissions.owners ID.")
    parser.add_argument(
        "--expect-trace",
        action="append",
        default=[],
        help="Require at least one trace entry matching stage:message.",
    )
    parser.add_argument("--require-capabilities", action="store_true", help="Fail if no capabilities are loaded.")
    parser.add_argument("--require-enabled-capability", action="store_true", help="Fail if no enabled capabilities are loaded.")
    parser.add_argument("--require-scanners", action="store_true", help="Fail if no scanners are configured.")
    parser.add_argument("--require-enabled-scanner", action="store_true", help="Fail if no configured scanner is enabled.")
    parser.add_argument("--require-clean-scan", action="store_true", help="Run all configured scanners and fail if any scan reports an error.")
    parser.add_argument("--require-onebot-connection", action="store_true", help="Fail if no OneBot connections are visible.")
    parser.add_argument(
        "--require-onebot-smoke-connection",
        action="store_true",
        help="Fail unless the optional OneBot smoke WebSocket appears in /api/connections while connected.",
    )
    parser.add_argument("--require-control-api-token", action="store_true", help="Fail if the control API does not require a token.")
    parser.add_argument(
        "--require-loopback-control-host",
        action="store_true",
        help="Fail if the control server is not bound to a loopback host.",
    )
    parser.add_argument(
        "--require-high-risk-owner-policy",
        action="store_true",
        help="Fail if permissions.high_risk_requires_owner is not true.",
    )
    parser.add_argument("--require-task-orchestrator", action="store_true", help="Fail if the task orchestrator is not enabled.")
    parser.add_argument("--require-app-started", action="store_true", help="Fail if the app lifecycle has not started.")
    parser.add_argument(
        "--require-llm-decision-provider",
        action="store_true",
        help="Fail unless the running service has an LLM decision provider configured and the provider returns a usable decision.",
    )
    parser.add_argument(
        "--require-persistent-stores",
        action="store_true",
        help="Fail if capability, policy, and scanner store paths are not configured or their files do not exist.",
    )
    parser.add_argument(
        "--require-writable-stores",
        action="store_true",
        help="Fail if configured capability, policy, and scanner stores are not reported writable.",
    )
    parser.add_argument("--onebot-ws-url", default="", help="Optional OneBot reverse WebSocket URL to handshake.")
    parser.add_argument("--onebot-token", default="", help="OneBot WebSocket token. Defaults to SUPERBOT_ONEBOT_TOKEN.")
    parser.add_argument("--onebot-self-id", default="superbot-smoke", help="Self ID used for the optional WS handshake.")
    parser.add_argument(
        "--llm-decision-url",
        default="",
        help="Optional LLM decision provider URL for --require-llm-decision-provider. Defaults to SUPERBOT_LLM_DECISION_URL.",
    )
    parser.add_argument(
        "--llm-decision-token",
        default="",
        help="Optional bearer token for the LLM decision provider. Defaults to SUPERBOT_LLM_DECISION_TOKEN.",
    )
    parser.add_argument(
        "--llm-decision-smoke-message",
        default="superbot smoke provider probe",
        help="Message sent to the LLM decision provider during the optional smoke probe.",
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
    expected_capabilities = _expectation_args(args.expect_capability, "expect_capability", checks)
    expected_enabled_capabilities = _expectation_args(
        args.expect_enabled_capability,
        "expect_enabled_capability",
        checks,
    )
    expected_frameworks = _expectation_args(args.expect_framework, "expect_framework", checks)
    expected_enabled_frameworks = _expectation_args(
        args.expect_enabled_framework,
        "expect_enabled_framework",
        checks,
    )
    expected_scanners = _expectation_args(args.expect_scanner, "expect_scanner", checks)
    expected_enabled_scanners = _expectation_args(
        args.expect_enabled_scanner,
        "expect_enabled_scanner",
        checks,
    )
    expected_delivery_modes = _expectation_args(args.expect_delivery_mode, "expect_delivery_mode", checks)
    expected_owners = _expectation_args(args.expect_owner, "expect_owner", checks)
    expected_self_ids = _expectation_args(args.expect_self_id, "expect_self_id", checks)
    expected_traces = _expectation_args(args.expect_trace, "expect_trace", checks)
    onebot_smoke_connection_items: list[dict[str, Any]] = []
    policy_checks_required = bool(
        expected_delivery_modes
        or expected_owners
        or args.require_high_risk_owner_policy
    )

    health = _control_get(control_url, "/health", "", timeout=args.timeout)
    _append_response_check(checks, "control_health", health, lambda body: body.get("ok") is True)

    status = _control_get(control_url, "/api/status", token, timeout=args.timeout)
    _append_response_check(checks, "control_status", status, lambda body: body.get("ok") is True)

    scanners = _control_get(control_url, "/api/scanners", token, timeout=args.timeout)
    _append_response_check(checks, "control_scanners", scanners, lambda body: isinstance(body.get("scanners"), list))
    scanner_items = _payload_list(scanners, "scanners")

    connections = _control_get(control_url, "/api/connections", token, timeout=args.timeout)
    _append_response_check(checks, "control_connections", connections, lambda body: isinstance(body.get("connections"), list))

    policies = _control_get(control_url, "/api/policies", token, timeout=args.timeout) if policy_checks_required else {}
    if policy_checks_required:
        _append_response_check(checks, "control_policies", policies, lambda body: isinstance(body.get("policies"), dict))

    if args.require_clean_scan:
        scan_all = _control_post(control_url, "/api/scanners/scan-all", token, timeout=args.timeout)
        _append_response_check(checks, "scanner_scan_all", scan_all, lambda body: isinstance(body.get("scans"), list))
        scan_items = _payload_list(scan_all, "scans")
        scan_errors = [
            {"framework": str(item.get("framework", "")), "error": str(item.get("error", ""))}
            for item in scan_items
            if str(item.get("error", ""))
        ]
        _add_check(
            checks,
            "scanner_scan_all_clean",
            bool(scan_all.get("ok")) and not scan_errors,
            "all configured scanners ran without errors",
            errors=scan_errors,
        )
        enabled_configured_frameworks = {
            str(item.get("framework", "")).strip()
            for item in scanner_items
            if bool(item.get("enabled")) and str(item.get("framework", "")).strip()
        }
        scanned_frameworks = {
            str(item.get("framework", "")).strip()
            for item in scan_items
            if str(item.get("framework", "")).strip()
        }
        missing_enabled_frameworks = sorted(enabled_configured_frameworks - scanned_frameworks)
        _add_check(
            checks,
            "scanner_scan_all_covers_enabled",
            bool(scan_all.get("ok")) and not missing_enabled_frameworks,
            "scan-all returned a result for every enabled scanner",
            missing_enabled=missing_enabled_frameworks,
            enabled=sorted(enabled_configured_frameworks),
            scanned=sorted(scanned_frameworks),
        )

    capabilities = _control_get(control_url, "/api/capabilities", token, timeout=args.timeout)
    _append_response_check(checks, "control_capabilities", capabilities, lambda body: isinstance(body.get("capabilities"), list))

    onebot_ws_url = _str_arg(args.onebot_ws_url)
    if onebot_ws_url:
        ws_token = _token_arg_or_env(args.onebot_token, "SUPERBOT_ONEBOT_TOKEN")
        if args.require_onebot_smoke_connection:
            onebot_smoke_checks = asyncio.run(
                _onebot_ws_connection_checks(
                    onebot_ws_url,
                    ws_token,
                    _str_arg(args.onebot_self_id),
                    control_url,
                    token,
                    args.timeout,
                )
            )
            checks.extend(onebot_smoke_checks)
            onebot_smoke_connection_items = _connection_items_from_smoke_checks(onebot_smoke_checks)
        else:
            checks.append(asyncio.run(_onebot_ws_handshake(onebot_ws_url, ws_token, _str_arg(args.onebot_self_id), args.timeout)))
    elif args.require_onebot_smoke_connection:
        _add_check(
            checks,
            "onebot_smoke_connection_visible",
            False,
            "--require-onebot-smoke-connection requires --onebot-ws-url",
        )

    traces = _control_get(control_url, "/api/traces", token, timeout=args.timeout) if expected_traces else {}
    if expected_traces:
        _append_response_check(checks, "control_traces", traces, lambda body: isinstance(body.get("traces"), list))

    status_body = _payload_body(status)
    capability_items = _payload_list(capabilities, "capabilities")
    enabled_capability_items = [item for item in capability_items if bool(item.get("enabled"))]
    connection_items = _payload_list(connections, "connections")
    if onebot_smoke_connection_items:
        connection_items = connection_items + onebot_smoke_connection_items
    trace_items = _payload_list(traces, "traces")
    policy_body = _payload_body(policies)
    policy_item = _dict_item(policy_body, "policies")
    delivery_policy = _dict_item(policy_item, "delivery")
    permission_policy = _dict_item(policy_item, "permissions")

    if args.require_control_api_token:
        control = _dict_item(status_body, "control")
        _add_check(
            checks,
            "control_api_token_required",
            bool(control.get("api_token_required")),
            "control API token is required",
        )
    if args.require_loopback_control_host:
        control = _dict_item(status_body, "control")
        host = str(control.get("host", "")).strip()
        _add_check(
            checks,
            "control_host_loopback",
            _is_loopback_host(host),
            "control server is bound to a loopback host",
            host=host,
        )
    if args.require_task_orchestrator:
        app = _dict_item(status_body, "app")
        _add_check(
            checks,
            "task_orchestrator_enabled",
            bool(app.get("task_orchestrator_enabled")),
            "task orchestrator is enabled",
        )
    if args.require_app_started:
        app = _dict_item(status_body, "app")
        _add_check(
            checks,
            "app_started",
            bool(app.get("started")),
            "app lifecycle has started",
        )
    if args.require_llm_decision_provider:
        _append_llm_decision_provider_checks(
            checks,
            status_body=status_body,
            capability_items=capability_items,
            url=_arg_or_env(args.llm_decision_url, "SUPERBOT_LLM_DECISION_URL"),
            token=_token_arg_or_env(args.llm_decision_token, "SUPERBOT_LLM_DECISION_TOKEN"),
            message=_str_arg(args.llm_decision_smoke_message),
            timeout=args.timeout,
        )
    if args.require_high_risk_owner_policy:
        actual = permission_policy.get("high_risk_requires_owner")
        _add_check(
            checks,
            "high_risk_owner_policy_required",
            actual is True,
            "high-risk capabilities require owner permission",
            actual=actual,
        )
    if args.require_persistent_stores:
        stores = _dict_item(status_body, "stores")
        missing_stores = [
            name
            for name in ("capabilities", "policies", "scanners")
            if not _dict_item(stores, name).get("configured")
        ]
        missing_store_files = [
            name
            for name in ("capabilities", "policies", "scanners")
            if _dict_item(stores, name).get("configured") and not _dict_item(stores, name).get("exists")
        ]
        _add_check(
            checks,
            "persistent_stores_configured",
            not missing_stores and not missing_store_files,
            "capability, policy, and scanner stores are configured and exist",
            missing=missing_stores,
            missing_files=missing_store_files,
        )
    if args.require_writable_stores:
        stores = _dict_item(status_body, "stores")
        unwritable_stores = [
            {
                "name": name,
                "path": str(_dict_item(stores, name).get("path", "")),
                "reason": _store_unwritable_reason(_dict_item(stores, name)),
            }
            for name in ("capabilities", "policies", "scanners")
            if not _dict_item(stores, name).get("configured") or not _dict_item(stores, name).get("writable")
        ]
        _add_check(
            checks,
            "persistent_stores_writable",
            not unwritable_stores,
            "capability, policy, and scanner stores are writable",
            unwritable=unwritable_stores,
        )
    if args.require_capabilities:
        _add_check(checks, "capabilities_loaded", bool(capability_items), "at least one capability is loaded")
    if args.require_enabled_capability:
        _add_check(
            checks,
            "enabled_capability_loaded",
            bool(enabled_capability_items),
            "at least one enabled capability is loaded",
        )
    if args.require_scanners:
        _add_check(checks, "scanners_configured", bool(scanner_items), "at least one scanner is configured")
    if args.require_enabled_scanner:
        _add_check(
            checks,
            "scanner_enabled",
            any(bool(item.get("enabled")) for item in scanner_items),
            "at least one configured scanner is enabled",
        )
    if args.require_onebot_connection:
        _add_check(checks, "onebot_connection_present", bool(connection_items), "at least one OneBot connection is visible")

    capability_ids = {str(item.get("capability_id", "")) for item in capability_items}
    capability_frameworks = {str(item.get("framework", "")) for item in capability_items}
    enabled_capability_ids = {str(item.get("capability_id", "")) for item in enabled_capability_items}
    enabled_capability_frameworks = {str(item.get("framework", "")) for item in enabled_capability_items}
    scanner_frameworks = {str(item.get("framework", "")) for item in scanner_items}
    enabled_scanner_frameworks = {
        str(item.get("framework", ""))
        for item in scanner_items
        if bool(item.get("enabled"))
    }
    connection_self_ids = {str(item.get("self_id", "")) for item in connection_items}
    actual_delivery_mode = str(delivery_policy.get("default_mode", ""))
    owner_ids = _str_list(permission_policy.get("owners", []))

    for capability_id in expected_capabilities:
        _add_check(
            checks,
            f"expect_capability:{capability_id}",
            capability_id in capability_ids,
            f"capability is loaded: {capability_id}",
        )
    for capability_id in expected_enabled_capabilities:
        _add_check(
            checks,
            f"expect_enabled_capability:{capability_id}",
            capability_id in enabled_capability_ids,
            f"capability is loaded and enabled: {capability_id}",
        )
    for framework in expected_frameworks:
        _add_check(
            checks,
            f"expect_framework:{framework}",
            framework in capability_frameworks,
            f"framework has learned capabilities: {framework}",
        )
    for framework in expected_enabled_frameworks:
        _add_check(
            checks,
            f"expect_enabled_framework:{framework}",
            framework in enabled_capability_frameworks,
            f"framework has enabled learned capabilities: {framework}",
        )
    for framework in expected_scanners:
        _add_check(
            checks,
            f"expect_scanner:{framework}",
            framework in scanner_frameworks,
            f"scanner is configured: {framework}",
        )
    for framework in expected_enabled_scanners:
        _add_check(
            checks,
            f"expect_enabled_scanner:{framework}",
            framework in enabled_scanner_frameworks,
            f"scanner is configured and enabled: {framework}",
        )
    for mode in expected_delivery_modes:
        _add_check(
            checks,
            f"expect_delivery_mode:{mode}",
            actual_delivery_mode == mode,
            f"delivery default mode matches: {mode}",
            expected=mode,
            actual=actual_delivery_mode,
        )
    for owner_id in expected_owners:
        _add_check(
            checks,
            f"expect_owner:{owner_id}",
            owner_id in owner_ids,
            f"policy owner is configured: {owner_id}",
            expected=owner_id,
            owners=owner_ids,
        )
    for self_id in expected_self_ids:
        _add_check(
            checks,
            f"expect_self_id:{self_id}",
            self_id in connection_self_ids,
            f"OneBot self_id is connected: {self_id}",
        )
    for spec in expected_traces:
        expected_trace = _parse_trace_expectation(spec)
        if expected_trace is None:
            _add_check(checks, f"expect_trace:{spec}", False, "trace expectation must be stage:message")
            continue
        stage, message = expected_trace
        _add_check(
            checks,
            f"expect_trace:{stage}:{message}",
            any(str(item.get("stage", "")) == stage and str(item.get("message", "")) == message for item in trace_items),
            f"trace exists: {stage}:{message}",
        )

    failed = sum(1 for check in checks if not check["ok"])
    passed = len(checks) - failed
    return {
        "ok": failed == 0,
        "summary": {"passed": passed, "failed": failed},
        "checks": checks,
    }


def _control_get(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
    url = base_url.rstrip("/") + path
    req = request.Request(url)
    if token:
        req.add_header("X-SuperBot-Token", token)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
            return {"ok": True, "status": response.status, "body": body}
    except Exception as exc:
        return {"ok": False, "message": _format_url_error(exc), "exception": type(exc).__name__}


def _control_post(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
    url = base_url.rstrip("/") + path
    req = request.Request(url, data=b"{}", method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-SuperBot-Token", token)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
            return {"ok": True, "status": response.status, "body": body}
    except Exception as exc:
        return {"ok": False, "message": _format_url_error(exc), "exception": type(exc).__name__}


def _llm_decision_provider_post(
    url: str,
    token: str,
    payload: dict[str, Any],
    *,
    timeout: float,
) -> dict[str, Any]:
    req = request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            body = json.loads(raw)
            return {"ok": True, "status": response.status, "body": body}
    except json.JSONDecodeError as exc:
        return {"ok": False, "message": f"invalid JSON response: {exc.msg}", "exception": type(exc).__name__}
    except Exception as exc:
        return {"ok": False, "message": _format_url_error(exc), "exception": type(exc).__name__}


def _append_response_check(
    checks: list[dict[str, Any]],
    name: str,
    response: dict[str, Any],
    predicate: Any,
) -> None:
    if not response["ok"]:
        _add_check(checks, name, False, response["message"], exception=response.get("exception"))
        return
    body = response["body"]
    _add_check(checks, name, bool(predicate(body)), f"{name} returned expected JSON", status=response.get("status"))


def _add_check(checks: list[dict[str, Any]], name: str, ok: bool, message: str, **data: Any) -> None:
    item: dict[str, Any] = {
        "name": name,
        "ok": bool(ok),
        "level": "pass" if ok else "fail",
        "message": message,
    }
    if data:
        item["data"] = data
    checks.append(item)


def _payload_list(response: dict[str, Any], key: str) -> list[dict[str, Any]]:
    if not response.get("ok"):
        return []
    items = response.get("body", {}).get(key, [])
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _payload_body(response: dict[str, Any]) -> dict[str, Any]:
    if not response.get("ok"):
        return {}
    body = response.get("body", {})
    return body if isinstance(body, dict) else {}


def _dict_item(value: dict[str, Any], key: str) -> dict[str, Any]:
    item = value.get(key, {})
    return item if isinstance(item, dict) else {}


def _append_llm_decision_provider_checks(
    checks: list[dict[str, Any]],
    *,
    status_body: dict[str, Any],
    capability_items: list[dict[str, Any]],
    url: str,
    token: str,
    message: str,
    timeout: float,
) -> None:
    app = _dict_item(status_body, "app")
    url = url or _str_arg(app.get("llm_decision_url"))
    provider_configured = bool(app.get("llm_decision_provider_configured"))
    _add_check(
        checks,
        "llm_decision_provider_configured",
        provider_configured,
        "running service has llm_decision_url configured",
    )
    if not provider_configured:
        _add_check(
            checks,
            "llm_decision_provider_reachable",
            False,
            "LLM decision provider probe requires the running service to be configured with llm_decision_url",
        )
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            False,
            "LLM decision provider probe was not run",
        )
        return

    if not message:
        _add_check(
            checks,
            "llm_decision_smoke_message",
            False,
            "--llm-decision-smoke-message value must not be empty",
        )
        _add_check(checks, "llm_decision_provider_reachable", False, "LLM decision provider probe was not run")
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            False,
            "LLM decision provider probe was not run",
        )
        return

    if not url:
        _add_check(
            checks,
            "llm_decision_provider_reachable",
            False,
            "--require-llm-decision-provider requires --llm-decision-url or SUPERBOT_LLM_DECISION_URL",
        )
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            False,
            "LLM decision provider probe was not run",
        )
        return

    url_error = _llm_provider_url_error(url)
    if url_error:
        _add_check(checks, "llm_decision_provider_reachable", False, url_error, url=url)
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            False,
            "LLM decision provider probe was not run",
        )
        return

    capability_cards, invalid_capabilities = _enabled_capability_cards(capability_items)
    if invalid_capabilities:
        _add_check(
            checks,
            "llm_decision_provider_reachable",
            False,
            "LLM decision provider probe was not run because live capability payload is invalid",
        )
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            False,
            "live capability payload contains entries that cannot be sent to the LLM decision provider",
            invalid_capabilities=invalid_capabilities,
        )
        return

    body, has_prefix = _llm_smoke_message_body(message)
    provider_payload = decision_request_payload(
        text=message,
        body=body,
        session_id="superbot-smoke",
        has_prefix=has_prefix,
        capabilities=capability_cards,
    )
    response = _llm_decision_provider_post(url, token, provider_payload, timeout=timeout)
    if not response.get("ok"):
        _add_check(
            checks,
            "llm_decision_provider_reachable",
            False,
            response.get("message", "LLM decision provider request failed"),
            exception=response.get("exception"),
        )
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            False,
            "LLM decision provider did not return a usable decision",
        )
        return

    _add_check(
        checks,
        "llm_decision_provider_reachable",
        True,
        "LLM decision provider returned JSON",
        status=response.get("status"),
    )
    try:
        decision = decision_from_response_payload(response.get("body"))
    except DecisionProviderError as exc:
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            False,
            str(exc),
            status=response.get("status"),
        )
        return

    enabled_capability_ids = {card.capability_id for card in capability_cards}
    if decision.should_call:
        target = str(decision.target_capability or "").strip()
        ok = target in enabled_capability_ids
        _add_check(
            checks,
            "llm_decision_provider_decision_usable",
            ok,
            "LLM decision provider selected an enabled live capability"
            if ok
            else "LLM decision provider selected a capability that is not enabled in the running service",
            should_call=decision.should_call,
            target_capability=target,
            enabled_capabilities=sorted(enabled_capability_ids),
            reason=decision.reason,
            confidence=decision.confidence,
        )
        return

    _add_check(
        checks,
        "llm_decision_provider_decision_usable",
        True,
        "LLM decision provider returned a valid no-call decision",
        should_call=decision.should_call,
        target_capability=decision.target_capability,
        reason=decision.reason,
        confidence=decision.confidence,
    )


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _enabled_capability_cards(items: list[dict[str, Any]]) -> tuple[list[CapabilityCard], list[dict[str, str]]]:
    cards: list[CapabilityCard] = []
    invalid: list[dict[str, str]] = []
    for item in items:
        if not bool(item.get("enabled", True)):
            continue
        try:
            cards.append(CapabilityCard.from_dict(item))
        except (KeyError, TypeError, ValueError) as exc:
            invalid.append(
                {
                    "capability_id": str(item.get("capability_id", "")),
                    "error": str(exc),
                }
            )
    return cards, invalid


def _llm_smoke_message_body(message: str) -> tuple[str, bool]:
    normalized = message.strip()
    for name in ("superbot", "super-bot"):
        if normalized.casefold().startswith(name):
            body = normalized[len(name) :].strip(" \t\r\n,:;")
            return body, True
    return normalized, False


def _llm_provider_url_error(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return "LLM decision URL must be an http or https URL"
    return ""


def _is_loopback_host(value: str) -> bool:
    host = str(value or "").strip().casefold()
    return host in {"127.0.0.1", "localhost", "::1"}


def _store_unwritable_reason(store: dict[str, Any]) -> str:
    if not store.get("configured"):
        return "not_configured"
    if not store.get("parent_exists", True):
        return "parent_missing"
    if not store.get("parent_writable", True):
        return "parent_not_writable"
    if store.get("exists") and not store.get("file_writable", True):
        return "file_not_writable"
    return "not_reported"


def _token_arg_or_env(value: str, env_name: str) -> str:
    token = str(value or "").strip()
    return token or os.environ.get(env_name, "").strip()


def _arg_or_env(value: str, env_name: str) -> str:
    item = _str_arg(value)
    return item or os.environ.get(env_name, "").strip()


def _str_arg(value: Any) -> str:
    return str(value or "").strip()


def _expectation_args(values: list[Any], option_name: str, checks: list[dict[str, Any]]) -> list[str]:
    normalized_values: list[str] = []
    for value in values:
        normalized = _str_arg(value)
        if not normalized:
            _add_check(
                checks,
                f"{option_name}:empty",
                False,
                f"{option_name.replace('_', '-')} value must not be empty",
            )
            continue
        normalized_values.append(normalized)
    return normalized_values


def _parse_trace_expectation(value: str) -> tuple[str, str] | None:
    if ":" not in value:
        return None
    stage, message = (part.strip() for part in value.split(":", 1))
    if not stage or not message:
        return None
    return stage, message


def _format_url_error(exc: Exception) -> str:
    if isinstance(exc, error.HTTPError):
        detail = exc.reason
        try:
            raw = exc.read().decode("utf-8")
            parsed = json.loads(raw)
            detail = parsed.get("error", {}).get("message") or detail
        except Exception:
            pass
        return f"HTTP {exc.code}: {detail}"
    return str(exc)


async def _onebot_ws_handshake(url: str, token: str, self_id: str, timeout: float) -> dict[str, Any]:
    try:
        import websockets
    except ImportError:
        return {
            "name": "onebot_ws_handshake",
            "ok": False,
            "level": "fail",
            "message": "optional websockets dependency is not installed",
        }

    headers = {"X-Self-ID": str(self_id)}
    if token:
        headers["X-SuperBot-Token"] = token
    try:
        async with await _websockets_connect(websockets, url, headers, timeout) as websocket:
            await websocket.send(
                json.dumps(
                    {
                        "post_type": "meta_event",
                        "meta_event_type": "lifecycle",
                        "sub_type": "connect",
                        "self_id": str(self_id),
                    },
                    ensure_ascii=False,
                )
            )
        return {
            "name": "onebot_ws_handshake",
            "ok": True,
            "level": "pass",
            "message": "OneBot reverse WebSocket accepted a smoke handshake",
            "data": {"self_id": str(self_id)},
        }
    except Exception as exc:
        return {
            "name": "onebot_ws_handshake",
            "ok": False,
            "level": "fail",
            "message": str(exc),
            "data": {"exception": type(exc).__name__},
        }


async def _onebot_ws_connection_checks(
    url: str,
    token: str,
    self_id: str,
    control_url: str,
    control_token: str,
    timeout: float,
) -> list[dict[str, Any]]:
    try:
        import websockets
    except ImportError:
        return [
            {
                "name": "onebot_ws_handshake",
                "ok": False,
                "level": "fail",
                "message": "optional websockets dependency is not installed",
            },
            {
                "name": "onebot_smoke_connection_visible",
                "ok": False,
                "level": "fail",
                "message": "optional websockets dependency is not installed",
            },
        ]

    headers = {"X-Self-ID": str(self_id)}
    if token:
        headers["X-SuperBot-Token"] = token
    try:
        async with await _websockets_connect(websockets, url, headers, timeout) as websocket:
            await websocket.send(
                json.dumps(
                    {
                        "post_type": "meta_event",
                        "meta_event_type": "lifecycle",
                        "sub_type": "connect",
                        "self_id": str(self_id),
                    },
                    ensure_ascii=False,
                )
            )
            await asyncio.sleep(0.05)
            connections = await asyncio.to_thread(
                _control_get,
                control_url,
                "/api/connections",
                control_token,
                timeout=timeout,
            )
            connection_items = _payload_list(connections, "connections")
            visible = any(str(item.get("self_id", "")) == str(self_id) for item in connection_items)
            return [
                {
                    "name": "onebot_ws_handshake",
                    "ok": True,
                    "level": "pass",
                    "message": "OneBot reverse WebSocket accepted a smoke handshake",
                    "data": {"self_id": str(self_id)},
                },
                {
                    "name": "onebot_smoke_connection_visible",
                    "ok": bool(connections.get("ok")) and visible,
                    "level": "pass" if bool(connections.get("ok")) and visible else "fail",
                    "message": "OneBot smoke self_id is visible in control connections",
                    "data": {
                        "self_id": str(self_id),
                        "connection_self_ids": [str(item.get("self_id", "")) for item in connection_items],
                        "connections": connection_items,
                        "connection_status": connections.get("status"),
                        "connection_error": connections.get("message", ""),
                    },
                },
            ]
    except Exception as exc:
        return [
            {
                "name": "onebot_ws_handshake",
                "ok": False,
                "level": "fail",
                "message": str(exc),
                "data": {"exception": type(exc).__name__},
            },
            {
                "name": "onebot_smoke_connection_visible",
                "ok": False,
                "level": "fail",
                "message": "OneBot reverse WebSocket smoke connection was not established",
                "data": {"exception": type(exc).__name__},
            },
        ]


async def _websockets_connect(websockets: Any, url: str, headers: dict[str, str], timeout: float) -> Any:
    kwargs = {"open_timeout": timeout, "close_timeout": timeout}
    try:
        return await websockets.connect(url, additional_headers=headers, **kwargs)
    except TypeError:
        return await websockets.connect(url, extra_headers=headers, **kwargs)


def _connection_items_from_smoke_checks(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for check in checks:
        if check.get("name") != "onebot_smoke_connection_visible":
            continue
        data = check.get("data", {})
        if not isinstance(data, dict):
            return []
        connections = data.get("connections", [])
        if not isinstance(connections, list):
            return []
        return [item for item in connections if isinstance(item, dict)]
    return []


if __name__ == "__main__":  # pragma: no cover
    main()
