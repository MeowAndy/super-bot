"""Generic source scanners used by framework-specific adapters."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..capabilities import fingerprint_paths
from .base import ScannedPlugin

LOOSE_PLUGIN_SUFFIXES = {".py", ".js", ".ts", ".mjs", ".cjs"}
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


@dataclass(frozen=True, slots=True)
class FrameworkScanProfile:
    framework: str
    adapter: str
    source_suffixes: tuple[str, ...]
    command_patterns: tuple[re.Pattern[str], ...]
    trigger_keywords: dict[str, tuple[str, ...]]
    command_list_patterns: tuple[re.Pattern[str], ...] = ()
    plugin_subdirs: tuple[str, ...] = ("plugins",)


@dataclass(frozen=True, slots=True)
class _PluginRoot:
    path: Path
    source_paths: tuple[Path, ...] | None = None

    @property
    def name(self) -> str:
        return self.path.stem if self.path.is_file() else self.path.name


class SourceTreeScanner:
    """Reusable source-level scanner for framework plugin directories."""

    def __init__(self, root: str | Path, profile: FrameworkScanProfile) -> None:
        self.root = Path(root)
        self.profile = profile

    def scan(self) -> list[ScannedPlugin]:
        if not self.root.exists():
            raise FileNotFoundError(self.root)
        plugins = [self._scan_plugin(path) for path in self._plugin_roots()]
        return [plugin for plugin in plugins if plugin.source_paths]

    def _plugin_roots(self) -> list[_PluginRoot]:
        suffixes = self._source_suffixes()
        plugin_roots: list[_PluginRoot] = []
        seen_paths: set[str] = set()
        for subdir in self.profile.plugin_subdirs:
            base = self.root / subdir
            if base.is_dir():
                roots = [_PluginRoot(path) for path in base.iterdir() if path.is_dir() and not path.name.startswith(".")]
                roots.extend(_PluginRoot(path, (path,)) for path in _direct_plugin_files(base, suffixes))
                if roots:
                    _extend_unique_plugin_roots(plugin_roots, roots, seen_paths)
                else:
                    _append_unique_plugin_root(plugin_roots, _PluginRoot(base), seen_paths)
        if plugin_roots:
            return _sort_plugin_roots(plugin_roots)
        if _direct_plugin_files(self.root, suffixes):
            return [_PluginRoot(self.root)]
        roots = [path for path in self.root.iterdir() if path.is_dir() and not path.name.startswith(".")]
        return [_PluginRoot(path) for path in sorted(roots)] if roots else [_PluginRoot(self.root)]

    def _scan_plugin(self, plugin_root: _PluginRoot) -> ScannedPlugin:
        suffixes = {suffix.lower() for suffix in self.profile.source_suffixes}
        if plugin_root.source_paths is None:
            source_paths = [
                path
                for path in plugin_root.path.rglob("*")
                if _is_scannable_source(path, suffixes, scan_root=plugin_root.path)
            ]
        else:
            source_paths = [
                path
                for path in plugin_root.source_paths
                if _is_scannable_source(path, suffixes, scan_root=plugin_root.path)
            ]
        commands: list[str] = []
        samples: list[str] = []
        for path in source_paths:
            text = _read_text(path)
            if not text:
                continue
            samples.append(text[:3000])
            for pattern in self.profile.command_patterns:
                commands.extend(_clean_command(match.group(1)) for match in pattern.finditer(text))
            for pattern in self.profile.command_list_patterns:
                for match in pattern.finditer(text):
                    commands.extend(_clean_command(command) for command in _extract_quoted_values(match.group(1)))
        commands = list(dict.fromkeys(command for command in commands if command))
        if not commands and _only_metadata_or_config_sources(source_paths):
            source_paths = []
            samples = []
        triggers = _guess_triggers(plugin_root.name, commands, " ".join(samples), self.profile.trigger_keywords)
        return ScannedPlugin(
            framework=self.profile.framework,
            adapter=self.profile.adapter,
            name=plugin_root.name,
            root_path=str(plugin_root.path),
            source_paths=[str(path) for path in source_paths],
            commands=commands,
            natural_language_triggers=triggers,
            version_fingerprint=fingerprint_paths(source_paths, root=self.root),
            metadata={"source_count": len(source_paths)},
        )

    def _source_suffixes(self) -> set[str]:
        return {suffix.lower() for suffix in self.profile.source_suffixes}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        raise OSError(f"failed to read source file {path}: {exc}") from exc


def _sort_plugin_roots(roots: list[_PluginRoot]) -> list[_PluginRoot]:
    return sorted(roots, key=lambda root: (root.name.casefold(), str(root.path).casefold()))


def _extend_unique_plugin_roots(
    roots: list[_PluginRoot],
    new_roots: list[_PluginRoot],
    seen_paths: set[str],
) -> None:
    for root in new_roots:
        _append_unique_plugin_root(roots, root, seen_paths)


def _append_unique_plugin_root(roots: list[_PluginRoot], root: _PluginRoot, seen_paths: set[str]) -> None:
    path_key = _plugin_root_path_key(root.path)
    if path_key in seen_paths:
        return
    seen_paths.add(path_key)
    roots.append(root)


def _plugin_root_path_key(path: Path) -> str:
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path.absolute()
    return os.path.normcase(str(resolved))


def _direct_plugin_files(path: Path, suffixes: set[str]) -> list[Path]:
    return sorted(
        child
        for child in path.iterdir()
        if child.is_file() and child.suffix.lower() in suffixes and child.suffix.lower() in LOOSE_PLUGIN_SUFFIXES
    )


def _is_scannable_source(path: Path, suffixes: set[str], *, scan_root: Path | None = None) -> bool:
    return (
        path.is_file()
        and path.suffix.lower() in suffixes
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


def _clean_command(value: str) -> str:
    value = value.strip().strip("^$")
    value = value.replace("\\s+", " ").replace(".*", " {prompt}").replace("(.*)", "{prompt}")
    value = value.replace("\\", "")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _extract_quoted_values(value: str) -> list[str]:
    return [match.group(1) for match in re.finditer(r"['\"]([^'\"]+)['\"]", value)]


def _guess_triggers(
    name: str,
    commands: list[str],
    text: str,
    trigger_keywords: dict[str, tuple[str, ...]],
) -> list[str]:
    haystack = f"{name} {' '.join(commands)} {text}".casefold()
    triggers: list[str] = []
    for trigger, keywords in trigger_keywords.items():
        if any(keyword.casefold() in haystack for keyword in keywords):
            triggers.append(trigger)
    if not triggers:
        triggers.extend(command.lstrip("#!/").split(" ", 1)[0] for command in commands[:5])
    return list(dict.fromkeys(trigger for trigger in triggers if trigger))
