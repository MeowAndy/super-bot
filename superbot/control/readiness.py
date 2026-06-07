"""Run the local super-bot readiness gate."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import error, request


DEFAULT_OUTPUT_ROOT = ".superbot/readiness"
READINESS_API_TOKEN = "readiness-api-token"
ONEBOT_WS_TESTS = (
    "tests.test_core.CoreTests.test_onebot_reverse_ws_real_websockets_server_roundtrip_when_available",
    "tests.test_core.CoreTests.test_control_smoke_onebot_ws_handshake_when_available",
    "tests.test_core.CoreTests.test_control_smoke_onebot_ws_connection_visible_when_available",
    "tests.test_core.CoreTests.test_control_smoke_onebot_ws_trace_expectation_when_available",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run super-bot local readiness checks.")
    parser.add_argument(
        "--output-dir",
        default="",
        help="Directory for readiness logs. Defaults to .superbot/readiness/<timestamp>.",
    )
    parser.add_argument("--python", default=sys.executable, help="Python executable used for module commands.")
    parser.add_argument("--timeout", type=float, default=300.0, help="Timeout in seconds for each subprocess check.")
    parser.add_argument("--skip-tests", action="store_true", help="Skip the full unittest suite.")
    parser.add_argument("--skip-compileall", action="store_true", help="Skip compileall.")
    parser.add_argument("--skip-wheel", action="store_true", help="Skip wheel build smoke.")
    parser.add_argument("--skip-entrypoints", action="store_true", help="Skip editable-install console entrypoint checks.")
    parser.add_argument("--skip-wheel-entrypoints", action="store_true", help="Skip wheel-install console entrypoint checks.")
    parser.add_argument("--skip-startup-smoke", action="store_true", help="Skip live sb run startup smoke checks.")
    parser.add_argument("--skip-lab", action="store_true", help="Skip the lab acceptance harness.")
    parser.add_argument(
        "--with-onebot-ws-extra",
        action="store_true",
        help="Create a temp venv, install .[onebot-ws], and run focused real WebSocket tests.",
    )
    parser.add_argument("--no-clean", action="store_true", help="Do not remove repo __pycache__/build artifacts after checks.")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    payload = run(args)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not payload["ok"]:
        raise SystemExit(2)


def run(args: argparse.Namespace) -> dict[str, Any]:
    output_dir = _output_dir(args)
    output_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = output_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, Any]] = []
    python = str(args.python)
    timeout = float(args.timeout)

    if not args.skip_tests:
        checks.append(_run_check("unit_tests", [python, "-m", "unittest", "discover", "-s", "tests"], logs_dir, timeout))
    else:
        checks.append(_skipped_check("unit_tests", "skipped by --skip-tests"))

    if not args.skip_compileall:
        checks.append(_run_check("compileall", [python, "-m", "compileall", "-q", "superbot", "tests", "tools"], logs_dir, timeout))
    else:
        checks.append(_skipped_check("compileall", "skipped by --skip-compileall"))

    if not args.skip_wheel:
        wheel_dir = output_dir / "wheel"
        checks.append(_run_check("wheel", [python, "-m", "pip", "wheel", ".", "--wheel-dir", str(wheel_dir)], logs_dir, timeout))
    else:
        checks.append(_skipped_check("wheel", "skipped by --skip-wheel"))

    if not args.skip_entrypoints:
        checks.extend(_run_entrypoint_checks(python, output_dir, logs_dir, timeout, startup_smoke=not args.skip_startup_smoke))
    else:
        checks.append(_skipped_check("entrypoints", "skipped by --skip-entrypoints"))

    if args.skip_wheel or args.skip_entrypoints or args.skip_wheel_entrypoints:
        reasons = []
        if args.skip_wheel:
            reasons.append("--skip-wheel")
        if args.skip_entrypoints:
            reasons.append("--skip-entrypoints")
        if args.skip_wheel_entrypoints:
            reasons.append("--skip-wheel-entrypoints")
        checks.append(_skipped_check("wheel_entrypoints", "skipped by " + ", ".join(reasons)))
    else:
        checks.extend(
            _run_wheel_entrypoint_checks(
                python,
                output_dir,
                logs_dir,
                timeout,
                startup_smoke=not args.skip_startup_smoke,
            )
        )

    if not args.skip_lab:
        checks.append(
            _run_check(
                "lab_acceptance",
                [
                    python,
                    "-m",
                    "superbot.control.lab_acceptance",
                    "--output-dir",
                    str(output_dir / "lab-acceptance"),
                    "--reset-output-dir",
                ],
                logs_dir,
                timeout,
            )
        )
    else:
        checks.append(_skipped_check("lab_acceptance", "skipped by --skip-lab"))

    checks.append(_run_onebot_ws_extra_check(args, output_dir, logs_dir, timeout))

    cleanup: dict[str, Any] | None = None
    if not args.no_clean:
        cleanup = cleanup_repo_artifacts()
    failed = sum(1 for check in checks if not check["ok"])
    skipped = sum(1 for check in checks if check.get("skipped"))
    payload = {
        "ok": failed == 0,
        "output_dir": str(output_dir),
        "summary": {
            "passed": len(checks) - failed - skipped,
            "failed": failed,
            "skipped": skipped,
            "total": len(checks),
        },
        "checks": checks,
    }
    if cleanup is not None:
        payload["cleanup"] = cleanup
    _write_json(output_dir / "readiness.json", payload)
    return payload


def cleanup_repo_artifacts() -> dict[str, Any]:
    root = Path.cwd().resolve()
    targets: list[Path] = []
    targets.extend(Path(path) for path in root.rglob("__pycache__") if path.is_dir())
    for name in ("build", "dist", "super_bot.egg-info"):
        path = root / name
        if path.exists():
            targets.append(path)
    removed: list[str] = []
    for target in sorted({path.resolve() for path in targets}, key=str, reverse=True):
        if not _path_inside(target, root):
            raise ValueError(f"refusing to remove outside workspace: {target}")
        shutil.rmtree(target)
        removed.append(str(target))
    return {"removed": removed, "count": len(removed)}


def _run_entrypoint_checks(
    python: str,
    output_dir: Path,
    logs_dir: Path,
    timeout: float,
    *,
    startup_smoke: bool,
) -> list[dict[str, Any]]:
    checks = []
    venv_dir = output_dir / "entrypoint-venv"
    checks.append(_run_check("entrypoints_create_venv", [python, "-m", "venv", str(venv_dir)], logs_dir, timeout))
    venv_python = _venv_python(venv_dir)
    checks.append(_run_check("entrypoints_install_editable", [str(venv_python), "-m", "pip", "install", "-q", "-e", "."], logs_dir, timeout))
    for name, command in (
        ("entrypoint_sb_help", [_script(venv_dir, "sb"), "--help"]),
        ("entrypoint_sb_run_help", [_script(venv_dir, "sb"), "run", "--help"]),
        (
            "entrypoint_sb_run_validate",
            [_script(venv_dir, "sb"), "run", "--api-token", READINESS_API_TOKEN, "--validate-config"],
        ),
        ("entrypoint_python_m_superbot_help", [venv_python, "-m", "superbot", "--help"]),
        ("entrypoint_acceptance_help", [_script(venv_dir, "superbot-acceptance"), "--help"]),
        ("entrypoint_capture_evidence_help", [_script(venv_dir, "superbot-capture-evidence"), "--help"]),
        ("entrypoint_control_help", [_script(venv_dir, "superbot-control"), "--help"]),
        ("entrypoint_evidence_help", [_script(venv_dir, "superbot-evidence"), "--help"]),
        ("entrypoint_lab_acceptance_help", [_script(venv_dir, "superbot-lab-acceptance"), "--help"]),
        ("entrypoint_readiness_help", [_script(venv_dir, "superbot-readiness"), "--help"]),
        ("entrypoint_smoke_help", [_script(venv_dir, "superbot-smoke"), "--help"]),
    ):
        checks.append(_run_check(name, [str(part) for part in command], logs_dir, timeout))
    if startup_smoke:
        checks.append(
            _run_startup_smoke_check(
                "entrypoint_sb_run_startup_smoke",
                [_script(venv_dir, "sb"), "run"],
                logs_dir,
                timeout,
            )
        )
    else:
        checks.append(_skipped_check("entrypoint_sb_run_startup_smoke", "skipped by --skip-startup-smoke"))
    return checks


def _run_wheel_entrypoint_checks(
    python: str,
    output_dir: Path,
    logs_dir: Path,
    timeout: float,
    *,
    startup_smoke: bool,
) -> list[dict[str, Any]]:
    checks = []
    wheel_path = _built_wheel_path(output_dir / "wheel")
    if wheel_path is None:
        return [_failed_check("wheel_entrypoints_find_wheel", "built wheel file was not found")]
    venv_dir = output_dir / "wheel-entrypoint-venv"
    checks.append(_run_check("wheel_entrypoints_create_venv", [python, "-m", "venv", str(venv_dir)], logs_dir, timeout))
    if not checks[-1]["ok"]:
        return checks
    venv_python = _venv_python(venv_dir)
    checks.append(
        _run_check(
            "wheel_entrypoints_install",
            [str(venv_python), "-m", "pip", "install", "-q", str(wheel_path)],
            logs_dir,
            timeout,
        )
    )
    if not checks[-1]["ok"]:
        return checks
    for name, command in (
        ("wheel_entrypoint_sb_help", [_script(venv_dir, "sb"), "--help"]),
        ("wheel_entrypoint_sb_run_help", [_script(venv_dir, "sb"), "run", "--help"]),
        (
            "wheel_entrypoint_sb_run_validate",
            [_script(venv_dir, "sb"), "run", "--api-token", READINESS_API_TOKEN, "--validate-config"],
        ),
        ("wheel_entrypoint_python_m_superbot_help", [venv_python, "-m", "superbot", "--help"]),
        ("wheel_entrypoint_acceptance_help", [_script(venv_dir, "superbot-acceptance"), "--help"]),
        ("wheel_entrypoint_capture_evidence_help", [_script(venv_dir, "superbot-capture-evidence"), "--help"]),
        ("wheel_entrypoint_readiness_help", [_script(venv_dir, "superbot-readiness"), "--help"]),
        ("wheel_entrypoint_smoke_help", [_script(venv_dir, "superbot-smoke"), "--help"]),
    ):
        checks.append(_run_check(name, [str(part) for part in command], logs_dir, timeout))
    if startup_smoke:
        checks.append(
            _run_startup_smoke_check(
                "wheel_entrypoint_sb_run_startup_smoke",
                [_script(venv_dir, "sb"), "run"],
                logs_dir,
                timeout,
            )
        )
    else:
        checks.append(_skipped_check("wheel_entrypoint_sb_run_startup_smoke", "skipped by --skip-startup-smoke"))
    return checks


def _built_wheel_path(wheel_dir: Path) -> Path | None:
    wheels = sorted(wheel_dir.glob("*.whl"), key=lambda path: path.stat().st_mtime, reverse=True)
    return wheels[0] if wheels else None


def _run_onebot_ws_extra_check(
    args: argparse.Namespace,
    output_dir: Path,
    logs_dir: Path,
    timeout: float,
) -> dict[str, Any]:
    python = str(args.python)
    if args.with_onebot_ws_extra:
        venv_dir = output_dir / "onebot-ws-venv"
        create = _run_check("onebot_ws_extra_create_venv", [python, "-m", "venv", str(venv_dir)], logs_dir, timeout)
        if not create["ok"]:
            return create
        venv_python = _venv_python(venv_dir)
        install = _run_check(
            "onebot_ws_extra_install",
            [str(venv_python), "-m", "pip", "install", "-q", "-e", ".[onebot-ws]"],
            logs_dir,
            timeout,
        )
        if not install["ok"]:
            return install
        return _run_check(
            "onebot_ws_extra_tests",
            [str(venv_python), "-m", "unittest", *ONEBOT_WS_TESTS, "-v"],
            logs_dir,
            timeout,
        )
    if importlib.util.find_spec("websockets") is None:
        return _skipped_check("onebot_ws_extra_tests", "websockets is not installed; pass --with-onebot-ws-extra to verify it")
    return _run_check("onebot_ws_extra_tests", [python, "-m", "unittest", *ONEBOT_WS_TESTS, "-v"], logs_dir, timeout)


def _run_startup_smoke_check(name: str, command_prefix: list[Any], logs_dir: Path, timeout: float) -> dict[str, Any]:
    port = _free_loopback_port()
    command = [
        *[str(part) for part in command_prefix],
        "--api-token",
        READINESS_API_TOKEN,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--enable-task-orchestrator",
    ]
    stdout_path = logs_dir / f"{_safe_name(name)}.stdout.txt"
    stderr_path = logs_dir / f"{_safe_name(name)}.stderr.txt"
    deadline = time.monotonic() + min(max(float(timeout), 1.0), 30.0)
    proc: subprocess.Popen[str] | None = None
    health: Any = None
    status: Any = None
    try:
        with stdout_path.open("w", encoding="utf-8") as stdout, stderr_path.open("w", encoding="utf-8") as stderr:
            proc = subprocess.Popen(command, stdout=stdout, stderr=stderr, text=True)
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                health = _read_json_url(f"http://127.0.0.1:{port}/health", timeout=2.0)
                if isinstance(health, dict) and health.get("ok") is True:
                    status = _read_json_url(
                        f"http://127.0.0.1:{port}/api/status",
                        timeout=2.0,
                        token=READINESS_API_TOKEN,
                    )
                    if (
                        isinstance(status, dict)
                        and status.get("ok") is True
                        and isinstance(status.get("app"), dict)
                        and status["app"].get("started") is True
                    ):
                        return {
                            "name": name,
                            "ok": True,
                            "command": _quote_cmd(command),
                            "returncode": proc.poll(),
                            "stdout": str(stdout_path),
                            "stderr": str(stderr_path),
                            "port": port,
                        }
                time.sleep(0.25)
        return {
            "name": name,
            "ok": False,
            "command": _quote_cmd(command),
            "returncode": proc.poll() if proc else None,
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "port": port,
            "message": "sb run did not become healthy before timeout or process exit",
            "expected": "health ok, status ok, and app.started true",
            "health": health,
            "status": status,
        }
    except OSError as exc:
        return {
            "name": name,
            "ok": False,
            "command": _quote_cmd(command),
            "returncode": None,
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "message": str(exc),
            "exception": type(exc).__name__,
        }
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def _run_check(name: str, command: list[str], logs_dir: Path, timeout: float) -> dict[str, Any]:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "name": name,
            "ok": False,
            "command": _quote_cmd(command),
            "returncode": None,
            "message": str(exc),
            "exception": type(exc).__name__,
        }
    stdout_path = logs_dir / f"{_safe_name(name)}.stdout.txt"
    stderr_path = logs_dir / f"{_safe_name(name)}.stderr.txt"
    stdout_path.write_text(completed.stdout, encoding="utf-8")
    stderr_path.write_text(completed.stderr, encoding="utf-8")
    return {
        "name": name,
        "ok": completed.returncode == 0,
        "command": _quote_cmd(command),
        "returncode": completed.returncode,
        "stdout": str(stdout_path),
        "stderr": str(stderr_path),
    }


def _failed_check(name: str, message: str, **data: Any) -> dict[str, Any]:
    check: dict[str, Any] = {"name": name, "ok": False, "message": message}
    if data:
        check["data"] = data
    return check


def _skipped_check(name: str, message: str) -> dict[str, Any]:
    return {"name": name, "ok": True, "skipped": True, "message": message}


def _output_dir(args: argparse.Namespace) -> Path:
    value = str(args.output_dir or "").strip()
    if value:
        return Path(value)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Path(DEFAULT_OUTPUT_ROOT) / stamp


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _script(venv_dir: Path, name: str) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    directory = "Scripts" if os.name == "nt" else "bin"
    return venv_dir / directory / f"{name}{suffix}"


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _read_json_url(url: str, *, timeout: float, token: str = "") -> Any:
    headers = {"X-SuperBot-Token": token} if token else {}
    req = request.Request(url, headers=headers)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except (OSError, error.URLError):
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


def _safe_name(name: str) -> str:
    return "".join(char if char.isalnum() or char in {"-", "_"} else "_" for char in name)


def _quote_cmd(command: list[str]) -> str:
    return " ".join(_quote_part(part) for part in command)


def _quote_part(part: str) -> str:
    text = str(part)
    if not text:
        return '""'
    if any(char.isspace() for char in text) or any(char in text for char in '"&|<>'):
        return '"' + text.replace('"', '\\"') + '"'
    return text


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _path_inside(child: Path, parent: Path) -> bool:
    try:
        return os.path.commonpath([str(child), str(parent)]) == str(parent)
    except ValueError:
        return False


if __name__ == "__main__":  # pragma: no cover
    main()
