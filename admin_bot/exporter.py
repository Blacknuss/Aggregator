"""Формирование файлов выгрузки истории переписок в форматах JSON, CSV и ZIP."""

from __future__ import annotations

import csv
import io
import json
import logging
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from pathlib import Path, PurePosixPath
from typing import Any

from admin_bot.periods import Period
from db.dto import AttachmentRecord, ExportedMessage, ExportedReaction, ensure_utc

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ZipExportResult:
    """Результат сборки ZIP-архива с перепиской и актуальными файлами вложений."""

    content: bytes
    included_files: int
    missing_files: list[dict[str, Any]]
    skipped_files: list[dict[str, Any]]


def _select_attachments(
    attachments: list[AttachmentRecord],
    *,
    include_replaced: bool = False,
) -> list[AttachmentRecord]:
    """Фильтрует вложения сообщения (по умолчанию оставляет только актуальные)."""
    if include_replaced:
        return list(attachments)
    return [att for att in attachments if att.is_current]


def _resolve_safe_media_path(
    media_dir: Path,
    local_path: str,
) -> tuple[Path | None, str | None, str | None]:
    """Безопасно преобразует относительный `local_path` в путь внутри `media_dir`.

    Защищает от path traversal (`..`, абсолютные пути, диски Windows, обратные
    слеши и символические ссылки, выводящие за пределы `media_dir`).

    Returns:
        Кортеж `(абсолютный_путь, нормализованный_posix_путь, причина_отказа)`.
    """
    raw = local_path.strip()
    if not raw or "\x00" in raw:
        return None, None, "Пустой или некорректный путь к файлу"

    if raw.startswith(("/", "\\")):
        return None, None, "Запрещён абсолютный путь к файлу (path traversal)"

    normalized = raw.replace("\\", "/")
    posix_path = PurePosixPath(normalized)
    if posix_path.is_absolute():
        return None, None, "Запрещён абсолютный путь к файлу (path traversal)"

    raw_parts = normalized.split("/")
    for part in raw_parts:
        if part in ("", ".", "..") or ":" in part:
            return None, None, f"Небезопасный сегмент пути '{part}' (path traversal)"

    media_root = media_dir.resolve()
    try:
        candidate = (media_root / Path(*raw_parts)).resolve()
    except OSError as exc:
        return None, None, f"Не удалось разрешить путь к файлу: {exc}"

    if candidate == media_root or not candidate.is_relative_to(media_root):
        return None, None, "Путь выходит за пределы каталога MEDIA_DIR (path traversal)"

    return candidate, "/".join(raw_parts), None


def make_export_filename(
    chat_id: int | None,
    period: Period,
    fmt: str,
    now: datetime | None = None,
) -> str:
    """Формирует имя файла выгрузки: `export_<chat|all>_<YYYYMMDD>-<YYYYMMDD>_<stamp>.<fmt>`."""
    current = ensure_utc(now) if now is not None else datetime.now(tz=timezone.utc)
    chat_part = str(chat_id) if chat_id is not None else "all"
    start_part = period.start.strftime("%Y%m%d")
    end_part = period.end.strftime("%Y%m%d")
    stamp = current.strftime("%Y%m%d-%H%M%S")
    extension = fmt.strip().lower()
    return f"export_{chat_part}_{start_part}-{end_part}_{stamp}.{extension}"


