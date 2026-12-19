"""Чистые функции нормализации объектов `aiogram` в DTO слоя БД.

Модуль не обращается к базе данных и не выполняет сетевых запросов,
что позволяет тестировать преобразование событий полностью офлайн.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from aiogram.types import (
    Chat as TgChat,
    Message as TgMessage,
    MessageReactionCountUpdated,
    MessageReactionUpdated,
    User as TgUser,
)

from db.dto import (
    AttachmentData,
    ChatData,
    MessageData,
    ReactionCountData,
    ReactionItem,
    ReactionUpdateData,
    UserData,
    ensure_utc,
)


def to_utc(value: datetime | int | float | None) -> datetime | None:
    """Преобразует `datetime` или Unix-метку времени из Telegram в UTC `datetime`."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    return ensure_utc(value)


def content_type_of(message: TgMessage) -> str:
    """Возвращает строковый тип контента сообщения (`'text'`, `'photo'` и т.д.).

    Важно: в Python 3.13 `str(Enum)` для `(str, Enum)` может возвращать имя вида
    `'ContentType.TEXT'`, поэтому всегда извлекается `.value`.
    """
    content_type = message.content_type
    return str(getattr(content_type, "value", content_type))


def normalize_chat(chat: TgChat) -> ChatData:
    """Преобразует объект `aiogram.types.Chat` в `ChatData`."""
    chat_type = getattr(chat.type, "value", chat.type)
    return ChatData(
        id=chat.id,
        type=str(chat_type),
        title=chat.title,
        username=chat.username,
    )


def normalize_user(user: TgUser) -> UserData:
    """Преобразует объект `aiogram.types.User` в `UserData`."""
    return UserData(
        id=user.id,
        is_bot=bool(user.is_bot),
        first_name=user.first_name,
        last_name=user.last_name,
        username=user.username,
        language_code=user.language_code,
    )


def extract_attachments(message: TgMessage) -> list[AttachmentData]:
    """Извлекает список вложений из сообщения Telegram.

    Особенности Telegram Bot API:
    - для `photo` приходит массив размеров (`PhotoSize`), берётся последний
      элемент с наибольшим разрешением;
    - для `animation` (GIF/MP4 без звука) Telegram для обратной совместимости
      дублирует файл в поле `document`, поэтому при наличии `animation`
      поле `document` пропускается.
    """
    attachments: list[AttachmentData] = []

    if message.photo:
        largest_photo = message.photo[-1]
        attachments.append(
            AttachmentData(
                file_type="photo",
                file_id=largest_photo.file_id,
                file_unique_id=largest_photo.file_unique_id,
                mime_type="image/jpeg",
                file_size=largest_photo.file_size,
                width=largest_photo.width,
                height=largest_photo.height,
            )
        )

    if message.animation is not None:
        anim = message.animation
        attachments.append(
            AttachmentData(
                file_type="animation",
                file_id=anim.file_id,
                file_unique_id=anim.file_unique_id,
                file_name=anim.file_name,
                mime_type=anim.mime_type,
                file_size=anim.file_size,
                width=anim.width,
                height=anim.height,
                duration=anim.duration,
            )
        )
    elif message.document is not None:
        doc = message.document
        attachments.append(
            AttachmentData(
                file_type="document",
                file_id=doc.file_id,
                file_unique_id=doc.file_unique_id,
                file_name=doc.file_name,
                mime_type=doc.mime_type,
                file_size=doc.file_size,
            )
        )

    if message.video is not None:
        video = message.video
        attachments.append(
            AttachmentData(
                file_type="video",
                file_id=video.file_id,
                file_unique_id=video.file_unique_id,
                file_name=video.file_name,
                mime_type=video.mime_type,
                file_size=video.file_size,
                width=video.width,
                height=video.height,
                duration=video.duration,
            )
        )

    if message.audio is not None:
        audio = message.audio
        attachments.append(
            AttachmentData(
                file_type="audio",
                file_id=audio.file_id,
                file_unique_id=audio.file_unique_id,
                file_name=audio.file_name,
                mime_type=audio.mime_type,
                file_size=audio.file_size,
                duration=audio.duration,
            )
        )

    if message.voice is not None:
        voice = message.voice
        attachments.append(
            AttachmentData(
                file_type="voice",
                file_id=voice.file_id,
                file_unique_id=voice.file_unique_id,
                mime_type=voice.mime_type,
                file_size=voice.file_size,
                duration=voice.duration,
            )
        )

    if message.video_note is not None:
        video_note = message.video_note
        attachments.append(
            AttachmentData(
                file_type="video_note",
                file_id=video_note.file_id,
                file_unique_id=video_note.file_unique_id,
                file_size=video_note.file_size,
                width=video_note.length,
                height=video_note.length,
                duration=video_note.duration,
            )
        )

    if message.sticker is not None:
        sticker = message.sticker
        attachments.append(
            AttachmentData(
                file_type="sticker",
                file_id=sticker.file_id,
                file_unique_id=sticker.file_unique_id,
                file_size=sticker.file_size,
                width=sticker.width,
                height=sticker.height,
            )
        )

    return attachments


