from __future__ import annotations

import unittest
from typing import Any

import superbot.control.smoke as control_smoke


class ControlSmokePolicyTests(unittest.TestCase):
    def test_policy_posture_checks_pass_with_expected_values(self) -> None:
        payload, calls = self._run_smoke(
            [
                "--control-url",
                "http://control.test",
                "--expect-delivery-mode",
                " superbot_send ",
                "--expect-owner",
                " 10000 ",
                "--require-high-risk-owner-policy",
            ],
            policies={
                "delivery": {"default_mode": "superbot_send", "overrides": {}},
                "permissions": {
                    "owners": ["10000", "20000"],
                    "high_risk_requires_owner": True,
                },
            },
        )

        self.assertTrue(payload["ok"])
        self.assertIn("/api/policies", calls)
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["control_policies"]["ok"])
        self.assertTrue(checks["expect_delivery_mode:superbot_send"]["ok"])
        self.assertEqual(checks["expect_delivery_mode:superbot_send"]["data"]["actual"], "superbot_send")
        self.assertTrue(checks["expect_owner:10000"]["ok"])
        self.assertEqual(checks["expect_owner:10000"]["data"]["owners"], ["10000", "20000"])
        self.assertTrue(checks["high_risk_owner_policy_required"]["ok"])
        self.assertIs(checks["high_risk_owner_policy_required"]["data"]["actual"], True)

    def test_policy_posture_checks_fail_for_unsafe_values(self) -> None:
        payload, calls = self._run_smoke(
            [
                "--control-url",
                "http://control.test",
                "--expect-delivery-mode",
                "superbot_send",
                "--expect-owner",
                "10000",
                "--require-high-risk-owner-policy",
            ],
            policies={
                "delivery": {"default_mode": "proxy", "overrides": {}},
                "permissions": {
                    "owners": ["20000"],
                    "high_risk_requires_owner": False,
                },
            },
        )

        self.assertFalse(payload["ok"])
        self.assertIn("/api/policies", calls)
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["control_policies"]["ok"])
        self.assertFalse(checks["expect_delivery_mode:superbot_send"]["ok"])
        self.assertEqual(checks["expect_delivery_mode:superbot_send"]["data"]["actual"], "proxy")
        self.assertFalse(checks["expect_owner:10000"]["ok"])
        self.assertEqual(checks["expect_owner:10000"]["data"]["owners"], ["20000"])
        self.assertFalse(checks["high_risk_owner_policy_required"]["ok"])
        self.assertIs(checks["high_risk_owner_policy_required"]["data"]["actual"], False)

    def test_blank_policy_expectation_values_fail_without_policy_fetch(self) -> None:
        payload, calls = self._run_smoke(
            [
                "--control-url",
                "http://control.test",
                "--expect-delivery-mode",
                "   ",
                "--expect-owner",
                "\t",
            ]
        )

        self.assertFalse(payload["ok"])
        self.assertNotIn("/api/policies", calls)
        checks = {check["name"]: check for check in payload["checks"]}
        for name in ("expect_delivery_mode:empty", "expect_owner:empty"):
            self.assertFalse(checks[name]["ok"], name)
            self.assertIn("must not be empty", checks[name]["message"])

    def test_policies_are_not_fetched_without_policy_checks(self) -> None:
        payload, calls = self._run_smoke(["--control-url", "http://control.test"])

        self.assertTrue(payload["ok"])
        self.assertNotIn("/api/policies", calls)
        check_names = {check["name"] for check in payload["checks"]}
        self.assertNotIn("control_policies", check_names)

    def _run_smoke(
        self,
        argv: list[str],
        *,
        policies: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], list[str]]:
        calls: list[str] = []

        def fake_control_get(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
            calls.append(path)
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
                return {"ok": True, "status": 200, "body": {"scanners": []}}
            if path == "/api/connections":
                return {"ok": True, "status": 200, "body": {"connections": []}}
            if path == "/api/capabilities":
                return {"ok": True, "status": 200, "body": {"capabilities": []}}
            if path == "/api/policies":
                return {"ok": True, "status": 200, "body": {"policies": policies or {}}}
            raise AssertionError(f"unexpected smoke GET: {path}")

        original_control_get = control_smoke._control_get
        control_smoke._control_get = fake_control_get
        try:
            args = control_smoke.build_parser().parse_args(argv)
            payload = control_smoke.run(args)
        finally:
            control_smoke._control_get = original_control_get
        return payload, calls


if __name__ == "__main__":
    unittest.main()
