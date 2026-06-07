import asyncio
import json
import unittest

from superbot import SuperBot
from superbot.adapters.onebot.v11 import OneBotV11Adapter, OneBotV11Connection


class OneBotV11TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_connection_routes_concurrent_api_responses_by_echo_out_of_order(self):
        class FakeWebSocket:
            def __init__(self):
                self.sent = []

            async def send(self, text):
                self.sent.append(json.loads(text))

        adapter = OneBotV11Adapter()
        app = SuperBot()
        app.register_adapter(adapter)
        connection = OneBotV11Connection(FakeWebSocket(), self_id="10000")
        await adapter.connection_registry.register(connection)

        bot = adapter.get_bot("10000")
        first_task = asyncio.create_task(bot.call_api("send_private_msg", user_id=20000, message=[]))
        second_task = asyncio.create_task(bot.call_api("send_group_msg", group_id=30000, message=[]))
        await asyncio.wait_for(self._wait_for_sent(connection.websocket, 2), timeout=1)

        first_echo = connection.websocket.sent[0]["echo"]
        second_echo = connection.websocket.sent[1]["echo"]
        self.assertNotEqual(first_echo, second_echo)
        self.assertEqual(connection.snapshot()["pending_api_calls"], 2)

        second_response = {
            "status": "ok",
            "retcode": 0,
            "data": {"message_id": "second"},
            "echo": second_echo,
        }
        first_response = {
            "status": "ok",
            "retcode": 0,
            "data": {"message_id": "first"},
            "echo": first_echo,
        }
        self.assertTrue(connection.resolve_response(second_response))
        self.assertTrue(connection.resolve_response(first_response))

        first_result, second_result = await asyncio.gather(first_task, second_task)

        self.assertEqual(first_result, first_response)
        self.assertEqual(second_result, second_response)
        self.assertEqual(connection.snapshot()["pending_api_calls"], 0)

    async def _wait_for_sent(self, websocket, count):
        while len(websocket.sent) < count:
            await asyncio.sleep(0)
