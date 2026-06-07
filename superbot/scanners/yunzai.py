"""Yunzai/TRSS-Yunzai plugin scanner."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from ..capabilities import fingerprint_paths
from .base import ScannedPlugin

SOURCE_SUFFIXES = {".js", ".mjs", ".cjs", ".ts", ".json", ".yaml", ".yml", ".md"}
LOOSE_PLUGIN_SUFFIXES = {".js", ".mjs", ".cjs", ".ts"}
ALWAYS_EXCLUDED_SOURCE_DIRS = {"node_modules", ".git", "__pycache__"}
NESTED_EXCLUDED_SOURCE_DIRS = {
    ".cache",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    "build",
    "cache",
    "dist",
    "generated",
    "htmlcov",
}
METADATA_ONLY_SUFFIXES = {".json", ".md", ".toml", ".yaml", ".yml"}
COMMAND_PATTERNS = (
    re.compile(r"reg\s*:\s*['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"/(\^?#?[^/]{1,80})/"),
    re.compile(r"(#[-_\w\u4e00-\u9fff]{1,24}(?:\s+\{?[a-zA-Z_][a-zA-Z0-9_]*\}?)?)"),
)


@dataclass(frozen=True, slots=True)
class _PluginRoot:
    path: Path
    source_paths: tuple[Path, ...] | None = None

    @property
    def name(self) -> str:
        return self.path.stem if self.path.is_file() else self.path.name


class YunzaiScanner:
    """Scan Yunzai-style plugin directories and extract command hints."""

    framework = "yunzai"
    adapter = "yunzai.source"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def scan(self) -> list[ScannedPlugin]:
        if not self.root.exists():
            raise FileNotFoundError(self.root)
        plugin_roots = self._plugin_roots()
        plugins = [self._scan_plugin(path) for path in plugin_roots]
        return [plugin for plugin in plugins if plugin.source_paths]

    def _plugin_roots(self) -> list[_PluginRoot]:
        plugin_dir = self.root / "plugins"
        if plugin_dir.is_dir():
            roots = [_PluginRoot(path) for path in plugin_dir.iterdir() if path.is_dir() and not path.name.startswith(".")]
            roots.extend(_PluginRoot(path, (path,)) for path in _direct_plugin_files(plugin_dir))
            return _sort_plugin_roots(roots) if roots else [_PluginRoot(plugin_dir)]
        if _direct_plugin_files(self.root):
            return [_PluginRoot(self.root)]
        roots = [_PluginRoot(path) for path in self.root.iterdir() if path.is_dir() and not path.name.startswith(".")]
        return _sort_plugin_roots(roots) if roots else [_PluginRoot(self.root)]

    def _scan_plugin(self, plugin_root: _PluginRoot) -> ScannedPlugin:
        if plugin_root.source_paths is None:
            source_paths = [
                path
                for path in plugin_root.path.rglob("*")
                if _is_scannable_source(path, scan_root=plugin_root.path)
            ]
        else:
            source_paths = [
                path
                for path in plugin_root.source_paths
                if _is_scannable_source(path, scan_root=plugin_root.path)
            ]
        commands: list[str] = []
        text_sample: list[str] = []
        for path in source_paths:
            text = _read_text(path)
            if not text:
                continue
            text_sample.append(text[:4000])
            commands.extend(_extract_commands(text))

        commands = _dedupe_commands(_normalize_command(command) for command in commands if command.strip())
        if not commands and _only_metadata_or_config_sources(source_paths):
            source_paths = []
            text_sample = []
        triggers = _guess_triggers(plugin_root.name, commands, " ".join(text_sample))
        return ScannedPlugin(
            framework=self.framework,
            adapter=self.adapter,
            name=plugin_root.name,
            root_path=str(plugin_root.path),
            source_paths=[str(path) for path in source_paths],
            commands=commands,
            natural_language_triggers=triggers,
            version_fingerprint=fingerprint_paths(source_paths, root=self.root),
            metadata={"source_count": len(source_paths)},
        )


def _sort_plugin_roots(roots: list[_PluginRoot]) -> list[_PluginRoot]:
    return sorted(roots, key=lambda root: (root.name.casefold(), str(root.path).casefold()))


def _direct_plugin_files(path: Path) -> list[Path]:
    return sorted(
        child
        for child in path.iterdir()
        if child.is_file() and child.suffix.lower() in LOOSE_PLUGIN_SUFFIXES
    )


def _is_scannable_source(path: Path, *, scan_root: Path | None = None) -> bool:
    return (
        path.is_file()
        and path.suffix.lower() in SOURCE_SUFFIXES
        and not _has_excluded_source_dir(path, scan_root=scan_root)
    )


def _has_excluded_source_dir(path: Path, *, scan_root: Path | None = None) -> bool:
    dir_parts = tuple(part.casefold() for part in path.parts[:-1])
    if any(part in ALWAYS_EXCLUDED_SOURCE_DIRS for part in dir_parts):
        return True
    relative_dir_parts = _relative_source_dir_parts(path, scan_root)
    return any(part in NESTED_EXCLUDED_SOURCE_DIRS for part in relative_dir_parts)


def _relative_source_dir_parts(path: Path, scan_root: Path | None) -> tuple[str, ...]:
    if scan_root is None:
        return tuple(part.casefold() for part in path.parts[:-1])
    anchor = scan_root.parent if scan_root.is_file() else scan_root
    try:
        relative = path.relative_to(anchor)
    except ValueError:
        return tuple(part.casefold() for part in path.parts[:-1])
    return tuple(part.casefold() for part in relative.parts[:-1])


def _only_metadata_or_config_sources(source_paths: list[Path]) -> bool:
    return bool(source_paths) and all(path.suffix.lower() in METADATA_ONLY_SUFFIXES for path in source_paths)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        raise OSError(f"failed to read source file {path}: {exc}") from exc


def _extract_commands(text: str) -> list[str]:
    commands: list[str] = []
    for pattern in COMMAND_PATTERNS:
        commands.extend(match.group(1) for match in pattern.finditer(text))
    return commands


def _normalize_command(command: str) -> str:
    command = command.strip().strip("^$")
    command = re.sub(r"\(\.[*+]\)", " {prompt}", command)
    command = command.replace("\\s+", " ").replace(".*", " {prompt}")
    command = re.sub(r"\(\?:?([^|)]+)(?:\|[^)]*)?\)", r"\1", command)
    command = command.replace("\\", "")
    command = re.sub(r"\s+", " ", command)
    return command.strip()


def _dedupe_commands(commands: Iterable[str]) -> list[str]:
    unique_commands = list(dict.fromkeys(command for command in commands if command))
    templated_bases = {
        command.split(" {prompt}", 1)[0]
        for command in unique_commands
        if command.endswith(" {prompt}")
    }
    return [
        command
        for command in unique_commands
        if command not in templated_bases or command.endswith(" {prompt}")
    ]


def _guess_triggers(name: str, commands: list[str], text: str) -> list[str]:
    haystack = f"{name} {' '.join(commands)} {text}".casefold()
    triggers: list[str] = []
    if any(term in haystack for term in ("bnn", "draw", "image", "paint", "绘", "画图", "出图")):
        triggers.extend(["画图", "绘图", "出图", "生成图片"])
    if any(term in haystack for term in ("music", "song", "点歌", "播放")):
        triggers.extend(["点歌", "播放音乐"])
    if any(term in haystack for term in ("ban", "kick", "禁言", "踢")):
        triggers.extend(["群管理", "禁言", "踢人"])
    if not triggers:
        for command in commands[:5]:
            triggers.append(command.lstrip("#!/").split(" ", 1)[0])
    return list(dict.fromkeys(triggers))
