"""Run the local control server."""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..adapters.onebot.v11 import (
    DEFAULT_ONEBOT_V11_WS_PATH,
    DEFAULT_ONEBOT_V11_WS_PORT,
    OneBotV11Adapter,
    OneBotV11ReverseWSServer,
)
from ..capabilities import CapabilityIndex, validate_capability_permissions
from ..core import SuperBot
from ..delivery.policy import DELIVERY_OVERRIDE_KEY_FORMATS, is_valid_delivery_override_key
from ..llm import validate_decision_provider_config
from ..plugins import load_plugins_from_package
from ..scanners import ScannerRegistry
from ..utils.files import atomic_write_text
from .server import (
    VALID_CAPABILITY_DELIVERY_MODES,
    VALID_CONFIRMATION_POLICIES,
    VALID_DELIVERY_MODES,
    VALID_RISK_LEVELS,
    ControlServer,
    load_llm_provider_file,
    load_policy_file,
    load_scanner_file,
    save_policy_file,
)
from . import diagnostics as runtime_diagnostics


@dataclass(slots=True)
class ControlRuntime:
    app: SuperBot
    control_server: ControlServer
    onebot_ws_server: OneBotV11ReverseWSServer | None = None


def build_parser(prog: str | None = "superbot-control") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description="Run the local super-bot control server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8612)
    parser.add_argument(
        "--capabilities",
        default="",
        help="Path to a JSON capability index. The server loads it on startup and saves capability changes back to it.",
    )
    parser.add_argument(
        "--policies",
        default="",
        help="Path to a JSON policy file. The server loads it on startup and saves policy changes back to it.",
    )
    parser.add_argument(
        "--scanners",
        default="",
        help="Path to a JSON scanner config file. The server loads it on startup and saves scanner changes back to it.",
    )
    parser.add_argument(
        "--llm-provider",
        default="",
        help="Path to a JSON LLM provider config file. Saves Web console provider edits back to it.",
    )
    parser.add_argument(
        "--api-token",
        default="",
        help="Optional token required for control API requests via Bearer or X-SuperBot-Token.",
    )
    parser.add_argument(
        "--onebot-ws",
        action="store_true",
        help="Also run the optional OneBot v11 reverse WebSocket transport.",
    )
    parser.add_argument(
        "--onebot-host",
        default="",
        help="Host for the OneBot reverse WebSocket server. Defaults to --host.",
    )
    parser.add_argument(
        "--onebot-port",
        type=int,
        default=DEFAULT_ONEBOT_V11_WS_PORT,
        help=f"Port for OneBot reverse WebSocket connections. Defaults to {DEFAULT_ONEBOT_V11_WS_PORT}.",
    )
    parser.add_argument(
        "--onebot-path",
        action="append",
        default=[],
        help="Allowed OneBot WebSocket path. May be passed more than once.",
    )
    parser.add_argument(
        "--onebot-token",
        default="",
        help="Optional token required for OneBot reverse WebSocket clients.",
    )
    parser.add_argument(
        "--llm-decision-url",
        default="",
        help="Optional HTTP JSON endpoint used for LLM-backed capability decisions. Defaults to SUPERBOT_LLM_DECISION_URL.",
    )
    parser.add_argument(
        "--llm-decision-token",
        default="",
        help="Optional bearer token for the LLM decision endpoint. Defaults to SUPERBOT_LLM_DECISION_TOKEN.",
    )
    parser.add_argument(
        "--llm-provider-name",
        default="",
        help="Display name for an OpenAI-compatible LLM provider. Defaults to SUPERBOT_LLM_PROVIDER_NAME.",
    )
    parser.add_argument(
        "--llm-api-base",
        default="",
        help="OpenAI-compatible API base URL, for example https://api.example.com/v1. Defaults to SUPERBOT_LLM_API_BASE.",
    )
    parser.add_argument(
        "--llm-api-key",
        default="",
        help="OpenAI-compatible API key. Defaults to SUPERBOT_LLM_API_KEY.",
    )
    parser.add_argument(
        "--llm-model",
        default="",
        help="OpenAI-compatible model name. Defaults to SUPERBOT_LLM_MODEL.",
    )
    parser.add_argument(
        "--llm-json-mode",
        action="store_true",
        help=(
            "Ask OpenAI-compatible providers for a JSON object response_format. "
            "Can also be enabled with SUPERBOT_LLM_JSON_MODE=true."
        ),
    )
    parser.add_argument(
        "--llm-decision-timeout",
        type=float,
        default=10.0,
        help="Network timeout in seconds for the LLM decision endpoint.",
    )
    parser.add_argument(
        "--scan-once",
        action="store_true",
        help="Scan all configured scanners, persist capabilities, print JSON, and exit without starting servers.",
    )
    parser.add_argument(
        "--scan-on-start",
        action="store_true",
        help="Scan all configured scanners and persist capabilities before starting servers.",
    )
    parser.add_argument(
        "--allow-scan-errors-on-start",
        action="store_true",
        help="Continue starting servers after --scan-on-start reports scanner errors.",
    )
    parser.add_argument(
        "--validate-config",
        action="store_true",
        help="Validate runtime configuration, print JSON diagnostics, and exit without starting servers.",
    )
    parser.add_argument(
        "--strict-validate-config",
        action="store_true",
        help="With --validate-config, fail when warning diagnostics are present.",
    )
    parser.add_argument(
        "--require-production-config",
        action="store_true",
        help="Fail validation or startup unless the runtime satisfies production deployment posture.",
    )
    parser.add_argument(
        "--init-config",
        default="",
        help="Create default capabilities, policies, and scanners JSON files in a directory, then exit.",
    )
    parser.add_argument(
        "--enable-task-orchestrator",
        action="store_true",
        help="Register the natural-language task orchestrator in the app message pipeline.",
    )
    parser.add_argument(
        "--plugins",
        action="append",
        default=[],
        help="Import all modules from a plugin package before creating the app. May be passed more than once.",
    )
    return parser


