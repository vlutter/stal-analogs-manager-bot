"""Полный состав изменений перед подтверждением."""
from __future__ import annotations

import asyncio
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from bot.keyboards import decision_keyboard
from bot.services.telegram_retry import safe_reply_document, safe_reply_text


def _rows(changes: list[dict], field: str):
    for change in changes:
        for key, label in (("before", "Было"), ("after", "Станет")):
            state = change[key]
            values = state[field] if state is not None else []
            yield [change["stal_code"], label, "нет записи" if state is None else "есть", *values]


def build_ingest_preview_xlsx(changes: list[dict]) -> bytes:
    book = Workbook(write_only=True)
    for field, title in (("aliases", "Аналоги"), ("models", "Модели техники")):
        sheet = book.create_sheet(title)
        width = max(len(row) for row in _rows(changes, field))
        if width > 16384:
            raise ValueError("Слишком много столбцов для XLSX")
        sheet.append(["STAL", "Состояние", "Запись", *[f"Значение {i}" for i in range(1, width - 2)]])
        for row in _rows(changes, field):
            cells = []
            for value in row:
                if len(value) > 32767:
                    raise ValueError("Слишком длинное значение для XLSX")
                cell = WriteOnlyCell(sheet, value=value)
                cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def _describe(state: dict | None) -> str:
    if state is None:
        return "запись отсутствует"
    aliases = ", ".join(state["aliases"]) or "—"
    models = ", ".join(state["models"]) or "—"
    return f"аналоги [{aliases}], модели [{models}]"


async def show_preview(message, result: dict) -> None:
    changes = result["changes"]
    source = result.get("source_filename")
    title = f"Изменится связок: {len(changes)}"
    if source and source != "agent-command":
        title += f"\nФайл: {source}"
    question = "Применить эти изменения?"
    lines = [title]
    for change in changes[:20]:
        lines.append(
            f"{change['stal_code']}\nБыло: {_describe(change['before'])}"
            f"\nСтанет: {_describe(change['after'])}"
        )
    text = "\n\n".join([*lines, question])
    keyboard = decision_keyboard(result["preview_id"])
    if len(changes) > 20 or len(text) > 2000:
        data = await asyncio.to_thread(build_ingest_preview_xlsx, changes)
        sent = await safe_reply_document(
            message, document=BytesIO(data), filename="changes.xlsx",
            caption=f"{title[:300]}\nПроверьте «Было» и «Станет» на обоих листах. {question}",
            reply_markup=keyboard,
        )
        if sent is None:
            await safe_reply_text(message, "Не удалось отправить список. Запросите предпросмотр заново.")
        return
    await safe_reply_text(message, text, reply_markup=keyboard)
