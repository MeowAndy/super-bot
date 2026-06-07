"""In-memory and JSON-backed capability index."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Mapping
from pathlib import Path

from ..utils.files import atomic_write_text
from .models import CapabilityCard, CapabilityMatch


class CapabilityIndex:
    """Stores learned capability cards and provides simple text matching."""

    def __init__(self, cards: Iterable[CapabilityCard] = ()) -> None:
        self._cards: dict[str, CapabilityCard] = {}
        self._lock = threading.RLock()
        for card in cards:
            self.add(card)

    def add(self, card: CapabilityCard) -> CapabilityCard:
        with self._lock:
            self._cards[card.capability_id] = card
        return card

    def upsert_many(self, cards: Iterable[CapabilityCard]) -> list[CapabilityCard]:
        upserted: list[CapabilityCard] = []
        with self._lock:
            for card in cards:
                existing = self.get(card.capability_id)
                if existing is not None:
                    _preserve_operator_policy(existing, card)
                self.add(card)
                upserted.append(card)
        return upserted

    def sync_framework(
        self,
        framework: str,
        cards: Iterable[CapabilityCard],
        *,
        mark_missing_unavailable: bool = True,
    ) -> dict[str, list[str]]:
        with self._lock:
            incoming = list(cards)
            incoming_ids = {card.capability_id for card in incoming}
            existing_ids = {card.capability_id for card in self.list(framework=framework)}
            self.upsert_many(incoming)
            disabled: list[str] = []
            if mark_missing_unavailable:
                for capability_id in sorted(existing_ids - incoming_ids):
                    card = self._cards[capability_id]
                    if card.enabled or card.unavailable_reason == "source_missing":
                        card.enabled = False
                        card.unavailable_reason = "source_missing"
                    disabled.append(capability_id)
        return {"upserted": sorted(incoming_ids), "disabled": disabled}

    def remove(self, capability_id: str) -> CapabilityCard | None:
        with self._lock:
            return self._cards.pop(capability_id, None)

    def get(self, capability_id: str) -> CapabilityCard | None:
        with self._lock:
            return self._cards.get(capability_id)

    def set_enabled(self, capability_id: str, enabled: bool) -> CapabilityCard:
        with self._lock:
            card = self._require(capability_id)
            card.enabled = enabled
        return card

    def update_card(self, capability_id: str, **updates: object) -> CapabilityCard:
        with self._lock:
            card = self._require(capability_id)
            for key, value in updates.items():
                if not hasattr(card, key):
                    raise AttributeError(f"unknown capability field: {key}")
                setattr(card, key, value)
        return card

    def list(
        self,
        *,
        enabled_only: bool = False,
        framework: str | None = None,
    ) -> list[CapabilityCard]:
        with self._lock:
            cards = list(self._cards.values())
        if enabled_only:
            cards = [card for card in cards if card.enabled]
        if framework is not None:
            cards = [card for card in cards if card.framework == framework]
        return sorted(cards, key=lambda card: card.capability_id)

    def match(self, text: str, *, enabled_only: bool = True, limit: int = 5) -> list[CapabilityMatch]:
        normalized = text.casefold()
        matches: list[CapabilityMatch] = []
        for card in self.list(enabled_only=enabled_only):
            score = 0.0
            matched_terms: list[str] = []
            for term in _terms_for(card):
                term_norm = term.casefold().strip()
                if not term_norm:
                    continue
                if term_norm in normalized:
                    score += 1.0 if len(term_norm) <= 3 else 1.5
                    matched_terms.append(term)
            if score > 0:
                matches.append(CapabilityMatch(card=card, score=score, matched_terms=tuple(matched_terms)))
        matches.sort(key=lambda item: (-item.score, item.card.capability_id))
        return matches[:limit]

    def to_list(self) -> list[dict[str, object]]:
        return [card.to_dict() for card in self.list()]

    def save(self, path: str | Path) -> None:
        atomic_write_text(path, json.dumps(self.to_list(), ensure_ascii=False, indent=2) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> "CapabilityIndex":
        path_obj = Path(path)
        if not path_obj.exists():
            return cls()
        data = json.loads(path_obj.read_text(encoding="utf-8-sig"))
        if not isinstance(data, list):
            raise ValueError("capability index JSON must be a list")
        cards: list[CapabilityCard] = []
        seen_ids: set[str] = set()
        for item in data:
            if not isinstance(item, Mapping):
                raise ValueError("capability entries must be objects")
            try:
                card = CapabilityCard.from_dict(item)
            except KeyError as exc:
                raise ValueError(f"capability entry missing required field: {exc.args[0]}") from exc
            if card.capability_id in seen_ids:
                raise ValueError(f"duplicate capability_id: {card.capability_id}")
            seen_ids.add(card.capability_id)
            cards.append(card)
        return cls(cards)

    def _require(self, capability_id: str) -> CapabilityCard:
        card = self.get(capability_id)
        if card is None:
            raise KeyError(f"unknown capability: {capability_id}")
        return card


def _terms_for(card: CapabilityCard) -> tuple[str, ...]:
    terms: list[str] = []
    terms.extend(card.natural_language_triggers)
    terms.extend(_command_terms(command) for command in card.commands)
    terms.extend(str(item) for item in card.metadata.get("aliases", []) if item)
    return tuple(dict.fromkeys(term for term in terms if term))


def _preserve_operator_policy(existing: CapabilityCard, incoming: CapabilityCard) -> None:
    """Keep mutable control-surface policy while refreshing learned source facts."""

    incoming.delivery_mode = existing.delivery_mode
    incoming.confirmation_policy = existing.confirmation_policy
    incoming.risk_level = existing.risk_level
    incoming.permissions = dict(existing.permissions)
    if not existing.enabled and existing.unavailable_reason != "source_missing":
        incoming.enabled = existing.enabled
        incoming.unavailable_reason = existing.unavailable_reason


def _command_terms(command: str) -> str:
    return (
        command.replace("{prompt}", "")
        .replace("{target}", "")
        .replace("{query}", "")
        .replace("^", "")
        .replace("$", "")
        .strip()
    )
