# IP Monitor

Веб-панель для мониторинга IPv4/IPv6 через **Cheburcheck**: проверка по базам блокировок, активная диагностика через публичные Probe и отдельная TCP-проверка с сервера IP Monitor.

## Возможности

- Добавление, редактирование и удаление IP, названия и заметки.
- При смене IP история предыдущего адреса очищается, а для нового IP автоматически запускается проверка.
- Плитки с состояниями «по базам», «Probe» и «TCP с сервера мониторинга».
- Подробная карточка, JSON-ответы и история проверок.
- Индивидуальный период проверки для каждого IP (1, 5, 10, 15, 30 или 60 минут), ручной запуск.
- Настраиваемые Telegram-уведомления отдельно для баз блокировок и TCP с сервера.
- MQTT-публикация отдельного датчика присутствия Sprut.hub для каждого IP (TCP доступен = присутствие, TCP недоступен = отсутствие), retained-состояния и Last Will.
- PostgreSQL, Docker Compose, healthcheck.
- Установщик для Debian 12, Ubuntu 24.04 и Ubuntu 26.04 на архитектурах amd64 и arm64 (включая Raspberry Pi 4).

## Порты

- Веб-интерфейс на хосте: **7080** (настраивается через `HTTP_PORT` в `.env`).
- Порт приложения внутри контейнера: **7000**.
- Пример проброса: `7080:7000`.

## Важные различия статусов

1. **Базы Cheburcheck** — `GET /api/v1/check?target=IP`, поле `blocked`.
2. **Probe** — `GET /api/v1/probe/<id>`, SSE-события `started`, `result`, `done`. Нужен API-токен Cheburcheck. Probe-узлы измеряют доступность из своих сетей; отсутствие ответов Probe не означает автоматически блокировку.
3. **TCP с сервера IP Monitor** — попытка TCP-подключения к портам из `TCP_CHECK_PORTS` (по умолчанию 443,80,22). Это только диагностика из сети сервера, не доказательство блокировки у конкретного провайдера.

Официальная документация: https://cheburcheck.ru/kb/api  
Cheburcheck Probe: https://github.com/LowderPlay/cheburcheck/tree/master/probe

## Установка

Установщик проверяет ОС и архитектуру, устанавливает Docker Engine и Compose при необходимости, создаёт `.env` с автоматически сгенерированными секретами (если файла ещё нет), собирает и запускает контейнеры, затем проверяет health endpoint.

Поддерживаются:
- Debian 12 (Bookworm)
- Ubuntu 24.04 LTS
- Ubuntu 26.04 LTS
- Архитектуры `amd64` и `arm64` (Raspberry Pi 4 с 64-битной ОС — `aarch64/arm64`)

Пример для Raspberry Pi 4 / Debian 12:

```bash
sudo apt update
sudo apt install -y git
sudo git clone https://github.com/chubmusa/ip-monitor.git /opt/ip-monitor
cd /opt/ip-monitor
sudo bash install.sh
```

Установщик также работает на указанных версиях Ubuntu. Существующий `.env` не перезаписывается. После установки откройте `http://SERVER_IP:7080`. Авторизация в веб-панели отключена; используйте сервис только в доверенной локальной сети.

Отчёт: `/var/log/ip-monitor-install-summary.txt`; подробный лог: `/var/log/ip-monitor-install.log`. Установщик не открывает порты UFW автоматически. Для публичного доступа рекомендуется HTTPS reverse proxy и ограничение доступа по IP/VPN. Не публикуйте `.env`.

## Ручной запуск без установщика

```bash
cp .env.example .env
openssl rand -hex 32
# Задайте уникальные POSTGRES_PASSWORD, APP_SECRET и ADMIN_PASSWORD в .env
docker compose up -d --build
docker compose ps
docker compose logs -f app
```

Для Probe задайте `CHEBURCHECK_API_TOKEN`; для Telegram — `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`. Откройте `http://SERVER_IP:7080`.

## Sprut.hub через MQTT

IP Monitor публикует отдельный MQTT-датчик присутствия для каждого контролируемого IP. Используется именно TCP-статус IP Monitor: доступный IP = присутствие, недоступный IP = отсутствие. Проверки Cheburcheck и Probe на этот датчик не влияют.

### Настройка