def build_json_export(
    messages: list[ExportedMessage],
    period: Period,
    chat_id: int | None,
    tz: tzinfo,
    media_dir: Path | str,
    *,
    include_replaced_attachments: bool = False,
) -> bytes:
    """Сериализует выгрузку сообщений в UTF-8 JSON с метаданными периода."""
    generated_at = datetime.now(tz=timezone.utc).astimezone(tz).isoformat()

    serialized_messages: list[dict[str, Any]] = []
    for msg in messages:
        user_payload: dict[str, Any] | None = None
        if msg.user_id is not None:
            user_payload = {
                "id": msg.user_id,
                "username": msg.username,
                "full_name": msg.user_full_name,
            }

        active_attachments = _select_attachments(
            msg.attachments,
            include_replaced=include_replaced_attachments,
        )
        serialized_messages.append(
            {
                "chat_id": msg.chat_id,
                "chat_title": msg.chat_title,
                "message_id": msg.message_id,
                "date": msg.date.astimezone(tz).isoformat(),
                "edit_date": (
                    msg.edit_date.astimezone(tz).isoformat()
                    if msg.edit_date is not None
                    else None
                ),
                "user": user_payload,
                "sender_chat_id": msg.sender_chat_id,
                "content_type": msg.content_type,
                "text": msg.text,
                "reply_to_message_id": msg.reply_to_message_id,
                "attachments": [
                    {
                        "file_type": att.file_type,
                        "file_name": att.file_name,
                        "mime_type": att.mime_type,
                        "file_size": att.file_size,
                        "local_path": att.local_path,
                        "download_status": att.download_status,
                        "is_current": att.is_current,
                    }
                    for att in active_attachments
                ],
                "reactions": [
                    {
                        "type": reaction.reaction_type,
                        "value": reaction.value,
                        "count": reaction.count,
                        "user_id": reaction.user_id,
                        "actor_chat_id": reaction.actor_chat_id,
                        "is_anonymous": reaction.is_anonymous,
                    }
                    for reaction in msg.reactions
                ],
            }
        )

    document: dict[str, Any] = {
        "export": {
            "generated_at": generated_at,
            "chat_id": chat_id,
            "period_start": period.start.astimezone(tz).isoformat(),
            "period_end": period.end.astimezone(tz).isoformat(),
            "timezone": str(tz),
            "media_dir": str(media_dir),
            "messages_count": len(messages),
        },
        "messages": serialized_messages,
    }
    return json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8")


def _format_reactions_csv(reactions: list[ExportedReaction]) -> str:
    """Агрегирует реакции сообщения в компактную строку вида `👍x2; ❤️x1`."""
    totals: dict[str, int] = {}
    for reaction in reactions:
        totals[reaction.value] = totals.get(reaction.value, 0) + reaction.count
    return "; ".join(f"{value}x{count}" for value, count in totals.items())


