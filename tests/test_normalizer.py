"""Тесты нормализации событий Telegram Bot API (`collector/normalizer.py`)."""

from __future__ import annotations

from datetime import datetime, timezone

from aiogram.types import (
    ReactionTypeCustomEmoji,
    ReactionTypeEmoji,
    ReactionTypePaid,
)

from collector.normalizer import (
    normalize_message,
    normalize_reaction_count_update,
    normalize_reaction_update,
)
from tests.helpers import (
    make_animation,
    make_chat,
    make_document,
    make_message,
    make_photo_sizes,
    make_reaction_count_update,
    make_reaction_update,
    make_user,
)


def test_normalize_text_message() -> None:
    msg = make_message(message_id=101, text="Добрый день, коллеги!")
    data = normalize_message(msg)

    assert data.message_id == 101
    assert data.content_type == "text"
    assert "ContentType" not in data.content_type
    assert data.text == "Добрый день, коллеги!"
    assert data.user_id == 1001
    assert data.is_edited is False
    assert data.attachments == []
    assert isinstance(data.raw, dict)
    assert data.raw["message_id"] == 101


def test_normalize_photo_with_caption_selects_largest() -> None:
    msg = make_message(
        message_id=102,
        photo=make_photo_sizes(),
        caption="Скриншот стенда",
    )
    data = normalize_message(msg)

    assert data.content_type == "photo"
    assert data.text == "Скриншот стенда"
    assert len(data.attachments) == 1
    att = data.attachments[0]
    assert att.file_type == "photo"
    assert att.file_id == "large_id"
    assert att.file_unique_id == "large_uniq"
    assert att.width == 1280
    assert att.height == 960


def test_normalize_document_message() -> None:
    msg = make_message(
        message_id=103,
        document=make_document(file_name="tz.docx", mime_type="application/vnd.openxmlformats", file_size=2048),
        caption="Техническое задание",
    )
    data = normalize_message(msg)

    assert data.content_type == "document"
    assert data.text == "Техническое задание"
    assert len(data.attachments) == 1
    att = data.attachments[0]
    assert att.file_type == "document"
    assert att.file_name == "tz.docx"
    assert att.file_size == 2048


def test_normalize_animation_does_not_duplicate_document() -> None:
    anim = make_animation()
    dup_doc = make_document(
        file_id=anim.file_id,
        file_unique_id=anim.file_unique_id,
        file_name=anim.file_name,
        mime_type=anim.mime_type,
        file_size=anim.file_size,
    )
    msg = make_message(message_id=104, animation=anim, document=dup_doc)
    data = normalize_message(msg)

    assert len(data.attachments) == 1
    assert data.attachments[0].file_type == "animation"


def test_normalize_channel_post_without_from_user() -> None:
    channel = make_chat(chat_id=-100999, chat_type="channel", title="Объявления")
    msg = make_message(
        message_id=105,
        chat=channel,
        include_default_user=False,
        sender_chat=channel,
        text="Релиз запланирован на 18:00",
    )
    data = normalize_message(msg)

    assert data.user_id is None
    assert data.sender_chat_id == -100999
    assert data.text == "Релиз запланирован на 18:00"


def test_normalize_edited_message() -> None:
    edit_ts = int(datetime(2026, 12, 19, 10, 15, tzinfo=timezone.utc).timestamp())
    msg = make_message(message_id=106, text="Исправленный текст", edit_date=edit_ts)
    data = normalize_message(msg)

    assert data.is_edited is True
    assert data.edit_date == datetime(2026, 12, 19, 10, 15, tzinfo=timezone.utc)


def test_normalize_reaction_update_all_types_and_removal() -> None:
    user = make_user(user_id=5001)
    event = make_reaction_update(
        user=user,
        new_reaction=[
            ReactionTypeEmoji(emoji="👍"),
            ReactionTypeCustomEmoji(custom_emoji_id="777111"),
            ReactionTypePaid(),
        ],
    )
    data = normalize_reaction_update(event)

    assert data.user_id == 5001
    assert [(r.reaction_type, r.value, r.count) for r in data.reactions] == [
        ("emoji", "👍", 1),
        ("custom_emoji", "777111", 1),
        ("paid", "paid", 1),
    ]

    removed_event = make_reaction_update(user=user, new_reaction=[])
    removed_data = normalize_reaction_update(removed_event)
    assert removed_data.reactions == []


def test_normalize_reaction_count_update() -> None:
    event = make_reaction_count_update(message_id=55)
    data = normalize_reaction_count_update(event)

    assert data.message_id == 55
    assert [(r.reaction_type, r.value, r.count) for r in data.reactions] == [
        ("emoji", "🔥", 5),
        ("custom_emoji", "999888", 2),
        ("paid", "paid", 1),
    ]