def normalize_message(message: TgMessage) -> MessageData:
    """Преобразует `aiogram.types.Message` в `MessageData` для сохранения в БД."""
    msg_date = to_utc(message.date)
    if msg_date is None:
        msg_date = datetime.now(tz=timezone.utc)

    edit_date = to_utc(message.edit_date)
    text = message.text if message.text is not None else message.caption
    user_id = message.from_user.id if message.from_user is not None else None
    sender_chat_id = (
        message.sender_chat.id if message.sender_chat is not None else None
    )
    reply_to_message_id = (
        message.reply_to_message.message_id
        if message.reply_to_message is not None
        else None
    )

    raw_payload = message.model_dump(mode="json", exclude_none=True)

    return MessageData(
        chat_id=message.chat.id,
        message_id=message.message_id,
        date=msg_date,
        content_type=content_type_of(message),
        user_id=user_id,
        sender_chat_id=sender_chat_id,
        thread_id=message.message_thread_id,
        text=text,
        edit_date=edit_date,
        reply_to_message_id=reply_to_message_id,
        media_group_id=message.media_group_id,
        is_edited=edit_date is not None,
        attachments=extract_attachments(message),
        raw=raw_payload,
    )


def reaction_to_item(reaction_type: Any, count: int = 1) -> ReactionItem:
    """Преобразует объект `ReactionType*` из Bot API в `ReactionItem`."""
    raw_type = getattr(reaction_type, "type", "unknown")
    r_type = str(getattr(raw_type, "value", raw_type))

    if r_type == "emoji":
        value = str(getattr(reaction_type, "emoji", ""))
    elif r_type == "custom_emoji":
        value = str(getattr(reaction_type, "custom_emoji_id", ""))
    elif r_type == "paid":
        value = "paid"
    else:
        value = r_type

    return ReactionItem(reaction_type=r_type, value=value, count=count)


def normalize_reaction_update(event: MessageReactionUpdated) -> ReactionUpdateData:
    """Преобразует событие `message_reaction` (неанонимные реакции) в DTO."""
    event_date = to_utc(event.date)
    if event_date is None:
        event_date = datetime.now(tz=timezone.utc)

    items = [reaction_to_item(item) for item in event.new_reaction]
    return ReactionUpdateData(
        chat_id=event.chat.id,
        message_id=event.message_id,
        date=event_date,
        user_id=event.user.id if event.user is not None else None,
        actor_chat_id=event.actor_chat.id if event.actor_chat is not None else None,
        reactions=items,
    )


def normalize_reaction_count_update(
    event: MessageReactionCountUpdated,
) -> ReactionCountData:
    """Преобразует событие `message_reaction_count` (анонимные реакции) в DTO."""
    event_date = to_utc(event.date)
    if event_date is None:
        event_date = datetime.now(tz=timezone.utc)

    items = [
        reaction_to_item(entry.type, count=entry.total_count)
        for entry in event.reactions
    ]
    return ReactionCountData(
        chat_id=event.chat.id,
        message_id=event.message_id,
        date=event_date,
        reactions=items,
    )
