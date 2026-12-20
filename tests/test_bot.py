"""Telegram and HTTP behaviour without polling or real credentials."""
import asyncio
from io import BytesIO
import logging
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from openpyxl import load_workbook
import pytest
from telegram import Update, User
from telegram.ext import ApplicationHandlerStop, ExtBot

os.environ["API_TOKEN"] = "synthetic"
os.environ["TELEGRAM_ALLOWED_USER_IDS"] = "42"
os.environ["TELEGRAM_BOT_TOKEN"] = "synthetic-bot"

from api_client import ApiClient, ApiError
from bot.application import build_application
from bot.handlers.agent_command import decision_callback, send_agent_command_result
from bot.handlers.ingest import build_ingest_preview_xlsx
from bot.handlers.session import cmd_new
from bot.keyboards import decision_keyboard
from bot.logging_setup import RedactingFormatter
from bot.main import main
from bot.runner import BotRunner
from bot.services.access import dialogue_id, enforce_whitelist


def event(chat=-1, user=42):
    return SimpleNamespace(
        message=AsyncMock(), effective_chat=SimpleNamespace(id=chat),
        effective_user=SimpleNamespace(id=user), callback_query=None,
    )


def context():
    api = AsyncMock()
    app = SimpleNamespace(bot_data={"api_client": api})
    return SimpleNamespace(application=app, user_data={}), api


def test_polling_requests_messages_and_buttons_in_both_entrypoints():
    with patch("bot.main.setup_logging"), patch("bot.main.build_application") as build:
        main()
        polling = build.return_value.run_polling
        polling.assert_called_once()
        assert set(polling.call_args.kwargs["allowed_updates"]) == {"message", "callback_query"}

    app = AsyncMock()
    with patch("bot.application.build_application", return_value=app):
        asyncio.run(BotRunner().start())
    polling = app.updater.start_polling
    polling.assert_awaited_once()
    assert set(polling.await_args.kwargs["allowed_updates"]) == {"message", "callback_query"}


def test_help_and_apply_via_dispatcher(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="bot.handlers.common")
    monkeypatch.setattr(ExtBot, "bot", User(7, "Bot", True, username="test_bot"))
    for method in ("initialize", "shutdown", "send_message", "answer_callback_query",
                   "edit_message_text", "edit_message_reply_markup"):
        monkeypatch.setattr(ExtBot, method, AsyncMock())

    async def run():
        app = build_application()
        api = app.bot_data["api_client"] = AsyncMock()
        api.decide.return_value = {"status": "applied", "total": 1}
        user = {"id": 42, "is_bot": False, "first_name": "Test"}
        message = {"message_id": 1, "date": 1, "chat": {"id": 42, "type": "private"}}

        async def click(number, button):
            query = {"id": str(number), "from": user, "chat_instance": "1",
                     "message": message, "data": button.callback_data}
            await app.process_update(Update.de_json({"update_id": number, "callback_query": query}, app.bot))

        async with app:
            await app.start()
            try:
                command = {**message, "from": user, "text": "/help",
                           "entities": [{"type": "bot_command", "offset": 0, "length": 5}]}
                await app.process_update(Update.de_json({"update_id": 1, "message": command}, app.bot))
                keyboard = app.bot.send_message.await_args.kwargs["reply_markup"]
                await click(2, keyboard.inline_keyboard[0][0])
                app.bot.edit_message_text.assert_awaited_once()
                api.decide.assert_not_called()
                await click(3, decision_keyboard("a" * 32).inline_keyboard[0][0])
            finally:
                await app.stop()
        assert app.bot.answer_callback_query.await_count == 2
        api.decide.assert_awaited_once_with("tg:42:42", "a" * 32, True)
        app.bot.edit_message_reply_markup.assert_awaited_once()

    asyncio.run(run())
    events = [r.getMessage() for r in caplog.records if r.name == "bot.handlers.common.callback"]
    assert events == ["Получено обновление Telegram"] * 2


