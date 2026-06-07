from __future__ import annotations

import unittest
from typing import Any

import superbot.control.smoke as control_smoke


class ControlSmokeCleanScanTests(unittest.TestCase):
    def test_require_clean_scan_fails_when_scan_all_omits_enabled_scanner(self) -> None:
        payload, calls = self._run_smoke(
            scanners=[
                {"framework": "yunzai", "root_path": "yunzai-root", "enabled": True, "metadata": {}},
                {"framework": "nonebot", "root_path": "nonebot-root", "enabled": True, "metadata": {}},
                {"framework": "kivibot", "root_path": "kivibot-root", "enabled": False, "metadata": {}},
            ],
            scans=[
                {"framework": "yunzai", "scanned_plugins": 1, "learned_capabilities": 1, "error": ""},
            ],
        )

        self.assertFalse(payload["ok"])
        self.assertIn(("POST", "/api/scanners/scan-all"), calls)
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["scanner_scan_all"]["ok"])
        self.assertTrue(checks["scanner_scan_all_clean"]["ok"])
        self.assertFalse(checks["scanner_scan_all_covers_enabled"]["ok"])
        self.assertEqual(checks["scanner_scan_all_covers_enabled"]["data"]["missing_enabled"], ["nonebot"])
        self.assertEqual(checks["scanner_scan_all_covers_enabled"]["data"]["enabled"], ["nonebot", "yunzai"])
        self.assertEqual(checks["scanner_scan_all_covers_enabled"]["data"]["scanned"], ["yunzai"])

    def test_require_clean_scan_allows_disabled_scanner_to_be_absent(self) -> None:
        payload, _calls = self._run_smoke(
            scanners=[
                {"framework": "yunzai", "root_path": "yunzai-root", "enabled": True, "metadata": {}},
                {"framework": "nonebot", "root_path": "nonebot-root", "enabled": False, "metadata": {}},
            ],
            scans=[
                {"framework": "yunzai", "scanned_plugins": 1, "learned_capabilities": 1, "error": ""},
            ],
        )

        self.assertTrue(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["scanner_scan_all_covers_enabled"]["ok"])
        self.assertEqual(checks["scanner_scan_all_covers_enabled"]["data"]["missing_enabled"], [])

    def _run_smoke(
        self,
        *,
        scanners: list[dict[str, Any]],
        scans: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        calls: list[tuple[str, str]] = []

        def fake_control_get(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
            calls.append(("GET", path))
            if path == "/health":
                return {"ok": True, "status": 200, "body": {"ok": True}}
            if path == "/api/status":
                return {
                    "ok": True,
                    "status": 200,
                    "body": {
                        "ok": True,
                        "control": {"api_token_required": False, "host": "127.0.0.1"},
                        "app": {"task_orchestrator_enabled": False},
                        "stores": {},
                    },
                }
            if path == "/api/scanners":
                return {"ok": True, "status": 200, "body": {"scanners": scanners}}
            if path == "/api/connections":
                return {"ok": True, "status": 200, "body": {"connections": []}}
            if path == "/api/capabilities":
                return {"ok": True, "status": 200, "body": {"capabilities": []}}
            raise AssertionError(f"unexpected smoke GET: {path}")

        def fake_control_post(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
            calls.append(("POST", path))
            if path == "/api/scanners/scan-all":
                return {"ok": True, "status": 200, "body": {"scans": scans}}
            raise AssertionError(f"unexpected smoke POST: {path}")

        original_control_get = control_smoke._control_get
        original_control_post = control_smoke._control_post
        control_smoke._control_get = fake_control_get
        control_smoke._control_post = fake_control_post
        try:
            args = control_smoke.build_parser().parse_args(
                ["--control-url", "http://control.test", "--require-clean-scan"]
            )
            payload = control_smoke.run(args)
        finally:
            control_smoke._control_get = original_control_get
            control_smoke._control_post = original_control_post
        return payload, calls


if __name__ == "__main__":
    unittest.main()
