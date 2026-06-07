"""Task orchestration for v1.1 natural-language capability calls."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from ..audit import TraceLog
from ..bridges import BridgeResult, CapabilityCall, MessageCommandBridge, YunzaiBridge
from ..capabilities import CapabilityIndex, PermissionPolicy, PermissionSubject
from ..delivery import DeliveryContext, DeliveryPolicyResolver, FRAMEWORK_DIRECT_SEND, SUPERBOT_SEND
from ..llm import LLMDispatchDecision, TriggerGate
from ..utils.async_ import maybe_await
from .bot import Bot
from .events import MessageEvent

BridgeExecutor = Callable[[BridgeResult], dict[str, Any] | Awaitable[dict[str, Any]]]
_MESSAGE_COMMAND_FRAMEWORKS = ("yunzai", "astrbot", "nonebot", "gsuid_core", "koishi", "kivibot")


@dataclass(slots=True)
class TaskResult:
    handled: bool
    decision: LLMDispatchDecision
    bridge_result: BridgeResult | None = None
    output: dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    dispatch_id: str = ""


class TaskOrchestrator:
    """Run the documented trigger -> confirm -> bridge -> delivery flow."""

    def __init__(
        self,
        capability_index: CapabilityIndex,
        *,
        trigger_gate: TriggerGate | None = None,
        delivery_policy: DeliveryPolicyResolver | None = None,
        permission_policy: PermissionPolicy | None = None,
        trace_log: TraceLog | None = None,
        bridge_executor: BridgeExecutor | None = None,
    ) -> None:
        self.capability_index = capability_index
        self.trigger_gate = trigger_gate or TriggerGate(capability_index)
        self.delivery_policy = delivery_policy or DeliveryPolicyResolver()
        self.permission_policy = permission_policy or PermissionPolicy()
        self.trace_log = trace_log or TraceLog()
        self.bridge_executor = bridge_executor or _default_bridge_executor
        self.bridges = {framework: MessageCommandBridge(framework) for framework in _MESSAGE_COMMAND_FRAMEWORKS}
        self.bridges["yunzai"] = YunzaiBridge()

    async def handle_message(self, bot: Bot, event: MessageEvent) -> TaskResult:
        dispatch_id = uuid4().hex
        decision = self.trigger_gate.evaluate_event(event)
        self.trace_log.record("trigger", decision.reason, **_decision_trace_data(decision, event, dispatch_id))
        if not decision.should_call:
            return TaskResult(False, decision, reason=decision.reason, dispatch_id=dispatch_id)

        if decision.confirmation_required:
            prompt = f"你真的要我去做 {decision.target_capability} 吗？"
            response = await bot.send(event, prompt)
            pending = self.trigger_gate.confirmation_store.get(event.get_session_id())
            message_id = _sent_message_id(response)
            if pending is not None and message_id is not None:
                pending.reference_message_id = message_id
            self.trace_log.record(
                "confirmation",
                "requested",
                dispatch_id=dispatch_id,
                capability_id=decision.target_capability,
                target_capability=decision.target_capability,
                session=_session(event),
                reference_message_id=message_id,
            )
            return TaskResult(True, decision, reason="confirmation_requested", dispatch_id=dispatch_id)

        if decision.target_capability is None:
            return TaskResult(False, decision, reason="missing_capability", dispatch_id=dispatch_id)
        card = self.capability_index.get(decision.target_capability)
        if card is None:
            return TaskResult(False, decision, reason="capability_not_found", dispatch_id=dispatch_id)

        permission = self.permission_policy.check(
            card,
            PermissionSubject(user_id=event.user_id, group_id=event.group_id),
        )
        if not permission.allowed:
            self.trace_log.record(
                "permission",
                permission.reason,
                dispatch_id=dispatch_id,
                capability_id=card.capability_id,
                target_capability=card.capability_id,
                framework=card.framework,
                subject={"user_id": event.user_id, "group_id": event.group_id},
            )
            await bot.send(event, f"权限不足：{permission.reason}")
            return TaskResult(True, decision, reason=permission.reason, dispatch_id=dispatch_id)

        delivery_mode = self.delivery_policy.resolve(
            card,
            DeliveryContext(
                framework=card.framework,
                plugin=str(card.metadata.get("plugin_name", "")),
                capability_id=card.capability_id,
                group_id=event.group_id,
                user_id=event.user_id,
            ),
        )
        await bot.send(event, "启动超级菲比...")
        bridge_result = None
        try:
            bridge_result = self._build_bridge(
                CapabilityCall(
                    card=card,
                    arguments=decision.arguments,
                    session=_session(event),
                    delivery_mode=delivery_mode,
                )
            )
            self.trace_log.record(
                "bridge",
                "built",
                dispatch_id=dispatch_id,
                capability_id=card.capability_id,
                target_capability=card.capability_id,
                framework=card.framework,
                delivery_mode=delivery_mode,
                payload=bridge_result.payload,
            )
            output = await maybe_await(self.bridge_executor(bridge_result))
            self.trace_log.record(
                "delivery",
                delivery_mode,
                dispatch_id=dispatch_id,
                capability_id=card.capability_id,
                target_capability=card.capability_id,
                framework=card.framework,
                delivery_mode=delivery_mode,
                action=output.get("action") if isinstance(output, dict) else None,
                target=output.get("target") if isinstance(output, dict) else None,
                output=output,
            )
        except Exception as exc:
            output = {"error": str(exc)}
            self.trace_log.record(
                "bridge",
                "failed",
                dispatch_id=dispatch_id,
                capability_id=card.capability_id,
                target_capability=card.capability_id,
                framework=card.framework,
                delivery_mode=delivery_mode,
                error=str(exc),
            )
            await bot.send(event, f"任务失败：{exc}")
            return TaskResult(
                True,
                decision,
                bridge_result=bridge_result,
                output=output,
                reason="bridge_failed",
                dispatch_id=dispatch_id,
            )

        if delivery_mode == SUPERBOT_SEND:
            message = str(output.get("message") or output.get("result") or "任务结束...")
            await bot.send(event, message)
            if message != "任务结束...":
                await bot.send(event, "任务结束...")
        elif delivery_mode == FRAMEWORK_DIRECT_SEND:
            pass
        return TaskResult(
            True,
            decision,
            bridge_result=bridge_result,
            output=output,
            reason="completed",
            dispatch_id=dispatch_id,
        )

    def _build_bridge(self, call: CapabilityCall) -> BridgeResult:
        bridge = self.bridges.get(call.card.framework)
        if bridge is None:
            raise RuntimeError(f"no bridge registered for framework: {call.card.framework}")
        return bridge.build(call)


async def _default_bridge_executor(result: BridgeResult) -> dict[str, Any]:
    return {"result": result.payload.get("command", ""), "bridge_payload": result.payload}


def _session(event: MessageEvent) -> dict[str, Any]:
    return {
        "self_id": event.self_id,
        "user_id": event.user_id,
        "group_id": event.group_id,
        "session_id": event.get_session_id(),
    }


def _decision_trace_data(decision: LLMDispatchDecision, event: MessageEvent, dispatch_id: str) -> dict[str, Any]:
    return {
        "dispatch_id": dispatch_id,
        "should_call": decision.should_call,
        "intent": decision.intent,
        "target_capability": decision.target_capability,
        "capability_id": decision.target_capability,
        "arguments": dict(decision.arguments),
        "confidence": decision.confidence,
        "risk_level": decision.risk_level,
        "confirmation_required": decision.confirmation_required,
        "session": _session(event),
    }


def _sent_message_id(response: Any) -> str | None:
    if isinstance(response, dict):
        for key in ("message_id", "id"):
            if response.get(key) is not None:
                return str(response[key])
        data = response.get("data")
        if isinstance(data, dict) and data.get("message_id") is not None:
            return str(data["message_id"])
    return None