def create_runtime(args: argparse.Namespace) -> ControlRuntime:
    onebot_host = args.onebot_host or args.host
    api_token = _token_arg_or_env(args.api_token, "SUPERBOT_API_TOKEN")
    onebot_token = _token_arg_or_env(args.onebot_token, "SUPERBOT_ONEBOT_TOKEN")
    llm_decision_url = _arg_or_env(args.llm_decision_url, "SUPERBOT_LLM_DECISION_URL")
    llm_decision_token = _token_arg_or_env(args.llm_decision_token, "SUPERBOT_LLM_DECISION_TOKEN")
    llm_provider_path = _arg_or_env(args.llm_provider, "SUPERBOT_LLM_PROVIDER_FILE")
    llm_provider_name = _arg_or_env(args.llm_provider_name, "SUPERBOT_LLM_PROVIDER_NAME")
    llm_api_base = _arg_or_env(args.llm_api_base, "SUPERBOT_LLM_API_BASE")
    llm_api_key = _token_arg_or_env(args.llm_api_key, "SUPERBOT_LLM_API_KEY")
    llm_model = _arg_or_env(args.llm_model, "SUPERBOT_LLM_MODEL")
    llm_json_mode = _bool_arg_or_env(bool(getattr(args, "llm_json_mode", False)), "SUPERBOT_LLM_JSON_MODE")
    if args.onebot_ws and onebot_host == args.host and args.onebot_port == args.port:
        raise ValueError("OneBot reverse WebSocket and HTTP control server must use different ports")

    index = CapabilityIndex.load(args.capabilities) if args.capabilities else CapabilityIndex()
    config = {}
    if args.capabilities:
        config["capability_store_path"] = args.capabilities
    if args.policies:
        config["policy_store_path"] = args.policies
    if args.scanners:
        config["scanner_store_path"] = args.scanners
    if llm_provider_path:
        config["llm_provider_store_path"] = llm_provider_path
        config.update(load_llm_provider_file(llm_provider_path))
    if api_token:
        config["api_token"] = api_token
    if llm_api_base:
        config["llm_provider_type"] = "openai_compatible"
        config["llm_api_base"] = llm_api_base
    if llm_api_key:
        config["llm_provider_type"] = "openai_compatible"
        config["llm_api_key"] = llm_api_key
    if llm_model:
        config["llm_provider_type"] = "openai_compatible"
        config["llm_model"] = llm_model
    if llm_provider_name:
        config["llm_provider_type"] = "openai_compatible"
        config["llm_provider_name"] = llm_provider_name
    if llm_json_mode is not None:
        config["llm_provider_type"] = "openai_compatible"
        config["llm_json_mode"] = llm_json_mode
    if llm_api_base or llm_api_key or llm_model or llm_provider_name:
        config["llm_decision_timeout"] = args.llm_decision_timeout
    if llm_decision_url:
        config["llm_provider_type"] = "json_http"
        config["llm_decision_url"] = llm_decision_url
        config["llm_decision_timeout"] = args.llm_decision_timeout
    if llm_decision_token:
        config["llm_provider_type"] = "json_http"
        config["llm_decision_token"] = llm_decision_token
    for package in args.plugins:
        load_plugins_from_package(package)
    app = SuperBot(config=config)
    app.capability_index = index
    app.scanner_registry = ScannerRegistry(index)
    if args.policies:
        load_policy_file(args.policies, app.delivery_policy, app.permission_policy)
    if args.scanners:
        load_scanner_file(args.scanners, app.scanner_registry)

    onebot_ws_server = None
    if args.onebot_ws:
        adapter = app.register_adapter(OneBotV11Adapter())
        ws_kwargs = {"host": onebot_host, "port": args.onebot_port}
        if args.onebot_path:
            ws_kwargs["paths"] = _normalize_onebot_paths(args.onebot_path)
        if onebot_token:
            ws_kwargs["access_token"] = onebot_token
        onebot_ws_server = OneBotV11ReverseWSServer(adapter, **ws_kwargs)

    if args.enable_task_orchestrator:
        app.enable_task_orchestrator()

    control_server = app.create_control_server(host=args.host, port=args.port)
    control_server.onebot_ws_server = onebot_ws_server
    return ControlRuntime(app=app, control_server=control_server, onebot_ws_server=onebot_ws_server)


