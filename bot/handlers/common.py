from __future__ import annotations

import logging

from telegram import BotCommand, MenuButtonCommands, Update
from telegram.ext import Application, ContextTypes

from api_client import ApiClient, ApiError
from config import settings

logger = logging.getLogger(__name__)


async def post_init(application: Application) -> None:
    """Настраивает команды Telegram и проверяет доступность API."""
    await application.bot.set_my_commands(
        [
            BotCommand("start", "Познакомиться с агентом"),
            BotCommand("help", "❓ Возможности и примеры запросов"),
            BotCommand("new", "🧹 Начать новый диалог с агентом"),
        ]
    )

    await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())

    api: ApiClient = application.bot_data["api_client"]

    allowed_count = len(settings.telegram_allowed_user_ids)
    if allowed_count == 0:
        logger.warning(
            "Whitelist пуст: доступ к боту заблокирован для всех пользователей"
        )
    else:
        logger.info("Whitelist активен: %s пользователей", allowed_count)

    try:
        await api.health()
        logger.info("API доступно: %s", api.base_url)
    except ApiError as exc:
        logger.warning("API недоступно при старте бота: %s", exc)


async def post_shutdown(application: Application) -> None:
    """Закрывает HTTP-сессию API-клиента при остановке бота."""
    api: ApiClient = application.bot_data["api_client"]
    await api.aclose()


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Логирует необработанные ошибки обработчиков Telegram."""
    logger.error("Ошибка обработчика Telegram: %s", type(context.error).__name__)


async def log_incoming_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.callback_query is not None:
        logger.getChild("callback").info("Получено обновление Telegram")
        return
    logger.info("Получено обновление Telegram | update_id=%s", update.update_id)
