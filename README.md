# STAL Analogs Manager Bot

Telegram-клиент `stal-analogs-storage`. Поиск возвращает все совпадения по аналогу и модели. Создание, изменение, удаление и импорт требуют предварительного просмотра и явного решения. Перед выпуском обновите API до `command_contract=2`.

[Руководство пользователя](GUIDE.md) · [Развёртывание](DEPLOY.md) · [Инструкции для Codex](AGENTS.md) · [Архитектура и API](docs/architecture.md) · [Диалоги](docs/dialogues.md) · [Технический долг](docs/technical-debt.md)

## Что умеет бот

- Произвольные команды на естественном языке через `POST /agent/command` (поиск, CRUD маппингов и моделей техники, извлечение из файлов)
- Загрузка файлов (Excel, CSV, PDF, изображения) с извлечением связок `STAL → аналоги` и при необходимости `STAL → модели техники`
- Поиск STAL по модели техники и просмотр моделей по STAL-коду
- Глубокий поиск по файлу через уже сохранённые артикулы в базе
- Изменения «Было → Станет» с кнопками. Длинные предложения приходят в XLSX.
- Сброс контекста диалога командой `/new` (`POST /agent/session/reset`)
- Inline-обучалка (`/help`) с разделами по сценариям
- Whitelist Telegram user_id — доступ только разрешённым пользователям

Историей, вложениями и активным предпросмотром управляет backend. В памяти бота остаётся состояние меню или справки.

## Версии

[Dockerfile](Dockerfile) задаёт Python 3.12. В [requirements.txt](requirements.txt) четыре зависимости без закреплённых версий. По метаданным локального `.venv` при исследовании коммита `6fee9d6` использовались Python 3.13.0, `python-telegram-bot` 22.7, `httpx` 0.28.1, `openpyxl` 3.1.5, `pydantic-settings` 2.14.0 и `pydantic` 2.13.3. Это снимок одного окружения. Версии в собранном образе требуют отдельной проверки.

## Быстрый старт (локально)

1. Откройте корень репозитория бота. Для разработки используйте отдельное окружение, тестовый Telegram-токен и тестовый API. Запуск второго процесса с рабочим токеном может нарушить получение обновлений.
2. Для нового окружения в PowerShell выполните следующие команды.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

3. Если `.env` отсутствует, создайте его по [.env.example](.env.example). Заполните переменные по таблице ниже. Для локального запуска на хосте проверьте адрес API, в шаблоне указан адрес внутри Docker.
4. Запустите `stal-analogs-storage` по адресу из `API_BASE_URL`.
5. Выполните `python bot.py`, отправьте `/start` с разрешённого аккаунта. Для остановки штатного polling используйте Ctrl+C.

### Настройки

[BotSettings](config.py) загружает переменные окружения и файл `.env` в UTF-8 из текущего каталога, игнорирует лишние поля. Настройки создаются при импорте. Не добавляйте в Git `.env`, логи и реальные токены.

| Переменная | Назначение и значение по умолчанию |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Токен бота. По умолчанию пустая строка, для штатного запуска нужен действующий токен. |
| `TELEGRAM_ALLOWED_USER_IDS` | Числовые ID пользователей через запятую. Пробелы и пустые части пропускаются, некорректное число вызовет ошибку настроек. Пустой список запрещает доступ всем. |
| `API_TOKEN` | Обязательное поле. Укажите тот же Bearer-токен, что у storage. |
| `API_BASE_URL` | По умолчанию `http://127.0.0.1:8000`. В общей Docker-сети — `http://stal-analogs-storage-api:8000`. |
| `REQUEST_TIMEOUT_SECONDS` | Таймаут HTTP для проверки API и сброса сессии, 30 секунд. |
| `LONG_REQUEST_TIMEOUT_SECONDS` | Таймаут HTTP для `/agent/command` и `/agent/decision`, 300 секунд. |
| `TELEGRAM_CONNECT_TIMEOUT_SECONDS`, `TELEGRAM_READ_TIMEOUT_SECONDS`, `TELEGRAM_WRITE_TIMEOUT_SECONDS`, `TELEGRAM_POOL_TIMEOUT_SECONDS` | Таймауты подключения, чтения, записи и ожидания соединения из пула в Telegram-клиенте, каждый по 30 секунд. |
| `TELEGRAM_RETRY_ATTEMPTS`, `TELEGRAM_RETRY_DELAY_SECONDS` | Для обёрток отправки ответа — всего 3 попытки, базовая задержка 2 секунды. |
| `APP_IMAGE` | Использует [Compose](docker-compose.yml) для выбора образа. По умолчанию `stal-analogs-manager-bot:local`, в [workflow](.github/workflows/deploy.yml) — тег коммита. |

