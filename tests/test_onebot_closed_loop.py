from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
import unittest

from superbot import CapabilityCard, SuperBot
from superbot.adapters.onebot.v11 import OneBotV11Adapter, OneBotV11ReverseWSServer


class OneBotV11ClosedLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_reverse_ws_message_dispatch_executes_onebot_action_on_same_connection(self):
        websocket = AutoAckReverseWebSocket(expected_actions=2)
        websocket.feed(
            {
                "self_id": 10000,
                "post_type": "message",
                "message_type": "group",
                "group_id": 30000,
                "user_id": 20000,
                "message_id": 42,
                "message": "superbot draw sunset",
                "raw_message": "superbot draw sunset",
            }
        )

        app = SuperBot()
        adapter = app.register_adapter(OneBotV11Adapter())
        app.capability_index.add(
            CapabilityCard(
                capability_id="image.draw",
                framework="yunzai",
                adapter="onebot.v11",
                commands=["#draw {prompt}"],
                natural_language_triggers=["draw"],
                confirmation_policy="never",
                delivery_mode="framework_direct_send",
            )
        )
        app.enable_task_orchestrator()
        server = OneBotV11ReverseWSServer(adapter)

        await asyncio.wait_for(server._handle(websocket), timeout=1)

        self.assertEqual([item["action"] for item in websocket.sent], ["send_group_msg", "send_group_msg"])
        self.assertEqual(websocket.sent[0]["params"]["group_id"], 30000)
        self.assertEqual(websocket.sent[1]["params"]["group_id"], 30000)
        self.assertEqual(
            websocket.sent[1]["params"]["message"],
            [{"type": "text", "data": {"text": "#draw sunset"}}],
        )
        self.assertEqual(adapter.connection_registry.snapshot(), [])
        traces = [(item["stage"], item["message"]) for item in app.trace_log.to_list()]
        self.assertIn(("bridge", "built"), traces)
        self.assertIn(("delivery", "framework_direct_send"), traces)


class AutoAckReverseWebSocket:
    def __init__(self, *, expected_actions: int) -> None:
        self.request = SimpleNamespace(path="/onebot/v11/ws", headers={"X-Self-ID": "10000"})
        self.remote_address = ("127.0.0.1", 12345)
        self.expected_actions = expected_actions
        self.sent: list[dict[str, object]] = []
        self._incoming: asyncio.Queue[str | None] = asyncio.Queue()

    def feed(self, payload: dict[str, object]) -> None:
        self._incoming.put_nowait(json.dumps(payload))

    def __aiter__(self):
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
                    "data": {"message_id": f"ack-{len(self.sent)}"},
                    "echo": payload["echo"],
                }
            )
        )
        if len(self.sent) >= self.expected_actions:
            await self._incoming.put(None)

    async def close(self, code=None, reason=None) -> None:
        del code, reason
        await self._incoming.put(None)