1. В Sprut.hub включите встроенный MQTT-брокер (по умолчанию порт `44444`) и создайте отдельный MQTT-контроллер, подключённый к нему. Для самого контроллера Sprut.hub укажите `localhost:44444`.
2. В `.env` IP Monitor укажите адрес брокера, доступный **из Docker-контейнера**. Если IP Monitor запущен на том же Raspberry Pi, что и Sprut.hub, укажите LAN-IP Raspberry Pi, а не `localhost`: внутри контейнера localhost указывает на контейнер.
3. Включите MQTT и задайте параметры подключения:
   - `MQTT_ENABLED=true`
   - `MQTT_HOST=IP_RASPBERRY_PI`
   - `MQTT_PORT=44444`
   - при необходимости `MQTT_USERNAME` и `MQTT_PASSWORD` (те же учётные данные, что настроены на брокере).
4. Импортируйте в Sprut.hub через раздел «Каталог» файл `spruthub/ip-monitor-occupancy.json`. Это проверенный шаблон сервиса `OccupancySensor` с характеристикой `OccupancyDetected`: payload `1` преобразуется в `true`, payload `0` — в `false`.
5. Запустите MQTT-контроллер. Если он уже был запущен до публикации retained-сообщений, перезапустите его, чтобы Sprut.hub перечитал топики. При повторном импорте изменённого пользовательского шаблона используйте новое имя файла перед перезагрузкой шаблонов.

### Топики и диагностика

- Состояние IP: `ip-monitor/<IP>/state`; payload `1` — TCP доступен, `0` — TCP недоступен.
- Состояния публикуются с QoS 1 и флагом retain. Retain необходим Sprut.hub для первичного обнаружения MQTT-устройств.
- При подключении к брокеру IP Monitor повторно публикует сохранённые TCP-состояния известных IP.
- Если TCP-проверка завершилась, пока MQTT-брокер недоступен, актуальное состояние сохраняется в очереди в памяти и отправляется после подключения; при каждом подключении дополнительно выполняется полная синхронизация состояний из базы. Результаты публикации и синхронизации записываются в журнал приложения.
- При удалении IP или изменении адреса старый retained-топик очищается.
- `ip-monitor/availability` — служебный статус IP Monitor (`online`/`offline`, Last Will); это не датчик IP.
- Для проверки используйте MQTT Explorer: убедитесь, что у топика `ip-monitor/<IP>/state` payload равен `1` или `0` и установлен Retained.

Если меняете `MQTT_TOPIC_PREFIX`, измените такой же префикс в двух местах шаблона: `modelIds[0]` и `services[0].characteristics[0].link[0].topicGet`. После изменения параметров в `.env` перезапустите приложение: `docker compose restart app`. MQTT-переменные уже перечислены в `.env.example`, зависимость `paho-mqtt` включена в `requirements.txt`.

## Telegram

1. Создайте бота через `@BotFather` и получите токен.
2. Напишите боту `/start`.
3. Получите `chat_id` через `https://api.telegram.org/bot<TOKEN>/getUpdates`.
4. Укажите оба значения в `.env`, затем выполните `docker compose restart app`.

## Настройки

- Интервал задаётся индивидуально для каждого IP; планировщик проверяет наступившие задания раз в минуту.
- `TCP_CHECK_PORTS=443,80,22` — TCP-порты.
- `REQUEST_TIMEOUT_SECONDS=20` — таймаут HTTP / Probe.
- `TELEGRAM_NOTIFY_RECOVERY=true` — сообщение о восстановлении.
- `CHEBURCHECK_PROBE_MIN_INTERVAL_SECONDS=15` — минимальная пауза между стартами Probe-запросов.
- `CHEBURCHECK_PROBE_RETRIES=3` — число повторов при HTTP 429.
- `CHEBURCHECK_PROBE_RETRY_DELAY_SECONDS=30` — начальная задержка повторов; учитывается заголовок `Retry-After`, применяется экспоненциальная задержка (максимум 5 минут).

## API приложения

API не использует логин и пароль. Не публикуйте порт приложения в интернет; ограничьте доступ локальной сетью средствами firewall/маршрутизатора.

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
curl -fsS http://127.0.0.1:7080/api/health
```

## Резервное копирование

```bash
docker compose exec -T db sh -lc 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > backup.sql
```

## Ограничения

- Один контейнер приложения: не масштабируйте app в несколько реплик, чтобы не дублировать планировщик.
- История пока не очищается автоматически.
- Доступность Probe зависит от публичных сканеров и действующего API-токена.
