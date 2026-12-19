"""Тесты загрузки медиафайлов (`collector/media.py`)."""

from __future__ import annotations

from pathlib import Path

from collector.media import MediaDownloader, build_file_path, guess_extension
from db.dto import AttachmentRecord, DownloadStatus
from tests.helpers import FakeBot


def _make_attachment_record(
    *,
    file_type: str = "document",
    file_name: str | None = "spec.pdf",
    mime_type: str | None = "application/pdf",
    file_size: int | None = 1024,
) -> AttachmentRecord:
    return AttachmentRecord(
        id=1,
        file_type=file_type,
        file_id="tg_file_id",
        file_unique_id="uniq_42",
        file_name=file_name,
        mime_type=mime_type,
        file_size=file_size,
        download_status=DownloadStatus.PENDING,
        local_path=None,
    )


def test_guess_extension_and_build_file_path(tmp_path: Path) -> None:
    doc = _make_attachment_record(file_name="contract.PDF")
    assert guess_extension(doc) == ".pdf"

    photo = _make_attachment_record(file_type="photo", file_name=None, mime_type=None)
    assert guess_extension(photo) == ".jpg"

    path = build_file_path(tmp_path, chat_id=-1001, message_id=77, attachment=doc)
    assert path == tmp_path / "-1001" / "77_document_uniq_42.pdf"


async def test_downloader_disabled_skips_download(tmp_path: Path) -> None:
    bot = FakeBot()
    downloader = MediaDownloader(bot=bot, media_dir=tmp_path, enabled=False)
    att = _make_attachment_record()

    result = await downloader.download(att, chat_id=-1001, message_id=1)

    assert result.status == DownloadStatus.DISABLED
    assert result.local_path is None
    assert bot.download_calls == []


async def test_downloader_too_large_skips_bot_call(tmp_path: Path) -> None:
    bot = FakeBot()
    downloader = MediaDownloader(
        bot=bot,
        media_dir=tmp_path,
        enabled=True,
        max_size_bytes=500,
    )
    att = _make_attachment_record(file_size=1000)

    result = await downloader.download(att, chat_id=-1001, message_id=2)

    assert result.status == DownloadStatus.TOO_LARGE
    assert result.error is not None
    assert bot.download_calls == []


async def test_downloader_saves_file_and_returns_relative_path(tmp_path: Path) -> None:
    bot = FakeBot(payload=b"pdf-binary-content")
    downloader = MediaDownloader(
        bot=bot,
        media_dir=tmp_path,
        enabled=True,
        max_size_bytes=10_000,
    )
    att = _make_attachment_record(file_size=18)

    result = await downloader.download(att, chat_id=-1001, message_id=3)

    assert result.status == DownloadStatus.DOWNLOADED
    assert result.local_path == "-1001/3_document_uniq_42.pdf"
    saved_file = tmp_path / "-1001" / "3_document_uniq_42.pdf"
    assert saved_file.read_bytes() == b"pdf-binary-content"
