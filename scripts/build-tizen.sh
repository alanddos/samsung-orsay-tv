#!/usr/bin/env bash
set -euo pipefail

# Gera projeto Tizen 3.0+ (dist/tizen/app + dist/tizen/MeuTV2-unsigned.wgt) para Samsung Tizen TV
# (ex.: UN50MU6100G / UN50MU6100GXZD) apontando para servidor externo HTTPS ou LAN.
# Uso: build-tizen.sh [URL_SERVIDOR_PROXY]
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROXY_URL="${1:-https://tv.agilsystem.com.br}"

python3 "${ROOT_DIR}/scripts/widget_pack.py" tizen "${PROXY_URL}"