## Быстрый старт (Docker)

```bash
docker build -t stal-analogs-manager-bot:local .
docker compose up -d
docker compose logs -f bot
```

Compose подключается к внешней docker-сети `stal-analogs-storage` (создаётся при запуске storage). Сначала поднимите storage, подготовьте `.env` бота и проверьте `API_BASE_URL`. Подробности — в [`DEPLOY.md`](DEPLOY.md).

## Деплой

Публикация через GitHub Actions → GitHub Container Registry → Docker Compose на Ubuntu 24.04 описана в [`DEPLOY.md`](DEPLOY.md).

## Архитектура

Бот не содержит бизнес-логики маппингов — только transport/UI и HTTP-клиент к API.

```text
Telegram update
      │
      ▼
enforce_whitelist (group -2)
      │
      ▼
log_incoming_update (сообщения, group -1)
      │
      ▼
ConversationHandler
  ├─ /start, /help, help:* → локальная навигация
  ├─ /new → POST /agent/session/reset
  └─ текст и файлы → menu_agent_command
      │
      ▼
ApiClient.command()  ──►  POST /agent/command  (stal-analogs-storage)
      │
      ▼
Ответ или предпросмотр → кнопки → POST /agent/decision
```

### Уровни

- **Transport/UI**: хендлеры Telegram, клавиатуры, форматирование ответов
- **Application wiring**: `build_application()`, `ConversationHandler`, whitelist, логирование
- **Infrastructure**: `ApiClient`, настройки (`pydantic-settings`), retry для Telegram API

### Карта файлов

```text
stal-analogs-manager-bot/
├─ bot.py                      # совместимый entrypoint; делегирует запуск в bot/main.py
├─ api_client.py               # async HTTP-клиент: /health, /agent/command, /agent/session/reset, /agent/decision
├─ config.py                   # настройки из env (токены, whitelist, таймауты)
├─ Dockerfile
├─ docker-compose.yml
├─ bot/
│  ├─ main.py                  # polling entrypoint
│  ├─ application.py           # build_application(), ConversationHandler, маршрутизация
│  ├─ constants.py             # кнопки обучалки и ID состояний
│  ├─ keyboards.py             # inline-клавиатура /help
│  ├─ logging_setup.py         # консоль + ротационный logs/bot.log
│  ├─ runner.py                # BotRunner для программного старта/остановки
│  ├─ handlers/
│  │  ├─ common.py             # /start, /help, fallback, post_init (set_my_commands), лог апдейтов
│  │  ├─ agent_command.py      # текст и файлы → фоновый вызов /agent/command
│  │  ├─ session.py            # /new → сброс сессии на backend
│  │  └─ ingest.py             # предпросмотр ingest и генерация XLSX
│  └─ services/
│     ├─ access.py             # whitelist по TELEGRAM_ALLOWED_USER_IDS
│     ├─ context.py            # доступ к ApiClient из bot_data
│     ├─ errors.py             # единый ответ при ApiError
│     ├─ telegram_markup.py    # отправка форматированных сообщений
│     ├─ telegram_retry.py     # retry при сбоях Telegram API
│     ├─ text_formatters.py    # приветствие, help, форматирование ответов агента
│     └─ parsing.py            # parse_list(), unique_keep_order()
└─ logs/
   └─ bot.log
```

## Как проходит запрос

1. `bot.py` передаёт управление в `bot/main.py`.
2. `build_application()` создаёт `Application`, кладёт `ApiClient` в `bot_data`, регистрирует whitelist и `ConversationHandler`.
3. После `/start`, `/help` или `/new` текст или файл попадает в `menu_agent_command`. Бот скачивает вложение при его наличии и отправляет «Думаю...». Вызов `ApiClient.command()` выполняется в фоне через `create_task`. Результат приходит отдельным сообщением.
4. Для обычного и глубокого извлечения бот показывает предпросмотр аналогов и моделей техники. Правки идут через `/agent/command`, решения по кнопкам — через `/agent/decision`.

