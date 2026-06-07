"""Focused realism coverage for NoneBot and Koishi source scanners."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from superbot.scanners.koishi import KoishiScanner
from superbot.scanners.nonebot import NoneBotScanner


class NoneBotKoishiScannerRealismTests(unittest.TestCase):
    def test_generated_and_dependency_dirs_do_not_contribute_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nonebot_plugin = root / "nonebot" / "src" / "plugins" / "weather"
            nonebot_plugin.mkdir(parents=True)
            (nonebot_plugin / "__init__.py").write_text(
                'from nonebot import on_command\nweather = on_command("weather")\n',
                encoding="utf-8",
            )
            for dirname, command in _NOISY_NONEBOT_DIRS.items():
                noisy = nonebot_plugin / dirname
                noisy.mkdir()
                (noisy / "stale.py").write_text(
                    f'from nonebot import on_command\nstale = on_command("{command}")\n',
                    encoding="utf-8",
                )

            koishi_plugin = root / "koishi" / "packages" / "weather"
            koishi_source = koishi_plugin / "src" / "index.ts"
            koishi_source.parent.mkdir(parents=True)
            koishi_source.write_text(
                "export function apply(ctx) { ctx.command('weather <city:text>') }\n",
                encoding="utf-8",
            )
            for dirname, command in _NOISY_KOISHI_DIRS.items():
                noisy = koishi_plugin / dirname
                noisy.mkdir()
                (noisy / "stale.ts").write_text(
                    f"export function apply(ctx) {{ ctx.command('{command}') }}\n",
                    encoding="utf-8",
                )

            nonebot_plugins = NoneBotScanner(root / "nonebot").scan()
            koishi_plugins = KoishiScanner(root / "koishi").scan()

            self.assertEqual([plugin.name for plugin in nonebot_plugins], ["weather"])
            self.assertEqual(nonebot_plugins[0].commands, ["weather"])
            self.assertEqual([Path(path).name for path in nonebot_plugins[0].source_paths], ["__init__.py"])
            self.assertEqual([plugin.name for plugin in koishi_plugins], ["weather"])
            self.assertEqual(koishi_plugins[0].commands, ["weather <city:text>"])
            self.assertEqual([Path(path).name for path in koishi_plugins[0].source_paths], ["index.ts"])

    def test_metadata_and_documentation_only_trees_are_not_callable_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nonebot_docs = root / "nonebot" / "plugins" / "docs_only"
            nonebot_docs.mkdir(parents=True)
            (nonebot_docs / "pyproject.toml").write_text(
                '[project]\nname = "nonebot-plugin-docs-only"\n',
                encoding="utf-8",
            )
            (nonebot_docs / "README.md").write_text(
                'Example only:\n```python\nfrom nonebot import on_command\ncmd = on_command("docs-only")\n```\n',
                encoding="utf-8",
            )
            nonebot_real = root / "nonebot" / "plugins" / "real_weather"
            nonebot_real.mkdir(parents=True)
            (nonebot_real / "__init__.py").write_text(
                'from nonebot import on_command\nweather = on_command("weather")\n',
                encoding="utf-8",
            )

            koishi_docs = root / "koishi" / "plugins" / "docs-only"
            koishi_docs.mkdir(parents=True)
            (koishi_docs / "package.json").write_text(
                '{"name": "koishi-plugin-docs-only", "description": "docs-only package metadata"}',
                encoding="utf-8",
            )
            (koishi_docs / "README.md").write_text(
                "Example only:\n```ts\nexport function apply(ctx) { ctx.command('docs-only') }\n```\n",
                encoding="utf-8",
            )
            koishi_real = root / "koishi" / "plugins" / "real-weather"
            koishi_real.mkdir(parents=True)
            (koishi_real / "index.ts").write_text(
                "export function apply(ctx) { ctx.command('weather <city:text>') }\n",
                encoding="utf-8",
            )

            nonebot_by_name = {plugin.name: plugin for plugin in NoneBotScanner(root / "nonebot").scan()}
            koishi_by_name = {plugin.name: plugin for plugin in KoishiScanner(root / "koishi").scan()}

            self.assertNotIn("docs_only", nonebot_by_name)
            self.assertEqual(nonebot_by_name["real_weather"].commands, ["weather"])
            self.assertNotIn("docs-only", koishi_by_name)
            self.assertEqual(koishi_by_name["real-weather"].commands, ["weather <city:text>"])

    def test_runtime_sources_extract_real_handlers_commands_and_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nonebot_plugin = root / "nonebot" / "plugins" / "weather"
            nonebot_plugin.mkdir(parents=True)
            (nonebot_plugin / "__init__.py").write_text(
                """
from nonebot import on_command, on_regex

weather = on_command("weather", aliases={"forecast", "wx"})
draw = on_regex(r"^draw\\s+(.*)$")

@weather.handle()
async def handle_weather():
    pass
""",
                encoding="utf-8",
            )
            koishi_plugin = root / "koishi" / "packages" / "toolbox" / "src"
            koishi_plugin.mkdir(parents=True)
            (koishi_plugin / "index.ts").write_text(
                """
import { Context } from 'koishi'

export function apply(ctx: Context) {
  ctx.command('weather <city:text>', 'weather forecast').alias('forecast')
  ctx.command('admin.kick <user:user>').alias(['kick', 'boot'])
}
""",
                encoding="utf-8",
            )

            nonebot_plugins = NoneBotScanner(root / "nonebot").scan()
            koishi_plugins = KoishiScanner(root / "koishi").scan()

            self.assertEqual([plugin.name for plugin in nonebot_plugins], ["weather"])
            self.assertTrue({"weather", "forecast", "wx", "draw"}.issubset(nonebot_plugins[0].commands))
            self.assertEqual([plugin.name for plugin in koishi_plugins], ["toolbox"])
            self.assertTrue(
                {"weather <city:text>", "forecast", "admin.kick <user:user>", "kick", "boot"}.issubset(
                    koishi_plugins[0].commands
                )
            )

    def test_non_utf8_runtime_sources_are_tolerated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nonebot_plugin = root / "nonebot" / "plugins" / "weather"
            nonebot_plugin.mkdir(parents=True)
            (nonebot_plugin / "__init__.py").write_bytes(
                b'from nonebot import on_command\nweather = on_command("weather")\n\xff\xfe'
            )
            koishi_plugin = root / "koishi" / "plugins" / "weather"
            koishi_plugin.mkdir(parents=True)
            (koishi_plugin / "index.ts").write_bytes(
                b"export function apply(ctx) { ctx.command('weather <city:text>') }\xff\xfe"
            )

            nonebot_plugins = NoneBotScanner(root / "nonebot").scan()
            koishi_plugins = KoishiScanner(root / "koishi").scan()

            self.assertEqual(nonebot_plugins[0].commands, ["weather"])
            self.assertEqual(koishi_plugins[0].commands, ["weather <city:text>"])


_NOISY_NONEBOT_DIRS = {
    "__pycache__": "pycache_weather",
    "build": "built_weather",
    "cache": "cached_weather",
    "dist": "dist_weather",
    "generated": "generated_weather",
    "node_modules": "node_modules_weather",
}

_NOISY_KOISHI_DIRS = {
    "__pycache__": "pycache_weather",
    "build": "built_weather",
    "cache": "cached_weather",
    "dist": "dist_weather",
    "generated": "generated_weather",
    "node_modules": "node_modules_weather",
}


if __name__ == "__main__":
    unittest.main()