def build_csv_export(
    messages: list[ExportedMessage],
    tz: tzinfo,
    *,
    include_replaced_attachments: bool = False,
) -> bytes:
    """Формирует CSV-выгрузку в кодировке UTF-8 с BOM (`utf-8-sig`) для Excel."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "chat_id",
            "chat_title",
            "message_id",
            "date",
            "user_id",
            "username",
            "full_name",
            "content_type",
            "text",
            "attachments",
            "reactions",
        ]
    )

    for msg in messages:
        active_attachments = _select_attachments(
            msg.attachments,
            include_replaced=include_replaced_attachments,
        )
        attachments_str = "; ".join(
            att.local_path or att.file_name or att.file_type
            for att in active_attachments
        )
        reactions_str = _format_reactions_csv(msg.reactions)
        writer.writerow(
            [
                msg.chat_id,
                msg.chat_title or "",
                msg.message_id,
                msg.date.astimezone(tz).isoformat(),
                msg.user_id if msg.user_id is not None else "",
                msg.username or "",
                msg.user_full_name or "",
                msg.content_type,
                msg.text or "",
                attachments_str,
                reactions_str,
            ]
        )

    return buffer.getvalue().encode("utf-8-sig")


def build_zip_export(
    messages: list[ExportedMessage],
    period: Period,
    chat_id: int | None,
    tz: tzinfo,
    media_dir: Path | str,
) -> ZipExportResult:
    """Собирает ZIP-архив с `messages.json`, `messages.csv`, `manifest.json` и медиа.

    В архив включаются только актуальные вложения (`is_current=True`), путь к
    которым безопасно лежит внутри `media_dir`. Отсутствующие на диске или
    заблокированные по безопасности файлы не приводят к падению — они фиксируются
    в `manifest.json` и в логах.
    """
    media_root = Path(media_dir)
    generated_at = datetime.now(tz=timezone.utc).astimezone(tz).isoformat()

    json_bytes = build_json_export(
        messages=messages,
        period=period,
        chat_id=chat_id,
        tz=tz,
        media_dir=media_root,
    )
    csv_bytes = build_csv_export(messages=messages, tz=tz)

    files_included: list[dict[str, Any]] = []
    missing_files: list[dict[str, Any]] = []
    skipped_files: list[dict[str, Any]] = []
    added_arcnames: set[str] = set()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("messages.json", json_bytes)
        archive.writestr("messages.csv", csv_bytes)

        for msg in messages:
            for att in _select_attachments(msg.attachments, include_replaced=False):
                if not att.local_path:
                    reason = f"Файл не скачан (статус: {att.download_status})"
                    missing_files.append(
                        {
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "file_type": att.file_type,
                            "file_name": att.file_name,
                            "local_path": None,
                            "download_status": att.download_status,
                            "reason": reason,
                        }
                    )
                    logger.warning(
                        "Вложение не включено в ZIP: отсутствует локальный путь",
                        extra={
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "download_status": att.download_status,
                        },
                    )
                    continue

                resolved_path, rel_posix, path_error = _resolve_safe_media_path(
                    media_root, att.local_path
                )
                if path_error is not None or resolved_path is None or rel_posix is None:
                    skipped_files.append(
                        {
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "local_path": att.local_path,
                            "reason": path_error or "Небезопасный путь к файлу",
                        }
                    )
                    logger.warning(
                        "Небезопасный путь вложения пропущен при сборке ZIP",
                        extra={
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "local_path": att.local_path,
                            "reason": path_error,
                        },
                    )
                    continue

                archive_path = f"media/{rel_posix}"
                if archive_path in added_arcnames:
                    skipped_files.append(
                        {
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "local_path": att.local_path,
                            "reason": "Файл с таким путём уже добавлен в архив",
                        }
                    )
                    continue

                if not resolved_path.exists() or not resolved_path.is_file():
                    missing_files.append(
                        {
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "file_type": att.file_type,
                            "file_name": att.file_name,
                            "local_path": att.local_path,
                            "download_status": att.download_status,
                            "reason": "Файл отсутствует на диске",
                        }
                    )
                    logger.warning(
                        "Файл вложения отсутствует на диске при сборке ZIP",
                        extra={
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "local_path": att.local_path,
                        },
                    )
                    continue

                try:
                    file_size = resolved_path.stat().st_size
                    archive.write(resolved_path, arcname=archive_path)
                except OSError as exc:
                    reason = f"Ошибка чтения файла: {exc}"
                    missing_files.append(
                        {
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "file_type": att.file_type,
                            "file_name": att.file_name,
                            "local_path": att.local_path,
                            "download_status": att.download_status,
                            "reason": reason,
                        }
                    )
                    logger.warning(
                        "Ошибка чтения файла при сборке ZIP",
                        extra={
                            "chat_id": msg.chat_id,
                            "message_id": msg.message_id,
                            "attachment_id": att.id,
                            "local_path": att.local_path,
                            "error": str(exc),
                        },
                    )
                    continue

                added_arcnames.add(archive_path)
                files_included.append(
                    {
                        "chat_id": msg.chat_id,
                        "message_id": msg.message_id,
                        "attachment_id": att.id,
                        "file_type": att.file_type,
                        "file_name": att.file_name,
                        "archive_path": archive_path,
                        "size_bytes": file_size,
                    }
                )

        manifest: dict[str, Any] = {
            "generated_at": generated_at,
            "chat_id": chat_id,
            "period_start": period.start.astimezone(tz).isoformat(),
            "period_end": period.end.astimezone(tz).isoformat(),
            "timezone": str(tz),
            "messages_count": len(messages),
            "included_count": len(files_included),
            "missing_count": len(missing_files),
            "skipped_count": len(skipped_files),
            "files_included": files_included,
            "missing_files": missing_files,
            "skipped_files": skipped_files,
        }
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        )

    return ZipExportResult(
        content=buffer.getvalue(),
        included_files=len(files_included),
        missing_files=missing_files,
        skipped_files=skipped_files,
    )
