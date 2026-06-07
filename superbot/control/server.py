"""Minimal HTTP control surface for local operations on port 8612."""

from __future__ import annotations

import asyncio
from argparse import Namespace
from contextlib import nullcontext
import json
import os
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .. import __version__
from ..adapters.onebot.v11.constants import DEFAULT_ONEBOT_V11_WS_PATH, DEFAULT_ONEBOT_V11_WS_PORT
from ..capabilities import (
    VALID_CAPABILITY_DELIVERY_MODES,
    VALID_CONFIRMATION_POLICIES,
    VALID_DELIVERY_MODES,
    VALID_RISK_LEVELS,
    CapabilityCard,
    CapabilityIndex,
    validate_capability_permissions,
)
from ..audit import TraceLog
from ..delivery.policy import require_delivery_override_key
from ..llm import (
    DecisionProviderError,
    TriggerGate,
    build_decision_provider_from_config,
    validate_decision_provider_config,
)
from ..scanners.registry import SCANNER_TYPES
from ..utils.files import atomic_write_text
from ..utils.serialization import json_safe
from . import diagnostics as runtime_diagnostics
from . import production_acceptance as acceptance_tools
from .dashboard import render_dashboard_html
from .evidence import RESERVED_SMOKE_SELF_IDS

MAX_JSON_BODY_BYTES = 1_048_576
MAX_OVERSIZED_BODY_DRAIN_BYTES = MAX_JSON_BODY_BYTES + 65_536
DEFAULT_ONEBOT_WS_PORT = DEFAULT_ONEBOT_V11_WS_PORT
DEFAULT_ONEBOT_WS_PATH = DEFAULT_ONEBOT_V11_WS_PATH
ONEBOT_CONTROL_ACTIONS = frozenset({"get_status", "get_login_info", "send_private_msg", "send_group_msg"})
ONEBOT_SEND_ACTIONS = frozenset({"send_private_msg", "send_group_msg"})
ONEBOT_CONTROL_TIMEOUT_DEFAULT = 10.0
ONEBOT_CONTROL_TIMEOUT_MAX = 30.0
ONEBOT_CONTROL_MESSAGE_MAX_CHARS = 1000
ARTIFACT_JSON_READ_LIMIT_BYTES = 512 * 1024
ARTIFACT_FAILED_ITEM_LIMIT = 8
ARTIFACT_READINESS_RUN_LIMIT = 5
ACTION_ITEM_LIMIT = 12
ACTION_TARGETS = {
    "control_api_token": "#production-start-card",
    "task_orchestrator": "#production-start-card",
    "llm_provider": "#llm-provider-card",
    "onebot_reverse_ws": "#production-start-card",
    "real_onebot_connection": "#onebot-guide-card",
    "external_framework_root": "#scanner-guide-card",
    "enabled_capability": "#capability-guide-card",
    "owner_policy": "#policy-guide-card",
    "production_diagnostics": "#diagnostics-card",
    "qq_closed_loop_trace": "#traces-card",
    "production_artifacts": "#artifact-browser-card",
}
ACTION_PRIORITY = {
    "control_api_token": 10,
    "onebot_reverse_ws": 20,
    "task_orchestrator": 30,
    "llm_provider": 40,
    "real_onebot_connection": 50,
    "external_framework_root": 60,
    "enabled_capability": 70,
    "owner_policy": 80,
    "production_diagnostics": 90,
    "qq_closed_loop_trace": 100,
    "production_artifacts": 110,
}
ACTION_SOURCE_LABELS = {
    "control_api_token": "生产启动",
    "task_orchestrator": "生产启动",
    "llm_provider": "AI 供应商",
    "onebot_reverse_ws": "生产启动",
    "real_onebot_connection": "NapCat 接入",
    "external_framework_root": "框架扫描",
    "enabled_capability": "能力启用",
    "owner_policy": "安全策略",
    "production_diagnostics": "运行诊断",
    "qq_closed_loop_trace": "运行日志",
    "production_artifacts": "产物中心",
}
SCANNER_FRAMEWORK_LABELS = {
    "yunzai": "Yunzai / TRSS-Yunzai",
    "astrbot": "AstrBot",
    "nonebot": "NoneBot",
    "gsuid_core": "GsuidCore",
    "koishi": "Koishi",
    "kivibot": "KiviBot",
}
SCANNER_FRAMEWORK_HINTS = {
    "yunzai": "通常选择 Yunzai 根目录，目录下应有 plugins/。",
    "astrbot": "通常选择 AstrBot 根目录，目录下可有 data/plugins/ 或 plugins/。",
    "nonebot": "通常选择 NoneBot 项目根目录，目录下可有 src/plugins/、plugins/ 或 nonebot_plugin/。",
    "gsuid_core": "通常选择 GsuidCore 根目录，目录下可有 plugins/ 或 gsuid_core/plugins/。",
    "koishi": "通常选择 Koishi 工作区根目录，目录下可有 external/、plugins/ 或 packages/。",
    "kivibot": "通常选择 KiviBot 根目录，目录下可有 plugins/。",
}


class _ControlHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class ControlAPIError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(message)


