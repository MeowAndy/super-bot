"""Focused scanner realism tests for noisy source trees."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from superbot.scanners.koishi import KoishiScanner
from superbot.scanners.nonebot import NoneBotScanner


class ScannerRealismTests(unittest.TestCase):
    def test_source_tree_scanner_ignores_generated_and_cache_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "weather"
            plugin.mkdir(parents=True)
            (plugin / "__init__.py").write_text(
                'from nonebot import on_command\nweather = on_command("weather")\n',
                encoding="utf-8",
            )
            for dirname, command in (
                ("generated", "generated_weather"),
                ("cache", "cached_weather"),
                (".cache", "hidden_cached_weather"),
                ("build", "built_weather"),
            ):
                nested = plugin / dirname
                nested.mkdir()
                (nested / "stale.py").write_text(
                    f'from nonebot import on_command\nstale = on_command("{command}")\n',
                    encoding="utf-8",
                )

            plugins = NoneBotScanner(root).scan()

            self.assertEqual(len(plugins), 1)
            self.assertEqual(plugins[0].name, "weather")
            self.assertEqual(plugins[0].commands, ["weather"])
            self.assertEqual([Path(path).name for path in plugins[0].source_paths], ["__init__.py"])

    def test_config_only_plugin_dirs_without_commands_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata_only = root / "plugins" / "metadata_only"
            metadata_only.mkdir(parents=True)
            (metadata_only / "package.json").write_text(
                '{"name": "metadata-only", "description": "documentation only"}',
                encoding="utf-8",
            )
            (metadata_only / "README.md").write_text("No runtime command declarations here.", encoding="utf-8")

            configured = root / "plugins" / "configured"
            configured.mkdir(parents=True)
            (configured / "commands.yaml").write_text(
                'commands: ["inspect", "audit"]\n',
                encoding="utf-8",
            )

            plugins = KoishiScanner(root).scan()
            by_name = {plugin.name: plugin for plugin in plugins}

            self.assertNotIn("metadata_only", by_name)
            self.assertIn("configured", by_name)
            self.assertEqual(by_name["configured"].commands, ["inspect", "audit"])

    def test_cache_named_plugin_root_is_not_excluded_by_its_own_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "cache"
            plugin.mkdir(parents=True)
            (plugin / "__init__.py").write_text(
                'from nonebot import on_command\ncache = on_command("cache")\n',
                encoding="utf-8",
            )

            plugins = NoneBotScanner(root).scan()

            self.assertEqual([plugin.name for plugin in plugins], ["cache"])
            self.assertEqual(plugins[0].commands, ["cache"])


if __name__ == "__main__":
    unittest.main()
