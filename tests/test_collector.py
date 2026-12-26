"""Интеграционные офлайн-тесты сборщика (`collector/handlers.py`)."""

from __future__ import annotations

from datetime import datetime, timezone

from aiogram.types import ReactionTypeEmoji

from collector.handlers import (
    store_chat_member_update,
    store_message,
    store_reaction_update,
)
from db.dto import DownloadStatus
from db.repository import Repository
from tests.helpers import (
    FakeDownloader,
    make_chat,
    make_chat_member_updated,
    make_document,
    make_message,
    make_photo_sizes,
    make_reaction_update,
    make_user,
)


async def test_store_message_with_photo_and_caption_end_to_end(repo: Repository) -> None:
    downloader = FakeDownloader()
    msg = make_message(
        message_id=201,
        chat=make_chat(chat_id=-100500, title="Отдел продаж"),
        from_user=make_user(user_id=3001, first_name="Мария", username="maria"),
        photo=make_photo_sizes(),
        caption="Фото договора",
        date=datetime(2026, 12, 19, 13, 0, tzinfo=timezone.utc),
    )

    pk = await store_message(msg, repo, downloader)
    assert pk > 0
    assert len(downloader.calls) == 1

    exported = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
        chat_id=-100500,
    )
    assert len(exported) == 1
    item = exported[0]
    assert item.chat_title == "Отдел продаж"
    assert item.username == "maria"
    assert item.text == "Фото договора"
    assert len(item.attachments) == 1
    assert item.attachments[0].download_status == DownloadStatus.DOWNLOADED
    assert item.attachments[0].local_path is not None


async def test_store_reaction_update_saves_reactions(repo: Repository) -> None:
    chat = make_chat(chat_id=-100501, title="Маркетинг")
    user = make_user(user_id=3002, first_name="Павел")
    msg = make_message(
        message_id=15,
        chat=chat,
        from_user=user,
        text="Запускаем кампанию",
        date=datetime(2026, 12, 19, 14, 0, tzinfo=timezone.utc),
    )
    await store_message(msg, repo, FakeDownloader())

    reaction_event = make_reaction_update(
        chat=chat,
        message_id=15,
        user=user,
        new_reaction=[ReactionTypeEmoji(emoji="🚀")],
    )
    await store_reaction_update(reaction_event, repo)

    exported = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
        chat_id=-100501,
    )
    assert len(exported[0].reactions) == 1
    assert exported[0].reactions[0].value == "🚀"


async def test_store_chat_member_update_marks_left_chat_inactive(repo: Repository) -> None:
    chat = make_chat(chat_id=-100502, title="Архивный чат")
    event = make_chat_member_updated(chat=chat, new_status="left")

    await store_chat_member_update(event, repo)

    summary = await repo.get_chat(-100502)
    assert summary is not None
    assert summary.is_active is False


async def test_store_edited_message_replaces_attachment_and_skips_old_in_export(
    repo: Repository,
) -> None:
    downloader = FakeDownloader()
    chat = make_chat(chat_id=-100503, title="Договоры")
    user = make_user(user_id=3005, first_name="Елена", username="elena")
    base_date = datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc)

    original = make_message(
        message_id=301,
        chat=chat,
        from_user=user,
        date=base_date,
        document=make_document(
            file_id="fid_old",
            file_unique_id="uniq_old",
            file_name="contract_draft.pdf",
        ),
        caption="Черновик договора",
    )
    pk = await store_message(original, repo, downloader)

    # Редактирование с заменой вложенного файла на новую версию.
    edit_ts = int(datetime(2026, 12, 19, 15, 5, tzinfo=timezone.utc).timestamp())
    edited_media = make_message(
        message_id=301,
        chat=chat,
        from_user=user,
        date=base_date,
        edit_date=edit_ts,
        document=make_document(
            file_id="fid_new",
            file_unique_id="uniq_new",
            file_name="contract_final.pdf",
        ),
        caption="Финальная версия договора",
    )
    pk_after_edit = await store_message(edited_media, repo, downloader, is_edit=True)
    assert pk_after_edit == pk

    # Повторное редактирование только подписи не должно повторно скачивать уже загруженный файл.
    edit_caption_ts = int(datetime(2026, 12, 19, 15, 10, tzinfo=timezone.utc).timestamp())
    edited_caption_only = make_message(
        message_id=301,
        chat=chat,
        from_user=user,
        date=base_date,
        edit_date=edit_caption_ts,
        document=make_document(
            file_id="fid_new_refreshed",
            file_unique_id="uniq_new",
            file_name="contract_final.pdf",
        ),
        caption="Финальная версия договора (подписано)",
    )
    await store_message(edited_caption_only, repo, downloader, is_edit=True)

    assert [call[2] for call in downloader.calls] == ["uniq_old", "uniq_new"]

    all_attachments = await repo.get_message_attachments(pk, include_replaced=True)
    assert [(a.file_unique_id, a.file_name, a.is_current) for a in all_attachments] == [
        ("uniq_old", "contract_draft.pdf", False),
        ("uniq_new", "contract_final.pdf", True),
    ]

    exported = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
        chat_id=-100503,
    )
    assert len(exported) == 1
    assert exported[0].text == "Финальная версия договора (подписано)"
    assert [a.file_name for a in exported[0].attachments] == ["contract_final.pdf"]
