"""Общие фикстуры pytest: файловая SQLite-БД через aiosqlite и репозиторий."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from db.database import Database
from db.repository import Repository


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    """Создаёт временную SQLite-БД со всеми таблицами для каждого теста."""
    db_path = (tmp_path / "test.db").as_posix()
    db = Database(f"sqlite+aiosqlite:///{db_path}")
    await db.create_tables()
    try:
        yield db
    finally:
        await db.dispose()


@pytest_asyncio.fixture
async def repo(database: Database) -> Repository:
    """Возвращает репозиторий, подключённый к временной тестовой БД."""
    return Repository(database)
