"""Настройка структурированного логирования приложения.

Поддерживаются два формата вывода:
- `text`: читаемая строка с дополнительными полями `key=value`;
- `json`: JSON-объект в одну строку (удобно для систем сбора логов).

Политика безопасности: содержимое (тексты) корпоративных сообщений и секреты
в логи не выводятся — логируются только метаданные (идентификаторы, типы, счётчики).
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

# Набор стандартных атрибутов LogRecord, чтобы отличать их от пользовательских полей `extra`.
_DUMMY_RECORD = logging.LogRecord(
    name="",
    level=logging.INFO,
    pathname="",
    lineno=0,
    msg="",
    args=(),
    exc_info=None,
)
_STANDARD_RECORD_ATTRS = frozenset(_DUMMY_RECORD.__dict__.keys()) | {
    "message",
    "asctime",
    "exc_text",
    "taskName",
}


def _extract_extra(record: logging.LogRecord) -> dict[str, Any]:
    """Извлекает дополнительные поля, переданные в логгер через `extra={...}`."""
    extra: dict[str, Any] = {}
    for key, value in record.__dict__.items():
        if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_"):
            extra[key] = value
    return extra


def _format_kv_value(value: Any) -> str:
    """Форматирует значение поля для текстового вывода `key=value`."""
    text = str(value)
    if any(ch.isspace() for ch in text):
        return f'"{text}"'
    return text


class KeyValueFormatter(logging.Formatter):
    """Читаемый текстовый форматтер с поддержкой структурированных полей `extra`."""

    def __init__(self) -> None:
        super().__init__(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    def format(self, record: logging.LogRecord) -> str:
        asctime = self.formatTime(record, self.datefmt)
        message = record.getMessage()
        base_line = f"{asctime} | {record.levelname:<8} | {record.name} | {message}"

        extra = _extract_extra(record)
        if extra:
            pairs = " ".join(
                f"{key}={_format_kv_value(value)}" for key, value in extra.items()
            )
            base_line = f"{base_line} | {pairs}"

        lines = [base_line]
        if record.exc_info:
            lines.append(self.formatException(record.exc_info))
        if record.stack_info:
            lines.append(self.formatStack(record.stack_info))
        return "\n".join(lines)


class JsonFormatter(logging.Formatter):
    """Форматтер, сериализующий каждую запись лога в JSON-строку."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update(_extract_extra(record))

        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO", fmt: str = "text") -> None:
    """Настраивает корневой логгер приложения."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    formatter: logging.Formatter = (
        JsonFormatter() if fmt.lower() == "json" else KeyValueFormatter()
    )

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setLevel(numeric_level)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(numeric_level)
    root_logger.addHandler(handler)
