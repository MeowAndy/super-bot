"""KiviBot plugin scanner."""

from __future__ import annotations

import re
from pathlib import Path

from .generic import FrameworkScanProfile, SourceTreeScanner

PROFILE = FrameworkScanProfile(
    framework="kivibot",
    adapter="kivibot.source",
    source_suffixes=(".js", ".ts", ".json", ".yaml", ".yml", ".md"),
    command_patterns=(
        re.compile(r"(?:cmd|command|name)\s*[:=]\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"\.(?:cmd|command)\(\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"\.on\(['\"](?:message|command)['\"].*?['\"]([^'\"]+)['\"]", re.DOTALL),
        re.compile(r"(#[-_\w\u4e00-\u9fff]{1,24})"),
    ),
    command_list_patterns=(
        re.compile(r"(?:cmds|commands|aliases?)\s*[:=]\s*[\[{(]([^\]\})]*)[\]\})]"),
    ),
    trigger_keywords={
        "QQ操作": ("qq", "message", "群", "好友"),
        "画图": ("draw", "image", "画图", "绘图", "出图"),
        "管理": ("ban", "kick", "禁言", "踢", "管理"),
    },
    plugin_subdirs=("plugins",),
)


class KiviBotScanner(SourceTreeScanner):
    def __init__(self, root: str | Path) -> None:
        super().__init__(root, PROFILE)
