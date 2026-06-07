"""Runtime diagnostics shared by the CLI and live control API."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ..capabilities import (
    VALID_CAPABILITY_DELIVERY_MODES,
    VALID_CONFIRMATION_POLICIES,
    VALID_DELIVERY_MODES,
    VALID_RISK_LEVELS,
    validate_capability_permissions,
)
from ..delivery.policy import DELIVERY_OVERRIDE_KEY_FORMATS, is_valid_delivery_override_key
from ..llm import validate_decision_provider_config

SENSITIVE_KEY_PARTS = ("token", "secret", "password", "api_key", "apikey", "authorization")
PLACEHOLDER_SECRET_VALUES = frozenset(
    {
        "change-me",
        "changeme",
        "default",
        "example",
        "password",
        "replace-me",
        "replace_me",
        "secret",
        "test",
        "token",
        "ws-change-me",
        "your-secret",
        "your-token",
        "your_secret",
        "your_token",
    }
)
TRACE_CONTENT_KEYS = frozenset(
    {
        "arguments",
        "api_response",
        "body",
        "content",
        "input",
        "message",
        "output",
        "payload",
        "prompt",
        "raw",
        "raw_message",
        "request",
        "request_body",
        "response",
        "text",
    }
)


def redact_value(value: Any) -> Any:
    """Redact secret-like keys and URL credentials/query/fragment data."""

    return _redact_value(value)


def redact_trace_data(value: Any) -> Any:
    """Redact trace payloads before exposing them through the control API."""

    return _redact_value(value, extra_sensitive_keys=TRACE_CONTENT_KEYS)


def validation_payload(server: Any, *, strict: bool = False, production: bool = False, redacted: bool = False) -> dict[str, Any]:
    diagnostics = validate_runtime(server)
    if production:
        validate_production_runtime(server, diagnostics)
    if strict:
        warning_codes = [str(item.get("code", "")) for item in diagnostics if item.get("level") == "warning"]
        if warning_codes:
            _add_diag(
                diagnostics,
                "error",
                "strict_validation_failed",
                "Strict validation treats warning diagnostics as deployment blockers.",
                warning_codes=warning_codes,
            )
    if redacted:
        diagnostics = redact_value(diagnostics)
    summary = {
        "errors": sum(1 for item in diagnostics if item["level"] == "error"),
        "warnings": sum(1 for item in diagnostics if item["level"] == "warning"),
        "info": sum(1 for item in diagnostics if item["level"] == "info"),
    }
    return {
        "ok": summary["errors"] == 0,
        "mode": {"strict": bool(strict), "production": bool(production), "redacted": bool(redacted)},
        "summary": summary,
        "diagnostics": diagnostics,
    }


def validation_error_payload(exc: BaseException, *, redacted: bool = False) -> dict[str, Any]:
    payload = {
        "ok": False,
        "summary": {"errors": 1, "warnings": 0, "info": 0},
        "diagnostics": [
            {
                "level": "error",
                "code": "runtime_config_load_failed",
                "message": str(exc),
                "data": {"exception": type(exc).__name__},
            }
        ],
    }
    return redact_value(payload) if redacted else payload


def validate_runtime(server: Any) -> list[dict[str, Any]]:
    diagnostics: list[dict[str, Any]] = []
    app = getattr(server, "app", None)

    _validate_port(diagnostics, code="control_port_invalid", label="control server", port=getattr(server, "port", 0))
    _validate_store_path(diagnostics, code="capability_store", path=getattr(server, "capability_store_path", None))
    _validate_store_path(diagnostics, code="policy_store", path=getattr(server, "policy_store_path", None))
    _validate_store_path(diagnostics, code="scanner_store", path=getattr(server, "scanner_store_path", None))

    if app is None:
        _add_diag(diagnostics, "error", "runtime_app_missing", "Control server is not bound to a SuperBot app.")
        return diagnostics

    _validate_delivery_policy(diagnostics, app.delivery_policy)
    _validate_permission_policy(diagnostics, app.permission_policy)
    _validate_llm_decision_provider(diagnostics, getattr(app, "config", {}))

    api_token = str(getattr(server, "api_token", "") or "")
    if api_token:
        _add_diag(diagnostics, "info", "control_api_token_configured", "Control API token authentication is enabled.")
        if _is_placeholder_secret(api_token):
            _add_diag(
                diagnostics,
                "warning",
                "control_api_token_placeholder",
                "Control API token still looks like a placeholder value.",
                token_label="api_token",
            )
    else:
        _add_diag(
            diagnostics,
            "warning",
            "control_api_without_token",
            "Control API token authentication is disabled.",
        )

    scanners = app.scanner_registry.list()
    if not scanners:
        _add_diag(diagnostics, "info", "no_scanners_configured", "No framework scanners are configured.")
    for config in scanners:
        _validate_scanner_root(diagnostics, config)

    cards = app.capability_index.list()
    if not cards:
        _add_diag(diagnostics, "info", "no_capabilities_loaded", "No capabilities are loaded.")
    for card in cards:
        _validate_capability_card(diagnostics, card)

    if getattr(app, "_task_orchestrator_enabled", False) and not app.capability_index.list(enabled_only=True):
        _add_diag(
            diagnostics,
            "warning",
            "task_orchestrator_without_enabled_capabilities",
            "Task orchestrator is enabled but no enabled capabilities are loaded.",
        )

    ws_server = getattr(server, "onebot_ws_server", None)
    if ws_server is None:
        _add_diag(diagnostics, "info", "onebot_ws_disabled", "OneBot reverse WebSocket server is disabled.")
    else:
        _validate_port(diagnostics, code="onebot_port_invalid", label="OneBot reverse WebSocket", port=ws_server.port)
        if importlib.util.find_spec("websockets") is None:
            _add_diag(
                diagnostics,
                "error",
                "onebot_websockets_dependency_missing",
                "OneBot reverse WebSocket is enabled but the optional 'websockets' dependency is not installed.",
            )
        ws_token = str(getattr(ws_server, "access_token", "") or "")
        if not ws_token:
            _add_diag(
                diagnostics,
                "warning",
                "onebot_ws_without_token",
                "OneBot reverse WebSocket token authentication is disabled.",
            )
        elif _is_placeholder_secret(ws_token):
            _add_diag(
                diagnostics,
                "warning",
                "onebot_ws_token_placeholder",
                "OneBot reverse WebSocket token still looks like a placeholder value.",
                token_label="onebot_token",
            )
        if not ws_server.paths:
            _add_diag(
                diagnostics,
                "error",
                "onebot_ws_without_paths",
                "OneBot reverse WebSocket has no allowed request paths configured.",
            )
        else:
            _validate_onebot_paths(diagnostics, ws_server.paths)

    return diagnostics


def validate_production_runtime(server: Any, diagnostics: list[dict[str, Any]]) -> None:
    app = getattr(server, "app", None)
    if app is None:
        return

    api_token = str(getattr(server, "api_token", "") or "")
    if not api_token:
        _add_diag(
            diagnostics,
            "error",
            "production_control_api_token_required",
            "Production startup requires a control API token.",
        )
    elif _is_placeholder_secret(api_token):
        _add_diag(
            diagnostics,
            "error",
            "production_control_api_token_placeholder",
            "Production startup requires replacing placeholder control API tokens.",
        )
    if not _is_loopback_host(getattr(server, "host", "")):
        _add_diag(
            diagnostics,
            "error",
            "production_control_host_not_loopback",
            "Production startup requires the control server to bind to a loopback host.",
            host=server.host,
        )
    _validate_production_store(diagnostics, "capabilities", getattr(server, "capability_store_path", None))
    _validate_production_store(diagnostics, "policies", getattr(server, "policy_store_path", None))
    _validate_production_store(diagnostics, "scanners", getattr(server, "scanner_store_path", None))

    if not getattr(app, "_task_orchestrator_enabled", False):
        _add_diag(
            diagnostics,
            "error",
            "production_task_orchestrator_required",
            "Production startup requires the task orchestrator to be enabled.",
        )
    ws_server = getattr(server, "onebot_ws_server", None)
    if ws_server is None:
        _add_diag(
            diagnostics,
            "error",
            "production_onebot_ws_required",
            "Production startup requires the OneBot reverse WebSocket server.",
        )
    elif not ws_server.access_token:
        _add_diag(
            diagnostics,
            "error",
            "production_onebot_ws_token_required",
            "Production startup requires a OneBot reverse WebSocket token.",
        )
    elif _is_placeholder_secret(str(ws_server.access_token)):
        _add_diag(
            diagnostics,
            "error",
            "production_onebot_ws_token_placeholder",
            "Production startup requires replacing placeholder OneBot reverse WebSocket tokens.",
        )

    scanners = app.scanner_registry.list()
    enabled_scanners = [config for config in scanners if config.enabled]
    if not scanners:
        _add_diag(
            diagnostics,
            "error",
            "production_scanner_required",
            "Production startup requires at least one configured scanner.",
        )
    elif not enabled_scanners:
        _add_diag(
            diagnostics,
            "error",
            "production_enabled_scanner_required",
            "Production startup requires at least one enabled scanner.",
        )
    if not app.capability_index.list(enabled_only=True):
        _add_diag(
            diagnostics,
            "error",
            "production_enabled_capability_required",
            "Production startup requires at least one enabled capability.",
        )
    if app.permission_policy.high_risk_requires_owner is not True:
        _add_diag(
            diagnostics,
            "error",
            "production_high_risk_owner_policy_required",
            "Production startup requires high-risk capabilities to require owner permission.",
        )


def _validate_port(diagnostics: list[dict[str, Any]], *, code: str, label: str, port: int) -> None:
    if not 0 <= int(port) <= 65535:
        _add_diag(diagnostics, "error", code, f"{label} port is outside the valid range 0-65535.", port=port)


def _is_loopback_host(host: str) -> bool:
    normalized = str(host or "").strip().casefold()
    return normalized in {"127.0.0.1", "localhost", "::1"}


def _is_placeholder_secret(value: str) -> bool:
    normalized = str(value or "").strip().casefold()
    if normalized in PLACEHOLDER_SECRET_VALUES:
        return True
    return normalized.startswith(("change-me-", "replace-me-", "your-token-", "your-secret-"))


def _validate_onebot_paths(diagnostics: list[dict[str, Any]], paths: Any) -> None:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for path in paths:
        normalized = str(path or "").strip()
        if not normalized:
            _add_diag(
                diagnostics,
                "error",
                "onebot_path_empty",
                "OneBot reverse WebSocket path must not be empty.",
                path=str(path),
            )
            continue
        if not normalized.startswith("/"):
            _add_diag(
                diagnostics,
                "error",
                "onebot_path_invalid",
                "OneBot reverse WebSocket path must start with '/'.",
                path=normalized,
            )
        if normalized in seen:
            duplicates.add(normalized)
        seen.add(normalized)
    for path in sorted(duplicates):
        _add_diag(
            diagnostics,
            "error",
            "onebot_path_duplicate",
            "OneBot reverse WebSocket path is configured more than once.",
            path=path,
        )


def _validate_llm_decision_provider(diagnostics: list[dict[str, Any]], config: dict[str, Any]) -> None:
    url = str(config.get("llm_decision_url", "") or "").strip()
    api_base = str(config.get("llm_api_base", "") or "").strip()
    if not url and not api_base:
        return
    for error in validate_decision_provider_config(config):
        _add_diag(
            diagnostics,
            "error",
            "llm_decision_provider_invalid",
            error,
            url=url or api_base,
        )
    if not any(item.get("code") == "llm_decision_provider_invalid" for item in diagnostics):
        _add_diag(
            diagnostics,
            "info",
            "llm_decision_provider_configured",
            "LLM decision provider is configured.",
            url=url or api_base,
            provider_type=str(config.get("llm_provider_type", "") or ""),
            model=str(config.get("llm_model", "") or ""),
        )


def _validate_production_store(diagnostics: list[dict[str, Any]], name: str, path: Path | None) -> None:
    if path is None:
        _add_diag(
            diagnostics,
            "error",
            f"production_{name}_store_required",
            "Production startup requires persistent store paths.",
            store=name,
        )
        return
    if path.exists() and path.is_dir():
        return
    if not path.exists():
        _add_diag(
            diagnostics,
            "error",
            f"production_{name}_store_missing",
            "Production startup requires persistent store files to exist.",
            store=name,
            path=str(path),
        )
        return
    if not os.access(path, os.W_OK):
        _add_diag(
            diagnostics,
            "warning",
            f"production_{name}_store_not_writable",
            "The persistent store file may not be writable.",
            store=name,
            path=str(path),
        )


def _validate_store_path(diagnostics: list[dict[str, Any]], *, code: str, path: Path | None) -> None:
    if path is None:
        return
    if path.exists() and path.is_dir():
        _add_diag(diagnostics, "error", f"{code}_is_directory", "Configured store path points to a directory.", path=str(path))
        return

    parent = path.parent
    nearest = parent
    while not nearest.exists() and nearest != nearest.parent:
        nearest = nearest.parent
    if not nearest.exists() or not nearest.is_dir():
        _add_diag(
            diagnostics,
            "error",
            f"{code}_parent_missing",
            "No writable parent directory could be found for the configured store path.",
            path=str(path),
        )
        return
    if not os.access(nearest, os.W_OK):
        _add_diag(
            diagnostics,
            "warning",
            f"{code}_parent_not_writable",
            "The nearest existing parent directory may not be writable.",
            path=str(path),
            parent=str(nearest),
        )


def _validate_scanner_root(diagnostics: list[dict[str, Any]], config: Any) -> None:
    root = Path(config.root_path)
    if root.exists() and not root.is_dir():
        _add_diag(
            diagnostics,
            "error",
            "scanner_root_not_directory",
            "Scanner root path exists but is not a directory.",
            framework=config.framework,
            root_path=str(root),
        )
        return
    if root.exists():
        return
    level = "error" if config.enabled else "warning"
    _add_diag(
        diagnostics,
        level,
        "scanner_root_missing",
        "Configured scanner root path does not exist.",
        framework=config.framework,
        root_path=str(root),
        enabled=config.enabled,
    )


def _validate_delivery_policy(diagnostics: list[dict[str, Any]], delivery_policy: Any) -> None:
    if delivery_policy.default_mode not in VALID_DELIVERY_MODES:
        _add_diag(
            diagnostics,
            "error",
            "delivery_default_mode_invalid",
            "Delivery policy default_mode must be a concrete delivery mode.",
            default_mode=delivery_policy.default_mode,
        )
    for key, mode in delivery_policy.overrides.items():
        if not is_valid_delivery_override_key(str(key)):
            _add_diag(
                diagnostics,
                "error",
                "delivery_override_key_invalid",
                "Delivery policy override key is not supported.",
                override=key,
                allowed_formats=list(DELIVERY_OVERRIDE_KEY_FORMATS),
            )
        if mode not in VALID_DELIVERY_MODES:
            _add_diag(
                diagnostics,
                "error",
                "delivery_override_invalid",
                "Delivery policy override must be a concrete delivery mode.",
                override=key,
                delivery_mode=mode,
            )


def _validate_permission_policy(diagnostics: list[dict[str, Any]], permission_policy: Any) -> None:
    for field in (
        "owners",
        "user_whitelist",
        "user_blacklist",
        "group_whitelist",
        "group_blacklist",
    ):
        values = getattr(permission_policy, field, set())
        if values is None:
            continue
        if isinstance(values, str):
            iterable = [values]
        elif isinstance(values, dict):
            _add_diag(
                diagnostics,
                "error",
                "permission_policy_id_set_invalid",
                "Permission policy ID fields must be strings or collections of strings.",
                field=field,
                value_type=type(values).__name__,
            )
            continue
        else:
            try:
                iterable = list(values)
            except TypeError:
                _add_diag(
                    diagnostics,
                    "error",
                    "permission_policy_id_set_invalid",
                    "Permission policy ID fields must be strings or collections of strings.",
                    field=field,
                    value_type=type(values).__name__,
                )
                continue
        for value in iterable:
            if not isinstance(value, str):
                _add_diag(
                    diagnostics,
                    "error",
                    "permission_policy_id_invalid",
                    "Permission policy IDs must be strings.",
                    field=field,
                    value_type=type(value).__name__,
                )
                continue
            if not value.strip():
                _add_diag(
                    diagnostics,
                    "error",
                    "permission_policy_id_empty",
                    "Permission policy IDs must not be empty.",
                    field=field,
                )


def _validate_capability_card(diagnostics: list[dict[str, Any]], card: Any) -> None:
    if card.delivery_mode not in VALID_CAPABILITY_DELIVERY_MODES:
        _add_diag(
            diagnostics,
            "error",
            "capability_delivery_mode_invalid",
            "Capability delivery mode is not supported.",
            capability_id=card.capability_id,
            delivery_mode=card.delivery_mode,
        )
    if card.confirmation_policy not in VALID_CONFIRMATION_POLICIES:
        _add_diag(
            diagnostics,
            "error",
            "capability_confirmation_policy_invalid",
            "Capability confirmation policy is not supported.",
            capability_id=card.capability_id,
            confirmation_policy=card.confirmation_policy,
        )
    if card.risk_level not in VALID_RISK_LEVELS:
        _add_diag(
            diagnostics,
            "error",
            "capability_risk_level_invalid",
            "Capability risk level is not supported.",
            capability_id=card.capability_id,
            risk_level=card.risk_level,
        )
    try:
        validate_capability_permissions(card.permissions)
    except ValueError as exc:
        _add_diag(
            diagnostics,
            "error",
            "capability_permissions_invalid",
            str(exc),
            capability_id=card.capability_id,
        )


def _add_diag(
    diagnostics: list[dict[str, Any]],
    level: str,
    code: str,
    message: str,
    **data: Any,
) -> None:
    item: dict[str, Any] = {"level": level, "code": code, "message": message}
    if data:
        item["data"] = data
    diagnostics.append(item)


def _redact_value(value: Any, key: str = "", *, extra_sensitive_keys: frozenset[str] | None = None) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for item_key, item_value in value.items():
            key_text = str(item_key)
            if _is_sensitive_key(key_text, extra_sensitive_keys=extra_sensitive_keys):
                redacted[key_text] = "<redacted>"
            else:
                redacted[key_text] = _redact_value(
                    item_value,
                    key_text,
                    extra_sensitive_keys=extra_sensitive_keys,
                )
        return redacted
    if isinstance(value, list):
        return [_redact_value(item, key, extra_sensitive_keys=extra_sensitive_keys) for item in value]
    if isinstance(value, tuple):
        return [_redact_value(item, key, extra_sensitive_keys=extra_sensitive_keys) for item in value]
    if isinstance(value, str):
        if _is_sensitive_key(key, extra_sensitive_keys=extra_sensitive_keys):
            return "<redacted>"
        return _redact_url(value)
    return value


def _is_sensitive_key(key: str, *, extra_sensitive_keys: frozenset[str] | None = None) -> bool:
    lowered = key.casefold()
    if extra_sensitive_keys is not None and lowered in extra_sensitive_keys:
        return True
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


def _redact_url(value: str) -> str:
    try:
        parts = urlsplit(value)
    except ValueError:
        return value
    if not parts.scheme or not parts.netloc:
        return value
    netloc = parts.netloc
    if "@" in netloc:
        host = netloc.rsplit("@", 1)[1]
        netloc = f"<redacted>@{host}"
    query = "<redacted>" if parts.query else ""
    fragment = "<redacted>" if parts.fragment else ""
    return urlunsplit((parts.scheme, netloc, parts.path, query, fragment))
