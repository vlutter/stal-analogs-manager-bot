# Деплой Telegram-бота на Ubuntu 24.04 через Docker и GitHub Actions

## Тестовый стенд из develop

Оба тестовых сервиса работают от `stal-staging` через [Docker Rootless](https://docs.docker.com/engine/security/rootless/). Не добавляйте этого пользователя в группы `sudo` и `docker`. До первого запуска проверьте `uidmap`, `docker-ce-rootless-extras`, диапазоны `/etc/subuid` и `/etc/subgid` и включение linger для пользователя. Из SSH-сессии `stal-staging` запустите `dockerd-rootless-setuptool.sh install --force` один раз. Системный Docker оставьте включённым. В обоих репозиториях задайте `STAGING_SSH_USER=stal-staging`. Деплой проверяет личный сокет пользователя и режим rootless до входа в GHCR.

Ветка `develop` запускает тесты, публикует образ с тегом `staging-<commit>` и обновляет только тестовый сервис по digest. PR в `develop` и `main` запускают тесты без публикации. При ручном запуске проверьте ветку. `main` и `master` по-прежнему разворачивают production с новой сборкой. На других ветках выполняются только тесты.

1. Создайте на сервере каталог `/srv/stal/staging/bot` для пользователя деплоя и файл `.env.staging` с правами `600` по [пустому шаблону](staging.env.example). Используйте новый случайный `STAGING_API_TOKEN`, общий только для двух тестовых приложений. Не копируйте рабочий `.env`.
2. Создайте отдельного бота STAL TEST через BotFather. Укажите его токен в `.env.staging`. Убедитесь, что тестовый storage уже создал сеть `stal-staging` и доступен по `http://api:8000`.
3. В GitHub создайте окружение `staging` только для ветки `develop`. Секреты окружения — `STAGING_SSH_HOST`, `STAGING_SSH_USER`, `STAGING_SSH_KEY`, `STAGING_SSH_FINGERPRINT` (сверенный SHA256-отпечаток ключа сервера) и при необходимости `STAGING_SSH_PORT` (по умолчанию 22). Используйте отдельный ключ. Пользователю нужен доступ к каталогу и Docker Compose v2 с поддержкой `--wait`. Обычный доступ к Docker на общем сервере даёт управление и рабочими контейнерами. Допускайте к изменению workflow только доверенных разработчиков.
4. **До первого деплоя** откройте в репозитории бота **Settings → Environments → staging → Environment variables → Add environment variable**. Задайте `STAGING_TELEGRAM_ALLOWED_USER_IDS` со всем списком числовых Telegram user ID через запятую, например `123456789,987654321`. Для существующего стенда перенесите все ID, которым нужно оставить доступ. Переменная заменяет серверный список целиком. Не дублируйте её на уровне репозитория или организации. GitHub Variables могут отображаться в журнале Actions, храните токены отдельно.
5. После push в `develop` проверьте результат Actions. [Compose стенда](compose.staging.yml) использует сеть `stal-staging`, отдельные тома и проект `stal-staging-bot`. Нет опубликованных портов. После успешного запуска workflow сохраняет список в `.env.staging`, Compose и `.release` с адресом образа. Для проверки последнего успешного запуска на сервере выполните

```bash
cd /srv/stal/staging/bot
unset DOCKER_CONTEXT
export DOCKER_HOST="unix:///run/user/$(id -u)/docker.sock"
docker compose -p stal-staging-bot --env-file .env.staging --env-file .release -f compose.staging.yml ps
```

Проверка контейнера ожидает `status=ok` и `command_contract=2` на открытом `/health`. В тестовом чате отдельно проверьте `/start`, поиск, загрузку файла, отмену и разовое подтверждение. Полный вывод `docker compose config` содержит секреты. Для проверки конфигурации используйте `config -q`.

### Как изменить доступ тестировщиков

Отредактируйте переменную в окружении `staging`, затем запустите **Actions → CI/CD → Run workflow** и выберите **develop**. Сохранение переменной само по себе деплой не запускает. При пустом значении, нуле, пустых элементах или нечисловых ID workflow остановится до SSH. Пробелы вокруг чисел допустимы. При ошибке запуска контейнера прежний файл остаётся на сервере. После успешного деплоя проверьте `/start` с разрешённого и постороннего аккаунтов.

## Production

Схема такая же, как у `stal-analogs-storage`:

1. GitHub Actions запускает pytest, затем собирает Docker image.
2. Image публикуется в GitHub Container Registry: `ghcr.io/<owner>/<repo>`.
3. Workflow подключается к серверу по SSH.
4. Скрипт [workflow](.github/workflows/deploy.yml) записывает на сервере `docker-compose.yml` из встроенного блока. Затем передаёт `APP_IMAGE` с тегом коммита в `docker compose pull` и `docker compose up -d --remove-orphans`, после чего вызывает `docker image prune -f`. Изменения [локального Compose](docker-compose.yml) сами не попадут в этот блок.

Для деплоя разместите `TELEGRAM_BOT_TOKEN` и `API_TOKEN` в серверном `.env`. Workflow не заполняет эти поля.

Список разрешённых пользователей (`TELEGRAM_ALLOWED_USER_IDS`) задаётся в GitHub Secret и при каждом деплое автоматически записывается в `.env` на сервере. Проверка использует числовой Telegram ID. При проверке отказов учитывайте [риск сбоя уведомления](docs/technical-debt.md#высокий).

## 1. Подготовить сервер

Если сервер уже подготовлен для `stal-analogs-storage`, Docker и пользователь `deploy` у вас, скорее всего, уже есть. Тогда переходите сразу к разделу 2.

Для нового сервера подключитесь к Ubuntu 24.04:

```bash
ssh root@YOUR_SERVER_IP
```

Поставьте Docker:

```bash
apt update && apt upgrade -y
apt install -y ca-certificates curl gnupg ufw
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list
apt update
apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
```

Создайте пользователя для деплоя:

```bash
adduser deploy
usermod -aG docker deploy
mkdir -p /home/deploy/.ssh
nano /home/deploy/.ssh/authorized_keys
chown -R deploy:deploy /home/deploy/.ssh
chmod 700 /home/deploy/.ssh
chmod 600 /home/deploy/.ssh/authorized_keys
```

В `authorized_keys` вставьте публичный SSH-ключ, приватную часть которого добавите в GitHub Secret `SSH_KEY`.

## 2. Создать директорию бота

```bash
su - deploy
mkdir -p /home/deploy/stal-analogs-manager-bot
cd /home/deploy/stal-analogs-manager-bot
```

Создайте `.env`:

```bash
nano .env
```

Минимальный пример для заполнения. Задайте оба токена в защищённом окружении до запуска.

```env
TELEGRAM_BOT_TOKEN=
TELEGRAM_ALLOWED_USER_IDS=123456789,987654321
API_TOKEN=
API_BASE_URL=http://stal-analogs-storage-api:8000
REQUEST_TIMEOUT_SECONDS=30
LONG_REQUEST_TIMEOUT_SECONDS=300
```

`TELEGRAM_ALLOWED_USER_IDS` в `.env` на сервере можно не заполнять вручную: при деплое workflow перезапишет это значение из GitHub Secret. Для локального запуска укажите список в `.env` сами (см. `.env.example`).

Используйте проверенный числовой Telegram ID. [Обработчик](bot/services/access.py) не выводит ID и имя пользователя при отказе.

Важно: бот подключается к API через docker-сеть `stal-analogs-storage` (см. `docker-compose.yml`). Сначала должен быть запущен `stal-analogs-storage` — он создаёт сеть. URL `http://stal-analogs-storage-api:8000` — это `container_name` API-контейнера, порт на хосте (`APP_HOST=127.0.0.1`) для бота не нужен.

Для работы нужен сервер с `command_contract=2`. Сначала обновите storage. Сессии, планы и файлы находятся на стороне API. Бот принимает сообщения сразу после запуска. Для этапов работы по SSE отключите буферизацию ответов прокси, если он используется. Логи в `bot_logs` конфиденциальны. Проверьте защиту старых журналов.

## 3. Настроить GitHub Secrets

В репозитории бота откройте `Settings -> Secrets and variables -> Actions -> New repository secret` и добавьте:

```text
SSH_HOST=YOUR_SERVER_IP
SSH_USER=deploy
SSH_KEY=
SSH_PORT=22
DEPLOY_PATH=/home/deploy/stal-analogs-manager-bot
TELEGRAM_ALLOWED_USER_IDS=123456789,987654321
```

`TELEGRAM_ALLOWED_USER_IDS` — обязательный secret: comma-separated список numeric Telegram user ID, которым разрешён доступ к боту. Чтобы добавить или убрать пользователя, обновите secret и запустите деплой (push в `main`/`master` или `Run workflow`).

Секреты приложения (`TELEGRAM_BOT_TOKEN`, `API_TOKEN`) в GitHub добавлять не нужно: они лежат на сервере в `.env`.

## 4. Запустить первый деплой

Смержите изменения в `main` или `master`, либо запустите workflow вручную:

```text
GitHub -> Actions -> CI/CD -> Run workflow
```

После успешного workflow проверьте сервер:

```bash
cd /home/deploy/stal-analogs-manager-bot
docker compose ps
docker compose logs -f bot
```

Если контейнер работает, но healthcheck показывает `unhealthy`, проверьте доступность backend API из контейнера:

```bash
docker compose exec bot python -c "import os, urllib.request; req=urllib.request.Request(os.environ['API_BASE_URL'].rstrip('/') + '/health', headers={'Authorization': 'Bearer ' + os.environ['API_TOKEN']}); print(urllib.request.urlopen(req, timeout=5).read().decode())"
```

Пример ответа API с версией по умолчанию. Маршрут `/health` открыт, поэтому успешный ответ не подтверждает правильность `API_TOKEN` или работу polling.

```json
{ "status": "ok", "version": "0.1.0", "command_contract": 2 }
```

Также убедитесь, что в Telegram у бота появилась команда `/new` (рядом со `/start` и `/help`). Если меню команд не обновилось, перезапустите бота:

```bash
docker compose restart bot
```

Для проверки контекста с тестовой учётной записью отправьте `/start`, задайте вопрос без изменения данных и дождитесь ответа. После `/new` ожидается «Начат новый диалог. Прошлый контекст очищен.» Следующий запрос не должен ссылаться на предыдущий.

Проверка whitelist: пользователь из списка должен получать обычные ответы бота; пользователь вне списка — сообщение «У вас нет доступа к этому боту...». В журнале отказ отмечен без имени пользователя.

## 5. Диагностика и ручной перезапуск

```bash
cd /home/deploy/stal-analogs-manager-bot
docker compose ps
docker compose logs -f bot
docker compose restart bot
```

При ручном обновлении сначала убедитесь, что `APP_IMAGE` указывает на нужный образ GHCR. Workflow передаёт эту переменную на время выполнения команд, а Compose по умолчанию использует локальный тег. Не запускайте очистку образов для диагностики.

## 6. Локальная проверка Docker

На машине разработчика можно проверить сборку:

```bash
docker build -t stal-analogs-manager-bot:local .
docker compose up -d
docker compose logs -f bot
```

Перед локальным запуском через Compose подготовьте `.env` по [.env.example](.env.example) с отдельным тестовым токеном. Сначала поднимите `stal-analogs-storage` (`docker compose up -d`), затем бота. Если API запущен на хосте без Docker, всё равно понадобится внешняя сеть `stal-analogs-storage`. Вариант с `API_BASE_URL=http://host.docker.internal:8000` требует доступности хоста по этому имени и порту из контейнера. Запуск самого бота на хосте описан в [README](README.md).
