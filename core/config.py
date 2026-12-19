"""Загрузка переменных окружения и валидация настроек приложения.

Все секреты (токен Telegram-бота, список администраторов, реквизиты БД)
читаются исключительно из переменных окружения, загружаемых из файла `.env`
с помощью функции `load_env()`.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_TRUE_VALUES = frozenset({"true", "1", "yes", "on"})
_FALSE_VALUES = frozenset({"false", "0", "no", "off"})
_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
_VALID_LOG_FORMATS = frozenset({"text", "json"})


class ConfigError(Exception):
    """Ошибка конфигурации приложения (некорректные или отсутствующие поля `.env`)."""


def load_env(env_file: str | Path | None = None) -> bool:
    """Загружает переменные окружения из `.env` файла.

    Обёртка над `dotenv.load_dotenv()` (требование практики — единая функция
    `load_env()` для загрузки секретов). Уже заданные в системе переменные
    окружения не перезаписываются (`override=False`).

    Args:
        env_file: Явный путь к `.env` файлу. По умолчанию используется `.env`
            в корне проекта.

    Returns:
        `True`, если файл найден и прочитан, иначе `False`.
    """
    target_path = Path(env_file) if env_file is not None else PROJECT_ROOT / ".env"
    return load_dotenv(dotenv_path=target_path, override=False)


def parse_admin_ids(raw: str) -> frozenset[int]:
    """Разбирает строку с Telegram ID администраторов.

    Поддерживаются разделители: запятая, точка с запятой, пробелы.
    Пустая строка возвращает пустое множество.

    Raises:
        ConfigError: Если встречено нечисловое или неположительное значение.
    """
    cleaned = raw.strip()
    if not cleaned:
        return frozenset()

    tokens = [token for token in re.split(r"[,;\s]+", cleaned) if token]
    result: set[int] = set()
    for token in tokens:
        try:
            user_id = int(token)
        except ValueError as exc:
            raise ConfigError(
                f"Некорректный ID администратора в ADMIN_IDS: '{token}'. "
                "Ожидаются целые числа, разделённые запятыми."
            ) from exc

        if user_id <= 0:
            raise ConfigError(
                f"ID администратора в ADMIN_IDS должен быть положительным числом, получено: {user_id}."
            )
        result.add(user_id)

    return frozenset(result)


def parse_bool(raw: str | None, default: bool) -> bool:
    """Преобразует строковое значение из окружения в `bool`."""
    if raw is None or not raw.strip():
        return default

    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False

    raise ConfigError(
        f"Некорректное логическое значение: '{raw}'. "
        "Используйте true/false (или 1/0, yes/no, on/off)."
    )


def build_database_url(env: Mapping[str, str]) -> URL:
    """Формирует URL подключения к БД для SQLAlchemy из переменных окружения.

    Если задана переменная `DATABASE_URL`, используется она (перекрывает `DB_*`).
    Иначе URL собирается через `URL.create()` из `DB_HOST`, `DB_PORT`, `DB_NAME`,
    `DB_USER`, `DB_PASSWORD`, что безопасно экранирует спецсимволы в пароле.
    """
    raw_url = env.get("DATABASE_URL", "").strip()
    if raw_url:
        try:
            return make_url(raw_url)
        except ArgumentError as exc:
            raise ConfigError(f"Некорректный формат DATABASE_URL: {exc}") from exc

    host = env.get("DB_HOST", "").strip() or "localhost"
    raw_port = env.get("DB_PORT", "").strip() or "5432"
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ConfigError(f"DB_PORT должен быть целым числом, получено: '{raw_port}'.") from exc

    if not (1 <= port <= 65535):
        raise ConfigError(f"DB_PORT должен быть в диапазоне 1..65535, получено: {port}.")

    database = env.get("DB_NAME", "").strip() or "tg_aggregator"
    username = env.get("DB_USER", "").strip() or "postgres"
    password = env.get("DB_PASSWORD", "") or None

    return URL.create(
        drivername="postgresql+asyncpg",
        username=username,
        password=password,
        host=host,
        port=port,
        database=database,
    )


def _resolve_dir(raw_path: str | None, default_relative: str) -> Path:
    """Возвращает абсолютный путь к каталогу (относительные пути — от корня проекта)."""
    value = (raw_path or "").strip() or default_relative
    path = Path(value)
    if path.is_absolute():
        return path
    return (PROJECT_ROOT / path).resolve()


@dataclass(frozen=True)
class Settings:
    """Проверенная конфигурация приложения."""

    bot_token: str
    admin_ids: frozenset[int]
    database_url: URL
    db_echo: bool
    media_dir: Path
    export_dir: Path
    download_media: bool
    max_download_mb: int
    timezone: str
    log_level: str
    log_format: str

    @property
    def tz(self) -> ZoneInfo:
        """Объект часового пояса для дат в командах и выгрузках."""
        return ZoneInfo(self.timezone)

    @property
    def max_download_bytes(self) -> int:
        """Максимальный размер скачиваемого вложения в байтах."""
        return self.max_download_mb * 1024 * 1024

    @property
    def safe_database_url(self) -> str:
        """Строка подключения к БД со скрытым паролем (для вывода в логи)."""
        return self.database_url.render_as_string(hide_password=True)

    @classmethod
    def from_env(cls, require_telegram: bool = True) -> Settings:
        """Читает и валидирует настройки из текущего `os.environ`.

        Args:
            require_telegram: Если `True` (обычный запуск), обязательно наличие
                `BOT_TOKEN` и хотя бы одного ID в `ADMIN_IDS`. При `False`
                (например, для `python main.py --check-db`) эти поля допускаются
                пустыми.
        """
        env = os.environ

        bot_token = env.get("BOT_TOKEN", "").strip()
        admin_ids = parse_admin_ids(env.get("ADMIN_IDS", ""))

        if require_telegram:
            if not bot_token:
                raise ConfigError(
                    "BOT_TOKEN не задан. Скопируйте .env.example в .env и укажите "
                    "токен бота от @BotFather."
                )
            if not admin_ids:
                raise ConfigError(
                    "ADMIN_IDS не задан или пуст. Укажите хотя бы один Telegram ID "
                    "администратора в файле .env."
                )

        database_url = build_database_url(env)
        db_echo = parse_bool(env.get("DB_ECHO"), default=False)
        media_dir = _resolve_dir(env.get("MEDIA_DIR"), "data/media")
        export_dir = _resolve_dir(env.get("EXPORT_DIR"), "data/exports")
        download_media = parse_bool(env.get("DOWNLOAD_MEDIA"), default=True)

        raw_max_mb = env.get("MAX_DOWNLOAD_SIZE_MB", "").strip() or "20"
        try:
            max_download_mb = int(raw_max_mb)
        except ValueError as exc:
            raise ConfigError(
                f"MAX_DOWNLOAD_SIZE_MB должен быть целым числом, получено: '{raw_max_mb}'."
            ) from exc
        if not (1 <= max_download_mb <= 2000):
            raise ConfigError(
                f"MAX_DOWNLOAD_SIZE_MB должен быть в диапазоне 1..2000, получено: {max_download_mb}."
            )

        timezone_name = env.get("TIMEZONE", "").strip() or "Europe/Moscow"
        try:
            ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
            raise ConfigError(
                f"Неизвестный часовой пояс TIMEZONE: '{timezone_name}'. "
                "Используйте название IANA, например Europe/Moscow или UTC."
            ) from exc

        log_level = (env.get("LOG_LEVEL", "").strip() or "INFO").upper()
        if log_level not in _VALID_LOG_LEVELS:
            raise ConfigError(
                f"Некорректный LOG_LEVEL: '{log_level}'. "
                f"Допустимые значения: {', '.join(sorted(_VALID_LOG_LEVELS))}."
            )

        log_format = (env.get("LOG_FORMAT", "").strip() or "text").lower()
        if log_format not in _VALID_LOG_FORMATS:
            raise ConfigError(
                f"Некорректный LOG_FORMAT: '{log_format}'. Допустимые значения: text, json."
            )

        return cls(
            bot_token=bot_token,
            admin_ids=admin_ids,
            database_url=database_url,
            db_echo=db_echo,
            media_dir=media_dir,
            export_dir=export_dir,
            download_media=download_media,
            max_download_mb=max_download_mb,
            timezone=timezone_name,
            log_level=log_level,
            log_format=log_format,
        )
