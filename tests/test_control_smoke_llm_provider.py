from __future__ import annotations

import unittest
from typing import Any

import superbot.control.smoke as control_smoke


class ControlSmokeLLMProviderTests(unittest.TestCase):
    def test_provider_probe_posts_standard_payload_and_accepts_enabled_target(self) -> None:
        payload, provider_calls = self._run_smoke(
            provider_response={
                "ok": True,
                "status": 200,
                "body": {
                    "decision": {
                        "should_call": True,
                        "target_capability": "image.draw",
                        "arguments": {"prompt": "cat"},
                        "confidence": 0.8,
                        "reason": "provider_ok",
                    }
                },
            },
            capabilities=[
                _capability("image.draw", enabled=True),
                _capability("music.play", enabled=False),
            ],
        )

        self.assertTrue(payload["ok"], payload)
        self.assertEqual(len(provider_calls), 1)
        call = provider_calls[0]
        self.assertEqual(call["url"], "http://llm.test/decide")
        self.assertEqual(call["token"], "secret")
        self.assertEqual(call["timeout"], 5.0)
        self.assertEqual(call["payload"]["message"], "superbot draw cat")
        self.assertEqual(call["payload"]["body"], "draw cat")
        self.assertTrue(call["payload"]["has_prefix"])
        self.assertEqual(
            [item["capability_id"] for item in call["payload"]["capabilities"]],
            ["image.draw"],
        )
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["llm_decision_provider_configured"]["ok"])
        self.assertTrue(checks["llm_decision_provider_reachable"]["ok"])
        self.assertTrue(checks["llm_decision_provider_decision_usable"]["ok"])
        self.assertEqual(
            checks["llm_decision_provider_decision_usable"]["data"]["target_capability"],
            "image.draw",
        )

    def test_provider_probe_requires_running_service_provider_config(self) -> None:
        payload, provider_calls = self._run_smoke(status_configured=False)

        self.assertFalse(payload["ok"])
        self.assertEqual(provider_calls, [])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertFalse(checks["llm_decision_provider_configured"]["ok"])
        self.assertFalse(checks["llm_decision_provider_reachable"]["ok"])
        self.assertFalse(checks["llm_decision_provider_decision_usable"]["ok"])

    def test_provider_http_error_fails_closed(self) -> None:
        payload, _provider_calls = self._run_smoke(
            provider_response={
                "ok": False,
                "message": "HTTP 503: provider unavailable",
                "exception": "HTTPError",
            },
        )

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["llm_decision_provider_configured"]["ok"])
        self.assertFalse(checks["llm_decision_provider_reachable"]["ok"])
        self.assertIn("HTTP 503", checks["llm_decision_provider_reachable"]["message"])
        self.assertFalse(checks["llm_decision_provider_decision_usable"]["ok"])

    def test_provider_malformed_decision_fails_closed(self) -> None:
        payload, _provider_calls = self._run_smoke(
            provider_response={
                "ok": True,
                "status": 200,
                "body": {
                    "decision": {
                        "should_call": True,
                        "target_capability": "image.draw",
                        "arguments": ["not", "an", "object"],
                    }
                },
            },
        )

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["llm_decision_provider_reachable"]["ok"])
        self.assertFalse(checks["llm_decision_provider_decision_usable"]["ok"])
        self.assertIn("arguments", checks["llm_decision_provider_decision_usable"]["message"])

    def test_provider_unknown_capability_fails_closed(self) -> None:
        payload, _provider_calls = self._run_smoke(
            provider_response={
                "ok": True,
                "status": 200,
                "body": {
                    "decision": {
                        "should_call": True,
                        "target_capability": "missing.capability",
                        "arguments": {},
                        "confidence": 0.8,
                    }
                },
            },
        )

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["llm_decision_provider_reachable"]["ok"])
        self.assertFalse(checks["llm_decision_provider_decision_usable"]["ok"])
        self.assertEqual(
            checks["llm_decision_provider_decision_usable"]["data"]["target_capability"],
            "missing.capability",
        )

    def _run_smoke(
        self,
        *,
        provider_response: dict[str, Any] | None = None,
        status_configured: bool = True,
        capabilities: list[dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        provider_calls: list[dict[str, Any]] = []
        live_capabilities = capabilities if capabilities is not None else [_capability("image.draw")]

        def fake_control_get(base_url: str, path: str, token: str, *, timeout: float) -> dict[str, Any]:
            if path == "/health":
                return {"ok": True, "status": 200, "body": {"ok": True}}
            if path == "/api/status":
                return {
                    "ok": True,
                    "status": 200,
                    "body": {
                        "ok": True,
                        "control": {"api_token_required": False, "host": "127.0.0.1"},
                        "app": {
                            "task_orchestrator_enabled": False,
                            "llm_decision_provider_configured": status_configured,
                        },
                        "stores": {},
                    },
                }
            if path == "/api/scanners":
                return {"ok": True, "status": 200, "body": {"scanners": []}}
            if path == "/api/connections":
                return {"ok": True, "status": 200, "body": {"connections": []}}
            if path == "/api/capabilities":
                return {"ok": True, "status": 200, "body": {"capabilities": live_capabilities}}
            raise AssertionError(f"unexpected smoke GET: {path}")

        def fake_provider_post(
            url: str,
            token: str,
            payload: dict[str, Any],
            *,
            timeout: float,
        ) -> dict[str, Any]:
            provider_calls.append({"url": url, "token": token, "payload": payload, "timeout": timeout})
            return provider_response or {
                "ok": True,
                "status": 200,
                "body": {"decision": {"should_call": False, "reason": "provider_no_call"}},
            }

        original_control_get = control_smoke._control_get
        original_provider_post = control_smoke._llm_decision_provider_post
        control_smoke._control_get = fake_control_get
        control_smoke._llm_decision_provider_post = fake_provider_post
        try:
            args = control_smoke.build_parser().parse_args(
                [
                    "--control-url",
                    "http://control.test",
                    "--require-llm-decision-provider",
                    "--llm-decision-url",
                    "http://llm.test/decide",
                    "--llm-decision-token",
                    " secret ",
                    "--llm-decision-smoke-message",
                    "superbot draw cat",
                ]
            )
            payload = control_smoke.run(args)
        finally:
            control_smoke._control_get = original_control_get
            control_smoke._llm_decision_provider_post = original_provider_post
        return payload, provider_calls


def _capability(capability_id: str, *, enabled: bool = True) -> dict[str, Any]:
    return {
        "capability_id": capability_id,
        "framework": "yunzai",
        "adapter": "yunzai.source",
        "commands": ["#draw {prompt}"],
        "enabled": enabled,
    }


if __name__ == "__main__":
    unittest.main()
