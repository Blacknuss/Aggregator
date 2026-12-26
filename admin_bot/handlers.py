"""Команды и FSM-сценарий выгрузки для администраторов в личном чате с ботом.

Все ответы отправляются обычным текстом (без HTML/Markdown parse_mode), чтобы
названия корпоративных чатов и имена пользователей с произвольными спецсимволами
не вызывали ошибок форматирования Telegram API.
"""

from __future__ import annotations

import logging
from collections.abc import Collection
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message, User as TgUser

from admin_bot.access import AdminAccessMiddleware
from admin_bot.exporter import (
    build_csv_export,
    build_json_export,
    build_zip_export,
    make_export_filename,
)
from admin_bot.keyboards import chats_keyboard, format_keyboard, period_keyboard
from admin_bot.periods import Period, PeriodError, last_days, parse_period, parse_period_text
from core.config import Settings
from db.repository import Repository

logger = logging.getLogger(__name__)

# Ограничение облачного Telegram Bot API на отправку документов ботом.
MAX_TELEGRAM_UPLOAD_BYTES = 50 * 1024 * 1024
SUPPORTED_EXPORT_FORMATS = frozenset({"json", "csv", "zip"})

_HELP_TEXT = (
    "Сборщик корпоративных переписок в Telegram — интерфейс администратора.\n\n"
    "Доступные команды:\n"
    "/chats — список подключённых чатов и количество сообщений\n"
    "/export — интерактивная выгрузка переписки (по кнопкам)\n"
    "/export <chat_id|all> <от> <до> [json|csv|zip] — быстрая выгрузка одной командой\n"
    "/history — последние 10 записей журнала обращений администраторов\n"
    "/cancel — отменить текущий сценарий выгрузки\n"
    "/help — показать эту справку\n\n"
    "Форматы выгрузки:\n"
    "• json — сообщения, реакции и метаданные вложений\n"
    "• csv — таблица UTF-8 BOM для Excel\n"
    "• zip — архив с JSON, CSV, актуальными файлами вложений и manifest.json\n\n"
    "Поддерживаемые форматы дат (без пробелов):\n"
    "• ГГГГ-ММ-ДД (например, 2026-12-19)\n"
    "• ДД.ММ.ГГГГ (например, 19.12.2026)\n"
    "• ГГГГ-ММ-ДДTЧЧ:ММ (например, 2026-12-19T14:30)\n\n"
    "Пример команды:\n"
    "/export all 2026-12-01 2026-12-19 zip"
)

_EXPORT_USAGE_TEXT = (
    "Неверный формат команды /export.\n"
    "Использование:\n"
    "• /export — выбрать чат, период и формат кнопками\n"
    "• /export <chat_id|all> <от> <до> [json|csv|zip]\n\n"
    "Пример: /export -1001234567890 2026-12-01 2026-12-19 zip"
)


class ExportStates(StatesGroup):
    """Шаги интерактивного сценария выгрузки истории переписок."""

    choosing_chat = State()
    choosing_period = State()
    choosing_format = State()


