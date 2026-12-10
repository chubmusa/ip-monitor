#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/opt/ip-monitor}"
LOG="/var/log/ip-monitor-install.log"
SUMMARY="/var/log/ip-monitor-install-summary.txt"
STEP="Старт"
declare -a RESULTS=()

if [[ $EUID -ne 0 ]]; then
  echo "Запустите установщик с sudo: sudo bash install.sh"
  exit 1
fi

touch "$LOG" "$SUMMARY"
chmod 600 "$LOG" "$SUMMARY"
exec > >(tee -a "$LOG") 2>&1

record() {
  RESULTS+=("$1: $2")
  echo "[$1] $2"
}

finish_report() {
  printf '%s\n' "${RESULTS[@]}" > "$SUMMARY"
}

on_error() {
  local rc=$?
  trap - ERR
  record "$STEP" "ОШИБКА (код $rc)"
  finish_report
  echo "Установка прервана. Лог: $LOG; отчёт: $SUMMARY"
  exit "$rc"
}
trap on_error ERR

run() {
  STEP="$1"
  shift
  echo
  echo "===== $STEP ====="
  "$@"
  record "$STEP" "УСПЕШНО"
}

echo "IP Monitor — установщик для Debian / Ubuntu"
echo "Каталог приложения: $APP_DIR"

if [[ ! -r /etc/os-release ]]; then
  echo "Не удалось определить операционную систему: отсутствует /etc/os-release"
  exit 1
fi
# shellcheck disable=SC1091
. /etc/os-release

case "$ID:$VERSION_ID" in
  debian:12)
    OS_LABEL="Debian 12 (Bookworm)"
    ;;
  ubuntu:24.04)
    OS_LABEL="Ubuntu 24.04 LTS"
    ;;
  ubuntu:26.04)
    OS_LABEL="Ubuntu 26.04 LTS"
    ;;
  *)
    echo "Неподдерживаемая ОС: ${PRETTY_NAME:-$ID $VERSION_ID}"
    echo "Поддерживаются Debian 12, Ubuntu 24.04 и Ubuntu 26.04."
    exit 1
    ;;
esac
record "ОС" "$OS_LABEL"

ARCH="$(dpkg --print-architecture)"
case "$ARCH" in
  amd64|arm64)
    record "Архитектура" "$ARCH — поддерживается"
    ;;
  *)
    echo "Неподдерживаемая архитектура: $ARCH. Поддерживаются amd64 и arm64."
    exit 1
    ;;
esac

run "Обновление списка пакетов" apt-get update
run "Установка системных зависимостей" apt-get install -y ca-certificates curl openssl

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  STEP="Установка Docker Engine и Compose"
  echo
  echo "===== $STEP ====="
  curl -fsSL https://get.docker.com -o /tmp/ip-monitor-get-docker.sh
  sh /tmp/ip-monitor-get-docker.sh
  rm -f /tmp/ip-monitor-get-docker.sh
  docker compose version
  record "$STEP" "УСПЕШНО"
else
  record "Docker Engine и Compose" "УЖЕ УСТАНОВЛЕНЫ"
fi

run "Включение Docker" systemctl enable --now docker

if [[ ! -d "$APP_DIR" ]]; then
  echo "Каталог $APP_DIR не найден."
  echo "Сначала клонируйте проект: git clone https://github.com/chubmusa/ip-monitor.git $APP_DIR"
  exit 1
fi
cd "$APP_DIR"
if [[ ! -f docker-compose.yml || ! -f .env.example ]]; then
  echo "В $APP_DIR не найдены docker-compose.yml и/или .env.example"
  exit 1
fi
record "Проверка файлов проекта" "УСПЕШНО"

if [[ ! -f .env ]]; then
  cp .env.example .env
  DB_PASSWORD="$(openssl rand -hex 24)"
  APP_SECRET="$(openssl rand -hex 48)"
  ADMIN_PASSWORD="$(openssl rand -hex 18)"
  sed -i "s/CHANGE_ME_DB_PASSWORD/$DB_PASSWORD/g" .env
  sed -i "s/CHANGE_ME_LONG_RANDOM_SECRET/$APP_SECRET/g" .env
  sed -i "s/CHANGE_ME_ADMIN_PASSWORD/$ADMIN_PASSWORD/g" .env
  chmod 600 .env
  record ".env" "Создан; секреты сгенерированы автоматически"
else
  chmod 600 .env
  record ".env" "Существующий файл сохранён без изменений"
fi

# Read HTTP_PORT without sourcing the .env file as shell code.
HTTP_PORT="$(sed -n 's/^HTTP_PORT=//p' .env | tail -n 1 | tr -d '\r\"' | xargs)"
HTTP_PORT="${HTTP_PORT:-7080}"
if [[ ! "$HTTP_PORT" =~ ^[0-9]{1,5}$ ]] || (( HTTP_PORT < 1 || HTTP_PORT > 65535 )); then
  echo "Некорректное значение HTTP_PORT в .env: $HTTP_PORT"
  exit 1
fi

run "Проверка конфигурации Docker Compose" docker compose config --quiet
run "Сборка и запуск IP Monitor" docker compose up -d --build

STEP="Проверка доступности приложения"
echo
echo "===== $STEP ====="
HEALTH_OK=0
for attempt in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$HTTP_PORT/api/health" >/dev/null; then
    HEALTH_OK=1
    break
  fi
  sleep 2
done

if [[ "$HEALTH_OK" -eq 1 ]]; then
  record "$STEP" "УСПЕШНО"
else
  record "$STEP" "НЕ ПРОЙДЕН — проверьте docker compose logs app"
fi

echo
echo "===== Состояние контейнеров ====="
docker compose ps

finish_report
echo
echo "===== ИТОГ УСТАНОВКИ ====="
printf '%s\n' "${RESULTS[@]}"
echo
echo "Панель: http://SERVER_IP:$HTTP_PORT"
echo "Логин и пароль: $APP_DIR/.env"
echo "Лог установки: $LOG"
echo "Итоговый отчёт: $SUMMARY"
echo
echo "Telegram и Cheburcheck Probe можно настроить позже в файле $APP_DIR/.env."

if [[ "$HEALTH_OK" -ne 1 ]]; then
  echo "Приложение не ответило на healthcheck. Выполните: cd $APP_DIR && docker compose logs --tail=150 app"
  exit 1
fi
