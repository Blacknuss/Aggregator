"""Тесты формирования файлов выгрузки JSON, CSV и ZIP (`admin_bot/exporter.py`)."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from sqlalchemy.engine import make_url

from admin_bot.exporter import (
    build_csv_export,
    build_json_export,
    build_zip_export,
    make_export_filename,
)
from admin_bot.handlers import perform_export
from admin_bot.keyboards import format_keyboard
from admin_bot.periods import Period
from core.config import Settings
from db.dto import (
    AttachmentData,
    AttachmentRecord,
    ChatData,
    DownloadStatus,
    ExportedMessage,
    ExportedReaction,
    MessageData,
)
from db.repository import Repository
from tests.helpers import make_user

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
    assert (
        make_export_filename(-1001, period, "zip", now)
        == "export_-1001_20261201-20261219_20261219-140509.zip"
    )


def test_json_and_csv_exclude_replaced_attachments_by_default() -> None:
    period = Period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )
    messages = [
        ExportedMessage(
            chat_id=-1001,
            chat_title="Юристы",
            message_id=10,
            date=datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc),
            edit_date=datetime(2026, 12, 19, 10, 5, tzinfo=timezone.utc),
            user_id=501,
            username="lawyer",
            user_full_name="Ольга",
            sender_chat_id=None,
            content_type="document",
            text="Договор",
            reply_to_message_id=None,
            attachments=[
                AttachmentRecord(
                    id=1,
                    file_type="document",
                    file_id="f_old",
                    file_unique_id="u_old",
                    file_name="contract_old.pdf",
                    mime_type="application/pdf",
                    file_size=100,
                    download_status=DownloadStatus.DOWNLOADED,
                    local_path="-1001/10_document_u_old.pdf",
                    is_current=False,
                ),
                AttachmentRecord(
                    id=2,
                    file_type="document",
                    file_id="f_new",
                    file_unique_id="u_new",
                    file_name="contract_new.pdf",
                    mime_type="application/pdf",
                    file_size=200,
                    download_status=DownloadStatus.DOWNLOADED,
                    local_path="-1001/10_document_u_new.pdf",
                    is_current=True,
                ),
            ],
            reactions=[],
        )
    ]

    json_data = json.loads(
        build_json_export(messages, period, -1001, MSK, Path("data/media")).decode("utf-8")
    )
    exported_atts = json_data["messages"][0]["attachments"]
    assert len(exported_atts) == 1
    assert exported_atts[0]["file_name"] == "contract_new.pdf"
    assert exported_atts[0]["is_current"] is True

    csv_rows = list(csv.reader(io.StringIO(build_csv_export(messages, MSK).decode("utf-8-sig"))))
    assert csv_rows[1][9] == "-1001/10_document_u_new.pdf"


def test_build_zip_export_packs_actual_media_and_reports_missing(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    chat_dir = media_dir / "-1001"
    chat_dir.mkdir(parents=True)

    actual_file = chat_dir / "42_document_v2.pdf"
    actual_file.write_bytes(b"actual-contract-bytes")
    old_file = chat_dir / "42_document_v1.pdf"
    old_file.write_bytes(b"old-contract-bytes")

    period = Period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )
    messages = [
        ExportedMessage(
            chat_id=-1001,
            chat_title="Договоры",
            message_id=42,
            date=datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc),
            edit_date=None,
            user_id=501,
            username="anna",
            user_full_name="Анна",
            sender_chat_id=None,
            content_type="document",
            text="Актуальный договор",
            reply_to_message_id=None,
            attachments=[
                AttachmentRecord(
                    id=1,
                    file_type="document",
                    file_id="f1",
                    file_unique_id="v1",
                    file_name="old.pdf",
                    mime_type="application/pdf",
                    file_size=18,
                    download_status=DownloadStatus.DOWNLOADED,
                    local_path="-1001/42_document_v1.pdf",
                    is_current=False,
                ),
                AttachmentRecord(
                    id=2,
                    file_type="document",
                    file_id="f2",
                    file_unique_id="v2",
                    file_name="new.pdf",
                    mime_type="application/pdf",
                    file_size=21,
                    download_status=DownloadStatus.DOWNLOADED,
                    local_path="-1001/42_document_v2.pdf",
                    is_current=True,
                ),
                AttachmentRecord(
                    id=3,
                    file_type="document",
                    file_id="f3",
                    file_unique_id="v3",
                    file_name="deleted_on_disk.pdf",
                    mime_type="application/pdf",
                    file_size=50,
                    download_status=DownloadStatus.DOWNLOADED,
                    local_path="-1001/42_document_missing.pdf",
                    is_current=True,
                ),
                AttachmentRecord(
                    id=4,
                    file_type="document",
                    file_id="f4",
                    file_unique_id="v4",
                    file_name="failed.pdf",
                    mime_type="application/pdf",
                    file_size=50,
                    download_status=DownloadStatus.FAILED,
                    local_path=None,
                    is_current=True,
                ),
            ],
            reactions=[],
        )
    ]

    result = build_zip_export(messages, period, -1001, MSK, media_dir)

    assert result.included_files == 1
    assert len(result.missing_files) == 2
    assert result.skipped_files == []

    with zipfile.ZipFile(io.BytesIO(result.content), "r") as archive:
        names = set(archive.namelist())
        assert "messages.json" in names
        assert "messages.csv" in names
        assert "manifest.json" in names
        assert "media/-1001/42_document_v2.pdf" in names
        assert "media/-1001/42_document_v1.pdf" not in names
        assert archive.read("media/-1001/42_document_v2.pdf") == b"actual-contract-bytes"

        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        assert manifest["included_count"] == 1
        assert manifest["missing_count"] == 2
        assert manifest["skipped_count"] == 0


def test_build_zip_export_blocks_path_traversal(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True)
    secret_file = tmp_path / "secret.txt"
    secret_file.write_bytes(b"TOP_SECRET")

    period = Period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )
    malicious_paths = [
        "../secret.txt",
        "..\\secret.txt",
        "-1001/../../secret.txt",
        str(secret_file),
    ]
    attachments = [
        AttachmentRecord(
            id=idx + 1,
            file_type="document",
            file_id=f"f{idx}",
            file_unique_id=f"u{idx}",
            file_name="evil.txt",
            mime_type="text/plain",
            file_size=10,
            download_status=DownloadStatus.DOWNLOADED,
            local_path=bad_path,
            is_current=True,
        )
        for idx, bad_path in enumerate(malicious_paths)
    ]
    messages = [
        ExportedMessage(
            chat_id=-1001,
            chat_title="Тест",
            message_id=99,
            date=datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc),
            edit_date=None,
            user_id=1,
            username="u",
            user_full_name="U",
            sender_chat_id=None,
            content_type="document",
            text="test",
            reply_to_message_id=None,
            attachments=attachments,
            reactions=[],
        )
    ]

    result = build_zip_export(messages, period, -1001, MSK, media_dir)

    assert result.included_files == 0
    assert len(result.skipped_files) == len(malicious_paths)
    with zipfile.ZipFile(io.BytesIO(result.content), "r") as archive:
        assert not any(name.startswith("media/") for name in archive.namelist())
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        assert manifest["skipped_count"] == len(malicious_paths)
        assert all("path traversal" in item["reason"] for item in manifest["skipped_files"])


def test_format_keyboard_contains_zip_button() -> None:
    keyboard = format_keyboard()
    callbacks = [
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    ]
    assert "exp_fmt:json" in callbacks
    assert "exp_fmt:csv" in callbacks
    assert "exp_fmt:zip" in callbacks


async def test_perform_export_zip_end_to_end(repo: Repository, tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    export_dir = tmp_path / "exports"
    (media_dir / "-1001").mkdir(parents=True)
    (media_dir / "-1001" / "1_document_u1.txt").write_bytes(b"hello-archive")

    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Отдел"))
    msg_date = datetime(2026, 12, 19, 11, 0, tzinfo=timezone.utc)
    pk = await repo.save_message(
        MessageData(chat_id=-1001, message_id=1, date=msg_date, content_type="document", text="Файл")
    )
    saved = await repo.upsert_attachments(
        pk,
        [
            AttachmentData(
                file_type="document",
                file_id="f1",
                file_unique_id="u1",
                file_name="note.txt",
                mime_type="text/plain",
                file_size=13,
            )
        ],
    )
    await repo.update_attachment_download(
        saved[0].id,
        status=DownloadStatus.DOWNLOADED,
        local_path="-1001/1_document_u1.txt",
    )

    settings = Settings(
        bot_token="test-token",
        admin_ids=frozenset({100}),
        database_url=make_url("sqlite+aiosqlite:///:memory:"),
        db_echo=False,
        media_dir=media_dir,
        export_dir=export_dir,
        download_media=True,
        max_download_mb=20,
        timezone="Europe/Moscow",
        log_level="INFO",
        log_format="text",
    )
    fake_bot = AsyncMock()
    period = Period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )

    await perform_export(
        bot=fake_bot,
        target_chat_id=100,
        repo=repo,
        settings=settings,
        admin_user=make_user(user_id=100, username="admin"),
        chat_id=-1001,
        period=period,
        fmt="zip",
        command_text="/export -1001 2026-12-19 2026-12-19 zip",
    )

    fake_bot.send_document.assert_awaited_once()
    export_files = list(export_dir.glob("*.zip"))
    assert len(export_files) == 1
    with zipfile.ZipFile(export_files[0], "r") as archive:
        assert "media/-1001/1_document_u1.txt" in archive.namelist()

    interactions = await repo.list_admin_interactions(limit=5)
    assert len(interactions) == 1
    assert interactions[0].status == "success"
    assert interactions[0].params is not None
    assert interactions[0].params["format"] == "zip"
    assert interactions[0].params["included_files"] == 1