async def perform_export(
    bot: Bot,
    target_chat_id: int,
    repo: Repository,
    settings: Settings,
    admin_user: TgUser | None,
    chat_id: int | None,
    period: Period,
    fmt: str,
    command_text: str | None = None,
) -> None:
    """Выполняет выборку истории за период, сохраняет файл и отправляет его админу.

    Для отправки сообщений всегда используется `bot.send_*` по `target_chat_id`,
    чтобы не зависеть от доступности `callback.message` (`InaccessibleMessage`).
    """
    admin_user_id = admin_user.id if admin_user is not None else None
    admin_username = admin_user.username if admin_user is not None else None
    fmt_norm = fmt.strip().lower()
    params: dict[str, object] = {
        "chat_id": chat_id,
        "period_start": period.start.isoformat(),
        "period_end": period.end.isoformat(),
        "format": fmt_norm,
    }

    try:
        if fmt_norm not in SUPPORTED_EXPORT_FORMATS:
            await bot.send_message(
                target_chat_id,
                f"Неподдерживаемый формат '{fmt}'. Допустимые форматы: json, csv, zip.",
            )
            return

        if chat_id is not None:
            chat_summary = await repo.get_chat(chat_id)
            if chat_summary is None:
                await repo.log_admin_interaction(
                    admin_user_id=admin_user_id,
                    admin_username=admin_username,
                    action="export",
                    status="error",
                    command=command_text,
                    params=params,
                    details=f"Чат {chat_id} не найден в базе",
                )
                await bot.send_message(
                    target_chat_id,
                    f"Чат с ID {chat_id} не найден в базе данных. "
                    "Проверьте список доступных чатов командой /chats.",
                )
                return

        messages = await repo.get_messages_for_period(
            start=period.start,
            end=period.end,
            chat_id=chat_id,
        )

        if not messages:
            await repo.log_admin_interaction(
                admin_user_id=admin_user_id,
                admin_username=admin_username,
                action="export",
                status="empty",
                command=command_text,
                params=params,
                messages_count=0,
                details="Сообщений за указанный период не найдено",
            )
            await bot.send_message(
                target_chat_id,
                f"За период {period.describe(settings.tz)} сообщений не найдено.",
            )
            return

        extra_summary_lines: list[str] = []
        if fmt_norm == "json":
            payload = build_json_export(
                messages=messages,
                period=period,
                chat_id=chat_id,
                tz=settings.tz,
                media_dir=settings.media_dir,
            )
        elif fmt_norm == "csv":
            payload = build_csv_export(messages=messages, tz=settings.tz)
        else:
            zip_result = build_zip_export(
                messages=messages,
                period=period,
                chat_id=chat_id,
                tz=settings.tz,
                media_dir=settings.media_dir,
            )
            payload = zip_result.content
            params["included_files"] = zip_result.included_files
            params["missing_files"] = len(zip_result.missing_files)
            params["skipped_files"] = len(zip_result.skipped_files)
            extra_summary_lines.append(f"Файлов в архиве: {zip_result.included_files}")
            issues_count = len(zip_result.missing_files) + len(zip_result.skipped_files)
            if issues_count > 0:
                extra_summary_lines.append(
                    f"Пропущено/отсутствует файлов: {issues_count} (подробности в manifest.json)"
                )

        filename = make_export_filename(chat_id=chat_id, period=period, fmt=fmt_norm)
        settings.export_dir.mkdir(parents=True, exist_ok=True)
        export_path = settings.export_dir / filename
        export_path.write_bytes(payload)
        params["file"] = filename

        chat_label = str(chat_id) if chat_id is not None else "все чаты"
        summary_lines = [
            "Выгрузка готова.",
            f"Чат: {chat_label}",
            f"Период: {period.describe(settings.tz)}",
            f"Сообщений: {len(messages)}",
            f"Формат: {fmt_norm.upper()}",
            *extra_summary_lines,
        ]
        summary_text = "\n".join(summary_lines)

        if len(payload) <= MAX_TELEGRAM_UPLOAD_BYTES:
            await bot.send_document(
                chat_id=target_chat_id,
                document=FSInputFile(export_path, filename=filename),
                caption=summary_text,
            )
        else:
            await bot.send_message(
                target_chat_id,
                f"{summary_text}\n\n"
                "Файл превышает ограничение Telegram Bot API на отправку (50 МБ) "
                f"и сохранён локально на сервере: {export_path}",
            )

        await repo.log_admin_interaction(
            admin_user_id=admin_user_id,
            admin_username=admin_username,
            action="export",
            status="success",
            command=command_text,
            params=params,
            messages_count=len(messages),
        )
        logger.info(
            "Выгрузка истории выполнена",
            extra={
                "admin_user_id": admin_user_id,
                "chat_id": chat_id,
                "format": fmt_norm,
                "messages_count": len(messages),
                "file": filename,
            },
        )
    except Exception as exc:
        logger.exception(
            "Ошибка при выполнении выгрузки",
            extra={"admin_user_id": admin_user_id, "chat_id": chat_id},
        )
        try:
            await repo.log_admin_interaction(
                admin_user_id=admin_user_id,
                admin_username=admin_username,
                action="export",
                status="error",
                command=command_text,
                params=params,
                details=f"{type(exc).__name__}: {exc}",
            )
        except Exception:
            logger.exception("Не удалось записать ошибку выгрузки в admin_interactions")

        await bot.send_message(
            target_chat_id,
            "Ошибка выгрузки. Подробности записаны в журнал сервера.",
        )


