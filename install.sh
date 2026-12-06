#!/usr/bin/env bash
set -Eeuo pipefail
APP_DIR="${APP_DIR:-/opt/ip-monitor}";LOG=/var/log/ip-monitor-install.log;SUMMARY=/var/log/ip-monitor-install-summary.txt
touch "$LOG" "$SUMMARY";chmod 600 "$LOG" "$SUMMARY";exec > >(tee -a "$LOG") 2>&1
declare -a RESULTS=();STEP="Старт"
record(){ RESULTS+=("$1: $2");echo "[$1] $2"; }
fail(){ rc=$?;record "$STEP" "ОШИБКА (код $rc)";printf '%s\n' "${RESULTS[@]}" > "$SUMMARY";echo "Сбой; лог $LOG; отчёт $SUMMARY";exit "$rc"; }
trap fail ERR
run(){ STEP="$1";shift;echo "=== $STEP ===";"$@";record "$STEP" "УСПЕШНО"; }
[[ $EUID -eq 0 ]] || { echo "Запустите sudo bash install.sh";exit 1; }
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 ]] || echo "Предупреждение: ожидается Ubuntu 24.04, обнаружена $PRETTY_NAME"
run "Обновление apt" apt-get update
run "Зависимости" apt-get install -y ca-certificates curl openssl
if ! docker compose version >/dev/null 2>&1;then run "Установка Docker" bash -c 'curl -fsSL https://get.docker.com | sh';else record "Docker" "УЖЕ УСТАНОВЛЕН";fi
systemctl enable --now docker
cd "$APP_DIR";[[ -f docker-compose.yml && -f .env.example ]]
if [[ ! -f .env ]];then cp .env.example .env;sed -i "s/CHANGE_ME_DB_PASSWORD/$(openssl rand -hex 24)/" .env;sed -i "s/CHANGE_ME_LONG_RANDOM_SECRET/$(openssl rand -hex 48)/" .env;sed -i "s/CHANGE_ME_ADMIN_PASSWORD/$(openssl rand -hex 18)/" .env;chmod 600 .env;record ".env" "Создан; секреты сгенерированы";else record ".env" "Существующий файл сохранён";fi
run "Проверка Compose" docker compose config --quiet
run "Сборка и запуск" docker compose up -d --build
STEP="Healthcheck";sleep 5;docker compose ps
if curl -fsS "http://127.0.0.1:${HTTP_PORT:-8080}/api/health" >/dev/null;then record "$STEP" "УСПЕШНО";else record "$STEP" "НЕ ПРОЙДЕН — проверьте docker compose logs app";fi
printf '%s\n' "${RESULTS[@]}" > "$SUMMARY";echo "===== ИТОГ =====";printf '%s\n' "${RESULTS[@]}";echo "URL: http://SERVER_IP:${HTTP_PORT:-8080}";echo "Учётные данные: $APP_DIR/.env";echo "Отчёт: $SUMMARY";echo "Лог: $LOG"
