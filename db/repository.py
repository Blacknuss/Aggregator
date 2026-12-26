"""Репозиторий доступа к базе данных для остальных модулей приложения.

Все операции выполняются в коротких явных транзакциях. Для защиты от гонок
при конкурентной обработке апдейтов в `aiogram` используется нативный `UPSERT`
(`ON CONFLICT DO UPDATE`) диалектов PostgreSQL и SQLite.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import joinedload, selectinload

from db.database import Database
from db.dto import (
    AdminInteractionRecord,
    AttachmentData,
    AttachmentRecord,
    ChatData,
    ChatSummary,
    ExportedMessage,
    ExportedReaction,
    MessageData,
    ReactionCountData,
    ReactionUpdateData,
    UserData,
    ensure_utc,
)
from db.models import AdminInteraction, Attachment, Chat, Message, Reaction, User


class Repository:
    """Единый интерфейс чтения и записи данных в БД."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self._session_factory = database.session_factory

    def _insert(self, model: Any) -> Any:
        """Возвращает диалектный `insert()` с поддержкой `on_conflict_do_update`."""
        dialect = self._database.dialect_name
        if dialect == "postgresql":
            return pg_insert(model)
        if dialect == "sqlite":
            return sqlite_insert(model)
        raise RuntimeError(f"Диалект БД '{dialect}' не поддерживает нативный UPSERT.")

    async def upsert_chat(self, chat: ChatData, is_active: bool | None = None) -> None:
        """Создаёт или обновляет запись чата.

        Если `is_active` не передан, при вставке устанавливается `True`, а при
        обновлении существующей записи флаг активности сохраняется без изменений.
        """
        values: dict[str, Any] = {
            "id": chat.id,
            "type": chat.type,
            "title": chat.title,
            "username": chat.username,
            "is_active": True if is_active is None else is_active,
        }
        update_fields: dict[str, Any] = {
            "type": chat.type,
            "title": chat.title,
            "username": chat.username,
            "updated_at": func.now(),
        }
        if is_active is not None:
            update_fields["is_active"] = is_active

        stmt = (
            self._insert(Chat)
            .values(**values)
            .on_conflict_do_update(index_elements=["id"], set_=update_fields)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(stmt)

    async def upsert_user(self, user: UserData) -> None:
        """Создаёт или обновляет запись пользователя Telegram."""
        values: dict[str, Any] = {
            "id": user.id,
            "is_bot": user.is_bot,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "username": user.username,
            "language_code": user.language_code,
        }
        update_fields: dict[str, Any] = {
            "is_bot": user.is_bot,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "username": user.username,
            "language_code": user.language_code,
            "updated_at": func.now(),
        }

        stmt = (
            self._insert(User)
            .values(**values)
            .on_conflict_do_update(index_elements=["id"], set_=update_fields)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(stmt)

    async def save_message(self, data: MessageData) -> int:
        """Сохраняет новое сообщение или обновляет существующее при редактировании.

        Returns:
            Внутренний первичный ключ записи в таблице `messages` (`messages.id`).
        """
        msg_date = ensure_utc(data.date)
        edit_date = ensure_utc(data.edit_date)

        values: dict[str, Any] = {
            "chat_id": data.chat_id,
            "message_id": data.message_id,
            "user_id": data.user_id,
            "sender_chat_id": data.sender_chat_id,
            "thread_id": data.thread_id,
            "date": msg_date,
            "edit_date": edit_date,
            "content_type": data.content_type,
            "text": data.text,
            "reply_to_message_id": data.reply_to_message_id,
            "media_group_id": data.media_group_id,
            "is_edited": data.is_edited,
            "raw_json": data.raw,
        }
        update_fields: dict[str, Any] = {
            "user_id": data.user_id,
            "sender_chat_id": data.sender_chat_id,
            "thread_id": data.thread_id,
            "edit_date": edit_date,
            "content_type": data.content_type,
            "text": data.text,
            "reply_to_message_id": data.reply_to_message_id,
            "media_group_id": data.media_group_id,
            "is_edited": data.is_edited,
            "raw_json": data.raw,
            "updated_at": func.now(),
        }

        stmt = (
            self._insert(Message)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["chat_id", "message_id"],
                set_=update_fields,
            )
            .returning(Message.id)
        )
        async with self._session_factory() as session, session.begin():
            result = await session.execute(stmt)
            return int(result.scalar_one())

    async def upsert_attachments(
        self,
        message_pk: int,
        items: list[AttachmentData],
        *,
        replace_existing: bool = False,
    ) -> list[AttachmentRecord]:
        """Сохраняет метаданные вложений сообщения без дублирования по `file_unique_id`.

        При `replace_existing=True` (редактирование сообщения) прежние вложения,
        отсутствующие в новом списке `items`, помечаются как неактуальные
        (`is_current=False`) без удаления записей из БД.

        Returns:
            Список актуальных (`is_current=True`) вложений сообщения.
        """
        async with self._session_factory() as session, session.begin():
            if replace_existing:
                current_unique_ids = [item.file_unique_id for item in items]
                stale_stmt = (
                    update(Attachment)
                    .where(
                        Attachment.message_pk == message_pk,
                        Attachment.is_current.is_(True),
                    )
                    .values(
                        is_current=False,
                        updated_at=func.now(),
                    )
                )
                if current_unique_ids:
                    stale_stmt = stale_stmt.where(
                        Attachment.file_unique_id.notin_(current_unique_ids)
                    )
                await session.execute(stale_stmt)

            for item in items:
                stmt = (
                    self._insert(Attachment)
                    .values(
                        message_pk=message_pk,
                        file_type=item.file_type,
                        file_id=item.file_id,
                        file_unique_id=item.file_unique_id,
                        file_name=item.file_name,
                        mime_type=item.mime_type,
                        file_size=item.file_size,
                        width=item.width,
                        height=item.height,
                        duration=item.duration,
                        is_current=True,
                    )
                    .on_conflict_do_update(
                        index_elements=["message_pk", "file_unique_id"],
                        set_={
                            "file_type": item.file_type,
                            "file_id": item.file_id,
                            "file_name": item.file_name,
                            "mime_type": item.mime_type,
                            "file_size": item.file_size,
                            "width": item.width,
                            "height": item.height,
                            "duration": item.duration,
                            "is_current": True,
                            "updated_at": func.now(),
                        },
                    )
                )
                await session.execute(stmt)

            rows_stmt = (
                select(Attachment)
                .where(
                    Attachment.message_pk == message_pk,
                    Attachment.is_current.is_(True),
                )
                .order_by(Attachment.id.asc())
            )
            result = await session.execute(rows_stmt)
            rows = result.scalars().all()
            return [self._to_attachment_record(row) for row in rows]

    async def get_message_attachments(
        self,
        message_pk: int,
        *,
        include_replaced: bool = False,
    ) -> list[AttachmentRecord]:
        """Возвращает вложения сообщения (по умолчанию только актуальные)."""
        stmt = select(Attachment).where(Attachment.message_pk == message_pk)
        if not include_replaced:
            stmt = stmt.where(Attachment.is_current.is_(True))
        stmt = stmt.order_by(Attachment.id.asc())

        async with self._session_factory() as session:
            result = await session.execute(stmt)
            rows = result.scalars().all()
            return [self._to_attachment_record(row) for row in rows]

    async def update_attachment_download(
        self,
        attachment_id: int,
        status: str,
        local_path: str | None = None,
        error: str | None = None,
    ) -> None:
        """Обновляет статус и путь загрузки файла вложения на диске."""
        stmt = (
            update(Attachment)
            .where(Attachment.id == attachment_id)
            .values(
                download_status=status,
                local_path=local_path,
                download_error=error,
                updated_at=func.now(),
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(stmt)

    async def replace_user_reactions(self, update_data: ReactionUpdateData) -> None:
        """Заменяет актуальный список неанонимных реакций пользователя/канала на сообщение.

        Особенность Bot API: в обновлении `message_reaction` Telegram всегда присылает
        полный новый список реакций конкретного автора (а не дельту). Если список пуст —
        значит автор снял все свои реакции с сообщения.
        """
        updated_at = ensure_utc(update_data.date)
        delete_stmt = delete(Reaction).where(
            Reaction.chat_id == update_data.chat_id,
            Reaction.message_id == update_data.message_id,
            Reaction.is_anonymous.is_(False),
        )
        if update_data.user_id is not None:
            delete_stmt = delete_stmt.where(Reaction.user_id == update_data.user_id)
        elif update_data.actor_chat_id is not None:
            delete_stmt = delete_stmt.where(
                Reaction.actor_chat_id == update_data.actor_chat_id
            )
        else:
            delete_stmt = delete_stmt.where(
                Reaction.user_id.is_(None),
                Reaction.actor_chat_id.is_(None),
            )

        async with self._session_factory() as session, session.begin():
            await session.execute(delete_stmt)
            for item in update_data.reactions:
                session.add(
                    Reaction(
                        chat_id=update_data.chat_id,
                        message_id=update_data.message_id,
                        user_id=update_data.user_id,
                        actor_chat_id=update_data.actor_chat_id,
                        reaction_type=item.reaction_type,
                        reaction_value=item.value,
                        count=item.count,
                        is_anonymous=False,
                        updated_at=updated_at,
                    )
                )

    async def replace_anonymous_reaction_counts(self, data: ReactionCountData) -> None:
        """Заменяет агрегированные счётчики анонимных реакций из `message_reaction_count`."""
        updated_at = ensure_utc(data.date)
        delete_stmt = delete(Reaction).where(
            Reaction.chat_id == data.chat_id,
            Reaction.message_id == data.message_id,
            Reaction.is_anonymous.is_(True),
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(delete_stmt)
            for item in data.reactions:
                session.add(
                    Reaction(
                        chat_id=data.chat_id,
                        message_id=data.message_id,
                        user_id=None,
                        actor_chat_id=None,
                        reaction_type=item.reaction_type,
                        reaction_value=item.value,
                        count=item.count,
                        is_anonymous=True,
                        updated_at=updated_at,
                    )
                )

    async def list_chats(self) -> list[ChatSummary]:
        """Возвращает список всех известных чатов с количеством собранных сообщений."""
        stmt = (
            select(Chat, func.count(Message.id).label("messages_count"))
            .outerjoin(Message, Message.chat_id == Chat.id)
            .group_by(Chat.id)
            .order_by(func.coalesce(Chat.title, ""), Chat.id)
        )
        async with self._session_factory() as session:
            result = await session.execute(stmt)
            rows = result.all()
            return [
                ChatSummary(
                    id=chat.id,
                    type=chat.type,
                    title=chat.title,
                    username=chat.username,
                    is_active=chat.is_active,
                    messages_count=int(messages_count),
                )
                for chat, messages_count in rows
            ]

    async def get_chat(self, chat_id: int) -> ChatSummary | None:
        """Возвращает сводку по одному чату или `None`, если чат не найден."""
        stmt = (
            select(Chat, func.count(Message.id).label("messages_count"))
            .outerjoin(Message, Message.chat_id == Chat.id)
            .where(Chat.id == chat_id)
            .group_by(Chat.id)
        )
        async with self._session_factory() as session:
            result = await session.execute(stmt)
            row = result.one_or_none()
            if row is None:
                return None
            chat, messages_count = row
            return ChatSummary(
                id=chat.id,
                type=chat.type,
                title=chat.title,
                username=chat.username,
                is_active=chat.is_active,
                messages_count=int(messages_count),
            )

    async def get_messages_for_period(
        self,
        start: datetime,
        end: datetime,
        chat_id: int | None = None,
        *,
        include_replaced_attachments: bool = False,
    ) -> list[ExportedMessage]:
        """Выбирает сообщения за полуинтервал `[start, end)` с вложениями и реакциями.

        Args:
            start: Начало периода (включительно).
            end: Конец периода (исключительно).
            chat_id: Необязательный фильтр по конкретному чату.
            include_replaced_attachments: Если `False` (по умолчанию), в выгрузку
                попадают только актуальные вложения (`is_current=True`).
        """
        start_utc = ensure_utc(start)
        end_utc = ensure_utc(end)

        messages_stmt = (
            select(Message)
            .where(Message.date >= start_utc, Message.date < end_utc)
            .options(
                selectinload(Message.attachments),
                joinedload(Message.user),
                joinedload(Message.chat),
            )
            .order_by(Message.date.asc(), Message.id.asc())
        )
        if chat_id is not None:
            messages_stmt = messages_stmt.where(Message.chat_id == chat_id)

        # Реакции выбираем одним JOIN-запросом по тем же фильтрам, чтобы избежать
        # передачи больших списков `IN (...)` и лимитов параметров БД.
        reactions_stmt = (
            select(Reaction)
            .join(
                Message,
                (Reaction.chat_id == Message.chat_id)
                & (Reaction.message_id == Message.message_id),
            )
            .where(Message.date >= start_utc, Message.date < end_utc)
            .order_by(Reaction.id.asc())
        )
        if chat_id is not None:
            reactions_stmt = reactions_stmt.where(Message.chat_id == chat_id)

        async with self._session_factory() as session:
            messages_result = await session.execute(messages_stmt)
            messages = messages_result.scalars().unique().all()

            reactions_result = await session.execute(reactions_stmt)
            reactions = reactions_result.scalars().all()

        reactions_by_msg: dict[tuple[int, int], list[ExportedReaction]] = defaultdict(list)
        for reaction in reactions:
            reactions_by_msg[(reaction.chat_id, reaction.message_id)].append(
                ExportedReaction(
                    reaction_type=reaction.reaction_type,
                    value=reaction.reaction_value,
                    count=reaction.count,
                    user_id=reaction.user_id,
                    actor_chat_id=reaction.actor_chat_id,
                    is_anonymous=reaction.is_anonymous,
                )
            )

        exported: list[ExportedMessage] = []
        for message in messages:
            user = message.user
            full_name: str | None = None
            username: str | None = None
            if user is not None:
                username = user.username
                parts = [part for part in (user.first_name, user.last_name) if part]
                full_name = " ".join(parts) if parts else None

            exported.append(
                ExportedMessage(
                    chat_id=message.chat_id,
                    chat_title=message.chat.title if message.chat is not None else None,
                    message_id=message.message_id,
                    date=ensure_utc(message.date),
                    edit_date=ensure_utc(message.edit_date),
                    user_id=message.user_id,
                    username=username,
                    user_full_name=full_name,
                    sender_chat_id=message.sender_chat_id,
                    content_type=message.content_type,
                    text=message.text,
                    reply_to_message_id=message.reply_to_message_id,
                    attachments=[
                        self._to_attachment_record(att)
                        for att in message.attachments
                        if include_replaced_attachments or att.is_current
                    ],
                    reactions=list(
                        reactions_by_msg.get((message.chat_id, message.message_id), [])
                    ),
                )
            )
        return exported

    async def log_admin_interaction(
        self,
        admin_user_id: int | None,
        admin_username: str | None,
        action: str,
        status: str,
        command: str | None = None,
        params: dict[str, Any] | None = None,
        messages_count: int | None = None,
        details: str | None = None,
    ) -> int:
        """Записывает событие обращения к административному интерфейсу в `admin_interactions`."""
        record = AdminInteraction(
            admin_user_id=admin_user_id,
            admin_username=admin_username,
            action=action,
            status=status,
            command=command,
            params=params,
            messages_count=messages_count,
            details=details,
        )
        async with self._session_factory() as session, session.begin():
            session.add(record)
            await session.flush()
            return int(record.id)

    async def list_admin_interactions(
        self,
        limit: int = 10,
    ) -> list[AdminInteractionRecord]:
        """Возвращает последние записи журнала `admin_interactions` (новые сверху)."""
        stmt = (
            select(AdminInteraction)
            .order_by(AdminInteraction.created_at.desc(), AdminInteraction.id.desc())
            .limit(limit)
        )
        async with self._session_factory() as session:
            result = await session.execute(stmt)
            rows = result.scalars().all()
            return [
                AdminInteractionRecord(
                    id=row.id,
                    admin_user_id=row.admin_user_id,
                    admin_username=row.admin_username,
                    action=row.action,
                    status=row.status,
                    command=row.command,
                    params=row.params,
                    messages_count=row.messages_count,
                    details=row.details,
                    created_at=ensure_utc(row.created_at),
                )
                for row in rows
            ]

    @staticmethod
    def _to_attachment_record(row: Attachment) -> AttachmentRecord:
        return AttachmentRecord(
            id=row.id,
            file_type=row.file_type,
            file_id=row.file_id,
            file_unique_id=row.file_unique_id,
            file_name=row.file_name,
            mime_type=row.mime_type,
            file_size=row.file_size,
            download_status=row.download_status,
            local_path=row.local_path,
            is_current=row.is_current,
        )
