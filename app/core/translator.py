from __future__ import annotations

from typing import TYPE_CHECKING, Any

import anyio
import yaml
from discord import app_commands
from loguru import logger

if TYPE_CHECKING:
    import discord

DEFAULT_LANG = "en_US"


class AppCommandTranslator(app_commands.Translator):
    async def translate(
        self,
        string: app_commands.locale_str,
        locale: discord.Locale,
        _: app_commands.TranslationContextTypes,
    ) -> str | None:
        try:
            return translator.translate(string.message, lang=locale.value)
        except Exception:
            logger.exception("Failed to translate app command string")
            return translator.translate(string.message, lang=DEFAULT_LANG)


class Translator:
    def __init__(self) -> None:
        self._l10n: dict[str, dict[str, str]] = {}

    async def load(self) -> None:
        async for file in anyio.Path("./l10n").glob("*.yaml"):
            self._l10n[file.stem] = yaml.safe_load(await file.read_text(encoding="utf-8"))

    def translate(self, key: str, *, lang: str, **kwargs: Any) -> str:
        lang = lang.replace("-", "_")
        if lang not in self._l10n:
            lang = DEFAULT_LANG

        string = self._l10n[lang].get(key)
        if not string:
            if lang == DEFAULT_LANG:
                return key
            return self.translate(key, lang=DEFAULT_LANG, **kwargs)
        return string.format(**kwargs)


translator = Translator()
