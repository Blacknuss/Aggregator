"""Формирование файлов выгрузки истории переписок в форматах JSON и CSV."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any

from admin_bot.periods import Period
from db.dto import ExportedMessage, ExportedReaction, ensure_utc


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
                    }
                    for att in msg.attachments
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


def build_csv_export(messages: list[ExportedMessage], tz: tzinfo) -> bytes:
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
        attachments_str = "; ".join(
            att.local_path or att.file_name or att.file_type
            for att in msg.attachments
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
