# Архитектура Telegram-клиента

Контракт 2. Базовые коммиты до перехода на подтверждения — `6fee9d6` и `44486f5`. [Маршрутизация и предпросмотр](dialogues.md).

## Жизненный цикл

1. [bot.py](../bot.py) создаёт модуль `bot` с путём пакета и через `runpy.run_path` вызывает `main` из [bot/main.py](../bot/main.py). Это совместимый вход при совпадении имени файла и пакета. Его же использует [Dockerfile](../Dockerfile).
2. При импорте [config.py](../config.py) создаётся `settings = BotSettings()`. Поэтому даже импорт приложения для проверки зависит от параметров среды. В [README](../README.md) перечислены имена переменных и значения по умолчанию.
3. `main` вызывает [setup_logging](../bot/logging_setup.py), затем [build_application](../bot/application.py). Builder получает токен Telegram, таймауты, хуки старта и остановки. В `application.bot_data["api_client"]` создаётся один [ApiClient](../api_client.py) на приложение. Зарегистрированы обработчики обновлений и ошибок.
4. `run_polling(close_loop=False, allowed_updates=POLLING_UPDATES)` запускает long polling Telegram. В [post_init](../bot/handlers/common.py) публикуются команды (`set_my_commands`) и меню (`set_chat_menu_button`), проверяется количество разрешённых пользователей и вызывается `api.health()`. Ошибка `ApiError` от этой пробы даёт предупреждение и позволяет продолжить запуск. Ошибки установки меню этот блок не перехватывает.
5. При штатной остановке `post_shutdown` вызывает `ApiClient.aclose()`. [BotRunner.start/stop](../bot/runner.py) позволяет управлять приложением вручную через `initialize`, `start`, `updater.start_polling` и обратную последовательность. При пустом токене этот путь отключён. Обычный `main` такой проверки не делает. См. [различия хуков](technical-debt.md).

Оба способа запуска передают [POLLING_UPDATES](../bot/application.py) в [getUpdates](https://core.telegram.org/bots/api#getupdates). Бот запрашивает `message` для команд, текста и вложений и `callback_query` для кнопок справки и предпросмотра. Без параметра `allowed_updates` Telegram сохраняет предыдущий фильтр.

В проекте нет своего webhook, очереди задач, файлового кеша, БД или миграций. Локальное состояние `ConversationHandler` живёт в памяти. После перезапуска для ввода и справки требуется входная команда. Кнопки решения обрабатываются отдельно от диалога.

## Что бот знает о storage

[get_api](../bot/services/context.py) извлекает общий клиент. `ApiClient._ensure_client` лениво создаёт `httpx.AsyncClient(trust_env=False)` с `Authorization: Bearer <API_TOKEN>`. Прокси из переменных окружения для этого клиента не используются. URL собирается из `API_BASE_URL` и пути. Для успешного JSON-ответа клиент проверяет префикс `Content-Type` и вызывает `response.json()`. Иначе он возвращает текст. Модели ответа в боте не валидируются.

| Вызов клиента | HTTP и вход | Что использует бот |
| --- | --- | --- |
| `health()` | `GET /health`, обычный таймаут | Факт успешного запроса. HTTP-заголовок отправляется, хотя storage не требует токен для этого пути. |
| `command()` | `POST /agent/command`, длинный таймаут. Форма `message` и `user_id`, с вложением ещё часть `file` в multipart | `message` и `result` из `AgentCommandResponse`. Поле `tool_arguments` не участвует в отрисовке. |
| `reset_session()` | `POST /agent/session/reset`, форма `user_id`, обычный таймаут | Обработчик проверяет отсутствие исключения, поля `status` и `session_id` не читает. |
| `decide()` | `POST /agent/decision`, длинный таймаут, JSON с `user_id`, `preview_id` и `apply` | `status` и `total` |

Бот проверяет `command_contract=2` на `/health` перед каждой командой. Для защищённых запросов используется общий токен. Ключ `user_id` включает ID чата и пользователя. Сервер отвергает решение из другого диалога. В группе результат виден всем участникам.

В storage проверь `run_command` и `reset_session` в `app/api/agent.py`, схемы в `app/schemas/agent.py`, выбор действия в `AgentCommandService.run` и `SessionService.stage` и `SessionService.decide`. Прикладной результат и история сохраняются сервером в SQLite, последнее вложение — на диске сервера до замены, `/new` или истечения сессии. Основные соответствия находятся в Google Sheets. Проект бота не вызывает OpenAI, Sheets и отдельные CRUD-маршруты напрямую.

## Ошибки и повторные попытки

- [ApiClient](../api_client.py) преобразует ошибки HTTP и транспорта в `ApiError` с безопасным сообщением. [reply_api_error](../bot/services/errors.py) отправляет его в чат. При таймауте сверяйте данные перед повтором.
- [Фоновая задача](../bot/handlers/agent_command.py) ловит исключения самого вызова API и для неожиданных ошибок отправляет общее сообщение. Загрузка вложения выполняется раньше, а отправка результата — уже вне этого `try`. Необработанные исключения попадают в [error_handler](../bot/handlers/common.py), который пишет в лог. Возврат сообщения пользователю этим обработчиком не предусмотрен.
- [send_formatted_reply](../bot/services/telegram_markup.py) экранирует HTML и преобразует пары `**` в `<b>`. [telegram_call_with_retry](../bot/services/telegram_retry.py) оборачивает `reply_text` и `reply_document` через функции `safe_*`. При `RetryAfter` ждёт указанный Telegram интервал, при `TimedOut` и `NetworkError` — задержку, умноженную на номер попытки. После исчерпания попыток возвращает `None`. `BadRequest` пробрасывается до отправки без HTML.
- Прямые вызовы Telegram, например `query.answer()`, `edit_message_text`, получение файла и ответы на `/help`, обходят эти обёртки. Настройки повтора на них не распространяются.

## Наблюдаемость и выпуск

[setup_logging](../bot/logging_setup.py) очищает обработчики корневого логгера, задаёт `INFO`, выводит сообщения в консоль и ротирует `logs/bot.log` по 5 МиБ с тремя резервными файлами. Общий форматтер скрывает настроенные токены, httpx и httpcore ограничены WARNING. Не записывай содержимое Update. Считай журналы конфиденциальными. Извлекай только необходимые обезличенные сведения.

[Dockerfile](../Dockerfile) использует `python:3.12-slim`, устанавливает зависимости, проверяет синтаксис через `compileall` и запускает `python bot.py` от `appuser`. [Compose](../docker-compose.yml) монтирует том `bot_logs`, читает `.env`, подключается к внешней сети `stal-analogs-storage`. Статус контейнера отражает доступность API по `/health`. Так нельзя проверить polling, разрешения пользователя, валидность Bearer или извлечение из файла.

[CI/CD](../.github/workflows/deploy.yml) запускается при push в `main` или `master`, а также вручную. Сначала выполняется pytest, затем GitHub Actions публикует в GHCR теги `sha-<commit>` и `latest`. Через SSH скрипт **заново записывает Compose на сервере** из встроенного блока, обновляет `TELEGRAM_ALLOWED_USER_IDS` в существующем `.env`, передаёт `APP_IMAGE` с тегом коммита в `pull` и `up -d --remove-orphans`, затем очищает неиспользуемые образы без тегов. Изменения Compose сверяй и с workflow. Порядок развёртывания и секреты описаны в [DEPLOY](../DEPLOY.md).
