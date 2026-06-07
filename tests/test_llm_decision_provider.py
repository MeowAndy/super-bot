from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from superbot import CapabilityCard, CapabilityIndex, LLMDispatchDecision, TriggerGate
from superbot.control.__main__ import build_parser, create_runtime, validation_payload
from superbot.llm import DecisionProviderError, JSONHTTPDecisionProvider, OpenAICompatibleDecisionProvider


class LLMDecisionProviderTests(unittest.TestCase):
    def test_trigger_gate_uses_external_provider_decision(self) -> None:
        index = CapabilityIndex(
            [
                CapabilityCard(
                    capability_id="image.draw",
                    framework="yunzai",
                    adapter="yunzai.source",
                    commands=["#draw {prompt}"],
                )
            ]
        )
        provider = StubDecisionProvider(
            LLMDispatchDecision(
                should_call=True,
                target_capability="image.draw",
                arguments={"prompt": "a small cat"},
                confidence=0.87,
                reason="llm_decision",
            )
        )
        gate = TriggerGate(index, decision_provider=provider)

        decision = gate.evaluate_text("superbot please make a picture", session_id="s1")

        self.assertTrue(decision.should_call)
        self.assertEqual(decision.target_capability, "image.draw")
        self.assertEqual(decision.arguments, {"prompt": "a small cat"})
        self.assertEqual(decision.confidence, 0.87)
        self.assertEqual(provider.calls[0]["body"], "please make a picture")

    def test_provider_decision_cannot_bypass_confirmation_policy(self) -> None:
        index = CapabilityIndex(
            [
                CapabilityCard(
                    capability_id="admin.ban",
                    framework="nonebot",
                    adapter="nonebot.source",
                    commands=["/ban {target}"],
                    confirmation_policy="always",
                )
            ]
        )
        provider = StubDecisionProvider(
            LLMDispatchDecision(
                should_call=True,
                target_capability="admin.ban",
                arguments={"target": "20000"},
                confidence=1.0,
                confirmation_required=False,
            )
        )
        gate = TriggerGate(index, decision_provider=provider)

        decision = gate.evaluate_text("superbot ban 20000", session_id="group:1")

        self.assertTrue(decision.should_call)
        self.assertTrue(decision.confirmation_required)
        self.assertIsNotNone(gate.confirmation_store.get("group:1"))

    def test_provider_unknown_capability_fails_closed(self) -> None:
        index = CapabilityIndex(
            [
                CapabilityCard(
                    capability_id="image.draw",
                    framework="yunzai",
                    adapter="yunzai.source",
                )
            ]
        )
        gate = TriggerGate(
            index,
            decision_provider=StubDecisionProvider(
                LLMDispatchDecision(should_call=True, target_capability="missing.capability", confidence=0.9)
            ),
        )

        decision = gate.evaluate_text("superbot do the thing", session_id="s1")

        self.assertFalse(decision.should_call)
        self.assertEqual(decision.reason, "llm_unknown_capability")

    def test_provider_malformed_arguments_fail_closed(self) -> None:
        index = CapabilityIndex(
            [
                CapabilityCard(
                    capability_id="image.draw",
                    framework="yunzai",
                    adapter="yunzai.source",
                )
            ]
        )
        malformed = LLMDispatchDecision(should_call=True, target_capability="image.draw", confidence=0.9)
        malformed.arguments = ["not", "an", "object"]  # type: ignore[assignment]
        gate = TriggerGate(index, decision_provider=StubDecisionProvider(malformed))

        decision = gate.evaluate_text("superbot draw", session_id="s1")

        self.assertFalse(decision.should_call)
        self.assertEqual(decision.reason, "llm_arguments_invalid")

    def test_json_http_decision_provider_posts_context_and_parses_response(self) -> None:
        received: list[dict[str, Any]] = []
        server = _start_decision_server(
            received,
            {
                "decision": {
                    "should_call": True,
                    "target_capability": "image.draw",
                    "arguments": {"prompt": "cat"},
                    "confidence": 1.4,
                    "reason": "provider_ok",
                }
            },
        )
        try:
            url = f"http://127.0.0.1:{server.server_port}/decide"
            provider = JSONHTTPDecisionProvider(url=url, token="secret", timeout=5)
            decision = provider.decide(
                text="superbot draw",
                body="draw",
                session_id="s1",
                has_prefix=True,
                capabilities=[
                    CapabilityCard(
                        capability_id="image.draw",
                        framework="yunzai",
                        adapter="yunzai.source",
                    )
                ],
            )
        finally:
            server.shutdown()
            server.server_close()

        self.assertTrue(decision.should_call)
        self.assertEqual(decision.target_capability, "image.draw")
        self.assertEqual(decision.arguments["prompt"], "cat")
        self.assertEqual(decision.confidence, 1.0)
        self.assertEqual(received[0]["headers"]["authorization"], "Bearer secret")
        self.assertEqual(received[0]["payload"]["capabilities"][0]["capability_id"], "image.draw")

    def test_openai_compatible_provider_posts_chat_completion_and_parses_json_content(self) -> None:
        received: list[dict[str, Any]] = []
        server = _start_decision_server(
            received,
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "should_call": True,
                                    "target_capability": "image.draw",
                                    "arguments": {"prompt": "cat"},
                                    "confidence": 0.92,
                                    "reason": "model_selected_capability",
                                }
                            )
                        }
                    }
                ]
            },
        )
        try:
            provider = OpenAICompatibleDecisionProvider(
                api_base=f"http://127.0.0.1:{server.server_port}/v1",
                api_key="model-secret",
                model="gpt-test",
                timeout=5,
            )
            decision = provider.decide(
                text="superbot draw",
                body="draw",
                session_id="s1",
                has_prefix=True,
                capabilities=[CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="yunzai.source")],
            )
        finally:
            server.shutdown()
            server.server_close()

        self.assertTrue(decision.should_call)
        self.assertEqual(decision.target_capability, "image.draw")
        self.assertEqual(decision.arguments, {"prompt": "cat"})
        self.assertEqual(received[0]["path"], "/v1/chat/completions")
        self.assertEqual(received[0]["headers"]["authorization"], "Bearer model-secret")
        self.assertEqual(received[0]["payload"]["model"], "gpt-test")
        self.assertEqual(received[0]["payload"]["max_tokens"], 512)
        self.assertNotIn("response_format", received[0]["payload"])
        self.assertIn("capabilities", received[0]["payload"]["messages"][1]["content"])

    def test_openai_compatible_provider_can_request_json_response_format(self) -> None:
        received: list[dict[str, Any]] = []
        server = _start_decision_server(
            received,
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "should_call": False,
                                    "confidence": 0.2,
                                    "reason": "json_mode_no_call",
                                }
                            )
                        }
                    }
                ]
            },
        )
        try:
            provider = OpenAICompatibleDecisionProvider(
                api_base=f"http://127.0.0.1:{server.server_port}/v1",
                api_key="model-secret",
                model="gpt-test",
                timeout=5,
                json_mode=True,
            )
            decision = provider.decide(
                text="hello",
                body="hello",
                session_id="s1",
                has_prefix=False,
                capabilities=[],
            )
        finally:
            server.shutdown()
            server.server_close()

        self.assertFalse(decision.should_call)
        self.assertEqual(received[0]["payload"]["response_format"], {"type": "json_object"})

    def test_provider_rejects_oversized_response(self) -> None:
        received: list[dict[str, Any]] = []
        server = _start_decision_server(received, {"decision": {"reason": "x" * 2000}})
        try:
            provider = JSONHTTPDecisionProvider(
                url=f"http://127.0.0.1:{server.server_port}/decide",
                max_response_bytes=64,
            )
            with self.assertRaises(DecisionProviderError):
                provider.decide(
                    text="superbot draw",
                    body="draw",
                    session_id="s1",
                    has_prefix=True,
                    capabilities=[],
                )
        finally:
            server.shutdown()
            server.server_close()

    def test_provider_rejects_insecure_non_loopback_http_url(self) -> None:
        with self.assertRaises(ValueError):
            OpenAICompatibleDecisionProvider(
                api_base="http://api.example.test/v1",
                api_key="model-secret",
                model="gpt-test",
            )
        with self.assertRaises(ValueError):
            OpenAICompatibleDecisionProvider(
                api_base="https://api.example.test/v1?token=secret",
                api_key="model-secret",
                model="gpt-test",
            )

    def test_control_runtime_wires_llm_provider_config(self) -> None:
        args = build_parser().parse_args(
            [
                "--llm-decision-url",
                "http://127.0.0.1:9999/decide",
                "--llm-decision-token",
                " secret ",
                "--llm-decision-timeout",
                "3",
            ]
        )
        runtime = create_runtime(args)

        orchestrator = runtime.app.create_task_orchestrator()
        payload = validation_payload(runtime)

        self.assertIsInstance(orchestrator.trigger_gate.decision_provider, JSONHTTPDecisionProvider)
        self.assertEqual(runtime.app.config["llm_decision_token"], "secret")
        self.assertTrue(payload["ok"], payload)
        self.assertIn(
            "llm_decision_provider_configured",
            {item["code"] for item in payload["diagnostics"]},
        )

    def test_control_runtime_wires_openai_compatible_provider_config(self) -> None:
        args = build_parser().parse_args(
            [
                "--llm-api-base",
                "https://api.example.test/v1",
                "--llm-api-key",
                " model-secret ",
                "--llm-model",
                "gpt-test",
                "--llm-provider-name",
                "Example",
                "--llm-json-mode",
            ]
        )
        runtime = create_runtime(args)

        orchestrator = runtime.app.create_task_orchestrator()
        payload = validation_payload(runtime)

        self.assertIsInstance(orchestrator.trigger_gate.decision_provider, OpenAICompatibleDecisionProvider)
        self.assertEqual(runtime.app.config["llm_api_key"], "model-secret")
        self.assertEqual(runtime.app.config["llm_model"], "gpt-test")
        self.assertTrue(runtime.app.config["llm_json_mode"])
        self.assertTrue(payload["ok"], payload)
        diagnostic = {item["code"]: item for item in payload["diagnostics"]}["llm_decision_provider_configured"]
        self.assertEqual(diagnostic["data"]["model"], "gpt-test")

    def test_task_orchestrator_fails_closed_for_partial_openai_provider_config(self) -> None:
        args = build_parser().parse_args(
            [
                "--enable-task-orchestrator",
                "--llm-api-base",
                "https://api.example.test/v1",
                "--llm-model",
                "gpt-test",
            ]
        )
        runtime = create_runtime(args)

        provider = runtime.app._task_orchestrator.trigger_gate.decision_provider
        payload = validation_payload(runtime)

        self.assertIsNone(provider)
        self.assertFalse(payload["ok"])
        self.assertIn(
            "llm_decision_provider_invalid",
            {item["code"] for item in payload["diagnostics"]},
        )

    def test_control_validation_rejects_invalid_llm_provider_url(self) -> None:
        args = build_parser().parse_args(["--llm-decision-url", "not-a-url"])
        runtime = create_runtime(args)

        payload = validation_payload(runtime)

        self.assertFalse(payload["ok"])
        self.assertIn(
            "llm_decision_provider_invalid",
            {item["code"] for item in payload["diagnostics"]},
        )


class StubDecisionProvider:
    def __init__(self, decision: LLMDispatchDecision | None) -> None:
        self.decision = decision
        self.calls: list[dict[str, Any]] = []

    def decide(
        self,
        *,
        text: str,
        body: str,
        session_id: str,
        has_prefix: bool,
        capabilities: list[CapabilityCard],
    ) -> LLMDispatchDecision | None:
        self.calls.append(
            {
                "text": text,
                "body": body,
                "session_id": session_id,
                "has_prefix": has_prefix,
                "capabilities": list(capabilities),
            }
        )
        return self.decision


def _start_decision_server(received: list[dict[str, Any]], response_payload: dict[str, Any]) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            received.append(
                {
                    "headers": {key.casefold(): value for key, value in self.headers.items()},
                    "path": self.path,
                    "payload": json.loads(body.decode("utf-8")),
                }
            )
            response = json.dumps(response_payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, format: str, *args: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


if __name__ == "__main__":
    unittest.main()
