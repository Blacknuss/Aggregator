"""Тесты загрузки `.env` и валидации настроек (`core/config.py`)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from core.config import ConfigError, Settings, load_env, parse_admin_ids

_ENV_KEYS = (
    "BOT_TOKEN",
    "ADMIN_IDS",
    "DATABASE_URL",
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
    "DB_ECHO",
    "MEDIA_DIR",
    "EXPORT_DIR",
    "DOWNLOAD_MEDIA",
    "MAX_DOWNLOAD_SIZE_MB",
    "TIMEZONE",
    "LOG_LEVEL",
    "LOG_FORMAT",
)


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_parse_admin_ids_valid_and_invalid() -> None:
    assert parse_admin_ids("") == frozenset()
    assert parse_admin_ids("111, 222;333   444") == frozenset({111, 222, 333, 444})

    with pytest.raises(ConfigError, match="abc"):
        parse_admin_ids("111, abc")

    with pytest.raises(ConfigError):
        parse_admin_ids("0")


def test_settings_missing_bot_token_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("ADMIN_IDS", "111")

    with pytest.raises(ConfigError, match="BOT_TOKEN"):
        Settings.from_env(require_telegram=True)


def test_settings_empty_admin_ids_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("BOT_TOKEN", "test-token")

    with pytest.raises(ConfigError, match="ADMIN_IDS"):
        Settings.from_env(require_telegram=True)


def test_settings_require_telegram_false_allows_empty_telegram_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    settings = Settings.from_env(require_telegram=False)

    assert settings.bot_token == ""
    assert settings.admin_ids == frozenset()
    assert settings.database_url.database == "tg_aggregator"


def test_settings_database_url_overrides_db_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("DB_HOST", "other-host")
    monkeypatch.setenv("DB_NAME", "other_db")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://user1:secret@db.local:5433/custom_db",
    )

    settings = Settings.from_env(require_telegram=False)
    assert settings.database_url.host == "db.local"
    assert settings.database_url.port == 5433
    assert settings.database_url.database == "custom_db"
    assert "***" in settings.safe_database_url
    assert "secret" not in settings.safe_database_url


def test_settings_password_with_special_chars_builds_valid_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    special_password = "p@ss:w/ord#1%?&"
    monkeypatch.setenv("DB_USER", "pg_user")
    monkeypatch.setenv("DB_PASSWORD", special_password)
    monkeypatch.setenv("DB_HOST", "localhost")
    monkeypatch.setenv("DB_NAME", "tg_aggregator")

    settings = Settings.from_env(require_telegram=False)
    assert settings.database_url.password == special_password
    assert settings.database_url.host == "localhost"
    assert settings.database_url.database == "tg_aggregator"
    assert special_password not in settings.safe_database_url


def test_settings_invalid_timezone_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("TIMEZONE", "Mars/Olympus_Mons")

    with pytest.raises(ConfigError, match="TIMEZONE"):
        Settings.from_env(require_telegram=False)


def test_load_env_reads_temporary_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "BOT_TOKEN=from-dotenv-file\nADMIN_IDS=42,99\nDB_NAME=demo_db\n",
        encoding="utf-8",
    )

    loaded = load_env(env_file)
    assert loaded is True
    assert os.environ["BOT_TOKEN"] == "from-dotenv-file"
    settings = Settings.from_env()
    assert settings.admin_ids == frozenset({42, 99})
    assert settings.database_url.database == "demo_db"