def create_admin_router(admin_ids: Collection[int]) -> Router:
    """Создаёт роутер интерфейса администратора с жёсткой проверкой `ADMIN_IDS`."""
    router = Router(name="admin")

    # Интерфейс администратора работает только в личном чате с ботом.
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

    # Важно: INNER middleware (не outer), чтобы не затрагивать групповые чаты.
    access_middleware = AdminAccessMiddleware(admin_ids)
    router.message.middleware(access_middleware)
    router.callback_query.middleware(access_middleware)

    # 1. Команды

    @router.message(CommandStart())
    @router.message(Command("help"))
    async def cmd_help(message: Message, state: FSMContext, repo: Repository) -> None:
        await state.clear()
        await repo.log_admin_interaction(
            admin_user_id=message.from_user.id if message.from_user else None,
            admin_username=message.from_user.username if message.from_user else None,
            action="help",
            status="success",
            command=message.text,
        )
        await message.answer(_HELP_TEXT)

    @router.message(Command("cancel"))
    async def cmd_cancel(message: Message, state: FSMContext) -> None:
        current_state = await state.get_state()
        await state.clear()
        if current_state is None:
            await message.answer("Активный сценарий выгрузки не запущен.")
        else:
            await message.answer("Сценарий выгрузки отменён.")

    @router.message(Command("chats"))
    async def cmd_chats(message: Message, repo: Repository) -> None:
        chats = await repo.list_chats()
        await repo.log_admin_interaction(
            admin_user_id=message.from_user.id if message.from_user else None,
            admin_username=message.from_user.username if message.from_user else None,
            action="list_chats",
            status="success",
            command=message.text,
            details=f"Найдено чатов: {len(chats)}",
        )

        if not chats:
            await message.answer(
                "Пока нет ни одного сохранённого чата.\n"
                "Добавьте бота в корпоративную группу (отключите Privacy Mode в "
                "@BotFather или назначьте бота администратором) и отправьте там "
                "сообщение."
            )
            return

        lines = ["Подключённые чаты:"]
        for chat in chats:
            marker = "🟢" if chat.is_active else "⚪"
            title = chat.title or chat.username or "(без названия)"
            lines.append(
                f"{marker} {chat.id} | {title} | {chat.type} | сообщений: {chat.messages_count}"
            )
        await message.answer("\n".join(lines))

    @router.message(Command("history"))
    async def cmd_history(
        message: Message,
        repo: Repository,
        settings: Settings,
    ) -> None:
        records = await repo.list_admin_interactions(limit=10)
        await repo.log_admin_interaction(
            admin_user_id=message.from_user.id if message.from_user else None,
            admin_username=message.from_user.username if message.from_user else None,
            action="view_history",
            status="success",
            command=message.text,
        )

        if not records:
            await message.answer("Журнал обращений администраторов пока пуст.")
            return

        lines = ["Последние записи журнала (admin_interactions):"]
        for item in records:
            when = item.created_at.astimezone(settings.tz).strftime("%d.%m.%Y %H:%M:%S")
            who = f"@{item.admin_username}" if item.admin_username else str(item.admin_user_id)
            extra_parts = []
            if item.messages_count is not None:
                extra_parts.append(f"сообщений: {item.messages_count}")
            if item.details:
                extra_parts.append(item.details)
            suffix = f" ({'; '.join(extra_parts)})" if extra_parts else ""
            lines.append(f"• {when} | {who} | {item.action} [{item.status}]{suffix}")

        await message.answer("\n".join(lines))

    @router.message(Command("export"))
    async def cmd_export(
        message: Message,
        command: CommandObject,
        state: FSMContext,
        bot: Bot,
        repo: Repository,
        settings: Settings,
    ) -> None:
        await state.clear()
        raw_args = (command.args or "").strip()

        if not raw_args:
            chats = await repo.list_chats()
            await state.set_state(ExportStates.choosing_chat)
            await message.answer(
                "Шаг 1/3. Выберите чат для выгрузки:",
                reply_markup=chats_keyboard(chats),
            )
            return

        parts = raw_args.split()
        if len(parts) not in (3, 4):
            await message.answer(_EXPORT_USAGE_TEXT)
            return

        chat_token, start_token, end_token = parts[0], parts[1], parts[2]
        fmt_token = parts[3].lower() if len(parts) == 4 else "json"

        if chat_token.lower() == "all":
            chat_id: int | None = None
        else:
            try:
                chat_id = int(chat_token)
            except ValueError:
                await message.answer(
                    f"Некорректный chat_id '{chat_token}'. Укажите число или 'all'.\n\n"
                    f"{_EXPORT_USAGE_TEXT}"
                )
                return

        if fmt_token not in SUPPORTED_EXPORT_FORMATS:
            await message.answer(
                f"Неверный формат '{fmt_token}'. Укажите json, csv или zip.\n\n"
                f"{_EXPORT_USAGE_TEXT}"
            )
            return

        try:
            period = parse_period(start_token, end_token, settings.tz)
        except PeriodError as exc:
            await message.answer(f"Ошибка в датах периода: {exc}\n\n{_EXPORT_USAGE_TEXT}")
            return

        await perform_export(
            bot=bot,
            target_chat_id=message.chat.id,
            repo=repo,
            settings=settings,
            admin_user=message.from_user,
            chat_id=chat_id,
            period=period,
            fmt=fmt_token,
            command_text=message.text,
        )

    # 2. Callback-кнопки и шаги FSM

    @router.callback_query(F.data == "exp_cancel")
    async def cb_cancel(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        await callback.answer("Отменено")
        target_chat_id = (
            callback.message.chat.id
            if callback.message is not None
            else callback.from_user.id
        )
        await bot.send_message(target_chat_id, "Сценарий выгрузки отменён.")

    @router.callback_query(ExportStates.choosing_chat, F.data.startswith("exp_chat:"))
    async def cb_choose_chat(
        callback: CallbackQuery,
        state: FSMContext,
        bot: Bot,
    ) -> None:
        raw_value = (callback.data or "").split(":", 1)[1]
        chat_id: int | None = None if raw_value == "all" else int(raw_value)
        await state.update_data(chat_id=chat_id)
        await state.set_state(ExportStates.choosing_period)
        await callback.answer()

        target_chat_id = (
            callback.message.chat.id
            if callback.message is not None
            else callback.from_user.id
        )
        await bot.send_message(
            target_chat_id,
            "Шаг 2/3. Выберите готовый период кнопкой или отправьте даты текстом:\n"
            "• один день: 2026-12-19\n"
            "• диапазон: 2026-12-01 2026-12-19\n"
            "• с точным временем: 2026-12-19T09:00 2026-12-19T18:00",
            reply_markup=period_keyboard(),
        )

    @router.callback_query(ExportStates.choosing_period, F.data.startswith("exp_period:"))
    async def cb_choose_period(
        callback: CallbackQuery,
        state: FSMContext,
        bot: Bot,
        settings: Settings,
    ) -> None:
        raw_days = (callback.data or "").split(":", 1)[1]
        period = last_days(int(raw_days), settings.tz)
        await state.update_data(
            start=period.start.isoformat(),
            end=period.end.isoformat(),
        )
        await state.set_state(ExportStates.choosing_format)
        await callback.answer()

        target_chat_id = (
            callback.message.chat.id
            if callback.message is not None
            else callback.from_user.id
        )
        await bot.send_message(
            target_chat_id,
            f"Шаг 3/3. Выбран период: {period.describe(settings.tz)}.\n"
            "Выберите формат файла выгрузки:",
            reply_markup=format_keyboard(),
        )

    @router.message(ExportStates.choosing_period)
    async def msg_enter_period(
        message: Message,
        state: FSMContext,
        settings: Settings,
    ) -> None:
        text = (message.text or "").strip()
        try:
            period = parse_period_text(text, settings.tz)
        except PeriodError as exc:
            await message.answer(
                f"{exc}\nПопробуйте снова или нажмите кнопку выбора периода (/cancel для отмены)."
            )
            return

        await state.update_data(
            start=period.start.isoformat(),
            end=period.end.isoformat(),
        )
        await state.set_state(ExportStates.choosing_format)
        await message.answer(
            f"Шаг 3/3. Выбран период: {period.describe(settings.tz)}.\n"
            "Выберите формат файла выгрузки:",
            reply_markup=format_keyboard(),
        )

    @router.callback_query(ExportStates.choosing_format, F.data.startswith("exp_fmt:"))
    async def cb_choose_format(
        callback: CallbackQuery,
        state: FSMContext,
        bot: Bot,
        repo: Repository,
        settings: Settings,
    ) -> None:
        fmt = (callback.data or "").split(":", 1)[1]
        data = await state.get_data()
        await state.clear()

        if "start" not in data or "end" not in data:
            await callback.answer("Сессия выбора устарела. Запустите /export заново.", show_alert=True)
            return

        await callback.answer("Формирую выгрузку...")
        period = Period(
            start=datetime.fromisoformat(data["start"]),
            end=datetime.fromisoformat(data["end"]),
        )
        target_chat_id = (
            callback.message.chat.id
            if callback.message is not None
            else callback.from_user.id
        )

        await perform_export(
            bot=bot,
            target_chat_id=target_chat_id,
            repo=repo,
            settings=settings,
            admin_user=callback.from_user,
            chat_id=data.get("chat_id"),
            period=period,
            fmt=fmt,
            command_text="/export (интерактивно)",
        )

    @router.callback_query()
    async def cb_stale(callback: CallbackQuery) -> None:
        await callback.answer(
            "Сессия выбора устарела. Запустите /export заново.",
            show_alert=True,
        )

    # 3. Fallback для неизвестных сообщений в личном чате

    @router.message()
    async def on_unknown_private_message(message: Message) -> None:
        await message.answer(
            "Неизвестная команда. Отправьте /help для просмотра доступных команд."
        )

    return router
