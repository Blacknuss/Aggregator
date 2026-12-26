"""Управление подключением к базе данных через асинхронный SQLAlchemy 2.x."""

from __future__ import annotations

from typing import Any

from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from db.models import Base


class DatabaseConnectionError(RuntimeError):
    """Ошибка подключения или проверки доступности базы данных."""


class Database:
    """Обёртка над асинхронным движком и фабрикой сессий SQLAlchemy."""

    def __init__(self, url: str | URL, echo: bool = False) -> None:
        self.engine: AsyncEngine = create_async_engine(
            url,
            echo=echo,
            pool_pre_ping=True,
        )
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine,
            expire_on_commit=False,
        )

        # В SQLite внешние ключи отключены по умолчанию — включаем для каждого соединения
        # (используется в офлайн-тестах).
        if self.dialect_name == "sqlite":
            event.listen(self.engine.sync_engine, "connect", self._enable_sqlite_fk)

    @staticmethod
    def _enable_sqlite_fk(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    @property
    def dialect_name(self) -> str:
        """Имя SQL-диалекта (`postgresql`, `sqlite` и т.п.)."""
        return self.engine.dialect.name

    async def ping(self) -> None:
        """Проверяет доступность базы данных запросом `SELECT 1`.

        Raises:
            DatabaseConnectionError: При любой ошибке подключения или авторизации.
        """
        try:
            async with self.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception as exc:
            raise DatabaseConnectionError(f"{type(exc).__name__}: {exc}") from exc

    async def create_tables(self) -> None:
        """Идемпотентно создаёт отсутствующие таблицы и проверяет доп. колонки схемы.

        Для учебного проекта миграции Alembic не используются — схема создаётся
        автоматически при старте приложения и при проверке `--check-db`.
        """
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(self._ensure_schema_columns)

    @staticmethod
    def _ensure_schema_columns(sync_connection: Any) -> None:
        """Добавляет новые колонки в уже существующие таблицы без потери данных."""
        inspector = inspect(sync_connection)
        if not inspector.has_table("attachments"):
            return

        column_names = {col["name"] for col in inspector.get_columns("attachments")}
        if "is_current" not in column_names:
            sync_connection.execute(
                text(
                    "ALTER TABLE attachments "
                    "ADD COLUMN is_current BOOLEAN NOT NULL DEFAULT TRUE"
                )
            )

    async def table_counts(self) -> dict[str, int]:
        """Возвращает словарь `{имя_таблицы: количество_строк}` для всех таблиц проекта."""
        counts: dict[str, int] = {}
        async with self.session_factory() as session:
            for table in Base.metadata.sorted_tables:
                stmt = select(func.count()).select_from(table)
                result = await session.execute(stmt)
                counts[table.name] = int(result.scalar_one())
        return counts

    async def dispose(self) -> None:
        """Закрывает пул соединений с базой данных."""
        await self.engine.dispose()
