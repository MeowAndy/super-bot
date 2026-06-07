from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import superbot.control.evidence as control_evidence


class ControlEvidenceTests(unittest.TestCase):
    def test_external_evidence_passes_with_real_connection_and_framework_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            payload, calls = self._run_evidence(
                [
                    "--expect-onebot-self-id",
                    " 10000 ",
                    "--expect-framework-root",
                    f" yunzai={root} ",
                ],
                connections=[{"self_id": "10000", "remote_addr": "127.0.0.1:50000"}],
                scanners=[{"framework": "yunzai", "root_path": str(root), "enabled": True, "metadata": {}}],
                scans=[
                    {
                        "framework": "yunzai",
                        "scanned_plugins": 2,
                        "learned_capabilities": 1,
                        "error": "",
                        "skipped": False,
                    }
                ],
                capabilities=[{"capability_id": "yunzai.paint.image.draw", "framework": "yunzai", "enabled": True}],
                traces=[
                    {"stage": "onebot", "message": "connection_registered", "data": {"self_id": "10000"}},
                    {
                        "stage": "scanner",
                        "message": "scan_all_completed",
                        "data": {"results": [{"framework": "yunzai"}]},
                    },
                ],
            )

        self.assertTrue(payload["ok"], payload)
        self.assertIn(("POST", "/api/scanners/scan-all"), calls)
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["expect_real_self_id:10000"]["ok"])
        self.assertTrue(checks["onebot_connection_visible:10000"]["ok"])
        self.assertTrue(checks["onebot_connection_trace:10000"]["ok"])
        self.assertTrue(checks["framework_scan_learned:yunzai"]["ok"])
        self.assertTrue(checks["framework_capability_loaded:yunzai"]["ok"])
        self.assertEqual(payload["evidence"]["connections"][0]["self_id"], "10000")

    def test_external_evidence_output_summarizes_raw_traces_without_payload_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            payload, _calls = self._run_evidence(
                [
                    "--expect-onebot-self-id",
                    "10000",
                    "--expect-framework-root",
                    f"yunzai={root}",
                ],
                connections=[
                    {
                        "self_id": "10000",
                        "remote_addr": "127.0.0.1:50000",
                        "access_token": "connection-secret",
                    }
                ],
                scanners=[
                    {
                        "framework": "yunzai",
                        "root_path": str(root),
                        "enabled": True,
                        "metadata": {"api_key": "scanner-secret"},
                    }
                ],
                scans=[
                    {
                        "framework": "yunzai",
                        "scanned_plugins": 2,
                        "learned_capabilities": 1,
                        "error": "",
                        "skipped": False,
                    }
                ],
                capabilities=[
                    {
                        "capability_id": "yunzai.paint.image.draw",
                        "framework": "yunzai",
                        "enabled": True,
                        "extension": {"secret": "capability-secret"},
                    }
                ],
                traces=[
                    {"stage": "onebot", "message": "connection_registered", "data": {"self_id": "10000"}},
                    {
                        "stage": "scanner",
                        "message": "scan_all_completed",
                        "data": {"results": [{"framework": "yunzai", "token": "scan-secret"}]},
                    },
                    {
                        "trace_id": "bridge-1",
                        "stage": "bridge",
                        "message": "built",
                        "data": {
                            "dispatch_id": "dispatch-1",
                            "token": "trace-secret",
                            "payload": {
                                "capability_id": "yunzai.paint.image.draw",
                                "command": "#draw secret prompt",
                                "session": {"group_id": "30000", "user_id": "20000"},
                            },
                        },
                    },
                    {
                        "trace_id": "delivery-1",
                        "stage": "delivery",
                        "message": "superbot_send",
                        "data": {
                            "dispatch_id": "dispatch-1",
                            "action": "send_group_msg",
                            "target": {"type": "group", "group_id": "30000", "message": "secret reply"},
                        },
                    },
                ],
            )

        self.assertTrue(payload["ok"], payload)
        evidence = payload["evidence"]
        evidence_blob = json.dumps(evidence, ensure_ascii=False)
        for leaked in (
            "connection-secret",
            "scanner-secret",
            "capability-secret",
            "trace-secret",
            "scan-secret",
            "#draw secret prompt",
            "secret reply",
        ):
            self.assertNotIn(leaked, evidence_blob)
        bridge = next(item for item in evidence["traces"] if item.get("trace_id") == "bridge-1")
        self.assertEqual(bridge["data"]["dispatch_id"], "dispatch-1")
        self.assertEqual(bridge["data"]["capability_id"], "yunzai.paint.image.draw")
        self.assertTrue(bridge["data"]["has_rendered_command"])
        self.assertEqual(bridge["data"]["target"], {"group_id": "30000", "user_id": "20000"})
        self.assertNotIn("payload", bridge["data"])
        delivery = next(item for item in evidence["traces"] if item.get("trace_id") == "delivery-1")
        self.assertEqual(delivery["data"]["target"], {"type": "group", "group_id": "30000"})

    def test_reserved_smoke_self_id_and_empty_scan_are_not_external_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Yunzai"
            root.mkdir()
            payload, _calls = self._run_evidence(
                [
                    "--expect-onebot-self-id",
                    "superbot-smoke",
                    "--expect-framework-root",
                    f"yunzai={root}",
                ],
                connections=[{"self_id": "superbot-smoke"}],
                scanners=[{"framework": "yunzai", "root_path": str(root), "enabled": True, "metadata": {}}],
                scans=[
                    {
                        "framework": "yunzai",
                        "scanned_plugins": 0,
                        "learned_capabilities": 0,
                        "error": "",
                        "skipped": False,
                    }
                ],
                traces=[
                    {"stage": "onebot", "message": "connection_registered", "data": {"self_id": "superbot-smoke"}},
                    {
                        "stage": "scanner",
                        "message": "scan_all_completed",
                        "data": {"results": [{"framework": "yunzai"}]},
                    },
                ],
            )

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertFalse(checks["expect_real_self_id:superbot-smoke"]["ok"])
        self.assertTrue(checks["onebot_connection_visible:superbot-smoke"]["ok"])
        self.assertFalse(checks["framework_scan_learned:yunzai"]["ok"])
        self.assertFalse(checks["framework_capability_loaded:yunzai"]["ok"])

    def test_missing_external_expectations_fail_even_when_control_api_responds(self) -> None:
        payload, calls = self._run_evidence([])

        self.assertFalse(payload["ok"])
        self.assertIn(("GET", "/health"), calls)
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertFalse(checks["onebot_external_expectation_declared"]["ok"])
        self.assertFalse(checks["framework_root_expectation_declared"]["ok"])
        self.assertTrue(checks["control_health"]["ok"])

    def _run_evidence(
        self,
        argv: list[str],
        *,
        connections: list[dict[str, Any]] | None = None,
        scanners: list[dict[str, Any]] | None = None,
        scans: list[dict[str, Any]] | None = None,
        capabilities: list[dict[str, Any]] | None = None,
        traces: list[dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        calls: list[tuple[str, str]] = []

        def fake_control_get(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
            calls.append(("GET", path))
            if path == "/health":
                return {"ok": True, "status": 200, "body": {"ok": True}}
            if path == "/api/status":
                return {"ok": True, "status": 200, "body": {"ok": True}}
            if path == "/api/scanners":
                return {"ok": True, "status": 200, "body": {"scanners": scanners or []}}
            if path == "/api/connections":
                return {"ok": True, "status": 200, "body": {"connections": connections or []}}
            if path == "/api/capabilities":
                return {"ok": True, "status": 200, "body": {"capabilities": capabilities or []}}
            if path == "/api/traces?redacted=false":
                return {"ok": True, "status": 200, "body": {"traces": traces or []}}
            raise AssertionError(f"unexpected evidence GET: {path}")

        def fake_control_post(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
            calls.append(("POST", path))
            if path == "/api/scanners/scan-all":
                return {"ok": True, "status": 200, "body": {"scans": scans or []}}
            raise AssertionError(f"unexpected evidence POST: {path}")

        original_control_get = control_evidence._control_get
        original_control_post = control_evidence._control_post
        control_evidence._control_get = fake_control_get
        control_evidence._control_post = fake_control_post
        try:
            args = control_evidence.build_parser().parse_args(["--control-url", "http://control.test", *argv])
            payload = control_evidence.run(args)
        finally:
            control_evidence._control_get = original_control_get
            control_evidence._control_post = original_control_post
        return payload, calls


if __name__ == "__main__":
    unittest.main()
