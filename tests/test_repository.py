"""Тесты репозитория базы данных (`db/repository.py`) на SQLite через aiosqlite."""

from __future__ import annotations

from datetime import datetime, timezone

from db.database import Database
from db.dto import (
    AttachmentData,
    ChatData,
    DownloadStatus,
    MessageData,
    ReactionCountData,
    ReactionItem,
    ReactionUpdateData,
    UserData,
)
from db.repository import Repository


async def test_upsert_chat_and_user_are_idempotent(repo: Repository) -> None:
    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Старое имя"))
    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Новое имя"))

    chat = await repo.get_chat(-1001)
    assert chat is not None
    assert chat.title == "Новое имя"
    assert chat.is_active is True
    assert await repo.get_chat(-9999) is None

    await repo.upsert_chat(
        ChatData(id=-1001, type="supergroup", title="Новое имя"),
        is_active=False,
    )
    # Последующий upsert без явного is_active не сбрасывает флаг обратно в True.
    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Обновлено"))
    chat_after = await repo.get_chat(-1001)
    assert chat_after is not None
    assert chat_after.is_active is False

    await repo.upsert_user(UserData(id=10, is_bot=False, first_name="Иван"))
    await repo.upsert_user(UserData(id=10, is_bot=False, first_name="Иван", last_name="Иванов"))


async def test_save_message_edit_and_attachments(repo: Repository) -> None:
    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Чат 1"))
    await repo.upsert_user(UserData(id=10, is_bot=False, first_name="Олег", username="oleg"))

    t1 = datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)
    pk1 = await repo.save_message(
        MessageData(
            chat_id=-1001,
            message_id=50,
            user_id=10,
            date=t1,
            content_type="text",
            text="Черновик",
        )
    )
    t2 = datetime(2026, 12, 19, 9, 5, tzinfo=timezone.utc)
    pk2 = await repo.save_message(
        MessageData(
            chat_id=-1001,
            message_id=50,
            user_id=10,
            date=t1,
            edit_date=t2,
            content_type="text",
            text="Финальный текст",
            is_edited=True,
        )
    )
    assert pk1 == pk2

    att_item = AttachmentData(
        file_type="document",
        file_id="fid_1",
        file_unique_id="uniq_1",
        file_name="plan.txt",
        mime_type="text/plain",
        file_size=123,
    )
    first_records = await repo.upsert_attachments(pk1, [att_item])
    second_records = await repo.upsert_attachments(
        pk1,
        [
            AttachmentData(
                file_type="document",
                file_id="fid_updated",
                file_unique_id="uniq_1",
                file_name="plan.txt",
                mime_type="text/plain",
                file_size=123,
            )
        ],
    )
    assert len(first_records) == 1
    assert len(second_records) == 1
    assert second_records[0].id == first_records[0].id
    assert second_records[0].file_id == "fid_updated"

    await repo.update_attachment_download(
        attachment_id=first_records[0].id,
        status=DownloadStatus.DOWNLOADED,
        local_path="-1001/50_document_uniq_1.txt",
    )

    exported = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
        chat_id=-1001,
    )
    assert len(exported) == 1
    assert exported[0].text == "Финальный текст"
    assert exported[0].edit_date == t2
    assert exported[0].attachments[0].download_status == DownloadStatus.DOWNLOADED
    assert exported[0].attachments[0].local_path == "-1001/50_document_uniq_1.txt"


