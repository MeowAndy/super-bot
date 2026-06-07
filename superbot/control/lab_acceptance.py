"""Run a local lab-only acceptance chain for super-bot.

The lab harness exercises the same control, scanner, smoke, evidence-capture,
and artifact verification tools used by production acceptance, but it uses a
temporary Yunzai fixture and an in-memory fake OneBot client. Its output is
useful for readiness automation and must not be treated as production evidence.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ..adapters.onebot.v11 import DEFAULT_ONEBOT_V11_WS_PATH, DEFAULT_ONEBOT_V11_WS_PORT
from . import evidence, external_evidence_capture, production_acceptance, smoke
from .__main__ import create_runtime, scan_configured, shutdown_runtime_app_async, start_runtime_app_async, validation_payload


DEFAULT_TRIGGER_MESSAGE = "superbot #bnn kitten"
DEFAULT_CAPABILITY_ID = "yunzai.paint.image.draw"
LAB_WARNING = (
    "lab-only evidence uses a generated fixture framework and an in-memory fake OneBot client; "
    "it is not production completion evidence"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a local lab-only super-bot acceptance chain.")
    parser.add_argument(
        "--output-dir",
        default="",
        help="Directory for lab artifacts. Defaults to .superbot/lab-acceptance/<timestamp>.",
    )
    parser.add_argument("--api-token", default="lab-api-token", help="Control API token used by the lab server.")
    parser.add_argument("--onebot-token", default="lab-onebot-token", help="Recorded lab OneBot token value.")
    parser.add_argument("--self-id", default="10000", help="Fake OneBot self_id used by the lab client.")
    parser.add_argument("--qq-group-id", default="30000", help="Fake QQ group ID used by the lab trigger.")
    parser.add_argument("--qq-user-id", default="20000", help="Fake QQ user ID used by the lab trigger.")
    parser.add_argument(
        "--trigger-message",
        default=DEFAULT_TRIGGER_MESSAGE,
        help="Fake QQ message that should trigger the learned Yunzai capability.",
    )
    parser.add_argument("--timeout", type=float, default=5.0, help="Timeout in seconds for local waits and HTTP probes.")
    parser.add_argument("--python", default=sys.executable, help="Python executable recorded in generated commands.")
    parser.add_argument(
        "--reset-output-dir",
        action="store_true",
        help="Remove an existing explicit output directory before running.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    payload = run(args)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not payload["ok"]:
        raise SystemExit(2)


def run(args: argparse.Namespace) -> dict[str, Any]:
    output_dir = _resolve_output_dir(str(args.output_dir or ""))
    _prepare_output_dir(output_dir, reset=bool(getattr(args, "reset_output_dir", False)), explicit=bool(args.output_dir))
    try:
        return asyncio.run(_run_async(args, output_dir))
    except Exception as exc:  # pragma: no cover - defensive CLI boundary
        return {
            "ok": False,
            "lab_only": True,
            "production_evidence": False,
            "warning": LAB_WARNING,
            "output_dir": str(output_dir),
            "error": str(exc),
            "exception": type(exc).__name__,
        }


async def _run_async(args: argparse.Namespace, output_dir: Path) -> dict[str, Any]:
    config_dir = output_dir / "config"
    artifact_dir = output_dir / "acceptance"
    framework_root = output_dir / "lab-frameworks" / "Yunzai"
    _create_lab_yunzai_fixture(framework_root)

    base_args = _acceptance_args(args, config_dir, artifact_dir, framework_root)
    prepare_payload = production_acceptance.prepare(base_args)
    _write_lab_json(artifact_dir / "prepare.json", prepare_payload)

    runtime = create_runtime(_runtime_args(args, config_dir))
    scan_summary = scan_configured(runtime, persist=True)
    preflight_payload = _lab_preflight_payload(runtime, scan_summary)
    _write_lab_json(artifact_dir / "preflight.json", preflight_payload)

    websocket = _LabOneBotWebSocket(
        self_id=str(args.self_id),
        group_id=str(args.qq_group_id),
        access_token=str(args.onebot_token),
        expected_actions=4,
    )
    handle_task: asyncio.Task[None] | None = None
    app_started = False
    await start_runtime_app_async(runtime)
    app_started = True
    try:
        runtime.control_server.start()
        control_url = f"http://{runtime.control_server.host}:{runtime.control_server.port}"
        if runtime.onebot_ws_server is None:
            raise RuntimeError("lab runtime did not create a OneBot reverse WS server")
        handle_task = asyncio.create_task(runtime.onebot_ws_server._handle(websocket))
        await _wait_for_connection(runtime, str(args.self_id), timeout=float(args.timeout))

        smoke_payload = smoke.run(_smoke_args(args, control_url, require_trace="scanner:scan_all_completed"))
        _write_lab_json(artifact_dir / "smoke.json", smoke_payload)

        onebot_smoke_payload = smoke.run(_smoke_args(args, control_url, require_trace="onebot:connection_registered"))
        _add_lab_check(onebot_smoke_payload, "lab_fake_onebot_connection_used", True, "lab fake OneBot client is connected")
        _write_lab_json(artifact_dir / "onebot-smoke.json", onebot_smoke_payload)

        evidence_payload = evidence.run(_evidence_args(args, control_url, framework_root))
        _write_lab_json(artifact_dir / "external-evidence.json", evidence_payload)

        before_result = external_evidence_capture.run(
            _capture_args(args, control_url, framework_root, artifact_dir / "before")
        )
        _write_lab_json(artifact_dir / "capture-before-result.json", before_result)
        _mark_lab_json(artifact_dir / "before" / "capture-summary.json")

        websocket.feed_message(str(args.trigger_message), user_id=str(args.qq_user_id), group_id=str(args.qq_group_id))
        await websocket.wait_for_actions(float(args.timeout))
        await asyncio.sleep(0.05)

        napcat_action_log = artifact_dir / "lab-napcat-actions.jsonl"
        _write_napcat_action_log(napcat_action_log, websocket.sent)

        after_result = external_evidence_capture.run(
            _capture_args(
                args,
                control_url,
                framework_root,
                artifact_dir / "after",
                baseline_traces=artifact_dir / "before" / "traces.json",
                napcat_action_log=napcat_action_log,
                run_gate=True,
            )
        )
        _write_lab_json(artifact_dir / "capture-after-result.json", after_result)
        _mark_lab_json(artifact_dir / "after" / "capture-summary.json")
        _mark_lab_json(artifact_dir / "after" / "superbot-evidence.json")

        verify_payload = production_acceptance.verify_artifacts(
            _verify_args(config_dir, artifact_dir),
        )
        _write_lab_json(artifact_dir / "verify.json", verify_payload)
    finally:
        await websocket.close()
        if handle_task is not None:
            await asyncio.wait_for(handle_task, timeout=float(args.timeout))
        runtime.control_server.stop()
        if app_started:
            await shutdown_runtime_app_async(runtime)

    artifact_paths = {
        "prepare": artifact_dir / "prepare.json",
        "preflight": artifact_dir / "preflight.json",
        "smoke": artifact_dir / "smoke.json",
        "onebot_smoke": artifact_dir / "onebot-smoke.json",
        "external_evidence": artifact_dir / "external-evidence.json",
        "capture_before": artifact_dir / "before",
        "capture_after": artifact_dir / "after",
        "capture_summary": artifact_dir / "after" / "capture-summary.json",
        "verify": artifact_dir / "verify.json",
        "napcat_action_log": napcat_action_log,
    }
    checks = [
        {"name": "preflight_ok", "ok": bool(preflight_payload.get("ok"))},
        {"name": "smoke_ok", "ok": bool(smoke_payload.get("ok"))},
        {"name": "onebot_smoke_ok", "ok": bool(onebot_smoke_payload.get("ok"))},
        {"name": "external_evidence_ok", "ok": bool(evidence_payload.get("ok"))},
        {"name": "capture_after_ok", "ok": bool(after_result.get("ok"))},
        {"name": "verify_ok", "ok": bool(verify_payload.get("ok"))},
    ]
    failed = sum(1 for check in checks if not check["ok"])
    return {
        "ok": failed == 0,
        "lab_only": True,
        "production_evidence": False,
        "warning": LAB_WARNING,
        "output_dir": str(output_dir),
        "artifact_dir": str(artifact_dir),
        "framework_root": str(framework_root),
        "trigger": {
            "message": str(args.trigger_message),
            "self_id": str(args.self_id),
            "qq_group_id": str(args.qq_group_id),
            "qq_user_id": str(args.qq_user_id),
            "expected_capability_id": DEFAULT_CAPABILITY_ID,
        },
        "summary": {"passed": len(checks) - failed, "failed": failed},
        "checks": checks,
        "artifacts": {name: str(path) for name, path in artifact_paths.items()},
        "verify": verify_payload,
    }


def _resolve_output_dir(value: str) -> Path:
    if value.strip():
        return Path(value).expanduser()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Path(".superbot") / "lab-acceptance" / stamp


def _prepare_output_dir(path: Path, *, reset: bool, explicit: bool) -> None:
    if reset and path.exists():
        resolved = path.resolve()
        cwd = Path.cwd().resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        if explicit and not (_path_inside(resolved, cwd) or _path_inside(resolved, temp_root)):
            raise ValueError(f"refusing to reset output dir outside workspace or temp: {path}")
        shutil.rmtree(resolved)
    path.mkdir(parents=True, exist_ok=True)


def _create_lab_yunzai_fixture(root: Path) -> None:
    plugin = root / "plugins" / "paint"
    plugin.mkdir(parents=True, exist_ok=True)
    (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }\n", encoding="utf-8")


def _acceptance_args(
    args: argparse.Namespace,
    config_dir: Path,
    artifact_dir: Path,
    framework_root: Path,
) -> argparse.Namespace:
    return argparse.Namespace(
        config_dir=str(config_dir),
        control_host="127.0.0.1",
        control_port=0,
        onebot_host="127.0.0.1",
        onebot_port=DEFAULT_ONEBOT_V11_WS_PORT,
        onebot_path=DEFAULT_ONEBOT_V11_WS_PATH,
        api_token=str(args.api_token),
        onebot_token=str(args.onebot_token),
        owner=[str(args.qq_user_id)],
        scanner=["yunzai"],
        scanner_root=[f"yunzai={framework_root}"],
        self_id=[str(args.self_id)],
        framework_root=[f"yunzai={framework_root}"],
        trigger_message=str(args.trigger_message),
        qq_group_id=str(args.qq_group_id),
        qq_user_id=str(args.qq_user_id),
        expect_capability_id=[DEFAULT_CAPABILITY_ID],
        napcat_action_log="",
        artifact_dir=str(artifact_dir),
        capture_summary=[],
        require_capture_summary=True,
        python=str(args.python),
        print_json=True,
    )


def _runtime_args(args: argparse.Namespace, config_dir: Path) -> argparse.Namespace:
    paths = production_acceptance.store_paths(config_dir)
    return argparse.Namespace(
        host="127.0.0.1",
        port=0,
        capabilities=str(paths["capabilities"]),
        policies=str(paths["policies"]),
        scanners=str(paths["scanners"]),
        api_token=str(args.api_token),
        onebot_ws=True,
        onebot_host="127.0.0.1",
        onebot_port=DEFAULT_ONEBOT_V11_WS_PORT,
        onebot_path=[DEFAULT_ONEBOT_V11_WS_PATH],
        onebot_token=str(args.onebot_token),
        llm_provider="",
        llm_provider_name="",
        llm_api_base="",
        llm_api_key="",
        llm_model="",
        llm_decision_url="",
        llm_decision_token="",
        llm_decision_timeout=10.0,
        scan_once=False,
        scan_on_start=False,
        allow_scan_errors_on_start=False,
        validate_config=False,
        strict_validate_config=False,
        require_production_config=False,
        init_config="",
        enable_task_orchestrator=True,
        plugins=[],
    )


def _lab_preflight_payload(runtime: Any, scan_summary: list[dict[str, Any]]) -> dict[str, Any]:
    raw_validation = validation_payload(runtime, strict=True, production=True)
    ignored_codes = {"onebot_websockets_dependency_missing"}
    diagnostics = list(raw_validation.get("diagnostics", []))
    blocking = [
        item
        for item in diagnostics
        if item.get("level") == "error" and str(item.get("code", "")) not in ignored_codes
    ]
    ignored = [
        item
        for item in diagnostics
        if item.get("level") == "error" and str(item.get("code", "")) in ignored_codes
    ]
    scan_errors = [item for item in scan_summary if str(item.get("error", ""))]
    checks = [
        {
            "name": "lab_scan_completed",
            "ok": not scan_errors and any(item.get("learned_capabilities") for item in scan_summary),
            "message": "lab scanner refresh learned at least one capability without errors",
            "data": {"scan_summary": scan_summary},
        },
        {
            "name": "production_validation_without_non_lab_errors",
            "ok": not blocking,
            "message": "production validation has no blocking diagnostics except the lab fake transport dependency",
            "data": {"blocking_diagnostics": blocking},
        },
        {
            "name": "lab_transport_declared",
            "ok": True,
            "message": "OneBot traffic is provided by an in-memory fake client for lab acceptance only",
        },
    ]
    failed = sum(1 for check in checks if not check["ok"])
    return {
        "ok": failed == 0,
        "lab_only": True,
        "production_evidence": False,
        "summary": {"passed": len(checks) - failed, "failed": failed, "errors": 0 if failed == 0 else failed},
        "checks": checks,
        "scan_summary": scan_summary,
        "ignored_lab_diagnostics": ignored,
        "raw_validation": raw_validation,
    }


def _smoke_args(args: argparse.Namespace, control_url: str, *, require_trace: str) -> argparse.Namespace:
    return argparse.Namespace(
        control_url=control_url,
        api_token=str(args.api_token),
        timeout=float(args.timeout),
        expect_self_id=[str(args.self_id)],
        expect_capability=[DEFAULT_CAPABILITY_ID],
        expect_enabled_capability=[DEFAULT_CAPABILITY_ID],
        expect_framework=["yunzai"],
        expect_enabled_framework=["yunzai"],
        expect_scanner=["yunzai"],
        expect_enabled_scanner=["yunzai"],
        expect_delivery_mode=["superbot_send"],
        expect_owner=[str(args.qq_user_id)],
        expect_trace=[require_trace],
        require_capabilities=True,
        require_enabled_capability=True,
        require_scanners=True,
        require_enabled_scanner=True,
        require_clean_scan=True,
        require_onebot_connection=True,
        require_onebot_smoke_connection=False,
        require_control_api_token=True,
        require_loopback_control_host=True,
        require_high_risk_owner_policy=True,
        require_task_orchestrator=True,
        require_app_started=True,
        require_llm_decision_provider=False,
        require_persistent_stores=True,
        require_writable_stores=True,
        onebot_ws_url="",
        onebot_token=str(args.onebot_token),
        onebot_self_id=str(args.self_id),
        llm_decision_url="",
        llm_decision_token="",
        llm_decision_smoke_message="superbot smoke provider probe",
    )


def _evidence_args(args: argparse.Namespace, control_url: str, framework_root: Path) -> argparse.Namespace:
    return argparse.Namespace(
        control_url=control_url,
        api_token=str(args.api_token),
        timeout=float(args.timeout),
        expect_onebot_self_id=[str(args.self_id)],
        expect_framework_root=[f"yunzai={framework_root}"],
        allow_smoke_self_id=False,
        allow_workspace_framework_root=True,
    )


def _capture_args(
    args: argparse.Namespace,
    control_url: str,
    framework_root: Path,
    output_dir: Path,
    *,
    baseline_traces: Path | None = None,
    napcat_action_log: Path | None = None,
    run_gate: bool = False,
) -> argparse.Namespace:
    return argparse.Namespace(
        control_url=control_url,
        api_token=str(args.api_token),
        timeout=float(args.timeout),
        expect_onebot_self_id=[str(args.self_id)],
        expect_framework_root=[f"yunzai={framework_root}"],
        trigger_message=str(args.trigger_message) if baseline_traces is not None else "",
        qq_group_id=str(args.qq_group_id) if baseline_traces is not None else "",
        qq_user_id=str(args.qq_user_id) if baseline_traces is not None else "",
        expect_capability_id=[DEFAULT_CAPABILITY_ID] if baseline_traces is not None else [],
        napcat_action_log=str(napcat_action_log or ""),
        baseline_traces=str(baseline_traces or ""),
        output_dir=str(output_dir),
        run_gate=run_gate,
        allow_workspace_framework_root=True,
        allow_smoke_self_id=False,
    )


def _verify_args(config_dir: Path, artifact_dir: Path) -> argparse.Namespace:
    return argparse.Namespace(
        config_dir=str(config_dir),
        artifact_dir=str(artifact_dir),
        capture_summary=[],
        require_capture_summary=True,
        allow_lab_artifacts=True,
    )


async def _wait_for_connection(runtime: Any, self_id: str, *, timeout: float) -> None:
    adapter = runtime.app.adapters["onebot.v11"]
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if any(str(item.get("self_id", "")) == self_id for item in adapter.connection_registry.snapshot()):
            return
        await asyncio.sleep(0.01)
    raise TimeoutError(f"lab OneBot self_id did not connect: {self_id}")


def _write_napcat_action_log(path: Path, actions: list[dict[str, Any]]) -> None:
    lines = []
    for action in actions:
        record = {
            "action": action.get("action"),
            "params": action.get("params", {}),
            "status": "ok",
            "retcode": 0,
            "echo": action.get("echo"),
        }
        lines.append(json.dumps(record, ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_lab_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = dict(payload)
    body.setdefault("lab_only", True)
    body.setdefault("production_evidence", False)
    body.setdefault("warning", LAB_WARNING)
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _mark_lab_json(path: Path) -> None:
    if not path.exists():
        return
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        _write_lab_json(path, payload)


def _add_lab_check(payload: dict[str, Any], name: str, ok: bool, message: str) -> None:
    checks = payload.setdefault("checks", [])
    if isinstance(checks, list):
        checks.append({"name": name, "ok": bool(ok), "level": "pass" if ok else "fail", "message": message})
    summary = payload.setdefault("summary", {"passed": 0, "failed": 0})
    if isinstance(summary, dict):
        key = "passed" if ok else "failed"
        summary[key] = int(summary.get(key, 0)) + 1
    payload["ok"] = not any(isinstance(check, dict) and check.get("ok") is False for check in checks)


def _path_inside(child: Path, parent: Path) -> bool:
    try:
        return os.path.commonpath([str(child), str(parent)]) == str(parent)
    except ValueError:
        return False


class _LabOneBotWebSocket:
    def __init__(self, *, self_id: str, group_id: str, access_token: str, expected_actions: int) -> None:
        headers = {"X-Self-ID": self_id}
        if access_token:
            headers["X-SuperBot-Token"] = access_token
        self.request = SimpleNamespace(path=DEFAULT_ONEBOT_V11_WS_PATH, headers=headers)
        self.remote_address = ("127.0.0.1", 0)
        self.group_id = group_id
        self.expected_actions = expected_actions
        self.sent: list[dict[str, Any]] = []
        self._incoming: asyncio.Queue[str | None] = asyncio.Queue()
        self._sent_event = asyncio.Event()

    def feed_message(self, message: str, *, user_id: str, group_id: str) -> None:
        self._incoming.put_nowait(
            json.dumps(
                {
                    "self_id": self.request.headers["X-Self-ID"],
                    "post_type": "message",
                    "message_type": "group",
                    "group_id": group_id,
                    "user_id": user_id,
                    "message_id": 42,
                    "message": message,
                    "raw_message": message,
                },
                ensure_ascii=False,
            )
        )

    def __aiter__(self) -> "_LabOneBotWebSocket":
        return self

    async def __anext__(self) -> str:
        message = await self._incoming.get()
        if message is None:
            raise StopAsyncIteration
        return message

    async def send(self, text: str) -> None:
        payload = json.loads(text)
        self.sent.append(payload)
        await self._incoming.put(
            json.dumps(
                {
                    "status": "ok",
                    "retcode": 0,
                    "data": {"message_id": f"lab-ack-{len(self.sent)}"},
                    "echo": payload.get("echo"),
                },
                ensure_ascii=False,
            )
        )
        if len(self.sent) >= self.expected_actions:
            self._sent_event.set()

    async def wait_for_actions(self, timeout: float) -> None:
        await asyncio.wait_for(self._sent_event.wait(), timeout=timeout)

    async def close(self, code: int | None = None, reason: str | None = None) -> None:
        del code, reason
        await self._incoming.put(None)


if __name__ == "__main__":  # pragma: no cover
    main()
