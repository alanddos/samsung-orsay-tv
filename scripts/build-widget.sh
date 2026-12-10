#!/usr/bin/env bash
set -euo pipefail

# Atualiza o IP local do servidor nos arquivos do widget e gera www/Widget/MeuTV2.zip + www/widgetlist.xml
# O pacote final é montado em um diretório temporário: nenhum arquivo-fonte é alterado.
# JS/CSS são concatenados e minificados; fontes já são subsets em app/fonts.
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
import os, re, shutil, sys, tempfile, zipfile
from pathlib import Path

root = Path(os.environ["ROOT_DIR"])
ip = os.environ["TARGET_IP"]
proxy_ip = os.environ["PROXY_IP"]

sys.path.insert(0, str(root / "scripts"))
import minify  # noqa: E402

app_dir = root / "app"
stage = Path(tempfile.mkdtemp(prefix="meutv-widget-"))
shutil.copytree(app_dir, stage, dirs_exist_ok=True)

def sub_file(path: Path, patterns):
    txt = path.read_text(encoding="utf-8")
    for pat, repl in patterns:
        txt = re.sub(pat, repl, txt)
    path.write_text(txt, encoding="utf-8")

sub_file(stage / "app.js", [
    (r'(var\s+PROXY_URL\s*=\s*")http://[^":]+(:7833")', rf'\g<1>http://{proxy_ip}\g<2>'),
    (r'(var\s+LOG_URL\s*=\s*")http://[^"/]+(/log")', rf'\g<1>http://{proxy_ip}:7833\g<2>'),
    (r'http://[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+:7833/remote', f'http://{proxy_ip}:7833/remote'),
])
sub_file(stage / "index.html", [
    (r'http://[^"<:]+:7833/remote', f'http://{proxy_ip}:7833/remote'),
])
sub_file(stage / "config.xml", [
    (r'(<link itemtype="string">)http://[^<]+(</link>)', rf'\g<1>http://{proxy_ip}:7833\g<2>'),
])

# Bundle + minify JS (engine first, UI layer last).
js = minify.minify_js(
    (stage / "app.js").read_text(encoding="utf-8") + "\n;\n" +
    (stage / "ui.js").read_text(encoding="utf-8")
)
(stage / "bundle.min.js").write_text(js, encoding="utf-8")
(stage / "app.js").unlink()
(stage / "ui.js").unlink()

css = minify.minify_css(
    (stage / "css" / "style.css").read_text(encoding="utf-8") + "\n" +
    (stage / "css" / "meutv.css").read_text(encoding="utf-8")
)
(stage / "css" / "style.min.css").write_text(css, encoding="utf-8")
(stage / "css" / "style.css").unlink()
(stage / "css" / "meutv.css").unlink()

index_path = stage / "index.html"
html = index_path.read_text(encoding="utf-8")
html = re.sub(
    r'<script type="text/javascript"[^>]*src="app\.js"[^>]*></script>\s*<script type="text/javascript"[^>]*src="ui\.js"[^>]*></script>',
    '<script type="text/javascript" charset="utf-8" src="bundle.min.js"></script>',
    html,
)
html = re.sub(
    r'<link rel="stylesheet" type="text/css" href="css/style\.css" />\s*<link rel="stylesheet" type="text/css" href="css/meutv\.css" />',
    '<link rel="stylesheet" type="text/css" href="css/style.min.css" />',
    html,
)
if 'bundle.min.js' not in html or 'style.min.css' not in html:
    raise SystemExit("Falha ao apontar index.html para os bundles minificados")
index_path.write_text(html, encoding="utf-8")

out_zips = [root / "www" / "Widget" / "MeuTV2.zip", root / "www" / "MeuTV2.zip"]
(root / "www" / "Widget").mkdir(parents=True, exist_ok=True)
for zp in out_zips:
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for base, _, files in os.walk(stage):
            for fn in sorted(files):
                full = Path(base) / fn
                zf.write(full, full.relative_to(stage).as_posix())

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
shutil.rmtree(stage, ignore_errors=True)
print(f"Widget MeuTV2 compilado para {ip}: {out_zips[0]} ({size} bytes)")
PY
