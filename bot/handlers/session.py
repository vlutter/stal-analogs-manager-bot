from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

from api_client import ApiError
from bot.services.context import get_api
from bot.services.access import dialogue_id
from bot.services.errors import reply_api_error

logger = logging.getLogger(__name__)


async def cmd_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Сбрасывает контекст диалога с агентом на сервере и подтверждает пользователю."""
    message = update.message
    if message is None:
        return

    user = update.effective_user
    if user is None:
        await message.reply_text(
            "Не удалось определить пользователя. Попробуйте перезапустить бота командой /start.",
        )
        return

    api = get_api(context)
    try:
        await api.reset_session(dialogue_id(update))
    except ApiError as exc:
        await reply_api_error(message, exc)
        return
    except Exception:
        logger.exception("Unexpected error while resetting agent session")
        await message.reply_text(
            "Не удалось сбросить контекст. Попробуйте позже.",
        )
        return

    context.user_data.clear()
    await message.reply_text("Начат новый диалог. Прошлый контекст очищен.")
