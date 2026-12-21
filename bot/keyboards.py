from telegram import InlineKeyboardButton, InlineKeyboardMarkup


def decision_keyboard(preview_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Применить", callback_data=f"change:yes:{preview_id}"),
        InlineKeyboardButton("Отменить", callback_data=f"change:no:{preview_id}"),
    ]])