class ControlServer:
    """Small stdlib-based control server.

    The server intentionally exposes JSON primitives first. A richer WebUI can
    be layered over the same capability, trace, policy, and connection data.
    """

    def __init__(
        self,
        *,
        capability_index: CapabilityIndex,
        trace_log: TraceLog | None = None,
        connection_registry: Any | None = None,
        scanner_registry: Any | None = None,
        delivery_policy: Any | None = None,
        permission_policy: Any | None = None,
        app: Any | None = None,
        capability_store_path: str | Path | None = None,
        policy_store_path: str | Path | None = None,
        scanner_store_path: str | Path | None = None,
        llm_provider_store_path: str | Path | None = None,
        api_token: str | None = None,
        host: str = "127.0.0.1",
        port: int = 8612,
    ) -> None:
        self.capability_index = capability_index
        self.trace_log = trace_log or TraceLog()
        self.connection_registry = connection_registry
        self.scanner_registry = scanner_registry
        self.delivery_policy = delivery_policy
        self.permission_policy = permission_policy
        self.app = app
        self.capability_store_path = Path(capability_store_path) if capability_store_path else None
        self.policy_store_path = Path(policy_store_path) if policy_store_path else None
        self.scanner_store_path = Path(scanner_store_path) if scanner_store_path else None
        self.llm_provider_store_path = Path(llm_provider_store_path) if llm_provider_store_path else None
        self.api_token = _optional_token(api_token)
        self.host = host
        self.port = port
        self.onebot_ws_server: Any | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._httpd is not None:
            return
        handler = self._make_handler()
        self._httpd = _ControlHTTPServer((self.host, self.port), handler)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is None:
            return
        thread = self._thread
        self._httpd.shutdown()
        self._httpd.server_close()
        self._httpd = None
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)

    def persist_capabilities(self) -> None:
        """Save capability state when a persistent store is configured."""

        if self.capability_store_path is None:
            return
        self.capability_index.save(self.capability_store_path)

    def persist_policies(self) -> None:
        """Save mutable policy state when a persistent store is configured."""

        if self.policy_store_path is None:
            return
        save_policy_file(self.policy_store_path, self.delivery_policy, self.permission_policy)

    def persist_scanners(self) -> None:
        """Save scanner configuration when a persistent store is configured."""

        if self.scanner_store_path is None:
            return
        save_scanner_file(self.scanner_store_path, self.scanner_registry)

    def persist_llm_provider(self) -> None:
        """Save LLM provider configuration when a persistent store is configured."""

        if self.llm_provider_store_path is None or self.app is None:
            return
        save_llm_provider_file(self.llm_provider_store_path, getattr(self.app, "config", {}))

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if not self._authorized(parsed):
                    self._write_error(HTTPStatus.UNAUTHORIZED)
                    return
                if parsed.path == "/":
                    self._write_html(_dashboard_html())
                    return
                if parsed.path == "/health":
                    self._write_json({"ok": True, "service": "superbot-control"})
                    return
                if parsed.path == "/api/status":
                    self._write_json(_status(server))
                    return
                if parsed.path == "/api/diagnostics":
                    try:
                        self._write_json(_diagnostics_response(server, parsed.query))
                    except ValueError as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                if parsed.path == "/api/acceptance/status":
                    try:
                        self._write_json(_acceptance_status_response(server, parsed.query))
                    except ValueError as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                if parsed.path in {"/api/artifacts", "/api/artifacts/status"}:
                    try:
                        self._write_json(_artifacts_response(server, parsed.query))
                    except ValueError as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                if parsed.path == "/api/actions/status":
                    try:
                        self._write_json(_actions_status_response(server, parsed.query))
                    except ValueError as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                if parsed.path == "/api/capabilities":
                    try:
                        self._write_json(_capabilities_response(server, parsed.query))
                    except ValueError as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                if parsed.path == "/api/capabilities/onboarding":
                    self._write_json(_capability_onboarding_response(server))
                    return
                if parsed.path == "/api/traces":
                    try:
                        self._write_json(_traces_response(server, parsed.query))
                    except ControlAPIError as exc:
                        self._write_error(exc.status, exc.message)
                    except ValueError as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                if parsed.path == "/api/llm/provider":
                    self._write_json(_llm_provider_response(server))
                    return
                if parsed.path == "/api/onebot/onboarding":
                    self._write_json(_onebot_onboarding_response(server))
                    return
                if parsed.path == "/api/startup/onboarding":
                    self._write_json(_startup_onboarding_response(server))
                    return
                if parsed.path == "/api/connections":
                    self._write_json({"connections": _connections(server.connection_registry)})
                    return
                if parsed.path == "/api/scanners":
                    self._write_json({"scanners": _scanners(server.scanner_registry)})
                    return
                if parsed.path == "/api/scanners/onboarding":
                    self._write_json(_scanner_onboarding_response(server))
                    return
                if parsed.path == "/api/policies/onboarding":
                    self._write_json(_policy_onboarding_response(server))
                    return
                if parsed.path == "/api/policies":
                    self._write_json({"policies": _policies(server.delivery_policy, server.permission_policy)})
                    return
                self._write_error(HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if not self._authorized(parsed):
                    self._write_error(HTTPStatus.UNAUTHORIZED)
                    return
                try:
                    payload = self._read_json()
                except ValueError as exc:
                    self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    return

                prefix = "/api/capabilities/"
                if parsed.path.startswith(prefix):
                    capability_id = unquote(parsed.path[len(prefix) :])
                    try:
                        card = server.capability_index.get(capability_id)
                        if card is None:
                            self._write_error(HTTPStatus.NOT_FOUND)
                            return
                        previous = card.to_dict()
                        updates = _capability_updates(payload)
                        server.capability_index.update_card(capability_id, **updates)
                    except (AttributeError, TypeError, ValueError) as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    try:
                        server.persist_capabilities()
                    except OSError as exc:
                        _restore_capability_card(server.capability_index, capability_id, previous)
                        self._write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                        return
                    server.trace_log.record("control", "capability_updated", capability_id=capability_id, updates=updates)
                    self._write_json({"capability": card.to_dict()})
                    return
                if parsed.path == "/api/scanners":
                    if server.scanner_registry is None:
                        self._write_error(HTTPStatus.SERVICE_UNAVAILABLE, "scanner registry is not configured")
                        return
                    try:
                        _reject_unknown_keys(
                            payload,
                            {"framework", "root_path", "enabled", "metadata"},
                            field="scanner update",
                        )
                        framework = _required_payload_str(payload, "framework")
                        root_path = _required_payload_str(payload, "root_path")
                        metadata = _optional_payload_dict(payload, "metadata")
                        previous = _scanner_config_snapshot(server.scanner_registry, framework)
                        config = server.scanner_registry.configure(
                            framework,
                            root_path,
                            enabled=_coerce_bool(payload.get("enabled", True), field="enabled"),
                            metadata=metadata,
                        )
                    except (KeyError, TypeError, ValueError) as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    try:
                        server.persist_scanners()
                    except OSError as exc:
                        _restore_scanner_config(server.scanner_registry, framework, previous)
                        self._write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                        return
                    server.trace_log.record("control", "scanner_configured", **config.to_dict())
                    self._write_json({"scanner": config.to_dict()})
                    return
                if parsed.path == "/api/policies":
                    previous = _policy_snapshot(server.delivery_policy, server.permission_policy)
                    try:
                        _update_policies(server.delivery_policy, server.permission_policy, payload)
                    except (TypeError, ValueError) as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    try:
                        server.persist_policies()
                    except OSError as exc:
                        _restore_policies(server.delivery_policy, server.permission_policy, previous)
                        self._write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                        return
                    server.trace_log.record("control", "policies_updated", payload=payload)
                    self._write_json({"policies": _policies(server.delivery_policy, server.permission_policy)})
                    return
                if parsed.path == "/api/llm/provider":
                    previous = _llm_provider_config_snapshot(server)
                    try:
                        updates = _llm_provider_updates(server, payload)
                        _apply_llm_provider_updates(server, updates)
                    except (TypeError, ValueError) as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    try:
                        server.persist_llm_provider()
                    except OSError as exc:
                        _restore_llm_provider_config(server, previous)
                        self._write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                        return
                    _refresh_task_orchestrator_provider(server)
                    server.trace_log.record(
                        "control",
                        "llm_provider_updated",
                        provider=_llm_provider_response(server)["provider"],
                    )
                    self._write_json(_llm_provider_response(server))
                    return
                if parsed.path == "/api/llm/provider/test":
                    try:
                        self._write_json(_llm_provider_test_response(server, payload))
                    except ValueError as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    except DecisionProviderError as exc:
                        self._write_error(HTTPStatus.BAD_GATEWAY, str(exc))
                    return
                if parsed.path == "/api/onebot/action":
                    if not server.api_token:
                        self._write_error(HTTPStatus.FORBIDDEN, "OneBot control actions require a control API token")
                        return
                    try:
                        self._write_json(_onebot_action_response(server, payload))
                    except ValueError as exc:
                        server.trace_log.record("control", "onebot_action_rejected", reason=str(exc))
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                    except ControlAPIError as exc:
                        self._write_error(exc.status, exc.message)
                    except TimeoutError as exc:
                        self._write_error(HTTPStatus.GATEWAY_TIMEOUT, str(exc))
                    except RuntimeError as exc:
                        self._write_error(HTTPStatus.BAD_GATEWAY, str(exc))
                    return
                scan_prefix = "/api/scanners/"
                if parsed.path.startswith(scan_prefix) and parsed.path.endswith("/scan"):
                    if server.scanner_registry is None:
                        self._write_error(HTTPStatus.SERVICE_UNAVAILABLE, "scanner registry is not configured")
                        return
                    framework = unquote(parsed.path[len(scan_prefix) : -len("/scan")])
                    previous = _capability_index_snapshot(server.capability_index)
                    try:
                        result = server.scanner_registry.scan(framework)
                    except (OSError, KeyError, ValueError) as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    try:
                        server.persist_capabilities()
                    except OSError as exc:
                        _restore_capability_index(server.capability_index, previous)
                        self._write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                        return
                    server.trace_log.record("scanner", "scan_completed", **result.to_dict())
                    self._write_json({"scan": result.to_dict()})
                    return
                if parsed.path == "/api/scanners/scan-all":
                    if server.scanner_registry is None:
                        self._write_error(HTTPStatus.SERVICE_UNAVAILABLE, "scanner registry is not configured")
                        return
                    previous = _capability_index_snapshot(server.capability_index)
                    try:
                        results = server.scanner_registry.scan_all()
                    except (OSError, KeyError, ValueError) as exc:
                        self._write_error(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    try:
                        server.persist_capabilities()
                    except OSError as exc:
                        _restore_capability_index(server.capability_index, previous)
                        self._write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                        return
                    server.trace_log.record("scanner", "scan_all_completed", results=[result.to_dict() for result in results])
                    self._write_json({"scans": [result.to_dict() for result in results]})
                    return
                self._write_error(HTTPStatus.NOT_FOUND)

            def log_message(self, format: str, *args: Any) -> None:
                return

            def _read_json(self) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                except ValueError as exc:
                    raise ValueError("Content-Length must be an integer") from exc
                if length < 0:
                    raise ValueError("Content-Length must be non-negative")
                if length <= 0:
                    return {}
                if length > MAX_JSON_BODY_BYTES:
                    if length <= MAX_OVERSIZED_BODY_DRAIN_BYTES:
                        self.rfile.read(length)
                    raise ValueError(f"JSON body must be at most {MAX_JSON_BODY_BYTES} bytes")
                raw = self.rfile.read(length)
                try:
                    value = json.loads(raw.decode("utf-8"))
                except UnicodeDecodeError as exc:
                    raise ValueError("JSON body must be UTF-8 encoded") from exc
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid JSON body: {exc.msg}") from exc
                if not isinstance(value, dict):
                    raise ValueError("JSON body must be an object")
                return value

            def _write_json(self, payload: dict[str, Any], status: int = 200) -> None:
                body = json.dumps(json_safe(payload), ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _write_html(self, body: str) -> None:
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _write_error(self, status: HTTPStatus, message: str = "") -> None:
                parsed = urlparse(self.path)
                if parsed.path != "/api" and not parsed.path.startswith("/api/"):
                    self.send_error(status, message)
                    return
                detail = message or status.phrase
                self._write_json(
                    {
                        "error": {
                            "status": int(status),
                            "code": status.phrase,
                            "message": detail,
                        }
                    },
                    status=int(status),
                )

            def _authorized(self, parsed: Any) -> bool:
                if parsed.path in {"/", "/health"} or not server.api_token:
                    return True
                if parsed.path != "/api" and not parsed.path.startswith("/api/"):
                    return True
                token = _request_token(self.headers, parsed.query)
                return token is not None and secrets.compare_digest(token, server.api_token)

        return Handler


def _request_token(headers: Any, query: str = "") -> str | None:
    del query
    header_token = _header_value(headers, "X-SuperBot-Token")
    if header_token:
        return str(header_token).strip()
    authorization = _header_value(headers, "Authorization") or ""
    parts = str(authorization).strip().split(None, 1)
    if len(parts) == 2 and parts[0].casefold() == "bearer":
        return parts[1].strip()
    return None


def _optional_token(value: str | None) -> str:
    return str(value or "").strip()


def _header_value(headers: Any, name: str) -> Any:
    value = headers.get(name)
    if value is not None:
        return value
    expected = name.casefold()
    try:
        items = headers.items()
    except AttributeError:
        return None
    for key, candidate in items:
        if str(key).casefold() == expected:
            return candidate
    return None


def _connections(registry: Any | None) -> list[dict[str, Any]]:
    if registry is None or not hasattr(registry, "snapshot"):
        return []
    return list(registry.snapshot())


def _status(server: ControlServer) -> dict[str, Any]:
    cards = server.capability_index.list()
    scanners = _scanners(server.scanner_registry)
    connections = _connections(server.connection_registry)
    app = server.app
    adapters = getattr(app, "adapters", {}) if app is not None else {}
    by_framework: dict[str, int] = {}
    for card in cards:
        by_framework[card.framework] = by_framework.get(card.framework, 0) + 1

    return {
        "ok": True,
        "service": "superbot-control",
        "version": __version__,
        "control": {
            "host": server.host,
            "port": server.port,
            "running": server._httpd is not None,
            "api_token_required": bool(server.api_token),
        },
        "app": {
            "started": bool(getattr(app, "started", False)),
            "adapters": sorted(str(name) for name in adapters),
            "task_orchestrator_enabled": bool(getattr(app, "_task_orchestrator_enabled", False)),
            "llm_decision_provider_configured": _llm_provider_configured(app),
            "llm_provider_type": _llm_provider_type_from_config(getattr(app, "config", {}) if app is not None else {}),
            "llm_model": str(getattr(app, "config", {}).get("llm_model", "") or "") if app is not None else "",
        },
        "stores": {
            "capabilities": _store_status(server.capability_store_path),
            "policies": _store_status(server.policy_store_path),
            "scanners": _store_status(server.scanner_store_path),
            "llm_provider": _store_status(server.llm_provider_store_path),
        },
        "capabilities": {
            "total": len(cards),
            "enabled": sum(1 for card in cards if card.enabled),
            "disabled": sum(1 for card in cards if not card.enabled),
            "by_framework": dict(sorted(by_framework.items())),
        },
        "scanners": {
            "configured": len(scanners),
            "enabled": sum(1 for scanner in scanners if scanner.get("enabled")),
            "frameworks": [str(scanner.get("framework", "")) for scanner in scanners],
        },
        "connections": {
            "total": len(connections),
            "self_ids": [str(connection.get("self_id", "")) for connection in connections if connection.get("self_id")],
        },
        "onebot_ws": _onebot_ws_status(server),
        "traces": {"entries": len(server.trace_log.list())},
    }


def _llm_provider_configured(app: Any | None) -> bool:
    if app is None:
        return False
    config = getattr(app, "config", {})
    provider_type = _llm_provider_type_from_config(config)
    if not provider_type:
        return False
    return not _llm_provider_missing_fields(config, provider_type) and not validate_decision_provider_config(config)


def _llm_provider_type_from_config(config: dict[str, Any]) -> str:
    provider_type = str(config.get("llm_provider_type", "") or "").strip().casefold().replace("-", "_")
    if provider_type in {"openai", "openai_compatible", "openai_compat"}:
        return "openai_compatible"
    if provider_type in {"json_http", "http_json", "decision_url"}:
        return "json_http"
    if str(config.get("llm_api_base", "") or "").strip():
        return "openai_compatible"
    if str(config.get("llm_decision_url", "") or "").strip():
        return "json_http"
    return ""


def _llm_provider_missing_fields(config: dict[str, Any], provider_type: str) -> list[str]:
    if provider_type == "openai_compatible":
        fields = [
            ("api_base", "llm_api_base"),
            ("api_key", "llm_api_key"),
            ("model", "llm_model"),
        ]
    elif provider_type == "json_http":
        fields = [("decision_url", "llm_decision_url")]
    else:
        return []
    return [public for public, private in fields if not str(config.get(private, "") or "").strip()]


def _onebot_ws_status(server: ControlServer) -> dict[str, Any]:
    ws_server = getattr(server, "onebot_ws_server", None)
    if ws_server is None:
        return {
            "configured": False,
            "default_port": DEFAULT_ONEBOT_WS_PORT,
            "default_path": DEFAULT_ONEBOT_WS_PATH,
        }
    paths = [str(path) for path in getattr(ws_server, "paths", []) if str(path)]
    preferred_path = DEFAULT_ONEBOT_WS_PATH if DEFAULT_ONEBOT_WS_PATH in paths else (paths[0] if paths else DEFAULT_ONEBOT_WS_PATH)
    return {
        "configured": True,
        "host": str(getattr(ws_server, "host", "")),
        "port": int(getattr(ws_server, "port", DEFAULT_ONEBOT_WS_PORT)),
        "paths": paths,
        "path": preferred_path,
        "access_token_required": bool(getattr(ws_server, "access_token", "")),
        "default_port": DEFAULT_ONEBOT_WS_PORT,
        "default_path": DEFAULT_ONEBOT_WS_PATH,
    }


def _onebot_onboarding_response(server: ControlServer) -> dict[str, Any]:
    status = _status(server)
    control = status.get("control", {})
    ws_status = status.get("onebot_ws", {})
    connections = _connections(server.connection_registry)
    real_connections = [
        item
        for item in connections
        if _real_self_id(str(item.get("self_id", "")))
    ]
    smoke_connections = [
        item
        for item in connections
        if str(item.get("self_id", "")).strip() and not _real_self_id(str(item.get("self_id", "")))
    ]
    path = str(ws_status.get("path") or ws_status.get("default_path") or DEFAULT_ONEBOT_WS_PATH)
    if not path.startswith("/"):
        path = "/" + path
    port = int(ws_status.get("port") or ws_status.get("default_port") or DEFAULT_ONEBOT_WS_PORT)
    host = str(ws_status.get("host") or control.get("host") or "127.0.0.1")
    local_url = f"ws://127.0.0.1:{port}{path}"
    runtime_url = f"ws://{host}:{port}{path}"
    lan_template = f"ws://<SuperBot所在机器IP>:{port}{path}"
    token_required = bool(ws_status.get("access_token_required"))
    checklist = [
        _onebot_onboarding_item(
            "reverse_ws_enabled",
            "反向 WebSocket 已开启",
            bool(ws_status.get("configured")),
            "启动命令需要带上 --onebot-ws，NapCat 才能连进来。",
            "用 sb run --onebot-ws --onebot-port 4612 启动。",
        ),
        _onebot_onboarding_item(
            "default_endpoint",
            "默认端口和路径正确",
            port == DEFAULT_ONEBOT_WS_PORT and path == DEFAULT_ONEBOT_WS_PATH,
            "SuperBot 推荐统一使用 ws://ip:4612/onebot/v11/ws，方便验收工具和文档对齐。",
            "保持 --onebot-port 4612，并使用 /onebot/v11/ws。",
        ),
        _onebot_onboarding_item(
            "ws_token",
            "OneBot WS Token 已启用",
            token_required,
            "生产验收要求反向 WS 有 token，避免局域网内未授权客户端接入。",
            "设置 SUPERBOT_ONEBOT_TOKEN 后用 --onebot-token $env:SUPERBOT_ONEBOT_TOKEN 启动；NapCat 也填同一个 token。",
            severity="warning",
        ),
        _onebot_onboarding_item(
            "real_connection",
            "真实 NapCat/OneBot 已连接",
            bool(real_connections),
            "验收必须看到真实 QQ 机器人的 self_id；superbot-smoke 这类测试身份不能算生产证据。",
            "在 NapCat 中新增 WebSocket 客户端/反向 WS，填入下面的 URL 和 token，连上后刷新本页。",
        ),
        _onebot_onboarding_item(
            "control_token",
            "控制 API Token 已启用",
            bool(control.get("api_token_required")),
            "生产控制台也需要 token，OneBot 接入后才能安全执行 smoke 和受控测试动作。",
            "设置 SUPERBOT_API_TOKEN 后用 --api-token $env:SUPERBOT_API_TOKEN 启动。",
            severity="warning",
        ),
    ]
    return {
        "ok": True,
        "ready": all(item["ok"] for item in checklist if item.get("severity") == "blocker"),
        "endpoint": {
            "local_url": local_url,
            "runtime_url": runtime_url,
            "lan_url_template": lan_template,
            "port": port,
            "path": path,
            "accepted_paths": ws_status.get("paths", [path]) if ws_status.get("configured") else [DEFAULT_ONEBOT_WS_PATH],
        },
        "token": {
            "required": token_required,
            "value_redacted": True,
            "query_names": ["access_token", "token"],
            "header_names": ["Authorization: Bearer <token>"],
            "napcat_note": "NapCat 里只填写 token 值本身；控制台不会显示当前 token。",
        },
        "napcat_settings": [
            {"label": "连接类型", "value": "WebSocket 客户端 / 反向 WebSocket"},
            {"label": "URL", "value": local_url},
            {"label": "Token", "value": "$env:SUPERBOT_ONEBOT_TOKEN（只填值，不带变量名）"},
            {"label": "上报 self_id", "value": "使用 NapCat 当前登录 QQ 的真实 self_id"},
        ],
        "connections": {
            "total": len(connections),
            "real": len(real_connections),
            "smoke": len(smoke_connections),
            "real_self_ids": [str(item.get("self_id", "")) for item in real_connections],
            "items": runtime_diagnostics.redact_value(connections),
        },
        "checklist": checklist,
        "smoke_command": (
            "superbot-smoke --control-url "
            f"http://{control.get('host') or '127.0.0.1'}:{control.get('port') or server.port} "
            "--api-token $env:SUPERBOT_API_TOKEN "
            f"--onebot-ws-url {local_url} --onebot-token $env:SUPERBOT_ONEBOT_TOKEN "
            "--onebot-self-id superbot-smoke --require-onebot-smoke-connection "
            "--require-onebot-connection --expect-trace onebot:connection_registered"
        ),
        "next_steps": [
            "确认 SuperBot 使用 --onebot-ws --onebot-port 4612 启动。",
            "生产环境设置 SUPERBOT_ONEBOT_TOKEN，并在 NapCat 反向 WS 里填写同一个 token。",
            "NapCat 连上后刷新本页，确认真实 self_id 出现在 OneBot 连接表。",
            "连接成功后再执行 OneBot smoke、外部证据捕获和生产验收命令。",
        ],
    }


def _onebot_onboarding_item(
    item_id: str,
    label: str,
    ok: bool,
    description: str,
    next_action: str,
    *,
    severity: str = "blocker",
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "ok": bool(ok),
        "status": "pass" if ok else ("warning" if severity == "warning" else "fail"),
        "severity": severity,
        "description": description,
        "next_action": next_action,
    }


def _capability_onboarding_response(server: ControlServer) -> dict[str, Any]:
    cards = server.capability_index.list()
    store = _store_status(server.capability_store_path)
    total = len(cards)
    enabled = [card for card in cards if card.enabled]
    disabled = [card for card in cards if not card.enabled]
    unavailable = [card for card in cards if str(card.unavailable_reason or "").strip()]
    risk_summary = _capability_risk_summary(cards)
    frameworks = _capability_framework_summary(cards)
    recommended = _recommended_capability_cards(cards)
    checklist = [
        _capability_onboarding_item(
            "learned_capability",
            "已经学习到能力",
            total > 0,
            "SuperBot 需要先从外部框架扫描出能力，LLM 才有可选择的目标。",
            "去“框架扫描向导”和“插件扫描器”配置真实框架目录，然后运行扫描全部。",
            detail=f"当前能力总数：{total}。",
        ),
        _capability_onboarding_item(
            "enabled_capability",
            "至少一个能力已启用",
            bool(enabled),
            "只有已启用能力会进入 LLM 路由和生产 smoke 预期。",
            "在下方“能力管理”里挑一个真实外部框架能力，确认风险和发送方式后点击“启用”。",
            detail=f"已启用 {len(enabled)}/{total} 个能力。",
        ),
        _capability_onboarding_item(
            "available_capability",
            "存在可启用能力",
            any(not card.enabled and not str(card.unavailable_reason or "").strip() for card in cards) or bool(enabled),
            "如果能力被标记不可用，通常表示源插件缺失或扫描结果已过期。",
            "重新扫描真实框架目录，或选择没有不可用原因的能力启用。",
            detail=f"不可用能力：{len(unavailable)} 个。",
            severity="warning",
        ),
        _capability_onboarding_item(
            "capability_store",
            "能力文件可持久化",
            bool(store.get("configured")) and bool(store.get("writable")),
            "生产能力开关、风险级别和发送方式需要写回 capabilities.json。",
            "启动时传入 --capabilities .superbot/capabilities.json，或先运行 superbot-control --init-config .superbot。",
            detail=(
                "能力 store 已配置并可写。"
                if bool(store.get("configured")) and bool(store.get("writable"))
                else "能力 store 未配置或不可写。"
            ),
            severity="warning",
        ),
    ]
    ready = all(item["ok"] for item in checklist if item["severity"] == "blocker")
    return {
        "ok": True,
        "ready": ready,
        "summary": {
            "total": total,
            "enabled": len(enabled),
            "disabled": len(disabled),
            "unavailable": len(unavailable),
            "frameworks": len(frameworks),
            "owner_required": risk_summary["owner_required"],
            "high_or_critical": risk_summary["high"] + risk_summary["critical"],
            "capability_store_configured": bool(store.get("configured")),
            "capability_store_writable": bool(store.get("writable")),
        },
        "risk_summary": risk_summary,
        "frameworks": frameworks,
        "recommended_capabilities": [_capability_recommendation(card) for card in recommended],
        "store": runtime_diagnostics.redact_value(store),
        "checklist": checklist,
        "next_steps": [
            "先从真实外部框架扫描出能力。",
            "优先选择低风险或中风险能力启用，确认 delivery_mode 和 confirmation_policy。",
            "高风险或需要 owner 的能力启用前，先到“安全策略向导”配置主人 QQ。",
            "启用后刷新生产验收，确认“至少一个能力已启用”通过。",
        ],
    }


def _capability_onboarding_item(
    item_id: str,
    label: str,
    ok: bool,
    description: str,
    next_action: str,
    *,
    detail: str = "",
    severity: str = "blocker",
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "ok": bool(ok),
        "status": "pass" if ok else ("warning" if severity == "warning" else "fail"),
        "severity": severity,
        "description": description,
        "detail": detail,
        "next_action": next_action,
    }


def _capability_risk_summary(cards: list[CapabilityCard]) -> dict[str, int]:
    summary = {"low": 0, "medium": 0, "high": 0, "critical": 0, "owner_required": 0}
    for card in cards:
        risk = str(card.risk_level or "low")
        if risk not in summary:
            risk = "low"
        summary[risk] += 1
        if isinstance(card.permissions, dict) and str(card.permissions.get("required", "")).strip() == "owner":
            summary["owner_required"] += 1
    return summary


def _capability_framework_summary(cards: list[CapabilityCard]) -> list[dict[str, Any]]:
    by_framework: dict[str, dict[str, Any]] = {}
    for card in cards:
        framework = str(card.framework or "unknown")
        item = by_framework.setdefault(
            framework,
            {"framework": framework, "total": 0, "enabled": 0, "unavailable": 0, "high_or_critical": 0},
        )
        item["total"] += 1
        if card.enabled:
            item["enabled"] += 1
        if str(card.unavailable_reason or "").strip():
            item["unavailable"] += 1
        if str(card.risk_level or "").strip() in {"high", "critical"}:
            item["high_or_critical"] += 1
    return sorted(by_framework.values(), key=lambda item: str(item["framework"]))


def _recommended_capability_cards(cards: list[CapabilityCard]) -> list[CapabilityCard]:
    def score(card: CapabilityCard) -> tuple[int, int, int, str]:
        unavailable = 1 if str(card.unavailable_reason or "").strip() else 0
        enabled = 1 if card.enabled else 0
        risk_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}.get(str(card.risk_level or "low"), 0)
        return (unavailable, enabled, risk_rank, card.capability_id)

    return sorted(cards, key=score)[:8]


def _capability_recommendation(card: CapabilityCard) -> dict[str, Any]:
    permissions = card.permissions if isinstance(card.permissions, dict) else {}
    reason = "已启用，可用于 LLM 路由。" if card.enabled else "可作为首个验收能力候选。"
    if str(card.unavailable_reason or "").strip():
        reason = "当前标记不可用，需要重新扫描或检查源插件。"
    elif str(card.risk_level or "") in {"high", "critical"} or permissions.get("required") == "owner":
        reason = "启用前建议先配置主人 QQ 和高风险确认。"
    return {
        "capability_id": card.capability_id,
        "framework": card.framework,
        "enabled": bool(card.enabled),
        "risk_level": card.risk_level,
        "delivery_mode": card.delivery_mode,
        "confirmation_policy": card.confirmation_policy,
        "permissions": json_safe(permissions),
        "unavailable_reason": card.unavailable_reason,
        "trigger_count": len(card.natural_language_triggers),
        "command_count": len(card.commands),
        "reason": reason,
    }


def _scanner_onboarding_response(server: ControlServer) -> dict[str, Any]:
    scanners = _scanners(server.scanner_registry)
    scanner_by_framework = {str(item.get("framework", "")): item for item in scanners}
    cards = server.capability_index.list()
    capability_counts: dict[str, dict[str, int]] = {}
    for card in cards:
        framework = str(card.framework)
        counts = capability_counts.setdefault(framework, {"total": 0, "enabled": 0})
        counts["total"] += 1
        if card.enabled:
            counts["enabled"] += 1

    frameworks = [
        _scanner_framework_status(framework, scanner_by_framework.get(framework), capability_counts.get(framework, {}))
        for framework in sorted(SCANNER_TYPES)
    ]
    configured = [item for item in frameworks if item["configured"]]
    enabled = [item for item in frameworks if item["enabled"]]
    external_roots = [item for item in frameworks if item["external_production_root"]]
    learned = [item for item in frameworks if int(item.get("capabilities", {}).get("total", 0) or 0) > 0]
    enabled_capabilities = [
        item for item in frameworks if int(item.get("capabilities", {}).get("enabled", 0) or 0) > 0
    ]
    checklist = [
        _scanner_onboarding_item(
            "scanner_registry",
            "扫描器注册表可用",
            server.scanner_registry is not None,
            "控制服务需要有 scanner registry，才能保存框架根目录并执行 scan-all。",
            "使用 sb run 正常启动即可；如果这里失败，需要检查应用初始化。",
        ),
        _scanner_onboarding_item(
            "scanner_configured",
            "至少配置一个扫描器",
            bool(configured),
            "SuperBot 需要知道外部框架根目录，才能学习插件能力。",
            "在“插件扫描器”里选择框架并填写真实框架根目录，然后保存。",
        ),
        _scanner_onboarding_item(
            "enabled_scanner",
            "至少启用一个扫描器",
            bool(enabled),
            "禁用的扫描器不会参与 scan-all，也不能刷新能力。",
            "把需要验收的框架扫描器保持启用。",
        ),
        _scanner_onboarding_item(
            "external_framework_root",
            "已有仓库外真实框架目录",
            bool(external_roots),
            "生产验收需要工作区外的真实框架 checkout，仓库内 fixture 不能算最终证据。",
            "把 root_path 指向真实机器人框架目录，例如 C:\\bots\\Yunzai，而不是当前 superbot 仓库内部。",
        ),
        _scanner_onboarding_item(
            "learned_capability",
            "扫描后已学习到能力",
            bool(learned),
            "目录配置后还需要执行扫描，让插件命令进入能力索引。",
            "保存扫描器后点击“扫描全部”，再到“能力管理”确认能力出现。",
        ),
        _scanner_onboarding_item(
            "enabled_capability",
            "至少一个学习能力已启用",
            bool(enabled_capabilities),
            "LLM 只会考虑已启用能力；生产 smoke 也会要求存在启用能力。",
            "在“能力管理”里启用要验收的能力，并设置风险和发送策略。",
            severity="warning",
        ),
    ]
    return {
        "ok": True,
        "ready": all(item["ok"] for item in checklist if item.get("severity") == "blocker"),
        "summary": {
            "supported": len(frameworks),
            "configured": len(configured),
            "enabled": len(enabled),
            "external_roots": len(external_roots),
            "learned_frameworks": len(learned),
            "enabled_capability_frameworks": len(enabled_capabilities),
        },
        "workspace_path": str(Path.cwd()),
        "last_scan": _scanner_last_scan_summary(server.trace_log.to_list()),
        "frameworks": frameworks,
        "checklist": checklist,
        "scan_all_endpoint": "/api/scanners/scan-all",
        "next_steps": [
            "选择一个真实外部机器人框架，例如 Yunzai、AstrBot 或 NoneBot。",
            "在“插件扫描器”里保存框架根目录，并保持扫描器启用。",
            "点击“扫描全部”，确认能力管理里出现该框架的能力。",
            "启用至少一个要验收的能力，再运行生产 preflight 或 smoke。",
        ],
        "note": "这个接口只读检查配置和文件系统状态，不会自动执行 scan-all，也不会写入能力索引。",
    }


def _scanner_last_scan_summary(traces: list[dict[str, Any]]) -> dict[str, Any] | None:
    for item in reversed(traces):
        if not isinstance(item, dict):
            continue
        if item.get("stage") != "scanner" or item.get("message") != "scan_all_completed":
            continue
        data = item.get("data", {})
        if not isinstance(data, dict):
            data = {}
        results = data.get("results", [])
        if not isinstance(results, list):
            results = []
        summaries: list[dict[str, Any]] = []
        for result in results:
            if not isinstance(result, dict):
                continue
            summaries.append(
                {
                    "framework": str(result.get("framework", "")),
                    "scanned_plugins": int(result.get("scanned_plugins", 0) or 0),
                    "learned_capabilities": int(result.get("learned_capabilities", 0) or 0),
                    "error": str(result.get("error", "") or ""),
                    "skipped": bool(result.get("skipped")),
                    "skipped_reason": str(result.get("skipped_reason", "") or ""),
                }
            )
        failed = [result for result in summaries if result.get("error") or result.get("skipped")]
        return {
            "trace_id": str(item.get("trace_id", "")),
            "created_at": str(item.get("created_at", "")),
            "total": len(summaries),
            "failed": len(failed),
            "results": summaries,
        }
    return None


def _scanner_framework_status(
    framework: str,
    config: dict[str, Any] | None,
    capability_counts: dict[str, int],
) -> dict[str, Any]:
    root_path = str(config.get("root_path", "") if isinstance(config, dict) else "").strip()
    configured = bool(config)
    enabled = bool(config.get("enabled")) if isinstance(config, dict) else False
    path_status = _scanner_root_status(root_path)
    capability_summary = {
        "total": int(capability_counts.get("total", 0) or 0),
        "enabled": int(capability_counts.get("enabled", 0) or 0),
    }
    external_root = enabled and path_status["exists"] and path_status["is_dir"] and not path_status["inside_workspace"]
    if external_root and capability_summary["total"] > 0:
        status = "pass"
        next_action = "能力已经学习到；下一步到能力管理启用目标能力并进入生产验收。"
    elif external_root:
        status = "warning"
        next_action = "目录可作为生产外部 root；点击“扫描全部”刷新能力。"
    elif configured and not enabled:
        status = "warning"
        next_action = "扫描器已配置但停用；启用后再扫描。"
    elif configured and not path_status["exists"]:
        status = "fail"
        next_action = "目录不存在；请改成真实框架根目录。"
    elif configured and path_status["inside_workspace"]:
        status = "fail"
        next_action = "当前目录位于 SuperBot 仓库内，只能算本地 fixture；请改成仓库外真实框架。"
    elif configured:
        status = "warning"
        next_action = "目录已配置，但还不能作为生产外部 root；请检查路径是否为目录并启用扫描器。"
    else:
        status = "fail"
        next_action = "尚未配置；在插件扫描器表单里保存该框架的真实根目录。"
    return {
        "framework": framework,
        "label": SCANNER_FRAMEWORK_LABELS.get(framework, framework),
        "hint": SCANNER_FRAMEWORK_HINTS.get(framework, ""),
        "configured": configured,
        "enabled": enabled,
        "root_path": root_path,
        "root": path_status,
        "external_production_root": external_root,
        "capabilities": capability_summary,
        "status": status,
        "next_action": next_action,
    }


def _scanner_root_status(root_path: str) -> dict[str, Any]:
    if not root_path:
        return {
            "path": "",
            "exists": False,
            "is_dir": False,
            "inside_workspace": False,
            "child_count": 0,
            "preview": [],
        }
    path = Path(root_path)
    exists = path.exists()
    is_dir = exists and path.is_dir()
    preview: list[str] = []
    child_count = 0
    if is_dir:
        try:
            children = sorted(child.name for child in path.iterdir())
            preview = children[:12]
            child_count = len(children)
        except OSError:
            preview = []
            child_count = 0
    return {
        "path": str(path),
        "exists": exists,
        "is_dir": is_dir,
        "inside_workspace": _path_inside(path, Path.cwd()) if exists else False,
        "child_count": child_count,
        "preview": preview,
    }


def _scanner_onboarding_item(
    item_id: str,
    label: str,
    ok: bool,
    description: str,
    next_action: str,
    *,
    severity: str = "blocker",
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "ok": bool(ok),
        "status": "pass" if ok else ("warning" if severity == "warning" else "fail"),
        "severity": severity,
        "description": description,
        "next_action": next_action,
    }


def _policy_onboarding_response(server: ControlServer) -> dict[str, Any]:
    policies = _policies(server.delivery_policy, server.permission_policy)
    permissions = policies.get("permissions", {})
    delivery = policies.get("delivery", {})
    owners = _policy_id_list(permissions.get("owners", []))
    user_whitelist = _policy_id_list(permissions.get("user_whitelist", []))
    user_blacklist = _policy_id_list(permissions.get("user_blacklist", []))
    group_whitelist = _policy_id_list(permissions.get("group_whitelist", []))
    group_blacklist = _policy_id_list(permissions.get("group_blacklist", []))
    high_risk_requires_owner = permissions.get("high_risk_requires_owner") is True
    store = _store_status(server.policy_store_path)
    trace_candidates = _policy_trace_candidates(server.trace_log.to_list())
    connections = _connections(server.connection_registry)
    connected_self_ids = [
        str(item.get("self_id", "")).strip()
        for item in connections
        if _real_self_id(str(item.get("self_id", "")))
    ]
    owner_policy_ok = bool(owners) and high_risk_requires_owner
    checklist = [
        _policy_onboarding_item(
            "owner_policy",
            "高风险权限策略已配置",
            owner_policy_ok,
            "生产环境需要至少一个主人 QQ，并保持高风险能力必须主人确认。",
            (
                "在“权限策略”里填写主人 QQ，并保持“高风险能力必须主人确认”开启。"
                if not owners
                else "勾选“高风险能力必须主人确认”并保存策略。"
            ),
            detail=(
                f"主人 QQ：{', '.join(owners)}；高风险确认：{'已开启' if high_risk_requires_owner else '未开启'}。"
                if owner_policy_ok
                else f"主人 QQ：{', '.join(owners) if owners else '未配置'}；高风险确认：{'已开启' if high_risk_requires_owner else '未开启'}。"
            ),
        ),
        _policy_onboarding_item(
            "owners",
            "主人 QQ 已配置",
            bool(owners),
            "高风险能力和 owner 权限能力需要知道哪些 QQ 可以批准或触发。",
            "在“权限策略”里填写至少一个主人 QQ，例如 123456789。",
            detail=", ".join(owners) if owners else "暂无主人 QQ。",
        ),
        _policy_onboarding_item(
            "high_risk_requires_owner",
            "高风险能力必须主人确认",
            high_risk_requires_owner,
            "生产环境建议保持开启，避免高风险能力被普通消息直接触发。",
            "勾选“高风险能力必须主人确认”并保存策略。",
        ),
        _policy_onboarding_item(
            "policy_store",
            "策略文件可持久化",
            bool(store.get("configured")) and bool(store.get("writable")),
            "生产策略需要写回 policies.json，避免重启后主人和白名单丢失。",
            "启动时传入 --policies .superbot/policies.json，或先运行 superbot-control --init-config .superbot。",
            detail=(
                "策略 store 已配置并可写。"
                if bool(store.get("configured")) and bool(store.get("writable"))
                else "策略 store 未配置或不可写。"
            ),
            severity="warning",
        ),
    ]
    ready = all(item["ok"] for item in checklist if item["severity"] == "blocker")
    return {
        "ok": True,
        "ready": ready,
        "summary": {
            "owners": len(owners),
            "high_risk_requires_owner": high_risk_requires_owner,
            "user_whitelist": len(user_whitelist),
            "user_blacklist": len(user_blacklist),
            "group_whitelist": len(group_whitelist),
            "group_blacklist": len(group_blacklist),
            "policy_store_configured": bool(store.get("configured")),
            "policy_store_writable": bool(store.get("writable")),
        },
        "current_policy": {
            "delivery": delivery,
            "permissions": {
                "owners": owners,
                "user_whitelist": user_whitelist,
                "user_blacklist": user_blacklist,
                "group_whitelist": group_whitelist,
                "group_blacklist": group_blacklist,
                "high_risk_requires_owner": high_risk_requires_owner,
            },
        },
        "owner_candidates": {
            "configured": owners,
            "recent_users": trace_candidates.get("user_ids", []),
            "recent_groups": trace_candidates.get("group_ids", []),
            "connected_self_ids": sorted(set(connected_self_ids)),
            "note": "connected_self_ids 是机器人账号，不等于主人 QQ；主人 QQ 需要填写能批准高风险动作的人。",
        },
        "store": runtime_diagnostics.redact_value(store),
        "checklist": checklist,
        "next_steps": [
            "在“权限策略”填写主人 QQ，并保存策略。",
            "保持“高风险能力必须主人确认”开启。",
            "如需限制触发范围，再填写用户或群白名单；不确定时先留空。",
            "刷新生产验收，确认“高风险权限策略已配置”不再提示。",
        ],
    }


def _policy_onboarding_item(
    item_id: str,
    label: str,
    ok: bool,
    description: str,
    next_action: str,
    *,
    detail: str = "",
    severity: str = "blocker",
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "ok": bool(ok),
        "status": "pass" if ok else ("warning" if severity == "warning" else "fail"),
        "severity": severity,
        "description": description,
        "detail": detail,
        "next_action": next_action,
    }


def _policy_trace_candidates(entries: list[dict[str, Any]]) -> dict[str, list[str]]:
    user_ids: set[str] = set()
    group_ids: set[str] = set()
    for entry in entries[-200:]:
        _collect_policy_candidate_ids(entry, user_ids=user_ids, group_ids=group_ids, depth=0)
    return {"user_ids": sorted(user_ids)[:20], "group_ids": sorted(group_ids)[:20]}


def _collect_policy_candidate_ids(
    value: Any,
    *,
    user_ids: set[str],
    group_ids: set[str],
    depth: int,
) -> None:
    if depth > 4:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            key_name = str(key).casefold()
            if key_name in {"user_id", "sender_id", "operator_id"}:
                normalized = str(item).strip()
                if normalized:
                    user_ids.add(normalized)
                continue
            if key_name in {"group_id", "target_group_id"}:
                normalized = str(item).strip()
                if normalized:
                    group_ids.add(normalized)
                continue
            _collect_policy_candidate_ids(item, user_ids=user_ids, group_ids=group_ids, depth=depth + 1)
    elif isinstance(value, list):
        for item in value[:50]:
            _collect_policy_candidate_ids(item, user_ids=user_ids, group_ids=group_ids, depth=depth + 1)


def _llm_provider_response(server: ControlServer) -> dict[str, Any]:
    config = _llm_provider_config_snapshot(server)
    provider_type = _llm_provider_type_from_config(config)
    configured = bool(provider_type)
    missing_fields = _llm_provider_missing_fields(config, provider_type)
    validation_errors = validate_decision_provider_config(config) if provider_type else []
    valid = configured and not missing_fields and not validation_errors
    if provider_type == "openai_compatible":
        provider = {
            "configured": valid,
            "valid": valid,
            "missing_fields": missing_fields,
            "validation_errors": validation_errors,
            "type": "openai_compatible",
            "name": str(config.get("llm_provider_name", "") or "custom"),
            "api_base": str(config.get("llm_api_base", "") or ""),
            "model": str(config.get("llm_model", "") or ""),
            "timeout": float(config.get("llm_decision_timeout", 10.0) or 10.0),
            "api_key_configured": bool(str(config.get("llm_api_key", "") or "").strip()),
            "api_key_preview": _secret_preview(str(config.get("llm_api_key", "") or "")),
            "json_mode": _llm_json_mode(config),
        }
    elif provider_type == "json_http":
        provider = {
            "configured": valid,
            "valid": valid,
            "missing_fields": missing_fields,
            "validation_errors": validation_errors,
            "type": "json_http",
            "name": "HTTP JSON decision service",
            "decision_url": str(config.get("llm_decision_url", "") or ""),
            "timeout": float(config.get("llm_decision_timeout", 10.0) or 10.0),
            "token_configured": bool(str(config.get("llm_decision_token", "") or "").strip()),
            "token_preview": _secret_preview(str(config.get("llm_decision_token", "") or "")),
        }
    else:
        provider = {
            "configured": False,
            "type": "openai_compatible",
            "name": "",
            "api_base": "",
            "model": "",
            "timeout": 10.0,
            "valid": False,
            "missing_fields": [],
            "validation_errors": [],
            "api_key_configured": False,
            "api_key_preview": "",
            "json_mode": False,
        }
        configured = False
    return {
        "ok": True,
        "configured": configured and bool(provider.get("configured")),
        "provider": provider,
        "last_test": _latest_llm_provider_test(
            server.trace_log.to_list(),
            provider_type=provider_type,
            model=str(config.get("llm_model", "") or ""),
        ),
        "store": _store_status(server.llm_provider_store_path),
        "task_orchestrator_enabled": bool(getattr(getattr(server, "app", None), "_task_orchestrator_enabled", False)),
    }


def _llm_provider_test_response(server: ControlServer, payload: dict[str, Any]) -> dict[str, Any]:
    app = getattr(server, "app", None)
    if app is None:
        raise ValueError("app is not configured")
    config = _llm_provider_config_snapshot(server)
    config_payload = {key: value for key, value in payload.items() if key not in {"message", "body"}}
    if config_payload:
        updates = _llm_provider_updates(server, config_payload, allow_secret_required=False)
        config.update(updates)
    errors = validate_decision_provider_config(config)
    if errors:
        raise ValueError("; ".join(errors))
    provider = build_decision_provider_from_config(config)
    if provider is None:
        raise ValueError("LLM provider is not configured")
    message = str(payload.get("message", "") or "superbot provider smoke test").strip()
    body = str(payload.get("body", "") or message).strip()
    capabilities = server.capability_index.list(enabled_only=True)
    decision = provider.decide(
        text=message,
        body=body,
        session_id="dashboard:llm-provider-test",
        has_prefix=True,
        capabilities=capabilities,
    )
    server.trace_log.record(
        "control",
        "llm_provider_test_completed",
        provider_type=_llm_provider_type_from_config(config),
        model=str(config.get("llm_model", "") or ""),
        decision=_decision_summary(decision),
    )
    return {
        "ok": True,
        "provider": _llm_provider_public_from_config(config),
        "decision": _decision_summary(decision),
        "capabilities_sent": len(capabilities),
        "task_orchestrator_enabled": bool(getattr(app, "_task_orchestrator_enabled", False)),
    }


def _diagnostics_response(server: ControlServer, query: str) -> dict[str, Any]:
    params = parse_qs(query)
    strict = _query_bool(params, "strict") or False
    production = _query_bool(params, "production") or False
    return runtime_diagnostics.validation_payload(server, strict=strict, production=production, redacted=True)


def _acceptance_status_response(server: ControlServer, query: str) -> dict[str, Any]:
    params = parse_qs(query)
    strict = _query_bool(params, "strict") or False
    with_scan = _query_bool(params, "with_scan")
    args = _acceptance_args_from_server(server, params, with_scan=bool(with_scan))
    diagnostics = runtime_diagnostics.validation_payload(server, strict=strict, production=True, redacted=True)
    verify = acceptance_tools.verify_artifacts(args)
    commands = acceptance_tools.commands_payload(args)
    readiness = _acceptance_readiness_from_commands(commands)
    readiness_gaps = readiness["gaps"]
    checklist = _acceptance_checklist(server, diagnostics, verify)
    completion = _acceptance_completion(checklist)
    failed_checks = [check for check in verify.get("checks", []) if isinstance(check, dict) and not check.get("ok")]
    blockers = [item for item in checklist if item["status"] in {"fail", "pending"} and item["severity"] == "blocker"]
    return {
        "ok": True,
        "production_ready": diagnostics.get("ok") is True and verify.get("ok") is True and not blockers,
        "completion": completion,
        "summary": {
            "artifact_dir": str(acceptance_tools.artifact_dir_path(args)),
            "blockers": len(blockers),
            "warnings": sum(1 for item in checklist if item["status"] == "warning"),
            "failed_artifact_checks": len(failed_checks),
            "readiness_gaps": len(readiness_gaps),
            "onebot_url": _acceptance_onebot_url(args),
        },
        "checklist": checklist,
        "readiness": readiness,
        "readiness_gaps": readiness_gaps,
        "diagnostics": {
            "ok": diagnostics.get("ok") is True,
            "summary": diagnostics.get("summary", {}),
            "blockers": [
                {
                    "code": str(item.get("code", "")),
                    "message": str(item.get("message", "")),
                    "level": str(item.get("level", "")),
                }
                for item in diagnostics.get("diagnostics", [])
                if isinstance(item, dict) and item.get("level") == "error"
            ],
        },
        "artifacts": {
            "ok": verify.get("ok") is True,
            "summary": verify.get("summary", {}),
            "artifact_dir": verify.get("artifact_dir", str(acceptance_tools.artifact_dir_path(args))),
            "files": verify.get("artifacts", {}),
            "failed_checks": _limit_acceptance_checks(failed_checks, 20),
        },
        "runbook": {
            "steps": commands.get("acceptance_steps", []),
            "commands": commands.get("commands", {}),
            "artifact_commands": commands.get("artifact_commands", {}),
            "artifacts": commands.get("artifacts", {}),
            "token_note": "命令使用 $env:SUPERBOT_API_TOKEN 和 $env:SUPERBOT_ONEBOT_TOKEN 占位，不会回显当前密钥。",
        },
    }


def _actions_status_response(server: ControlServer, query: str) -> dict[str, Any]:
    params = parse_qs(query)
    limit = _query_int(params, "limit", ACTION_ITEM_LIMIT) or ACTION_ITEM_LIMIT
    limit = max(1, min(limit, 50))
    acceptance = _acceptance_status_response(server, query)
    startup = _startup_onboarding_response(server)
    onebot = _onebot_onboarding_response(server)
    scanners = _scanner_onboarding_response(server)
    capabilities = _capability_onboarding_response(server)
    policies = _policy_onboarding_response(server)
    artifacts = _artifacts_response(server, query)
    llm_provider = _llm_provider_response(server)
    guides = {
        "startup": startup,
        "onebot": onebot,
        "scanners": scanners,
        "capabilities": capabilities,
        "policies": policies,
        "artifacts": artifacts,
        "llm_provider": llm_provider,
    }
    checklist = acceptance.get("checklist", [])
    actions = [
        _action_item_from_acceptance_check(item, guides, acceptance)
        for item in checklist
        if isinstance(item, dict) and item.get("ok") is not True
    ]
    actions.sort(key=lambda item: (item["priority"], 0 if item["severity"] == "blocker" else 1, item["id"]))
    limited_actions = actions[:limit]
    blockers = [item for item in actions if item.get("severity") == "blocker"]
    warnings = [item for item in actions if item.get("severity") != "blocker"]
    top_action = limited_actions[0] if limited_actions else None
    readiness_gaps = acceptance.get("readiness_gaps", [])
    if not isinstance(readiness_gaps, list):
        readiness_gaps = []
    return {
        "ok": True,
        "production_ready": bool(acceptance.get("production_ready")),
        "completion": acceptance.get("completion", {}),
        "readiness": acceptance.get("readiness", {"ok": not readiness_gaps, "gaps": readiness_gaps}),
        "readiness_gaps": readiness_gaps,
        "summary": {
            "total_actions": len(actions),
            "shown_actions": len(limited_actions),
            "blockers": len(blockers),
            "warnings": len(warnings),
            "readiness_gaps": len(readiness_gaps),
            "top_action_id": top_action.get("id") if top_action else "",
            "top_action_target": top_action.get("target") if top_action else "#acceptance-card",
            "onebot_url": acceptance.get("summary", {}).get("onebot_url", ""),
        },
        "top_action": top_action,
        "actions": limited_actions,
        "guide_status": {
            "startup": _action_guide_status(startup),
            "onebot": _action_guide_status(onebot),
            "scanners": _action_guide_status(scanners),
            "capabilities": _action_guide_status(capabilities),
            "policies": _action_guide_status(policies),
            "artifacts": {
                "ready": bool(artifacts.get("acceptance", {}).get("ok")),
                "blockers": int(artifacts.get("summary", {}).get("acceptance_failed_checks", 0) or 0),
            },
            "llm_provider": {
                "ready": bool(llm_provider.get("configured"))
                and bool((llm_provider.get("last_test") or {}).get("decision_returned")),
                "blockers": 0
                if bool(llm_provider.get("configured"))
                and bool((llm_provider.get("last_test") or {}).get("decision_returned"))
                else 1,
            },
        },
        "commands": _action_center_commands(acceptance, startup, onebot),
        "redacted": True,
        "note": "行动中心只读聚合现有向导和验收状态；只显示环境变量占位符，不回显真实 token、OneBot token 或 AI key。",
    }


def _acceptance_readiness_from_commands(commands: dict[str, Any]) -> dict[str, Any]:
    raw_gaps = commands.get("readiness_gaps", [])
    gaps = raw_gaps if isinstance(raw_gaps, list) else []
    redacted_gaps = runtime_diagnostics.redact_value([item for item in gaps if isinstance(item, dict)])
    if not isinstance(redacted_gaps, list):
        redacted_gaps = []
    raw_readiness = commands.get("readiness", {})
    readiness = raw_readiness if isinstance(raw_readiness, dict) else {}
    return {
        "ok": bool(readiness.get("ok")) if "ok" in readiness else not redacted_gaps,
        "gaps": redacted_gaps,
    }


def _action_item_from_acceptance_check(
    item: dict[str, Any],
    guides: dict[str, dict[str, Any]],
    acceptance: dict[str, Any],
) -> dict[str, Any]:
    item_id = str(item.get("id", ""))
    status = str(item.get("status", "") or "fail")
    severity = str(item.get("severity", "") or "blocker")
    return {
        "id": item_id,
        "label": str(item.get("label", item_id)),
        "status": status,
        "severity": severity,
        "priority": ACTION_PRIORITY.get(item_id, 999),
        "target": ACTION_TARGETS.get(item_id, "#acceptance-card"),
        "target_label": ACTION_SOURCE_LABELS.get(item_id, "生产验收"),
        "source": ACTION_SOURCE_LABELS.get(item_id, "生产验收"),
        "reason": str(item.get("description", "")),
        "detail": str(item.get("detail", "")),
        "next_action": str(item.get("next_action", "")),
        "related_checks": _action_related_checks(item_id, guides),
        "context": _action_context(item_id, guides, acceptance),
        "commands": _commands_for_action(item_id, acceptance, guides),
    }


def _action_guide_status(payload: dict[str, Any]) -> dict[str, Any]:
    checklist = payload.get("checklist", [])
    if not isinstance(checklist, list):
        checklist = []
    blockers = [
        item
        for item in checklist
        if isinstance(item, dict) and item.get("ok") is not True and item.get("severity", "blocker") == "blocker"
    ]
    warnings = [
        item
        for item in checklist
        if isinstance(item, dict) and item.get("ok") is not True and item.get("severity", "blocker") != "blocker"
    ]
    return {
        "ready": bool(payload.get("ready")) if "ready" in payload else not blockers,
        "blockers": len(blockers),
        "warnings": len(warnings),
    }


def _action_related_checks(item_id: str, guides: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    related_ids = {
        "control_api_token": [("startup", "control_api_token")],
        "task_orchestrator": [("startup", "task_orchestrator")],
        "llm_provider": [],
        "onebot_reverse_ws": [
            ("startup", "onebot_reverse_ws"),
            ("startup", "onebot_ws_token"),
            ("onebot", "reverse_ws_enabled"),
            ("onebot", "ws_token"),
        ],
        "real_onebot_connection": [("onebot", "real_connection")],
        "external_framework_root": [("scanners", "external_root"), ("scanners", "scan_result")],
        "enabled_capability": [
            ("capabilities", "learned_capability"),
            ("capabilities", "enabled_capability"),
            ("capabilities", "available_capability"),
        ],
        "owner_policy": [("policies", "owner_policy"), ("policies", "high_risk_confirmation")],
        "production_diagnostics": [],
        "qq_closed_loop_trace": [],
        "production_artifacts": [],
    }.get(item_id, [])
    items: list[dict[str, Any]] = []
    for guide_name, check_id in related_ids:
        check = _check_from_guide(guides.get(guide_name, {}), check_id)
        if check:
            items.append(
                {
                    "guide": guide_name,
                    "id": str(check.get("id", check_id)),
                    "label": str(check.get("label", check_id)),
                    "status": str(check.get("status", "")),
                    "ok": check.get("ok") is True,
                    "next_action": str(check.get("next_action", "")),
                }
            )
    return items


def _check_from_guide(payload: dict[str, Any], check_id: str) -> dict[str, Any] | None:
    checklist = payload.get("checklist", [])
    if not isinstance(checklist, list):
        return None
    for item in checklist:
        if isinstance(item, dict) and str(item.get("id", "")) == check_id:
            return item
    return None


def _action_context(
    item_id: str,
    guides: dict[str, dict[str, Any]],
    acceptance: dict[str, Any],
) -> list[str]:
    if item_id == "llm_provider":
        provider = (guides.get("llm_provider", {}) or {}).get("provider", {}) or {}
        last_test = (guides.get("llm_provider", {}) or {}).get("last_test") or {}
        return [
            f"供应商：{provider.get('name') or provider.get('type') or '未配置'}",
            f"模型：{provider.get('model') or last_test.get('model') or '未记录'}",
            f"最近测试：{last_test.get('created_at') or '暂无成功测试'}",
        ]
    if item_id == "real_onebot_connection":
        onebot = guides.get("onebot", {}) or {}
        endpoint = onebot.get("endpoint", {}) or {}
        connections = onebot.get("connections", {}) or {}
        return [
            f"推荐地址：{endpoint.get('local_url') or acceptance.get('summary', {}).get('onebot_url', '')}",
            f"真实连接：{connections.get('real', 0)} 个",
            f"测试连接：{connections.get('smoke', 0)} 个",
        ]
    if item_id == "external_framework_root":
        scanners = guides.get("scanners", {}) or {}
        summary = scanners.get("summary", {}) or {}
        return [
            f"已配置扫描器：{summary.get('configured', 0)} 个",
            f"仓库外真实目录：{summary.get('external_roots', 0)} 个",
            f"已学习框架：{summary.get('learned_frameworks', 0)} 个",
        ]
    if item_id == "enabled_capability":
        capabilities = guides.get("capabilities", {}) or {}
        summary = capabilities.get("summary", {}) or {}
        recommendations = capabilities.get("recommended_capabilities", []) or []
        first = recommendations[0].get("capability_id") if recommendations and isinstance(recommendations[0], dict) else ""
        return [
            f"能力总数：{summary.get('total', 0)} 个",
            f"已启用：{summary.get('enabled', 0)} 个",
            f"推荐先看：{first or '暂无推荐，先扫描真实框架'}",
        ]
    if item_id == "owner_policy":
        policies = guides.get("policies", {}) or {}
        summary = policies.get("summary", {}) or {}
        return [
            f"主人 QQ：{summary.get('owners', 0)} 个",
            f"高风险确认：{'已启用' if summary.get('high_risk_requires_owner') else '未启用'}",
        ]
    if item_id == "production_diagnostics":
        blockers = acceptance.get("diagnostics", {}).get("blockers", []) or []
        codes = [str(item.get("code", "")) for item in blockers if isinstance(item, dict)]
        return [f"错误代码：{', '.join(codes[:5]) if codes else '暂无'}"]
    if item_id == "production_artifacts":
        artifacts = guides.get("artifacts", {}) or {}
        failed = artifacts.get("acceptance", {}).get("failed_checks", []) or []
        names = [
            str(item.get("name", item.get("code", "")))
            for item in failed
            if isinstance(item, dict)
        ]
        return [
            f"产物目录：{artifacts.get('acceptance', {}).get('artifact_dir', '')}",
            f"未通过检查：{', '.join(names[:5]) if names else '暂无'}",
        ]
    if item_id == "qq_closed_loop_trace":
        return ["需要真实 QQ 触发后，用 capture_after 采集同一 dispatch_id 的 trigger/bridge/delivery trace。"]
    if item_id in {"control_api_token", "task_orchestrator", "onebot_reverse_ws"}:
        startup = guides.get("startup", {}) or {}
        summary = startup.get("summary", {}) or {}
        return [
            f"OneBot 地址：{summary.get('onebot_url', '')}",
            f"启动阻塞项：{summary.get('blockers', 0)} 个",
        ]
    return []


def _commands_for_action(
    item_id: str,
    acceptance: dict[str, Any],
    guides: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    startup = guides.get("startup", {}) or {}
    onebot = guides.get("onebot", {}) or {}
    commands = startup.get("commands", {}) or {}
    token_commands = startup.get("token_commands", {}) or {}
    runbook_commands = acceptance.get("runbook", {}).get("commands", {}) or {}
    artifact_commands = acceptance.get("runbook", {}).get("artifact_commands", {}) or {}
    if item_id == "control_api_token":
        return _compact_commands(
            [
                ("生成控制台 Token", token_commands.get("api_token")),
                ("生产重启命令", commands.get("start")),
            ]
        )
    if item_id == "onebot_reverse_ws":
        return _compact_commands(
            [
                ("生成 OneBot Token", token_commands.get("onebot_token")),
                ("生产重启命令", commands.get("start")),
            ]
        )
    if item_id == "task_orchestrator":
        return _compact_commands([("生产重启命令", commands.get("start"))])
    if item_id == "real_onebot_connection":
        return _compact_commands([("OneBot smoke 命令", onebot.get("smoke_command"))])
    if item_id == "production_diagnostics":
        return _compact_commands([("配置校验", commands.get("validate")), ("生产预检", commands.get("preflight"))])
    if item_id == "production_artifacts":
        return _compact_commands(
            [
                ("生产预检", artifact_commands.get("preflight")),
                ("最终验收", runbook_commands.get("verify")),
            ]
        )
    return []


def _compact_commands(items: list[tuple[str, Any]]) -> list[dict[str, str]]:
    commands: list[dict[str, str]] = []
    for label, command in items:
        command_text = str(command or "").strip()
        if command_text:
            commands.append({"label": label, "command": command_text})
    return commands


def _action_center_commands(
    acceptance: dict[str, Any],
    startup: dict[str, Any],
    onebot: dict[str, Any],
) -> dict[str, str]:
    startup_commands = startup.get("commands", {}) if isinstance(startup.get("commands"), dict) else {}
    artifact_commands = (
        acceptance.get("runbook", {}).get("artifact_commands", {})
        if isinstance(acceptance.get("runbook", {}).get("artifact_commands", {}), dict)
        else {}
    )
    runbook_commands = (
        acceptance.get("runbook", {}).get("commands", {})
        if isinstance(acceptance.get("runbook", {}).get("commands", {}), dict)
        else {}
    )
    return {
        "start": str(startup_commands.get("start", "")),
        "preflight": str(artifact_commands.get("preflight") or startup_commands.get("preflight", "")),
        "onebot_smoke": str(onebot.get("smoke_command", "")),
        "verify": str(runbook_commands.get("verify", "")),
    }


def _startup_onboarding_response(server: ControlServer) -> dict[str, Any]:
    status = _status(server)
    args = _acceptance_args_from_server(server, {}, with_scan=False)
    commands = acceptance_tools.commands_payload(args)
    diagnostics = runtime_diagnostics.validation_payload(server, production=True, redacted=True)
    control = status.get("control", {})
    app = status.get("app", {})
    ws = status.get("onebot_ws", {})
    stores = status.get("stores", {})
    path = str(ws.get("path") or ws.get("default_path") or DEFAULT_ONEBOT_WS_PATH)
    if not path.startswith("/"):
        path = "/" + path
    port = int(ws.get("port") or ws.get("default_port") or DEFAULT_ONEBOT_WS_PORT)
    onebot_url = f"ws://127.0.0.1:{port}{path}"
    store_items = {
        "capabilities": stores.get("capabilities", {}),
        "policies": stores.get("policies", {}),
        "scanners": stores.get("scanners", {}),
        "llm_provider": _store_status(Path(str(args.llm_provider))),
    }
    missing_store_names = [
        name
        for name, item in store_items.items()
        if not isinstance(item, dict) or not item.get("configured") or not item.get("exists")
    ]
    unwritable_store_names = [
        name
        for name, item in store_items.items()
        if isinstance(item, dict) and item.get("configured") and not item.get("writable")
    ]
    checklist = [
        _startup_onboarding_item(
            "control_api_token",
            "控制 API Token 已启用",
            bool(control.get("api_token_required")),
            "生产控制台必须带 Token，避免局域网内误改配置。",
            "先设置 SUPERBOT_API_TOKEN，再用下方生产启动命令重启。",
        ),
        _startup_onboarding_item(
            "onebot_reverse_ws",
            "OneBot 反向 WS 已开启",
            bool(ws.get("configured")),
            "NapCat 需要连接到 SuperBot 的反向 WebSocket。",
            "生产启动命令必须包含 --onebot-ws --onebot-port 4612。",
        ),
        _startup_onboarding_item(
            "onebot_ws_token",
            "OneBot WS Token 已启用",
            bool(ws.get("access_token_required")),
            "生产反向 WS 必须设置 token，NapCat 里也填写同一个值。",
            "先设置 SUPERBOT_ONEBOT_TOKEN，再用 --onebot-token $env:SUPERBOT_ONEBOT_TOKEN 重启。",
        ),
        _startup_onboarding_item(
            "task_orchestrator",
            "任务编排器已启用",
            bool(app.get("task_orchestrator_enabled")),
            "自然语言触发需要任务编排器处理 trigger、bridge 和 delivery。",
            "启动命令必须包含 --enable-task-orchestrator。",
        ),
        _startup_onboarding_item(
            "default_onebot_endpoint",
            "默认 OneBot 地址正确",
            port == DEFAULT_ONEBOT_WS_PORT and path == DEFAULT_ONEBOT_WS_PATH,
            "推荐统一使用 ws://ip:4612/onebot/v11/ws，方便文档、smoke 和验收工具对齐。",
            "保持 --onebot-port 4612 和 --onebot-path /onebot/v11/ws。",
        ),
        _startup_onboarding_item(
            "persistent_stores",
            "持久化配置文件已准备",
            not missing_store_names and not unwritable_store_names,
            "生产启动需要 capabilities、policies、scanners 和 llm-provider store，避免重启后配置丢失。",
            "运行 superbot-control --init-config .superbot，确认这些 JSON 文件存在并可写。",
            detail=(
                "全部 store 已存在并可写。"
                if not missing_store_names and not unwritable_store_names
                else f"缺失：{', '.join(missing_store_names) or '无'}；不可写：{', '.join(unwritable_store_names) or '无'}。"
            ),
        ),
    ]
    blockers = [item for item in checklist if item["severity"] == "blocker" and item["ok"] is not True]
    startup_commands = commands.get("commands", {})
    artifact_commands = commands.get("artifact_commands", {})
    return {
        "ok": True,
        "ready": not blockers,
        "summary": {
            "config_dir": str(args.config_dir),
            "onebot_url": onebot_url,
            "blockers": len(blockers),
            "diagnostic_errors": int(diagnostics.get("summary", {}).get("errors", 0) or 0),
            "llm_provider_store": str(args.llm_provider),
        },
        "token_state": {
            "control_api_token_required": bool(control.get("api_token_required")),
            "onebot_token_required": bool(ws.get("access_token_required")),
            "values_redacted": True,
            "note": "页面只显示 $env:SUPERBOT_API_TOKEN 和 $env:SUPERBOT_ONEBOT_TOKEN 占位，不回显真实 token。",
        },
        "token_commands": {
            "api_token": "$env:SUPERBOT_API_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })",
            "onebot_token": "$env:SUPERBOT_ONEBOT_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })",
        },
        "commands": {
            "validate": str(startup_commands.get("validate", "")),
            "start": str(startup_commands.get("start", "")),
            "preflight": str(artifact_commands.get("preflight", "")),
        },
        "stores": runtime_diagnostics.redact_value(store_items),
        "checklist": checklist,
        "next_steps": [
            "在生产终端先生成 SUPERBOT_API_TOKEN 和 SUPERBOT_ONEBOT_TOKEN。",
            "用“生产重启命令”重启 SuperBot，确保命令包含 --llm-provider .superbot\\llm-provider.json。",
            "在 NapCat 反向 WS 里填写 ws://<SuperBot IP>:4612/onebot/v11/ws 和同一个 OneBot token。",
            "重启后运行 preflight，再进入真实 NapCat/框架/QQ 闭环验收。",
        ],
    }


def _startup_onboarding_item(
    item_id: str,
    label: str,
    ok: bool,
    description: str,
    next_action: str,
    *,
    detail: str = "",
    severity: str = "blocker",
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "ok": bool(ok),
        "status": "pass" if ok else ("warning" if severity == "warning" else "fail"),
        "severity": severity,
        "description": description,
        "detail": detail,
        "next_action": next_action,
    }


def _artifacts_response(server: ControlServer, query: str) -> dict[str, Any]:
    params = parse_qs(query)
    with_scan = _query_bool(params, "with_scan")
    limit = _query_int(params, "limit", ARTIFACT_READINESS_RUN_LIMIT) or ARTIFACT_READINESS_RUN_LIMIT
    limit = max(1, min(limit, 20))
    args = _acceptance_args_from_server(server, params, with_scan=bool(with_scan))
    verify = acceptance_tools.verify_artifacts(args)
    commands = acceptance_tools.commands_payload(args)
    acceptance_dir = acceptance_tools.artifact_dir_path(args)
    readiness_root = _acceptance_config_dir(server) / "readiness"
    acceptance_files = _acceptance_artifact_files(commands, verify)
    readiness_runs = _readiness_artifact_runs(readiness_root, limit=limit)
    failed_acceptance = [
        check
        for check in verify.get("checks", [])
        if isinstance(check, dict) and check.get("ok") is not True
    ]
    latest_readiness = readiness_runs[0] if readiness_runs else None
    return {
        "ok": True,
        "acceptance": {
            "ok": verify.get("ok") is True,
            "artifact_dir": str(acceptance_dir),
            "summary": runtime_diagnostics.redact_value(verify.get("summary", {})),
            "failed_checks": _limit_acceptance_checks(failed_acceptance, 20),
            "files": acceptance_files,
        },
        "readiness": {
            "root_dir": str(readiness_root),
            "runs": readiness_runs,
            "latest": latest_readiness,
        },
        "summary": {
            "acceptance_files": len(acceptance_files),
            "acceptance_existing_files": sum(1 for item in acceptance_files if item.get("exists")),
            "acceptance_failed_checks": len(failed_acceptance),
            "readiness_runs": len(readiness_runs),
            "latest_readiness_ok": latest_readiness.get("ok") if latest_readiness else None,
        },
        "redacted": True,
        "note": "只显示验收与就绪产物摘要；原始 JSON、命令行和密钥类字段不会从控制台回显。",
    }


def _acceptance_artifact_files(commands: dict[str, Any], verify: dict[str, Any]) -> list[dict[str, Any]]:
    expected = commands.get("artifacts", {})
    if not isinstance(expected, dict):
        expected = {}
    verify_artifacts = verify.get("artifacts", {})
    if not isinstance(verify_artifacts, dict):
        verify_artifacts = {}
    keys = sorted(set(expected) | set(verify_artifacts))
    files: list[dict[str, Any]] = []
    for key in keys:
        path_text = str(expected.get(key) or _verified_artifact_path(verify_artifacts.get(key)) or "")
        if not path_text:
            continue
        entry = _artifact_path_status(key, Path(path_text))
        verified = _verified_artifact_brief(verify_artifacts.get(key))
        if verified:
            entry["verified"] = verified
        payload_brief = _json_file_brief(Path(path_text))
        if payload_brief:
            entry["payload"] = payload_brief
        files.append(entry)
    return files


def _verified_artifact_path(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("path", "") or "")
    if isinstance(value, list):
        for item in value:
            path = _verified_artifact_path(item)
            if path:
                return path
    return ""


def _verified_artifact_brief(value: Any) -> Any:
    if isinstance(value, dict):
        return _artifact_payload_brief(value)
    if isinstance(value, list):
        return [_artifact_payload_brief(item) for item in value if isinstance(item, dict)]
    return None


def _readiness_artifact_runs(readiness_root: Path, *, limit: int) -> list[dict[str, Any]]:
    if not readiness_root.exists() or not readiness_root.is_dir():
        return []
    readiness_files = [
        path
        for path in readiness_root.glob("*/readiness.json")
        if path.is_file()
    ]
    readiness_files.sort(key=lambda path: _path_mtime(path), reverse=True)
    runs: list[dict[str, Any]] = []
    for path in readiness_files[:limit]:
        payload = _read_json_file(path)
        entry = _artifact_path_status("readiness", path)
        entry["run_dir"] = str(path.parent)
        if isinstance(payload, dict):
            entry["ok"] = payload.get("ok") is True
            entry["summary"] = runtime_diagnostics.redact_value(payload.get("summary", {}))
            entry["checks"] = _readiness_checks_brief(payload.get("checks", []))
            entry["output_dir"] = str(payload.get("output_dir", "") or path.parent)
        else:
            entry["ok"] = False
            entry["summary"] = {"failed": 1, "reason": "readiness.json 无法解析"}
            entry["checks"] = []
        runs.append(entry)
    return runs


def _readiness_checks_brief(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    checks: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        checks.append(
            {
                "name": str(item.get("name", "")),
                "ok": item.get("ok") is True,
                "skipped": bool(item.get("skipped")),
                "returncode": item.get("returncode"),
                "stdout": str(item.get("stdout", "") or ""),
                "stderr": str(item.get("stderr", "") or ""),
            }
        )
    return checks


def _artifact_path_status(name: str, path: Path) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": name,
        "path": str(path),
        "exists": path.exists(),
        "kind": "missing",
    }
    if not path.exists():
        return entry
    try:
        stat = path.stat()
    except OSError as exc:
        entry["error"] = str(exc)
        return entry
    entry["modified_at"] = _mtime_iso(stat.st_mtime)
    if path.is_dir():
        entry["kind"] = "directory"
        children = sorted(child.name for child in path.iterdir())[:12]
        entry["children"] = children
        entry["child_count"] = sum(1 for _ in path.iterdir())
        return entry
    entry["kind"] = "file"
    entry["size_bytes"] = stat.st_size
    return entry


def _json_file_brief(path: Path) -> dict[str, Any] | None:
    if not path.exists() or not path.is_file() or path.suffix.lower() != ".json":
        return None
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size > ARTIFACT_JSON_READ_LIMIT_BYTES:
        return {"skipped": True, "reason": "文件过大，仅显示文件状态。"}
    payload = _read_json_file(path)
    if payload is None:
        return {"skipped": True, "reason": "JSON 无法解析，仅显示文件状态。"}
    return _artifact_payload_brief(payload)


def _read_json_file(path: Path) -> Any | None:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def _artifact_payload_brief(payload: Any) -> dict[str, Any]:
    payload = runtime_diagnostics.redact_value(payload)
    if not isinstance(payload, dict):
        return {"type": type(payload).__name__}
    brief: dict[str, Any] = {}
    for key in ("loaded", "ok", "capture_ok", "production_ready", "lab_only"):
        if key in payload:
            brief[key] = payload.get(key)
    if isinstance(payload.get("summary"), dict):
        brief["summary"] = payload.get("summary")
    elif "summary" in payload:
        brief["summary"] = payload.get("summary")
    if "capture_failures" in payload:
        failures = payload.get("capture_failures")
        if isinstance(failures, list):
            brief["capture_failures"] = {
                "count": len(failures),
                "items": [str(item) for item in failures[:ARTIFACT_FAILED_ITEM_LIMIT]],
            }
        else:
            brief["capture_failures"] = failures
    if "checks" in payload:
        brief["checks"] = _checks_payload_brief(payload.get("checks"))
    if "diagnostics" in payload:
        brief["diagnostics"] = _diagnostics_payload_brief(payload.get("diagnostics"))
    if isinstance(payload.get("artifacts"), dict):
        brief["artifact_keys"] = sorted(str(key) for key in payload["artifacts"].keys())
    if "output_dir" in payload:
        brief["output_dir"] = str(payload.get("output_dir", ""))
    if "artifact_dir" in payload:
        brief["artifact_dir"] = str(payload.get("artifact_dir", ""))
    return brief


def _checks_payload_brief(value: Any) -> dict[str, Any]:
    if isinstance(value, list):
        failed = [
            item
            for item in value
            if isinstance(item, dict) and item.get("ok") is not True and not item.get("skipped")
        ]
        skipped = [item for item in value if isinstance(item, dict) and item.get("skipped")]
        return {
            "total": len(value),
            "failed": len(failed),
            "skipped": len(skipped),
            "failed_names": [
                str(item.get("name", item.get("code", ""))) for item in failed[:ARTIFACT_FAILED_ITEM_LIMIT]
            ],
        }
    if isinstance(value, dict):
        failed_names = [
            str(key)
            for key, item in value.items()
            if item is False or (isinstance(item, dict) and item.get("ok") is False)
        ]
        return {
            "total": len(value),
            "failed": len(failed_names),
            "failed_names": failed_names[:ARTIFACT_FAILED_ITEM_LIMIT],
        }
    return {"type": type(value).__name__}


def _diagnostics_payload_brief(value: Any) -> dict[str, Any]:
    if not isinstance(value, list):
        return {"type": type(value).__name__}
    counts: dict[str, int] = {}
    error_codes: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        level = str(item.get("level", "") or "unknown")
        counts[level] = counts.get(level, 0) + 1
        if level == "error":
            error_codes.append(str(item.get("code", "")))
    return {"levels": counts, "error_codes": error_codes[:ARTIFACT_FAILED_ITEM_LIMIT]}


def _path_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _mtime_iso(timestamp: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(timestamp))


def _acceptance_args_from_server(
    server: ControlServer,
    params: dict[str, list[str]],
    *,
    with_scan: bool,
) -> Namespace:
    status = _status(server)
    ws_status = status.get("onebot_ws", {})
    policies = _policies(server.delivery_policy, server.permission_policy)
    permissions = policies.get("permissions", {})
    scanners = _scanners(server.scanner_registry)
    enabled_scanners = [item for item in scanners if item.get("enabled")]
    scanner_roots = [
        f"{item.get('framework')}={item.get('root_path')}"
        for item in enabled_scanners
        if str(item.get("framework", "")).strip() and str(item.get("root_path", "")).strip()
    ]
    connections = _connections(server.connection_registry)
    self_ids = [
        str(item.get("self_id", "")).strip()
        for item in connections
        if str(item.get("self_id", "")).strip()
    ]
    control_host = str(status.get("control", {}).get("host", server.host) or "127.0.0.1")
    onebot_host = str(ws_status.get("host") or control_host or "127.0.0.1")
    onebot_path = str(ws_status.get("path") or ws_status.get("default_path") or DEFAULT_ONEBOT_WS_PATH)
    config_dir = _acceptance_config_dir(server)
    return Namespace(
        config_dir=str(config_dir),
        llm_provider=str(server.llm_provider_store_path or (config_dir / "llm-provider.json")),
        control_host=control_host,
        control_port=int(status.get("control", {}).get("port", server.port) or server.port),
        onebot_host=onebot_host,
        onebot_port=int(ws_status.get("port") or ws_status.get("default_port") or DEFAULT_ONEBOT_WS_PORT),
        onebot_path=onebot_path,
        api_token="$env:SUPERBOT_API_TOKEN",
        onebot_token="$env:SUPERBOT_ONEBOT_TOKEN",
        owner=_policy_id_list(permissions.get("owners", [])),
        scanner=sorted(
            {
                str(item.get("framework", "")).strip()
                for item in enabled_scanners
                if str(item.get("framework", "")).strip()
            }
        ),
        scanner_root=scanner_roots,
        self_id=self_ids,
        framework_root=scanner_roots,
        trigger_message=_query_one(params, "trigger_message") or "",
        qq_group_id=_query_one(params, "qq_group_id") or "",
        qq_user_id=_query_one(params, "qq_user_id") or "",
        expect_capability_id=_query_many(params, "expect_capability_id"),
        napcat_action_log=_query_one(params, "napcat_action_log") or "",
        napcat_action_screenshot=_query_many(params, "napcat_action_screenshot"),
        artifact_dir=acceptance_tools.DEFAULT_ARTIFACT_DIR,
        with_scan=with_scan,
        capture_summary=_query_many(params, "capture_summary"),
        require_capture_summary=True,
        allow_lab_artifacts=False,
        python="python",
        print_json=True,
    )


def _acceptance_config_dir(server: ControlServer) -> Path:
    for path in (server.capability_store_path, server.policy_store_path, server.scanner_store_path):
        if path is not None:
            return Path(path).parent
    return Path(".superbot")


def _acceptance_onebot_url(args: Namespace) -> str:
    host = str(args.onebot_host or "127.0.0.1")
    path = str(args.onebot_path or DEFAULT_ONEBOT_WS_PATH)
    if not path.startswith("/"):
        path = "/" + path
    return f"ws://{host}:{int(args.onebot_port)}{path}"


def _acceptance_checklist(
    server: ControlServer,
    diagnostics: dict[str, Any],
    verify: dict[str, Any],
) -> list[dict[str, Any]]:
    status = _status(server)
    app = status.get("app", {})
    control = status.get("control", {})
    ws_status = status.get("onebot_ws", {})
    capabilities = status.get("capabilities", {})
    policies = _policies(server.delivery_policy, server.permission_policy)
    permissions = policies.get("permissions", {})
    scanners = _scanners(server.scanner_registry)
    enabled_scanners = [item for item in scanners if item.get("enabled")]
    real_connections = [
        str(self_id)
        for self_id in status.get("connections", {}).get("self_ids", [])
        if _real_self_id(str(self_id))
    ]
    external_roots = _external_framework_roots(enabled_scanners)
    closed_loop_ids = _closed_loop_dispatch_ids(server.trace_log.to_list())
    verification_ok = verify.get("ok") is True
    llm_provider_type = str(app.get("llm_provider_type", "") or "")
    llm_model = str(app.get("llm_model", "") or "")
    llm_provider_configured = bool(app.get("llm_decision_provider_configured"))
    llm_last_test = _latest_llm_provider_test(
        server.trace_log.to_list(),
        provider_type=llm_provider_type,
        model=llm_model,
    )
    llm_test_ok = llm_last_test is not None and bool(llm_last_test.get("decision_returned"))

    return [
        _acceptance_item(
            "control_api_token",
            "控制 API 已加锁",
            bool(control.get("api_token_required")) and not _diag_code_present(diagnostics, "production_control_api_token"),
            "生产控制台必须使用 Token，避免局域网内误改配置。",
            "设置 SUPERBOT_API_TOKEN 后用 sb run --api-token $env:SUPERBOT_API_TOKEN 启动。",
        ),
        _acceptance_item(
            "task_orchestrator",
            "任务编排器已启用",
            bool(app.get("task_orchestrator_enabled")),
            "自然语言消息需要经过 trigger -> bridge -> delivery 编排链路。",
            "启动命令加入 --enable-task-orchestrator。",
        ),
        _acceptance_item(
            "llm_provider",
            "AI 供应商已配置并测试通过",
            llm_provider_configured and llm_test_ok,
            "LLM 用来判断要不要调用插件能力，以及选择目标能力；生产前需要有一次当前配置的真实连通性测试。",
            (
                "在“AI 供应商”保存 OpenAI 兼容 Base URL、API Key 和模型。"
                if not llm_provider_configured
                else "在“AI 供应商”点击“测试模型”，确认模型能返回路由判断。"
            ),
            detail=(
                f"最近测试：{llm_last_test.get('created_at', '')}，模型 {llm_last_test.get('model', '')}。"
                if llm_last_test
                else "暂无当前 AI 供应商的成功测试记录。"
            ),
        ),
        _acceptance_item(
            "onebot_reverse_ws",
            "OneBot 反向 WS 已开启并加 Token",
            bool(ws_status.get("configured")) and bool(ws_status.get("access_token_required")),
            "NapCat 需要连到 ws://ip:4612/onebot/v11/ws，生产模式还应设置 WS token。",
            "启动时加入 --onebot-ws --onebot-port 4612 --onebot-token $env:SUPERBOT_ONEBOT_TOKEN。",
        ),
        _acceptance_item(
            "real_onebot_connection",
            "真实 NapCat/OneBot 已连接",
            bool(real_connections),
            "最终验收必须看到真实 QQ 机器人的 self_id，smoke 身份不能算生产证据。",
            "在 NapCat 里配置反向 WS 地址，连上后这里会显示真实 self_id。",
            detail=", ".join(real_connections) if real_connections else "暂无真实 self_id。",
        ),
        _acceptance_item(
            "external_framework_root",
            "真实外部框架目录已扫描",
            bool(external_roots),
            "最终验收需要仓库外部的 Yunzai/AstrBot/NoneBot 等真实框架目录，不能只用 fixture。",
            "在“插件扫描器”填写真实框架根目录并扫描全部。",
            detail=", ".join(external_roots) if external_roots else "暂无可确认的仓库外部框架目录。",
        ),
        _acceptance_item(
            "enabled_capability",
            "至少一个能力已启用",
            int(capabilities.get("enabled", 0) or 0) > 0,
            "LLM 只有在存在已启用能力时才能路由到插件。",
            "扫描外部框架后，在“能力管理”启用需要的能力。",
            detail=f"{capabilities.get('enabled', 0)}/{capabilities.get('total', 0)} 已启用。",
        ),
        _acceptance_item(
            "owner_policy",
            "高风险权限策略已配置",
            permissions.get("high_risk_requires_owner") is True and bool(_policy_id_list(permissions.get("owners", []))),
            "高风险能力必须主人确认，并建议至少配置一个主人 QQ。",
            "在“权限策略”填写主人 QQ，并保持“高风险能力必须主人确认”开启。",
            severity="warning",
        ),
        _acceptance_item(
            "production_diagnostics",
            "生产诊断通过",
            diagnostics.get("ok") is True,
            "诊断会统一检查 token、端口、持久化 store、OneBot、scanner、能力和策略。",
            "先处理“运行诊断”里的错误项，再进入验收窗口。",
            detail=f"{diagnostics.get('summary', {}).get('errors', 0)} 个错误。",
        ),
        _acceptance_item(
            "qq_closed_loop_trace",
            "QQ 触发闭环 trace 已出现",
            bool(closed_loop_ids),
            "最终证据需要同一个 dispatch_id 贯穿 trigger、bridge、delivery。",
            "用真实 QQ 发送触发消息，然后执行 capture_after。",
            detail=", ".join(closed_loop_ids[:3]) if closed_loop_ids else "暂无闭环 dispatch_id。",
        ),
        _acceptance_item(
            "production_artifacts",
            "生产验收产物通过",
            verification_ok,
            "最终必须保存 preflight、smoke、OneBot smoke、external evidence、capture before/after、capture-summary 和 verify JSON。",
            "按下方验收步骤执行，最后运行 superbot-acceptance verify --require-capture-summary。",
            detail=f"{verify.get('summary', {}).get('failed', 0)} 个产物检查未通过。",
        ),
    ]


def _acceptance_item(
    item_id: str,
    label: str,
    ok: bool,
    description: str,
    action: str,
    *,
    detail: str = "",
    severity: str = "blocker",
) -> dict[str, Any]:
    status = "pass" if ok else ("warning" if severity == "warning" else "fail")
    return {
        "id": item_id,
        "label": label,
        "ok": bool(ok),
        "status": status,
        "severity": severity,
        "description": description,
        "detail": detail,
        "next_action": action,
    }


def _acceptance_completion(checklist: list[dict[str, Any]]) -> dict[str, Any]:
    required = [item for item in checklist if item.get("severity") == "blocker"]
    passed = sum(1 for item in required if item.get("ok") is True)
    total = len(required)
    percent = round((passed / total) * 100) if total else 100
    return {
        "passed": passed,
        "total": total,
        "percent": percent,
        "label": f"{percent}%",
    }


def _limit_acceptance_checks(checks: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    return [
        {
            "name": str(check.get("name", "")),
            "message": str(check.get("message", "")),
            "path": str(check.get("path", "")) if check.get("path") else "",
        }
        for check in checks[:limit]
    ]


def _diag_code_present(payload: dict[str, Any], prefix: str) -> bool:
    return any(
        isinstance(item, dict)
        and item.get("level") == "error"
        and str(item.get("code", "")).startswith(prefix)
        for item in payload.get("diagnostics", [])
    )


def _query_many(params: dict[str, list[str]], name: str) -> list[str]:
    return [value.strip() for value in params.get(name, []) if value.strip()]


def _real_self_id(value: str) -> bool:
    normalized = str(value or "").strip().casefold()
    return bool(normalized) and normalized not in RESERVED_SMOKE_SELF_IDS and not normalized.startswith("superbot-smoke")


def _external_framework_roots(scanners: list[dict[str, Any]]) -> list[str]:
    roots: list[str] = []
    workspace = Path.cwd()
    for item in scanners:
        framework = str(item.get("framework", "") or "").strip()
        root_path = str(item.get("root_path", "") or "").strip()
        if not framework or not root_path:
            continue
        root = Path(root_path)
        if root.exists() and root.is_dir() and not _path_inside(root, workspace):
            roots.append(f"{framework}={root_path}")
    return roots


def _path_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def _closed_loop_dispatch_ids(traces: list[dict[str, Any]]) -> list[str]:
    stages_by_dispatch_id: dict[str, set[str]] = {}
    for item in traces:
        if not isinstance(item, dict):
            continue
        data = item.get("data", {})
        if not isinstance(data, dict):
            continue
        dispatch_id = str(data.get("dispatch_id", "") or "").strip()
        if not dispatch_id:
            continue
        stages_by_dispatch_id.setdefault(dispatch_id, set()).add(str(item.get("stage", "")))
    return sorted(
        dispatch_id
        for dispatch_id, stages in stages_by_dispatch_id.items()
        if {"trigger", "bridge", "delivery"}.issubset(stages)
    )


def _onebot_action_response(server: ControlServer, payload: dict[str, Any]) -> dict[str, Any]:
    action, self_id, params, timeout = _onebot_action_payload(payload)
    adapter = _onebot_adapter(server)
    connection_registry = getattr(adapter, "connection_registry", None)
    if getattr(adapter, "api_client", None) is None and (connection_registry is None or not hasattr(connection_registry, "get")):
        raise ControlAPIError(HTTPStatus.SERVICE_UNAVAILABLE, "OneBot connection registry is not configured")
    if getattr(adapter, "api_client", None) is None and connection_registry.get(self_id) is None:
        raise ControlAPIError(HTTPStatus.SERVICE_UNAVAILABLE, f"OneBot connection is offline: self_id={self_id}")

    started = _monotonic_ms()
    server.trace_log.record(
        "control",
        "onebot_action_requested",
        action=action,
        self_id=self_id,
        param_keys=sorted(params),
        target_type=_onebot_target_type(action),
        message_length=len(str(params.get("message", ""))) if "message" in params else 0,
    )
    try:
        response = _run_onebot_call(server, adapter, self_id, action, params, timeout)
    except Exception as exc:
        server.trace_log.record(
            "control",
            "onebot_action_failed",
            action=action,
            self_id=self_id,
            error=str(exc),
            exception=type(exc).__name__,
            duration_ms=_monotonic_ms() - started,
        )
        raise
    response_ok = _onebot_response_ok(response)
    server.trace_log.record(
        "control",
        "onebot_action_completed",
        action=action,
        self_id=self_id,
        response_ok=response_ok,
        status=response.get("status") if isinstance(response, dict) else None,
        retcode=response.get("retcode") if isinstance(response, dict) else None,
        duration_ms=_monotonic_ms() - started,
    )
    return {
        "ok": response_ok,
        "action": action,
        "self_id": self_id,
        "response": runtime_diagnostics.redact_value(response),
    }


def _onebot_adapter(server: ControlServer) -> Any:
    app = getattr(server, "app", None)
    adapters = getattr(app, "adapters", {}) if app is not None else {}
    adapter = adapters.get("onebot.v11") if isinstance(adapters, dict) else None
    if adapter is None:
        raise ControlAPIError(HTTPStatus.SERVICE_UNAVAILABLE, "OneBot v11 adapter is not registered")
    return adapter


def _onebot_action_payload(payload: dict[str, Any]) -> tuple[str, str, dict[str, Any], float]:
    _reject_unknown_keys(payload, {"action", "self_id", "params", "timeout", "confirm_send"}, field="OneBot action")
    action = _require_choice(_required_payload_str(payload, "action"), ONEBOT_CONTROL_ACTIONS, field="action")
    self_id = _required_payload_str(payload, "self_id")
    if not isinstance(payload.get("params", {}), dict):
        raise ValueError("params must be an object")
    params = dict(payload.get("params", {}))
    timeout = _coerce_timeout(payload.get("timeout", ONEBOT_CONTROL_TIMEOUT_DEFAULT))
    if action in ONEBOT_SEND_ACTIONS and not _coerce_bool(payload.get("confirm_send", False), field="confirm_send"):
        raise ValueError("send actions require confirm_send=true")
    _validate_onebot_action_params(action, params)
    return action, self_id, params, timeout


def _validate_onebot_action_params(action: str, params: dict[str, Any]) -> None:
    allowed: set[str]
    required: set[str]
    if action in {"get_status", "get_login_info"}:
        allowed = set()
        required = set()
    elif action == "send_private_msg":
        allowed = {"user_id", "message", "auto_escape"}
        required = {"user_id", "message"}
    elif action == "send_group_msg":
        allowed = {"group_id", "message", "auto_escape"}
        required = {"group_id", "message"}
    else:  # pragma: no cover - guarded by action choice validation
        raise ValueError(f"unsupported OneBot action: {action}")

    _reject_unknown_keys(params, allowed, field=f"{action} params")
    missing = sorted(name for name in required if name not in params)
    if missing:
        raise ValueError(f"{action} missing required param(s): {', '.join(missing)}")
    if "user_id" in params:
        params["user_id"] = _coerce_onebot_int(params["user_id"], field="params.user_id")
    if "group_id" in params:
        params["group_id"] = _coerce_onebot_int(params["group_id"], field="params.group_id")
    if "message" in params:
        message = _required_str_value(params["message"], field="params.message")
        if len(message) > ONEBOT_CONTROL_MESSAGE_MAX_CHARS:
            raise ValueError(f"params.message must be at most {ONEBOT_CONTROL_MESSAGE_MAX_CHARS} characters")
        params["message"] = message
    if "auto_escape" in params:
        params["auto_escape"] = _coerce_bool(params["auto_escape"], field="params.auto_escape")
    if action in ONEBOT_SEND_ACTIONS:
        params["auto_escape"] = True


def _coerce_onebot_int(value: Any, *, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if number <= 0:
        raise ValueError(f"{field} must be greater than 0")
    return number


def _coerce_timeout(value: Any) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("timeout must be a number") from exc
    if timeout <= 0 or timeout > ONEBOT_CONTROL_TIMEOUT_MAX:
        raise ValueError(f"timeout must be between 0 and {ONEBOT_CONTROL_TIMEOUT_MAX}")
    return timeout


def _run_onebot_call(server: ControlServer, adapter: Any, self_id: str, action: str, params: dict[str, Any], timeout: float) -> Any:
    async def call() -> Any:
        if getattr(adapter, "api_client", None) is not None:
            bot = adapter.get_bot(self_id)
            return await adapter.call_api(bot, action, **params)
        connection_registry = getattr(adapter, "connection_registry", None)
        connection = connection_registry.get(self_id) if connection_registry is not None else None
        if connection is None:
            raise RuntimeError(f"OneBot connection is offline: self_id={self_id}")
        return await connection.call_api(action, params, timeout=timeout)

    ws_server = getattr(server, "onebot_ws_server", None)
    if ws_server is not None and hasattr(ws_server, "run_threadsafe") and getattr(ws_server, "_loop", None) is not None:
        return ws_server.run_threadsafe(call(), timeout=timeout + 1.0)
    if getattr(adapter, "api_client", None) is None:
        raise ControlAPIError(HTTPStatus.SERVICE_UNAVAILABLE, "OneBot reverse WebSocket event loop is not running")
    return asyncio.run(call())


def _onebot_response_ok(response: Any) -> bool:
    if not isinstance(response, dict):
        return False
    status = response.get("status")
    if status is not None and str(status).casefold() != "ok":
        return False
    retcode = response.get("retcode")
    if retcode is None:
        return True
    try:
        return int(retcode) == 0
    except (TypeError, ValueError):
        return False


def _onebot_target_type(action: str) -> str:
    if action == "send_private_msg":
        return "user"
    if action == "send_group_msg":
        return "group"
    return ""


def _monotonic_ms() -> int:
    return int(time.monotonic() * 1000)


def _capability_index_snapshot(index: CapabilityIndex) -> list[dict[str, Any]]:
    return index.to_list()


def _restore_capability_index(index: CapabilityIndex, snapshot: list[dict[str, Any]]) -> None:
    cards = [CapabilityCard.from_dict(item) for item in snapshot]
    snapshot_ids = {card.capability_id for card in cards}
    for card in list(index.list()):
        if card.capability_id not in snapshot_ids:
            index.remove(card.capability_id)
    for card in cards:
        index.add(card)


def _restore_capability_card(index: CapabilityIndex, capability_id: str, snapshot: dict[str, Any]) -> None:
    restored = CapabilityCard.from_dict(snapshot)
    current = index.get(capability_id)
    if current is None:
        index.add(restored)
        return
    for key, value in restored.to_dict().items():
        setattr(current, key, value)


def _scanner_config_snapshot(registry: Any | None, framework: str) -> dict[str, Any] | None:
    if registry is None:
        return None
    config = getattr(registry, "configs", {}).get(framework)
    return None if config is None else config.to_dict()


def _restore_scanner_config(registry: Any | None, framework: str, snapshot: dict[str, Any] | None) -> None:
    if registry is None:
        return
    if snapshot is None:
        registry.configs.pop(framework, None)
        return
    config = registry.configure(snapshot["framework"], snapshot["root_path"], enabled=bool(snapshot.get("enabled", True)))
    config.metadata = dict(snapshot.get("metadata", {}))


def _policy_snapshot(delivery_policy: Any | None, permission_policy: Any | None) -> dict[str, Any]:
    return _policies(delivery_policy, permission_policy)


def _locked(value: Any) -> Any:
    lock = getattr(value, "_lock", None)
    return lock if lock is not None else nullcontext()


def _restore_policies(delivery_policy: Any | None, permission_policy: Any | None, snapshot: dict[str, Any]) -> None:
    delivery = snapshot.get("delivery", {})
    if delivery_policy is not None:
        with _locked(delivery_policy):
            delivery_policy.default_mode = delivery.get("default_mode", delivery_policy.default_mode)
            delivery_policy.overrides = dict(delivery.get("overrides", {}))
    permissions = snapshot.get("permissions", {})
    if permission_policy is not None:
        with _locked(permission_policy):
            for name in ("owners", "user_whitelist", "user_blacklist", "group_whitelist", "group_blacklist"):
                setattr(permission_policy, name, set(permissions.get(name, [])))
            permission_policy.high_risk_requires_owner = bool(
                permissions.get("high_risk_requires_owner", permission_policy.high_risk_requires_owner)
            )


def _capabilities_response(server: ControlServer, query: str) -> dict[str, Any]:
    params = parse_qs(query)
    framework = _query_one(params, "framework")
    enabled = _query_bool(params, "enabled")
    search = (_query_one(params, "q") or _query_one(params, "query") or "").casefold()

    cards = server.capability_index.list()
    if framework:
        cards = [card for card in cards if card.framework == framework]
    if enabled is not None:
        cards = [card for card in cards if card.enabled is enabled]

    items = [card.to_dict() for card in cards]
    if search:
        items = [item for item in items if search in _search_blob(item)]
    page_items, page = _paginate(items, params)
    return {"capabilities": page_items, "page": page}


def _traces_response(server: ControlServer, query: str) -> dict[str, Any]:
    params = parse_qs(query)
    stage = _query_one(params, "stage")
    message = _query_one(params, "message")
    search = (_query_one(params, "q") or _query_one(params, "query") or "").casefold()
    redacted = _query_bool(params, "redacted")
    if redacted is None:
        redacted = True
    if not redacted and not server.api_token:
        raise ControlAPIError(HTTPStatus.FORBIDDEN, "Raw trace access requires a control API token")

    items = server.trace_log.to_list()
    if stage:
        items = [item for item in items if item.get("stage") == stage]
    if message:
        items = [item for item in items if item.get("message") == message]
    if search:
        items = [item for item in items if search in _search_blob(item)]
    page_items, page = _paginate(items, params)
    if redacted:
        page_items = [_redact_trace_item(item) for item in page_items]
    return {"traces": page_items, "page": page, "redacted": redacted}


def _redact_trace_item(item: dict[str, Any]) -> dict[str, Any]:
    redacted = dict(item)
    if "data" in redacted:
        redacted["data"] = runtime_diagnostics.redact_trace_data(redacted["data"])
    return redacted


def _query_one(params: dict[str, list[str]], name: str) -> str | None:
    values = params.get(name)
    if not values:
        return None
    value = values[0].strip()
    return value or None


def _query_bool(params: dict[str, list[str]], name: str) -> bool | None:
    value = _query_one(params, name)
    if value is None:
        return None
    return _coerce_bool(value, field=name)


def _query_int(params: dict[str, list[str]], name: str, default: int | None = None) -> int | None:
    value = _query_one(params, name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _paginate(items: list[dict[str, Any]], params: dict[str, list[str]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    total = len(items)
    offset = _query_int(params, "offset", 0)
    limit = _query_int(params, "limit")
    if offset is None or offset < 0:
        raise ValueError("offset must be greater than or equal to 0")
    if limit is not None and (limit < 1 or limit > 500):
        raise ValueError("limit must be between 1 and 500")
    end = None if limit is None else offset + limit
    page_items = items[offset:end]
    return page_items, {"total": total, "count": len(page_items), "offset": offset, "limit": limit}


def _search_blob(item: dict[str, Any]) -> str:
    return json.dumps(item, ensure_ascii=False, sort_keys=True).casefold()


def _store_status(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"configured": False}
    parent = path.parent
    exists = path.exists()
    parent_exists = parent.exists()
    parent_writable = parent_exists and os.access(parent, os.W_OK)
    file_writable = exists and os.access(path, os.W_OK)
    return {
        "configured": True,
        "path": str(path),
        "exists": exists,
        "parent_exists": parent_exists,
        "parent_writable": parent_writable,
        "file_writable": file_writable,
        "writable": parent_writable and (not exists or file_writable),
    }


def _scanners(registry: Any | None) -> list[dict[str, Any]]:
    if registry is None or not hasattr(registry, "list"):
        return []
    return [config.to_dict() for config in registry.list()]


def _policies(delivery_policy: Any | None, permission_policy: Any | None) -> dict[str, Any]:
    permissions: dict[str, Any] = {}
    if permission_policy is not None:
        with _locked(permission_policy):
            permissions = {
                "owners": _policy_id_list(permission_policy.owners),
                "user_whitelist": _policy_id_list(permission_policy.user_whitelist),
                "user_blacklist": _policy_id_list(permission_policy.user_blacklist),
                "group_whitelist": _policy_id_list(permission_policy.group_whitelist),
                "group_blacklist": _policy_id_list(permission_policy.group_blacklist),
                "high_risk_requires_owner": permission_policy.high_risk_requires_owner,
            }
    delivery: dict[str, Any] = {}
    if delivery_policy is not None:
        with _locked(delivery_policy):
            delivery = {
                "default_mode": delivery_policy.default_mode,
                "overrides": dict(delivery_policy.overrides),
            }
    return {"delivery": delivery, "permissions": permissions}


def _policy_id_list(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        iterable = [values]
    else:
        try:
            iterable = list(values)
        except TypeError:
            iterable = [values]
    return sorted({normalized for value in iterable if (normalized := str(value).strip())})


def load_policy_file(path: str | Path, delivery_policy: Any | None, permission_policy: Any | None) -> None:
    path_obj = Path(path)
    if not path_obj.exists():
        return
    value = json.loads(path_obj.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("policy JSON must be an object")
    _update_policies(delivery_policy, permission_policy, value)


def save_policy_file(path: str | Path, delivery_policy: Any | None, permission_policy: Any | None) -> None:
    body = json.dumps(_policies(delivery_policy, permission_policy), ensure_ascii=False, indent=2)
    atomic_write_text(path, body + "\n")


def load_llm_provider_file(path: str | Path) -> dict[str, Any]:
    path_obj = Path(path)
    if not path_obj.exists():
        return {}
    value = json.loads(path_obj.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("LLM provider JSON must be an object")
    provider = value.get("provider", value)
    if not isinstance(provider, dict):
        raise ValueError("LLM provider entry must be an object")
    return _llm_provider_file_to_config(provider)


def save_llm_provider_file(path: str | Path, config: dict[str, Any]) -> None:
    path_obj = Path(path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)
    provider = _llm_provider_file_from_config(config)
    body = json.dumps({"provider": provider}, ensure_ascii=False, indent=2)
    atomic_write_text(path_obj, body + "\n")


def _llm_provider_file_to_config(provider: dict[str, Any]) -> dict[str, Any]:
    provider_type = str(provider.get("type", provider.get("provider_type", "")) or "").strip() or "openai_compatible"
    normalized_type = provider_type.casefold().replace("-", "_")
    config: dict[str, Any] = {"llm_provider_type": "openai_compatible" if normalized_type in {"openai", "openai_compatible", "openai_compat"} else "json_http"}
    if config["llm_provider_type"] == "openai_compatible":
        config.update(
            {
                "llm_provider_name": str(provider.get("name", provider.get("provider_name", "")) or "").strip(),
                "llm_api_base": str(provider.get("api_base", provider.get("base_url", "")) or "").strip(),
                "llm_api_key": str(provider.get("api_key", provider.get("key", "")) or "").strip(),
                "llm_model": str(provider.get("model", "") or "").strip(),
                "llm_json_mode": _coerce_bool(provider.get("json_mode", False), field="llm_json_mode")
                if "json_mode" in provider
                else False,
            }
        )
    else:
        config.update(
            {
                "llm_decision_url": str(provider.get("decision_url", provider.get("url", "")) or "").strip(),
                "llm_decision_token": str(provider.get("decision_token", provider.get("token", "")) or "").strip(),
            }
        )
    if "timeout" in provider:
        config["llm_decision_timeout"] = float(provider.get("timeout") or 10.0)
    return config


def _llm_provider_file_from_config(config: dict[str, Any]) -> dict[str, Any]:
    provider_type = _llm_provider_type_from_config(config) or "openai_compatible"
    if provider_type == "json_http":
        return {
            "type": "json_http",
            "decision_url": str(config.get("llm_decision_url", "") or ""),
            "decision_token": str(config.get("llm_decision_token", "") or ""),
            "timeout": float(config.get("llm_decision_timeout", 10.0) or 10.0),
        }
    return {
        "type": "openai_compatible",
        "name": str(config.get("llm_provider_name", "") or ""),
        "api_base": str(config.get("llm_api_base", "") or ""),
        "api_key": str(config.get("llm_api_key", "") or ""),
        "model": str(config.get("llm_model", "") or ""),
        "timeout": float(config.get("llm_decision_timeout", 10.0) or 10.0),
        "json_mode": _llm_json_mode(config),
    }


def load_scanner_file(path: str | Path, scanner_registry: Any | None) -> None:
    if scanner_registry is None:
        return
    path_obj = Path(path)
    if not path_obj.exists():
        return
    value = json.loads(path_obj.read_text(encoding="utf-8-sig"))
    if isinstance(value, dict):
        _reject_unknown_keys(value, {"scanners"}, field="scanner file")
        scanners = value.get("scanners", [])
    else:
        scanners = value
    if not isinstance(scanners, list):
        raise ValueError("scanner JSON must be a list or an object with a scanners list")
    seen_frameworks: set[str] = set()
    for item in scanners:
        if not isinstance(item, dict):
            raise ValueError("scanner entries must be objects")
        _reject_unknown_keys(item, {"framework", "root_path", "enabled", "metadata"}, field="scanner entry")
        if "framework" not in item:
            raise ValueError("scanner entry missing required field: framework")
        if "root_path" not in item:
            raise ValueError("scanner entry missing required field: root_path")
        framework = _required_str_value(item["framework"], field="scanner.framework")
        if framework in seen_frameworks:
            raise ValueError(f"duplicate scanner framework: {framework}")
        seen_frameworks.add(framework)
        root_path = _required_str_value(item["root_path"], field="scanner.root_path")
        config = scanner_registry.configure(
            framework,
            root_path,
            enabled=_coerce_bool(item.get("enabled", True), field="enabled"),
        )
        metadata = item.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("scanner metadata must be an object")
        config.metadata = dict(metadata)


def save_scanner_file(path: str | Path, scanner_registry: Any | None) -> None:
    body = json.dumps({"scanners": _scanners(scanner_registry)}, ensure_ascii=False, indent=2)
    atomic_write_text(path, body + "\n")


def _capability_updates(payload: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_keys(
        payload,
        {"enabled", "delivery_mode", "confirmation_policy", "risk_level", "permissions"},
        field="capability update",
    )
    updates: dict[str, Any] = {}
    if "enabled" in payload:
        updates["enabled"] = _coerce_bool(payload["enabled"], field="enabled")
    if "delivery_mode" in payload:
        updates["delivery_mode"] = _require_choice(
            str(payload["delivery_mode"]),
            VALID_CAPABILITY_DELIVERY_MODES,
            field="delivery_mode",
        )
    if "confirmation_policy" in payload:
        updates["confirmation_policy"] = _require_choice(
            str(payload["confirmation_policy"]),
            VALID_CONFIRMATION_POLICIES,
            field="confirmation_policy",
        )
    if "risk_level" in payload:
        updates["risk_level"] = _require_choice(str(payload["risk_level"]), VALID_RISK_LEVELS, field="risk_level")
    if "permissions" in payload:
        permissions = payload["permissions"]
        if not isinstance(permissions, dict):
            raise ValueError("permissions must be an object")
        updates["permissions"] = validate_capability_permissions(permissions)
    return updates


def _required_payload_str(payload: dict[str, Any], name: str) -> str:
    if name not in payload:
        raise ValueError(f"{name} is required")
    return _required_str_value(payload[name], field=name)


def _optional_payload_dict(payload: dict[str, Any], name: str) -> dict[str, Any] | None:
    if name not in payload:
        return None
    value = payload[name]
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return dict(value)


def _reject_unknown_keys(value: dict[str, Any], allowed: set[str], *, field: str) -> None:
    unknown = sorted(str(key) for key in value if key not in allowed)
    if not unknown:
        return
    joined = ", ".join(unknown)
    raise ValueError(f"{field} contains unsupported field(s): {joined}")


def _required_str_value(value: Any, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} must not be empty")
    return normalized


def _coerce_bool(value: Any, *, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off"}:
            return False
    raise ValueError(f"{field} must be a boolean")


def _require_choice(value: str, choices: set[str], *, field: str) -> str:
    normalized = value.strip()
    if normalized not in choices:
        allowed = ", ".join(sorted(choices))
        raise ValueError(f"{field} must be one of: {allowed}")
    return normalized


def _coerce_str_set(value: Any, *, field: str) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, dict) or not isinstance(value, list):
        raise ValueError(f"{field} must be a list of strings")
    else:
        if any(not isinstance(item, str) for item in value):
            raise ValueError(f"{field} must be a list of strings")
        values = value
    normalized = {item.strip() for item in values}
    if any(not item for item in normalized):
        raise ValueError(f"{field} entries must not be empty")
    return normalized


def _llm_provider_config_snapshot(server: ControlServer) -> dict[str, Any]:
    app = getattr(server, "app", None)
    config = getattr(app, "config", {}) if app is not None else {}
    keys = (
        "llm_provider_type",
        "llm_provider_name",
        "llm_api_base",
        "llm_api_key",
        "llm_model",
        "llm_json_mode",
        "llm_decision_url",
        "llm_decision_token",
        "llm_decision_timeout",
    )
    snapshot = {key: config.get(key) for key in keys if key in config}
    if "llm_decision_timeout" not in snapshot:
        snapshot["llm_decision_timeout"] = 10.0
    return snapshot


def _restore_llm_provider_config(server: ControlServer, snapshot: dict[str, Any]) -> None:
    app = getattr(server, "app", None)
    if app is None:
        return
    for key in (
        "llm_provider_type",
        "llm_provider_name",
        "llm_api_base",
        "llm_api_key",
        "llm_model",
        "llm_json_mode",
        "llm_decision_url",
        "llm_decision_token",
        "llm_decision_timeout",
    ):
        app.config.pop(key, None)
    app.config.update(snapshot)
    _refresh_task_orchestrator_provider(server)


def _llm_provider_updates(
    server: ControlServer,
    payload: dict[str, Any],
    *,
    allow_secret_required: bool = True,
) -> dict[str, Any]:
    _reject_unknown_keys(
        payload,
        {
            "type",
            "provider_type",
            "name",
            "provider_name",
            "api_base",
            "base_url",
            "api_key",
            "key",
            "model",
            "json_mode",
            "decision_url",
            "url",
            "decision_token",
            "token",
            "timeout",
            "clear",
            "clear_api_key",
            "clear_key",
            "clear_decision_token",
            "clear_token",
        },
        field="LLM provider update",
    )
    if _coerce_bool(payload.get("clear", False), field="clear") if "clear" in payload else False:
        return {"llm_decision_timeout": 10.0}

    current = _llm_provider_config_snapshot(server)
    provider_type = str(
        payload.get("type", payload.get("provider_type", current.get("llm_provider_type", "openai_compatible"))) or ""
    ).strip()
    if not provider_type:
        provider_type = "openai_compatible"
    provider_type = "openai_compatible" if provider_type.casefold().replace("-", "_") in {"openai", "openai_compatible", "openai_compat"} else "json_http"

    next_config: dict[str, Any] = {
        "llm_provider_type": provider_type,
        "llm_decision_timeout": _coerce_llm_timeout(payload.get("timeout", current.get("llm_decision_timeout", 10.0))),
    }
    if provider_type == "openai_compatible":
        clear_api_key = _secret_clear_requested(payload, ("clear_api_key", "clear_key"))
        next_config.update(
            {
                "llm_provider_name": _optional_update_str(
                    payload,
                    ("name", "provider_name"),
                    default=str(current.get("llm_provider_name", "") or ""),
                ),
                "llm_api_base": _optional_update_str(
                    payload,
                    ("api_base", "base_url"),
                    default=str(current.get("llm_api_base", "") or ""),
                ),
                "llm_api_key": ""
                if clear_api_key
                else _optional_secret_update(
                    payload,
                    ("api_key", "key"),
                    default=str(current.get("llm_api_key", "") or ""),
                ),
                "llm_model": _optional_update_str(payload, ("model",), default=str(current.get("llm_model", "") or "")),
                "llm_json_mode": _coerce_bool(
                    payload.get("json_mode", current.get("llm_json_mode", False)),
                    field="json_mode",
                ),
            }
        )
    else:
        clear_decision_token = _secret_clear_requested(payload, ("clear_decision_token", "clear_token"))
        next_config.update(
            {
                "llm_decision_url": _optional_update_str(
                    payload,
                    ("decision_url", "url"),
                    default=str(current.get("llm_decision_url", "") or ""),
                ),
                "llm_decision_token": ""
                if clear_decision_token
                else _optional_secret_update(
                    payload,
                    ("decision_token", "token"),
                    default=str(current.get("llm_decision_token", "") or ""),
                ),
            }
        )
    errors = validate_decision_provider_config(next_config)
    allowed_secret_errors: set[str] = set()
    if provider_type == "openai_compatible" and (
        not allow_secret_required or _secret_clear_requested(payload, ("clear_api_key", "clear_key"))
    ):
        allowed_secret_errors.add("LLM API key is required")
    if errors and not allowed_secret_errors:
        raise ValueError("; ".join(errors))
    if errors:
        remaining = [error for error in errors if error not in allowed_secret_errors]
        if remaining:
            raise ValueError("; ".join(remaining))
    return next_config


def _optional_update_str(payload: dict[str, Any], keys: tuple[str, ...], *, default: str) -> str:
    for key in keys:
        if key in payload:
            value = payload[key]
            if value is None:
                return ""
            if not isinstance(value, str):
                raise ValueError(f"{key} must be a string")
            return value.strip()
    return default


def _optional_secret_update(payload: dict[str, Any], keys: tuple[str, ...], *, default: str) -> str:
    value = _optional_update_str(payload, keys, default=default)
    return value if value else default


def _secret_clear_requested(payload: dict[str, Any], keys: tuple[str, ...]) -> bool:
    requested = False
    for key in keys:
        if key in payload:
            requested = _coerce_bool(payload[key], field=key) or requested
    return requested


def _coerce_llm_timeout(value: Any) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("timeout must be a number") from exc
    if timeout <= 0 or timeout > 120:
        raise ValueError("timeout must be between 0 and 120")
    return timeout


def _llm_json_mode(config: dict[str, Any]) -> bool:
    value = config.get("llm_json_mode", False)
    return _coerce_bool(value, field="llm_json_mode") if value not in (None, "") else False


def _apply_llm_provider_updates(server: ControlServer, updates: dict[str, Any]) -> None:
    app = getattr(server, "app", None)
    if app is None:
        raise ValueError("app is not configured")
    for key in (
        "llm_provider_type",
        "llm_provider_name",
        "llm_api_base",
        "llm_api_key",
        "llm_model",
        "llm_json_mode",
        "llm_decision_url",
        "llm_decision_token",
        "llm_decision_timeout",
    ):
        app.config.pop(key, None)
    app.config.update({key: value for key, value in updates.items() if value not in (None, "")})


def _refresh_task_orchestrator_provider(server: ControlServer) -> None:
    app = getattr(server, "app", None)
    orchestrator = getattr(app, "_task_orchestrator", None) if app is not None else None
    if orchestrator is None:
        return
    try:
        provider = build_decision_provider_from_config(getattr(app, "config", {}))
    except ValueError:
        provider = None
    orchestrator.trigger_gate = TriggerGate(app.capability_index, decision_provider=provider)


def _llm_provider_public_from_config(config: dict[str, Any]) -> dict[str, Any]:
    provider_type = _llm_provider_type_from_config(config) or "openai_compatible"
    missing_fields = _llm_provider_missing_fields(config, provider_type)
    validation_errors = validate_decision_provider_config(config) if provider_type else []
    valid = not missing_fields and not validation_errors
    if provider_type == "json_http":
        return {
            "type": "json_http",
            "valid": valid,
            "missing_fields": missing_fields,
            "validation_errors": validation_errors,
            "decision_url": str(config.get("llm_decision_url", "") or ""),
            "token_configured": bool(str(config.get("llm_decision_token", "") or "").strip()),
            "timeout": float(config.get("llm_decision_timeout", 10.0) or 10.0),
        }
    return {
        "type": "openai_compatible",
        "valid": valid,
        "missing_fields": missing_fields,
        "validation_errors": validation_errors,
        "name": str(config.get("llm_provider_name", "") or ""),
        "api_base": str(config.get("llm_api_base", "") or ""),
        "model": str(config.get("llm_model", "") or ""),
        "api_key_configured": bool(str(config.get("llm_api_key", "") or "").strip()),
        "api_key_preview": _secret_preview(str(config.get("llm_api_key", "") or "")),
        "timeout": float(config.get("llm_decision_timeout", 10.0) or 10.0),
        "json_mode": _llm_json_mode(config),
    }


def _decision_summary(decision: Any) -> dict[str, Any]:
    if decision is None:
        return {"returned": False}
    return {
        "returned": True,
        "should_call": bool(getattr(decision, "should_call", False)),
        "target_capability": getattr(decision, "target_capability", None),
        "confidence": getattr(decision, "confidence", 0.0),
        "reason": getattr(decision, "reason", ""),
        "arguments": runtime_diagnostics.redact_value(getattr(decision, "arguments", {})),
        "confirmation_required": bool(getattr(decision, "confirmation_required", False)),
    }


def _latest_llm_provider_test(
    traces: list[dict[str, Any]],
    *,
    provider_type: str = "",
    model: str = "",
) -> dict[str, Any] | None:
    expected_provider_type = str(provider_type or "").strip()
    expected_model = str(model or "").strip()
    for item in reversed(traces):
        if not isinstance(item, dict):
            continue
        if item.get("stage") != "control" or item.get("message") != "llm_provider_test_completed":
            continue
        data = item.get("data", {})
        if not isinstance(data, dict):
            data = {}
        tested_provider_type = str(data.get("provider_type", "") or "").strip()
        tested_model = str(data.get("model", "") or "").strip()
        if expected_provider_type and tested_provider_type != expected_provider_type:
            continue
        if expected_model and tested_model != expected_model:
            continue
        decision = data.get("decision", {})
        if not isinstance(decision, dict):
            decision = {}
        decision_returned = bool(decision.get("returned"))
        return {
            "trace_id": str(item.get("trace_id", "") or ""),
            "created_at": str(item.get("created_at", "") or ""),
            "provider_type": tested_provider_type,
            "model": tested_model,
            "decision_returned": decision_returned,
            "should_call": bool(decision.get("should_call")),
            "target_capability": str(decision.get("target_capability", "") or ""),
        }
    return None


def _secret_preview(value: str) -> str:
    secret = str(value or "").strip()
    if not secret:
        return ""
    if len(secret) <= 8:
        return "***"
    return f"{secret[:4]}...{secret[-4:]}"


def _update_policies(delivery_policy: Any | None, permission_policy: Any | None, payload: dict[str, Any]) -> None:
    _reject_unknown_keys(payload, {"delivery", "permissions"}, field="policy update")
    delivery = payload.get("delivery")
    if "delivery" in payload and not isinstance(delivery, dict):
        raise ValueError("delivery must be an object")
    with _locked(delivery_policy):
        next_default_mode = getattr(delivery_policy, "default_mode", "")
        next_overrides = dict(getattr(delivery_policy, "overrides", {}))
    if delivery_policy is not None and isinstance(delivery, dict):
        _reject_unknown_keys(delivery, {"default_mode", "overrides"}, field="delivery policy")
        if "default_mode" in delivery:
            next_default_mode = _require_choice(
                str(delivery["default_mode"]),
                VALID_DELIVERY_MODES,
                field="delivery.default_mode",
            )
        if "overrides" in delivery and not isinstance(delivery["overrides"], dict):
            raise ValueError("delivery.overrides must be an object")
        if "overrides" in delivery:
            next_overrides = {
                require_delivery_override_key(str(key), field=f"delivery.overrides.{key}"): _require_choice(
                    str(value),
                    VALID_DELIVERY_MODES,
                    field=f"delivery.overrides.{key}",
                )
                for key, value in delivery["overrides"].items()
            }

    permissions = payload.get("permissions")
    if "permissions" in payload and not isinstance(permissions, dict):
        raise ValueError("permissions must be an object")
    next_permission_sets: dict[str, set[str]] = {}
    with _locked(permission_policy):
        next_high_risk_requires_owner = getattr(permission_policy, "high_risk_requires_owner", True)
    if permission_policy is not None and isinstance(permissions, dict):
        _reject_unknown_keys(
            permissions,
            {
                "owners",
                "user_whitelist",
                "user_blacklist",
                "group_whitelist",
                "group_blacklist",
                "high_risk_requires_owner",
            },
            field="permissions policy",
        )
        for name in ("owners", "user_whitelist", "user_blacklist", "group_whitelist", "group_blacklist"):
            with _locked(permission_policy):
                next_permission_sets[name] = set(getattr(permission_policy, name))
            if name in permissions:
                next_permission_sets[name] = _coerce_str_set(permissions[name], field=f"permissions.{name}")
        if "high_risk_requires_owner" in permissions:
            next_high_risk_requires_owner = _coerce_bool(
                permissions["high_risk_requires_owner"],
                field="permissions.high_risk_requires_owner",
            )

    if delivery_policy is not None:
        with _locked(delivery_policy):
            delivery_policy.default_mode = next_default_mode
            delivery_policy.overrides = next_overrides
    if permission_policy is not None:
        with _locked(permission_policy):
            for name, values in next_permission_sets.items():
                setattr(permission_policy, name, values)
            permission_policy.high_risk_requires_owner = next_high_risk_requires_owner



def _dashboard_html() -> str:
    return render_dashboard_html(DEFAULT_ONEBOT_WS_PORT, DEFAULT_ONEBOT_WS_PATH)
