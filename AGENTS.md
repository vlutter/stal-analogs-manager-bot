# Работа с STAL Analogs Manager Bot

Этот репозиторий отвечает за интерфейс Telegram и HTTP-клиент. Пользователь ищет и меняет связи STAL с аналогами и моделями техники, загружает файлы и проверяет извлечённые записи. Команды интерпретирует `stal-analogs-storage`. Там находятся история, вложения, активный предпросмотр и операции с Google Sheets.

## Перед изменениями

- Выполни `git status --short --branch` в корне бота. Сохрани чужие правки. У API отдельный Git. Если меняешь и его, сначала прочти его локальный `AGENTS.md`.
- Найди задачу в [описании диалогов](docs/dialogues.md), [архитектуре и HTTP-контракте](docs/architecture.md) и [техническом долге](docs/technical-debt.md). Сверь сведения с кодом. Не выдавай предположения о сервере и продакшене за факты.
- Python 3.12 в [Dockerfile](Dockerfile), `python-telegram-bot`, `httpx`, `pydantic-settings`, `openpyxl` в [requirements.txt](requirements.txt) без фиксации версий. [README](README.md) описывает настройку, [GUIDE](GUIDE.md) — пользовательские сценарии, [DEPLOY](DEPLOY.md) — развёртывание.

## Где менять

- [bot.py](bot.py) → [bot/main.py](bot/main.py) → [build_application](bot/application.py) → long polling. [BotRunner](bot/runner.py) — отдельный путь. Он не вызывает явно `post_init` и `post_shutdown`.
- Сохрани порядок групп. [Проверка доступа](bot/services/access.py) идёт до [логирования и команд](bot/handlers/common.py). Пустой `TELEGRAM_ALLOWED_USER_IDS` означает отказ всем. При правках проверь остановку обработки и при [сбое уведомления](docs/technical-debt.md#высокий). Не логируй секреты и содержимое запросов.
- Регистрируй команды в [build_application](bot/application.py) и публикуй через [post_init](bot/handlers/common.py). Сохраняй порядок обработки через queued для текста, файлов, сброса и решений. /start и /help передаются агенту. В боте остаётся только [клавиатура решений](bot/keyboards.py).
- [menu_agent_command](bot/handlers/agent_command.py) передаёт ключ tg:<chat_id>:<user_id>. Задачи запускаются через context.application.create_task в обёртке queued. Получай общий [ApiClient](api_client.py) через [get_api](bot/services/context.py). Сохрани Bearer, формы, длинный таймаут и поддержку SSE и JSON. Никогда не повторяй запрос после обрыва потока.
- `/start` очищает локальные данные. Только [`/new`](bot/handlers/session.py) запрашивает `POST /agent/session/reset`. Все изменения требуют явного решения через `/agent/decision` по ID предпросмотра и ключу диалога. Проверяй версию контракта 2. Подтверждение текстом запрещено. При изменении [предпросмотра](bot/handlers/ingest.py) проверь `changes` и `preview_id`, раздельные `aliases` и `models`, текст и XLSX.
- Перед изменением полей или имён инструментов сверь `app/api/agent.py`, `app/schemas/agent.py` и `app/services/agent_command_service.py` в storage, если он доступен. Избегай ненужных изменений публичного контракта, дублирования серверных правил и несвязанного рефакторинга.
- Следуй соседнему коду. Модули и функции в `snake_case`, классы в `PascalCase`, константы в `UPPER_CASE`. Группируй импорты стандартной библиотеки, зависимостей и проекта. Используй типизированные `async def` для обработчиков, [reply_api_error](bot/services/errors.py) при `ApiError`, [send_formatted_reply](bot/services/telegram_markup.py) для форматированного текста и [safe_reply_document](bot/services/telegram_retry.py) для документов.

## Команды из корня бота

В активированном виртуальном окружении установи зависимости. Перед запуском подготовь локальный `.env` по [.env.example](.env.example), тестового бота и отдельный API. Не перезаписывай имеющийся `.env`. Не запускай polling на рабочем токене для проверки.

```powershell
python -m pip install -r requirements.txt
python -m compileall bot.py bot api_client.py config.py
python bot.py
```

Сборка и запуск в Docker — `docker build -t stal-analogs-manager-bot:local .`, затем `docker compose up -d` в сети `stal-analogs-storage`. Для [тестов](tests/test_bot.py) установи pytest отдельно, запусти `python -B -m pytest -q -p no:cacheprovider tests`. Линтер и форматтер не настроены. `compileall` проверяет синтаксис и создаёт байткод. Для проверки без записи см. [README](README.md#проверка-изменений).

Проверь затронутые ветки по [сценариям](docs/dialogues.md#проверка-сценариев), затем `git diff --check` и `git status --short`. При изменении поведения или архитектуры обнови соответствующие документы и подсказки. Перечисли выполненные проверки и то, что осталось непроверенным. Push в `main` или `master` запускает [деплой](.github/workflows/deploy.yml).

Для `develop` [workflow](.github/workflows/deploy.yml) использует отдельный [Compose стенда](compose.staging.yml) и `.env.staging` по [шаблону](staging.env.example). Push в `develop` обновляет staging. Список тестировщиков задаёт GitHub Variable `STAGING_TELEGRAM_ALLOWED_USER_IDS` окружения `staging`. Не используйте рабочие токены или данные. При правках деплоя проверьте [изоляцию стенда](tests/test_staging.py) с Docker Compose и [инструкцию](DEPLOY.md).
