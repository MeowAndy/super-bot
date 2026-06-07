"""Confirmation gate used before invoking external framework capabilities."""

from __future__ import annotations

import copy
import re
import threading
import time
from collections.abc import Iterable

from .decision import LLMDispatchDecision, PendingConfirmation


DEFAULT_CONFIRM_WORDS = ("去执行", "执行", "去吧", "确认", "可以", "开始", "yes", "y")
DEFAULT_CANCEL_WORDS = ("取消", "算了", "不用", "不要", "no", "n")


class ConfirmationStore:
    """Small in-memory pending confirmation store."""

    def __init__(
        self,
        *,
        confirm_words: Iterable[str] = DEFAULT_CONFIRM_WORDS,
        cancel_words: Iterable[str] = DEFAULT_CANCEL_WORDS,
        ttl_seconds: float = 300.0,
    ) -> None:
        self.confirm_words = tuple(word.casefold() for word in confirm_words)
        self.cancel_words = tuple(word.casefold() for word in cancel_words)
        self.ttl_seconds = ttl_seconds
        self._pending: dict[str, PendingConfirmation] = {}
        self._lock = threading.RLock()

    def put(
        self,
        session_id: str,
        decision: LLMDispatchDecision,
        *,
        prompt: str,
        reference_message_id: str | None = None,
    ) -> PendingConfirmation:
        with self._lock:
            pending = PendingConfirmation(
                session_id=session_id,
                decision=copy.deepcopy(decision),
                prompt=prompt,
                reference_message_id=reference_message_id,
            )
            self._pending[session_id] = pending
            return pending

    def get(self, session_id: str) -> PendingConfirmation | None:
        with self._lock:
            pending = self._pending.get(session_id)
            if pending is not None and self._is_expired(pending):
                self._pending.pop(session_id, None)
                return None
            return pending

    def pop(self, session_id: str) -> PendingConfirmation | None:
        with self._lock:
            return self._pending.pop(session_id, None)

    def consume_if_confirmed(self, session_id: str, text: str) -> LLMDispatchDecision | None:
        return self.consume_if_confirmed_with_reference(session_id, text, reference_message_id=None)

    def consume_if_confirmed_with_reference(
        self,
        session_id: str,
        text: str,
        *,
        reference_message_id: str | None,
    ) -> LLMDispatchDecision | None:
        normalized = text.casefold().strip()
        with self._lock:
            pending = self._pending.get(session_id)
            if pending is not None and self._is_expired(pending):
                self._pending.pop(session_id, None)
                pending = None
            if pending is None:
                return None
            if _matches_any_word(normalized, self.cancel_words):
                self._pending.pop(session_id, None)
                return LLMDispatchDecision(should_call=False, reason="confirmation_cancelled")
            if _matches_any_word(normalized, self.confirm_words):
                if pending.reference_message_id and reference_message_id != pending.reference_message_id:
                    return LLMDispatchDecision(
                        should_call=False,
                        confirmation_required=True,
                        reason="confirmation_reference_required",
                    )
                self._pending.pop(session_id, None)
                decision = copy.deepcopy(pending.decision)
                decision.confirmation_required = False
                decision.reason = "confirmation_accepted"
                return decision
            return None

    def _is_expired(self, pending: PendingConfirmation) -> bool:
        return self.ttl_seconds <= 0 or time.monotonic() - pending.created_at > self.ttl_seconds


def _matches_any_word(text: str, words: tuple[str, ...]) -> bool:
    return any(_matches_word(text, word) for word in words)


def _matches_word(text: str, word: str) -> bool:
    if not word:
        return False
    if word.isascii() and re.fullmatch(r"[a-z0-9_+-]+", word):
        return re.search(rf"(?<![a-z0-9_+-]){re.escape(word)}(?![a-z0-9_+-])", text) is not None
    return word in text
