"""Транспортные структуры данных (DTO) для обмена между модулями и БД."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, overload


class DownloadStatus:
    """Возможные статусы загрузки файла вложения на локальный диск."""

    PENDING = "pending"
    DOWNLOADED = "downloaded"
    TOO_LARGE = "too_large"
    FAILED = "failed"
    DISABLED = "disabled"


@overload
def ensure_utc(dt: None) -> None: ...


@overload
def ensure_utc(dt: datetime) -> datetime: ...


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Приводит `datetime` к часовому поясу UTC.

    Наивные даты (например, возвращаемые SQLite в офлайн-тестах) трактуются как UTC.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class ChatData:
    """Данные чата Telegram для сохранения/обновления в БД."""

    id: int
    type: str
    title: str | None = None
    username: str | None = None


@dataclass(frozen=True)
class UserData:
    """Данные пользователя Telegram для сохранения/обновления в БД."""

    id: int
    is_bot: bool
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    language_code: str | None = None


@dataclass(frozen=True)
class AttachmentData:
    """Метаданные вложения сообщения, извлечённые из события Telegram."""

    file_type: str
    file_id: str
    file_unique_id: str
    file_name: str | None = None
    mime_type: str | None = None
    file_size: int | None = None
    width: int | None = None
    height: int | None = None
    duration: int | None = None


@dataclass
class MessageData:
    """Нормализованное сообщение Telegram для записи в БД."""

    chat_id: int
    message_id: int
    date: datetime
    content_type: str
    user_id: int | None = None
    sender_chat_id: int | None = None
    thread_id: int | None = None
    text: str | None = None
    edit_date: datetime | None = None
    reply_to_message_id: int | None = None
    media_group_id: str | None = None
    is_edited: bool = False
    attachments: list[AttachmentData] = field(default_factory=list)
    raw: dict[str, Any] | None = None


@dataclass(frozen=True)
class ReactionItem:
    """Отдельная реакция (emoji, custom_emoji или paid) и её счётчик."""

    reaction_type: str
    value: str
    count: int = 1


@dataclass
class ReactionUpdateData:
    """Событие изменения неанонимных реакций пользователя/канала на сообщение."""

    chat_id: int
    message_id: int
    date: datetime
    user_id: int | None
    actor_chat_id: int | None
    reactions: list[ReactionItem]


@dataclass
class ReactionCountData:
    """Событие обновления агрегированных счётчиков анонимных реакций."""

    chat_id: int
    message_id: int
    date: datetime
    reactions: list[ReactionItem]


@dataclass(frozen=True)
class AttachmentRecord:
    """Сохранённая в БД запись о вложении."""

    id: int
    file_type: str
    file_id: str
    file_unique_id: str
    file_name: str | None
    mime_type: str | None
    file_size: int | None
    download_status: str
    local_path: str | None
    is_current: bool = True


@dataclass(frozen=True)
class ChatSummary:
    """Сводка по чату для вывода администратору."""

    id: int
    type: str
    title: str | None
    username: str | None
    is_active: bool
    messages_count: int


@dataclass(frozen=True)
class ExportedReaction:
    """Реакция, прикрепляемая к выгруженному сообщению."""

    reaction_type: str
    value: str
    count: int
    user_id: int | None
    actor_chat_id: int | None
    is_anonymous: bool


@dataclass
class ExportedMessage:
    """Сообщение с данными автора, вложениями и реакциями для выгрузки за период."""

    chat_id: int
    chat_title: str | None
    message_id: int
    date: datetime
    edit_date: datetime | None
    user_id: int | None
    username: str | None
    user_full_name: str | None
    sender_chat_id: int | None
    content_type: str
    text: str | None
    reply_to_message_id: int | None
    attachments: list[AttachmentRecord]
    reactions: list[ExportedReaction]


@dataclass(frozen=True)
class AdminInteractionRecord:
    """Запись журнала взаимодействий администраторов и отказов в доступе."""

    id: int
    admin_user_id: int | None
    admin_username: str | None
    action: str
    status: str
    command: str | None
    params: dict[str, Any] | None
    messages_count: int | None
    details: str | None
    created_at: datetime
