"""Сборка всех модулей приложения, запуск polling и проверка подключения к БД."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ErrorEvent

from admin_bot.handlers import create_admin_router
from collector.handlers import create_collector_router
from collector.media import MediaDownloader
from core.config import Settings, load_env
from core.logging_setup import setup_logging
from db.database import Database
from db.repository import Repository

logger = logging.getLogger(__name__)

# Явный список типов апдейтов для `getUpdates`.
# Важно: события `message_reaction` и `message_reaction_count` по умолчанию
# НЕ доставляются Telegram Bot API, пока не указаны в `allowed_updates`.
ALLOWED_UPDATES: list[str] = [
    "message",
    "edited_message",
    "channel_post",
    "edited_channel_post",
    "message_reaction",
    "message_reaction_count",
    "my_chat_member",
    "callback_query",
]


def build_dispatcher(
    settings: Settings,
    repo: Repository,
    downloader: MediaDownloader,
) -> Dispatcher:
    """Создаёт `Dispatcher`, подключает роутеры и передаёт зависимости через workflow data.

    Порядок роутеров важен:
    1. `admin_bot` (только личные чаты, со строгой inner-проверкой `ADMIN_IDS`);
    2. `collector` (группы, супергруппы, каналы и реакции).
    """
    dp = Dispatcher(
        storage=MemoryStorage(),
        settings=settings,
        repo=repo,
        downloader=downloader,
    )
    dp.include_router(create_admin_router(settings.admin_ids))
    dp.include_router(create_collector_router())

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        update_id = event.update.update_id if event.update is not None else None
        logger.error(
            "Необработанная ошибка при обработке апдейта Telegram",
            exc_info=event.exception,
            extra={"update_id": update_id},
        )
        return True

    return dp


async def run() -> None:
    """Основной цикл запуска приложения с корректным освобождением ресурсов."""
    load_env()
    settings = Settings.from_env(require_telegram=True)
    setup_logging(settings.log_level, settings.log_format)

    database = Database(settings.database_url, echo=settings.db_echo)
    bot: Bot | None = None

    try:
        await database.ping()
        await database.create_tables()

        bot = Bot(token=settings.bot_token)
        repo = Repository(database)
        downloader = MediaDownloader(
            bot=bot,
            media_dir=settings.media_dir,
            enabled=settings.download_media,
            max_size_bytes=settings.max_download_bytes,
        )
        dp = build_dispatcher(settings=settings, repo=repo, downloader=downloader)

        me = await bot.get_me()
        logger.info(
            "Бот запущен и готов к сбору переписок",
            extra={
                "bot_username": me.username,
                "bot_id": me.id,
                "admins_count": len(settings.admin_ids),
                "database": settings.safe_database_url,
                "media_dir": str(settings.media_dir),
                "download_media": settings.download_media,
            },
        )

        # Сбрасываем возможный старый webhook без потери накопленных апдейтов.
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
    finally:
        if bot is not None:
            await bot.session.close()
        await database.dispose()
        logger.info("Приложение остановлено")


async def check_database() -> None:
    """Проверяет соединение с БД, создаёт таблицы и выводит счётчики строк."""
    load_env()
    settings = Settings.from_env(require_telegram=False)

    database = Database(settings.database_url, echo=settings.db_echo)
    try:
        await database.ping()
        await database.create_tables()
        counts = await database.table_counts()
    finally:
        await database.dispose()

    print(f"Подключение к БД успешно: {settings.safe_database_url}")
    print("Таблицы и количество записей:")
    for table_name, count in counts.items():
        print(f"  - {table_name}: {count}")
