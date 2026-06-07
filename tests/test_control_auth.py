import json
import threading
import unittest
import urllib.error
import urllib.request
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

from superbot import CapabilityCard, SuperBot
import superbot.control.server as control_server_module
from superbot.llm import OpenAICompatibleDecisionProvider


def _start_openai_chat_server(received: list[dict], response_payload: dict) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
            received.append(
                {
                    "path": self.path,
                    "headers": {key.casefold(): value for key, value in self.headers.items()},
                    "payload": json.loads(body.decode("utf-8")),
                }
            )
            data = json.dumps(response_payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


class ControlAuthTests(unittest.TestCase):
    def _start_token_server(self):
        app = SuperBot()
        app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
        server = app.create_control_server(port=0, api_token=" secret-token ")
        server.start()
        self.addCleanup(server.stop)
        assert server._httpd is not None
        port = server._httpd.server_address[1]
        return server, f"http://127.0.0.1:{port}"

    def test_health_is_public_and_api_query_token_is_rejected(self):
        server, base_url = self._start_token_server()
        self.assertEqual(server.api_token, "secret-token")

        with urllib.request.urlopen(f"{base_url}/health", timeout=5) as response:
            self.assertEqual(response.status, 200)

        for suffix in ("token=secret-token", "token=%20secret-token%20"):
            with self.subTest(suffix=suffix):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(f"{base_url}/api/capabilities?{suffix}", timeout=5)
                self.assertEqual(raised.exception.code, 401)
                self.assertIn("application/json", raised.exception.headers["Content-Type"])
                error_body = json.loads(raised.exception.read().decode("utf-8"))
                self.assertEqual(error_body["error"]["message"], "Unauthorized")

    def test_api_accepts_header_and_bearer_tokens(self):
        _, base_url = self._start_token_server()

        cases = {
            "header token is trimmed": {"X-SuperBot-Token": " secret-token "},
            "bearer token": {"Authorization": "Bearer secret-token"},
            "lowercase bearer scheme": {"Authorization": "bearer secret-token"},
            "bearer token is trimmed": {"Authorization": "Bearer  secret-token "},
        }
        for name, headers in cases.items():
            with self.subTest(name=name):
                request = urllib.request.Request(f"{base_url}/api/capabilities", headers=headers)
                with urllib.request.urlopen(request, timeout=5) as response:
                    body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(response.status, 200)
                self.assertEqual(body["capabilities"][0]["capability_id"], "image.draw")

    def test_request_token_reads_headers_case_insensitively_and_ignores_query_token(self):
        self.assertEqual(
            control_server_module._request_token({"authorization": "Bearer secret-token"}, ""),
            "secret-token",
        )
        self.assertEqual(
            control_server_module._request_token({"x-superbot-token": " secret-token "}, ""),
            "secret-token",
        )
        self.assertIsNone(control_server_module._request_token({}, "token=secret-token"))

    def test_dashboard_uses_fragment_or_session_storage_token_headers(self):
        _, base_url = self._start_token_server()

        with urllib.request.urlopen(f"{base_url}/", timeout=5) as response:
            dashboard = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertIn("window.location.hash", dashboard)
        self.assertIn("sessionStorage", dashboard)
        self.assertIn('id="token-input"', dashboard)
        self.assertIn('id="diagnostics"', dashboard)
        self.assertIn("repeat(auto-fit, minmax(150px, 1fr))", dashboard)
        self.assertIn('id="production-overview"', dashboard)
        self.assertIn('id="production-stage-list"', dashboard)
        self.assertIn("renderProductionOverview", dashboard)
        self.assertIn('id="action-center-card"', dashboard)
        self.assertIn('id="action-center-summary"', dashboard)
        self.assertIn('id="action-center-list"', dashboard)
        self.assertIn('id="action-center-readiness"', dashboard)
        self.assertIn('id="action-center-commands"', dashboard)
        self.assertIn('class="action-command-header"', dashboard)
        self.assertIn('class="technical-detail"', dashboard)
        self.assertIn("技术详情（默认折叠）", dashboard)
        self.assertIn('id="action-center-preview"', dashboard)
        self.assertIn('id="refresh-action-center"', dashboard)
        self.assertIn("/api/actions/status", dashboard)
        self.assertIn("renderActionCenter", dashboard)
        self.assertIn("renderReadinessGaps", dashboard)
        self.assertIn("copyCommandText", dashboard)
        self.assertIn("writeClipboardText", dashboard)
        self.assertIn("loadDashboardSection", dashboard)
        self.assertIn("renderSectionLoadError", dashboard)
        self.assertIn("部分区块加载失败", dashboard)
        self.assertIn('class="copy-command"', dashboard)
        self.assertIn('data-copy-target="production-start-command"', dashboard)
        self.assertIn('data-copy-target="production-preflight-command"', dashboard)
        self.assertIn("loadActionCenter", dashboard)
        self.assertIn('href="#action-center-card"', dashboard)
        self.assertIn("生产完成度", dashboard)
        self.assertIn("当前最该处理", dashboard)
        self.assertIn('id="production-start-card"', dashboard)
        self.assertIn('id="production-start-summary"', dashboard)
        self.assertIn('id="production-start-checklist"', dashboard)
        self.assertIn('id="production-start-command"', dashboard)
        self.assertIn('id="production-preflight-command"', dashboard)
        self.assertIn('id="refresh-production-start"', dashboard)
        self.assertIn("/api/startup/onboarding", dashboard)
        self.assertIn("renderProductionStart", dashboard)
        self.assertIn('href="#production-start-card"', dashboard)
        self.assertIn('id="policy-guide-card"', dashboard)
        self.assertIn('id="policy-guide-summary"', dashboard)
        self.assertIn('id="policy-guide-checklist"', dashboard)
        self.assertIn('id="policy-guide-current"', dashboard)
        self.assertIn('id="refresh-policy-guide"', dashboard)
        self.assertIn("/api/policies/onboarding", dashboard)
        self.assertIn("renderPolicyGuide", dashboard)
        self.assertIn('href="#policy-guide-card"', dashboard)
        self.assertIn('id="capability-guide-card"', dashboard)
        self.assertIn('id="capability-guide-summary"', dashboard)
        self.assertIn('id="capability-guide-checklist"', dashboard)
        self.assertIn('id="capability-guide-recommendations"', dashboard)
        self.assertIn('id="refresh-capability-guide"', dashboard)
        self.assertIn("/api/capabilities/onboarding", dashboard)
        self.assertIn("renderCapabilityGuide", dashboard)
        self.assertIn('href="#capability-guide-card"', dashboard)
        self.assertIn('id="onebot-action-form"', dashboard)
        self.assertIn("syncOneBotActionFields", dashboard)
        self.assertIn("validateOneBotActionForm", dashboard)
        self.assertIn("发送消息前必须勾选", dashboard)
        self.assertIn("状态查询不需要目标", dashboard)
        self.assertIn('id="onebot-action-result"', dashboard)
        self.assertIn("OneBot 动作原始返回（默认折叠）", dashboard)
        self.assertIn('href="#onebot-action-card"', dashboard)
        self.assertIn('id="onebot-guide-card"', dashboard)
        self.assertIn('id="onebot-guide-checklist"', dashboard)
        self.assertIn('id="refresh-onebot-guide"', dashboard)
        self.assertIn("/api/onebot/onboarding", dashboard)
        self.assertIn("renderOneBotGuide", dashboard)
        self.assertIn('id="scanner-guide-card"', dashboard)
        self.assertIn('id="scanner-guide-frameworks"', dashboard)
        self.assertIn('id="scanner-guide-checklist"', dashboard)
        self.assertIn('id="scanner-guide-summary"', dashboard)
        self.assertIn('id="scanner-guide-preview"', dashboard)
        self.assertIn('id="onebot-guide-preview"', dashboard)
        self.assertIn('id="refresh-scanner-guide"', dashboard)
        self.assertIn("/api/scanners/onboarding", dashboard)
        self.assertIn("renderScannerGuide", dashboard)
        self.assertIn('id="scan-results"', dashboard)
        self.assertIn("扫描原始结果（默认折叠）", dashboard)
        self.assertIn("request.headers['X-SuperBot-Token'] = controlToken", dashboard)
        self.assertIn("diagnosticsQueryUrl", dashboard)
        self.assertIn('id="llm-provider-form"', dashboard)
        self.assertIn('id="llm-provider-result-summary"', dashboard)
        self.assertIn('id="llm-provider-result"', dashboard)
        self.assertIn("LLM 测试原始返回（默认折叠）", dashboard)
        self.assertIn('id="clear-llm-secret"', dashboard)
        self.assertIn("清除密钥", dashboard)
        self.assertIn("confirmDangerousAction", dashboard)
        self.assertIn("确认清空 AI 供应商配置", dashboard)
        self.assertIn("确认清除已保存的 AI 密钥", dashboard)
        self.assertIn("clear_api_key", dashboard)
        self.assertIn("/api/llm/provider", dashboard)
        self.assertIn("renderLLMProviderTest", dashboard)
        self.assertIn('id="acceptance-card"', dashboard)
        self.assertIn('id="acceptance-evidence-form"', dashboard)
        self.assertIn('id="acceptance-trigger-message"', dashboard)
        self.assertIn('id="acceptance-qq-group-id"', dashboard)
        self.assertIn('id="acceptance-qq-user-id"', dashboard)
        self.assertIn('id="acceptance-napcat-action-log"', dashboard)
        self.assertIn('id="acceptance-expect-capability-id"', dashboard)
        self.assertIn('id="acceptance-napcat-action-screenshot"', dashboard)
        self.assertIn('id="clear-acceptance-evidence"', dashboard)
        self.assertIn("acceptanceEvidenceParams", dashboard)
        self.assertIn("acceptanceStatusUrl", dashboard)
        self.assertIn("actionStatusUrl", dashboard)
        self.assertIn("验收命令包", dashboard)
        self.assertIn('id="acceptance-command-package"', dashboard)
        self.assertIn('id="acceptance-command-package-all"', dashboard)
        self.assertIn("复制整包", dashboard)
        self.assertIn("acceptanceCommandItems", dashboard)
        self.assertIn("acceptanceCommandPackageText", dashboard)
        self.assertIn("renderAcceptanceCommandPackage", dashboard)
        self.assertIn('id="acceptance-checklist"', dashboard)
        self.assertIn('id="acceptance-readiness-gaps"', dashboard)
        self.assertIn('id="acceptance-artifacts"', dashboard)
        self.assertIn("/api/acceptance/status", dashboard)
        self.assertIn("renderAcceptance", dashboard)
        self.assertIn('id="artifact-browser-card"', dashboard)
        self.assertIn('id="acceptance-artifacts-list"', dashboard)
        self.assertIn('id="readiness-artifacts-list"', dashboard)
        self.assertIn('id="artifact-preview"', dashboard)
        self.assertIn('id="refresh-artifacts"', dashboard)
        self.assertIn("/api/artifacts/status", dashboard)
        self.assertIn("renderArtifacts", dashboard)
        self.assertNotIn("?token=", dashboard)
        self.assertNotIn("onclick=", dashboard)
        self.assertNotIn("window.location.search", dashboard)

    def test_acceptance_status_api_is_read_only_token_protected_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            config_dir.mkdir()
            app = SuperBot()
            app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
            app.enable_task_orchestrator()
            server = app.create_control_server(
                port=0,
                api_token="secret-token",
                capability_store_path=str(config_dir / "capabilities.json"),
                policy_store_path=str(config_dir / "policies.json"),
                scanner_store_path=str(config_dir / "scanners.json"),
            )
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"{base_url}/api/acceptance/status", timeout=5)
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"{base_url}/api/acceptance/status",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            self.assertTrue(body["ok"])
            self.assertFalse(body["production_ready"])
            self.assertIn("completion", body)
            self.assertIn("checklist", body)
            self.assertIn("readiness", body)
            self.assertIn("readiness_gaps", body)
            self.assertIn("runbook", body)
            self.assertEqual(body["summary"]["onebot_url"], "ws://127.0.0.1:4612/onebot/v11/ws")
            self.assertEqual(body["summary"]["readiness_gaps"], len(body["readiness_gaps"]))
            readiness_gap_ids = {item["id"] for item in body["readiness_gaps"]}
            self.assertIn("trigger_message", readiness_gap_ids)
            self.assertIn("qq_target", readiness_gap_ids)
            checklist = {item["id"]: item for item in body["checklist"]}
            self.assertFalse(checklist["real_onebot_connection"]["ok"])
            self.assertFalse(checklist["production_artifacts"]["ok"])
            self.assertIn("$env:SUPERBOT_API_TOKEN", serialized)
            self.assertIn("$env:SUPERBOT_ONEBOT_TOKEN", serialized)
            self.assertNotIn("secret-token", serialized)

            bad_request = urllib.request.Request(
                f"{base_url}/api/acceptance/status?with_scan=maybe",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with self.assertRaises(urllib.error.HTTPError) as bad:
                urllib.request.urlopen(bad_request, timeout=5)
            self.assertEqual(bad.exception.code, 400)

    def test_actions_status_api_is_token_protected_redacted_and_prioritized(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            config_dir.mkdir()
            for name, body in {
                "capabilities.json": "[]\n",
                "policies.json": json.dumps({"delivery": {"default_mode": "superbot_send"}, "permissions": {}}),
                "scanners.json": json.dumps({"scanners": []}),
                "llm-provider.json": json.dumps(
                    {
                        "provider": {
                            "type": "openai_compatible",
                            "api_base": "https://api.example.test/v1",
                            "api_key": "sk-actions-secret",
                            "model": "gpt-actions",
                        }
                    }
                ),
            }.items():
                (config_dir / name).write_text(body, encoding="utf-8")
            app = SuperBot(
                config={
                    "llm_provider_type": "openai_compatible",
                    "llm_api_base": "https://api.example.test/v1",
                    "llm_api_key": "runtime-actions-secret",
                    "llm_model": "gpt-actions",
                }
            )
            app.enable_task_orchestrator()
            server = app.create_control_server(
                port=0,
                api_token="secret-token",
                capability_store_path=str(config_dir / "capabilities.json"),
                policy_store_path=str(config_dir / "policies.json"),
                scanner_store_path=str(config_dir / "scanners.json"),
                llm_provider_store_path=str(config_dir / "llm-provider.json"),
            )
            server.onebot_ws_server = SimpleNamespace(
                host="127.0.0.1",
                port=4612,
                paths=("/onebot/v11/ws",),
                access_token="ws-secret",
            )
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"{base_url}/api/actions/status", timeout=5)
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"{base_url}/api/actions/status?limit=4",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            self.assertTrue(body["ok"])
            self.assertFalse(body["production_ready"])
            self.assertTrue(body["redacted"])
            self.assertIn("completion", body)
            self.assertIn("summary", body)
            self.assertIn("actions", body)
            self.assertIn("readiness", body)
            self.assertIn("readiness_gaps", body)
            self.assertIn("guide_status", body)
            self.assertIn("commands", body)
            self.assertLessEqual(len(body["actions"]), 4)
            self.assertEqual(body["summary"]["readiness_gaps"], len(body["readiness_gaps"]))
            readiness_gap_ids = {item["id"] for item in body["readiness_gaps"]}
            self.assertIn("trigger_message", readiness_gap_ids)
            self.assertIn("qq_target", readiness_gap_ids)
            self.assertEqual(body["top_action"]["id"], "llm_provider")
            self.assertEqual(body["top_action"]["target"], "#llm-provider-card")
            self.assertEqual(body["summary"]["top_action_target"], "#llm-provider-card")
            self.assertEqual(body["summary"]["onebot_url"], "ws://127.0.0.1:4612/onebot/v11/ws")
            action_ids = [item["id"] for item in body["actions"]]
            self.assertIn("llm_provider", action_ids)
            self.assertIn("real_onebot_connection", action_ids)
            self.assertIn("target_label", body["top_action"])
            self.assertIn("context", body["top_action"])
            self.assertNotIn("secret-token", serialized)
            self.assertNotIn("ws-secret", serialized)
            self.assertNotIn("sk-actions-secret", serialized)
            self.assertNotIn("runtime-actions-secret", serialized)
            self.assertNotIn("?token=", serialized)

    def test_acceptance_evidence_query_params_reduce_readiness_gaps_without_secrets(self):
        server, base_url = self._start_token_server()
        self.assertEqual(server.api_token, "secret-token")
        query = urlencode(
            {
                "trigger_message": "superbot draw kitten",
                "qq_group_id": "30000",
                "napcat_action_log": r"C:\captures\napcat-send.jsonl",
                "expect_capability_id": "image.draw",
            }
        )
        headers = {"X-SuperBot-Token": "secret-token"}

        for path in ("acceptance/status", "actions/status"):
            with self.subTest(path=path):
                request = urllib.request.Request(f"{base_url}/api/{path}?{query}", headers=headers)
                with urllib.request.urlopen(request, timeout=5) as response:
                    body = json.loads(response.read().decode("utf-8"))
                serialized = json.dumps(body, ensure_ascii=False)
                gap_ids = {item["id"] for item in body["readiness_gaps"]}
                self.assertNotIn("trigger_message", gap_ids)
                self.assertNotIn("qq_target", gap_ids)
                self.assertNotIn("napcat_action_log", gap_ids)
                self.assertIn("self_id", gap_ids)
                self.assertIn("framework_root", gap_ids)
                if path == "acceptance/status":
                    self.assertIn("superbot draw kitten", serialized)
                    self.assertIn("30000", serialized)
                self.assertNotIn("secret-token", serialized)
                self.assertNotIn("?token=", serialized)

    def test_acceptance_status_reports_tokenized_startup_with_llm_provider_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            config_dir.mkdir()
            for name, body in {
                "capabilities.json": "[]\n",
                "policies.json": json.dumps({"delivery": {"default_mode": "superbot_send"}, "permissions": {}}),
                "scanners.json": json.dumps({"scanners": []}),
                "llm-provider.json": json.dumps({"provider": {"type": "openai_compatible"}}),
            }.items():
                (config_dir / name).write_text(body, encoding="utf-8")
            app = SuperBot()
            app.enable_task_orchestrator()
            server = app.create_control_server(
                port=0,
                api_token="secret-token",
                capability_store_path=str(config_dir / "capabilities.json"),
                policy_store_path=str(config_dir / "policies.json"),
                scanner_store_path=str(config_dir / "scanners.json"),
                llm_provider_store_path=str(config_dir / "llm-provider.json"),
            )
            server.onebot_ws_server = SimpleNamespace(
                host="127.0.0.1",
                port=4612,
                paths=("/onebot/v11/ws",),
                access_token="ws-secret",
            )
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            request = urllib.request.Request(
                f"{base_url}/api/acceptance/status",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            checklist = {item["id"]: item for item in body["checklist"]}
            start = body["runbook"]["commands"]["start"]
            validate = body["runbook"]["commands"]["validate"]
            self.assertTrue(checklist["control_api_token"]["ok"])
            self.assertTrue(checklist["onebot_reverse_ws"]["ok"])
            self.assertEqual(body["summary"]["onebot_url"], "ws://127.0.0.1:4612/onebot/v11/ws")
            self.assertIn("sb run", start)
            self.assertIn("--api-token $env:SUPERBOT_API_TOKEN", start)
            self.assertIn("--onebot-ws", start)
            self.assertIn("--onebot-token $env:SUPERBOT_ONEBOT_TOKEN", start)
            self.assertIn("--enable-task-orchestrator", start)
            self.assertIn("--require-production-config", start)
            self.assertIn("--llm-provider", start)
            self.assertIn(str(config_dir / "llm-provider.json"), start)
            self.assertIn("--llm-provider", validate)
            self.assertIn("--llm-provider", body["runbook"]["artifact_commands"]["preflight"])
            self.assertIn("$env:SUPERBOT_API_TOKEN", serialized)
            self.assertIn("$env:SUPERBOT_ONEBOT_TOKEN", serialized)
            self.assertNotIn("secret-token", serialized)
            self.assertNotIn("ws-secret", serialized)
            self.assertNotIn("?token=", serialized)

    def test_startup_onboarding_api_is_token_protected_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            config_dir.mkdir()
            for name, body in {
                "capabilities.json": "[]\n",
                "policies.json": json.dumps({"delivery": {"default_mode": "superbot_send"}, "permissions": {}}),
                "scanners.json": json.dumps({"scanners": []}),
                "llm-provider.json": json.dumps(
                    {
                        "provider": {
                            "type": "openai_compatible",
                            "api_base": "https://api.example.test/v1",
                            "api_key": "sk-llm-secret",
                            "model": "gpt-contract",
                        }
                    }
                ),
            }.items():
                (config_dir / name).write_text(body, encoding="utf-8")
            app = SuperBot(
                config={
                    "llm_provider_type": "openai_compatible",
                    "llm_api_base": "https://api.example.test/v1",
                    "llm_api_key": "runtime-llm-secret",
                    "llm_model": "gpt-contract",
                }
            )
            app.enable_task_orchestrator()
            server = app.create_control_server(
                port=0,
                api_token="secret-token",
                capability_store_path=str(config_dir / "capabilities.json"),
                policy_store_path=str(config_dir / "policies.json"),
                scanner_store_path=str(config_dir / "scanners.json"),
                llm_provider_store_path=str(config_dir / "llm-provider.json"),
            )
            server.onebot_ws_server = SimpleNamespace(
                host="127.0.0.1",
                port=4612,
                paths=("/onebot/v11/ws",),
                access_token="ws-secret",
            )
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"{base_url}/api/startup/onboarding", timeout=5)
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"{base_url}/api/startup/onboarding",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            self.assertTrue(body["ok"])
            self.assertIn("summary", body)
            self.assertIn("token_commands", body)
            self.assertIn("commands", body)
            self.assertIn("stores", body)
            self.assertIn("checklist", body)
            self.assertIn("next_steps", body)
            self.assertEqual(body["summary"]["onebot_url"], "ws://127.0.0.1:4612/onebot/v11/ws")
            checklist = {item["id"]: item for item in body["checklist"]}
            self.assertTrue(checklist["control_api_token"]["ok"])
            self.assertTrue(checklist["onebot_reverse_ws"]["ok"])
            self.assertTrue(checklist["onebot_ws_token"]["ok"])
            self.assertTrue(checklist["task_orchestrator"]["ok"])
            self.assertTrue(checklist["persistent_stores"]["ok"])
            self.assertIn("$env:SUPERBOT_API_TOKEN", body["token_commands"]["api_token"])
            self.assertIn("$env:SUPERBOT_ONEBOT_TOKEN", body["token_commands"]["onebot_token"])
            self.assertIn("sb run", body["commands"]["validate"])
            self.assertIn("--validate-config", body["commands"]["validate"])
            self.assertIn("sb run", body["commands"]["start"])
            self.assertIn("superbot-acceptance preflight", body["commands"]["preflight"])
            self.assertIn("--llm-provider", body["commands"]["validate"])
            self.assertIn("--llm-provider", body["commands"]["start"])
            self.assertIn("--llm-provider", body["commands"]["preflight"])
            self.assertEqual(body["summary"]["llm_provider_store"], str(config_dir / "llm-provider.json"))
            self.assertEqual(body["stores"]["llm_provider"]["path"], str(config_dir / "llm-provider.json"))
            self.assertIn(str(config_dir / "llm-provider.json"), body["commands"]["validate"])
            self.assertIn(str(config_dir / "llm-provider.json"), body["commands"]["start"])
            self.assertIn(str(config_dir / "llm-provider.json"), body["commands"]["preflight"])
            self.assertNotIn("secret-token", serialized)
            self.assertNotIn("ws-secret", serialized)
            self.assertNotIn("sk-llm-secret", serialized)
            self.assertNotIn("runtime-llm-secret", serialized)
            self.assertNotIn("?token=", serialized)

    def test_policy_onboarding_api_reports_owner_policy_ready_and_redacted(self):
        app = SuperBot()
        app.permission_policy.owners = {"20000", "10000"}
        app.permission_policy.high_risk_requires_owner = True
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        self.addCleanup(server.stop)
        assert server._httpd is not None
        base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(f"{base_url}/api/policies/onboarding", timeout=5)
        self.assertEqual(raised.exception.code, 401)

        request = urllib.request.Request(
            f"{base_url}/api/policies/onboarding",
            headers={"X-SuperBot-Token": "secret-token"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))

        serialized = json.dumps(body, ensure_ascii=False)
        self.assertTrue(body["ok"])
        self.assertTrue(body["ready"])
        self.assertIn("summary", body)
        self.assertIn("checklist", body)
        self.assertIn("owner_candidates", body)
        self.assertIn("current_policy", body)
        self.assertIn("next_steps", body)
        self.assertIn("10000", json.dumps(body["owner_candidates"], ensure_ascii=False))
        self.assertIn("20000", json.dumps(body["owner_candidates"], ensure_ascii=False))
        permissions = body["current_policy"]["permissions"]
        self.assertEqual(permissions["owners"], ["10000", "20000"])
        self.assertTrue(permissions["high_risk_requires_owner"])
        checklist = {item["id"]: item for item in body["checklist"]}
        self.assertTrue(checklist["owner_policy"]["ok"])
        self.assertEqual(checklist["owner_policy"]["status"], "pass")
        self.assertNotIn("secret-token", serialized)
        self.assertNotIn("?token=", serialized)

    def test_policy_onboarding_api_warns_when_owner_policy_is_missing(self):
        app = SuperBot()
        app.permission_policy.high_risk_requires_owner = True
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        self.addCleanup(server.stop)
        assert server._httpd is not None
        base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

        request = urllib.request.Request(
            f"{base_url}/api/policies/onboarding",
            headers={"X-SuperBot-Token": "secret-token"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))

        serialized = json.dumps(body, ensure_ascii=False)
        self.assertTrue(body["ok"])
        self.assertFalse(body["ready"])
        self.assertIn("summary", body)
        self.assertIn("checklist", body)
        self.assertIn("owner_candidates", body)
        self.assertIn("current_policy", body)
        self.assertIn("next_steps", body)
        self.assertEqual(body["current_policy"]["permissions"]["owners"], [])
        self.assertTrue(body["current_policy"]["permissions"]["high_risk_requires_owner"])
        checklist = {item["id"]: item for item in body["checklist"]}
        owner_policy = checklist["owner_policy"]
        self.assertFalse(owner_policy["ok"])
        self.assertIn(owner_policy["status"], {"fail", "warning"})
        self.assertIn(owner_policy["severity"], {"blocker", "warning"})
        self.assertTrue(str(owner_policy["next_action"]).strip())
        self.assertTrue(body["next_steps"])
        self.assertNotIn("secret-token", serialized)
        self.assertNotIn("?token=", serialized)

    def test_capability_onboarding_api_reports_enabled_capability_ready_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            config_dir.mkdir()
            capability_store = config_dir / "capabilities.json"
            capability_store.write_text("[]\n", encoding="utf-8")
            app = SuperBot()
            app.capability_index.add(
                CapabilityCard(
                    capability_id="yunzai.paint",
                    framework="yunzai",
                    adapter="test",
                    enabled=True,
                    risk_level="high",
                    permissions={"required": "owner"},
                )
            )
            app.capability_index.add(
                CapabilityCard(
                    capability_id="nonebot.echo",
                    framework="nonebot",
                    adapter="test",
                    enabled=False,
                    risk_level="low",
                )
            )
            app.scanner_registry.configure("yunzai", str(Path(tmp) / "Yunzai"), enabled=True)
            server = app.create_control_server(
                port=0,
                api_token="secret-token",
                capability_store_path=str(capability_store),
            )
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"{base_url}/api/capabilities/onboarding", timeout=5)
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"{base_url}/api/capabilities/onboarding",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            self.assertTrue(body["ok"])
            self.assertTrue(body["ready"])
            self.assertIn("summary", body)
            self.assertIn("checklist", body)
            self.assertIn("recommended_capabilities", body)
            self.assertIn("risk_summary", body)
            self.assertIn("frameworks", body)
            self.assertIn("store", body)
            self.assertIn("next_steps", body)
            checklist = {item["id"]: item for item in body["checklist"]}
            self.assertTrue(checklist["enabled_capability"]["ok"])
            self.assertEqual(checklist["enabled_capability"]["status"], "pass")
            self.assertGreaterEqual(body["summary"]["enabled"], 1)
            self.assertGreaterEqual(body["summary"]["total"], 2)
            self.assertGreaterEqual(body["risk_summary"]["high"], 1)
            self.assertGreaterEqual(body["risk_summary"]["owner_required"], 1)
            self.assertIn("yunzai.paint", json.dumps(body["recommended_capabilities"], ensure_ascii=False))
            self.assertEqual(body["store"]["path"], str(capability_store))
            self.assertNotIn("secret-token", serialized)
            self.assertNotIn("?token=", serialized)

    def test_capability_onboarding_api_warns_when_capabilities_are_all_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            config_dir.mkdir()
            capability_store = config_dir / "capabilities.json"
            capability_store.write_text("[]\n", encoding="utf-8")
            app = SuperBot()
            app.capability_index.add(
                CapabilityCard(
                    capability_id="yunzai.paint",
                    framework="yunzai",
                    adapter="test",
                    enabled=False,
                    risk_level="high",
                )
            )
            app.capability_index.add(
                CapabilityCard(
                    capability_id="nonebot.echo",
                    framework="nonebot",
                    adapter="test",
                    enabled=False,
                    risk_level="low",
                )
            )
            server = app.create_control_server(
                port=0,
                api_token="secret-token",
                capability_store_path=str(capability_store),
            )
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            request = urllib.request.Request(
                f"{base_url}/api/capabilities/onboarding",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            self.assertTrue(body["ok"])
            self.assertFalse(body["ready"])
            self.assertIn("summary", body)
            self.assertIn("checklist", body)
            self.assertIn("recommended_capabilities", body)
            self.assertIn("risk_summary", body)
            self.assertIn("frameworks", body)
            self.assertIn("store", body)
            self.assertIn("next_steps", body)
            checklist = {item["id"]: item for item in body["checklist"]}
            enabled_capability = checklist["enabled_capability"]
            self.assertFalse(enabled_capability["ok"])
            self.assertIn(enabled_capability["status"], {"fail", "warning"})
            self.assertIn(enabled_capability["severity"], {"blocker", "warning"})
            self.assertTrue(str(enabled_capability["next_action"]).strip())
            self.assertEqual(body["summary"]["enabled"], 0)
            self.assertGreaterEqual(body["summary"]["disabled"], 2)
            self.assertGreaterEqual(body["risk_summary"]["high"], 1)
            self.assertTrue(body["next_steps"])
            self.assertNotIn("secret-token", serialized)
            self.assertNotIn("?token=", serialized)

    def test_onebot_onboarding_api_is_token_protected_and_redacted(self):
        app = SuperBot()
        server = app.create_control_server(port=0, api_token="secret-token")
        server.onebot_ws_server = SimpleNamespace(
            host="127.0.0.1",
            port=4612,
            paths=("/onebot/v11/ws",),
            access_token="ws-secret",
        )
        server.start()
        self.addCleanup(server.stop)
        assert server._httpd is not None
        base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(f"{base_url}/api/onebot/onboarding", timeout=5)
        self.assertEqual(raised.exception.code, 401)

        request = urllib.request.Request(
            f"{base_url}/api/onebot/onboarding",
            headers={"X-SuperBot-Token": "secret-token"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))

        serialized = json.dumps(body, ensure_ascii=False)
        self.assertTrue(body["ok"])
        self.assertFalse(body["ready"])
        self.assertEqual(body["endpoint"]["local_url"], "ws://127.0.0.1:4612/onebot/v11/ws")
        self.assertTrue(body["token"]["required"])
        checklist = {item["id"]: item for item in body["checklist"]}
        self.assertTrue(checklist["reverse_ws_enabled"]["ok"])
        self.assertFalse(checklist["real_connection"]["ok"])
        self.assertIn("$env:SUPERBOT_ONEBOT_TOKEN", serialized)
        self.assertNotIn("secret-token", serialized)
        self.assertNotIn("ws-secret", serialized)

    def test_scanner_onboarding_api_summarizes_external_roots_without_scanning(self):
        with tempfile.TemporaryDirectory() as tmp:
            external_root = Path(tmp) / "Yunzai"
            (external_root / "plugins").mkdir(parents=True)
            app = SuperBot()
            app.scanner_registry.configure("yunzai", str(external_root), enabled=True)
            app.scanner_registry.configure("nonebot", str(Path.cwd()), enabled=True)
            app.capability_index.add(CapabilityCard(capability_id="yunzai.paint", framework="yunzai", adapter="test"))
            app.trace_log.record(
                "scanner",
                "scan_all_completed",
                results=[
                    {
                        "framework": "yunzai",
                        "scanned_plugins": 1,
                        "learned_capabilities": 1,
                    },
                    {
                        "framework": "nonebot",
                        "scanned_plugins": 0,
                        "learned_capabilities": 0,
                        "error": "missing root",
                    },
                ],
            )
            server = app.create_control_server(port=0, api_token="secret-token")
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"{base_url}/api/scanners/onboarding", timeout=5)
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"{base_url}/api/scanners/onboarding",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            self.assertTrue(body["ok"])
            self.assertTrue(body["ready"])
            self.assertIn("workspace_path", body)
            self.assertEqual(body["last_scan"]["total"], 2)
            self.assertEqual(body["last_scan"]["failed"], 1)
            self.assertEqual(body["summary"]["configured"], 2)
            self.assertEqual(body["summary"]["external_roots"], 1)
            by_framework = {item["framework"]: item for item in body["frameworks"]}
            self.assertTrue(by_framework["yunzai"]["external_production_root"])
            self.assertFalse(by_framework["nonebot"]["external_production_root"])
            self.assertTrue(by_framework["nonebot"]["root"]["inside_workspace"])
            self.assertEqual(by_framework["yunzai"]["capabilities"]["total"], 1)
            checklist = {item["id"]: item for item in body["checklist"]}
            self.assertTrue(checklist["external_framework_root"]["ok"])
            self.assertTrue(checklist["learned_capability"]["ok"])
            self.assertIn("scan-all", serialized)
            self.assertNotIn("secret-token", serialized)

    def test_artifacts_status_api_is_token_protected_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            acceptance_dir = config_dir / "acceptance"
            readiness_dir = config_dir / "readiness" / "20260607T010203Z"
            acceptance_dir.mkdir(parents=True)
            readiness_dir.mkdir(parents=True)
            (acceptance_dir / "preflight.json").write_text(
                json.dumps(
                    {
                        "ok": True,
                        "summary": {"failed": 0, "total": 1},
                        "api_key": "sk-test-secret",
                        "checks": [{"name": "preflight", "ok": True, "command": "--api-token secret-token"}],
                    }
                ),
                encoding="utf-8",
            )
            (readiness_dir / "readiness.json").write_text(
                json.dumps(
                    {
                        "ok": True,
                        "output_dir": str(readiness_dir),
                        "summary": {"passed": 1, "failed": 0, "skipped": 0, "total": 1},
                        "checks": [
                            {
                                "name": "unit_tests",
                                "ok": True,
                                "returncode": 0,
                                "command": "python -m unittest --api-token readiness-secret",
                                "stdout": str(readiness_dir / "logs" / "unit.stdout.txt"),
                                "stderr": str(readiness_dir / "logs" / "unit.stderr.txt"),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            app = SuperBot()
            app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
            server = app.create_control_server(
                port=0,
                api_token="secret-token",
                capability_store_path=str(config_dir / "capabilities.json"),
                policy_store_path=str(config_dir / "policies.json"),
                scanner_store_path=str(config_dir / "scanners.json"),
            )
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"{base_url}/api/artifacts/status", timeout=5)
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"{base_url}/api/artifacts/status",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            self.assertTrue(body["ok"])
            self.assertFalse(body["acceptance"]["ok"])
            self.assertEqual(body["readiness"]["latest"]["summary"]["passed"], 1)
            file_by_name = {item["name"]: item for item in body["acceptance"]["files"]}
            self.assertTrue(file_by_name["preflight"]["exists"])
            self.assertIn("preflight", serialized)
            self.assertNotIn("sk-test-secret", serialized)
            self.assertNotIn("secret-token", serialized)
            self.assertNotIn("readiness-secret", serialized)

    def test_llm_provider_api_saves_redacted_config_and_refreshes_orchestrator(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = SuperBot()
            app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
            app.enable_task_orchestrator()
            store = Path(tmp) / "llm-provider.json"
            server = app.create_control_server(port=0, api_token="secret-token", llm_provider_store_path=str(store))
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

            payload = {
                "type": "openai_compatible",
                "name": "Akiyo",
                "api_base": "https://api.akiyo.fun/v1",
                "api_key": "sk-test-secret",
                "model": "gpt-5.5",
                "timeout": 12,
                "json_mode": True,
            }
            request = urllib.request.Request(
                f"{base_url}/api/llm/provider",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-SuperBot-Token": "secret-token"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            self.assertTrue(body["configured"])
            self.assertEqual(body["provider"]["api_base"], "https://api.akiyo.fun/v1")
            self.assertEqual(body["provider"]["model"], "gpt-5.5")
            self.assertTrue(body["provider"]["json_mode"])
            self.assertTrue(body["provider"]["api_key_configured"])
            self.assertNotIn("sk-test-secret", json.dumps(body))
            saved = json.loads(store.read_text(encoding="utf-8"))
            self.assertEqual(saved["provider"]["api_key"], "sk-test-secret")
            self.assertTrue(saved["provider"]["json_mode"])
            self.assertEqual(app.config["llm_model"], "gpt-5.5")
            self.assertTrue(app.config["llm_json_mode"])
            self.assertIsInstance(app._task_orchestrator.trigger_gate.decision_provider, OpenAICompatibleDecisionProvider)

    def test_llm_provider_test_api_posts_to_model_and_redacts_response(self):
        received: list[dict] = []
        model_server = _start_openai_chat_server(
            received,
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "should_call": True,
                                    "target_capability": "image.draw",
                                    "arguments": {
                                        "prompt": "cat",
                                        "api_key": "argument-secret",
                                    },
                                    "confidence": 0.9,
                                    "reason": "provider_selected",
                                }
                            )
                        }
                    }
                ]
            },
        )
        self.addCleanup(model_server.server_close)
        self.addCleanup(model_server.shutdown)
        app = SuperBot(
            config={
                "llm_provider_type": "openai_compatible",
                "llm_provider_name": "local-test",
                "llm_api_base": f"http://127.0.0.1:{model_server.server_port}/v1",
                "llm_api_key": "model-secret",
                "llm_model": "gpt-test",
            }
        )
        app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
        app.enable_task_orchestrator()
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        self.addCleanup(server.stop)
        assert server._httpd is not None
        base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

        request = urllib.request.Request(
            f"{base_url}/api/llm/provider/test",
            data=json.dumps({"message": "superbot draw cat"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-SuperBot-Token": "secret-token"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
        traces_request = urllib.request.Request(
            f"{base_url}/api/traces",
            headers={"X-SuperBot-Token": "secret-token"},
        )
        with urllib.request.urlopen(traces_request, timeout=5) as response:
            traces = json.loads(response.read().decode("utf-8"))

        serialized = json.dumps(body, ensure_ascii=False)
        serialized_traces = json.dumps(traces, ensure_ascii=False)
        self.assertTrue(body["ok"])
        self.assertEqual(body["capabilities_sent"], 1)
        self.assertTrue(body["task_orchestrator_enabled"])
        self.assertTrue(body["decision"]["returned"])
        self.assertEqual(body["decision"]["target_capability"], "image.draw")
        self.assertEqual(body["decision"]["arguments"]["prompt"], "cat")
        self.assertEqual(body["decision"]["arguments"]["api_key"], "<redacted>")
        self.assertEqual(received[0]["path"], "/v1/chat/completions")
        self.assertEqual(received[0]["headers"]["authorization"], "Bearer model-secret")
        self.assertEqual(received[0]["payload"]["model"], "gpt-test")
        self.assertNotIn("model-secret", serialized)
        self.assertNotIn("argument-secret", serialized)
        self.assertNotIn("secret-token", serialized)
        self.assertNotIn("argument-secret", serialized_traces)

    def test_llm_provider_api_clears_api_key_without_clearing_provider_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = SuperBot()
            app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
            app.enable_task_orchestrator()
            store = Path(tmp) / "llm-provider.json"
            server = app.create_control_server(port=0, api_token="secret-token", llm_provider_store_path=str(store))
            server.start()
            self.addCleanup(server.stop)
            assert server._httpd is not None
            base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"
            headers = {"Content-Type": "application/json", "X-SuperBot-Token": "secret-token"}

            save_request = urllib.request.Request(
                f"{base_url}/api/llm/provider",
                data=json.dumps(
                    {
                        "type": "openai_compatible",
                        "name": "Akiyo",
                        "api_base": "https://api.akiyo.fun/v1",
                        "api_key": "sk-test-secret",
                        "model": "gpt-5.5",
                        "timeout": 12,
                        "json_mode": True,
                    }
                ).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(save_request, timeout=5) as response:
                saved_body = json.loads(response.read().decode("utf-8"))
            self.assertTrue(saved_body["provider"]["api_key_configured"])
            self.assertIsInstance(
                app._task_orchestrator.trigger_gate.decision_provider,
                OpenAICompatibleDecisionProvider,
            )

            clear_request = urllib.request.Request(
                f"{base_url}/api/llm/provider",
                data=json.dumps({"type": "openai_compatible", "clear_api_key": True}).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(clear_request, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))

            serialized = json.dumps(body, ensure_ascii=False)
            saved = json.loads(store.read_text(encoding="utf-8"))
            self.assertFalse(body["configured"])
            self.assertFalse(body["provider"]["valid"])
            self.assertEqual(body["provider"]["missing_fields"], ["api_key"])
            self.assertEqual(body["provider"]["api_base"], "https://api.akiyo.fun/v1")
            self.assertEqual(body["provider"]["model"], "gpt-5.5")
            self.assertTrue(body["provider"]["json_mode"])
            self.assertFalse(body["provider"]["api_key_configured"])
            self.assertEqual(saved["provider"]["api_base"], "https://api.akiyo.fun/v1")
            self.assertEqual(saved["provider"]["model"], "gpt-5.5")
            self.assertTrue(saved["provider"]["json_mode"])
            self.assertEqual(saved["provider"]["api_key"], "")
            self.assertNotIn("llm_api_key", app.config)
            self.assertEqual(app.config["llm_model"], "gpt-5.5")
            self.assertIsNone(app._task_orchestrator.trigger_gate.decision_provider)
            self.assertNotIn("sk-test-secret", serialized)
            self.assertNotIn("sk-test-secret", store.read_text(encoding="utf-8"))

    def test_llm_provider_api_marks_partial_config_incomplete(self):
        app = SuperBot(
            config={
                "llm_provider_type": "openai_compatible",
                "llm_api_base": "https://api.akiyo.fun/v1",
            }
        )
        server = app.create_control_server(port=0)
        server.start()
        self.addCleanup(server.stop)
        assert server._httpd is not None
        base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"

        with urllib.request.urlopen(f"{base_url}/api/llm/provider", timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
        with urllib.request.urlopen(f"{base_url}/api/status", timeout=5) as response:
            status = json.loads(response.read().decode("utf-8"))

        self.assertFalse(body["configured"])
        self.assertFalse(body["provider"]["valid"])
        self.assertEqual(body["provider"]["missing_fields"], ["api_key", "model"])
        self.assertFalse(status["app"]["llm_decision_provider_configured"])

    def test_llm_provider_acceptance_requires_current_successful_test(self):
        app = SuperBot(
            config={
                "llm_provider_type": "openai_compatible",
                "llm_provider_name": "Akiyo",
                "llm_api_base": "https://api.akiyo.fun/v1",
                "llm_api_key": "sk-test-secret",
                "llm_model": "gpt-5.5",
            }
        )
        app.enable_task_orchestrator()
        app.trace_log.record(
            "control",
            "llm_provider_test_completed",
            provider_type="openai_compatible",
            model="old-model",
            decision={"returned": True, "should_call": False},
        )
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        self.addCleanup(server.stop)
        assert server._httpd is not None
        base_url = f"http://127.0.0.1:{server._httpd.server_address[1]}"
        headers = {"X-SuperBot-Token": "secret-token"}

        request = urllib.request.Request(f"{base_url}/api/llm/provider", headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            provider_body = json.loads(response.read().decode("utf-8"))
        self.assertIsNone(provider_body["last_test"])

        request = urllib.request.Request(f"{base_url}/api/acceptance/status", headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
        checklist = {item["id"]: item for item in body["checklist"]}
        self.assertFalse(checklist["llm_provider"]["ok"])
        self.assertIn("测试模型", checklist["llm_provider"]["next_action"])

        app.trace_log.record(
            "control",
            "llm_provider_test_completed",
            provider_type="openai_compatible",
            model="gpt-5.5",
            decision={"returned": True, "should_call": False},
        )
        request = urllib.request.Request(f"{base_url}/api/llm/provider", headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            provider_body = json.loads(response.read().decode("utf-8"))
        self.assertEqual(provider_body["last_test"]["model"], "gpt-5.5")
        self.assertTrue(provider_body["last_test"]["decision_returned"])

        request = urllib.request.Request(f"{base_url}/api/acceptance/status", headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
        serialized = json.dumps(body, ensure_ascii=False)
        checklist = {item["id"]: item for item in body["checklist"]}
        self.assertTrue(checklist["llm_provider"]["ok"])
        self.assertNotIn("sk-test-secret", serialized)


if __name__ == "__main__":
    unittest.main()