async def test_reactions_replace_remove_actor_chat_and_anonymous(repo: Repository) -> None:
    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Чат 1"))
    await repo.upsert_user(UserData(id=10, is_bot=False, first_name="Алиса"))
    t = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    await repo.save_message(
        MessageData(chat_id=-1001, message_id=7, user_id=10, date=t, content_type="text", text="Привет")
    )

    # Установка, замена и снятие реакции пользователя.
    await repo.replace_user_reactions(
        ReactionUpdateData(-1001, 7, t, user_id=10, actor_chat_id=None, reactions=[ReactionItem("emoji", "👍")])
    )
    await repo.replace_user_reactions(
        ReactionUpdateData(-1001, 7, t, user_id=10, actor_chat_id=None, reactions=[ReactionItem("emoji", "🔥")])
    )
    # Отдельная реакция от имени канала/чата (actor_chat_id).
    await repo.replace_user_reactions(
        ReactionUpdateData(-1001, 7, t, user_id=None, actor_chat_id=-100999, reactions=[ReactionItem("emoji", "❤️")])
    )
    # Анонимные счётчики заменяются полностью.
    await repo.replace_anonymous_reaction_counts(
        ReactionCountData(-1001, 7, t, reactions=[ReactionItem("emoji", "🎉", count=2)])
    )
    await repo.replace_anonymous_reaction_counts(
        ReactionCountData(-1001, 7, t, reactions=[ReactionItem("emoji", "🎉", count=5)])
    )

    msgs = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )
    reactions = msgs[0].reactions
    assert len(reactions) == 3
    assert any(r.user_id == 10 and r.value == "🔥" and not r.is_anonymous for r in reactions)
    assert any(r.actor_chat_id == -100999 and r.value == "❤️" for r in reactions)
    assert any(r.is_anonymous and r.value == "🎉" and r.count == 5 for r in reactions)

    # Снятие всех реакций пользователя 10 не затрагивает actor_chat и анонимные.
    await repo.replace_user_reactions(
        ReactionUpdateData(-1001, 7, t, user_id=10, actor_chat_id=None, reactions=[])
    )
    msgs_after = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
    )
    assert len(msgs_after[0].reactions) == 2


async def test_period_boundaries_chat_filter_list_chats_and_audit(
    database: Database,
    repo: Repository,
) -> None:
    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Б-чат"))
    await repo.upsert_chat(ChatData(id=-1002, type="group", title="А-чат"))

    t_start = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    t_mid = datetime(2026, 12, 19, 11, 0, tzinfo=timezone.utc)
    t_end = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)

    await repo.save_message(MessageData(-1001, 1, t_start, "text", text="На границе start"))
    await repo.save_message(MessageData(-1001, 2, t_end, "text", text="На границе end"))
    await repo.save_message(MessageData(-1002, 1, t_mid, "text", text="Другой чат"))

    # Полуинтервал [start, end): start включительно, end исключительно.
    all_in_period = await repo.get_messages_for_period(t_start, t_end)
    assert [(m.chat_id, m.message_id) for m in all_in_period] == [(-1001, 1), (-1002, 1)]
    assert all(m.date.tzinfo == timezone.utc for m in all_in_period)

    only_chat1 = await repo.get_messages_for_period(t_start, t_end, chat_id=-1001)
    assert [(m.chat_id, m.message_id) for m in only_chat1] == [(-1001, 1)]

    chats = await repo.list_chats()
    assert [(c.title, c.messages_count) for c in chats] == [("А-чат", 1), ("Б-чат", 2)]

    id1 = await repo.log_admin_interaction(100, "admin", "list_chats", "success", command="/chats")
    id2 = await repo.log_admin_interaction(
        100,
        "admin",
        "export",
        "success",
        command="/export",
        params={"format": "json"},
        messages_count=2,
    )
    history = await repo.list_admin_interactions(limit=10)
    assert [row.id for row in history] == [id2, id1]
    assert history[0].messages_count == 2
    assert history[0].created_at.tzinfo == timezone.utc

    counts = await database.table_counts()
    assert set(counts.keys()) == {
        "chats",
        "users",
        "messages",
        "attachments",
        "reactions",
        "admin_interactions",
    }
    assert counts["messages"] == 3
    assert counts["admin_interactions"] == 2


