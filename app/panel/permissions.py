from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from app.core.translator import translator
from app.markup.nodes import ActionRowGroup, ButtonNode, SectionNode

if TYPE_CHECKING:
    from app.markup.nodes import ParsedTemplate


def _role_buttons(template: ParsedTemplate) -> list[ButtonNode]:
    buttons: list[ButtonNode] = []
    for node in template.nodes:
        if isinstance(node, ActionRowGroup):
            buttons.extend(node.buttons)
        elif isinstance(node, SectionNode) and isinstance(node.accessory, ButtonNode):
            buttons.append(node.accessory)
    return [b for b in buttons if not b.disabled and b.url is None and b.template_ref is None]


def check_role_hierarchy(
    member: discord.Member, template: ParsedTemplate, *, lang: str
) -> list[str]:
    """Return errors for every role in the template that `member` is not allowed to hand out."""
    if not member.guild_permissions.manage_roles:
        return [translator.translate("perm_missing_manage_roles", lang=lang, member=member.mention)]

    guild = member.guild
    if member.id == guild.owner_id:
        return []

    errors: list[str] = []
    for btn in _role_buttons(template):
        # Resolve roles the same way the buttons do when clicked.
        if btn.role_id is not None:
            role = guild.get_role(btn.role_id)
        else:
            role = discord.utils.get(guild.roles, name=btn.label)

        if role is not None and role >= member.top_role:
            errors.append(
                translator.translate(
                    "perm_role_not_below", lang=lang, role=role.name, member=member.mention
                )
            )
    return errors


async def check_message_author(
    message: discord.Message, template: ParsedTemplate, *, lang: str
) -> list[str]:
    """Check that the author of an edited source message may hand out every role in it."""
    assert message.guild is not None
    member = message.guild.get_member(message.author.id)
    if member is None:
        try:
            member = await message.guild.fetch_member(message.author.id)
        except discord.HTTPException:
            return [
                translator.translate(
                    "perm_author_not_member", lang=lang, author=message.author.mention
                )
            ]
    return check_role_hierarchy(member, template, lang=lang)
