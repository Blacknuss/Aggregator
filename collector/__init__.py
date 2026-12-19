"""Модуль сбора корпоративных переписок через Telegram Bot API (`aiogram` v3).

В проекте используется исключительно официальный Telegram Bot API — без заглушек
под MTProto/TDLib (пользовательские клиенты требуют отдельный аккаунт/номер телефона
и выходят за рамки архитектуры бота).

Ограничения Telegram Bot API, учитываемые в реализации:
1. Нет ретроспективной истории: бот получает только сообщения, отправленные
   после его добавления в чат. Если приложение было выключено, Telegram хранит
   недоставленные апдейты не более 24 часов.
2. Privacy Mode (режим приватности): по умолчанию в группах и супергруппах бот
   видит только команды, ответы на свои сообщения и служебные события. Чтобы
   собирать всю переписку, нужно отключить режим в @BotFather (`/setprivacy` ->
   Disable) и переподключить бота в чат, либо выдать ему права администратора.
3. Сообщения других ботов: Telegram не доставляет одному боту сообщения,
   отправленные другими ботами в группах.
4. Реакции (`message_reaction` и `message_reaction_count`):
   - приходят только если бот назначен администратором чата;
   - по умолчанию НЕ включены в `getUpdates` — их необходимо явно передавать в
     `allowed_updates`;
   - неанонимные реакции приходят полным новым списком для пользователя
     (`message_reaction`), а анонимные (в каналах и чатах со скрытыми реакциями) —
     только агрегированными счётчиками (`message_reaction_count`) с задержкой.
5. Ограничения на размер файлов: облачный Bot API позволяет скачивать файлы
   через `getFile` размером до 20 МБ и отправлять документы ботом до 50 МБ.
6. Каналы: бот должен быть администратором канала; посты приходят как
   `channel_post` и обычно не имеют `from_user`.
7. Удаление сообщений: Bot API не отправляет уведомлений об удалении сообщений.
8. Миграция группы в супергруппу: при преобразовании обычной группы в супергруппу
   изменяется `chat_id` (сохраняется служебное сообщение миграции).
9. Один токен — один потребитель `getUpdates`: одновременно не должно работать
   несколько экземпляров polling или активный webhook (при старте webhook
   сбрасывается через `delete_webhook(drop_pending_updates=False)`).
"""

from collector.handlers import (
    create_collector_router,
    store_chat_member_update,
    store_message,
    store_reaction_count_update,
    store_reaction_update,
)
from collector.media import DownloadResult, MediaDownloader, build_file_path, guess_extension

__all__ = [
    "DownloadResult",
    "MediaDownloader",
    "build_file_path",
    "create_collector_router",
    "guess_extension",
    "store_chat_member_update",
    "store_message",
    "store_reaction_count_update",
    "store_reaction_update",
]
