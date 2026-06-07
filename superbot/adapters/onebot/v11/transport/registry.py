"""self_id -> OneBot reverse WebSocket connection registry."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from .connection import OneBotV11Connection, normalize_self_id


class OneBotV11ConnectionRegistry:
    """Track multiple NapCat accounts connected to one unified WS URL."""

    def __init__(self) -> None:
        self._connections: dict[str, OneBotV11Connection] = {}
        self._lock = asyncio.Lock()
        self._thread_lock = threading.RLock()

    async def register(self, connection: OneBotV11Connection, self_id: str | int | None = None) -> OneBotV11Connection:
        if self_id is not None:
            connection.update_self_id(self_id)
        if connection.self_id is None:
            raise ValueError("self_id is required before registering a OneBot connection")
        async with self._lock:
            old: OneBotV11Connection | None = None
            with self._thread_lock:
                for key, current in list(self._connections.items()):
                    if current is connection and key != connection.self_id:
                        self._connections.pop(key, None)
                old = self._connections.get(connection.self_id)
                if old is not None and old is not connection:
                    connection.reconnects = old.reconnects + 1
                self._connections[connection.self_id] = connection
            if old is not None and old is not connection:
                await old.close()
        return connection

    async def unregister(self, self_id: str | int, connection: OneBotV11Connection | None = None) -> None:
        key = normalize_self_id(self_id)
        if key is None:
            return
        async with self._lock:
            with self._thread_lock:
                current = self._connections.get(key)
                if current is not None and (connection is None or current is connection):
                    self._connections.pop(key, None)

    def get(self, self_id: str | int | None) -> OneBotV11Connection | None:
        key = normalize_self_id(self_id)
        if key is None:
            return None
        with self._thread_lock:
            return self._connections.get(key)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._thread_lock:
            return [connection.snapshot() for connection in self._connections.values()]