@pytest.mark.parametrize("callback", [True, False])
def test_denial_stops_even_on_notification_failure(callback):
    update = event(user=43)
    if callback:
        update.callback_query = AsyncMock()
        update.callback_query.answer.side_effect = RuntimeError()
    else:
        update.message.reply_text.side_effect = RuntimeError()
    with pytest.raises(ApplicationHandlerStop):
        asyncio.run(enforce_whitelist(update, None))


def test_redaction_including_exception():
    record = logging.makeLogRecord({"msg":"https://example.org/bot%s/endpoint", "args":("synthetic-bot",)})
    try:
        raise ValueError("synthetic")
    except ValueError as exc:
        record.exc_info = (type(exc), exc, exc.__traceback__)
    assert "synthetic" not in RedactingFormatter().format(record)


def test_scope_and_new():
    update = event()
    assert len({dialogue_id(u) for u in (update, event(chat=42), event(user=43))}) == 3
    ctx, api = context()
    asyncio.run(cmd_new(update, ctx))
    api.reset_session.assert_awaited_once_with("tg:-1:42")


def sample(count=1):
    change = {"stal_code":"ST1", "before":None, "after":{
        "aliases":[f"A{i}" for i in range(10)], "models":["=1+2"],
    }}
    return {"result":{"changes":[change] * count, "preview_id":"a" * 32}}


@pytest.mark.parametrize("action,apply", [("yes",True),("no",False)])
def test_visible_diff_and_buttons(action, apply):
    update = event()
    ctx, api = context()
    api.decide.return_value = {"status":"applied" if apply else "canceled", "total":1}
    asyncio.run(send_agent_command_result(update.message, sample()))
    call = update.message.reply_text.await_args
    assert "A9" in call.args[0] and "Было:" in call.args[0] and "Станет:" in call.args[0]
    buttons = call.kwargs["reply_markup"].inline_keyboard[0]
    data = buttons[0 if apply else 1].callback_data
    assert data == f"change:{action}:" + "a"*32 and len(data.encode()) <= 64
    update.callback_query = AsyncMock(data=data)
    update.callback_query.message = update.message
    asyncio.run(decision_callback(update,ctx))
    api.decide.assert_awaited_once_with("tg:-1:42","a"*32,apply)


def test_file_is_complete_and_formula_is_text():
    data = build_ingest_preview_xlsx(sample(21)["result"]["changes"])
    workbook = load_workbook(BytesIO(data))
    assert workbook.sheetnames == ["Аналоги","Модели техники"]
    assert workbook.worksheets[0].max_row == 43
    assert workbook.worksheets[1]["D3"].data_type == "s"
    assert workbook.worksheets[1]["D3"].value == "=1+2"
    workbook.close()


def test_file_failure_does_not_offer_apply():
    msg = AsyncMock()
    with patch("bot.handlers.ingest.safe_reply_document", AsyncMock(return_value=None)):
        asyncio.run(send_agent_command_result(msg, sample(21)))
    assert "reply_markup" not in msg.reply_text.await_args.kwargs


@pytest.mark.parametrize("compatible",[False,True])
def test_http_contract(compatible):
    calls = []
    def handle(req):
        calls.append(req.url.path)
        if req.url.path == "/health":
            return httpx.Response(200, json={"command_contract":2} if compatible else {})
        if req.url.path == "/agent/command":
            assert b"user_id=tg%3A-1%3A42" in req.content
            return httpx.Response(200,json=sample())
        assert req.url.path == "/agent/decision"
        assert b'"apply":true' in req.content
        return httpx.Response(200,json={"status":"applied","total":1})

    async def run():
        client = ApiClient("https://test.invalid", "synthetic")
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        try:
            if compatible:
                result = await client.command("add", "tg:-1:42")
                await client.decide("tg:-1:42",result["result"]["preview_id"],True)
            else:
                with pytest.raises(ApiError):
                    await client.command("add", "tg:-1:42")
        finally:
            await client.aclose()
    asyncio.run(run())
    assert calls == (["/health","/agent/command","/agent/decision"] if compatible else ["/health"])


def test_long_preview_buttons_attached_to_the_same_document():
    msg = AsyncMock()
    asyncio.run(send_agent_command_result(msg, sample(21)))
    call = msg.reply_document.await_args
    assert call.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "change:yes:" + "a" * 32
    msg.reply_text.assert_not_called()
