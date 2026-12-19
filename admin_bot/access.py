"""Контроль прав доступа администраторов по списку `ADMIN_IDS`.

Middleware `AdminAccessMiddleware` должна подключаться исключительно как INNER
middleware (`router.message.middleware(...)`, `router.callback_query.middleware(...)`)
к роутеру личных сообщений администратора. Подключение как outer middleware
недопустимо, иначе оно могло бы перехватывать групповые апдейты до передачи
в модуль `collector`.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Collection
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

logger = logging.getLogger(__name__)

DENIED_TEXT = (
    "Доступ запрещён. Интерфейс администратора доступен только пользователям "
    "из списка ADMIN_IDS."
)


def is_admin(user_id: int | None, admin_ids: Collection[int]) -> bool:
    """Проверяет, входит ли пользователь в список разрешённых администраторов."""
    if user_id is None:
        return False
    return user_id in admin_ids


class AdminAccessMiddleware(BaseMiddleware):
    """Блокирует обращения неавторизованных пользователей и пишет аудит в БД."""

    def __init__(self, admin_ids: Collection[int]) -> None:
        super().__init__()
        self._admin_ids = frozenset(admin_ids)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user") or getattr(event, "from_user", None)
        user_id = user.id if user is not None else None
        username = user.username if user is not None else None

        if is_admin(user_id, self._admin_ids):
            return await handler(event, data)

        command_text = self._extract_command(event)
        logger.warning(
            "Отказ в доступе к интерфейсу администратора",
            extra={
                "user_id": user_id,
                "username": username,
                "command": command_text,
            },
        )

        repo = data.get("repo")
        if repo is not None:
            try:
                await repo.log_admin_interaction(
                    admin_user_id=user_id,
                    admin_username=username,
                    action="access_denied",
                    status="denied",
                    command=command_text,
                    details="Пользователь не входит в ADMIN_IDS",
                )
            except Exception:
                logger.exception(
                    "Не удалось записать отказ доступа в admin_interactions",
                    extra={"user_id": user_id},
                )

        if isinstance(event, CallbackQuery):
            await event.answer(DENIED_TEXT, show_alert=True)
        elif isinstance(event, Message) or hasattr(event, "answer"):
            await event.answer(DENIED_TEXT)

        return None

    @staticmethod
    def _extract_command(event: TelegramObject) -> str | None:
        if isinstance(event, CallbackQuery):
            return event.data
        if isinstance(event, Message):
            return event.text or event.caption
        return None
