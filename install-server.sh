#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_DIR="${ROOT_DIR}/server"
MODELS_DIR="${SERVER_DIR}/models"
MODEL_FILE="${MODELS_DIR}/GigaAM-Dev-Q8_0.gguf"
MODEL_URL="https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF/resolve/main/GigaAM-Dev-Q8_0.gguf"

echo "=== Voice Hub: установка сервера (Docker + GigaAM-Dev + tinyasr) ==="

if ! command -v docker >/dev/null 2>&1; then
  echo "Ошибка: docker не найден. Установите Docker Engine и повторите запуск." >&2
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "Ошибка: плагин 'docker compose' не найден." >&2
  exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "Ошибка: curl не найден." >&2
  exit 1
fi

mkdir -p "${MODELS_DIR}"

if [ -s "${MODEL_FILE}" ]; then
  echo "[1/4] Модель уже скачана: ${MODEL_FILE}"
else
  echo "[1/4] Скачиваю GigaAM-Dev-Q8_0.gguf (~243 МБ) с Hugging Face..."
  PART_FILE="${MODEL_FILE}.part"
  curl -fL --retry 3 -C - "${MODEL_URL}" -o "${PART_FILE}"
  mv "${PART_FILE}" "${MODEL_FILE}"
fi

ENV_FILE="${SERVER_DIR}/.env"
if [ ! -f "${ENV_FILE}" ]; then
  echo "[2/4] Создаю server/.env из server/.env.example..."
  cp "${SERVER_DIR}/.env.example" "${ENV_FILE}"
  if command -v openssl >/dev/null 2>&1; then
    GENERATED_TOKEN="$(openssl rand -hex 24)"
  elif command -v python3 >/dev/null 2>&1; then
    GENERATED_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  else
    GENERATED_TOKEN="$(tr -dc 'a-f0-9' </dev/urandom | head -c 48)"
  fi
  sed "s/^API_TOKEN=.*/API_TOKEN=${GENERATED_TOKEN}/" "${ENV_FILE}" > "${ENV_FILE}.tmp"
  mv "${ENV_FILE}.tmp" "${ENV_FILE}"
  echo "Сгенерирован новый API_TOKEN (сохранён в server/.env):"
  echo "  ${GENERATED_TOKEN}"
else
  echo "[2/4] Файл server/.env уже существует — оставляю без изменений."
fi

echo "[3/4] Собираю и запускаю Docker-контейнер voice-hub..."
(cd "${SERVER_DIR}" && docker compose up -d --build)

echo "[4/4] Проверяю /health..."
for _ in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:8320/health" >/dev/null 2>&1; then
    echo "Сервер запущен и отвечает на http://127.0.0.1:8320/health"
    curl -fsS "http://127.0.0.1:8320/health"
    echo ""
    exit 0
  fi
  sleep 2
done

echo "Контейнер запущен, но /health ещё не ответил. Проверьте: cd server && docker compose logs -f" >&2
exit 1
