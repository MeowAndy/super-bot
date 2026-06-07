"""Configured scanner registry and scan-to-capability synchronization."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import threading
from typing import Any

from ..capabilities import CapabilityIndex
from ..learning import SourceLearner
from ..utils.serialization import json_safe
from .astrbot import AstrBotScanner
from .gsuid import GSUIDScanner
from .kivibot import KiviBotScanner
from .koishi import KoishiScanner
from .nonebot import NoneBotScanner
from .yunzai import YunzaiScanner

SCANNER_TYPES = {
    "yunzai": YunzaiScanner,
    "astrbot": AstrBotScanner,
    "nonebot": NoneBotScanner,
    "gsuid_core": GSUIDScanner,
    "koishi": KoishiScanner,
    "kivibot": KiviBotScanner,
}


@dataclass(slots=True)
class ScannerConfig:
    framework: str
    root_path: str
    enabled: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "framework": self.framework,
            "root_path": self.root_path,
            "enabled": self.enabled,
            "metadata": json_safe(self.metadata),
        }


@dataclass(slots=True)
class ScanResult:
    framework: str
    scanned_plugins: int
    learned_capabilities: int
    upserted: list[str] = field(default_factory=list)
    disabled: list[str] = field(default_factory=list)
    error: str = ""
    skipped: bool = False
    skipped_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "framework": self.framework,
            "scanned_plugins": self.scanned_plugins,
            "learned_capabilities": self.learned_capabilities,
            "upserted": list(self.upserted),
            "disabled": list(self.disabled),
            "error": self.error,
            "skipped": self.skipped,
            "skipped_reason": self.skipped_reason,
        }


class ScannerRegistry:
    def __init__(self, capability_index: CapabilityIndex, *, learner: SourceLearner | None = None) -> None:
        self.capability_index = capability_index
        self.learner = learner or SourceLearner()
        self.configs: dict[str, ScannerConfig] = {}
        self._lock = threading.RLock()

    def configure(
        self,
        framework: str,
        root_path: str,
        *,
        enabled: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> ScannerConfig:
        framework_name = str(framework).strip()
        root_value = str(root_path).strip()
        if framework_name not in SCANNER_TYPES:
            raise KeyError(f"unsupported scanner framework: {framework_name}")
        if not root_value:
            raise ValueError("scanner root_path must not be empty")
        with self._lock:
            existing = self.configs.get(framework_name)
            next_metadata = dict(existing.metadata) if existing is not None and metadata is None else dict(metadata or {})
            config = ScannerConfig(framework=framework_name, root_path=str(Path(root_value)), enabled=enabled)
            config.metadata = next_metadata
            self.configs[framework_name] = config
            return config

    def list(self) -> list[ScannerConfig]:
        with self._lock:
            return [self.configs[key] for key in sorted(self.configs)]

    def scan(self, framework: str) -> ScanResult:
        framework_name = str(framework).strip()
        with self._lock:
            config = self.configs.get(framework_name)
            if config is None:
                raise KeyError(f"scanner is not configured: {framework_name}")
            configured_framework = config.framework
            root_path = config.root_path
            enabled = config.enabled
        if not enabled:
            return ScanResult(
                framework=configured_framework,
                scanned_plugins=0,
                learned_capabilities=0,
                skipped=True,
                skipped_reason="disabled",
            )

        scanner_type = SCANNER_TYPES[configured_framework]
        plugins = scanner_type(root_path).scan()
        cards = [card for plugin in plugins for card in self.learner.learn(plugin)]
        sync = self.capability_index.sync_framework(configured_framework, cards)
        return ScanResult(
            framework=configured_framework,
            scanned_plugins=len(plugins),
            learned_capabilities=len(cards),
            upserted=sync["upserted"],
            disabled=sync["disabled"],
        )

    def scan_all(self) -> list[ScanResult]:
        results: list[ScanResult] = []
        for config in self.list():
            try:
                results.append(self.scan(config.framework))
            except (OSError, KeyError, ValueError) as exc:
                results.append(
                    ScanResult(
                        framework=config.framework,
                        scanned_plugins=0,
                        learned_capabilities=0,
                        error=str(exc),
                    )
                )
        return results
