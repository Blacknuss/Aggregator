"""Фабрики реальных объектов `aiogram.types` и тестовые двойники."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aiogram.types import (
    Animation,
    Chat,
    ChatMemberLeft,
    ChatMemberMember,
    ChatMemberUpdated,
    Document,
    Message,
    MessageReactionCountUpdated,
    MessageReactionUpdated,
    PhotoSize,
    ReactionCount,
    ReactionTypeCustomEmoji,
    ReactionTypeEmoji,
    ReactionTypePaid,
    User,
)

from collector.media import DownloadResult
from db.dto import AttachmentRecord, DownloadStatus


def make_user(
    user_id: int = 1001,
    *,
    is_bot: bool = False,
    first_name: str = "Иван",
    last_name: str | None = "Петров",
    username: str | None = "ivan_petrov",
    language_code: str | None = "ru",
) -> User:
    return User(
        id=user_id,
        is_bot=is_bot,
        first_name=first_name,
        last_name=last_name,
        username=username,
        language_code=language_code,
    )


def make_chat(
    chat_id: int = -1001234567890,
    *,
    chat_type: str = "supergroup",
    title: str | None = "Корпоративный чат",
    username: str | None = None,
) -> Chat:
    return Chat(
        id=chat_id,
        type=chat_type,
        title=title,
        username=username,
    )


def make_photo_sizes() -> list[PhotoSize]:
    return [
        PhotoSize(
            file_id="small_id",
            file_unique_id="small_uniq",
            width=320,
            height=240,
            file_size=12_000,
        ),
        PhotoSize(
            file_id="large_id",
            file_unique_id="large_uniq",
            width=1280,
            height=960,
            file_size=120_000,
        ),
    ]


def make_document(
    *,
    file_id: str = "doc_file_id",
    file_unique_id: str = "doc_unique_id",
    file_name: str | None = "report.pdf",
    mime_type: str | None = "application/pdf",
    file_size: int | None = 4096,
) -> Document:
    return Document(
        file_id=file_id,
        file_unique_id=file_unique_id,
        file_name=file_name,
        mime_type=mime_type,
        file_size=file_size,
    )


def make_animation(
    *,
    file_id: str = "anim_file_id",
    file_unique_id: str = "anim_unique_id",
    file_name: str | None = "funny.mp4",
    mime_type: str | None = "video/mp4",
    file_size: int | None = 8192,
) -> Animation:
    return Animation(
        file_id=file_id,
        file_unique_id=file_unique_id,
        width=480,
        height=360,
        duration=4,
        file_name=file_name,
        mime_type=mime_type,
        file_size=file_size,
    )


def make_message(
    *,
    message_id: int = 10,
    chat: Chat | None = None,
    from_user: User | None = None,
    include_default_user: bool = True,
    date: datetime | None = None,
    text: str | None = None,
    caption: str | None = None,
    **kwargs: Any,
) -> Message:
    resolved_chat = chat or make_chat()
    resolved_user = from_user if from_user is not None else (
        make_user() if include_default_user else None
    )
    resolved_date = date or datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    return Message(
        message_id=message_id,
        date=resolved_date,
        chat=resolved_chat,
        from_user=resolved_user,
        text=text,
        caption=caption,
        **kwargs,
    )


def make_reaction_update(
    *,
    chat: Chat | None = None,
    message_id: int = 10,
    user: User | None = None,
    actor_chat: Chat | None = None,
    date: datetime | None = None,
    new_reaction: list[Any] | None = None,
    old_reaction: list[Any] | None = None,
) -> MessageReactionUpdated:
    return MessageReactionUpdated(
        chat=chat or make_chat(),
        message_id=message_id,
        user=user,
        actor_chat=actor_chat,
        date=date or datetime(2026, 12, 19, 10, 5, tzinfo=timezone.utc),
        old_reaction=old_reaction or [],
        new_reaction=new_reaction if new_reaction is not None else [ReactionTypeEmoji(emoji="👍")],
    )


def make_reaction_count_update(
    *,
    chat: Chat | None = None,
    message_id: int = 10,
    date: datetime | None = None,
    reactions: list[ReactionCount] | None = None,
) -> MessageReactionCountUpdated:
    default_reactions = [
        ReactionCount(type=ReactionTypeEmoji(emoji="🔥"), total_count=5),
        ReactionCount(type=ReactionTypeCustomEmoji(custom_emoji_id="999888"), total_count=2),
        ReactionCount(type=ReactionTypePaid(), total_count=1),
    ]
    return MessageReactionCountUpdated(
        chat=chat or make_chat(chat_id=-100555, chat_type="channel", title="Новости"),
        message_id=message_id,
        date=date or datetime(2026, 12, 19, 10, 10, tzinfo=timezone.utc),
        reactions=reactions if reactions is not None else default_reactions,
    )


def make_chat_member_updated(
    *,
    chat: Chat | None = None,
    bot_user: User | None = None,
    new_status: str = "left",
    date: datetime | None = None,
) -> ChatMemberUpdated:
    target_bot = bot_user or make_user(user_id=9999, is_bot=True, first_name="CollectorBot", username="collector_bot")
    actor = make_user(user_id=1001)
    old_member = ChatMemberMember(user=target_bot)
    new_member = (
        ChatMemberLeft(user=target_bot)
        if new_status == "left"
        else ChatMemberMember(user=target_bot)
    )
    return ChatMemberUpdated(
        chat=chat or make_chat(),
        from_user=actor,
        date=date or datetime(2026, 12, 19, 11, 0, tzinfo=timezone.utc),
        old_chat_member=old_member,
        new_chat_member=new_member,
    )


class FakeBot:
    """Минимальный двойник `aiogram.Bot` для тестирования скачивания файлов."""

    def __init__(self, payload: bytes = b"sample-file-bytes") -> None:
        self.payload = payload
        self.download_calls: list[tuple[str, Path]] = []

    async def download(self, file_id: str, destination: Path) -> None:
        self.download_calls.append((file_id, destination))
        destination.write_bytes(self.payload)


class FakeDownloader:
    """Тестовый двойник `MediaDownloader`, возвращающий успешную загрузку."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, int, str]] = []

    async def download(
        self,
        attachment: AttachmentRecord,
        chat_id: int,
        message_id: int,
    ) -> DownloadResult:
        self.calls.append((chat_id, message_id, attachment.file_unique_id))
        return DownloadResult(
            status=DownloadStatus.DOWNLOADED,
            local_path=f"{chat_id}/{message_id}_{attachment.file_type}_{attachment.file_unique_id}.bin",
        )
