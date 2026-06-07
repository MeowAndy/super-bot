"""Connection object for one NapCat/BotShepherd reverse WebSocket."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any


class OneBotV11Connection:
    """Manage API calls and echo response routing for one self_id."""

    def __init__(self, websocket: Any, *, self_id: str | int | None = None, remote_addr: str = "") -> None:
        self.websocket = websocket
        self.self_id = normalize_self_id(self_id)
        self.remote_addr = remote_addr
        self.connected_at = datetime.now(timezone.utc)
        self.reconnects = 0
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._closed_reason: str | None = None
        self._lock = threading.RLock()

    async def send_payload(self, payload: dict[str, Any]) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        await self.websocket.send(text)

    async def call_api(self, action: str, params: dict[str, Any], *, timeout: float = 30.0) -> Any:
        echo = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        with self._lock:
            if self._closed_reason is not None:
                raise ConnectionError(self._closed_reason)
            self._pending[echo] = future
        try:
            await self.send_payload({"action": action, "params": params, "echo": echo})
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            with self._lock:
                self._pending.pop(echo, None)

    def resolve_response(self, payload: dict[str, Any]) -> bool:
        echo = payload.get("echo")
        if echo is None:
            return False
        with self._lock:
            future = self._pending.get(str(echo))
        if future is None or future.done():
            return False
        future.set_result(payload)
        return True

    async def close(self) -> None:
        self.fail_pending(ConnectionError("OneBot v11 connection closed"))
        close = getattr(self.websocket, "close", None)
        if close is None:
            return
        result = close()
        if asyncio.iscoroutine(result):
            await result

    def fail_pending(self, exc: BaseException) -> None:
        with self._lock:
            self._closed_reason = str(exc) or type(exc).__name__
            pending = list(self._pending.values())
            self._pending.clear()
        for future in pending:
            if not future.done():
                future.set_exception(exc)

    def update_self_id(self, self_id: str | int) -> None:
        with self._lock:
            self.self_id = normalize_self_id(self_id)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self_id = self.self_id
            pending_api_calls = len(self._pending)
        return {
            "self_id": self_id,
            "remote_addr": self.remote_addr,
            "connected_at": self.connected_at.isoformat(),
            "pending_api_calls": pending_api_calls,
            "reconnects": self.reconnects,
        }


def normalize_self_id(value: str | int | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None
