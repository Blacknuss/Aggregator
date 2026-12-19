"""Тесты формирования файлов выгрузки JSON и CSV (`admin_bot/exporter.py`)."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from admin_bot.exporter import build_csv_export, build_json_export, make_export_filename
from admin_bot.periods import Period
from db.dto import AttachmentRecord, DownloadStatus, ExportedMessage, ExportedReaction

MSK = ZoneInfo("Europe/Moscow")


def _sample_messages() -> list[ExportedMessage]:
    return [
        ExportedMessage(
            chat_id=-1001,
            chat_title="Разработка",
            message_id=42,
            date=datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc),
            edit_date=None,
            user_id=501,
            username="dev_anna",
            user_full_name="Анна Смирнова",
            sender_chat_id=None,
            content_type="photo",
            text="Диаграмма архитектуры",
            reply_to_message_id=41,
            attachments=[
                AttachmentRecord(
                    id=1,
                    file_type="photo",
                    file_id="f1",
                    file_unique_id="u1",
                    file_name=None,
                    mime_type="image/jpeg",
                    file_size=50_000,
                    download_status=DownloadStatus.DOWNLOADED,
                    local_path="-1001/42_photo_u1.jpg",
                )
            ],
            reactions=[
                ExportedReaction("emoji", "👍", 1, user_id=502, actor_chat_id=None, is_anonymous=False),
                ExportedReaction("emoji", "👍", 1, user_id=503, actor_chat_id=None, is_anonymous=False),
                ExportedReaction("emoji", "❤️", 1, user_id=504, actor_chat_id=None, is_anonymous=False),
            ],
        )
    ]


def test_build_json_export() -> None:
    period = Period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )
    raw_bytes = build_json_export(
        messages=_sample_messages(),
        period=period,
        chat_id=-1001,
        tz=MSK,
        media_dir=Path("data/media"),
    )
    data = json.loads(raw_bytes.decode("utf-8"))

    assert data["export"]["chat_id"] == -1001
    assert data["export"]["messages_count"] == 1
    assert len(data["messages"]) == 1
    msg = data["messages"][0]
    assert msg["chat_title"] == "Разработка"
    assert msg["user"]["full_name"] == "Анна Смирнова"
    assert msg["attachments"][0]["local_path"] == "-1001/42_photo_u1.jpg"
    assert len(msg["reactions"]) == 3


def test_build_csv_export_has_bom_and_aggregated_reactions() -> None:
    raw_bytes = build_csv_export(messages=_sample_messages(), tz=MSK)
    assert raw_bytes.startswith(b"\xef\xbb\xbf")

    text = raw_bytes.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == [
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
    assert len(rows) == 2
    assert rows[1][1] == "Разработка"
    assert rows[1][8] == "Диаграмма архитектуры"
    assert rows[1][9] == "-1001/42_photo_u1.jpg"
    assert rows[1][10] == "👍x2; ❤️x1"


def test_make_export_filename() -> None:
    period = Period(
        start=datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
    )
    now = datetime(2026, 12, 19, 14, 5, 9, tzinfo=timezone.utc)

    assert (
        make_export_filename(-1001, period, "json", now)
        == "export_-1001_20261201-20261219_20261219-140509.json"
    )
    assert (
        make_export_filename(None, period, "CSV", now)
        == "export_all_20261201-20261219_20261219-140509.csv"
    )
