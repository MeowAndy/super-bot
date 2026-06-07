"""Precise trigger and conservative confirmation gate."""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..capabilities import CapabilityIndex
from ..core.events import MessageEvent
from .confirmation import ConfirmationStore
from .decision import LLMDispatchDecision
from .provider import DecisionProvider, DecisionProviderError


DEFAULT_BOT_NAMES = ("菲比", "superbot", "super-bot")
TOOL_HINTS = (
    "画",
    "绘图",
    "出图",
    "生成图片",
    "图片",
    "播放",
    "点歌",
    "搜索",
    "查",
    "禁言",
    "踢",
    "调用",
)


class TriggerGate:
    """Implements the v1.1 prefix/in-sentence trigger rules."""

    def __init__(
        self,
        capability_index: CapabilityIndex,
        *,
        bot_names: Iterable[str] = DEFAULT_BOT_NAMES,
        confirmation_store: ConfirmationStore | None = None,
        decision_provider: DecisionProvider | None = None,
    ) -> None:
        self.capability_index = capability_index
        self.bot_names = tuple(bot_names)
        self.confirmation_store = confirmation_store or ConfirmationStore()
        self.decision_provider = decision_provider

    def evaluate_event(self, event: MessageEvent) -> LLMDispatchDecision:
        confirmed = self.confirmation_store.consume_if_confirmed_with_reference(
            event.get_session_id(),
            event.message.plain_text,
            reference_message_id=_reply_message_id(event),
        )
        if confirmed is not None:
            return confirmed
        return self.evaluate_text(event.message.plain_text, session_id=event.get_session_id())

    def evaluate_text(self, text: str, *, session_id: str = "") -> LLMDispatchDecision:
        normalized_text = text.strip()
        if not normalized_text:
            return LLMDispatchDecision(should_call=False, reason="empty_message")

        prefix_name, prefix_body = self._prefix_match(normalized_text)
        contains_name = self._contains_name(normalized_text)
        if prefix_name is None and not contains_name:
            return LLMDispatchDecision(should_call=False, reason="bot_name_not_mentioned")

        body = prefix_body if prefix_name is not None else self._remove_names(normalized_text)
        provider_decision = self._provider_decision(
            text=normalized_text,
            body=body,
            session_id=session_id,
            has_prefix=prefix_name is not None,
        )
        if provider_decision is not None:
            return provider_decision

        matches = self.capability_index.match(body or normalized_text, limit=1)
        if not matches:
            if prefix_name is not None and _has_tool_hint(body):
                return LLMDispatchDecision(should_call=False, confidence=0.25, reason="no_capability_matched")
            return LLMDispatchDecision(should_call=False, reason="ordinary_mention")

        match = matches[0]
        prompt = _extract_prompt(body, match.matched_terms)
        confirmation_required = _confirmation_required(match.card.confirmation_policy, has_prefix=prefix_name is not None)
        reason = "prefix_tool_intent" if prefix_name is not None else "in_sentence_requires_confirmation"
        if confirmation_required and prefix_name is not None:
            reason = "confirmation_policy_required"
        decision = LLMDispatchDecision(
            should_call=True,
            intent=match.card.capability_id,
            target_capability=match.card.capability_id,
            arguments={"prompt": prompt} if prompt else {},
            confidence=min(0.95, 0.55 + match.score * 0.15),
            risk_level=match.card.risk_level,
            confirmation_required=confirmation_required,
            reason=reason,
        )

        if decision.confirmation_required:
            if session_id:
                self.confirmation_store.put(
                    session_id,
                    decision,
                    prompt=f"你真的要我去做 {match.card.capability_id} 吗？",
                )
        return decision

    def _provider_decision(
        self,
        *,
        text: str,
        body: str,
        session_id: str,
        has_prefix: bool,
    ) -> LLMDispatchDecision | None:
        if self.decision_provider is None:
            return None
        capabilities = self.capability_index.list(enabled_only=True)
        if not capabilities:
            return LLMDispatchDecision(should_call=False, reason="llm_no_enabled_capabilities")
        try:
            decision = self.decision_provider.decide(
                text=text,
                body=body,
                session_id=session_id,
                has_prefix=has_prefix,
                capabilities=capabilities,
            )
        except DecisionProviderError as exc:
            return LLMDispatchDecision(
                should_call=False,
                reason="llm_decision_error",
                arguments={"error": str(exc)},
            )
        if decision is None:
            return None
        if not decision.should_call:
            if not decision.reason:
                decision.reason = "llm_no_call"
            return decision
        target = str(decision.target_capability or "").strip()
        if not target:
            return LLMDispatchDecision(should_call=False, reason="llm_missing_capability")
        card = self.capability_index.get(target)
        if card is None:
            return LLMDispatchDecision(should_call=False, reason="llm_unknown_capability", intent=target)
        if not card.enabled:
            return LLMDispatchDecision(should_call=False, reason="llm_capability_disabled", intent=target)
        decision.target_capability = card.capability_id
        decision.intent = decision.intent or card.capability_id
        decision.risk_level = card.risk_level
        try:
            decision.confidence = max(0.0, min(1.0, float(decision.confidence)))
        except (TypeError, ValueError):
            return LLMDispatchDecision(should_call=False, reason="llm_confidence_invalid", intent=target)
        if not isinstance(decision.arguments, dict):
            return LLMDispatchDecision(should_call=False, reason="llm_arguments_invalid", intent=target)
        decision.arguments = dict(decision.arguments)
        if _confirmation_required(card.confirmation_policy, has_prefix=has_prefix):
            decision.confirmation_required = True
            if not decision.reason or decision.reason == "llm_decision":
                decision.reason = "llm_confirmation_required"
        self._store_provider_confirmation_if_needed(decision, session_id)
        return decision

    def _store_provider_confirmation_if_needed(self, decision: LLMDispatchDecision, session_id: str) -> None:
        if not decision.confirmation_required or not session_id or not decision.target_capability:
            return
        self.confirmation_store.put(
            session_id,
            decision,
            prompt=f"Confirm capability call: {decision.target_capability}?",
        )

    def _prefix_match(self, text: str) -> tuple[str | None, str]:
        for name in self.bot_names:
            pattern = rf"^\s*{re.escape(name)}(?:[\s,，:：]+|$)(.*)$"
            match = re.match(pattern, text, flags=re.IGNORECASE)
            if match:
                return name, match.group(1).strip()
        return None, text

    def _contains_name(self, text: str) -> bool:
        return any(name.casefold() in text.casefold() for name in self.bot_names)

    def _remove_names(self, text: str) -> str:
        body = text
        for name in self.bot_names:
            body = re.sub(re.escape(name), "", body, flags=re.IGNORECASE)
        return body.strip()


def _confirmation_required(policy: str, *, has_prefix: bool) -> bool:
    if policy == "always":
        return True
    if policy == "never":
        return False
    return not has_prefix


def _has_tool_hint(text: str) -> bool:
    normalized = text.casefold()
    return any(hint.casefold() in normalized for hint in TOOL_HINTS)


def _extract_prompt(text: str, matched_terms: tuple[str, ...]) -> str:
    prompt = text.strip()
    for term in sorted(matched_terms, key=len, reverse=True):
        if term:
            prompt = re.sub(re.escape(term), "", prompt, flags=re.IGNORECASE).strip()
    prompt = re.sub(r"^(帮我|请|麻烦|给我|一下|去|帮忙)+", "", prompt).strip()
    prompt = re.sub(r"^(画|绘制|生成|出图|播放|搜索|查找)+", "", prompt).strip()
    return prompt


def _reply_message_id(event: MessageEvent) -> str | None:
    reply = event.raw.get("reply")
    if isinstance(reply, dict) and reply.get("message_id") is not None:
        return str(reply["message_id"])
    message_id = event.raw.get("reply_message_id")
    if message_id is not None:
        return str(message_id)
    return None
