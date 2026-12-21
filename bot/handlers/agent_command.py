from __future__ import annotations

import asyncio
import html
import logging
from contextlib import asynccontextmanager, suppress

from telegram import Message, Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from api_client import ApiError, Progress
from bot.handlers.ingest import show_preview
from bot.services.access import dialogue_id
from bot.services.context import get_api
from bot.services.errors import reply_api_error
from bot.services.telegram_markup import send_formatted_reply
from bot.services.telegram_retry import safe_reply_text

logger = logging.getLogger(__name__)


async def download_command_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> tuple[str, bytes] | None:
    """Скачивает документ или фото из сообщения для передачи в command API."""
    message = update.message
    if message is None:
        return None

    if message.document:
        filename = message.document.file_name or "uploaded.file"
        telegram_file = await context.bot.get_file(message.document.file_id)
        return filename, bytes(await telegram_file.download_as_bytearray())

    if message.photo:
        photo = message.photo[-1]
        telegram_file = await context.bot.get_file(photo.file_id)
        return "telegram-photo.jpg", bytes(await telegram_file.download_as_bytearray())

    return None


def progress_sender(message: Message) -> Progress:
    async def send(text: str) -> None:
        try:
            await safe_reply_text(message, f"<i>{html.escape(text)}</i>", parse_mode="HTML")
        except Exception:
            logger.warning("Не удалось отправить уведомление об этапе")

    return send


@asynccontextmanager
async def typing(message: Message):
    async def repeat() -> None:
        while True:
            try:
                await message.get_bot().send_chat_action(chat_id=message.chat_id, action="typing")
            except Exception:
                logger.debug("Индикатор набора недоступен")
            await asyncio.sleep(4)

    task = asyncio.create_task(repeat())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


async def send_agent_command_result(message: Message, result: dict) -> None:
    payload = result.get("result") or {}
    text = result.get("message") or ""
    for pos in range(0, len(text), 2000):
        await send_formatted_reply(message, text[pos:pos + 2000])
    if payload.get("preview_id") and payload.get("changes"):
        await show_preview(message, payload)


async def decision_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    try:
        await query.answer()
    except BadRequest:
        # A long preceding operation can outlive Telegram's callback notification.
        logger.info("Не удалось подтвердить получение нажатия")
    _, action, preview_id = query.data.split(":")
    try:
        async with typing(query.message):
            result = await get_api(context).decide(
                dialogue_id(update), preview_id, action == "yes", on_progress=progress_sender(query.message),
            )
    except ApiError as exc:
        await reply_api_error(query.message, exc)
        return
    if result["status"] == "applied":
        text = f"Изменения применены. Связок: {result['total']}."
    else:
        text = "Изменения отменены."
    await safe_reply_text(query.message, text)
    await query.edit_message_reply_markup(reply_markup=None)


async def menu_agent_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None or update.effective_user is None:
        return
    text = (message.text or message.caption or "").strip()
    if message.text and text.startswith("/"):
        token, *arguments = text.split(maxsplit=1)
        command = token.split("@")[0].lower()
        if command in {"/start", "/help"}:
            text = " ".join([command, *arguments])
            if command == "/start":
                context.user_data.clear()
    progress = progress_sender(message)
    try:
        async with typing(message):
            if message.document or message.photo:
                await progress("📥 Загружаю файл из Telegram…")
            attached = await download_command_file(update, context)
            filename, content = attached or (None, None)
            result = await get_api(context).command(
                text, user_id=dialogue_id(update), filename=filename, file_bytes=content,
                on_progress=progress,
            )
        await send_agent_command_result(message, result)
    except ApiError as exc:
        await reply_api_error(message, exc)
    except Exception as exc:
        logger.error("Ошибка обработки сообщения: %s", type(exc).__name__)
        await safe_reply_text(message, "Не удалось обработать запрос или отправить результат. Попробуйте позже.")
