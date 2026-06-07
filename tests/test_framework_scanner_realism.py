"""Framework-specific scanner realism tests for SourceTreeScanner profiles."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from superbot.scanners.astrbot import AstrBotScanner
from superbot.scanners.base import ScannedPlugin
from superbot.scanners.gsuid import GSUIDScanner
from superbot.scanners.kivibot import KiviBotScanner


@dataclass(frozen=True, slots=True)
class FrameworkSpec:
    name: str
    scanner: Callable[[Path], object]
    plugin_subdir: Path
    source_name: str
    command_source_template: str

    def write_command_source(self, plugin_root: Path, command: str) -> Path:
        source_path = plugin_root / self.source_name
        source_path.write_text(self.command_source_template.format(command=command), encoding="utf-8")
        return source_path


SPECS = (
    FrameworkSpec(
        name="astrbot",
        scanner=AstrBotScanner,
        plugin_subdir=Path("data") / "plugins",
        source_name="main.py",
        command_source_template='from astrbot.api import filter\n\n@filter.command("{command}")\nasync def handler():\n    pass\n',
    ),
    FrameworkSpec(
        name="gsuid_core",
        scanner=GSUIDScanner,
        plugin_subdir=Path("gsuid_core") / "plugins",
        source_name="main.py",
        command_source_template='from gsuid_core.sv import SV\n\nsv = SV("demo")\n\n@sv.on_fullmatch("{command}")\nasync def handler():\n    pass\n',
    ),
    FrameworkSpec(
        name="kivibot",
        scanner=KiviBotScanner,
        plugin_subdir=Path("plugins"),
        source_name="index.js",
        command_source_template='module.exports = (bot) => {{ bot.command("{command}", () => undefined) }};\n',
    ),
)


class FrameworkScannerRealismTests(unittest.TestCase):
    def test_framework_profiles_ignore_generated_and_cache_dirs(self) -> None:
        for spec in SPECS:
            with self.subTest(framework=spec.name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                plugin = root / spec.plugin_subdir / "weather"
                plugin.mkdir(parents=True)
                source_path = spec.write_command_source(plugin, "weather")
                for dirname, command in (
                    ("generated", "generated_weather"),
                    ("cache", "cached_weather"),
                    (".cache", "hidden_cached_weather"),
                    ("build", "built_weather"),
                    ("dist", "dist_weather"),
                ):
                    nested = plugin / dirname
                    nested.mkdir()
                    spec.write_command_source(nested, command)

                plugins = _scan(spec, root)

                self.assertEqual([plugin.name for plugin in plugins], ["weather"])
                self.assertEqual(plugins[0].commands, ["weather"])
                self.assertEqual([Path(path).name for path in plugins[0].source_paths], [source_path.name])

    def test_framework_profiles_ignore_metadata_config_only_plugin_dirs(self) -> None:
        for spec in SPECS:
            with self.subTest(framework=spec.name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                metadata_only = root / spec.plugin_subdir / "metadata_only"
                metadata_only.mkdir(parents=True)
                (metadata_only / "package.json").write_text(
                    '{"name": "metadata-only", "description": "documentation only"}',
                    encoding="utf-8",
                )
                (metadata_only / "README.md").write_text("No runtime command declarations here.", encoding="utf-8")

                configured = root / spec.plugin_subdir / "configured"
                configured.mkdir(parents=True)
                (configured / "commands.yaml").write_text('commands: ["inspect", "audit"]\n', encoding="utf-8")

                by_name = {plugin.name: plugin for plugin in _scan(spec, root)}

                self.assertNotIn("metadata_only", by_name)
                self.assertEqual(by_name["configured"].commands, ["inspect", "audit"])

    def test_framework_profiles_allow_cache_named_plugin_root(self) -> None:
        for spec in SPECS:
            with self.subTest(framework=spec.name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                plugin = root / spec.plugin_subdir / "cache"
                plugin.mkdir(parents=True)
                spec.write_command_source(plugin, "cache")

                plugins = _scan(spec, root)

                self.assertEqual([plugin.name for plugin in plugins], ["cache"])
                self.assertEqual(plugins[0].commands, ["cache"])


def _scan(spec: FrameworkSpec, root: Path) -> list[ScannedPlugin]:
    scanner = spec.scanner(root)
    return scanner.scan()  # type: ignore[no-any-return, attr-defined]


if __name__ == "__main__":
    unittest.main()
