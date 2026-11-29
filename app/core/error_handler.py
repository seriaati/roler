from typing import TYPE_CHECKING

from loguru import logger

from app.core.embeds import ErrorEmbed
from app.core.translator import translator

if TYPE_CHECKING:
    from app.types import Interaction


async def handle_error(i: Interaction, error: Exception) -> None:
    original = getattr(error, "original", None)
    e = original or error
    logger.exception("Error occurred", exc_info=e)
    lang = i.locale.value
    embed = ErrorEmbed(
        title=translator.translate("error_title", lang=lang),
        description=translator.translate("error_desc", lang=lang),
    )

    if i.response.is_done():
        await i.followup.send(embed=embed, ephemeral=True)
    else:
        await i.response.send_message(embed=embed, ephemeral=True)
