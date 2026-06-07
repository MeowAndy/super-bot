"""Base models for external framework plugin scanners."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ScannedPlugin:
    framework: str
    adapter: str
    name: str
    root_path: str
    source_paths: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    natural_language_triggers: list[str] = field(default_factory=list)
    version_fingerprint: str = ""
    metadata: dict[str, object] = field(default_factory=dict)
