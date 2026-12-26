"""Inline-клавиатуры для интерактивного сценария выгрузки переписок."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from db.dto import ChatSummary

_MAX_CHAT_BUTTONS = 30


def chats_keyboard(chats: list[ChatSummary]) -> InlineKeyboardMarkup:
    """Клавиатура выбора чата для выгрузки (до 30 чатов + «Все чаты» и «Отмена»)."""
    rows: list[list[InlineKeyboardButton]] = []

    for chat in chats[:_MAX_CHAT_BUTTONS]:
        marker = "🟢" if chat.is_active else "⚪"
        raw_title = chat.title or chat.username or str(chat.id)
        short_title = raw_title if len(raw_title) <= 32 else f"{raw_title[:29]}..."
        button_text = f"{marker} {short_title} ({chat.messages_count})"
        rows.append(
            [
                InlineKeyboardButton(
                    text=button_text,
                    callback_data=f"exp_chat:{chat.id}",
                )
            ]
        )

    rows.append(
        [InlineKeyboardButton(text="Все чаты", callback_data="exp_chat:all")]
    )
    rows.append(
        [InlineKeyboardButton(text="Отмена", callback_data="exp_cancel")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def period_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура быстрого выбора периода выгрузки."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Сегодня", callback_data="exp_period:0")],
            [InlineKeyboardButton(text="Последние 7 дней", callback_data="exp_period:7")],
            [InlineKeyboardButton(text="Последние 30 дней", callback_data="exp_period:30")],
            [InlineKeyboardButton(text="Отмена", callback_data="exp_cancel")],
        ]
    )


def format_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора формата файла выгрузки."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="JSON", callback_data="exp_fmt:json"),
                InlineKeyboardButton(text="CSV (Excel)", callback_data="exp_fmt:csv"),
            ],
            [
                InlineKeyboardButton(text="ZIP (+ медиа)", callback_data="exp_fmt:zip"),
            ],
            [InlineKeyboardButton(text="Отмена", callback_data="exp_cancel")],
        ]
    )
