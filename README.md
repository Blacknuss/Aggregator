Сборщик корпоративных переписок в Telegram

Система автоматического сбора корпоративных переписок из групп, супергрупп и каналов Telegram с сохранением текста, документов, изображений и реакций в PostgreSQL, а также встроенным интерфейсом администратора для выгрузки истории за выбранный период.

Репозиторий проекта: [https://github.com/Blacknuss/Aggregator](https://github.com/Blacknuss/Aggregator)

```powershell
git clone https://github.com/Blacknuss/Aggregator.git

```

Проект реализован исключительно на официальном Telegram Bot API с использованием aiogram v3. Заглушки, пустые адаптеры или обёртки под MTProto/TDLib намеренно не добавлялись: клиенты на базе MTProto/TDLib требуют отдельный пользовательский аккаунт Telegram с номером телефона и хранением пользовательской сессии.

Ограничения Telegram Bot API

При эксплуатации бота необходимо учитывать следующие особенности Bot API:

1. Бот видит только те сообщения, которые были отправлены после его добавления в чат. Если приложение было выключено, серверы Telegram хранят недоставленные обновления не более 24 часов.
2. По умолчанию бот в группе получает только команды, ответы на свои сообщения и служебные события. Чтобы бот видел всю переписку, нужно отключить режим приватности в @BotFather и заново добавить бота в чат, либо назначить бота администратором чата.
3. Telegram Bot API не доставляет одному боту сообщения, отправленные другими ботами в группах.
4. События реакций приходят только если бот назначен администратором чата. По умолчанию Telegram не присылает реакции в getUpdates — они явно включены в ALLOWED_UPDATES в core/app.py. Для неанонимных реакций Telegram присылает полный новый список реакций пользователя, а для анонимных в каналах и чатах со скрытыми реакциями — только агрегированные счётчики с небольшой задержкой. Реакция может прийти на старое сообщение, отправленное до добавления бота, поэтому в таблице reactions поле message_id хранится без внешнего ключа на messages.
5. Облачный Bot API позволяет скачивать файлы через getFile размером до 20 МБ и отправлять документы ботом размером до 50 МБ. Если файл больше лимита скачивания, его метаданные всё равно сохраняются в БД со статусом too_large. При временных сетевых ошибках скачивание повторяется до 3 раз с экспоненциальной паузой; при исчерпании попыток сохраняется статус failed.
6. Для сбора публикаций из канала бот должен быть его администратором; посты приходят как channel_post и обычно не имеют автора.
7. Bot API не присылает уведомлений об удалении сообщений пользователями. При редактировании текста и смене реакций в БД обновляется текущее состояние; при замене медиафайла старое вложение остаётся в таблице attachments с флагом is_current = false и не дублируется в выгрузках по умолчанию.
8. При преобразовании обычной группы в супергруппу меняется chat_id; служебное сообщение о миграции сохраняется в БД.
9. Нельзя запускать одновременно несколько экземпляров бота с одним BOT_TOKEN или параллельно использовать webhook; при старте webhook сбрасывается без потери апдейтов.

Архитектура

Проект разделён на четыре независимых модуля, соединённых в единой точке входа main.py / core/app.py:

```mermaid
flowchart LR
    TG["Telegram Bot API"] --> DP["aiogram Dispatcher (core/app.py)"]
    DP -->|"личные сообщения (PRIVATE)"| ADMIN["admin_bot (доступ ADMIN_IDS, /chats, /export, /history)"]
    DP -->|"группы, супергруппы, каналы, реакции"| COLL["collector (нормализация и загрузка медиа)"]
    COLL --> REPO["db.Repository (SQLAlchemy 2.x async)"]
    ADMIN --> REPO
    REPO --> PG[("PostgreSQL (tg_aggregator)")]
    COLL -->|"скачивание вложений"| MEDIA["MEDIA_DIR (data/media)"]
    ADMIN -->|"JSON / CSV / ZIP выгрузки"| EXPORTS["EXPORT_DIR (data/exports)"]

```

Дерево файлов

```text
tg-aggregator/
├── main.py                     # Точка входа (--check-db, запуск бота, graceful shutdown)
├── requirements.txt            # Все зависимости проекта и тестов
├── pytest.ini                  # Настройки pytest и pytest-asyncio
├── .env.example                # Шаблон переменных окружения с описанием
├── .gitignore                  # Исключения для Git (.env, медиа, дампы, .venv и др.)
├── README.md                   # Документация проекта
├── core/
│   ├── __init__.py
│   ├── config.py               # load_env() (обёртка load_dotenv), Settings, валидация
│   ├── logging_setup.py        # Структурированное логирование (text / json)
│   └── app.py                  # ALLOWED_UPDATES, build_dispatcher(), run(), check_database()
├── db/
│   ├── __init__.py
│   ├── dto.py                  # Dataclass-DTO и DownloadStatus
│   ├── models.py               # 6 ORM-моделей SQLAlchemy 2.x
│   ├── database.py             # AsyncEngine, create_tables(), ping(), table_counts()
│   └── repository.py           # Функции доступа к БД (upsert, выборки, журнал аудита)
├── collector/
│   ├── __init__.py             # Описание ограничений Bot API
│   ├── normalizer.py           # Чистая нормализация событий aiogram -> DTO
│   ├── media.py                # Скачивание файлов в MEDIA_DIR
│   └── handlers.py             # Логика сохранения и роутер сбора
├── admin_bot/
│   ├── __init__.py
│   ├── access.py               # Проверка ADMIN_IDS и inner middleware с аудитом отказов
│   ├── periods.py              # Разбор дат и временных диапазонов
│   ├── exporter.py             # Генерация JSON, CSV (UTF-8 BOM) и ZIP-архива с медиа
│   ├── keyboards.py            # Inline-клавиатуры интерактивной выгрузки
│   └── handlers.py             # Команды администратора и FSM-сценарий выгрузки
└── tests/                      # Офлайн-тесты pytest (SQLite через aiosqlite)

```

База данных PostgreSQL + SQLAlchemy 2.x

В качестве СУБД используется PostgreSQL, а для работы с ней — SQLAlchemy 2.x в асинхронном режиме с драйвером asyncpg.

Таблицы создаются автоматически и идемпотентно при запуске приложения или выполнении python main.py --check-db с помощью Base.metadata.create_all, миграции Alembic для данного учебного проекта не используются.

```mermaid
erDiagram
    chats ||--o{ messages : "содержит"
    users ||--o{ messages : "автор"
    messages ||--o{ attachments : "вложения"
    chats ||--o{ reactions : "реакции в чате"
    users ||--o{ reactions : "поставил реакцию"

    chats {
        bigint id PK
        varchar type
        varchar title
        varchar username
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }
    users {
        bigint id PK
        boolean is_bot
        varchar first_name
        varchar last_name
        varchar username
        varchar language_code
        timestamptz created_at
        timestamptz updated_at
    }
    messages {
        bigint id PK
        bigint chat_id FK
        bigint message_id
        bigint user_id FK
        bigint sender_chat_id
        bigint thread_id
        timestamptz date
        timestamptz edit_date
        varchar content_type
        text text
        bigint reply_to_message_id
        varchar media_group_id
        boolean is_edited
        jsonb raw_json
    }
    attachments {
        bigint id PK
        bigint message_pk FK
        varchar file_type
        varchar file_id
        varchar file_unique_id
        varchar file_name
        varchar mime_type
        bigint file_size
        varchar local_path
        varchar download_status
        text download_error
        boolean is_current
    }
    reactions {
        bigint id PK
        bigint chat_id FK
        bigint message_id
        bigint user_id FK
        bigint actor_chat_id
        varchar reaction_type
        varchar reaction_value
        integer count
        boolean is_anonymous
        timestamptz updated_at
    }
    admin_interactions {
        bigint id PK
        bigint admin_user_id
        varchar admin_username
        varchar action
        varchar status
        text command
        jsonb params
        integer messages_count
        text details
        timestamptz created_at
    }

```

Описание таблиц

| Таблица | Назначение |
| --- | --- |
| chats | Подключённые группы, супергруппы и каналы, id — Telegram chat_id, флаг is_active. |
| users | Учётные записи Telegram, отправлявшие сообщения или ставившие реакции. |
| messages | Все сохранённые сообщения и посты, уникальность по chat_id и message_id, индекс по chat_id и date, полный исходный JSON в raw_json. |
| attachments | Метаданные фото, документов, видео, аудио, голосовых, путь скачанного файла относительно MEDIA_DIR и флаг актуальности is_current. |
| reactions | Реакции пользователей и агрегированные счётчики анонимных реакций. |
| admin_interactions | Журнал аудита обращений администраторов. Справка, список чатов, выгрузки за период, просмотр истории и отказов в доступе. |

Переменные окружения (.env)

Все секреты передаются через файл .env и загружаются в программу функцией load_env() — обёрткой над dotenv.load_dotenv() в core/config.py.

Описание всех полей

| Поле | Обязательно | По умолчанию | Описание | Пример |
| --- | --- | --- | --- | --- |
| BOT_TOKEN | Да | — | Токен Telegram-бота от @BotFather. | YOUR_BOT_TOKEN_FROM_BOTFATHER |
| ADMIN_IDS | Да | — | Telegram ID администраторов через запятую; узнать свой ID можно через @userinfobot. | 111111111,222222222 |
| DB_HOST | Нет | localhost | Хост сервера PostgreSQL. | localhost |
| DB_PORT | Нет | 5432 | Порт PostgreSQL. | 5432 |
| DB_NAME | Нет | tg_aggregator | Имя базы данных PostgreSQL. | tg_aggregator |
| DB_USER | Нет | postgres | Имя пользователя PostgreSQL. | postgres |
| DB_PASSWORD | Рекомендуется | — | Пароль пользователя PostgreSQL; спецсимволы экранируются автоматически. | your-postgres-password |
| DATABASE_URL | Нет | — | Полный URL SQLAlchemy; если указан, перекрывает остальные параметры подключения. | postgresql+asyncpg://postgres:pass@localhost:5432/tg_aggregator |
| DB_ECHO | Нет | false | Вывод всех SQL-запросов в консоль: true или false. | false |
| MEDIA_DIR | Нет | data/media | Папка для сохранения скачанных вложений. | data/media |
| EXPORT_DIR | Нет | data/exports | Папка для сохранения JSON/CSV/ZIP-выгрузок. | data/exports |
| DOWNLOAD_MEDIA | Нет | true | Включить или отключить скачивание файлов вложений на диск. | true |
| MAX_DOWNLOAD_SIZE_MB | Нет | 20 | Максимальный размер скачиваемого файла в МБ (от 1 до 2000; лимит облачного Bot API — 20 МБ). | 20 |
| TIMEZONE | Нет | Europe/Moscow | Часовой пояс IANA для интерпретации дат команд и форматирования выгрузок. | Europe/Moscow |
| LOG_LEVEL | Нет | INFO | Уровень логирования: DEBUG, INFO, WARNING, ERROR, CRITICAL. | INFO |
| LOG_FORMAT | Нет | text | Формат логов: text (читаемый key=value) или json. | text |

Пример заполнения .env

```dotenv
BOT_TOKEN=BOT_TOKEN_FROM_BOTFATHER
ADMIN_IDS=111111111,222222222
DB_HOST=localhost
DB_PORT=5432
DB_NAME=tg_aggregator
DB_USER=postgres
DB_PASSWORD=password
DB_ECHO=false
MEDIA_DIR=data/media
EXPORT_DIR=data/exports
DOWNLOAD_MEDIA=true
MAX_DOWNLOAD_SIZE_MB=20
TIMEZONE=Europe/Moscow
LOG_LEVEL=INFO
LOG_FORMAT=text

```

Установка и запуск на Windows

1. Установка PostgreSQL и создание базы данных
2. Скачайте и установите PostgreSQL для Windows: https://www.postgresql.org/download/windows/
3. Убедитесь, что служба PostgreSQL запущена:
```powershell
Get-Service *postgres*

```


4. Создайте базу данных tg_aggregator через pgAdmin или через psql:
```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -c "CREATE DATABASE tg_aggregator;"

```


5. Настройка бота в @BotFather
6. Откройте @BotFather в Telegram и создайте нового бота командой /newbot — сохраните выданный токен.
7. Отключите режим приватности, чтобы бот видел все сообщения в группах: /setprivacy, выберите бота, Disable.
8. Добавьте бота в корпоративную группу или супергруппу и назначьте его администратором — это необходимо для получения событий message_reaction.
9. Узнайте свой Telegram ID через @userinfobot и внесите его в ADMIN_IDS.
10. Установка Python-зависимостей и конфигурация

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env

```

Откройте .env и заполните BOT_TOKEN, ADMIN_IDS и DB_PASSWORD.

11. Проверка подключения к БД и создание таблиц

```powershell
python main.py --check-db

```

Команда проверит подключение к PostgreSQL, создаст все 6 таблиц и выведет количество строк в каждой. Дополнительная проверка через psql:

```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -d tg_aggregator -c "\dt"
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -d tg_aggregator -c "SELECT count(*) FROM messages;"

```

12. Запуск приложения

```powershell
python main.py

```

Остановка выполняется нажатием Ctrl+C.

Интерфейс администратора

Работает только в личных сообщениях боту и только для пользователей из ADMIN_IDS. Попытки обращения посторонних пользователей блокируются и фиксируются в таблице admin_interactions со статусом denied.

| Команда | Описание |
| --- | --- |
| /start, /help | Справка по командам и форматам дат. |
| /chats | Список всех чатов в БД со статусом и числом сообщений. |
| /export | Интерактивная выгрузка: выбор чата, периода (кнопкой или текстом) и формата (JSON, CSV или ZIP с актуальными медиафайлами и manifest.json). |
| /export chat_id|all от до json|csv|zip | Быстрая выгрузка одной командой. Пример: /export all 2026-12-01 2026-12-19 zip. |
| /history | Последние 10 записей журнала admin_interactions. |
| /cancel | Отмена текущего шага интерактивной выгрузки. |

Поддерживаемые форматы дат в часовом поясе TIMEZONE: ГГГГ-ММ-ДД, ДД.ММ.ГГГГ, ГГГГ-ММ-ДДTЧЧ:ММ. При указании даты окончания без времени весь этот день включается целиком.

Запуск офлайн-тестов

```powershell
python -m pytest -q

```