"""Application container for super-bot."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..adapters.base import Adapter
from ..audit import TraceLog
from ..capabilities import CapabilityIndex, PermissionPolicy
from ..delivery import DeliveryPolicyResolver
from ..plugins.manager import DEFAULT_MANAGER, PluginManager
from ..scanners import ScannerRegistry
from .bot import Bot
from .events import Event


class SuperBot:
    """The application container that owns adapters and dispatches events."""

    def __init__(
        self,
        *,
        plugin_manager: PluginManager | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> None:
        self.plugin_manager = plugin_manager if plugin_manager is not None else DEFAULT_MANAGER.clone()
        self.config: dict[str, Any] = dict(config or {})
        self.adapters: dict[str, Adapter] = {}
        self.capability_index = CapabilityIndex()
        self.delivery_policy = DeliveryPolicyResolver()
        self.permission_policy = PermissionPolicy()
        self.scanner_registry = ScannerRegistry(self.capability_index)
        self.trace_log = TraceLog()
        self.started = False
        self._task_orchestrator_enabled = False
        self._task_orchestrator: Any | None = None

    def register_adapter(self, adapter: Adapter) -> Adapter:
        if adapter.name in self.adapters:
            raise ValueError(f"adapter already registered: {adapter.name}")
        adapter.bind(self)
        self.adapters[adapter.name] = adapter
        return adapter

    async def startup(self) -> None:
        if self.started:
            return
        for adapter in self.adapters.values():
            await adapter.startup()
        self.started = True

    async def shutdown(self) -> None:
        if not self.started:
            return
        for adapter in reversed(list(self.adapters.values())):
            await adapter.shutdown()
        self.started = False

    async def handle_event(self, bot: Bot, event: Event) -> None:
        await self.plugin_manager.dispatch(bot, event, error_hook=self._record_dispatch_error)

    async def _record_dispatch_error(self, handler: Any, event: Event, phase: str, exc: Exception) -> None:
        self.trace_log.record(
            "dispatch",
            "handler_failed",
            handler=getattr(handler, "name", ""),
            priority=getattr(handler, "priority", None),
            phase=phase,
            event_type=event.type,
            detail_type=event.detail_type,
            adapter=event.adapter_name,
            self_id=event.self_id,
            user_id=event.user_id,
            error=str(exc),
            exception_type=type(exc).__name__,
        )

    async def feed_event(self, adapter_name: str, payload: Mapping[str, Any]) -> Event:
        try:
            adapter = self.adapters[adapter_name]
        except KeyError as exc:
            raise KeyError(f"adapter not registered: {adapter_name}") from exc
        return await adapter.handle_payload(payload)

    def create_control_server(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8612,
        capability_store_path: str | None = None,
        policy_store_path: str | None = None,
        scanner_store_path: str | None = None,
        llm_provider_store_path: str | None = None,
        api_token: str | None = None,
    ) -> Any:
        from ..control import ControlServer

        registry = None
        onebot = self.adapters.get("onebot.v11")
        if onebot is not None:
            registry = getattr(onebot, "connection_registry", None)
        return ControlServer(
            capability_index=self.capability_index,
            trace_log=self.trace_log,
            connection_registry=registry,
            scanner_registry=self.scanner_registry,
            delivery_policy=self.delivery_policy,
            permission_policy=self.permission_policy,
            app=self,
            capability_store_path=capability_store_path or self.config.get("capability_store_path"),
            policy_store_path=policy_store_path or self.config.get("policy_store_path"),
            scanner_store_path=scanner_store_path or self.config.get("scanner_store_path"),
            llm_provider_store_path=llm_provider_store_path or self.config.get("llm_provider_store_path"),
            api_token=api_token or self.config.get("api_token"),
            host=host,
            port=port,
        )

    def create_task_orchestrator(self) -> Any:
        from .tasks import TaskOrchestrator

        bridge_executor = None
        trigger_gate = None
        from ..llm import TriggerGate, build_decision_provider_from_config

        try:
            decision_provider = build_decision_provider_from_config(self.config)
        except ValueError:
            decision_provider = None
        if decision_provider is not None:
            trigger_gate = TriggerGate(self.capability_index, decision_provider=decision_provider)

        onebot = self.adapters.get("onebot.v11")
        if onebot is not None:
            from ..bridges import OneBotMessageCommandExecutor

            bridge_executor = OneBotMessageCommandExecutor(onebot)

        return TaskOrchestrator(
            self.capability_index,
            trigger_gate=trigger_gate,
            delivery_policy=self.delivery_policy,
            permission_policy=self.permission_policy,
            trace_log=self.trace_log,
            bridge_executor=bridge_executor,
        )

    def enable_task_orchestrator(self, *, priority: int = 1) -> Any:
        """Register the natural-language task orchestrator as a message handler."""

        if self._task_orchestrator_enabled:
            return self._task_orchestrator

        from .events import MessageEvent
        from .exceptions import StopPropagation

        orchestrator = self.create_task_orchestrator()
        self._task_orchestrator = orchestrator

        async def handle_task_message(bot: Bot, event: MessageEvent) -> None:
            result = await orchestrator.handle_message(bot, event)
            if result.handled:
                raise StopPropagation

        self.plugin_manager.register(
            handle_task_message,
            event_type=MessageEvent,
            priority=priority,
            name="superbot:task_orchestrator",
        )
        self._task_orchestrator_enabled = True
        return orchestrator


def create_app(**kwargs: Any) -> SuperBot:
    return SuperBot(**kwargs)
