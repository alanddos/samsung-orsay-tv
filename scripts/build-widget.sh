#!/usr/bin/env bash
set -euo pipefail

# Atualiza o IP local do servidor nos arquivos do widget e gera www/Widget/MeuTV2.zip + www/widgetlist.xml
# Uso: build-widget.sh [IP_SERVIDOR_WIDGET] [IP_PROXY_MEUTV]
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_IP="${1:-${HOST_IP:-}}"

if [[ -z "${TARGET_IP}" && -f "${ROOT_DIR}/.env" ]]; then
  TARGET_IP="$(grep -E '^HOST_IP=' "${ROOT_DIR}/.env" | head -n1 | cut -d'=' -f2- | tr -d '[:space:]"\x27' || true)"
fi

if [[ -z "${TARGET_IP}" ]]; then
  TARGET_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
fi

if [[ -z "${TARGET_IP}" ]]; then
  echo "Uso: $0 <IP_SERVIDOR_WIDGET> [IP_PROXY_MEUTV]"
  echo "Exemplo: $0 192.168.100.73 192.168.100.217"
  exit 1
fi

PROXY_IP="${2:-${TARGET_IP}}"
export ROOT_DIR TARGET_IP PROXY_IP

python3 - <<'PY'
import os, re, zipfile
from pathlib import Path

root = Path(os.environ["ROOT_DIR"])
ip = os.environ["TARGET_IP"]
proxy_ip = os.environ["PROXY_IP"]

def sub_file(rel_path: str, patterns):
    p = root / rel_path
    txt = p.read_text(encoding="utf-8")
    for pat, repl in patterns:
        txt = re.sub(pat, repl, txt)
    p.write_text(txt, encoding="utf-8")

sub_file("app/app.js", [
    (r'(var\s+PROXY_URL\s*=\s*")http://[^":]+(:7833")', rf'\g<1>http://{proxy_ip}\g<2>'),
    (r'(var\s+LOG_URL\s*=\s*")http://[^"/]+(/log")', rf'\g<1>http://{proxy_ip}:7833\g<2>'),
    (r'http://[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+:7833/remote', f'http://{proxy_ip}:7833/remote'),
])
sub_file("app/index.html", [
    (r'http://[^"<:]+:7833/remote', f'http://{proxy_ip}:7833/remote'),
])
sub_file("app/config.xml", [
    (r'(<link itemtype="string">)http://[^<]+(</link>)', rf'\g<1>http://{proxy_ip}:7833\g<2>'),
])

app_dir = root / "app"
out_zips = [root / "www" / "Widget" / "MeuTV2.zip", root / "www" / "MeuTV2.zip"]
(root / "www" / "Widget").mkdir(parents=True, exist_ok=True)
for zp in out_zips:
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for base, _, files in os.walk(app_dir):
            for fn in sorted(files):
                full = Path(base) / fn
                zf.write(full, full.relative_to(app_dir).as_posix())

size = out_zips[0].stat().st_size
xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rsp stat="ok">
    <list>
        <widget id="MeuTV2">
            <title>MeuTV2</title>
            <compression type="zip" size="{size}"/>
            <description>YouTube, IPTV e Videos do PC - Samsung Orsay</description>
            <download>http://{ip}/Widget/MeuTV2.zip</download>
        </widget>
    </list>
</rsp>
"""
(root / "www" / "widgetlist.xml").write_text(xml, encoding="utf-8")
print(f"Widget MeuTV2 compilado para {ip}: {out_zips[0]} ({size} bytes)")
PY
