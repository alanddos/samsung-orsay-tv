#!/usr/bin/env bash
set -euo pipefail

# Atualiza o IP local do servidor nos arquivos do widget Orsay e gera www/Widget/MeuTV2.zip + www/widgetlist.xml
# Uso: build-widget.sh [IP_SERVIDOR_WIDGET] [IP_OU_URL_PROXY_MEUTV]
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_IP="${1:-${HOST_IP:-}}"

if [[ -z "${TARGET_IP}" && -f "${ROOT_DIR}/.env" ]]; then
  TARGET_IP="$(grep -E '^HOST_IP=' "${ROOT_DIR}/.env" | head -n1 | cut -d'=' -f2- | tr -d '[:space:]"\x27' || true)"
fi

if [[ -z "${TARGET_IP}" ]]; then
  TARGET_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
fi

if [[ -z "${TARGET_IP}" ]]; then
  echo "Uso: $0 <IP_SERVIDOR_WIDGET> [IP_OU_URL_PROXY_MEUTV]"
  echo "Exemplo: $0 192.168.100.73 192.168.100.217"
  exit 1
fi

PROXY_TARGET="${2:-${TARGET_IP}}"
exec python3 "${ROOT_DIR}/scripts/widget_pack.py" orsay "${TARGET_IP}" "${PROXY_TARGET}"
