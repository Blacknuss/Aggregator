"""Скачивание вложений (фото, документы и др.) в локальный каталог `MEDIA_DIR`.

Ограничение облачного Telegram Bot API: метод `getFile` позволяет скачивать
файлы размером не более 20 МБ. Файлы больше установленного порога
(`MAX_DOWNLOAD_SIZE_MB`) помечаются статусом `too_large`, при этом их метаданные
в таблице `attachments` полностью сохраняются.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)

from db.dto import AttachmentData, AttachmentRecord, DownloadStatus

logger = logging.getLogger(__name__)

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BACKOFF_SECONDS = 1.0
_MAX_RETRY_AFTER_SECONDS = 10.0

# Временные сетевые и серверные ошибки, при которых имеет смысл повторить загрузку.
_TRANSIENT_ERRORS = (
    TelegramNetworkError,
    TelegramServerError,
    TelegramRetryAfter,
    aiohttp.ClientError,
    asyncio.TimeoutError,
    ConnectionError,
)

_DEFAULT_EXTENSIONS: dict[str, str] = {
    "photo": ".jpg",
    "voice": ".ogg",
    "video_note": ".mp4",
    "sticker": ".webp",
}

_SAFE_EXTENSION_RE = re.compile(r"^\.[A-Za-z0-9.]{1,9}$")
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_-]")


@dataclass(frozen=True)
class DownloadResult:
    """Результат попытки скачать файл вложения."""

    status: str
    local_path: str | None = None
    error: str | None = None


def guess_extension(attachment: AttachmentRecord | AttachmentData) -> str:
    """Определяет безопасное расширение файла по имени, MIME-типу или типу вложения."""
    if attachment.file_name:
        suffix = Path(attachment.file_name).suffix.lower()
        if (
            suffix
            and len(suffix) <= 10
            and _SAFE_EXTENSION_RE.fullmatch(suffix) is not None
            and ".." not in suffix
        ):
            return suffix

    if attachment.mime_type:
        guessed = mimetypes.guess_extension(attachment.mime_type, strict=False)
        if guessed:
            normalized = ".jpg" if guessed == ".jpe" else guessed.lower()
            if len(normalized) <= 10 and _SAFE_EXTENSION_RE.fullmatch(normalized):
                return normalized

    return _DEFAULT_EXTENSIONS.get(attachment.file_type, "")


def build_file_path(
    media_dir: Path,
    chat_id: int,
    message_id: int,
    attachment: AttachmentRecord | AttachmentData,
) -> Path:
    """Формирует путь сохранения файла внутри `MEDIA_DIR`."""
    extension = guess_extension(attachment)
    safe_unique_id = _SAFE_ID_RE.sub("_", attachment.file_unique_id)
    filename = f"{message_id}_{attachment.file_type}_{safe_unique_id}{extension}"
    return media_dir / str(chat_id) / filename


def _safe_unlink(path: Path) -> None:
    """Удаляет частично записанный файл после неудачной попытки загрузки."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


class MediaDownloader:
    """Загрузчик вложений Telegram через `Bot.download()` с ретраями при сбоях сети."""

    def __init__(
        self,
        bot: Any,
        media_dir: Path,
        enabled: bool = True,
        max_size_bytes: int = 20 * 1024 * 1024,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    ) -> None:
        self._bot = bot
        self._media_dir = media_dir
        self._enabled = enabled
        self._max_size_bytes = max_size_bytes
        self._max_attempts = max(1, int(max_attempts))
        self._retry_backoff_seconds = max(0.0, float(retry_backoff_seconds))

    def _compute_retry_delay(self, exc: Exception, attempt: int) -> float:
        """Вычисляет паузу перед следующей попыткой (экспоненциальный backoff)."""
        if self._retry_backoff_seconds <= 0:
            return 0.0
        if isinstance(exc, TelegramRetryAfter):
            return min(
                max(float(exc.retry_after), self._retry_backoff_seconds),
                _MAX_RETRY_AFTER_SECONDS,
            )
        return self._retry_backoff_seconds * (2 ** (attempt - 1))

    async def download(
        self,
        attachment: AttachmentRecord,
        chat_id: int,
        message_id: int,
    ) -> DownloadResult:
        """Скачивает вложение на диск с ограниченными повторами при сетевых сбоях."""
        if not self._enabled:
            return DownloadResult(status=DownloadStatus.DISABLED)

        if (
            attachment.file_size is not None
            and attachment.file_size > self._max_size_bytes
        ):
            return DownloadResult(
                status=DownloadStatus.TOO_LARGE,
                error=(
                    f"Размер файла ({attachment.file_size} Б) превышает лимит "
                    f"({self._max_size_bytes} Б)."
                ),
            )

        target_path = build_file_path(
            self._media_dir,
            chat_id=chat_id,
            message_id=message_id,
            attachment=attachment,
        )

        for attempt in range(1, self._max_attempts + 1):
            try:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                await self._bot.download(attachment.file_id, destination=target_path)
            except TelegramBadRequest as exc:
                _safe_unlink(target_path)
                error_text = str(exc)
                if "too big" in error_text.lower():
                    logger.warning(
                        "Файл превышает лимит Bot API getFile",
                        extra={
                            "chat_id": chat_id,
                            "message_id": message_id,
                            "file_type": attachment.file_type,
                        },
                    )
                    return DownloadResult(
                        status=DownloadStatus.TOO_LARGE,
                        error=error_text,
                    )
                logger.warning(
                    "Не удалось скачать вложение (BadRequest)",
                    extra={
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "file_type": attachment.file_type,
                        "error": error_text,
                    },
                )
                return DownloadResult(status=DownloadStatus.FAILED, error=error_text)
            except _TRANSIENT_ERRORS as exc:
                _safe_unlink(target_path)
                error_text = f"{type(exc).__name__}: {exc}"
                if attempt < self._max_attempts:
                    delay = self._compute_retry_delay(exc, attempt)
                    logger.warning(
                        "Временная сетевая ошибка при скачивании вложения, повторная попытка",
                        extra={
                            "chat_id": chat_id,
                            "message_id": message_id,
                            "file_type": attachment.file_type,
                            "attempt": attempt,
                            "max_attempts": self._max_attempts,
                            "delay_seconds": delay,
                            "error": error_text,
                        },
                    )
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue

                logger.error(
                    "Не удалось скачать вложение после исчерпания попыток",
                    extra={
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "file_type": attachment.file_type,
                        "attempts": self._max_attempts,
                        "error": error_text,
                    },
                )
                return DownloadResult(
                    status=DownloadStatus.FAILED,
                    error=f"После {self._max_attempts} попыток: {error_text}",
                )
            except (TelegramAPIError, OSError) as exc:
                _safe_unlink(target_path)
                error_text = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "Ошибка при скачивании вложения",
                    extra={
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "file_type": attachment.file_type,
                        "error": error_text,
                    },
                )
                return DownloadResult(status=DownloadStatus.FAILED, error=error_text)

            if attempt > 1:
                logger.info(
                    "Вложение успешно скачано после повторной попытки",
                    extra={
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "file_type": attachment.file_type,
                        "attempt": attempt,
                    },
                )
            relative_path = target_path.relative_to(self._media_dir).as_posix()
            return DownloadResult(
                status=DownloadStatus.DOWNLOADED,
                local_path=relative_path,
            )

        return DownloadResult(
            status=DownloadStatus.FAILED,
            error="Загрузка прервана без результата.",
        )
