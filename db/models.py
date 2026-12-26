"""ORM-модели базы данных на базе SQLAlchemy 2.x.

Таблицы проекта:
- `chats` — подключённые корпоративные чаты и каналы;
- `users` — пользователи Telegram, писавшие сообщения или ставившие реакции;
- `messages` — сохранённые сообщения (текст, подписи к медиа, метаданные);
- `attachments` — вложения (фото, документы, видео, голосовые и др.);
- `reactions` — реакции пользователей и агрегаты анонимных реакций;
- `admin_interactions` — журнал аудита действий администраторов и отказов доступа.

Внимание для async SQLAlchemy:
    В асинхронных сессиях ленивая подгрузка связей (lazy loading) вызывает ошибку
    `MissingGreenlet`. Всегда загружайте связи явно через `selectinload()` или
    `joinedload()` в запросах репозитория.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from db.dto import DownloadStatus

# Суррогатные PK: в PostgreSQL — BIGINT, в SQLite — INTEGER (иначе не работает автоинкремент).
BigIntPK = BigInteger().with_variant(Integer, "sqlite")

# JSON-поля: в PostgreSQL хранятся в JSONB, в SQLite — в обычном JSON.
JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    """Базовый класс для всех ORM-моделей приложения."""


class Chat(Base):
    """Чат или канал Telegram, из которого собирается переписка."""

    __tablename__ = "chats"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class User(Base):
    """Пользователь Telegram."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    is_bot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    language_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Message(Base):
    """Сообщение Telegram (включая подписи к медиафайлам и посты в каналах)."""

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("chat_id", "message_id", name="uq_messages_chat_message"),
        Index("ix_messages_chat_date", "chat_id", "date"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sender_chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    thread_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    edit_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    reply_to_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    media_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    raw_json: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    chat: Mapped[Chat] = relationship("Chat", lazy="raise")
    user: Mapped[User | None] = relationship("User", lazy="raise")
    attachments: Mapped[list[Attachment]] = relationship(
        "Attachment",
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="Attachment.id",
        lazy="raise",
    )


class Attachment(Base):
    """Файл вложения (фото, документ, видео, аудио, голосовое и т.д.)."""

    __tablename__ = "attachments"
    __table_args__ = (
        UniqueConstraint(
            "message_pk", "file_unique_id", name="uq_attachments_message_file_unique"
        ),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    message_pk: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    file_type: Mapped[str] = mapped_column(String(32), nullable=False)
    file_id: Mapped[str] = mapped_column(String(255), nullable=False)
    file_unique_id: Mapped[str] = mapped_column(String(128), nullable=False)
    file_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Путь относительно каталога MEDIA_DIR в POSIX-формате (с прямыми слешами).
    local_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    download_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=DownloadStatus.PENDING
    )
    download_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Актуально ли вложение для текущей версии сообщения (False — заменено при edit,
    # запись сохраняется в БД ради истории без дублирования в выгрузках).
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    message: Mapped[Message] = relationship("Message", back_populates="attachments", lazy="raise")


class Reaction(Base):
    """Реакция на сообщение.

    Поле `message_id` намеренно НЕ имеет внешнего ключа на `messages`:
    в Telegram Bot API реакция может прийти на сообщение, отправленное до
    добавления бота в чат, которого нет в таблице `messages`.
    """

    __tablename__ = "reactions"
    __table_args__ = (Index("ix_reactions_chat_message", "chat_id", "message_id"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Тип реакции: 'emoji', 'custom_emoji' или 'paid'.
    reaction_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reaction_value: Mapped[str] = mapped_column(String(255), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # True — агрегированный счётчик из `message_reaction_count` (анонимные реакции).
    is_anonymous: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AdminInteraction(Base):
    """Журнал аудита обращений к административному интерфейсу.

    Внешний ключ на `users` намеренно отсутствует, чтобы фиксировать в том числе
    попытки доступа от неизвестных пользователей (`action='access_denied'`).
    """

    __tablename__ = "admin_interactions"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    admin_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    admin_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Действия: 'help', 'list_chats', 'export', 'view_history', 'access_denied'.
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    # Статусы: 'success', 'empty', 'error', 'denied'.
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    command: Mapped[str | None] = mapped_column(Text, nullable=True)
    params: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)
    messages_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
