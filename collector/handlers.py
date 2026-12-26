"""Обработчики событий Telegram для сбора корпоративных переписок.

Бизнес-логика вынесена в отдельные функции `store_*`, которые можно вызывать и
тестировать напрямую без запуска `Dispatcher`. Роутер создаётся фабрикой
`create_collector_router()`, чтобы не использовать модульные синглтоны.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.types import (
    ChatMemberUpdated,
    Message as TgMessage,
    MessageReactionCountUpdated,
    MessageReactionUpdated,
)

from collector.media import MediaDownloader
from collector.normalizer import (
    normalize_chat,
    normalize_message,
    normalize_reaction_count_update,
    normalize_reaction_update,
    normalize_user,
)
from db.dto import DownloadStatus
from db.repository import Repository

logger = logging.getLogger(__name__)


async def store_message(
    message: TgMessage,
    repo: Repository,
    downloader: MediaDownloader,
    *,
    is_edit: bool | None = None,
) -> int:
    """Сохраняет сообщение, его автора, чат и вложения в БД, затем скачивает файлы.

    Метаданные вложений записываются в БД ДО начала скачивания — если загрузка
    файла завершится ошибкой, запись о сообщении и вложении всё равно сохранится.
    При редактировании сообщения (`is_edit=True` или наличие `edit_date`) прежние
    вложения, отсутствующие в обновлённом сообщении, помечаются как неактуальные
    (`is_current=False`) без удаления истории из БД.
    """
    await repo.upsert_chat(normalize_chat(message.chat))
    if message.from_user is not None:
        await repo.upsert_user(normalize_user(message.from_user))

    msg_data = normalize_message(message)
    edited = msg_data.is_edited if is_edit is None else is_edit
    if edited and not msg_data.is_edited:
        msg_data.is_edited = True

    message_pk = await repo.save_message(msg_data)

    saved_attachments = []
    if msg_data.attachments or edited:
        saved_attachments = await repo.upsert_attachments(
            message_pk=message_pk,
            items=msg_data.attachments,
            replace_existing=edited,
        )
        for attachment in saved_attachments:
            if not attachment.is_current:
                continue
            if attachment.download_status == DownloadStatus.DOWNLOADED:
                continue
            result = await downloader.download(
                attachment=attachment,
                chat_id=msg_data.chat_id,
                message_id=msg_data.message_id,
            )
            await repo.update_attachment_download(
                attachment_id=attachment.id,
                status=result.status,
                local_path=result.local_path,
                error=result.error,
            )

    logger.info(
        "Сообщение сохранено",
        extra={
            "chat_id": msg_data.chat_id,
            "message_id": msg_data.message_id,
            "content_type": msg_data.content_type,
            "is_edited": edited,
            "attachments": len(saved_attachments),
        },
    )
    return message_pk


async def store_reaction_update(
    event: MessageReactionUpdated,
    repo: Repository,
) -> None:
    """Сохраняет обновление неанонимных реакций (`message_reaction`)."""
    await repo.upsert_chat(normalize_chat(event.chat))
    if event.user is not None:
        await repo.upsert_user(normalize_user(event.user))

    data = normalize_reaction_update(event)
    await repo.replace_user_reactions(data)
    logger.info(
        "Обновлены реакции на сообщение",
        extra={
            "chat_id": data.chat_id,
            "message_id": data.message_id,
            "user_id": data.user_id,
            "reactions": len(data.reactions),
        },
    )


async def store_reaction_count_update(
    event: MessageReactionCountUpdated,
    repo: Repository,
) -> None:
    """Сохраняет агрегированные счётчики анонимных реакций (`message_reaction_count`)."""
    await repo.upsert_chat(normalize_chat(event.chat))

    data = normalize_reaction_count_update(event)
    await repo.replace_anonymous_reaction_counts(data)
    logger.info(
        "Обновлены счётчики анонимных реакций",
        extra={
            "chat_id": data.chat_id,
            "message_id": data.message_id,
            "reactions": len(data.reactions),
        },
    )


async def store_chat_member_update(
    event: ChatMemberUpdated,
    repo: Repository,
) -> None:
    """Отслеживает добавление, изменение прав и удаление бота из чата."""
    raw_status = event.new_chat_member.status
    status = str(getattr(raw_status, "value", raw_status))
    is_active = status not in ("left", "kicked")

    await repo.upsert_chat(normalize_chat(event.chat), is_active=is_active)

    if status == "member":
        logger.warning(
            "Бот не администратор: события message_reaction не будут приходить, "
            "проверьте также отключение Privacy Mode в @BotFather",
            extra={
                "chat_id": event.chat.id,
                "chat_title": event.chat.title,
            },
        )
    else:
        logger.info(
            "Изменён статус бота в чате",
            extra={
                "chat_id": event.chat.id,
                "status": status,
                "is_active": is_active,
            },
        )


def create_collector_router() -> Router:
    """Создаёт и настраивает роутер сбора сообщений из групп, супергрупп и каналов."""
    router = Router(name="collector")
    group_filter = F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP})

    @router.message(group_filter)
    async def on_group_message(
        message: TgMessage,
        repo: Repository,
        downloader: MediaDownloader,
    ) -> None:
        await store_message(message, repo, downloader)

    @router.edited_message(group_filter)
    async def on_edited_group_message(
        message: TgMessage,
        repo: Repository,
        downloader: MediaDownloader,
    ) -> None:
        await store_message(message, repo, downloader, is_edit=True)

    @router.channel_post()
    async def on_channel_post(
        message: TgMessage,
        repo: Repository,
        downloader: MediaDownloader,
    ) -> None:
        await store_message(message, repo, downloader)

    @router.edited_channel_post()
    async def on_edited_channel_post(
        message: TgMessage,
        repo: Repository,
        downloader: MediaDownloader,
    ) -> None:
        await store_message(message, repo, downloader, is_edit=True)

    @router.message_reaction()
    async def on_message_reaction(
        event: MessageReactionUpdated,
        repo: Repository,
    ) -> None:
        await store_reaction_update(event, repo)

    @router.message_reaction_count()
    async def on_message_reaction_count(
        event: MessageReactionCountUpdated,
        repo: Repository,
    ) -> None:
        await store_reaction_count_update(event, repo)

    @router.my_chat_member(F.chat.type != ChatType.PRIVATE)
    async def on_my_chat_member(
        event: ChatMemberUpdated,
        repo: Repository,
    ) -> None:
        await store_chat_member_update(event, repo)

    return router