## Навигация по коду

| Задача | Файл |
| --- | --- |
| Whitelist и отказ в доступе | [enforce_whitelist](bot/services/access.py) |
| Команды `/start`, `/help`, регистрация меню бота | [start, help_command, post_init](bot/handlers/common.py) |
| Обработка текста и файлов | [menu_agent_command](bot/handlers/agent_command.py) |
| Сброс сессии `/new` | [cmd_new](bot/handlers/session.py) |
| Предпросмотр ingest и XLSX | [show_preview](bot/handlers/ingest.py) |
| Тексты обучалки | [text_formatters.py](bot/services/text_formatters.py), [keyboards.py](bot/keyboards.py) |
| HTTP-контракт с backend | [ApiClient](api_client.py) |
| Новое состояние или маршрут | [application.py](bot/application.py), [constants.py](bot/constants.py) |

## Как добавить новую функцию

1. Если нужен новый endpoint — добавьте метод в `api_client.py`.
2. Обработайте новый тип ответа в `agent_command.py` или `text_formatters.py`.
3. При необходимости расширьте обучалку в `text_formatters.py` / `keyboards.py`.
4. Проверьте поток на подменах или в тестовом Telegram-боте с изолированным API.

Большинство пользовательских сценариев добавляются на стороне backend-агента; изменения в боте нужны, когда меняется формат ответа или UI (новый тип вложения, особое форматирование).

## Логи и диагностика

- Логи пишутся в консоль и в `logs/bot.log` (в Docker — volume `bot_logs`).
- `bot/handlers/common.py` логирует входящие апдейты (группа `-1`).
- Отказ останавливает обработку даже при сбое отправки уведомления.
- Healthcheck контейнера проверяет `GET /health` backend API. Даже успешный ответ не гарантирует корректность `API_TOKEN` или работу Telegram.
- Приложение маскирует настроенные токены. Старые логи могли содержать секреты. Перед передачей фрагментов удалите чувствительные данные.

## Проверка изменений

[Тесты](tests/test_bot.py) используют подмены Telegram и HTTP. В среде разработки установите `python -m pip install pytest` и выполните `python -B -m pytest -q -p no:cacheprovider tests`. Настроенных команд линтинга и форматирования нет. Компиляция в Dockerfile создаёт байткод.

```bash
python -m compileall bot.py bot api_client.py config.py
```

Для проверки всех отслеживаемых модулей без записи байткода и без импорта приложений можно выполнить из корня бота в PowerShell следующую команду.

```powershell
python -B -c "from pathlib import Path; import subprocess; files = subprocess.check_output(['git', 'ls-files', '*.py'], text=True).splitlines(); [compile(Path(p).read_bytes(), p, 'exec') for p in files]; print(len(files))"
```

Синтаксическая проверка не проверяет зависимости, настройки или работу API. Для изменения поведения выберите [подходящие сценарии](docs/dialogues.md#проверка-сценариев). Перед сдачей просмотрите `git diff --check`, `git diff` и `git status --short`, отдельно проверьте новые файлы.

### Соглашения в коде и истории

В [обработчиках](bot/handlers/) обычны асинхронные функции с аннотациями `Update`, `ContextTypes.DEFAULT_TYPE` и возвратом номера состояния. В HTTP-клиенте и форматтерах используются словари, в настройках — Pydantic. Встречаются и `dict`, и `dict[str, Any]`. Русские docstring и тексты интерфейса соседствуют с английскими сообщениями журналов. Импорты чаще разделяют по стандартной библиотеке, зависимостям и локальным модулям. Порядок и пустые строки различаются, особенно в [application.py](bot/application.py). Сохраняйте локальный стиль при точечных правках.

В истории преобладают короткие английские заголовки без обязательного префикса. `d6ee977` добавил контекст, `0ecba55` перевёл интерфейс на работу с агентом, `021e48a` и `be9230d` ввели и уточнили whitelist, `6fee9d6` добавил модели техники. Для сверки используйте `git log --oneline` и `git show --stat <commit>` с нужным идентификатором.