async def test_replace_attachments_on_edit_preserves_history_and_filters_export(
    repo: Repository,
) -> None:
    await repo.upsert_chat(ChatData(id=-1001, type="supergroup", title="Юристы"))
    t1 = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    pk = await repo.save_message(
        MessageData(-1001, 77, t1, "document", text="Договор v1")
    )

    doc_v1 = AttachmentData(
        file_type="document",
        file_id="fid_v1",
        file_unique_id="uniq_v1",
        file_name="contract_v1.pdf",
        mime_type="application/pdf",
        file_size=1000,
    )
    doc_v2 = AttachmentData(
        file_type="document",
        file_id="fid_v2",
        file_unique_id="uniq_v2",
        file_name="contract_v2.pdf",
        mime_type="application/pdf",
        file_size=1200,
    )

    initial = await repo.upsert_attachments(pk, [doc_v1])
    assert len(initial) == 1
    assert initial[0].is_current is True
    await repo.update_attachment_download(
        initial[0].id,
        status=DownloadStatus.DOWNLOADED,
        local_path="-1001/77_document_uniq_v1.pdf",
    )

    # При редактировании файл заменён на v2: v1 помечается is_current=False, история сохраняется.
    after_edit = await repo.upsert_attachments(pk, [doc_v2], replace_existing=True)
    assert [att.file_unique_id for att in after_edit] == ["uniq_v2"]
    assert after_edit[0].is_current is True

    full_history = await repo.get_message_attachments(pk, include_replaced=True)
    assert [(att.file_unique_id, att.is_current) for att in full_history] == [
        ("uniq_v1", False),
        ("uniq_v2", True),
    ]

    # По умолчанию выгрузка возвращает только актуальное вложение.
    exported_default = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
        chat_id=-1001,
    )
    assert [att.file_unique_id for att in exported_default[0].attachments] == ["uniq_v2"]

    # При явном флаге доступны и заменённые вложения с пометкой is_current=False.
    exported_with_history = await repo.get_messages_for_period(
        start=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
        chat_id=-1001,
        include_replaced_attachments=True,
    )
    assert [
        (att.file_unique_id, att.is_current)
        for att in exported_with_history[0].attachments
    ] == [("uniq_v1", False), ("uniq_v2", True)]

    # Возврат прежнего файла снова делает его актуальным без потери download_status.
    reverted = await repo.upsert_attachments(pk, [doc_v1], replace_existing=True)
    assert len(reverted) == 1
    assert reverted[0].file_unique_id == "uniq_v1"
    assert reverted[0].is_current is True
    assert reverted[0].download_status == DownloadStatus.DOWNLOADED


async def test_create_tables_adds_is_current_to_legacy_attachments_table(tmp_path) -> None:
    from sqlalchemy import inspect, text

    db_path = (tmp_path / "legacy.db").as_posix()
    legacy_db = Database(f"sqlite+aiosqlite:///{db_path}")
    try:
        async with legacy_db.engine.begin() as conn:
            await conn.execute(
                text(
                    "CREATE TABLE attachments ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "message_pk INTEGER NOT NULL, "
                    "file_type VARCHAR(32) NOT NULL, "
                    "file_id VARCHAR(255) NOT NULL, "
                    "file_unique_id VARCHAR(128) NOT NULL, "
                    "download_status VARCHAR(32) NOT NULL DEFAULT 'pending'"
                    ")"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO attachments (message_pk, file_type, file_id, file_unique_id) "
                    "VALUES (1, 'document', 'f1', 'u1')"
                )
            )

        await legacy_db.create_tables()

        async with legacy_db.engine.connect() as conn:
            columns = await conn.run_sync(
                lambda sync_conn: {
                    col["name"] for col in inspect(sync_conn).get_columns("attachments")
                }
            )
            assert "is_current" in columns
            value = (
                await conn.execute(text("SELECT is_current FROM attachments WHERE id = 1"))
            ).scalar_one()
            assert bool(value) is True
    finally:
        await legacy_db.dispose()
