"""Optional reverse WebSocket server for OneBot v11."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import secrets
from collections.abc import Iterable
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..constants import DEFAULT_ONEBOT_V11_WS_PATHS, DEFAULT_ONEBOT_V11_WS_PORT
from .connection import OneBotV11Connection, normalize_self_id

DEFAULT_PATHS = DEFAULT_ONEBOT_V11_WS_PATHS


class OneBotV11ReverseWSServer:
    """One unified reverse WS endpoint for multiple NapCat instances."""

    def __init__(
        self,
        adapter: Any,
        *,
        host: str = "127.0.0.1",
        port: int = DEFAULT_ONEBOT_V11_WS_PORT,
        paths: Iterable[str] = DEFAULT_PATHS,
        access_token: str | None = None,
    ) -> None:
        self.adapter = adapter
        self.host = host
        self.port = port
        self.paths = tuple(paths)
        self.access_token = _optional_token(access_token)
        self._server: Any | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def start(self) -> None:
        try:
            import websockets
        except ImportError as exc:  # pragma: no cover - depends on optional runtime package
            raise RuntimeError("install the optional 'websockets' package to run reverse WS transport") from exc

        self._loop = asyncio.get_running_loop()
        self._server = await websockets.serve(self._handle, self.host, self.port)
        sockets = getattr(self._server, "sockets", None) or []
        if sockets:
            self.port = int(sockets[0].getsockname()[1])

    async def stop(self) -> None:
        if self._server is None:
            return
        self._server.close()
        await self._server.wait_closed()
        self._server = None
        self._loop = None

    def run_threadsafe(self, coro: Any, *, timeout: float) -> Any:
        loop = self._loop
        if loop is None or loop.is_closed():
            raise RuntimeError("OneBot reverse WebSocket event loop is not running")
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise TimeoutError("OneBot API call timed out") from exc

    async def _handle(self, websocket: Any, path: str | None = None) -> None:
        request_target = _request_path(websocket, path)
        parsed = urlparse(request_target)
        request_path = parsed.path
        if request_path and request_path not in self.paths:
            await websocket.close(code=1008, reason="unsupported OneBot path")
            return

        headers = _request_headers(websocket)
        if self.access_token and not _token_matches(_request_token(headers, parsed.query), self.access_token):
            await websocket.close(code=1008, reason="invalid OneBot access token")
            return

        self_id = _header_value(headers, "X-Self-ID")
        remote_addr = str(getattr(websocket, "remote_address", ""))
        connection = OneBotV11Connection(websocket, self_id=self_id, remote_addr=remote_addr)
        dispatch_queue: asyncio.Queue[Any] = asyncio.Queue()
        dispatch_task = asyncio.create_task(_dispatch_payloads(self.adapter, dispatch_queue))
        if connection.self_id is not None:
            await self.adapter.connection_registry.register(connection)
            _record_connection_event(self.adapter, "connection_registered", connection, request_path, source="header")

        try:
            async for raw in websocket:
                try:
                    payload = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(payload, dict):
                    continue
                if connection.resolve_response(payload):
                    continue
                payload_self_id = normalize_self_id(payload.get("self_id"))
                if payload_self_id is not None and payload_self_id != connection.self_id:
                    previous_self_id = connection.self_id
                    await self.adapter.connection_registry.register(connection, payload_self_id)
                    _record_connection_event(
                        self.adapter,
                        "connection_registered",
                        connection,
                        request_path,
                        source="payload",
                        previous_self_id=previous_self_id,
                    )
                await dispatch_queue.put(payload)
        finally:
            await dispatch_queue.put(None)
            connection.fail_pending(ConnectionError("OneBot v11 connection disconnected"))
            await asyncio.gather(dispatch_task, return_exceptions=True)
            if connection.self_id is not None:
                _record_connection_event(self.adapter, "connection_unregistered", connection, request_path)
                await self.adapter.connection_registry.unregister(connection.self_id, connection)


def _request_path(websocket: Any, path: str | None) -> str:
    if path is not None:
        return path
    legacy_path = getattr(websocket, "path", None)
    if legacy_path is not None:
        return str(legacy_path)
    request = getattr(websocket, "request", None)
    request_path = getattr(request, "path", "") if request is not None else ""
    return str(request_path or "")


def _request_headers(websocket: Any) -> Any:
    legacy_headers = getattr(websocket, "request_headers", None)
    if legacy_headers is not None:
        return legacy_headers
    request = getattr(websocket, "request", None)
    headers = getattr(request, "headers", {}) if request is not None else {}
    return headers or {}


def _request_token(headers: Any, query: str) -> str | None:
    header_token = _header_value(headers, "X-SuperBot-Token")
    if header_token:
        return str(header_token).strip()
    authorization = _header_value(headers, "Authorization") or ""
    parts = str(authorization).strip().split(None, 1)
    if len(parts) == 2 and parts[0].casefold() == "bearer":
        return parts[1].strip()
    query_values = parse_qs(query)
    for name in ("token", "access_token"):
        values = query_values.get(name)
        if values:
            return values[0].strip()
    return None


def _optional_token(value: str | None) -> str:
    return str(value or "").strip()


def _header_value(headers: Any, name: str) -> Any:
    value = headers.get(name)
    if value is not None:
        return value
    expected = name.casefold()
    try:
        items = headers.items()
    except AttributeError:
        return None
    for key, candidate in items:
        if str(key).casefold() == expected:
            return candidate
    return None


def _token_matches(candidate: str | None, expected: str) -> bool:
    return candidate is not None and secrets.compare_digest(candidate, expected)


def _record_connection_event(adapter: Any, message: str, connection: OneBotV11Connection, path: str, **data: Any) -> None:
    app = getattr(adapter, "app", None)
    trace_log = getattr(app, "trace_log", None)
    if trace_log is not None and hasattr(trace_log, "record"):
        trace_log.record(
            "onebot",
            message,
            adapter=getattr(adapter, "name", ""),
            self_id=connection.self_id,
            remote_addr=connection.remote_addr,
            path=path,
            reconnects=connection.reconnects,
            **data,
        )


def _record_dispatch_error(adapter: Any, exc: Exception, payload: dict[str, Any]) -> None:
    app = getattr(adapter, "app", None)
    trace_log = getattr(app, "trace_log", None)
    if trace_log is not None and hasattr(trace_log, "record"):
        trace_log.record(
            "adapter",
            "event_dispatch_failed",
            adapter=getattr(adapter, "name", ""),
            error=str(exc),
            payload_type=payload.get("post_type"),
            self_id=payload.get("self_id"),
        )


async def _dispatch_payloads(adapter: Any, queue: asyncio.Queue[Any]) -> None:
    while True:
        payload = await queue.get()
        if payload is None:
            return
        try:
            await adapter.handle_payload(payload)
        except Exception as exc:
            _record_dispatch_error(adapter, exc, payload)
