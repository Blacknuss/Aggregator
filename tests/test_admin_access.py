"""Тесты контроля прав доступа администраторов (`admin_bot/access.py`)."""

from __future__ import annotations

from unittest.mock import AsyncMock

from aiogram.types import CallbackQuery, Message

from admin_bot.access import AdminAccessMiddleware, DENIED_TEXT, is_admin
from db.repository import Repository
from tests.helpers import make_user


def test_is_admin_checks_membership() -> None:
    admins = frozenset({100, 200})
    assert is_admin(None, admins) is False
    assert is_admin(999, admins) is False
    assert is_admin(100, admins) is True


async def test_middleware_allows_admin_message(repo: Repository) -> None:
    middleware = AdminAccessMiddleware(admin_ids={100})
    handler = AsyncMock(return_value="ok")
    event = AsyncMock(spec=Message)
    event.answer = AsyncMock()
    event.text = "/chats"
    admin = make_user(user_id=100, username="boss")

    result = await middleware(handler, event, {"event_from_user": admin, "repo": repo})

    assert result == "ok"
    handler.assert_awaited_once()
    event.answer.assert_not_awaited()
    assert await repo.list_admin_interactions() == []


async def test_middleware_denies_non_admin_message_and_logs(repo: Repository) -> None:
    middleware = AdminAccessMiddleware(admin_ids={100})
    handler = AsyncMock(return_value="should-not-run")
    event = AsyncMock(spec=Message)
    event.answer = AsyncMock()
    event.text = "/export"
    stranger = make_user(user_id=777, username="intruder")

    result = await middleware(handler, event, {"event_from_user": stranger, "repo": repo})

    assert result is None
    handler.assert_not_awaited()
    event.answer.assert_awaited_once_with(DENIED_TEXT)

    logs = await repo.list_admin_interactions()
    assert len(logs) == 1
    assert logs[0].admin_user_id == 777
    assert logs[0].admin_username == "intruder"
    assert logs[0].action == "access_denied"
    assert logs[0].status == "denied"
    assert logs[0].command == "/export"


async def test_middleware_denies_non_admin_callback_with_alert(repo: Repository) -> None:
    middleware = AdminAccessMiddleware(admin_ids={100})
    handler = AsyncMock()
    event = AsyncMock(spec=CallbackQuery)
    event.answer = AsyncMock()
    event.data = "exp_chat:all"
    stranger = make_user(user_id=888, username="guest")

    result = await middleware(handler, event, {"event_from_user": stranger, "repo": repo})

    assert result is None
    handler.assert_not_awaited()
    event.answer.assert_awaited_once_with(DENIED_TEXT, show_alert=True)

    logs = await repo.list_admin_interactions()
    assert len(logs) == 1
    assert logs[0].action == "access_denied"
    assert logs[0].command == "exp_chat:all"
