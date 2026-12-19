"""Единая точка входа в приложение «Сборщик корпоративных переписок в Telegram».

Запуск бота:
    python main.py

Проверка подключения к PostgreSQL и создание таблиц без запуска Telegram-бота:
    python main.py --check-db
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from core.app import check_database, run
from core.config import ConfigError
from db.database import DatabaseConnectionError


def build_arg_parser() -> argparse.ArgumentParser:
    """Создаёт парсер аргументов командной строки."""
    parser = argparse.ArgumentParser(
        description="Сборщик корпоративных переписок в Telegram (Bot API / aiogram v3).",
    )
    parser.add_argument(
        "--check-db",
        action="store_true",
        help="Проверить подключение к БД, создать таблицы и вывести количество записей.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Запускает выбранный режим и возвращает код возврата процесса."""
    args = build_arg_parser().parse_args(argv)

    try:
        if args.check_db:
            asyncio.run(check_database())
        else:
            asyncio.run(run())
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        return 1
    except DatabaseConnectionError as exc:
        print(f"Ошибка подключения к базе данных: {exc}", file=sys.stderr)
        print(
            "Проверьте:\n"
            "  1. Запущена ли служба PostgreSQL (например, postgresql-x64-19).\n"
            "  2. Корректно ли указаны DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD в файле .env.\n"
            "  3. Создана ли база данных (по умолчанию tg_aggregator) через pgAdmin или psql.",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        print("Остановка приложения по сигналу пользователя (Ctrl+C).")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
