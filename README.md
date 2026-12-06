# IP Monitor

Веб-панель для мониторинга IPv4/IPv6 через **Cheburcheck**: проверка по базам блокировок, активная диагностика через публичные Probe и отдельная TCP-проверка с сервера IP Monitor.

## Возможности

- Добавление, редактирование и удаление IP, названия и заметки.\n- При смене IP история предыдущего адреса очищается, а для нового IP автоматически запускается проверка.
- Плитки с состояниями «по базам», «Probe» и «TCP с сервера мониторинга».
- Подробная карточка, JSON-ответы и история проверок.
- Индивидуальный период проверки для каждого IP (1, 5, 10, 15, 30 или 60 минут), ручной запуск.\n- Настраиваемые Telegram-уведомления отдельно для баз блокировок и TCP с сервера.
- Telegram при появлении блокировки и при восстановлении.
- PostgreSQL, Docker Compose, healthcheck.
- Установщик Ubuntu 24.04 с логом и итоговым отчётом по этапам.

## Важные различия статусов

1. **Базы Cheburcheck** — `GET /api/v1/check?target=IP`, поле `blocked`.
2. **Probe** — `GET /api/v1/probe/<id>`, SSE-события `started`, `result`, `done`. Нужен API-токен Cheburcheck. Probe-узлы измеряют доступность из своих сетей; отсутствие ответов Probe не означает автоматически блокировку.
3. **TCP с сервера IP Monitor** — попытка TCP-подключения к портам из `TCP_CHECK_PORTS` (по умолчанию 443,80,22). Это только диагностика из сети VPS, не доказательство блокировки у конкретного провайдера.

Официальная документация: https://cheburcheck.ru/kb/api  
Cheburcheck Probe: https://github.com/LowderPlay/cheburcheck/tree/master/probe

## Быстрый запуск

```bash
git clone https://github.com/chubmusa/ip-monitor.git
cd ip-monitor
cp .env.example .env
```

Сгенерируйте секреты и задайте их в `.env`:

```bash
openssl rand -hex 32
```

Обязательно измените `POSTGRES_PASSWORD`, `APP_SECRET`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`. Для Probe задайте `CHEBURCHECK_API_TOKEN`; для Telegram — `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`.

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f app
```

Откройте `http://SERVER_IP:8080`. Браузер запросит логин и пароль администратора из `.env`.

## Установка на Ubuntu 24.04

```bash
sudo apt update && sudo apt install -y git
sudo git clone https://github.com/chubmusa/ip-monitor.git /opt/ip-monitor
cd /opt/ip-monitor
sudo bash install.sh
```

Установщик проверяет ОС, ставит Docker при необходимости, генерирует секреты, проверяет Compose, собирает и запускает контейнеры. Отчёт: `/var/log/ip-monitor-install-summary.txt`; подробный лог: `/var/log/ip-monitor-install.log`.

Установщик не открывает порты UFW автоматически. Для публичного доступа рекомендуется HTTPS reverse proxy и ограничение доступа по IP/VPN. Не публикуйте `.env`.

## Telegram

1. Создайте бота через `@BotFather` и получите токен.
2. Напишите боту `/start`.
3. Получите `chat_id` через `https://api.telegram.org/bot<TOKEN>/getUpdates`.
4. Укажите оба значения в `.env`, затем выполните `docker compose restart app`.

## Настройки

- Интервал задаётся индивидуально для каждого IP; планировщик проверяет наступившие задания раз в минуту.
- `TCP_CHECK_PORTS=443,80,22` — TCP-порты.
- `REQUEST_TIMEOUT_SECONDS=20` — таймаут HTTP / Probe.
- `TELEGRAM_NOTIFY_RECOVERY=true` — сообщение о снятии блокировки.

## API приложения

Все endpoints кроме `GET /api/health` требуют HTTP Basic Auth.

- `GET /api/health`
- `GET /api/targets`
- `POST /api/targets` — `{"ip":"1.2.3.4","name":"Server","notes":"","interval_minutes":5,"notify_blocked":true,"notify_tcp":false}`
- `GET /api/targets/{id}`
- `PATCH /api/targets/{id}` — поля `ip`, `name`, `notes`, `enabled`, `interval_minutes`, `notify_blocked`, `notify_tcp`; смена IP очищает историю старого адреса и запускает новую проверку
- `DELETE /api/targets/{id}`
- `POST /api/targets/{id}/check`

## Обновление и диагностика

```bash
cd /opt/ip-monitor
git pull --ff-only
docker compose up -d --build
docker compose ps
docker compose logs --tail=200 app
curl -fsS http://127.0.0.1:8080/api/health
```

## Резервное копирование

```bash
docker compose exec -T db sh -lc 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > backup.sql
```

## Ограничения первой версии

- Один контейнер приложения: не масштабируйте app в несколько реплик, чтобы не дублировать планировщик.
- История пока не очищается автоматически.
- HTTP Basic Auth требует HTTPS при доступе через интернет.
- Доступность Probe зависит от публичных сканеров и действующего API-токена.
