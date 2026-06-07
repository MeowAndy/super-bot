"""Invocation trace records for debugging dispatch and bridge decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import count
import threading
from typing import Any

from ..utils.serialization import json_safe

_trace_ids = count(1)


@dataclass(slots=True)
class TraceEntry:
    stage: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    trace_id: str = field(default_factory=lambda: str(next(_trace_ids)))
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "created_at": self.created_at.isoformat(),
            "stage": self.stage,
            "message": self.message,
            "data": json_safe(self.data),
        }


class TraceLog:
    def __init__(self, *, max_entries: int = 500) -> None:
        self.max_entries = max_entries
        self._entries: list[TraceEntry] = []
        self._lock = threading.RLock()

    def record(self, stage: str, message: str, **data: Any) -> TraceEntry:
        entry = TraceEntry(stage=stage, message=message, data=dict(data))
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self.max_entries:
                del self._entries[: len(self._entries) - self.max_entries]
        return entry

    def list(self) -> list[TraceEntry]:
        with self._lock:
            return list(self._entries)

    def to_list(self) -> list[dict[str, Any]]:
        return [entry.to_dict() for entry in self.list()]
