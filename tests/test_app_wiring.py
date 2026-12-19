"""Тесты связывания модулей и конфигурации `ALLOWED_UPDATES` (`core/app.py`)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import make_url

from core.app import ALLOWED_UPDATES, build_dispatcher
from core.config import Settings
from db.repository import Repository
from tests.helpers import FakeDownloader


def test_build_dispatcher_wiring_and_allowed_updates(
    repo: Repository,
    tmp_path: Path,
) -> None:
    settings = Settings(
        bot_token="test-token",
        admin_ids=frozenset({100}),
        database_url=make_url("sqlite+aiosqlite:///:memory:"),
        db_echo=False,
        media_dir=tmp_path / "media",
        export_dir=tmp_path / "exports",
        download_media=True,
        max_download_mb=20,
        timezone="Europe/Moscow",
        log_level="INFO",
        log_format="text",
    )

    dp = build_dispatcher(settings=settings, repo=repo, downloader=FakeDownloader())
    used_updates = set(dp.resolve_used_update_types())

    assert used_updates <= set(ALLOWED_UPDATES)
    assert "message_reaction" in ALLOWED_UPDATES
    assert "message_reaction_count" in ALLOWED_UPDATES
    assert "message" in used_updates
    assert "callback_query" in used_updates
