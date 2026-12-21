from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from weakref import WeakValueDictionary

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from api_client import ApiClient
from bot.handlers.agent_command import decision_callback, menu_agent_command
from bot.handlers.common import error_handler, log_incoming_update, post_init, post_shutdown
from bot.handlers.session import cmd_new
from bot.services.access import dialogue_id, enforce_whitelist
from config import settings

# Запрашиваем оба типа обновлений независимо от предыдущего запуска.
POLLING_UPDATES = (Update.MESSAGE, Update.CALLBACK_QUERY)
Handler = Callable[[Update, ContextTypes.DEFAULT_TYPE], Awaitable[None]]


def build_application() -> Application:
    application = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .connect_timeout(settings.telegram_connect_timeout_seconds)
        .read_timeout(settings.telegram_read_timeout_seconds)
        .write_timeout(settings.telegram_write_timeout_seconds)
        .pool_timeout(settings.telegram_pool_timeout_seconds)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    application.bot_data["api_client"] = ApiClient(
        base_url=settings.api_base_url,
        api_token=settings.api_token,
        timeout_seconds=settings.request_timeout_seconds,
        long_timeout_seconds=settings.long_request_timeout_seconds,
    )

    # Enqueue before downloading anything. Other users and chats stay independent.
    locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def queued(handler: Handler) -> Handler:
        async def schedule(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            lock = locks.setdefault(dialogue_id(update), asyncio.Lock())

            async def run() -> None:
                async with lock:
                    await handler(update, context)

            context.application.create_task(run(), update=update)

        return schedule

    application.add_handler(TypeHandler(Update, enforce_whitelist), group=-2)
    application.add_handler(CallbackQueryHandler(log_incoming_update), group=-1)
    application.add_handler(MessageHandler(filters.ALL, log_incoming_update), group=-1)
    application.add_handler(CallbackQueryHandler(
        queued(decision_callback), pattern=r"^change:(yes|no):[0-9a-f]{32}$",
    ))
    application.add_handler(CommandHandler(["start", "help"], queued(menu_agent_command)))
    application.add_handler(CommandHandler("new", queued(cmd_new)))
    application.add_handler(MessageHandler(
        (filters.TEXT | filters.Document.ALL | filters.PHOTO) & ~filters.COMMAND,
        queued(menu_agent_command),
    ))
    application.add_error_handler(error_handler)
    return application
