import unittest
import tempfile
import urllib.error
import urllib.request
import asyncio
import contextlib
import importlib
import io
import json
import os
import pkgutil
import socket
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace

from superbot import (
    CapabilityCard,
    CapabilityIndex,
    ConfirmationStore,
    LLMDispatchDecision,
    Message,
    MessageEvent,
    PluginManager,
    SuperBot,
    TaskOrchestrator,
    TriggerGate,
)
from superbot.plugins import DEFAULT_MANAGER
from superbot.adapters.onebot.v11 import (
    DEFAULT_ONEBOT_V11_WS_PATH,
    DEFAULT_ONEBOT_V11_WS_PATHS,
    DEFAULT_ONEBOT_V11_WS_PORT,
    OneBotV11Adapter,
    OneBotV11ApiClient,
    OneBotV11ApiError,
    OneBotV11Connection,
    OneBotV11ReverseWSServer,
)
from superbot.audit import TraceLog
from superbot.bridges import CapabilityCall, MessageCommandBridge, OneBotMessageCommandExecutor, YunzaiBridge
from superbot.capabilities import PermissionPolicy, PermissionSubject
from superbot.control import ControlServer
from superbot.control.__main__ import build_parser, create_runtime, main as control_main, scan_configured, validation_payload
import superbot.control.__main__ as control_cli
import superbot.control.production_acceptance as production_acceptance
import superbot.control.smoke as control_smoke
import superbot.control.server as control_server_module
from superbot.delivery import DeliveryContext, DeliveryPolicyResolver
from superbot.learning import SourceLearner
from superbot.scanners import AstrBotScanner, GSUIDScanner, KiviBotScanner, KoishiScanner, NoneBotScanner, ScannerRegistry, YunzaiScanner
import superbot.scanners.registry as scanner_registry_module
from superbot.utils import atomic_write_text


class CoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_command_dispatch_sets_state_and_blocks_lower_handlers(self):
        calls = []
        manager = PluginManager()

        @manager.on_command("ping")
        async def ping(bot, event):
            calls.append(("ping", event.state["command_arg"]))

        @manager.on_message(priority=20)
        async def echo(bot, event):
            calls.append(("echo", event.message.plain_text))

        app = SuperBot(plugin_manager=manager)
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        bot = adapter.get_bot("10000")
        event = MessageEvent(type="message", detail_type="private", user_id="20000", message=Message("/ping hello"))

        await app.handle_event(bot, event)

        self.assertEqual(calls, [("ping", "hello")])

    async def test_command_registration_accepts_string_alias_and_rejects_invalid_names(self):
        calls = []
        manager = PluginManager()

        @manager.on_command("ping", aliases="pong")
        async def ping(bot, event):
            calls.append((event.state["command"], event.state["command_arg"]))

        with self.assertRaisesRegex(ValueError, "command names must not be empty"):
            manager.on_command("")
        with self.assertRaisesRegex(ValueError, "command names must not be empty"):
            manager.on_command("ping", aliases=[""])
        with self.assertRaisesRegex(ValueError, "command names must be strings"):
            manager.on_command("ping", aliases=[123])
        with self.assertRaisesRegex(ValueError, "command prefixes must be strings"):
            manager.on_command("ping", prefixes=[1])

        app = SuperBot(plugin_manager=manager)
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        await app.handle_event(
            adapter.get_bot("10000"),
            MessageEvent(type="message", detail_type="private", user_id="20000", message=Message("/pong hello")),
        )

        self.assertEqual(calls, [("pong", "hello")])

    async def test_app_records_dispatch_handler_errors_before_propagating(self):
        manager = PluginManager()

        @manager.on_message(name="broken-run")
        async def broken_handler(bot, event):
            raise RuntimeError("boom")

        app = SuperBot(plugin_manager=manager)
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        event = MessageEvent(type="message", detail_type="private", user_id="20000", message=Message("hello"))

        with self.assertRaisesRegex(RuntimeError, "boom"):
            await app.handle_event(adapter.get_bot("10000"), event)

        trace = app.trace_log.to_list()[-1]
        self.assertEqual(trace["stage"], "dispatch")
        self.assertEqual(trace["message"], "handler_failed")
        self.assertEqual(trace["data"]["handler"], "broken-run")
        self.assertEqual(trace["data"]["phase"], "run")
        self.assertEqual(trace["data"]["exception_type"], "RuntimeError")

    async def test_app_records_dispatch_rule_errors_before_propagating(self):
        manager = PluginManager()

        async def broken_rule(bot, event):
            raise ValueError("bad rule")

        @manager.on_message(rule=broken_rule, name="broken-rule")
        async def should_not_run(bot, event):
            raise AssertionError("handler should not run")

        app = SuperBot(plugin_manager=manager)
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        event = MessageEvent(type="message", detail_type="private", user_id="20000", message=Message("hello"))

        with self.assertRaisesRegex(ValueError, "bad rule"):
            await app.handle_event(adapter.get_bot("10000"), event)

        trace = app.trace_log.to_list()[-1]
        self.assertEqual(trace["stage"], "dispatch")
        self.assertEqual(trace["message"], "handler_failed")
        self.assertEqual(trace["data"]["handler"], "broken-rule")
        self.assertEqual(trace["data"]["phase"], "match")
        self.assertEqual(trace["data"]["exception_type"], "ValueError")

    async def test_default_plugin_manager_is_copied_per_app(self):
        original_handlers = list(DEFAULT_MANAGER.handlers)
        calls = []
        try:
            DEFAULT_MANAGER.handlers.clear()

            @DEFAULT_MANAGER.on_message()
            async def global_handler(bot, event):
                calls.append(event.message.plain_text)

            app = SuperBot()
            DEFAULT_MANAGER.handlers.clear()
            adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
            await app.handle_event(
                adapter.get_bot("10000"),
                MessageEvent(type="message", detail_type="private", user_id="20000", message=Message("copied")),
            )

            self.assertEqual(calls, ["copied"])
            self.assertEqual(DEFAULT_MANAGER.handlers, [])
        finally:
            DEFAULT_MANAGER.handlers[:] = original_handlers

    async def test_enable_task_orchestrator_does_not_leak_into_default_manager(self):
        original_handlers = list(DEFAULT_MANAGER.handlers)
        try:
            DEFAULT_MANAGER.handlers.clear()
            app = SuperBot()
            app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
            app.enable_task_orchestrator()

            self.assertFalse(any(handler.name == "superbot:task_orchestrator" for handler in DEFAULT_MANAGER.handlers))
            self.assertTrue(any(handler.name == "superbot:task_orchestrator" for handler in app.plugin_manager.handlers))

            second = SuperBot()
            self.assertFalse(any(handler.name == "superbot:task_orchestrator" for handler in second.plugin_manager.handlers))
        finally:
            DEFAULT_MANAGER.handlers[:] = original_handlers

    async def test_onebot_message_event_and_send(self):
        calls = []

        async def api_client(bot, action, params):
            calls.append((bot.self_id, action, params))
            return {"ok": True}

        manager = PluginManager()

        @manager.on_message()
        async def handle(bot, event):
            self.assertEqual(event.message.plain_text, "hello")
            await bot.send(event, "world")

        app = SuperBot(plugin_manager=manager)
        app.register_adapter(OneBotV11Adapter(api_client=api_client))

        event = await app.feed_event(
            "onebot.v11",
            {
                "time": 1710000000,
                "self_id": 10000,
                "post_type": "message",
                "message_type": "group",
                "message_id": 123,
                "group_id": 30000,
                "user_id": 20000,
                "message": [{"type": "text", "data": {"text": "hello"}}],
                "raw_message": "hello",
            },
        )

        self.assertEqual(event.adapter_name, "onebot.v11")
        self.assertEqual(
            calls,
            [
                (
                    "10000",
                    "send_group_msg",
                    {"message": [{"type": "text", "data": {"text": "world"}}], "group_id": 30000},
                )
            ],
        )

    async def test_onebot_event_and_bot_self_ids_are_trimmed(self):
        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))

        spaced = adapter.get_bot(" 10000 ")
        trimmed = adapter.get_bot("10000")
        event = await app.feed_event(
            "onebot.v11",
            {
                "post_type": "message",
                "message_type": "private",
                "self_id": " 10000 ",
                "user_id": " 20000 ",
                "group_id": "   ",
                "message_id": " 300 ",
                "message": "hello",
                "raw_message": "hello",
            },
        )

        self.assertIs(spaced, trimmed)
        self.assertEqual(trimmed.self_id, "10000")
        self.assertEqual(event.self_id, "10000")
        self.assertEqual(event.user_id, "20000")
        self.assertIsNone(event.group_id)
        self.assertEqual(event.message_id, "300")

    async def test_onebot_message_normalization_tolerates_sparse_segments(self):
        app = SuperBot()
        app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))

        empty = await app.feed_event(
            "onebot.v11",
            {"post_type": "message", "message_type": "private", "self_id": 10000, "user_id": 20000, "message": None},
        )
        self.assertEqual(empty.message.plain_text, "")

        single = await app.feed_event(
            "onebot.v11",
            {
                "post_type": "message",
                "message_type": "private",
                "self_id": 10000,
                "user_id": 20000,
                "message": {"type": "text", "data": {"text": "single"}},
            },
        )
        self.assertEqual(single.message.plain_text, "single")

        mixed = await app.feed_event(
            "onebot.v11",
            {
                "post_type": "message",
                "message_type": "private",
                "self_id": 10000,
                "user_id": 20000,
                "message": [{"type": "text", "data": {"text": "ok"}}, 123],
            },
        )
        self.assertEqual(mixed.message.plain_text, "ok123")

    async def test_trigger_gate_prefix_and_conservative_inline_confirmation(self):
        index = CapabilityIndex(
            [
                CapabilityCard(
                    capability_id="image.draw",
                    framework="yunzai",
                    adapter="yunzai.source",
                    commands=["#bnn {prompt}"],
                    natural_language_triggers=["画图", "画一只", "绘图"],
                )
            ]
        )
        gate = TriggerGate(index)

        prefix_decision = gate.evaluate_text("菲比 帮我画图 小猫", session_id="s1")
        self.assertTrue(prefix_decision.should_call)
        self.assertFalse(prefix_decision.confirmation_required)
        self.assertEqual(prefix_decision.target_capability, "image.draw")
        self.assertEqual(prefix_decision.arguments["prompt"], "小猫")

        inline_decision = gate.evaluate_text("我想让菲比帮我画图 小狗", session_id="s2")
        self.assertTrue(inline_decision.should_call)
        self.assertTrue(inline_decision.confirmation_required)

        confirmed = gate.confirmation_store.consume_if_confirmed("s2", "去执行")
        self.assertIsNotNone(confirmed)
        self.assertTrue(confirmed.should_call)
        self.assertFalse(confirmed.confirmation_required)

        ordinary = gate.evaluate_text("我今天看到菲比这个名字", session_id="s3")
        self.assertFalse(ordinary.should_call)

    async def test_trigger_gate_honors_capability_confirmation_policy(self):
        index = CapabilityIndex(
            [
                CapabilityCard(
                    capability_id="image.draw",
                    framework="yunzai",
                    adapter="yunzai.source",
                    commands=["#bnn {prompt}"],
                    natural_language_triggers=["画图"],
                    confirmation_policy="always",
                ),
                CapabilityCard(
                    capability_id="music.play",
                    framework="yunzai",
                    adapter="yunzai.source",
                    commands=["#song {prompt}"],
                    natural_language_triggers=["点歌"],
                    confirmation_policy="never",
                ),
            ]
        )
        gate = TriggerGate(index)

        prefix_decision = gate.evaluate_text("菲比 画图 小猫", session_id="s1")
        self.assertTrue(prefix_decision.should_call)
        self.assertTrue(prefix_decision.confirmation_required)
        self.assertEqual(prefix_decision.reason, "confirmation_policy_required")
        self.assertIsNotNone(gate.confirmation_store.get("s1"))

        inline_decision = gate.evaluate_text("我想让菲比点歌 晴天", session_id="s2")
        self.assertTrue(inline_decision.should_call)
        self.assertFalse(inline_decision.confirmation_required)
        self.assertIsNone(gate.confirmation_store.get("s2"))

    async def test_confirmation_requires_reference_when_message_id_is_known(self):
        index = CapabilityIndex(
            [
                CapabilityCard(
                    capability_id="image.draw",
                    framework="yunzai",
                    adapter="yunzai.source",
                    commands=["#bnn {prompt}"],
                    natural_language_triggers=["画图"],
                )
            ]
        )
        gate = TriggerGate(index)
        event = MessageEvent(
            type="message",
            detail_type="group",
            user_id="20000",
            group_id="30000",
            message=Message("我想让菲比画图 小狗"),
        )
        decision = gate.evaluate_event(event)
        self.assertTrue(decision.confirmation_required)
        pending = gate.confirmation_store.get(event.get_session_id())
        assert pending is not None
        pending.reference_message_id = "abc"

        no_ref = gate.evaluate_event(
            MessageEvent(
                type="message",
                detail_type="group",
                user_id="20000",
                group_id="30000",
                message=Message("去执行"),
            )
        )
        self.assertEqual(no_ref.reason, "confirmation_reference_required")

        with_ref = gate.evaluate_event(
            MessageEvent(
                type="message",
                detail_type="group",
                user_id="20000",
                group_id="30000",
                message=Message("去执行"),
                raw={"reply_message_id": "abc"},
            )
        )
        self.assertTrue(with_ref.should_call)
        self.assertFalse(with_ref.confirmation_required)

    async def test_confirmation_store_expires_pending_decisions(self):
        store = ConfirmationStore(ttl_seconds=0)
        store.put(
            "s1",
            LLMDispatchDecision(should_call=True, target_capability="image.draw"),
            prompt="confirm?",
        )

        self.assertIsNone(store.get("s1"))
        self.assertIsNone(store.consume_if_confirmed("s1", "去执行"))

    async def test_confirmation_store_matches_short_english_words_by_token(self):
        store = ConfirmationStore()
        store.put(
            "s1",
            LLMDispatchDecision(should_call=True, target_capability="image.draw", confirmation_required=True),
            prompt="confirm?",
        )

        self.assertIsNone(store.consume_if_confirmed("s1", "maybe later"))
        self.assertIsNotNone(store.get("s1"))
        self.assertIsNone(store.consume_if_confirmed("s1", "none of that"))
        self.assertIsNotNone(store.get("s1"))

        accepted = store.consume_if_confirmed("s1", "yes")

        self.assertIsNotNone(accepted)
        assert accepted is not None
        self.assertTrue(accepted.should_call)
        self.assertFalse(accepted.confirmation_required)

        store.put(
            "s2",
            LLMDispatchDecision(should_call=True, target_capability="image.draw", confirmation_required=True),
            prompt="confirm?",
        )

        cancelled = store.consume_if_confirmed("s2", "no")

        self.assertIsNotNone(cancelled)
        assert cancelled is not None
        self.assertFalse(cancelled.should_call)
        self.assertEqual(cancelled.reason, "confirmation_cancelled")

    async def test_confirmation_store_returns_decision_copy(self):
        decision = LLMDispatchDecision(
            should_call=True,
            target_capability="image.draw",
            arguments={"prompt": "小猫"},
            confirmation_required=True,
        )
        store = ConfirmationStore()
        store.put("s1", decision, prompt="confirm?")

        accepted = store.consume_if_confirmed("s1", "去执行")

        self.assertIsNotNone(accepted)
        assert accepted is not None
        self.assertIsNot(accepted, decision)
        self.assertTrue(decision.confirmation_required)
        self.assertEqual(decision.reason, "")
        self.assertFalse(accepted.confirmation_required)
        self.assertEqual(accepted.reason, "confirmation_accepted")

    async def test_yunzai_scan_learn_and_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text(
                "export class Paint extends plugin { constructor(){ super({ name:'paint', reg: '^#bnn(.*)$' }) } }",
                encoding="utf-8",
            )

            scanned = YunzaiScanner(root).scan()
            self.assertEqual(len(scanned), 1)
            card = SourceLearner().learn(scanned[0])[0]
            self.assertEqual(card.capability_id, "yunzai.paint.image.draw")
            self.assertEqual(card.metadata["capability_kind"], "image.draw")
            self.assertIn("image.draw", card.metadata["aliases"])
            self.assertTrue(card.enabled)

            result = YunzaiBridge().build(CapabilityCall(card=card, arguments={"prompt": "一只小猫"}))
            self.assertEqual(result.payload["command"], "#bnn 一只小猫")
            self.assertTrue(result.expects_result)

    def test_atomic_write_text_replaces_file_without_temp_leftovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"

            atomic_write_text(path, '{"version": 1}\n')
            atomic_write_text(path, '{"version": 2}\n')

            self.assertEqual(path.read_text(encoding="utf-8"), '{"version": 2}\n')
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_trace_log_prunes_and_returns_snapshots(self):
        log = TraceLog(max_entries=2)
        log.record("dispatch", "one")
        log.record("dispatch", "two")
        snapshot = log.list()

        log.record("dispatch", "three")

        self.assertEqual([entry.message for entry in log.list()], ["two", "three"])
        self.assertEqual([entry.message for entry in snapshot], ["one", "two"])

    def test_capability_and_scanner_dicts_make_extension_data_json_safe(self):
        created = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        card = CapabilityCard(
            capability_id="image.draw",
            framework="yunzai",
            adapter="yunzai.source",
            arguments_schema={"created": created, "ids": {3, 1}},
            metadata={Path("plugins") / "paint": {"tags": {"beta", "alpha"}}, "bad_float": float("nan")},
        )

        payload = card.to_dict()

        self.assertEqual(payload["arguments_schema"]["created"], "2026-01-02T03:04:05+00:00")
        self.assertEqual(payload["arguments_schema"]["ids"], [1, 3])
        self.assertEqual(payload["metadata"][str(Path("plugins") / "paint")]["tags"], ["alpha", "beta"])
        self.assertEqual(payload["metadata"]["bad_float"], "nan")
        json.dumps(payload, ensure_ascii=False, allow_nan=False)

        registry = ScannerRegistry(CapabilityIndex())
        scanner = registry.configure("yunzai", ".", metadata={"root": Path("plugins") / "paint"})
        scanner_payload = scanner.to_dict()

        self.assertEqual(scanner_payload["metadata"]["root"], str(Path("plugins") / "paint"))
        json.dumps(scanner_payload, ensure_ascii=False, allow_nan=False)

    async def test_onebot_connection_registry_routes_by_self_id(self):
        class FakeWebSocket:
            def __init__(self):
                self.sent = []
                self.closed = False

            async def send(self, text):
                self.sent.append(text)

            async def close(self):
                self.closed = True

        adapter = OneBotV11Adapter()
        app = SuperBot()
        app.register_adapter(adapter)

        old_ws = FakeWebSocket()
        new_ws = FakeWebSocket()
        old = OneBotV11Connection(old_ws, self_id="10000")
        new = OneBotV11Connection(new_ws, self_id="10000")
        await adapter.connection_registry.register(old)
        await adapter.connection_registry.register(new)

        self.assertTrue(old_ws.closed)
        self.assertIs(adapter.connection_registry.get("10000"), new)

        bot = adapter.get_bot("10000")
        call_task = asyncio.create_task(bot.call_api("send_private_msg", user_id=20000, message=[]))
        await self._spin()
        self.assertEqual(len(new_ws.sent), 1)
        self.assertIn('"action": "send_private_msg"', new_ws.sent[0])

        echo = json.loads(new_ws.sent[0])["echo"]
        self.assertTrue(new.resolve_response({"status": "ok", "retcode": 0, "data": {}, "echo": echo}))
        response = await call_task
        self.assertEqual(response["status"], "ok")

    async def test_onebot_connection_registry_removes_stale_self_id_aliases(self):
        class FakeWebSocket:
            async def send(self, text):
                del text

        adapter = OneBotV11Adapter()
        app = SuperBot()
        app.register_adapter(adapter)
        connection = OneBotV11Connection(FakeWebSocket(), self_id="10000")

        await adapter.connection_registry.register(connection)
        await adapter.connection_registry.register(connection, self_id="20000")

        self.assertIsNone(adapter.connection_registry.get("10000"))
        self.assertIs(adapter.connection_registry.get("20000"), connection)
        self.assertEqual([item["self_id"] for item in adapter.connection_registry.snapshot()], ["20000"])

    async def test_onebot_connection_registry_trims_self_ids(self):
        class FakeWebSocket:
            async def send(self, text):
                del text

            async def close(self):
                pass

        adapter = OneBotV11Adapter()
        connection = OneBotV11Connection(FakeWebSocket(), self_id=" 10000 ")

        await adapter.connection_registry.register(connection)

        self.assertEqual(connection.self_id, "10000")
        self.assertIs(adapter.connection_registry.get(" 10000 "), connection)
        self.assertEqual(adapter.connection_registry.snapshot()[0]["self_id"], "10000")

        await adapter.connection_registry.unregister(" 10000 ", connection)

        self.assertEqual(adapter.connection_registry.snapshot(), [])

    async def test_onebot_connection_registry_rejects_blank_self_id(self):
        class FakeWebSocket:
            async def send(self, text):
                del text

            async def close(self):
                pass

        adapter = OneBotV11Adapter()
        connection = OneBotV11Connection(FakeWebSocket(), self_id="   ")

        self.assertIsNone(connection.self_id)
        with self.assertRaisesRegex(ValueError, "self_id is required"):
            await adapter.connection_registry.register(connection)

    async def test_onebot_reconnect_fails_pending_calls_on_old_connection(self):
        class FakeWebSocket:
            def __init__(self):
                self.sent = []
                self.closed = False

            async def send(self, text):
                self.sent.append(text)

            async def close(self):
                self.closed = True

        adapter = OneBotV11Adapter()
        app = SuperBot()
        app.register_adapter(adapter)

        old_ws = FakeWebSocket()
        new_ws = FakeWebSocket()
        old = OneBotV11Connection(old_ws, self_id="10000")
        new = OneBotV11Connection(new_ws, self_id="10000")
        await adapter.connection_registry.register(old)

        bot = adapter.get_bot("10000")
        call_task = asyncio.create_task(bot.call_api("send_private_msg", user_id=20000, message=[]))
        await self._spin()
        self.assertEqual(len(old_ws.sent), 1)

        await adapter.connection_registry.register(new)

        self.assertTrue(old_ws.closed)
        with self.assertRaises(ConnectionError):
            await call_task

    async def test_onebot_disconnect_fails_pending_calls_on_current_connection(self):
        class ControlledWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
                self.remote_address = ("127.0.0.1", 12345)
                self.sent = []
                self.disconnect = asyncio.Event()

            async def send(self, text):
                self.sent.append(text)

            def __aiter__(self):
                return self

            async def __anext__(self):
                await self.disconnect.wait()
                raise StopAsyncIteration

            async def close(self, code=None, reason=None):
                self.disconnect.set()

        adapter = OneBotV11Adapter()
        app = SuperBot()
        app.register_adapter(adapter)
        server = OneBotV11ReverseWSServer(adapter)
        websocket = ControlledWebSocket()

        handle_task = asyncio.create_task(server._handle(websocket))
        await self._spin()
        connection = adapter.connection_registry.get("10000")
        self.assertIsNotNone(connection)

        bot = adapter.get_bot("10000")
        call_task = asyncio.create_task(bot.call_api("send_private_msg", user_id=20000, message=[]))
        await self._spin()
        self.assertEqual(len(websocket.sent), 1)
        self.assertEqual(connection.snapshot()["pending_api_calls"], 1)

        websocket.disconnect.set()
        await handle_task

        with self.assertRaises(ConnectionError):
            await call_task
        self.assertEqual(connection.snapshot()["pending_api_calls"], 0)
        self.assertIsNone(adapter.connection_registry.get("10000"))

    async def test_onebot_api_client_raises_on_failed_response(self):
        class FakeWebSocket:
            def __init__(self):
                self.sent = []

            async def send(self, text):
                self.sent.append(text)

        adapter = OneBotV11Adapter()
        app = SuperBot()
        app.register_adapter(adapter)
        connection = OneBotV11Connection(FakeWebSocket(), self_id="10000")
        await adapter.connection_registry.register(connection)

        bot = adapter.get_bot("10000")
        call_task = asyncio.create_task(bot.call_api("send_private_msg", user_id=20000, message=[]))
        await self._spin()
        echo = json.loads(connection.websocket.sent[0])["echo"]
        self.assertTrue(
            connection.resolve_response(
                {
                    "status": "failed",
                    "retcode": 1400,
                    "message": "bad request",
                    "echo": echo,
                }
            )
        )

        with self.assertRaises(OneBotV11ApiError) as raised:
            await call_task
        self.assertIn("send_private_msg failed: bad request", str(raised.exception))

    async def test_onebot_api_client_rejects_non_object_response(self):
        class FakeConnection:
            async def call_api(self, action, params):
                del action, params
                return ["bad"]

        registry = SimpleNamespace(get=lambda self_id: FakeConnection())
        api_client = OneBotV11ApiClient(registry)
        bot = SimpleNamespace(self_id="10000")

        with self.assertRaises(OneBotV11ApiError) as raised:
            await api_client.call(bot, "send_private_msg", {"user_id": 20000, "message": []})
        self.assertIn("non-object response", str(raised.exception))

    async def test_onebot_api_client_tolerates_string_zero_retcode_and_rejects_string_nonzero_retcode(self):
        class FakeWebSocket:
            def __init__(self):
                self.sent = []

            async def send(self, text):
                self.sent.append(text)

        adapter = OneBotV11Adapter()
        app = SuperBot()
        app.register_adapter(adapter)
        connection = OneBotV11Connection(FakeWebSocket(), self_id="10000")
        await adapter.connection_registry.register(connection)
        bot = adapter.get_bot("10000")

        ok_task = asyncio.create_task(bot.call_api("send_private_msg", user_id=20000, message=[]))
        await self._spin()
        ok_echo = json.loads(connection.websocket.sent[0])["echo"]
        self.assertTrue(connection.resolve_response({"status": "OK", "retcode": "0", "echo": ok_echo}))
        ok_response = await ok_task
        self.assertEqual(ok_response["retcode"], "0")

        failed_task = asyncio.create_task(bot.call_api("send_private_msg", user_id=20000, message=[]))
        await self._spin()
        failed_echo = json.loads(connection.websocket.sent[1])["echo"]
        self.assertTrue(connection.resolve_response({"status": "ok", "retcode": "1400", "echo": failed_echo}))
        with self.assertRaises(OneBotV11ApiError):
            await failed_task

    async def test_onebot_reverse_ws_accepts_new_websockets_request_shape(self):
        class RecordingAdapter(OneBotV11Adapter):
            def __init__(self):
                super().__init__()
                self.payloads = []
                self.saw_registered_connection = False

            async def handle_payload(self, payload):
                self.payloads.append(payload)
                self.saw_registered_connection = self.connection_registry.get("10000") is not None

        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter(
                    [
                        "{",
                        json.dumps(["not", "an", "object"]),
                        json.dumps({"post_type": "meta_event", "self_id": 10000}),
                    ]
                )
                self.closed = False

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                self.closed = True

        adapter = RecordingAdapter()
        server = OneBotV11ReverseWSServer(adapter)
        await server._handle(FakeWebSocket())

        self.assertEqual(adapter.payloads[0]["post_type"], "meta_event")
        self.assertTrue(adapter.saw_registered_connection)
        self.assertEqual(adapter.connection_registry.snapshot(), [])

    async def test_onebot_reverse_ws_default_port_matches_cli_and_docs(self):
        server = OneBotV11ReverseWSServer(OneBotV11Adapter())
        control_args = build_parser().parse_args(["--onebot-ws"])
        acceptance_args = production_acceptance.build_parser().parse_args(["commands"])

        self.assertEqual(DEFAULT_ONEBOT_V11_WS_PORT, 4612)
        self.assertEqual(DEFAULT_ONEBOT_V11_WS_PATH, "/onebot/v11/ws")
        self.assertIn(DEFAULT_ONEBOT_V11_WS_PATH, DEFAULT_ONEBOT_V11_WS_PATHS)
        self.assertEqual(server.port, DEFAULT_ONEBOT_V11_WS_PORT)
        self.assertEqual(server.paths, DEFAULT_ONEBOT_V11_WS_PATHS)
        self.assertEqual(control_args.onebot_port, DEFAULT_ONEBOT_V11_WS_PORT)
        self.assertEqual(acceptance_args.onebot_port, DEFAULT_ONEBOT_V11_WS_PORT)
        self.assertEqual(acceptance_args.onebot_path, DEFAULT_ONEBOT_V11_WS_PATH)
        self.assertEqual(control_server_module.DEFAULT_ONEBOT_WS_PORT, DEFAULT_ONEBOT_V11_WS_PORT)
        self.assertEqual(control_server_module.DEFAULT_ONEBOT_WS_PATH, DEFAULT_ONEBOT_V11_WS_PATH)

    async def test_onebot_reverse_ws_does_not_reregister_when_payload_self_id_type_differs(self):
        class CountingRegistry:
            def __init__(self, inner):
                self.inner = inner
                self.register_calls = []

            async def register(self, connection, self_id=None):
                self.register_calls.append(str(self_id if self_id is not None else connection.self_id))
                return await self.inner.register(connection, self_id)

            async def unregister(self, self_id, connection=None):
                return await self.inner.unregister(self_id, connection)

            def get(self, self_id):
                return self.inner.get(self_id)

            def snapshot(self):
                return self.inner.snapshot()

        class RecordingAdapter(OneBotV11Adapter):
            def __init__(self):
                super().__init__()
                self.connection_registry = CountingRegistry(self.connection_registry)
                self.payloads = []

            async def handle_payload(self, payload):
                self.payloads.append(payload)

        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter(
                    [
                        json.dumps({"post_type": "meta_event", "self_id": 10000}),
                        json.dumps({"post_type": "meta_event", "self_id": 10000}),
                    ]
                )

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                del code, reason

        adapter = RecordingAdapter()
        server = OneBotV11ReverseWSServer(adapter)
        await server._handle(FakeWebSocket())

        self.assertEqual(len(adapter.payloads), 2)
        self.assertEqual(adapter.connection_registry.register_calls, ["10000"])
        self.assertEqual(adapter.connection_registry.snapshot(), [])

    async def test_onebot_reverse_ws_payload_self_id_replaces_handshake_alias(self):
        class RecordingAdapter(OneBotV11Adapter):
            def __init__(self):
                super().__init__()
                self.old_alias_visible = True
                self.new_alias_visible = False

            async def handle_payload(self, payload):
                del payload
                self.old_alias_visible = self.connection_registry.get("10000") is not None
                self.new_alias_visible = self.connection_registry.get("20000") is not None

        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter([json.dumps({"post_type": "meta_event", "self_id": 20000})])

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                del code, reason

        adapter = RecordingAdapter()
        server = OneBotV11ReverseWSServer(adapter)
        await server._handle(FakeWebSocket())

        self.assertFalse(adapter.old_alias_visible)
        self.assertTrue(adapter.new_alias_visible)
        self.assertEqual(adapter.connection_registry.snapshot(), [])

    async def test_onebot_reverse_ws_records_connection_lifecycle_traces(self):
        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter([json.dumps({"post_type": "meta_event", "self_id": 10000})])

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                del code, reason

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        server = OneBotV11ReverseWSServer(adapter)

        await server._handle(FakeWebSocket())

        traces = [trace for trace in app.trace_log.to_list() if trace["stage"] == "onebot"]
        self.assertEqual([trace["message"] for trace in traces], ["connection_registered", "connection_unregistered"])
        self.assertEqual(traces[0]["data"]["self_id"], "10000")
        self.assertEqual(traces[0]["data"]["path"], "/onebot/v11/ws")
        self.assertEqual(traces[0]["data"]["source"], "header")
        self.assertEqual(traces[1]["data"]["self_id"], "10000")
        self.assertEqual(traces[1]["data"]["path"], "/onebot/v11/ws")

    async def test_onebot_reverse_ws_records_payload_alias_lifecycle_trace(self):
        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter([json.dumps({"post_type": "meta_event", "self_id": 20000})])

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                del code, reason

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        server = OneBotV11ReverseWSServer(adapter)

        await server._handle(FakeWebSocket())

        traces = [trace for trace in app.trace_log.to_list() if trace["stage"] == "onebot"]
        self.assertEqual(
            [trace["message"] for trace in traces],
            ["connection_registered", "connection_registered", "connection_unregistered"],
        )
        self.assertEqual(traces[0]["data"]["self_id"], "10000")
        self.assertEqual(traces[0]["data"]["source"], "header")
        self.assertEqual(traces[1]["data"]["self_id"], "20000")
        self.assertEqual(traces[1]["data"]["source"], "payload")
        self.assertEqual(traces[1]["data"]["previous_self_id"], "10000")
        self.assertEqual(traces[2]["data"]["self_id"], "20000")

    async def test_onebot_reverse_ws_trims_header_and_payload_self_ids(self):
        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": " 10000 "})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter([json.dumps({"post_type": "meta_event", "self_id": " 20000 "})])

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                del code, reason

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        server = OneBotV11ReverseWSServer(adapter)

        await server._handle(FakeWebSocket())

        traces = [trace for trace in app.trace_log.to_list() if trace["stage"] == "onebot"]
        self.assertEqual(traces[0]["data"]["self_id"], "10000")
        self.assertEqual(traces[1]["data"]["self_id"], "20000")
        self.assertEqual(traces[1]["data"]["previous_self_id"], "10000")
        self.assertEqual(traces[2]["data"]["self_id"], "20000")
        self.assertEqual(adapter.connection_registry.snapshot(), [])

    async def test_onebot_reverse_ws_ignores_blank_payload_self_id(self):
        class RecordingAdapter(OneBotV11Adapter):
            def __init__(self):
                super().__init__(api_client=lambda bot, action, params: None)
                self.payloads = []

            async def handle_payload(self, payload):
                self.payloads.append(payload)
                return await super().handle_payload(payload)

        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter([json.dumps({"post_type": "meta_event", "self_id": "   "})])

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                del code, reason

        app = SuperBot()
        adapter = app.register_adapter(RecordingAdapter())
        server = OneBotV11ReverseWSServer(adapter)

        await server._handle(FakeWebSocket())

        self.assertEqual(adapter.payloads[0]["self_id"], "   ")
        self.assertEqual(adapter.connection_registry.snapshot(), [])
        self.assertFalse([trace for trace in app.trace_log.to_list() if trace["stage"] == "onebot"])

    async def test_onebot_reverse_ws_rejects_unsupported_request_path(self):
        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/wrong", headers={})
                self.closed = False
                self.close_code = None
                self.close_reason = ""

            async def close(self, code=None, reason=None):
                self.closed = True
                self.close_code = code
                self.close_reason = reason

        adapter = OneBotV11Adapter()
        server = OneBotV11ReverseWSServer(adapter)
        websocket = FakeWebSocket()
        await server._handle(websocket)

        self.assertTrue(websocket.closed)
        self.assertEqual(websocket.close_code, 1008)
        self.assertEqual(websocket.close_reason, "unsupported OneBot path")

    async def test_onebot_reverse_ws_requires_access_token_when_configured(self):
        class RecordingAdapter(OneBotV11Adapter):
            def __init__(self):
                super().__init__()
                self.payloads = []

            async def handle_payload(self, payload):
                self.payloads.append(payload)

        class FakeWebSocket:
            def __init__(self, path, headers=None):
                self.request = SimpleNamespace(path=path, headers=headers or {})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter([json.dumps({"post_type": "meta_event", "self_id": 10000})])
                self.closed = False
                self.close_code = None
                self.close_reason = ""

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                self.closed = True
                self.close_code = code
                self.close_reason = reason

        adapter = RecordingAdapter()
        server = OneBotV11ReverseWSServer(adapter, access_token=" secret ")
        self.assertEqual(server.access_token, "secret")
        rejected = FakeWebSocket("/onebot/v11/ws")
        await server._handle(rejected)

        self.assertTrue(rejected.closed)
        self.assertEqual(rejected.close_code, 1008)
        self.assertEqual(rejected.close_reason, "invalid OneBot access token")

        accepted = FakeWebSocket("/onebot/v11/ws?token=secret", headers={"X-Self-ID": "10000"})
        await server._handle(accepted)

        self.assertFalse(accepted.closed)
        self.assertEqual(adapter.payloads[0]["post_type"], "meta_event")

        accepted_access_token = FakeWebSocket(
            "/onebot/v11/ws?access_token=secret",
            headers={"X-Self-ID": "10000"},
        )
        await server._handle(accepted_access_token)

        self.assertFalse(accepted_access_token.closed)
        self.assertEqual(adapter.payloads[-1]["post_type"], "meta_event")

        accepted_trimmed_access_token = FakeWebSocket(
            "/onebot/v11/ws?access_token=%20secret%20",
            headers={"X-Self-ID": "10000"},
        )
        await server._handle(accepted_trimmed_access_token)

        self.assertFalse(accepted_trimmed_access_token.closed)
        self.assertEqual(adapter.payloads[-1]["post_type"], "meta_event")

        accepted_bearer = FakeWebSocket(
            "/onebot/v11/ws",
            headers={"X-Self-ID": "10000", "Authorization": "bearer secret"},
        )
        await server._handle(accepted_bearer)

        self.assertFalse(accepted_bearer.closed)
        self.assertEqual(adapter.payloads[-1]["post_type"], "meta_event")

        accepted_lowercase_bearer = FakeWebSocket(
            "/onebot/v11/ws",
            headers={"x-self-id": "10000", "authorization": "Bearer secret"},
        )
        await server._handle(accepted_lowercase_bearer)

        self.assertFalse(accepted_lowercase_bearer.closed)
        self.assertEqual(adapter.payloads[-1]["post_type"], "meta_event")

        accepted_header = FakeWebSocket(
            "/onebot/v11/ws",
            headers={"X-Self-ID": "10000", "X-SuperBot-Token": " secret "},
        )
        await server._handle(accepted_header)

        self.assertFalse(accepted_header.closed)
        self.assertEqual(adapter.payloads[-1]["post_type"], "meta_event")

        accepted_lowercase_header = FakeWebSocket(
            "/onebot/v11/ws",
            headers={"x-self-id": "10000", "x-superbot-token": " secret "},
        )
        await server._handle(accepted_lowercase_header)

        self.assertFalse(accepted_lowercase_header.closed)
        self.assertEqual(adapter.payloads[-1]["post_type"], "meta_event")

    async def test_onebot_reverse_ws_real_websockets_server_roundtrip_when_available(self):
        if importlib.util.find_spec("websockets") is None:
            self.skipTest("websockets optional dependency is not installed")
        import websockets

        class RecordingAdapter(OneBotV11Adapter):
            def __init__(self):
                super().__init__()
                self.payloads = []
                self.registered_during_payload = False

            async def handle_payload(self, payload):
                self.registered_during_payload = self.connection_registry.get(str(payload.get("self_id"))) is not None
                self.payloads.append(payload)

        adapter = RecordingAdapter()
        server = OneBotV11ReverseWSServer(adapter, host="127.0.0.1", port=0, access_token="secret")
        await server.start()
        try:
            assert server._server is not None
            port = server._server.sockets[0].getsockname()[1]
            self.assertEqual(server.port, port)
            uri = f"ws://127.0.0.1:{port}/onebot/v11/ws?access_token=secret"
            async with websockets.connect(uri) as websocket:
                await websocket.send(
                    json.dumps({"post_type": "meta_event", "self_id": 10000, "meta_event_type": "heartbeat"})
                )
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.05)
        finally:
            await server.stop()

        self.assertEqual(adapter.payloads[0]["self_id"], 10000)
        self.assertTrue(adapter.registered_during_payload)
        self.assertEqual(adapter.connection_registry.snapshot(), [])

    async def test_control_smoke_onebot_ws_handshake_when_available(self):
        if importlib.util.find_spec("websockets") is None:
            self.skipTest("websockets optional dependency is not installed")

        class RecordingAdapter(OneBotV11Adapter):
            def __init__(self):
                super().__init__()
                self.payloads = []

            async def handle_payload(self, payload):
                self.payloads.append(payload)

        adapter = RecordingAdapter()
        server = OneBotV11ReverseWSServer(adapter, host="127.0.0.1", port=0, access_token="secret")
        await server.start()
        try:
            assert server._server is not None
            port = server._server.sockets[0].getsockname()[1]
            uri = f"ws://127.0.0.1:{port}/onebot/v11/ws"

            result = await control_smoke._onebot_ws_handshake(uri, "secret", "smoke-self", 5)
            await asyncio.sleep(0.05)
        finally:
            await server.stop()

        self.assertTrue(result["ok"], result)
        self.assertEqual(adapter.payloads[0]["self_id"], "smoke-self")

    async def test_control_smoke_onebot_ws_connection_visible_when_available(self):
        if importlib.util.find_spec("websockets") is None:
            self.skipTest("websockets optional dependency is not installed")

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        control_server = app.create_control_server(port=0, api_token="secret-token")
        ws_server = OneBotV11ReverseWSServer(adapter, host="127.0.0.1", port=0, access_token="ws-secret")
        control_server.start()
        try:
            assert control_server._httpd is not None
            control_port = control_server._httpd.server_address[1]
            await ws_server.start()
            try:
                assert ws_server._server is not None
                ws_port = ws_server._server.sockets[0].getsockname()[1]
                uri = f"ws://127.0.0.1:{ws_port}/onebot/v11/ws"

                checks = await control_smoke._onebot_ws_connection_checks(
                    uri,
                    "ws-secret",
                    "smoke-self",
                    f"http://127.0.0.1:{control_port}",
                    "secret-token",
                    5,
                )
            finally:
                await ws_server.stop()
        finally:
            control_server.stop()

        by_name = {check["name"]: check for check in checks}
        self.assertTrue(by_name["onebot_ws_handshake"]["ok"], by_name)
        self.assertTrue(by_name["onebot_smoke_connection_visible"]["ok"], by_name)
        self.assertEqual(by_name["onebot_smoke_connection_visible"]["data"]["self_id"], "smoke-self")
        self.assertEqual(
            by_name["onebot_smoke_connection_visible"]["data"]["connections"][0]["self_id"],
            "smoke-self",
        )

    async def test_control_smoke_uses_smoke_connection_snapshot_for_self_id_expectations(self):
        async def fake_connection_checks(url, token, self_id, control_url, control_token, timeout):
            del url, token, control_url, control_token, timeout
            return [
                {
                    "name": "onebot_ws_handshake",
                    "ok": True,
                    "level": "pass",
                    "message": "OneBot reverse WebSocket accepted a smoke handshake",
                    "data": {"self_id": str(self_id)},
                },
                {
                    "name": "onebot_smoke_connection_visible",
                    "ok": True,
                    "level": "pass",
                    "message": "OneBot smoke self_id is visible in control connections",
                    "data": {
                        "self_id": str(self_id),
                        "connection_self_ids": [str(self_id)],
                        "connections": [{"self_id": str(self_id), "remote_addr": "fake"}],
                        "connection_status": 200,
                        "connection_error": "",
                    },
                },
            ]

        original = control_smoke._onebot_ws_connection_checks
        control_smoke._onebot_ws_connection_checks = fake_connection_checks
        app = SuperBot()
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            args = control_smoke.build_parser().parse_args(
                [
                    "--control-url",
                    f"http://127.0.0.1:{port}",
                    "--api-token",
                    "secret-token",
                    "--onebot-ws-url",
                    "ws://127.0.0.1:4612/onebot/v11/ws",
                    "--onebot-token",
                    "ws-secret",
                    "--onebot-self-id",
                    " smoke-self ",
                    "--require-onebot-smoke-connection",
                    "--require-onebot-connection",
                    "--expect-self-id",
                    " smoke-self ",
                ]
            )

            payload = await asyncio.to_thread(control_smoke.run, args)
        finally:
            control_smoke._onebot_ws_connection_checks = original
            server.stop()

        self.assertTrue(payload["ok"], payload)
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["onebot_smoke_connection_visible"]["ok"])
        self.assertTrue(checks["onebot_connection_present"]["ok"])
        self.assertTrue(checks["expect_self_id:smoke-self"]["ok"])

    async def test_control_smoke_onebot_ws_trace_expectation_when_available(self):
        if importlib.util.find_spec("websockets") is None:
            self.skipTest("websockets optional dependency is not installed")

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
        control_server = app.create_control_server(port=0, api_token="secret-token")
        ws_server = OneBotV11ReverseWSServer(adapter, host="127.0.0.1", port=0, access_token="ws-secret")
        control_server.start()
        try:
            assert control_server._httpd is not None
            control_port = control_server._httpd.server_address[1]
            await ws_server.start()
            try:
                assert ws_server._server is not None
                ws_port = ws_server._server.sockets[0].getsockname()[1]
                args = control_smoke.build_parser().parse_args(
                    [
                        "--control-url",
                        f"http://127.0.0.1:{control_port}",
                        "--api-token",
                        "secret-token",
                        "--onebot-ws-url",
                        f"ws://127.0.0.1:{ws_port}/onebot/v11/ws",
                        "--onebot-token",
                        "ws-secret",
                        "--onebot-self-id",
                        "smoke-self",
                        "--require-onebot-smoke-connection",
                        "--require-onebot-connection",
                        "--expect-self-id",
                        "smoke-self",
                        "--expect-trace",
                        "onebot:connection_registered",
                    ]
                )

                payload = await asyncio.to_thread(control_smoke.run, args)
            finally:
                await ws_server.stop()
        finally:
            control_server.stop()

        self.assertTrue(payload["ok"], payload)
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["onebot_smoke_connection_visible"]["ok"])
        self.assertTrue(checks["onebot_connection_present"]["ok"])
        self.assertTrue(checks["expect_self_id:smoke-self"]["ok"])
        self.assertTrue(checks["control_traces"]["ok"])
        self.assertTrue(checks["expect_trace:onebot:connection_registered"]["ok"])

    async def test_control_smoke_requires_ws_url_for_smoke_connection_visibility(self):
        app = SuperBot()
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            args = control_smoke.build_parser().parse_args(
                [
                    "--control-url",
                    f"http://127.0.0.1:{port}",
                    "--require-onebot-smoke-connection",
                ]
            )

            payload = control_smoke.run(args)
        finally:
            server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertFalse(checks["onebot_smoke_connection_visible"]["ok"])
        self.assertIn("requires --onebot-ws-url", checks["onebot_smoke_connection_visible"]["message"])

    async def test_onebot_reverse_ws_records_handler_errors_and_continues(self):
        class FakeWebSocket:
            def __init__(self):
                self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
                self.remote_address = ("127.0.0.1", 12345)
                self.messages = iter(
                    [
                        json.dumps(
                            {
                                "self_id": 10000,
                                "post_type": "message",
                                "message_type": "private",
                                "user_id": 20000,
                                "message": "boom",
                                "raw_message": "boom",
                            }
                        ),
                        json.dumps(
                            {
                                "self_id": 10000,
                                "post_type": "message",
                                "message_type": "private",
                                "user_id": 20000,
                                "message": "ok",
                                "raw_message": "ok",
                            }
                        ),
                    ]
                )

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.messages)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

            async def close(self, code=None, reason=None):
                return None

        manager = PluginManager()
        seen = []

        @manager.on_message()
        async def handler(bot, event):
            seen.append(event.message.plain_text)
            if event.message.plain_text == "boom":
                raise RuntimeError("handler exploded")

        adapter = OneBotV11Adapter()
        app = SuperBot(plugin_manager=manager)
        app.register_adapter(adapter)
        server = OneBotV11ReverseWSServer(adapter)

        await server._handle(FakeWebSocket())

        self.assertEqual(seen, ["boom", "ok"])
        traces = [entry.to_dict() for entry in app.trace_log.list()]
        messages = [trace["message"] for trace in traces]
        self.assertIn("handler_failed", messages)
        self.assertIn("event_dispatch_failed", messages)
        handler_trace = next(trace for trace in traces if trace["message"] == "handler_failed")
        adapter_trace = next(trace for trace in traces if trace["message"] == "event_dispatch_failed")
        self.assertEqual(handler_trace["data"]["phase"], "run")
        self.assertEqual(handler_trace["data"]["error"], "handler exploded")
        self.assertEqual(adapter_trace["data"]["error"], "handler exploded")

    async def test_control_server_serves_capabilities(self):
        app = SuperBot()
        app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/capabilities", timeout=5) as response:
                body = response.read().decode("utf-8")
            self.assertIn("image.draw", body)
        finally:
            server.stop()

    async def test_control_server_uses_daemon_reusable_http_threads(self):
        server = ControlServer(capability_index=CapabilityIndex(), port=0)
        server.start()
        try:
            assert server._httpd is not None
            self.assertTrue(server._httpd.daemon_threads)
            self.assertTrue(server._httpd.allow_reuse_address)
        finally:
            thread = server._thread
            server.stop()
        self.assertIsNone(server._thread)
        if thread is not None:
            self.assertFalse(thread.is_alive())

    async def test_control_server_json_writer_makes_extension_values_safe(self):
        registry = SimpleNamespace(
            snapshot=lambda: [
                {
                    "self_id": "10000",
                    "path": Path("onebot") / "ws",
                    "ids": {3, 1},
                    "bad_float": float("nan"),
                }
            ]
        )
        server = ControlServer(capability_index=CapabilityIndex(), connection_registry=registry, port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/connections", timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))
        finally:
            server.stop()

        connection = body["connections"][0]
        self.assertEqual(connection["path"], str(Path("onebot") / "ws"))
        self.assertEqual(connection["ids"], [1, 3])
        self.assertEqual(connection["bad_float"], "nan")

    async def test_control_server_filters_and_paginates_capabilities_and_traces(self):
        app = SuperBot()
        app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
        app.capability_index.add(CapabilityCard(capability_id="music.play", framework="nonebot", adapter="test"))
        app.capability_index.add(
            CapabilityCard(capability_id="group.manage", framework="yunzai", adapter="test", enabled=False)
        )
        app.trace_log.record("dispatch", "handler_failed", handler="weather", error="boom")
        app.trace_log.record("scanner", "scan_completed", framework="yunzai")
        app.trace_log.record(
            "debug",
            "non_json_data",
            path=Path("plugins") / "paint",
            created=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            ids={3, 1},
            nested={1: Path("nested")},
        )
        app.trace_log.record(
            "security",
            "sensitive_payload",
            raw_message="private prompt text",
            token="trace-secret",
            payload={"url": "https://user:pass@example.test/call?token=trace-secret#frag"},
        )
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/capabilities?framework=yunzai&enabled=true&limit=1",
                timeout=5,
            ) as response:
                capabilities = json.loads(response.read().decode("utf-8"))
            self.assertEqual([item["capability_id"] for item in capabilities["capabilities"]], ["image.draw"])
            self.assertEqual(capabilities["page"], {"total": 1, "count": 1, "offset": 0, "limit": 1})

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/capabilities?q=music",
                timeout=5,
            ) as response:
                search = json.loads(response.read().decode("utf-8"))
            self.assertEqual([item["capability_id"] for item in search["capabilities"]], ["music.play"])

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/traces?stage=dispatch&limit=1",
                timeout=5,
            ) as response:
                traces = json.loads(response.read().decode("utf-8"))
            self.assertEqual([item["message"] for item in traces["traces"]], ["handler_failed"])
            self.assertEqual(traces["page"], {"total": 1, "count": 1, "offset": 0, "limit": 1})

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/traces?q=non_json_data",
                timeout=5,
            ) as response:
                non_json = json.loads(response.read().decode("utf-8"))
            trace_data = non_json["traces"][0]["data"]
            self.assertEqual(trace_data["path"], str(Path("plugins") / "paint"))
            self.assertEqual(trace_data["created"], "2026-01-02T03:04:05+00:00")
            self.assertEqual(trace_data["ids"], [1, 3])
            self.assertEqual(trace_data["nested"], {"1": "nested"})

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/traces?q=sensitive_payload",
                timeout=5,
            ) as response:
                sensitive = json.loads(response.read().decode("utf-8"))
            self.assertEqual(sensitive["traces"][0]["message"], "sensitive_payload")
            self.assertEqual(sensitive["traces"][0]["data"]["raw_message"], "<redacted>")
            self.assertEqual(sensitive["traces"][0]["data"]["token"], "<redacted>")
            self.assertEqual(sensitive["traces"][0]["data"]["payload"], "<redacted>")
            self.assertTrue(sensitive["redacted"])
            sensitive_body = json.dumps(sensitive, ensure_ascii=False)
            self.assertNotIn("private prompt text", sensitive_body)
            self.assertNotIn("trace-secret", sensitive_body)
            self.assertNotIn("user:pass", sensitive_body)

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/traces?q=sensitive_payload&redacted=false",
                    timeout=5,
                )
            self.assertEqual(raised.exception.code, 403)
            raw_denied = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(raw_denied["error"]["message"], "Raw trace access requires a control API token")

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/traces?limit=bad", timeout=5)
            self.assertEqual(raised.exception.code, 400)
            error_body = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(error_body["error"]["message"], "limit must be an integer")

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/capabilities?enabled=maybe", timeout=5)
            self.assertEqual(raised.exception.code, 400)
            error_body = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(error_body["error"]["message"], "enabled must be a boolean")
        finally:
            server.stop()

    async def test_control_server_raw_trace_access_requires_configured_token(self):
        app = SuperBot()
        app.trace_log.record(
            "security",
            "sensitive_payload",
            raw_message="private prompt text",
            token="trace-secret",
        )
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/traces?q=sensitive_payload&redacted=false",
                    timeout=5,
                )
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/traces?q=sensitive_payload&redacted=false",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                raw_sensitive = json.loads(response.read().decode("utf-8"))
        finally:
            server.stop()

        self.assertFalse(raw_sensitive["redacted"])
        self.assertEqual(raw_sensitive["traces"][0]["data"]["raw_message"], "private prompt text")
        self.assertEqual(raw_sensitive["traces"][0]["data"]["token"], "trace-secret")

    async def test_control_server_api_token_protects_control_endpoints(self):
        app = SuperBot()
        app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
        server = app.create_control_server(port=0, api_token=" secret-token ")
        self.assertEqual(server.api_token, "secret-token")
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
                self.assertEqual(response.status, 200)

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/capabilities", timeout=5)
            self.assertEqual(raised.exception.code, 401)
            self.assertIn("application/json", raised.exception.headers["Content-Type"])
            error_body = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(error_body["error"]["status"], 401)
            self.assertEqual(error_body["error"]["message"], "Unauthorized")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
                dashboard = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn("X-SuperBot-Token", dashboard)
            self.assertIn("function escapeHtml", dashboard)
            self.assertIn('id="notice"', dashboard)
            self.assertIn("function showNotice", dashboard)
            self.assertIn("'Content-Type'", dashboard)
            self.assertIn("window.location.hash", dashboard)
            self.assertIn("sessionStorage", dashboard)
            self.assertIn("暂无能力数据", dashboard)
            self.assertIn('id="diagnostics"', dashboard)
            self.assertIn("function renderDiagnostics", dashboard)
            self.assertIn('id="onebot-action-form"', dashboard)
            self.assertIn("json('/api/onebot/action'", dashboard)
            self.assertIn('id="scan-all"', dashboard)
            self.assertIn('name="enabled"', dashboard)
            self.assertIn("scanner-toggle", dashboard)
            self.assertIn("data-root", dashboard)
            self.assertIn("async function scanAll", dashboard)
            self.assertNotIn("?token=", dashboard)
            self.assertNotIn("onclick=", dashboard)

            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/capabilities",
                headers={"Authorization": "Bearer secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                body = response.read().decode("utf-8")
            self.assertIn("image.draw", body)

            lowercase_bearer = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/capabilities",
                headers={"Authorization": "bearer secret-token"},
            )
            with urllib.request.urlopen(lowercase_bearer, timeout=5) as response:
                body = response.read().decode("utf-8")
            self.assertIn("image.draw", body)

            trimmed_header = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/capabilities",
                headers={"X-SuperBot-Token": " secret-token "},
            )
            with urllib.request.urlopen(trimmed_header, timeout=5) as response:
                body = response.read().decode("utf-8")
            self.assertIn("image.draw", body)

            trimmed_query_url = f"http://127.0.0.1:{port}/api/capabilities?token=%20secret-token%20"
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(trimmed_query_url, timeout=5)
            self.assertEqual(raised.exception.code, 401)
        finally:
            server.stop()

    async def test_control_server_request_token_reads_case_insensitive_headers(self):
        self.assertEqual(
            control_server_module._request_token({"authorization": "Bearer secret-token"}, ""),
            "secret-token",
        )
        self.assertEqual(
            control_server_module._request_token({"x-superbot-token": " secret-token "}, ""),
            "secret-token",
        )
        self.assertIsNone(control_server_module._request_token({}, "token=secret-token"))

    async def test_control_server_api_errors_are_json(self):
        app = SuperBot()
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/missing", timeout=5)
            self.assertEqual(raised.exception.code, 404)
            self.assertIn("application/json", raised.exception.headers["Content-Type"])
            not_found = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(not_found["error"]["status"], 404)
            self.assertEqual(not_found["error"]["message"], "Not Found")

            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api", timeout=5)
            self.assertEqual(raised.exception.code, 404)
            self.assertIn("application/json", raised.exception.headers["Content-Type"])

            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/policies",
                data=json.dumps({"delivery": "bad"}).encode("utf-8"),
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 400)
            self.assertIn("application/json", raised.exception.headers["Content-Type"])
            bad_request = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(bad_request["error"]["status"], 400)
            self.assertEqual(bad_request["error"]["message"], "delivery must be an object")
        finally:
            server.stop()

    async def test_control_server_status_reports_runtime_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capability_path = root / "capabilities.json"
            policy_path = root / "policies.json"
            scanner_path = root / "scanners.json"

            app = SuperBot()
            app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
            app.capability_index.add(
                CapabilityCard(capability_id="music.play", framework="nonebot", adapter="test", enabled=False)
            )
            app.scanner_registry.configure("yunzai", str(root), enabled=False)
            app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
            app.enable_task_orchestrator()

            server = app.create_control_server(
                port=0,
                capability_store_path=str(capability_path),
                policy_store_path=str(policy_path),
                scanner_store_path=str(scanner_path),
                api_token="secret-token",
            )
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                self.assertEqual(server.port, port)
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=5)
                self.assertEqual(raised.exception.code, 401)

                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/status",
                    headers={"X-SuperBot-Token": "secret-token"},
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    status = json.loads(response.read().decode("utf-8"))
            finally:
                server.stop()

            self.assertTrue(status["ok"])
            self.assertEqual(status["service"], "superbot-control")
            self.assertIn("version", status)
            self.assertTrue(status["control"]["running"])
            self.assertEqual(status["control"]["port"], port)
            self.assertTrue(status["control"]["api_token_required"])
            self.assertEqual(status["stores"]["capabilities"]["path"], str(capability_path))
            self.assertFalse(status["stores"]["capabilities"]["exists"])
            self.assertTrue(status["stores"]["capabilities"]["parent_exists"])
            self.assertTrue(status["stores"]["capabilities"]["parent_writable"])
            self.assertFalse(status["stores"]["capabilities"]["file_writable"])
            self.assertTrue(status["stores"]["capabilities"]["writable"])
            self.assertEqual(status["capabilities"]["total"], 2)
            self.assertEqual(status["capabilities"]["enabled"], 1)
            self.assertEqual(status["capabilities"]["disabled"], 1)
            self.assertEqual(status["capabilities"]["by_framework"], {"nonebot": 1, "yunzai": 1})
            self.assertEqual(status["scanners"]["configured"], 1)
            self.assertEqual(status["scanners"]["enabled"], 0)
            self.assertEqual(status["scanners"]["frameworks"], ["yunzai"])
            self.assertEqual(status["connections"]["total"], 0)
            self.assertIn("onebot.v11", status["app"]["adapters"])
            self.assertTrue(status["app"]["task_orchestrator_enabled"])

    async def test_control_server_diagnostics_endpoint_reports_and_redacts_runtime_posture(self):
        app = SuperBot()
        app.enable_task_orchestrator()
        app.config.update(
            {
                "llm_decision_url": "https://user:pass@example.test/decide?token=secret#frag",
                "llm_decision_timeout": 10,
            }
        )
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/diagnostics", timeout=5)
            self.assertEqual(raised.exception.code, 401)

            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/diagnostics?strict=true&production=true",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8"))

            bad_flag = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/diagnostics?strict=maybe",
                headers={"X-SuperBot-Token": "secret-token"},
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(bad_flag, timeout=5)
            self.assertEqual(raised.exception.code, 400)
            bad_flag_body = json.loads(raised.exception.read().decode("utf-8"))
        finally:
            server.stop()

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], {"strict": True, "production": True, "redacted": True})
        codes = {item["code"] for item in payload["diagnostics"]}
        self.assertIn("llm_decision_provider_invalid", codes)
        self.assertIn("production_onebot_ws_required", codes)
        self.assertIn("strict_validation_failed", codes)
        body = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("pass", body)
        self.assertNotIn("token=secret", body)
        self.assertNotIn("#frag", body)
        self.assertIn("<redacted>", body)
        self.assertEqual(bad_flag_body["error"]["message"], "strict must be a boolean")

    async def test_control_server_onebot_action_endpoint_uses_adapter_and_protects_sends(self):
        calls = []

        async def api_client(bot, action, params):
            calls.append({"self_id": bot.self_id, "action": action, "params": dict(params)})
            return {"status": "ok", "retcode": 0, "data": {"action": action, "access_token": "response-secret"}}

        app = SuperBot()
        app.register_adapter(OneBotV11Adapter(api_client=api_client))
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]

            get_status = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/onebot/action",
                data=json.dumps({"self_id": "10000", "action": "get_status", "params": {}}).encode("utf-8"),
                headers={"X-SuperBot-Token": "secret-token"},
                method="POST",
            )
            with urllib.request.urlopen(get_status, timeout=5) as response:
                status_body = json.loads(response.read().decode("utf-8"))

            send_group = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/onebot/action",
                data=json.dumps(
                    {
                        "self_id": "10000",
                        "action": "send_group_msg",
                        "params": {"group_id": "30000", "message": "secret dashboard probe", "auto_escape": False},
                        "confirm_send": True,
                    }
                ).encode("utf-8"),
                headers={"X-SuperBot-Token": "secret-token"},
                method="POST",
            )
            with urllib.request.urlopen(send_group, timeout=5) as response:
                send_body = json.loads(response.read().decode("utf-8"))

            traces = server.trace_log.to_list()
        finally:
            server.stop()

        self.assertTrue(status_body["ok"])
        self.assertEqual(status_body["response"]["data"]["access_token"], "<redacted>")
        self.assertNotIn("response-secret", json.dumps(status_body, ensure_ascii=False))
        self.assertTrue(send_body["ok"])
        self.assertEqual(calls[0], {"self_id": "10000", "action": "get_status", "params": {}})
        self.assertEqual(calls[1]["action"], "send_group_msg")
        self.assertEqual(calls[1]["params"]["group_id"], 30000)
        self.assertEqual(calls[1]["params"]["message"], "secret dashboard probe")
        self.assertTrue(calls[1]["params"]["auto_escape"])
        messages = [trace["message"] for trace in traces if trace["stage"] == "control"]
        self.assertIn("onebot_action_requested", messages)
        self.assertIn("onebot_action_completed", messages)
        trace_blob = json.dumps(traces, ensure_ascii=False)
        self.assertNotIn("secret dashboard probe", trace_blob)

    async def test_control_server_onebot_action_endpoint_rejects_unsafe_or_unavailable_calls(self):
        app = SuperBot()
        app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: {"status": "ok", "retcode": 0}))
        open_server = app.create_control_server(port=0)
        open_server.start()
        try:
            assert open_server._httpd is not None
            port = open_server._httpd.server_address[1]
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/onebot/action",
                data=json.dumps({"self_id": "10000", "action": "get_status"}).encode("utf-8"),
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 403)
        finally:
            open_server.stop()

        token_server = app.create_control_server(port=0, api_token="secret-token")
        token_server.start()
        try:
            assert token_server._httpd is not None
            port = token_server._httpd.server_address[1]
            invalid_payloads = [
                {"self_id": "10000", "action": "get_status", "extra": True},
                {"self_id": "10000", "action": "get_status", "params": []},
                {"self_id": "10000", "action": "delete_msg", "params": {}},
                {"self_id": "10000", "action": "send_private_msg", "params": {"user_id": 20000, "message": "hi"}},
                {
                    "self_id": "10000",
                    "action": "send_private_msg",
                    "params": {"user_id": 20000, "message": "x" * 1001},
                    "confirm_send": True,
                },
            ]
            for payload in invalid_payloads:
                with self.subTest(payload=payload):
                    request = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/onebot/action",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"X-SuperBot-Token": "secret-token"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        urllib.request.urlopen(request, timeout=5)
                    self.assertEqual(raised.exception.code, 400)
        finally:
            token_server.stop()

        no_adapter = SuperBot().create_control_server(port=0, api_token="secret-token")
        no_adapter.start()
        try:
            assert no_adapter._httpd is not None
            port = no_adapter._httpd.server_address[1]
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/onebot/action",
                data=json.dumps({"self_id": "10000", "action": "get_status"}).encode("utf-8"),
                headers={"X-SuperBot-Token": "secret-token"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 503)
        finally:
            no_adapter.stop()

        class FakeWebSocket:
            async def send(self, text):
                raise AssertionError("real WS calls should require a running WS loop")

        ws_app = SuperBot()
        adapter = ws_app.register_adapter(OneBotV11Adapter())
        await adapter.connection_registry.register(OneBotV11Connection(FakeWebSocket(), self_id="10000"))
        ws_server = ws_app.create_control_server(port=0, api_token="secret-token")
        ws_server.start()
        try:
            assert ws_server._httpd is not None
            port = ws_server._httpd.server_address[1]
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/onebot/action",
                data=json.dumps({"self_id": "10000", "action": "get_status"}).encode("utf-8"),
                headers={"X-SuperBot-Token": "secret-token"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 503)
            error_body = json.loads(raised.exception.read().decode("utf-8"))
        finally:
            ws_server.stop()
        self.assertIn("event loop is not running", error_body["error"]["message"])

    async def test_control_smoke_reports_expected_deployment_inventory(self):
        class FakeWebSocket:
            async def send(self, text):
                pass

            async def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
            capability_store = root / "capabilities.json"
            policy_store = root / "policies.json"
            scanner_store = root / "scanners.json"
            capability_store.write_text("[]\n", encoding="utf-8")
            policy_store.write_text(
                json.dumps(
                    {
                        "delivery": {"default_mode": "superbot_send", "overrides": {}},
                        "permissions": {
                            "owners": [],
                            "user_whitelist": [],
                            "user_blacklist": [],
                            "group_whitelist": [],
                            "group_blacklist": [],
                            "high_risk_requires_owner": True,
                        },
                    }
                ),
                encoding="utf-8",
            )
            scanner_store.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(root), "enabled": True}]}),
                encoding="utf-8",
            )
            app = SuperBot()
            app.scanner_registry.configure("yunzai", str(root), enabled=True)
            adapter = app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))
            app.enable_task_orchestrator()
            connection = OneBotV11Connection(FakeWebSocket(), self_id="10000")
            await adapter.connection_registry.register(connection)
            server = app.create_control_server(
                port=0,
                capability_store_path=str(capability_store),
                policy_store_path=str(policy_store),
                scanner_store_path=str(scanner_store),
                api_token="secret-token",
            )
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                args = control_smoke.build_parser().parse_args(
                    [
                        "--control-url",
                        f"  http://127.0.0.1:{port}/  ",
                        "--api-token",
                        " secret-token ",
                        "--require-control-api-token",
                        "--require-loopback-control-host",
                        "--require-task-orchestrator",
                        "--require-persistent-stores",
                        "--require-writable-stores",
                        "--require-capabilities",
                        "--require-enabled-capability",
                        "--require-scanners",
                        "--require-enabled-scanner",
                        "--require-clean-scan",
                        "--require-onebot-connection",
                        "--expect-self-id",
                        " 10000 ",
                        "--expect-capability",
                        " yunzai.paint.image.draw ",
                        "--expect-enabled-capability",
                        " yunzai.paint.image.draw ",
                        "--expect-framework",
                        " yunzai ",
                        "--expect-enabled-framework",
                        " yunzai ",
                        "--expect-scanner",
                        " yunzai ",
                        "--expect-enabled-scanner",
                        " yunzai ",
                        "--expect-trace",
                        " scanner:scan_all_completed ",
                    ]
                )

                payload = control_smoke.run(args)
            finally:
                server.stop()
                await adapter.connection_registry.unregister("10000", connection)

            self.assertTrue(payload["ok"])
            checks = {check["name"]: check for check in payload["checks"]}
            self.assertTrue(checks["control_health"]["ok"])
            self.assertTrue(checks["control_api_token_required"]["ok"])
            self.assertTrue(checks["control_host_loopback"]["ok"])
            self.assertTrue(checks["task_orchestrator_enabled"]["ok"])
            self.assertTrue(checks["persistent_stores_configured"]["ok"])
            self.assertTrue(checks["persistent_stores_writable"]["ok"])
            self.assertTrue(checks["enabled_capability_loaded"]["ok"])
            self.assertTrue(checks["scanners_configured"]["ok"])
            self.assertTrue(checks["scanner_enabled"]["ok"])
            self.assertTrue(checks["scanner_scan_all"]["ok"])
            self.assertTrue(checks["scanner_scan_all_clean"]["ok"])
            self.assertTrue(checks["expect_self_id:10000"]["ok"])
            self.assertTrue(checks["expect_capability:yunzai.paint.image.draw"]["ok"])
            self.assertTrue(checks["expect_enabled_capability:yunzai.paint.image.draw"]["ok"])
            self.assertTrue(checks["expect_framework:yunzai"]["ok"])
            self.assertTrue(checks["expect_enabled_framework:yunzai"]["ok"])
            self.assertTrue(checks["expect_scanner:yunzai"]["ok"])
            self.assertTrue(checks["expect_enabled_scanner:yunzai"]["ok"])
            self.assertTrue(checks["control_traces"]["ok"])
            self.assertTrue(checks["expect_trace:scanner:scan_all_completed"]["ok"])

    async def test_control_smoke_reports_missing_deployment_hardening(self):
        app = SuperBot()
        server = app.create_control_server(port=0)
        server.host = "0.0.0.0"
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            args = control_smoke.build_parser().parse_args(
                [
                    "--control-url",
                    f"http://127.0.0.1:{port}",
                    "--require-control-api-token",
                    "--require-loopback-control-host",
                    "--require-task-orchestrator",
                    "--require-persistent-stores",
                    "--require-writable-stores",
                    "--require-scanners",
                    "--require-enabled-scanner",
                ]
            )

            payload = control_smoke.run(args)
        finally:
            server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertFalse(checks["control_api_token_required"]["ok"])
        self.assertFalse(checks["control_host_loopback"]["ok"])
        self.assertEqual(checks["control_host_loopback"]["data"]["host"], "0.0.0.0")
        self.assertFalse(checks["task_orchestrator_enabled"]["ok"])
        self.assertFalse(checks["persistent_stores_configured"]["ok"])
        self.assertFalse(checks["persistent_stores_writable"]["ok"])
        self.assertEqual(
            checks["persistent_stores_configured"]["data"]["missing"],
            ["capabilities", "policies", "scanners"],
        )
        self.assertEqual(
            [item["name"] for item in checks["persistent_stores_writable"]["data"]["unwritable"]],
            ["capabilities", "policies", "scanners"],
        )
        self.assertEqual(
            {item["reason"] for item in checks["persistent_stores_writable"]["data"]["unwritable"]},
            {"not_configured"},
        )
        self.assertFalse(checks["scanners_configured"]["ok"])
        self.assertFalse(checks["scanner_enabled"]["ok"])

    async def test_control_smoke_rejects_disabled_scanner_as_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = SuperBot()
            app.scanner_registry.configure("yunzai", tmp, enabled=False)
            server = app.create_control_server(port=0)
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                args = control_smoke.build_parser().parse_args(
                    [
                        "--control-url",
                        f"http://127.0.0.1:{port}",
                        "--require-scanners",
                        "--require-enabled-scanner",
                        "--expect-scanner",
                        "yunzai",
                        "--expect-enabled-scanner",
                        "yunzai",
                    ]
                )

                payload = control_smoke.run(args)
            finally:
                server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["scanners_configured"]["ok"])
        self.assertFalse(checks["scanner_enabled"]["ok"])
        self.assertTrue(checks["expect_scanner:yunzai"]["ok"])
        self.assertFalse(checks["expect_enabled_scanner:yunzai"]["ok"])

    async def test_control_smoke_rejects_disabled_capability_as_available(self):
        app = SuperBot()
        app.capability_index.add(
            CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test", enabled=False)
        )
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            args = control_smoke.build_parser().parse_args(
                [
                    "--control-url",
                    f"http://127.0.0.1:{port}",
                    "--require-capabilities",
                    "--require-enabled-capability",
                    "--expect-capability",
                    "image.draw",
                    "--expect-enabled-capability",
                    "image.draw",
                    "--expect-framework",
                    "yunzai",
                    "--expect-enabled-framework",
                    "yunzai",
                ]
            )

            payload = control_smoke.run(args)
        finally:
            server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["capabilities_loaded"]["ok"])
        self.assertFalse(checks["enabled_capability_loaded"]["ok"])
        self.assertTrue(checks["expect_capability:image.draw"]["ok"])
        self.assertFalse(checks["expect_enabled_capability:image.draw"]["ok"])
        self.assertTrue(checks["expect_framework:yunzai"]["ok"])
        self.assertFalse(checks["expect_enabled_framework:yunzai"]["ok"])

    async def test_control_smoke_reports_scan_all_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = SuperBot()
            app.scanner_registry.configure("yunzai", str(root / "missing-yunzai"))
            server = app.create_control_server(port=0)
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                args = control_smoke.build_parser().parse_args(
                    [
                        "--control-url",
                        f"http://127.0.0.1:{port}",
                        "--require-scanners",
                        "--require-clean-scan",
                        "--expect-scanner",
                        "yunzai",
                    ]
                )

                payload = control_smoke.run(args)
            finally:
                server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["scanners_configured"]["ok"])
        self.assertTrue(checks["scanner_scan_all"]["ok"])
        self.assertFalse(checks["scanner_scan_all_clean"]["ok"])
        self.assertEqual(checks["scanner_scan_all_clean"]["data"]["errors"][0]["framework"], "yunzai")
        self.assertTrue(checks["scanner_scan_all_clean"]["data"]["errors"][0]["error"])
        self.assertTrue(checks["expect_scanner:yunzai"]["ok"])

    async def test_control_smoke_reports_missing_or_invalid_trace_expectations(self):
        app = SuperBot()
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            args = control_smoke.build_parser().parse_args(
                [
                    "--control-url",
                    f"http://127.0.0.1:{port}",
                    "--expect-trace",
                    "scanner:scan_all_completed",
                    "--expect-trace",
                    "bad-format",
                ]
            )

            payload = control_smoke.run(args)
        finally:
            server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["control_traces"]["ok"])
        self.assertFalse(checks["expect_trace:scanner:scan_all_completed"]["ok"])
        self.assertFalse(checks["expect_trace:bad-format"]["ok"])

    async def test_control_smoke_rejects_blank_expectation_values(self):
        app = SuperBot()
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            args = control_smoke.build_parser().parse_args(
                [
                    "--control-url",
                    f"http://127.0.0.1:{port}",
                    "--expect-capability",
                    "   ",
                    "--expect-enabled-capability",
                    "\t",
                    "--expect-framework",
                    "",
                    "--expect-enabled-framework",
                    " ",
                    "--expect-scanner",
                    "\n",
                    "--expect-enabled-scanner",
                    "\r",
                    "--expect-self-id",
                    " ",
                    "--expect-trace",
                    " ",
                ]
            )

            payload = control_smoke.run(args)
        finally:
            server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        for name in (
            "expect_capability:empty",
            "expect_enabled_capability:empty",
            "expect_framework:empty",
            "expect_enabled_framework:empty",
            "expect_scanner:empty",
            "expect_enabled_scanner:empty",
            "expect_self_id:empty",
            "expect_trace:empty",
        ):
            self.assertFalse(checks[name]["ok"], name)
            self.assertIn("must not be empty", checks[name]["message"])

    async def test_control_smoke_reports_missing_persistent_store_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = SuperBot()
            server = app.create_control_server(
                port=0,
                capability_store_path=str(root / "capabilities.json"),
                policy_store_path=str(root / "policies.json"),
                scanner_store_path=str(root / "scanners.json"),
            )
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                args = control_smoke.build_parser().parse_args(
                    [
                        "--control-url",
                        f"http://127.0.0.1:{port}",
                        "--require-persistent-stores",
                    ]
                )

                payload = control_smoke.run(args)
            finally:
                server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertFalse(checks["persistent_stores_configured"]["ok"])
        self.assertEqual(checks["persistent_stores_configured"]["data"]["missing"], [])
        self.assertEqual(
            checks["persistent_stores_configured"]["data"]["missing_files"],
            ["capabilities", "policies", "scanners"],
        )

    async def test_control_smoke_reports_auth_failures(self):
        app = SuperBot()
        server = app.create_control_server(port=0, api_token="secret-token")
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            args = control_smoke.build_parser().parse_args(["--control-url", f"http://127.0.0.1:{port}"])

            payload = control_smoke.run(args)
        finally:
            server.stop()

        self.assertFalse(payload["ok"])
        checks = {check["name"]: check for check in payload["checks"]}
        self.assertTrue(checks["control_health"]["ok"])
        self.assertFalse(checks["control_status"]["ok"])
        self.assertIn("HTTP 401", checks["control_status"]["message"])

    async def test_control_server_persists_capability_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_path = Path(tmp) / "capabilities.json"
            app = SuperBot()
            app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
            server = app.create_control_server(port=0, capability_store_path=str(store_path))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/capabilities/image.draw",
                    data=json.dumps(
                        {
                            "enabled": "false",
                            "risk_level": " high ",
                            "delivery_mode": " inherit ",
                            "permissions": {"required": "OWNER"},
                        }
                    ).encode("utf-8"),
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
            finally:
                server.stop()

            reloaded = CapabilityIndex.load(store_path)
            card = reloaded.get("image.draw")
            assert card is not None
            self.assertFalse(card.enabled)
            self.assertEqual(card.risk_level, "high")
            self.assertEqual(card.delivery_mode, "inherit")
            self.assertEqual(card.permissions, {"required": "owner"})

    async def test_control_server_rejects_invalid_capability_updates(self):
        app = SuperBot()
        app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            invalid_payloads = [
                {"risk_level": "dangerous"},
                {"enabled": True, "risk": "high"},
                {"permissions": {"role": "owner"}},
                {"permissions": {"required": ["owner"]}},
                {"permissions": {"required": "admin"}},
            ]
            for payload in invalid_payloads:
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/capabilities/image.draw",
                    data=json.dumps(payload).encode("utf-8"),
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 400)
        finally:
            server.stop()

        self.assertEqual(app.capability_index.get("image.draw").risk_level, "low")
        self.assertTrue(app.capability_index.get("image.draw").enabled)

    async def test_control_server_rejects_malformed_json_without_crashing(self):
        app = SuperBot()
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/policies",
                data=b"{",
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 400)
            bad_json = json.loads(raised.exception.read().decode("utf-8"))
            self.assertIn("invalid JSON body", bad_json["error"]["message"])

            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/policies",
                data=b"\xff",
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 400)
            bad_encoding = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(bad_encoding["error"]["message"], "JSON body must be UTF-8 encoded")

            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/policies",
                data=b" " * (1_048_577),
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 400)
            too_large = json.loads(raised.exception.read().decode("utf-8"))
            self.assertIn("at most 1048576 bytes", too_large["error"]["message"])

            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.sendall(
                    b"POST /api/policies HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Content-Length: nope\r\n"
                    b"Connection: close\r\n"
                    b"\r\n"
                )
                chunks = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                raw_response = b"".join(chunks).decode("utf-8", errors="replace")
            self.assertIn("400 Bad Request", raw_response)
            self.assertIn("Content-Length must be an integer", raw_response)

            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.sendall(
                    b"POST /api/policies HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Content-Length: -1\r\n"
                    b"Connection: close\r\n"
                    b"\r\n"
                )
                chunks = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                raw_response = b"".join(chunks).decode("utf-8", errors="replace")
            self.assertIn("400 Bad Request", raw_response)
            self.assertIn("Content-Length must be non-negative", raw_response)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
                self.assertEqual(response.status, 200)
        finally:
            server.stop()

    async def test_control_server_persists_policy_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp) / "policies.json"
            app = SuperBot()
            server = app.create_control_server(port=0, policy_store_path=str(policy_path))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/policies",
                    data=json.dumps(
                        {
                            "delivery": {
                                "default_mode": "framework_direct_send",
                                "overrides": {"capability:image.draw": "superbot_send"},
                            },
                            "permissions": {
                                "owners": ["10000"],
                                "user_blacklist": ["20000"],
                                "high_risk_requires_owner": "false",
                            },
                        }
                    ).encode("utf-8"),
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
            finally:
                server.stop()

            saved = json.loads(policy_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["delivery"]["default_mode"], "framework_direct_send")
            self.assertEqual(saved["delivery"]["overrides"]["capability:image.draw"], "superbot_send")
            self.assertEqual(saved["permissions"]["owners"], ["10000"])
            self.assertEqual(saved["permissions"]["user_blacklist"], ["20000"])
            self.assertFalse(saved["permissions"]["high_risk_requires_owner"])

    async def test_control_server_normalizes_permission_policy_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp) / "policies.json"
            app = SuperBot()
            server = app.create_control_server(port=0, policy_store_path=str(policy_path))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/policies",
                    data=json.dumps(
                        {
                            "permissions": {
                                "owners": [" 10000 "],
                                "user_whitelist": " 20000 ",
                                "group_blacklist": [" 30000 "],
                            }
                        }
                    ).encode("utf-8"),
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)

                blank_request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/policies",
                    data=json.dumps({"permissions": {"owners": [" "]}}).encode("utf-8"),
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(blank_request, timeout=5)
                self.assertEqual(raised.exception.code, 400)
                error_body = json.loads(raised.exception.read().decode("utf-8"))
                self.assertIn("permissions.owners entries must not be empty", error_body["error"]["message"])
            finally:
                server.stop()

            saved = json.loads(policy_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["permissions"]["owners"], ["10000"])
            self.assertEqual(saved["permissions"]["user_whitelist"], ["20000"])
            self.assertEqual(saved["permissions"]["group_blacklist"], ["30000"])
            self.assertEqual(app.permission_policy.owners, {"10000"})

            app.permission_policy.owners = {" 10000 ", " "}
            app.permission_policy.user_blacklist = " 20000 "
            saved_effective = control_server_module._policies(app.delivery_policy, app.permission_policy)
            self.assertEqual(saved_effective["permissions"]["owners"], ["10000"])
            self.assertEqual(saved_effective["permissions"]["user_blacklist"], ["20000"])

    async def test_control_server_rolls_back_state_when_persistence_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            capability_store = root / "capabilities-dir"
            capability_store.mkdir()
            app = SuperBot()
            app.capability_index.add(CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="test"))
            server = app.create_control_server(port=0, capability_store_path=str(capability_store))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/capabilities/image.draw",
                    data=json.dumps({"risk_level": "high"}).encode("utf-8"),
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 500)
            finally:
                server.stop()
            self.assertEqual(app.capability_index.get("image.draw").risk_level, "low")

            policy_store = root / "policies-dir"
            policy_store.mkdir()
            app = SuperBot()
            server = app.create_control_server(port=0, policy_store_path=str(policy_store))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/policies",
                    data=json.dumps(
                        {
                            "delivery": {"default_mode": "framework_direct_send"},
                            "permissions": {"owners": ["10000"], "high_risk_requires_owner": False},
                        }
                    ).encode("utf-8"),
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 500)
            finally:
                server.stop()
            self.assertEqual(app.delivery_policy.default_mode, "superbot_send")
            self.assertEqual(app.permission_policy.owners, set())
            self.assertTrue(app.permission_policy.high_risk_requires_owner)

            scanner_store = root / "scanners-dir"
            scanner_store.mkdir()
            app = SuperBot()
            server = app.create_control_server(port=0, scanner_store_path=str(scanner_store))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners",
                    data=json.dumps({"framework": "yunzai", "root_path": str(root)}).encode("utf-8"),
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 500)
            finally:
                server.stop()
            self.assertNotIn("yunzai", app.scanner_registry.configs)

            capability_store_for_scan = root / "scan-capabilities-dir"
            capability_store_for_scan.mkdir()
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
            app = SuperBot()
            app.scanner_registry.configure("yunzai", str(root))
            server = app.create_control_server(port=0, capability_store_path=str(capability_store_for_scan))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners/yunzai/scan",
                    data=b"{}",
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 500)
            finally:
                server.stop()
            self.assertEqual(app.capability_index.list(), [])

    async def test_control_server_rejects_invalid_policy_shapes(self):
        app = SuperBot()
        server = app.create_control_server(port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            invalid_payloads = [
                {"delivery": "framework_direct_send"},
                {"delivery": {"overrides": ["capability:image.draw"]}},
                {"delivery": {"default_mode": "inherit"}},
                {"delivery": {"overrides": {"global": "inherit"}}},
                {"delivery": {"overrides": {"badkey": "superbot_send"}}},
                {"delivery": {"overrides": {"plugin:yunzai": "superbot_send"}}},
                {"permissions": "10000"},
                {"permissions": {"owners": {"primary": "10000"}}},
                {"permissions": {"owners": [10000]}},
                {"permissions": {"user_whitelist": ["10000", {"bad": "shape"}]}},
                {"policy": {"owners": ["10000"]}},
                {"delivery": {"default_mode": "superbot_send", "mode": "framework_direct_send"}},
                {"permissions": {"owner": ["10000"]}},
            ]
            for payload in invalid_payloads:
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/policies",
                    data=json.dumps(payload).encode("utf-8"),
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 400)

            mixed_invalid = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/policies",
                data=json.dumps(
                    {
                        "delivery": {
                            "default_mode": "framework_direct_send",
                            "overrides": {"global": "inherit"},
                        },
                        "permissions": {
                            "owners": ["10000"],
                            "high_risk_requires_owner": False,
                        },
                    }
                ).encode("utf-8"),
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(mixed_invalid, timeout=5)
            self.assertEqual(raised.exception.code, 400)

            mixed_invalid_key = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/policies",
                data=json.dumps(
                    {
                        "delivery": {
                            "default_mode": "framework_direct_send",
                            "overrides": {"badkey": "superbot_send"},
                        }
                    }
                ).encode("utf-8"),
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(mixed_invalid_key, timeout=5)
            self.assertEqual(raised.exception.code, 400)
        finally:
            server.stop()

        self.assertEqual(app.delivery_policy.default_mode, "superbot_send")
        self.assertEqual(app.delivery_policy.overrides, {})
        self.assertEqual(app.permission_policy.owners, set())
        self.assertTrue(app.permission_policy.high_risk_requires_owner)

    def test_control_cli_runtime_wires_onebot_ws_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_path = Path(tmp) / "capabilities.json"
            policy_path = Path(tmp) / "policies.json"
            scanner_path = Path(tmp) / "scanners.json"
            scanner_root = Path(tmp) / "yunzai"
            policy_path.write_text(
                json.dumps(
                    {
                        "delivery": {"default_mode": "framework_direct_send"},
                        "permissions": {"owners": ["10000"], "high_risk_requires_owner": False},
                    }
                ),
                encoding="utf-8",
            )
            scanner_path.write_text(
                json.dumps(
                    {
                        "scanners": [
                            {
                                "framework": "yunzai",
                                "root_path": str(scanner_root),
                                "enabled": "false",
                                "metadata": {"label": "local-yunzai"},
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            parser = build_parser()
            args = parser.parse_args(
                [
                    "--capabilities",
                    str(store_path),
                    "--policies",
                    str(policy_path),
                    "--scanners",
                    str(scanner_path),
                    "--api-token",
                    "secret-token",
                    "--onebot-ws",
                    "--onebot-port",
                    "8765",
                    "--onebot-path",
                    "/custom-ws",
                    "--onebot-token",
                    "ws-secret",
                    "--enable-task-orchestrator",
                ]
            )

            runtime = create_runtime(args)

            self.assertIn("onebot.v11", runtime.app.adapters)
            self.assertIsNotNone(runtime.onebot_ws_server)
            assert runtime.onebot_ws_server is not None
            self.assertEqual(runtime.onebot_ws_server.port, 8765)
            self.assertEqual(runtime.onebot_ws_server.paths, ("/custom-ws",))
            self.assertEqual(runtime.onebot_ws_server.access_token, "ws-secret")
            self.assertTrue(any(handler.name == "superbot:task_orchestrator" for handler in runtime.app.plugin_manager.handlers))
            self.assertEqual(runtime.control_server.capability_store_path, store_path)
            self.assertEqual(runtime.control_server.policy_store_path, policy_path)
            self.assertEqual(runtime.control_server.scanner_store_path, scanner_path)
            self.assertEqual(runtime.control_server.api_token, "secret-token")
            self.assertEqual(runtime.app.delivery_policy.default_mode, "framework_direct_send")
            self.assertIn("10000", runtime.app.permission_policy.owners)
            self.assertFalse(runtime.app.permission_policy.high_risk_requires_owner)
            scanner_config = runtime.app.scanner_registry.configs["yunzai"]
            self.assertFalse(scanner_config.enabled)
            self.assertEqual(scanner_config.root_path, str(scanner_root))
            self.assertEqual(scanner_config.metadata["label"], "local-yunzai")
            self.assertIs(
                runtime.control_server.connection_registry,
                runtime.app.adapters["onebot.v11"].connection_registry,
            )

    def test_control_cli_normalizes_and_validates_onebot_paths(self):
        parser = build_parser()
        runtime = create_runtime(
            parser.parse_args(
                [
                    "--onebot-ws",
                    "--onebot-path",
                    " /custom-ws ",
                    "--onebot-path",
                    "/custom-ws",
                    "--onebot-path",
                    "/onebot/v11/ws/",
                ]
            )
        )

        assert runtime.onebot_ws_server is not None
        self.assertEqual(runtime.onebot_ws_server.paths, ("/custom-ws", "/onebot/v11/ws/"))

        with self.assertRaisesRegex(ValueError, "must start with '/'"):
            create_runtime(parser.parse_args(["--onebot-ws", "--onebot-path", "custom-ws"]))

        with self.assertRaisesRegex(ValueError, "must not be empty"):
            create_runtime(parser.parse_args(["--onebot-ws", "--onebot-path", "   "]))

    def test_control_cli_loads_utf8_bom_json_config_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capability_path = root / "capabilities.json"
            policy_path = root / "policies.json"
            scanner_path = root / "scanners.json"
            scanner_root = root / "yunzai"
            capability_path.write_text(
                json.dumps(
                    [
                        {
                            "capability_id": "image.draw",
                            "framework": "yunzai",
                            "adapter": "yunzai.source",
                            "commands": ["#bnn {prompt}"],
                        }
                    ]
                ),
                encoding="utf-8-sig",
            )
            policy_path.write_text(
                json.dumps(
                    {
                        "delivery": {"default_mode": "framework_direct_send"},
                        "permissions": {"owners": ["10000"]},
                    }
                ),
                encoding="utf-8-sig",
            )
            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(scanner_root), "enabled": False}]}),
                encoding="utf-8-sig",
            )

            parser = build_parser()
            runtime = create_runtime(
                parser.parse_args(
                    [
                        "--capabilities",
                        str(capability_path),
                        "--policies",
                        str(policy_path),
                        "--scanners",
                        str(scanner_path),
                    ]
                )
            )

            self.assertIsNotNone(runtime.app.capability_index.get("image.draw"))
            self.assertEqual(runtime.app.delivery_policy.default_mode, "framework_direct_send")
            self.assertIn("10000", runtime.app.permission_policy.owners)
            self.assertFalse(runtime.app.scanner_registry.configs["yunzai"].enabled)

    def test_control_cli_rejects_invalid_policy_file_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp) / "policies.json"
            parser = build_parser()

            policy_path.write_text(json.dumps({"delivery": {"overrides": ["bad"]}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "delivery\\.overrides must be an object"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(json.dumps({"delivery": {"default_mode": "inherit"}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "delivery\\.default_mode must be one of"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(json.dumps({"delivery": {"overrides": {"global": "inherit"}}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "delivery\\.overrides\\.global must be one of"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(json.dumps({"delivery": {"overrides": {"badkey": "superbot_send"}}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "delivery\\.overrides\\.badkey must be one of"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(json.dumps({"permissions": {"owners": [10000]}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "permissions\\.owners must be a list of strings"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(
                json.dumps({"permissions": {"group_whitelist": ["30000", {"bad": "shape"}]}}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "permissions\\.group_whitelist must be a list of strings"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(json.dumps({"policy": {"owners": ["10000"]}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "policy update contains unsupported field"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(
                json.dumps({"delivery": {"default_mode": "superbot_send", "mode": "framework_direct_send"}}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "delivery policy contains unsupported field"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

            policy_path.write_text(json.dumps({"permissions": {"owner": ["10000"]}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "permissions policy contains unsupported field"):
                create_runtime(parser.parse_args(["--policies", str(policy_path)]))

    def test_control_cli_rejects_invalid_capability_file_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            capability_path = Path(tmp) / "capabilities.json"
            parser = build_parser()

            capability_path.write_text(json.dumps(["bad"]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "capability entries must be objects"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(json.dumps([{"framework": "yunzai"}]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "capability entry missing required field: capability_id"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(json.dumps([{"capability_id": ""}]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "capability_id must not be empty"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw"}, {"capability_id": "image.draw"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate capability_id: image\\.draw"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps(
                    [
                        {
                            "capability_id": " image.draw ",
                            "framework": " yunzai ",
                            "adapter": " onebot ",
                            "commands": [" #draw {prompt} "],
                            "natural_language_triggers": [" draw image "],
                            "delivery_mode": " inherit ",
                            "confirmation_policy": " auto ",
                            "risk_level": " low ",
                            "unavailable_reason": " temporarily disabled ",
                            "version_fingerprint": " abc123 ",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            runtime = create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))
            card = runtime.app.capability_index.get("image.draw")
            assert card is not None
            self.assertEqual(card.framework, "yunzai")
            self.assertEqual(card.adapter, "onebot")
            self.assertEqual(card.commands, ["#draw {prompt}"])
            self.assertEqual(card.natural_language_triggers, ["draw image"])
            self.assertEqual(card.delivery_mode, "inherit")
            self.assertEqual(card.confirmation_policy, "auto")
            self.assertEqual(card.risk_level, "low")
            self.assertEqual(card.unavailable_reason, "temporarily disabled")
            self.assertEqual(card.version_fingerprint, "abc123")

            capability_path.write_text(
                json.dumps([{"capability_id": " image.draw "}, {"capability_id": "image.draw"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate capability_id: image\\.draw"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "enabled": "false"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "enabled must be a boolean"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "commands": "#bnn"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "commands must be a list of strings"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "metadata": ["bad"]}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "metadata must be an object"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "permissions": {"role": "owner"}}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "permissions contains unsupported field"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "permissions": {"required": ["owner"]}}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "permissions\\.required must be a string"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "permissions": {"required": "admin"}}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "permissions\\.required must be one of"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "permissions": {"required": "OWNER"}}]),
                encoding="utf-8",
            )
            runtime = create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))
            card = runtime.app.capability_index.get("image.draw")
            assert card is not None
            self.assertEqual(card.permissions, {"required": "owner"})

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "risk": "high"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "capability entry contains unsupported field"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "metadata": {"risk": "custom"}}]),
                encoding="utf-8",
            )
            runtime = create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))
            card = runtime.app.capability_index.get("image.draw")
            assert card is not None
            self.assertEqual(card.metadata["risk"], "custom")

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "delivery_mode": "bad"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "delivery_mode must be one of"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "confirmation_policy": "maybe"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "confirmation_policy must be one of"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

            capability_path.write_text(
                json.dumps([{"capability_id": "image.draw", "risk_level": "wild"}]),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "risk_level must be one of"):
                create_runtime(parser.parse_args(["--capabilities", str(capability_path)]))

    def test_control_cli_rejects_invalid_scanner_file_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            scanner_path = Path(tmp) / "scanners.json"
            parser = build_parser()

            scanner_path.write_text(json.dumps({"scanner": []}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "scanner file contains unsupported field"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(json.dumps({"scanners": [{"root_path": str(Path(tmp))}]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "scanner entry missing required field: framework"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(json.dumps({"scanners": [{"framework": "yunzai"}]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "scanner entry missing required field: root_path"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": 123, "root_path": str(Path(tmp))}]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "scanner\\.framework must be a string"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": ["bad"]}]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "scanner\\.root_path must be a string"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": ""}]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "scanner\\.root_path must not be empty"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(
                json.dumps(
                    {
                        "scanners": [
                            {"framework": "yunzai", "root_path": str(Path(tmp) / "one")},
                            {"framework": "yunzai", "root_path": str(Path(tmp) / "two")},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate scanner framework: yunzai"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(Path(tmp)), "metadata": ["bad"]}]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "scanner metadata must be an object"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(Path(tmp)), "enabledd": False}]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "scanner entry contains unsupported field"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

    def test_control_cli_trims_scanner_file_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_path = root / "scanners.json"
            scanner_root = root / "yunzai"
            scanner_root.mkdir()
            parser = build_parser()

            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": " yunzai ", "root_path": f" {scanner_root} "}]}),
                encoding="utf-8",
            )
            runtime = create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

            config = runtime.app.scanner_registry.configs["yunzai"]
            self.assertEqual(config.framework, "yunzai")
            self.assertEqual(config.root_path, str(scanner_root))

            scanner_path.write_text(
                json.dumps(
                    {
                        "scanners": [
                            {"framework": " yunzai ", "root_path": str(root / "one")},
                            {"framework": "yunzai", "root_path": str(root / "two")},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate scanner framework: yunzai"):
                create_runtime(parser.parse_args(["--scanners", str(scanner_path)]))

    def test_control_cli_reads_tokens_from_environment(self):
        old_api_token = os.environ.get("SUPERBOT_API_TOKEN")
        old_onebot_token = os.environ.get("SUPERBOT_ONEBOT_TOKEN")
        os.environ["SUPERBOT_API_TOKEN"] = " env-api-token \n"
        os.environ["SUPERBOT_ONEBOT_TOKEN"] = "\tenv-ws-token "
        try:
            parser = build_parser()
            runtime = create_runtime(parser.parse_args(["--onebot-ws"]))

            self.assertEqual(runtime.control_server.api_token, "env-api-token")
            assert runtime.onebot_ws_server is not None
            self.assertEqual(runtime.onebot_ws_server.access_token, "env-ws-token")

            override = create_runtime(
                parser.parse_args(["--onebot-ws", "--api-token", " cli-api ", "--onebot-token", "\ncli-ws\t"])
            )
            self.assertEqual(override.control_server.api_token, "cli-api")
            assert override.onebot_ws_server is not None
            self.assertEqual(override.onebot_ws_server.access_token, "cli-ws")
        finally:
            if old_api_token is None:
                os.environ.pop("SUPERBOT_API_TOKEN", None)
            else:
                os.environ["SUPERBOT_API_TOKEN"] = old_api_token
            if old_onebot_token is None:
                os.environ.pop("SUPERBOT_ONEBOT_TOKEN", None)
            else:
                os.environ["SUPERBOT_ONEBOT_TOKEN"] = old_onebot_token

    def test_control_cli_loads_plugin_packages_before_app_creation(self):
        original_handlers = list(DEFAULT_MANAGER.handlers)
        original_import_module = importlib.import_module
        original_iter_modules = pkgutil.iter_modules
        package = ModuleType("demo_plugins")
        package.__path__ = ["demo_plugins"]
        child = ModuleType("demo_plugins.echo")
        calls = []

        def fake_import_module(name):
            if name == "demo_plugins":
                return package
            if name == "demo_plugins.echo":
                @DEFAULT_MANAGER.on_message()
                async def loaded_handler(bot, event):
                    calls.append(event.message.plain_text)

                return child
            return original_import_module(name)

        def fake_iter_modules(path, prefix=""):
            if path == package.__path__:
                yield pkgutil.ModuleInfo(None, prefix + "echo", False)
                return
            yield from original_iter_modules(path, prefix)

        try:
            DEFAULT_MANAGER.handlers.clear()
            importlib.import_module = fake_import_module
            pkgutil.iter_modules = fake_iter_modules
            parser = build_parser()
            runtime = create_runtime(parser.parse_args(["--plugins", "demo_plugins"]))
            adapter = runtime.app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))

            self.assertEqual(DEFAULT_MANAGER.handlers, runtime.app.plugin_manager.handlers)
            DEFAULT_MANAGER.handlers.clear()
            asyncio.run(
                runtime.app.handle_event(
                    adapter.get_bot("10000"),
                    MessageEvent(type="message", detail_type="private", user_id="20000", message=Message("loaded")),
                )
            )

            self.assertEqual(calls, ["loaded"])
        finally:
            importlib.import_module = original_import_module
            pkgutil.iter_modules = original_iter_modules
            DEFAULT_MANAGER.handlers[:] = original_handlers

    def test_control_cli_recursively_loads_plugin_subpackages(self):
        original_handlers = list(DEFAULT_MANAGER.handlers)
        original_import_module = importlib.import_module
        original_iter_modules = pkgutil.iter_modules
        package = ModuleType("nested_plugins")
        package.__path__ = ["nested_plugins"]
        subpackage = ModuleType("nested_plugins.group")
        subpackage.__path__ = ["nested_plugins/group"]
        leaf = ModuleType("nested_plugins.group.echo")
        calls = []

        def fake_import_module(name):
            if name == "nested_plugins":
                return package
            if name == "nested_plugins.group":
                return subpackage
            if name == "nested_plugins.group.echo":
                @DEFAULT_MANAGER.on_message()
                async def nested_handler(bot, event):
                    calls.append(event.message.plain_text)

                return leaf
            return original_import_module(name)

        def fake_iter_modules(path, prefix=""):
            if path == package.__path__:
                yield pkgutil.ModuleInfo(None, prefix + "group", True)
                return
            if path == subpackage.__path__:
                yield pkgutil.ModuleInfo(None, prefix + "echo", False)
                return
            yield from original_iter_modules(path, prefix)

        try:
            DEFAULT_MANAGER.handlers.clear()
            importlib.import_module = fake_import_module
            pkgutil.iter_modules = fake_iter_modules
            parser = build_parser()
            runtime = create_runtime(parser.parse_args(["--plugins", "nested_plugins"]))
            adapter = runtime.app.register_adapter(OneBotV11Adapter(api_client=lambda bot, action, params: None))

            DEFAULT_MANAGER.handlers.clear()
            asyncio.run(
                runtime.app.handle_event(
                    adapter.get_bot("10000"),
                    MessageEvent(type="message", detail_type="private", user_id="20000", message=Message("nested")),
                )
            )

            self.assertEqual(calls, ["nested"])
        finally:
            importlib.import_module = original_import_module
            pkgutil.iter_modules = original_iter_modules
            DEFAULT_MANAGER.handlers[:] = original_handlers

    def test_control_cli_rejects_shared_http_and_ws_port(self):
        parser = build_parser()
        args = parser.parse_args(["--onebot-ws", "--onebot-port", "8612"])

        with self.assertRaisesRegex(ValueError, "different ports"):
            create_runtime(args)

    def test_control_cli_rejects_onebot_ws_start_without_websockets_before_http_start(self):
        original_find_spec = control_cli.importlib.util.find_spec
        original_start = control_cli.ControlServer.start
        started = []

        def fake_find_spec(name, *args, **kwargs):
            if name == "websockets":
                return None
            return original_find_spec(name, *args, **kwargs)

        def fake_start(server):
            started.append(server)
            raise AssertionError("control server should not start when websocket dependency is missing")

        control_cli.importlib.util.find_spec = fake_find_spec
        control_cli.ControlServer.start = fake_start
        try:
            stderr = io.StringIO()
            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stderr(stderr):
                    control_main(["--onebot-ws"])

            self.assertEqual(raised.exception.code, 2)
            self.assertEqual(started, [])
            self.assertIn("optional 'websockets' dependency", stderr.getvalue())

            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                control_main(["--onebot-ws", "--scan-once"])
            self.assertEqual(json.loads(stdout.getvalue()), {"scans": []})
            self.assertEqual(started, [])
        finally:
            control_cli.importlib.util.find_spec = original_find_spec
            control_cli.ControlServer.start = original_start

    def test_control_cli_reports_http_start_failure_without_traceback(self):
        original_start = control_cli.ControlServer.start
        original_sleep_forever = control_cli._sleep_forever

        def fake_start(server):
            raise OSError("address already in use")

        def fake_sleep_forever():
            raise AssertionError("sleep loop should not start when HTTP startup fails")

        control_cli.ControlServer.start = fake_start
        control_cli._sleep_forever = fake_sleep_forever
        try:
            stderr = io.StringIO()
            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stderr(stderr):
                    control_main([])

            self.assertEqual(raised.exception.code, 1)
            message = stderr.getvalue()
            self.assertIn("failed to start HTTP control server", message)
            self.assertIn("address already in use", message)
            self.assertNotIn("Traceback", message)
        finally:
            control_cli.ControlServer.start = original_start
            control_cli._sleep_forever = original_sleep_forever

    def test_control_cli_init_config_writes_non_destructive_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / ".superbot"
            output = io.StringIO()

            with contextlib.redirect_stdout(output):
                control_main(["--init-config", str(config_dir)])

            payload = json.loads(output.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual({Path(item["path"]).name: item["status"] for item in payload["files"]}, {
                "capabilities.json": "created",
                "policies.json": "created",
                "scanners.json": "created",
                "llm-provider.json": "created",
            })
            self.assertEqual(json.loads((config_dir / "capabilities.json").read_text(encoding="utf-8")), [])
            self.assertEqual(json.loads((config_dir / "scanners.json").read_text(encoding="utf-8")), {"scanners": []})
            llm_provider = json.loads((config_dir / "llm-provider.json").read_text(encoding="utf-8"))
            self.assertFalse(llm_provider["provider"]["json_mode"])
            policies = json.loads((config_dir / "policies.json").read_text(encoding="utf-8"))
            self.assertEqual(policies["delivery"]["default_mode"], "superbot_send")
            self.assertTrue(policies["permissions"]["high_risk_requires_owner"])

            (config_dir / "capabilities.json").write_text("custom\n", encoding="utf-8")
            second_output = io.StringIO()
            with contextlib.redirect_stdout(second_output):
                control_main(["--init-config", str(config_dir)])

            second_payload = json.loads(second_output.getvalue())
            self.assertEqual({Path(item["path"]).name: item["status"] for item in second_payload["files"]}, {
                "capabilities.json": "exists",
                "policies.json": "exists",
                "scanners.json": "exists",
                "llm-provider.json": "exists",
            })
            self.assertEqual((config_dir / "capabilities.json").read_text(encoding="utf-8"), "custom\n")

    def test_control_cli_init_config_rejects_file_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "config-file"
            target.write_text("", encoding="utf-8")
            stderr = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stderr(stderr):
                    control_main(["--init-config", str(target)])

            self.assertEqual(raised.exception.code, 2)
            self.assertIn("init-config target exists but is not a directory", stderr.getvalue())

    def test_control_cli_validation_reports_missing_enabled_scanner_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(root / "missing-yunzai")}]}),
                encoding="utf-8",
            )
            parser = build_parser()
            runtime = create_runtime(parser.parse_args(["--scanners", str(scanner_path), "--validate-config"]))

            payload = validation_payload(runtime)

            self.assertFalse(payload["ok"])
            self.assertEqual(payload["summary"]["errors"], 1)
            codes = {item["code"] for item in payload["diagnostics"]}
            self.assertIn("scanner_root_missing", codes)
            self.assertIn("control_api_without_token", codes)

    def test_control_cli_validation_reports_invalid_onebot_paths(self):
        parser = build_parser()
        runtime = create_runtime(parser.parse_args(["--api-token", "secret-token", "--validate-config"]))
        runtime.onebot_ws_server = SimpleNamespace(
            port=4612,
            access_token="ws-secret",
            paths=("", "custom-ws", "/onebot/v11/ws", " /onebot/v11/ws "),
        )

        payload = validation_payload(runtime)

        self.assertFalse(payload["ok"])
        codes = {item["code"] for item in payload["diagnostics"]}
        self.assertIn("onebot_path_empty", codes)
        self.assertIn("onebot_path_invalid", codes)
        self.assertIn("onebot_path_duplicate", codes)

    def test_control_cli_validation_reports_invalid_delivery_policy(self):
        parser = build_parser()
        runtime = create_runtime(parser.parse_args(["--api-token", "secret-token", "--validate-config"]))
        runtime.app.delivery_policy.default_mode = "inherit"
        runtime.app.delivery_policy.overrides["global"] = "inherit"
        runtime.app.delivery_policy.overrides["badkey"] = "superbot_send"

        payload = validation_payload(runtime)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["summary"]["errors"], 3)
        codes = {item["code"] for item in payload["diagnostics"]}
        self.assertIn("delivery_default_mode_invalid", codes)
        self.assertIn("delivery_override_invalid", codes)
        self.assertIn("delivery_override_key_invalid", codes)

    def test_control_cli_validation_reports_invalid_permission_policy_ids(self):
        parser = build_parser()
        runtime = create_runtime(parser.parse_args(["--api-token", "secret-token", "--validate-config"]))
        runtime.app.permission_policy.owners = {"10000", " "}
        runtime.app.permission_policy.user_whitelist = {"20000", 30000}
        runtime.app.permission_policy.group_blacklist = {"primary": "30000"}

        payload = validation_payload(runtime)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["summary"]["errors"], 3)
        diagnostics = payload["diagnostics"]
        codes = {item["code"] for item in diagnostics}
        self.assertIn("permission_policy_id_empty", codes)
        self.assertIn("permission_policy_id_invalid", codes)
        self.assertIn("permission_policy_id_set_invalid", codes)
        fields = {item.get("data", {}).get("field") for item in diagnostics if item["code"].startswith("permission_")}
        self.assertEqual(fields, {"owners", "user_whitelist", "group_blacklist"})

    def test_control_cli_validation_reports_invalid_capability_policy_fields(self):
        parser = build_parser()
        runtime = create_runtime(parser.parse_args(["--api-token", "secret-token", "--validate-config"]))
        card = CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="yunzai.source")
        card.delivery_mode = "bad"
        card.confirmation_policy = "maybe"
        card.risk_level = "wild"
        card.permissions = {"required": "admin"}
        runtime.app.capability_index.add(card)

        payload = validation_payload(runtime)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["summary"]["errors"], 4)
        codes = {item["code"] for item in payload["diagnostics"]}
        self.assertIn("capability_delivery_mode_invalid", codes)
        self.assertIn("capability_confirmation_policy_invalid", codes)
        self.assertIn("capability_risk_level_invalid", codes)
        self.assertIn("capability_permissions_invalid", codes)

    def test_control_cli_validate_config_prints_json_and_exits_nonzero_on_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(root / "missing-yunzai")}]}),
                encoding="utf-8",
            )
            output = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stdout(output):
                    control_main(["--scanners", str(scanner_path), "--validate-config"])

            self.assertEqual(raised.exception.code, 2)
            payload = json.loads(output.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["summary"]["errors"], 1)

    def test_control_cli_validate_config_prints_json_for_load_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp) / "policies.json"
            policy_path.write_text(json.dumps({"delivery": "bad"}), encoding="utf-8")
            output = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stdout(output):
                    control_main(["--policies", str(policy_path), "--validate-config"])

            self.assertEqual(raised.exception.code, 2)
            payload = json.loads(output.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["diagnostics"][0]["code"], "runtime_config_load_failed")
            self.assertIn("delivery must be an object", payload["diagnostics"][0]["message"])

    def test_control_cli_validate_config_prints_json_for_capability_load_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            capability_path = Path(tmp) / "capabilities.json"
            capability_path.write_text(json.dumps([{"framework": "yunzai"}]), encoding="utf-8")
            output = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stdout(output):
                    control_main(["--capabilities", str(capability_path), "--validate-config"])

            self.assertEqual(raised.exception.code, 2)
            payload = json.loads(output.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["diagnostics"][0]["code"], "runtime_config_load_failed")
            self.assertIn("capability entry missing required field: capability_id", payload["diagnostics"][0]["message"])

    def test_control_cli_validation_allows_warning_only_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps(
                    {
                        "scanners": [
                            {
                                "framework": "yunzai",
                                "root_path": str(root / "disabled-yunzai"),
                                "enabled": False,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            parser = build_parser()
            runtime = create_runtime(
                parser.parse_args(["--api-token", "secret-token", "--scanners", str(scanner_path), "--validate-config"])
            )

            payload = validation_payload(runtime)

            self.assertTrue(payload["ok"])
            self.assertEqual(payload["summary"]["errors"], 0)
            codes = {item["code"] for item in payload["diagnostics"]}
            self.assertIn("scanner_root_missing", codes)
            self.assertIn("onebot_ws_disabled", codes)

    def test_control_cli_strict_validation_fails_warning_only_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps(
                    {
                        "scanners": [
                            {
                                "framework": "yunzai",
                                "root_path": str(root / "disabled-yunzai"),
                                "enabled": False,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            parser = build_parser()
            runtime = create_runtime(
                parser.parse_args(
                    [
                        "--api-token",
                        "secret-token",
                        "--scanners",
                        str(scanner_path),
                        "--validate-config",
                        "--strict-validate-config",
                    ]
                )
            )

            payload = validation_payload(runtime, strict=True)

            self.assertFalse(payload["ok"])
            self.assertEqual(payload["summary"]["errors"], 1)
            self.assertEqual(payload["summary"]["warnings"], 1)
            diagnostics = {item["code"]: item for item in payload["diagnostics"]}
            self.assertIn("scanner_root_missing", diagnostics)
            self.assertIn("strict_validation_failed", diagnostics)
            self.assertEqual(
                diagnostics["strict_validation_failed"]["data"]["warning_codes"],
                ["scanner_root_missing"],
            )

    def test_control_cli_strict_validate_config_exits_nonzero_on_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps(
                    {
                        "scanners": [
                            {
                                "framework": "yunzai",
                                "root_path": str(root / "disabled-yunzai"),
                                "enabled": False,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            output = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stdout(output):
                    control_main(
                        [
                            "--api-token",
                            "secret-token",
                            "--scanners",
                            str(scanner_path),
                            "--validate-config",
                            "--strict-validate-config",
                        ]
                    )

            self.assertEqual(raised.exception.code, 2)
            payload = json.loads(output.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["summary"]["errors"], 1)
            self.assertEqual(payload["diagnostics"][-1]["code"], "strict_validation_failed")

    def test_control_cli_require_production_config_rejects_weak_start_before_http_start(self):
        original_start = control_cli.ControlServer.start
        started = []

        def fake_start(server):
            started.append(server)
            raise AssertionError("control server should not start when production config is incomplete")

        control_cli.ControlServer.start = fake_start
        try:
            stderr = io.StringIO()
            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stderr(stderr):
                    control_main(["--require-production-config"])

            self.assertEqual(raised.exception.code, 2)
            self.assertEqual(started, [])
            message = stderr.getvalue()
            self.assertIn("production config check failed", message)
            self.assertIn("production_control_api_token_required", message)
            self.assertIn("production_onebot_ws_required", message)
        finally:
            control_cli.ControlServer.start = original_start

    def test_control_cli_validate_config_with_production_gate_prints_json(self):
        output = io.StringIO()

        with self.assertRaises(SystemExit) as raised:
            with contextlib.redirect_stdout(output):
                control_main(["--validate-config", "--require-production-config"])

        self.assertEqual(raised.exception.code, 2)
        payload = json.loads(output.getvalue())
        self.assertFalse(payload["ok"])
        codes = {item["code"] for item in payload["diagnostics"]}
        self.assertIn("production_control_api_token_required", codes)
        self.assertIn("production_onebot_ws_required", codes)
        self.assertIn("strict_validation_failed", codes)

    def test_control_cli_production_validation_rejects_placeholder_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            framework_root = root / "yunzai"
            framework_root.mkdir()
            capability_path = root / "capabilities.json"
            policy_path = root / "policies.json"
            scanner_path = root / "scanners.json"
            capability_path.write_text("[]\n", encoding="utf-8")
            policy_path.write_text(
                json.dumps(
                    {
                        "delivery": {"default_mode": "superbot_send", "overrides": {}},
                        "permissions": {
                            "owners": ["10000"],
                            "user_whitelist": [],
                            "user_blacklist": [],
                            "group_whitelist": [],
                            "group_blacklist": [],
                            "high_risk_requires_owner": True,
                        },
                    }
                ),
                encoding="utf-8",
            )
            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(framework_root)}]}),
                encoding="utf-8",
            )
            parser = build_parser()
            runtime = create_runtime(
                parser.parse_args(
                    [
                        "--capabilities",
                        str(capability_path),
                        "--policies",
                        str(policy_path),
                        "--scanners",
                        str(scanner_path),
                        "--api-token",
                        "change-me",
                        "--onebot-ws",
                        "--onebot-token",
                        "ws-change-me",
                        "--enable-task-orchestrator",
                    ]
                )
            )
            runtime.app.capability_index.add(
                CapabilityCard(
                    capability_id="yunzai.paint",
                    framework="yunzai",
                    adapter="yunzai.source",
                    delivery_mode="superbot_send",
                )
            )

            payload = validation_payload(runtime, strict=True, production=True)

        self.assertFalse(payload["ok"])
        codes = {item["code"] for item in payload["diagnostics"]}
        self.assertIn("control_api_token_placeholder", codes)
        self.assertIn("onebot_ws_token_placeholder", codes)
        self.assertIn("production_control_api_token_placeholder", codes)
        self.assertIn("production_onebot_ws_token_placeholder", codes)

    def test_control_cli_production_validation_allows_hardened_scanned_runtime(self):
        original_find_spec = control_cli.importlib.util.find_spec

        def fake_find_spec(name, *args, **kwargs):
            if name == "websockets":
                return SimpleNamespace(name="websockets")
            return original_find_spec(name, *args, **kwargs)

        control_cli.importlib.util.find_spec = fake_find_spec
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                plugin = root / "yunzai" / "plugins" / "paint"
                plugin.mkdir(parents=True)
                (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
                capability_path = root / "capabilities.json"
                policy_path = root / "policies.json"
                scanner_path = root / "scanners.json"
                capability_path.write_text("[]\n", encoding="utf-8")
                policy_path.write_text(
                    json.dumps(
                        {
                            "delivery": {"default_mode": "superbot_send", "overrides": {}},
                            "permissions": {
                                "owners": ["10000"],
                                "user_whitelist": [],
                                "user_blacklist": [],
                                "group_whitelist": [],
                                "group_blacklist": [],
                                "high_risk_requires_owner": True,
                            },
                        }
                    ),
                    encoding="utf-8",
                )
                scanner_path.write_text(
                    json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(root / "yunzai")}]}),
                    encoding="utf-8",
                )
                parser = build_parser()
                runtime = create_runtime(
                    parser.parse_args(
                        [
                            "--capabilities",
                            str(capability_path),
                            "--policies",
                            str(policy_path),
                            "--scanners",
                            str(scanner_path),
                            "--api-token",
                            "secret-token",
                            "--onebot-ws",
                            "--onebot-token",
                            "ws-secret",
                            "--enable-task-orchestrator",
                        ]
                    )
                )
                scan_configured(runtime, persist=True)

                payload = validation_payload(runtime, strict=True, production=True)

            self.assertTrue(payload["ok"], payload)
            self.assertEqual(payload["summary"]["errors"], 0)
            self.assertEqual(payload["summary"]["warnings"], 0)
        finally:
            control_cli.importlib.util.find_spec = original_find_spec

    def test_control_cli_scan_configured_persists_capabilities(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "yunzai"
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
            capability_path = Path(tmp) / "capabilities.json"
            scanner_path = Path(tmp) / "scanners.json"
            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(root)}]}),
                encoding="utf-8",
            )
            parser = build_parser()
            args = parser.parse_args(
                [
                    "--capabilities",
                    str(capability_path),
                    "--scanners",
                    str(scanner_path),
                    "--scan-once",
                ]
            )
            runtime = create_runtime(args)

            summary = scan_configured(runtime)

            self.assertEqual(summary[0]["framework"], "yunzai")
            self.assertEqual(summary[0]["learned_capabilities"], 1)
            self.assertIsNotNone(CapabilityIndex.load(capability_path).get("yunzai.paint.image.draw"))

    def test_control_cli_scan_once_exits_nonzero_when_scanner_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capability_path = root / "capabilities.json"
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(root / "missing-yunzai")}]}),
                encoding="utf-8",
            )
            output = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stdout(output):
                    control_main(["--capabilities", str(capability_path), "--scanners", str(scanner_path), "--scan-once"])

            self.assertEqual(raised.exception.code, 2)
            payload = json.loads(output.getvalue())
            self.assertIn("missing-yunzai", payload["scans"][0]["error"])

    def test_control_cli_scan_on_start_exits_nonzero_when_scanner_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capability_path = root / "capabilities.json"
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps({"scanners": [{"framework": "yunzai", "root_path": str(root / "missing-yunzai")}]}),
                encoding="utf-8",
            )
            output = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stdout(output):
                    control_main(
                        [
                            "--capabilities",
                            str(capability_path),
                            "--scanners",
                            str(scanner_path),
                            "--scan-on-start",
                        ]
                    )

            self.assertEqual(raised.exception.code, 2)
            payload = json.loads(output.getvalue())
            self.assertIn("missing-yunzai", payload["scans"][0]["error"])

    def test_control_cli_scan_on_start_does_not_persist_partial_success_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            yunzai_root = root / "yunzai"
            plugin = yunzai_root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
            capability_path = root / "capabilities.json"
            capability_path.write_text("[]\n", encoding="utf-8")
            scanner_path = root / "scanners.json"
            scanner_path.write_text(
                json.dumps(
                    {
                        "scanners": [
                            {"framework": "nonebot", "root_path": str(root / "missing-nonebot")},
                            {"framework": "yunzai", "root_path": str(yunzai_root)},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            output = io.StringIO()

            with self.assertRaises(SystemExit) as raised:
                with contextlib.redirect_stdout(output):
                    control_main(
                        [
                            "--capabilities",
                            str(capability_path),
                            "--scanners",
                            str(scanner_path),
                            "--scan-on-start",
                        ]
                    )

            self.assertEqual(raised.exception.code, 2)
            payload = json.loads(output.getvalue())
            self.assertTrue(any(item["error"] for item in payload["scans"]))
            self.assertTrue(any(item["learned_capabilities"] == 1 for item in payload["scans"]))
            self.assertEqual(json.loads(capability_path.read_text(encoding="utf-8")), [])

    async def _spin(self):
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    async def test_task_orchestrator_runs_confirmed_superbot_delivery_flow(self):
        calls = []

        async def api_client(bot, action, params):
            calls.append((action, params))
            return {"ok": True}

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=api_client))
        app.capability_index.add(
            CapabilityCard(
                capability_id="image.draw",
                framework="yunzai",
                adapter="yunzai.source",
                commands=["#bnn {prompt}"],
                natural_language_triggers=["画图"],
                metadata={"command_template": "#bnn {prompt}"},
            )
        )

        async def executor(result):
            return {"message": f"sent:{result.payload['command']}"}

        orchestrator = TaskOrchestrator(app.capability_index, trace_log=app.trace_log, bridge_executor=executor)
        bot = adapter.get_bot("10000")
        event = MessageEvent(
            type="message",
            detail_type="group",
            self_id="10000",
            user_id="20000",
            group_id="30000",
            message=Message("菲比 帮我画图 小猫"),
        )

        result = await orchestrator.handle_message(bot, event)

        self.assertTrue(result.handled)
        self.assertEqual(result.reason, "completed")
        sent_texts = [params["message"][0]["data"]["text"] for _, params in calls]
        self.assertEqual(sent_texts, ["启动超级菲比...", "sent:#bnn 小猫", "任务结束..."])
        traces = app.trace_log.to_list()
        trigger_trace = next(trace for trace in traces if trace["stage"] == "trigger")
        bridge_trace = next(trace for trace in traces if trace["stage"] == "bridge")
        delivery_trace = next(trace for trace in traces if trace["stage"] == "delivery")
        self.assertEqual(trigger_trace["data"]["target_capability"], "image.draw")
        self.assertEqual(trigger_trace["data"]["session"]["group_id"], "30000")
        self.assertEqual(bridge_trace["data"]["capability_id"], "image.draw")
        self.assertEqual(bridge_trace["data"]["payload"]["session"]["group_id"], "30000")
        self.assertEqual(delivery_trace["data"]["capability_id"], "image.draw")
        self.assertTrue(result.dispatch_id)
        self.assertEqual(trigger_trace["data"]["dispatch_id"], result.dispatch_id)
        self.assertEqual(bridge_trace["data"]["dispatch_id"], result.dispatch_id)
        self.assertEqual(delivery_trace["data"]["dispatch_id"], result.dispatch_id)

    async def test_task_orchestrator_bridges_scanned_command_frameworks(self):
        for framework in ("astrbot", "nonebot", "gsuid_core", "koishi", "kivibot"):
            with self.subTest(framework=framework):
                calls = []
                bridge_results = []

                async def api_client(bot, action, params):
                    calls.append((action, params))
                    return {"ok": True}

                async def executor(result):
                    bridge_results.append(result)
                    return {"message": "done"}

                app = SuperBot()
                adapter = app.register_adapter(OneBotV11Adapter(api_client=api_client))
                app.capability_index.add(
                    CapabilityCard(
                        capability_id=f"{framework}.weather",
                        framework=framework,
                        adapter=f"{framework}.source",
                        commands=["weather {prompt}"],
                        natural_language_triggers=["weather"],
                        metadata={"command_template": "weather {prompt}"},
                    )
                )
                orchestrator = TaskOrchestrator(app.capability_index, bridge_executor=executor)
                event = MessageEvent(
                    type="message",
                    detail_type="group",
                    self_id="10000",
                    user_id="20000",
                    group_id="30000",
                    message=Message("superbot weather tomorrow"),
                )

                result = await orchestrator.handle_message(adapter.get_bot("10000"), event)

                self.assertEqual(result.reason, "completed")
                self.assertEqual(len(bridge_results), 1)
                self.assertEqual(bridge_results[0].framework, framework)
                self.assertEqual(bridge_results[0].payload["type"], "message_command")
                self.assertEqual(bridge_results[0].payload["command"], "weather tomorrow")
                sent_texts = [params["message"][0]["data"]["text"] for _, params in calls]
                self.assertEqual(sent_texts[-2], "done")

    async def test_message_command_bridge_fills_unknown_template_slots_from_prompt(self):
        card = CapabilityCard(
            capability_id="weather.lookup",
            framework="nonebot",
            adapter="nonebot.source",
            commands=["weather {location}"],
            metadata={"command_template": "weather {location}"},
        )

        bridge = MessageCommandBridge("nonebot")
        result = bridge.build(CapabilityCall(card=card, arguments={"prompt": "北京明天"}))
        missing_prompt = bridge.build(CapabilityCall(card=card, arguments={}))

        self.assertEqual(result.payload["command"], "weather 北京明天")
        self.assertEqual(missing_prompt.payload["command"], "weather")

    async def test_app_task_orchestrator_sends_bridge_command_through_onebot(self):
        calls = []

        async def api_client(bot, action, params):
            calls.append((action, params))
            return {"ok": True}

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=api_client))
        app.capability_index.add(
            CapabilityCard(
                capability_id="image.draw",
                framework="yunzai",
                adapter="yunzai.source",
                commands=["#bnn {prompt}"],
                natural_language_triggers=["画图"],
                metadata={"command_template": "#bnn {prompt}"},
            )
        )
        orchestrator = app.create_task_orchestrator()
        bot = adapter.get_bot("10000")
        event = MessageEvent(
            type="message",
            detail_type="group",
            self_id="10000",
            user_id="20000",
            group_id="30000",
            message=Message("菲比 画图 小猫"),
        )

        result = await orchestrator.handle_message(bot, event)

        self.assertEqual(result.reason, "completed")
        sent_texts = [params["message"][0]["data"]["text"] for _, params in calls]
        self.assertEqual(sent_texts[0], "启动超级菲比...")
        self.assertEqual(sent_texts[1], "#bnn 小猫")
        self.assertEqual(sent_texts[-2:], ["已转发到目标框架：#bnn 小猫", "任务结束..."])
        self.assertEqual(calls[1][0], "send_group_msg")
        self.assertEqual(calls[1][1]["group_id"], 30000)
        self.assertEqual(result.output["action"], "send_group_msg")
        self.assertEqual(result.output["target"], {"type": "group", "group_id": "30000"})
        self.assertEqual(result.output["capability_id"], "image.draw")
        delivery_trace = next(trace for trace in app.trace_log.to_list() if trace["stage"] == "delivery")
        self.assertEqual(delivery_trace["data"]["action"], "send_group_msg")
        self.assertEqual(delivery_trace["data"]["target"], {"type": "group", "group_id": "30000"})

    async def test_onebot_message_command_executor_routes_by_present_ids_not_truthiness(self):
        calls = []

        async def api_client(bot, action, params):
            calls.append((action, params))
            return {"ok": True}

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=api_client))
        executor = OneBotMessageCommandExecutor(adapter, default_self_id="10000")

        await executor(
            SimpleNamespace(
                payload={
                    "type": "message_command",
                    "command": "ping",
                    "session": {"group_id": 0, "user_id": 20000},
                }
            )
        )
        await executor(
            SimpleNamespace(
                payload={
                    "type": "message_command",
                    "command": "ping",
                    "session": {"group_id": " ", "user_id": "20000"},
                }
            )
        )

        self.assertEqual(calls[0][0], "send_group_msg")
        self.assertEqual(calls[0][1]["group_id"], 0)
        self.assertEqual(calls[1][0], "send_private_msg")
        self.assertEqual(calls[1][1]["user_id"], 20000)

    async def test_task_orchestrator_delivery_override_does_not_mutate_capability_card(self):
        outputs = []

        async def api_client(bot, action, params):
            return {"ok": True}

        async def executor(result):
            outputs.append({"delivery_mode": result.delivery_mode, "expects_result": result.expects_result})
            return {"message": "done"}

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=api_client))
        card = CapabilityCard(
            capability_id="image.draw",
            framework="yunzai",
            adapter="yunzai.source",
            commands=["#bnn {prompt}"],
            natural_language_triggers=["画图"],
            delivery_mode="superbot_send",
            metadata={"command_template": "#bnn {prompt}"},
        )
        app.capability_index.add(card)
        app.delivery_policy.overrides["group:30000"] = "framework_direct_send"
        orchestrator = TaskOrchestrator(
            app.capability_index,
            delivery_policy=app.delivery_policy,
            trace_log=app.trace_log,
            bridge_executor=executor,
        )
        bot = adapter.get_bot("10000")

        group_event = MessageEvent(
            type="message",
            detail_type="group",
            self_id="10000",
            user_id="20000",
            group_id="30000",
            message=Message("菲比 画图 小猫"),
        )
        private_event = MessageEvent(
            type="message",
            detail_type="private",
            self_id="10000",
            user_id="20000",
            message=Message("菲比 画图 小狗"),
        )

        group_result = await orchestrator.handle_message(bot, group_event)
        private_result = await orchestrator.handle_message(bot, private_event)

        self.assertEqual(group_result.bridge_result.delivery_mode, "framework_direct_send")
        self.assertFalse(group_result.bridge_result.expects_result)
        self.assertEqual(private_result.bridge_result.delivery_mode, "superbot_send")
        self.assertTrue(private_result.bridge_result.expects_result)
        self.assertEqual(card.delivery_mode, "superbot_send")
        self.assertEqual(outputs[0]["delivery_mode"], "framework_direct_send")
        self.assertEqual(outputs[1]["delivery_mode"], "superbot_send")

    def test_delivery_policy_default_mode_applies_to_inherited_capabilities(self):
        policy = DeliveryPolicyResolver(default_mode="framework_direct_send")
        inherited = CapabilityCard(capability_id="image.draw", framework="yunzai", adapter="yunzai.source")
        explicit = CapabilityCard(
            capability_id="music.play",
            framework="nonebot",
            adapter="nonebot.source",
            delivery_mode="superbot_send",
        )

        self.assertEqual(inherited.delivery_mode, "inherit")
        self.assertEqual(policy.resolve(inherited), "framework_direct_send")
        self.assertEqual(policy.resolve(explicit), "superbot_send")

        policy.overrides["framework:yunzai"] = "superbot_send"
        self.assertEqual(
            policy.resolve(inherited, DeliveryContext(framework="yunzai", capability_id="image.draw")),
            "superbot_send",
        )

    def test_delivery_policy_override_key_order_supports_known_formats(self):
        policy = DeliveryPolicyResolver(default_mode="superbot_send")
        card = CapabilityCard(
            capability_id="image.draw",
            framework="yunzai",
            adapter="yunzai.source",
            metadata={"plugin_name": "paint"},
        )
        context = DeliveryContext(
            framework="yunzai",
            plugin="paint",
            capability_id="image.draw",
            group_id="30000",
            user_id="20000",
        )
        policy.overrides = {
            "global": "framework_direct_send",
            "framework:yunzai": "superbot_send",
        }
        self.assertEqual(policy.resolve(card, context), "superbot_send")

        policy.overrides["plugin:yunzai:paint"] = "framework_direct_send"
        self.assertEqual(policy.resolve(card, context), "framework_direct_send")

        policy.overrides["capability:image.draw"] = "superbot_send"
        self.assertEqual(policy.resolve(card, context), "superbot_send")

        policy.overrides["group:30000"] = "framework_direct_send"
        self.assertEqual(policy.resolve(card, context), "framework_direct_send")

        policy.overrides["user:20000"] = "superbot_send"
        self.assertEqual(policy.resolve(card, context), "superbot_send")

    def test_permission_policy_enforces_capability_required_owner_and_rejects_invalid_required_values(self):
        policy = PermissionPolicy(owners={"10000"}, high_risk_requires_owner=False)
        card = CapabilityCard(
            capability_id="image.draw",
            framework="yunzai",
            adapter="yunzai.source",
            permissions={"required": "owner"},
        )

        non_owner = policy.check(card, PermissionSubject(user_id="20000"))
        owner = policy.check(card, PermissionSubject(user_id="10000"))
        spaced_owner = policy.check(card, PermissionSubject(user_id=" 10000 "))
        spaced_policy_owner = PermissionPolicy(owners={" 10000 "}, high_risk_requires_owner=False).check(
            card,
            PermissionSubject(user_id="10000"),
        )
        string_policy_owner = PermissionPolicy(owners=" 10000 ", high_risk_requires_owner=False).check(
            card,
            PermissionSubject(user_id="10000"),
        )

        self.assertFalse(non_owner.allowed)
        self.assertEqual(non_owner.reason, "owner_required")
        self.assertTrue(owner.allowed)
        self.assertTrue(spaced_owner.allowed)
        self.assertTrue(spaced_policy_owner.allowed)
        self.assertTrue(string_policy_owner.allowed)

        card.permissions = {"required": ["owner"]}
        invalid_shape = policy.check(card, PermissionSubject(user_id="10000"))
        self.assertFalse(invalid_shape.allowed)
        self.assertEqual(invalid_shape.reason, "capability_permission_invalid")

        card.permissions = {"required": "admin"}
        invalid_value = policy.check(card, PermissionSubject(user_id="10000"))
        self.assertFalse(invalid_value.allowed)
        self.assertEqual(invalid_value.reason, "capability_permission_invalid")

    async def test_enable_task_orchestrator_wires_runtime_message_dispatch(self):
        api_calls = []
        fallback_messages = []
        manager = PluginManager()

        async def api_client(bot, action, params):
            api_calls.append((action, params))
            return {"ok": True}

        app = SuperBot(plugin_manager=manager)
        app.register_adapter(OneBotV11Adapter(api_client=api_client))
        app.capability_index.add(
            CapabilityCard(
                capability_id="image.draw",
                framework="yunzai",
                adapter="yunzai.source",
                commands=["#bnn {prompt}"],
                natural_language_triggers=["画图"],
                metadata={"command_template": "#bnn {prompt}"},
            )
        )
        orchestrator = app.enable_task_orchestrator(priority=1)
        self.assertIs(app.enable_task_orchestrator(priority=1), orchestrator)

        @manager.on_message(priority=50)
        async def fallback(bot, event):
            fallback_messages.append(event.message.plain_text)

        await app.feed_event(
            "onebot.v11",
            {
                "self_id": 10000,
                "post_type": "message",
                "message_type": "group",
                "group_id": 30000,
                "user_id": 20000,
                "message": "菲比 画图 小猫",
                "raw_message": "菲比 画图 小猫",
            },
        )
        await app.feed_event(
            "onebot.v11",
            {
                "self_id": 10000,
                "post_type": "message",
                "message_type": "group",
                "group_id": 30000,
                "user_id": 20000,
                "message": "hello",
                "raw_message": "hello",
            },
        )

        sent_texts = [params["message"][0]["data"]["text"] for _, params in api_calls]
        self.assertEqual(sent_texts[:2], ["启动超级菲比...", "#bnn 小猫"])
        self.assertEqual(fallback_messages, ["hello"])

    async def test_task_orchestrator_reports_bridge_executor_failure(self):
        calls = []

        async def api_client(bot, action, params):
            calls.append((action, params))

        async def failing_executor(result):
            raise RuntimeError("target framework offline")

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=api_client))
        app.capability_index.add(
            CapabilityCard(
                capability_id="image.draw",
                framework="yunzai",
                adapter="yunzai.source",
                commands=["#bnn {prompt}"],
                natural_language_triggers=["画图"],
                metadata={"command_template": "#bnn {prompt}"},
            )
        )
        orchestrator = TaskOrchestrator(
            app.capability_index,
            trace_log=app.trace_log,
            bridge_executor=failing_executor,
        )
        bot = adapter.get_bot("10000")
        event = MessageEvent(
            type="message",
            detail_type="group",
            self_id="10000",
            user_id="20000",
            group_id="30000",
            message=Message("菲比 画图 小猫"),
        )

        result = await orchestrator.handle_message(bot, event)

        self.assertEqual(result.reason, "bridge_failed")
        sent_texts = [params["message"][0]["data"]["text"] for _, params in calls]
        self.assertEqual(sent_texts, ["启动超级菲比...", "任务失败：target framework offline"])
        self.assertEqual(result.output["error"], "target framework offline")

    async def test_task_orchestrator_blocks_high_risk_without_owner(self):
        calls = []

        async def api_client(bot, action, params):
            calls.append((action, params))

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter(api_client=api_client))
        app.capability_index.add(
            CapabilityCard(
                capability_id="group.manage",
                framework="yunzai",
                adapter="yunzai.source",
                commands=["#ban {prompt}"],
                natural_language_triggers=["禁言"],
                risk_level="high",
            )
        )
        orchestrator = TaskOrchestrator(
            app.capability_index,
            permission_policy=PermissionPolicy(high_risk_requires_owner=True),
        )
        bot = adapter.get_bot("10000")
        event = MessageEvent(
            type="message",
            detail_type="group",
            self_id="10000",
            user_id="20000",
            group_id="30000",
            message=Message("菲比 禁言 20000"),
        )

        result = await orchestrator.handle_message(bot, event)

        self.assertTrue(result.handled)
        self.assertEqual(result.reason, "high_risk_owner_required")
        self.assertEqual(calls[0][1]["message"][0]["data"]["text"], "权限不足：high_risk_owner_required")

    async def test_scanner_registry_sync_marks_missing_capabilities_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            source = plugin / "index.js"
            source.write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")

            index = CapabilityIndex()
            registry = ScannerRegistry(index)
            registry.configure("yunzai", str(root))
            first = registry.scan("yunzai")
            self.assertEqual(first.learned_capabilities, 1)
            capability_id = "yunzai.paint.image.draw"
            self.assertTrue(index.get(capability_id).enabled)

            source.unlink()
            second = registry.scan("yunzai")
            self.assertEqual(second.disabled, [capability_id])
            self.assertFalse(index.get(capability_id).enabled)
            self.assertEqual(index.get(capability_id).unavailable_reason, "source_missing")

            source.write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
            third = registry.scan("yunzai")
            self.assertEqual(third.upserted, [capability_id])
            self.assertTrue(index.get(capability_id).enabled)
            self.assertEqual(index.get(capability_id).unavailable_reason, "")

    async def test_scanner_registry_keeps_multiple_plugins_with_same_capability_kind(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, command in {"paint": "^#bnn(.*)$", "sketch": "^#draw(.*)$"}.items():
                plugin = root / "plugins" / name
                plugin.mkdir(parents=True)
                (plugin / "index.js").write_text(f"export default {{ reg: '{command}' }}", encoding="utf-8")

            index = CapabilityIndex()
            registry = ScannerRegistry(index)
            registry.configure("yunzai", str(root))
            result = registry.scan("yunzai")

            self.assertEqual(result.learned_capabilities, 2)
            capability_ids = [card.capability_id for card in index.list(framework="yunzai")]
            self.assertEqual(capability_ids, ["yunzai.paint.image.draw", "yunzai.sketch.image.draw"])
            for card in index.list(framework="yunzai"):
                self.assertEqual(card.metadata["capability_kind"], "image.draw")

    async def test_scanner_registry_configure_preserves_metadata_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = CapabilityIndex()
            registry = ScannerRegistry(index)
            config = registry.configure(" yunzai ", f" {root} ", metadata={"label": "primary"})

            self.assertEqual(config.framework, "yunzai")
            self.assertEqual(config.root_path, str(root))
            self.assertEqual(config.metadata, {"label": "primary"})
            self.assertEqual(registry.scan(" yunzai ").framework, "yunzai")

            updated = registry.configure("yunzai", str(root / "new"), enabled=False)

            self.assertFalse(updated.enabled)
            self.assertEqual(updated.metadata, {"label": "primary"})
            self.assertEqual(updated.root_path, str(root / "new"))

            replaced = registry.configure("yunzai", str(root / "newer"), metadata={"label": "secondary"})
            self.assertEqual(replaced.metadata, {"label": "secondary"})

    async def test_scanner_rescan_preserves_operator_policy_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            source = plugin / "index.js"
            source.write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")

            index = CapabilityIndex()
            registry = ScannerRegistry(index)
            registry.configure("yunzai", str(root))
            registry.scan("yunzai")
            capability_id = "yunzai.paint.image.draw"
            card = index.get(capability_id)
            assert card is not None
            card.delivery_mode = "framework_direct_send"
            card.confirmation_policy = "always"
            card.risk_level = "critical"
            card.permissions = {"required": "owner"}
            card.enabled = False
            card.unavailable_reason = "operator_disabled"

            source.write_text("export default { reg: '^#draw(.*)$' }", encoding="utf-8")
            registry.scan("yunzai")

            rescanned = index.get(capability_id)
            assert rescanned is not None
            self.assertIn("#draw {prompt}", rescanned.commands)
            self.assertEqual(rescanned.delivery_mode, "framework_direct_send")
            self.assertEqual(rescanned.confirmation_policy, "always")
            self.assertEqual(rescanned.risk_level, "critical")
            self.assertEqual(rescanned.permissions, {"required": "owner"})
            self.assertFalse(rescanned.enabled)
            self.assertEqual(rescanned.unavailable_reason, "operator_disabled")

    async def test_scanner_missing_source_does_not_overwrite_operator_disabled_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            source = plugin / "index.js"
            source.write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")

            index = CapabilityIndex()
            registry = ScannerRegistry(index)
            registry.configure("yunzai", str(root))
            registry.scan("yunzai")
            capability_id = "yunzai.paint.image.draw"
            card = index.get(capability_id)
            assert card is not None
            card.enabled = False
            card.unavailable_reason = "operator_disabled"

            source.unlink()
            missing = registry.scan("yunzai")
            after_missing = index.get(capability_id)
            assert after_missing is not None
            self.assertEqual(missing.disabled, [capability_id])
            self.assertFalse(after_missing.enabled)
            self.assertEqual(after_missing.unavailable_reason, "operator_disabled")

            source.write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
            registry.scan("yunzai")
            after_restore = index.get(capability_id)
            assert after_restore is not None
            self.assertFalse(after_restore.enabled)
            self.assertEqual(after_restore.unavailable_reason, "operator_disabled")

    async def test_source_learner_normalizes_plugin_names_in_capability_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "Paint Bot!!"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")

            scanned = YunzaiScanner(root).scan()
            card = SourceLearner().learn(scanned[0])[0]

            self.assertEqual(card.capability_id, "yunzai.paint.bot.image.draw")
            self.assertEqual(card.metadata["plugin_name"], "Paint Bot!!")

    def test_source_tree_scanners_extract_common_command_lists_and_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = [
                (
                    NoneBotScanner,
                    root / "nonebot",
                    "plugins/weather/__init__.py",
                    """
from nonebot import on_command, on_keyword
weather = on_command("weather", aliases={"forecast", "wx"})
paint = on_command(("paint", "draw"))
news = on_keyword({"news", "headline"})
""",
                    {"weather", "forecast", "wx", "paint", "draw", "news", "headline"},
                ),
                (
                    KoishiScanner,
                    root / "koishi",
                    "packages/toolbox/src/index.ts",
                    """
export function apply(ctx) {
  ctx.command('paint <prompt:text>', 'paint images').alias('draw').alias(['sketch', 'image'])
}
export default { name: 'toolbox', commands: ['inspect', 'audit'] }
""",
                    {"paint <prompt:text>", "draw", "sketch", "image", "inspect", "audit"},
                ),
                (
                    AstrBotScanner,
                    root / "astrbot",
                    "plugins/admin/main.py",
                    """
from astrbot.api.event import filter
@filter.command("help")
async def help_cmd(event): ...
@filter.command_group("admin")
async def admin_group(event): ...
commands = ["ban", "kick"]
""",
                    {"help", "admin", "ban", "kick"},
                ),
                (
                    GSUIDScanner,
                    root / "gsuid",
                    "plugins/profile/__init__.py",
                    """
@sv.on_fullmatch(("profile", "panel"))
async def profile(bot, ev): ...
@sv.on_prefix(["query", "lookup"])
async def query(bot, ev): ...
command = "status"
""",
                    {"profile", "panel", "query", "lookup", "status"},
                ),
                (
                    KiviBotScanner,
                    root / "kivibot",
                    "plugins/fun/index.js",
                    """
export default { cmd: 'poke', commands: ['roll', 'dice'] }
bot.command('remind')
bot.on('message', /#menu/, 'menu')
""",
                    {"poke", "roll", "dice", "remind", "menu", "#menu"},
                ),
            ]

            for scanner_type, scan_root, relative_source, source, expected in cases:
                source_path = scan_root / relative_source
                source_path.parent.mkdir(parents=True, exist_ok=True)
                source_path.write_text(source, encoding="utf-8")

                with self.subTest(scanner=scanner_type.__name__):
                    plugins = scanner_type(scan_root).scan()
                    self.assertEqual(len(plugins), 1)
                    self.assertTrue(expected.issubset(set(plugins[0].commands)))

    def test_yunzai_scanner_detects_loose_plugin_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugins_dir = root / "plugins"
            admin = plugins_dir / "admin"
            admin.mkdir(parents=True)
            (plugins_dir / "paint.js").write_text("export default { reg: '^#paint(.*)$' }", encoding="utf-8")
            (admin / "index.js").write_text("export default { reg: '^#ban(.*)$' }", encoding="utf-8")

            plugins = YunzaiScanner(root).scan()
            by_name = {plugin.name: plugin for plugin in plugins}

            self.assertIn("paint", by_name)
            self.assertIn("admin", by_name)
            self.assertIn("#paint {prompt}", by_name["paint"].commands)
            self.assertIn("#ban {prompt}", by_name["admin"].commands)

    def test_source_tree_scanner_scans_single_plugin_root_with_subdirectories(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_root = Path(tmp) / "nonebot_plugin_weather"
            helpers = plugin_root / "helpers"
            helpers.mkdir(parents=True)
            (plugin_root / "__init__.py").write_text(
                'from nonebot import on_command\nweather = on_command("weather")\n',
                encoding="utf-8",
            )
            (helpers / "forecast.py").write_text(
                'from nonebot import on_command\nforecast = on_command("forecast")\n',
                encoding="utf-8",
            )

            plugins = NoneBotScanner(plugin_root).scan()

            self.assertEqual(len(plugins), 1)
            self.assertEqual(plugins[0].name, "nonebot_plugin_weather")
            self.assertTrue({"weather", "forecast"}.issubset(set(plugins[0].commands)))

    async def test_control_server_configures_and_runs_scanner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store_path = root / "capabilities.json"
            scanner_store_path = root / "scanners.json"
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")

            app = SuperBot()
            server = app.create_control_server(
                port=0,
                capability_store_path=str(store_path),
                scanner_store_path=str(scanner_store_path),
            )
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners",
                    data=json.dumps({"framework": " yunzai ", "root_path": f" {root} "}).encode("utf-8"),
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                scan_request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners/%20yunzai%20/scan",
                    data=b"{}",
                    method="POST",
                )
                with urllib.request.urlopen(scan_request, timeout=5) as response:
                    body = response.read().decode("utf-8")
                self.assertIn("image.draw", body)
            finally:
                server.stop()
            self.assertIsNotNone(CapabilityIndex.load(store_path).get("yunzai.paint.image.draw"))
            saved_scanners = json.loads(scanner_store_path.read_text(encoding="utf-8"))["scanners"]
            self.assertEqual(saved_scanners[0]["framework"], "yunzai")
            self.assertEqual(saved_scanners[0]["root_path"], str(root))
            trace = next(
                entry.to_dict()
                for entry in app.trace_log.list()
                if entry.stage == "control" and entry.message == "scanner_configured"
            )
            self.assertEqual(trace["data"]["framework"], "yunzai")
            self.assertEqual(trace["data"]["root_path"], str(root))
            self.assertTrue(trace["data"]["enabled"])

    async def test_control_server_scanner_posts_return_json_when_registry_missing(self):
        server = ControlServer(capability_index=CapabilityIndex(), scanner_registry=None, port=0)
        server.start()
        try:
            assert server._httpd is not None
            port = server._httpd.server_address[1]
            cases = [
                ("/api/scanners", {"framework": "yunzai", "root_path": "."}),
                ("/api/scanners/yunzai/scan", {}),
                ("/api/scanners/scan-all", {}),
            ]
            for path, payload in cases:
                with self.subTest(path=path):
                    request = urllib.request.Request(
                        f"http://127.0.0.1:{port}{path}",
                        data=json.dumps(payload).encode("utf-8"),
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        urllib.request.urlopen(request, timeout=5)
                    self.assertEqual(raised.exception.code, 503)
                    body = json.loads(raised.exception.read().decode("utf-8"))
                    self.assertEqual(body["error"]["message"], "scanner registry is not configured")
        finally:
            server.stop()

    async def test_control_server_preserves_and_updates_scanner_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_store_path = root / "scanners.json"
            app = SuperBot()
            config = app.scanner_registry.configure("yunzai", str(root), metadata={"label": "primary"})
            self.assertEqual(config.metadata, {"label": "primary"})
            server = app.create_control_server(port=0, scanner_store_path=str(scanner_store_path))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners",
                    data=json.dumps({"framework": "yunzai", "root_path": str(root / "updated")}).encode("utf-8"),
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(body["scanner"]["metadata"], {"label": "primary"})

                replace_request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners",
                    data=json.dumps(
                        {
                            "framework": "yunzai",
                            "root_path": str(root / "updated"),
                            "metadata": {"label": "secondary"},
                        }
                    ).encode("utf-8"),
                    method="POST",
                )
                with urllib.request.urlopen(replace_request, timeout=5) as response:
                    body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(body["scanner"]["metadata"], {"label": "secondary"})

                bad_request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners",
                    data=json.dumps(
                        {"framework": "yunzai", "root_path": str(root / "bad"), "metadata": ["bad"]}
                    ).encode("utf-8"),
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(bad_request, timeout=5)
                self.assertEqual(raised.exception.code, 400)
                error_body = json.loads(raised.exception.read().decode("utf-8"))
                self.assertEqual(error_body["error"]["message"], "metadata must be an object")
            finally:
                server.stop()

            current = app.scanner_registry.configs["yunzai"]
            self.assertEqual(current.root_path, str(root / "updated"))
            self.assertEqual(current.metadata, {"label": "secondary"})
            saved_scanners = json.loads(scanner_store_path.read_text(encoding="utf-8"))["scanners"]
            self.assertEqual(saved_scanners[0]["metadata"], {"label": "secondary"})

    async def test_control_server_rejects_invalid_scanner_config_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = SuperBot()
            app.scanner_registry.configure("yunzai", str(root))
            server = app.create_control_server(port=0)
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                invalid_payloads = [
                    ({"framework": "yunzai"}, "root_path is required"),
                    ({"framework": ["yunzai"], "root_path": str(root)}, "framework must be a string"),
                    ({"framework": "yunzai", "root_path": ["bad"]}, "root_path must be a string"),
                    ({"framework": "yunzai", "root_path": ""}, "root_path must not be empty"),
                    (
                        {"framework": "yunzai", "root_path": str(root), "enabledd": False},
                        "scanner update contains unsupported field(s): enabledd",
                    ),
                ]
                for payload, expected_message in invalid_payloads:
                    request = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/scanners",
                        data=json.dumps(payload).encode("utf-8"),
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        urllib.request.urlopen(request, timeout=5)
                    self.assertEqual(raised.exception.code, 400)
                    error_body = json.loads(raised.exception.read().decode("utf-8"))
                    self.assertEqual(error_body["error"]["message"], expected_message)
            finally:
                server.stop()

            self.assertEqual(app.scanner_registry.configs["yunzai"].root_path, str(root))

    async def test_control_server_scan_all_runs_configured_scanners(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store_path = root / "capabilities.json"
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")

            app = SuperBot()
            app.scanner_registry.configure("yunzai", str(root))
            app.scanner_registry.configure("nonebot", str(root / "missing-nonebot"))
            server = app.create_control_server(port=0, capability_store_path=str(store_path))
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners/scan-all",
                    data=b"{}",
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    body = json.loads(response.read().decode("utf-8"))
            finally:
                server.stop()

            scans = {scan["framework"]: scan for scan in body["scans"]}
            self.assertIn("missing-nonebot", scans["nonebot"]["error"])
            self.assertEqual(scans["yunzai"]["learned_capabilities"], 1)
            self.assertIsNotNone(CapabilityIndex.load(store_path).get("yunzai.paint.image.draw"))

    async def test_scanner_registry_and_api_report_filesystem_scan_errors(self):
        class PermissionFailingScanner:
            def __init__(self, root):
                self.root = root

            def scan(self):
                raise PermissionError("permission denied while reading plugins")

        original_scanner = scanner_registry_module.SCANNER_TYPES["yunzai"]
        scanner_registry_module.SCANNER_TYPES["yunzai"] = PermissionFailingScanner
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                index = CapabilityIndex()
                registry = ScannerRegistry(index)
                registry.configure("yunzai", str(root))

                results = registry.scan_all()

                self.assertEqual(len(results), 1)
                self.assertIn("permission denied", results[0].error)
                self.assertEqual(index.list(), [])

                app = SuperBot()
                app.scanner_registry.configure("yunzai", str(root))
                server = app.create_control_server(port=0)
                server.start()
                try:
                    assert server._httpd is not None
                    port = server._httpd.server_address[1]
                    request = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/scanners/yunzai/scan",
                        data=b"{}",
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        urllib.request.urlopen(request, timeout=5)
                    self.assertEqual(raised.exception.code, 400)
                    body = json.loads(raised.exception.read().decode("utf-8"))
                    self.assertIn("permission denied", body["error"]["message"])
                finally:
                    server.stop()
                self.assertEqual(app.capability_index.list(), [])
        finally:
            scanner_registry_module.SCANNER_TYPES["yunzai"] = original_scanner

    async def test_scanner_registry_reports_source_file_read_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            yunzai_source = root / "yunzai" / "plugins" / "paint" / "index.js"
            yunzai_source.parent.mkdir(parents=True)
            yunzai_source.write_text("export default { reg: '^#bnn(.*)$' }", encoding="utf-8")
            nonebot_source = root / "nonebot" / "plugins" / "weather" / "__init__.py"
            nonebot_source.parent.mkdir(parents=True)
            nonebot_source.write_text('from nonebot import on_command\nweather = on_command("weather")\n', encoding="utf-8")
            failing_sources = {yunzai_source, nonebot_source}
            original_read_text = Path.read_text

            def failing_read_text(path, *args, **kwargs):
                if Path(path) in failing_sources:
                    raise PermissionError("permission denied")
                return original_read_text(path, *args, **kwargs)

            index = CapabilityIndex()
            registry = ScannerRegistry(index)
            registry.configure("yunzai", str(root / "yunzai"))
            registry.configure("nonebot", str(root / "nonebot"))

            Path.read_text = failing_read_text
            try:
                results = registry.scan_all()
            finally:
                Path.read_text = original_read_text

            by_framework = {result.framework: result for result in results}
            self.assertIn("failed to read source file", by_framework["yunzai"].error)
            self.assertIn("index.js", by_framework["yunzai"].error)
            self.assertIn("permission denied", by_framework["yunzai"].error)
            self.assertIn("failed to read source file", by_framework["nonebot"].error)
            self.assertIn("__init__.py", by_framework["nonebot"].error)
            self.assertIn("permission denied", by_framework["nonebot"].error)
            self.assertEqual(index.list(), [])

    async def test_control_server_scan_all_reports_disabled_scanners_as_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = SuperBot()
            app.scanner_registry.configure("yunzai", str(root / "disabled-yunzai"), enabled=False)
            server = app.create_control_server(port=0)
            server.start()
            try:
                assert server._httpd is not None
                port = server._httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scanners/scan-all",
                    data=b"{}",
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    body = json.loads(response.read().decode("utf-8"))
            finally:
                server.stop()

            self.assertEqual(len(body["scans"]), 1)
            self.assertEqual(body["scans"][0]["framework"], "yunzai")
            self.assertTrue(body["scans"][0]["skipped"])
            self.assertEqual(body["scans"][0]["skipped_reason"], "disabled")
            self.assertEqual(body["scans"][0]["scanned_plugins"], 0)


if __name__ == "__main__":
    unittest.main()
