from __future__ import annotations

import re
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands
from loguru import logger

from app.core.translator import translator
from app.db.models import PanelTemplate
from app.markup import parse_template
from app.markup.validator import validate
from app.panel.permissions import check_message_author, check_role_hierarchy

if TYPE_CHECKING:
    from app.types import Interaction

_TEMPLATE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


async def _notify_template_creator(
    bot: commands.Bot, created_by: int, message_id: int, errors: list[str], *, lang: str
) -> None:
    logger.warning(
        f"Edited template message {message_id} has validation errors; skipping update: {errors}"
    )
    try:
        creator = await bot.fetch_user(created_by)
        error_list = "\n".join(f"• {e}" for e in errors)
        await creator.send(
            translator.translate(
                "template_errors_dm", lang=lang, message_id=message_id, errors=error_list
            )
        )
    except Exception as e:
        logger.warning(f"Could not notify template creator: {e}")


class TemplatesCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._define_template_ctx_menu = app_commands.ContextMenu(
            name=locale_str("define_as_template"), callback=self._define_template
        )
        self.bot.tree.add_command(self._define_template_ctx_menu)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(
            self._define_template_ctx_menu.name, type=self._define_template_ctx_menu.type
        )

    @app_commands.checks.has_permissions(manage_roles=True)
    async def _define_template(self, interaction: Interaction, message: discord.Message) -> None:  # noqa: PLR0911
        lang = interaction.locale.value
        if message.author.bot or message.webhook_id is not None:
            await interaction.response.send_message(
                translator.translate("template_user_message_only", lang=lang), ephemeral=True
            )
            return

        if not message.content:
            await interaction.response.send_message(
                translator.translate("no_text_content", lang=lang), ephemeral=True
            )
            return

        if message.guild is None:
            await interaction.response.send_message(
                translator.translate("server_only_command", lang=lang), ephemeral=True
            )
            return

        parsed = parse_template(message.content)

        if parsed.template_id is None:
            await interaction.response.send_message(
                translator.translate("template_tag_required", lang=lang), ephemeral=True
            )
            return

        if not _TEMPLATE_ID_RE.match(parsed.template_id):
            await interaction.response.send_message(
                translator.translate(
                    "invalid_template_id", lang=lang, template_id=parsed.template_id
                ),
                ephemeral=True,
            )
            return

        errors = validate(parsed, lang=lang)
        if errors:
            error_list = "\n".join(f"• {e}" for e in errors)
            await interaction.response.send_message(
                translator.translate("template_has_errors", lang=lang, errors=error_list),
                ephemeral=True,
            )
            return

        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                translator.translate("server_only_command", lang=lang), ephemeral=True
            )
            return

        errors = check_role_hierarchy(interaction.user, parsed, lang=lang)
        if errors:
            error_list = "\n".join(f"• {e}" for e in errors)
            await interaction.response.send_message(
                translator.translate("cannot_assign_roles", lang=lang, errors=error_list),
                ephemeral=True,
            )
            return

        existing = await PanelTemplate.filter(
            guild_id=message.guild.id, template_id=parsed.template_id
        ).first()

        if existing is not None and existing.source_message_id != message.id:
            await interaction.response.send_message(
                translator.translate(
                    "template_id_in_use", lang=lang, template_id=parsed.template_id
                ),
                ephemeral=True,
            )
            return

        if existing is not None:
            existing.source_channel_id = message.channel.id
            existing.content = message.content
            existing.stateful = parsed.stateful
            await existing.save(
                update_fields=["source_channel_id", "content", "stateful", "updated_at"]
            )
        else:
            await PanelTemplate.create(
                guild_id=message.guild.id,
                template_id=parsed.template_id,
                source_channel_id=message.channel.id,
                source_message_id=message.id,
                content=message.content,
                stateful=parsed.stateful,
                created_by=interaction.user.id,
            )

        await interaction.response.send_message(
            translator.translate("template_defined", lang=lang, template_id=parsed.template_id),
            ephemeral=True,
        )

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:  # noqa: PLR0911
        record = await PanelTemplate.filter(source_message_id=payload.message_id).first()
        if record is None:
            return

        channel = self.bot.get_channel(payload.channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        try:
            message = await channel.fetch_message(payload.message_id)
        except (discord.NotFound, discord.HTTPException) as e:
            logger.warning(f"Could not fetch edited template message {payload.message_id}: {e}")
            return

        if not message.content:
            return

        lang = channel.guild.preferred_locale.value
        parsed = parse_template(message.content)

        if parsed.template_id is None:
            await record.delete()
            logger.info(
                f"Template {record.template_id!r} deleted because [template] tag was removed"
            )
            return

        if parsed.template_id != record.template_id:
            conflict = await PanelTemplate.filter(
                guild_id=record.guild_id, template_id=parsed.template_id
            ).first()
            if conflict is not None:
                try:
                    creator = await self.bot.fetch_user(record.created_by)
                    await creator.send(
                        translator.translate(
                            "template_rename_conflict_dm",
                            lang=lang,
                            old_id=record.template_id,
                            new_id=parsed.template_id,
                        )
                    )
                except Exception as e:
                    logger.warning(f"Could not notify template creator of ID conflict: {e}")
                return

        errors = validate(parsed, lang=lang)
        if errors:
            await _notify_template_creator(
                self.bot, record.created_by, payload.message_id, errors, lang=lang
            )
            return

        # Whoever edits the source message controls the template, so re-check their authority.
        errors = await check_message_author(message, parsed, lang=lang)
        if errors:
            await _notify_template_creator(
                self.bot, record.created_by, payload.message_id, errors, lang=lang
            )
            return

        record.template_id = parsed.template_id
        record.content = message.content
        record.stateful = parsed.stateful
        await record.save(update_fields=["template_id", "content", "stateful", "updated_at"])
        logger.info(f"Updated template {record.template_id!r} from message {payload.message_id}")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TemplatesCog(bot))