def _token_arg_or_env(value: str, env_name: str) -> str:
    token = str(value or "").strip()
    if token:
        return token
    return os.environ.get(env_name, "").strip()


def _arg_or_env(value: str, env_name: str) -> str:
    item = str(value or "").strip()
    if item:
        return item
    return os.environ.get(env_name, "").strip()


def _bool_arg_or_env(value: bool, env_name: str) -> bool | None:
    if value:
        return True
    raw = os.environ.get(env_name)
    if raw is None or not raw.strip():
        return None
    normalized = raw.strip().casefold()
    if normalized in {"true", "1", "yes", "y", "on"}:
        return True
    if normalized in {"false", "0", "no", "n", "off"}:
        return False
    raise ValueError(f"{env_name} must be a boolean")


def _normalize_onebot_paths(paths: list[str]) -> tuple[str, ...]:
    normalized: list[str] = []
    for path in paths:
        value = str(path).strip()
        if not value:
            raise ValueError("OneBot WebSocket path must not be empty")
        if not value.startswith("/"):
            raise ValueError("OneBot WebSocket path must start with '/'")
        if value not in normalized:
            normalized.append(value)
    return tuple(normalized)


def init_config(directory: str | Path) -> dict[str, Any]:
    config_dir = Path(directory)
    if config_dir.exists() and not config_dir.is_dir():
        raise ValueError("init-config target exists but is not a directory")
    config_dir.mkdir(parents=True, exist_ok=True)
    app = SuperBot()
    files = [
        _write_default_file(config_dir / "capabilities.json", "[]\n"),
        _write_policy_file(config_dir / "policies.json", app),
        _write_default_file(config_dir / "scanners.json", json.dumps({"scanners": []}, ensure_ascii=False, indent=2) + "\n"),
        _write_default_file(
            config_dir / "llm-provider.json",
            json.dumps(
                {
                    "provider": {
                        "type": "openai_compatible",
                        "name": "",
                        "api_base": "",
                        "api_key": "",
                        "model": "",
                        "timeout": 10.0,
                        "json_mode": False,
                    }
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        ),
    ]
    return {"ok": True, "directory": str(config_dir), "files": files}


def _write_default_file(path: Path, body: str) -> dict[str, str]:
    if path.exists():
        return {"path": str(path), "status": "exists"}
    atomic_write_text(path, body)
    return {"path": str(path), "status": "created"}


def _write_policy_file(path: Path, app: SuperBot) -> dict[str, str]:
    if path.exists():
        return {"path": str(path), "status": "exists"}
    save_policy_file(path, app.delivery_policy, app.permission_policy)
    return {"path": str(path), "status": "created"}


def main(argv: list[str] | None = None, *, prog: str | None = "superbot-control") -> None:
    parser = build_parser(prog=prog)
    args = parser.parse_args(argv)
    try:
        if args.init_config:
            print(json.dumps(init_config(args.init_config), ensure_ascii=False, indent=2))
            return
        runtime = create_runtime(args)
        if args.validate_config:
            payload = validation_payload(
                runtime,
                strict=args.strict_validate_config or args.require_production_config,
                production=args.require_production_config,
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            if not payload["ok"]:
                raise SystemExit(2)
            return
        if not args.scan_once:
            ensure_runtime_startable(runtime)
        if args.scan_once or args.scan_on_start:
            scan_summary = scan_configured(runtime, persist=args.scan_once)
            print(json.dumps({"scans": scan_summary}, ensure_ascii=False, indent=2))
            if args.scan_once:
                if scan_summary_has_errors(scan_summary):
                    raise SystemExit(2)
                return
            if args.scan_on_start and scan_summary_has_errors(scan_summary) and not args.allow_scan_errors_on_start:
                raise SystemExit(2)
            runtime.control_server.persist_capabilities()
        if args.require_production_config and not args.scan_once:
            ensure_production_ready(runtime)
    except (FileNotFoundError, KeyError, OSError, ValueError) as exc:
        if args.validate_config:
            print(json.dumps(validation_error_payload(exc), ensure_ascii=False, indent=2))
            raise SystemExit(2) from exc
        parser.error(str(exc))

    app_started = False
    try:
        start_runtime_app(runtime)
        app_started = True
    except (OSError, RuntimeError) as exc:
        parser.exit(1, f"{parser.prog}: error: failed to start app runtime: {exc}\n")

    try:
        runtime.control_server.start()
    except OSError as exc:
        runtime.control_server.stop()
        if app_started:
            shutdown_runtime_app(runtime)
        parser.exit(1, f"{parser.prog}: error: failed to start HTTP control server: {exc}\n")
    print(f"super-bot control listening on http://{runtime.control_server.host}:{runtime.control_server.port}")
    try:
        if runtime.onebot_ws_server is None:
            _sleep_forever()
        else:
            asyncio.run(_run_onebot_ws(runtime.onebot_ws_server))
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as exc:
        parser.exit(1, f"{parser.prog}: error: {exc}\n")
    finally:
        runtime.control_server.stop()
        if app_started:
            shutdown_runtime_app(runtime)


def _sleep_forever() -> None:
    while True:
        time.sleep(3600)


def start_runtime_app(runtime: ControlRuntime) -> None:
    asyncio.run(start_runtime_app_async(runtime))


def shutdown_runtime_app(runtime: ControlRuntime) -> None:
    asyncio.run(shutdown_runtime_app_async(runtime))


async def start_runtime_app_async(runtime: ControlRuntime) -> None:
    await runtime.app.startup()


async def shutdown_runtime_app_async(runtime: ControlRuntime) -> None:
    await runtime.app.shutdown()


async def _run_onebot_ws(server: OneBotV11ReverseWSServer) -> None:
    await server.start()
    path = DEFAULT_ONEBOT_V11_WS_PATH if DEFAULT_ONEBOT_V11_WS_PATH in server.paths else (server.paths[0] if server.paths else "")
    print(f"super-bot OneBot v11 reverse WS listening on ws://{server.host}:{server.port}{path}")
    try:
        await asyncio.Event().wait()
    finally:
        await server.stop()


def ensure_runtime_startable(runtime: ControlRuntime) -> None:
    if runtime.onebot_ws_server is not None and importlib.util.find_spec("websockets") is None:
        raise ValueError(
            "OneBot reverse WebSocket requires the optional 'websockets' dependency. "
            "Install super-bot[onebot-ws] or websockets>=12."
        )


def ensure_production_ready(runtime: ControlRuntime) -> None:
    payload = validation_payload(runtime, strict=True, production=True)
    if payload["ok"]:
        return
    codes = [
        str(item.get("code", ""))
        for item in payload["diagnostics"]
        if item.get("level") == "error" and item.get("code")
    ]
    raise ValueError(f"production config check failed: {', '.join(codes)}")


def scan_configured(runtime: ControlRuntime, *, persist: bool = True) -> list[dict[str, Any]]:
    results = runtime.app.scanner_registry.scan_all()
    if persist:
        runtime.control_server.persist_capabilities()
    return [result.to_dict() for result in results]


def scan_summary_has_errors(summary: list[dict[str, Any]]) -> bool:
    return any(bool(item.get("error")) for item in summary)


def validation_payload(runtime: ControlRuntime, *, strict: bool = False, production: bool = False) -> dict[str, Any]:
    runtime.control_server.onebot_ws_server = runtime.onebot_ws_server
    return runtime_diagnostics.validation_payload(runtime.control_server, strict=strict, production=production)


def validation_error_payload(exc: BaseException) -> dict[str, Any]:
    return runtime_diagnostics.validation_error_payload(exc)


def validate_runtime(runtime: ControlRuntime) -> list[dict[str, Any]]:
    runtime.control_server.onebot_ws_server = runtime.onebot_ws_server
    return runtime_diagnostics.validate_runtime(runtime.control_server)


def validate_production_runtime(runtime: ControlRuntime, diagnostics: list[dict[str, Any]]) -> None:
    runtime.control_server.onebot_ws_server = runtime.onebot_ws_server
    runtime_diagnostics.validate_production_runtime(runtime.control_server, diagnostics)


def _validate_port(diagnostics: list[dict[str, Any]], *, code: str, label: str, port: int) -> None:
    if not 0 <= int(port) <= 65535:
        _add_diag(diagnostics, "error", code, f"{label} port is outside the valid range 0-65535.", port=port)


def _is_loopback_host(host: str) -> bool:
    normalized = str(host or "").strip().casefold()
    return normalized in {"127.0.0.1", "localhost", "::1"}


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
    if not url:
        return
    for error in validate_decision_provider_config(config):
        _add_diag(
            diagnostics,
            "error",
            "llm_decision_provider_invalid",
            error,
            url=url,
        )
    if not any(item.get("code") == "llm_decision_provider_invalid" for item in diagnostics):
        _add_diag(
            diagnostics,
            "info",
            "llm_decision_provider_configured",
            "LLM decision provider is configured.",
            url=url,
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


if __name__ == "__main__":
    main()
