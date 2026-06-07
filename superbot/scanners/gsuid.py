"""GSUID Core plugin scanner."""

from __future__ import annotations

import re
from pathlib import Path

from .generic import FrameworkScanProfile, SourceTreeScanner

PROFILE = FrameworkScanProfile(
    framework="gsuid_core",
    adapter="gsuid.source",
    source_suffixes=(".py", ".json", ".yaml", ".yml", ".md"),
    command_patterns=(
        re.compile(r"@(?:sv\.)?on_(?:fullmatch|prefix|regex|keyword)\(\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"pm_name\s*=\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"command\s*[:=]\s*['\"]([^'\"]+)['\"]"),
    ),
    command_list_patterns=(
        re.compile(r"@(?:sv\.)?on_(?:fullmatch|prefix|keyword)\(\s*[\[{(]([^\]\})]*)[\]\})]"),
        re.compile(r"commands?\s*[:=]\s*[\[{(]([^\]\})]*)[\]\})]"),
    ),
    trigger_keywords={
        "查询": ("query", "查询", "面板", "攻略"),
        "群管理": ("admin", "permission", "权限", "管理"),
        "AI工具": ("ai", "tool", "工具"),
    },
    plugin_subdirs=("plugins", "gsuid_core/plugins"),
)


class GSUIDScanner(SourceTreeScanner):
    def __init__(self, root: str | Path) -> None:
        super().__init__(root, PROFILE)
