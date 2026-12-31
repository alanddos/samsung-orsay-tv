#!/usr/bin/env python3
"""Shared packager for Samsung Orsay (.zip) and Samsung Tizen (.wgt / app dir)."""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Nao foi possivel carregar {file_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def normalize_proxy_url(raw: str) -> str:
    """Normalize either a bare LAN IP/host (adds http:// and :7833) or full http(s) URL."""
    val = str(raw or "").strip().rstrip("/")
    if not val:
        raise ValueError("Proxy URL vazio")
    if re.match(r"^https?://", val, re.I):
        return val
    if ":" in val:
        return f"http://{val}"
    return f"http://{val}:7833"


def _sub_file(path: Path, patterns) -> None:
    txt = path.read_text(encoding="utf-8")
    for pat, repl in patterns:
        txt = re.sub(pat, repl, txt)
    path.write_text(txt, encoding="utf-8")


def _build_tizen_config_xml(proxy_url: str, version: str = "2.1.4") -> str:
    safe_ver = re.sub(r"[^0-9.]", "", version) or "2.1.4"
    parts = [p for p in safe_ver.split(".") if p]
    while len(parts) < 3:
        parts.append("0")
    tizen_ver = ".".join(parts[:3])
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<widget xmlns="http://www.w3.org/ns/widgets" xmlns:tizen="http://tizen.org/ns/widgets" id="http://meutv.local/MeuTV2" version="{tizen_ver}" viewmodes="maximized">
    <access origin="*" subdomains="true"/>
    <tizen:application id="meutv2app0.MeuTV2" package="meutv2app0" required_version="2.3"/>
    <content src="index.html"/>
    <feature name="http://tizen.org/feature/screen.size.all"/>
    <icon src="icons/icon_115.png"/>
    <tizen:metadata key="http://samsung.com/tv/metadata/prelaunch.support" value="true"/>
    <name>MeuTV2</name>
    <tizen:privilege name="http://tizen.org/privilege/internet"/>
    <tizen:privilege name="http://tizen.org/privilege/tv.inputdevice"/>
    <tizen:privilege name="http://tizen.org/privilege/application.launch"/>
    <tizen:profile name="tv-samsung"/>
    <tizen:setting screen-orientation="landscape" context-menu="enable" background-support="disable" encryption="disable" install-location="auto" hwkey-event="enable"/>
    <description>MeuTV2 ({proxy_url})</description>
</widget>
"""


def _write_zip_from_dir(src_dir: Path, out_zip: Path) -> int:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for base, _, files in os.walk(src_dir):
            for fn in sorted(files):
                full = Path(base) / fn
                zf.write(full, full.relative_to(src_dir).as_posix())
    return out_zip.stat().st_size


def _prepare_stage(proxy_url: str, *, platform: str) -> Path:
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    minify = _load_module("minify", ROOT_DIR / "scripts" / "minify.py")
    app_bundle = _load_module("app_bundle", ROOT_DIR / "proxy" / "core" / "app_bundle.py")

    app_dir = ROOT_DIR / "app"
    src_manifest = app_bundle.get_manifest(app_dir)
    local_version = str(src_manifest.get("version") or "local")
    local_sprite_hash = str(src_manifest.get("sprite_hash") or "")

    stage = Path(tempfile.mkdtemp(prefix=f"meutv-{platform}-"))
    shutil.copytree(app_dir, stage, dirs_exist_ok=True)

    _sub_file(stage / "app.js", [
        (r'(var\s+PROXY_URL\s*=\s*")[^"]*(";)', rf"\g<1>{proxy_url}\g<2>"),
        (r'(var\s+LOG_URL\s*=\s*")[^"]*(";)', rf"\g<1>{proxy_url}/log\g<2>"),
        (r"http://[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+:7833/remote", f"{proxy_url}/remote"),
    ])
    _sub_file(stage / "boot.js", [
        (r'(var\s+MEUTV_DEFAULT_PROXY\s*=\s*")[^"]*(";)', rf"\g<1>{proxy_url}\g<2>"),
        (r'var\s+MEUTV_LOCAL_VERSION\s*=\s*"[^"]*";', f'var MEUTV_LOCAL_VERSION = "{local_version}";'),
        (r'var\s+MEUTV_LOCAL_SPRITE_HASH\s*=\s*"[^"]*";', f'var MEUTV_LOCAL_SPRITE_HASH = "{local_sprite_hash}";'),
    ])
    _sub_file(stage / "index.html", [
        (r"http://[^\"<:]+:7833/remote", f"{proxy_url}/remote"),
    ])

    js = minify.minify_js(
        (stage / "app.js").read_text(encoding="utf-8") + "\n;\n"
        + (stage / "ui.js").read_text(encoding="utf-8") + "\n;\n"
        + "if(window.MeuTVBoot&&window.MeuTVBoot.onBundleExecuted){window.MeuTVBoot.onBundleExecuted();}\n"
    )
    (stage / "bundle.min.js").write_text(js, encoding="utf-8")
    (stage / "app.js").unlink()
    (stage / "ui.js").unlink()
    (stage / "boot.js").write_text(
        minify.minify_js((stage / "boot.js").read_text(encoding="utf-8")), encoding="utf-8"
    )

    css = minify.minify_css(
        (stage / "css" / "style.css").read_text(encoding="utf-8") + "\n"
        + (stage / "css" / "meutv.css").read_text(encoding="utf-8")
    )
    (stage / "css" / "style.min.css").write_text(css, encoding="utf-8")
    (stage / "css" / "style.css").unlink()
    (stage / "css" / "meutv.css").unlink()

    index_path = stage / "index.html"
    html = index_path.read_text(encoding="utf-8")
    html = re.sub(
        r"<!--\s*STATIC_APP_ASSETS_START\s*-->.*?<!--\s*STATIC_APP_ASSETS_END\s*-->",
        "",
        html,
        flags=re.S,
    )
    html = html.replace(
        'id="bootSplash" class="meutv-boot-splash" style="display:none;"',
        'id="bootSplash" class="meutv-boot-splash"',
        1,
    )
    if platform == "tizen":
        orsay_scripts_pat = (
            r'\s*<script[^>]+src="\$MANAGER_WIDGET/Common/API/Widget\.js"[^>]*></script>\s*'
            r'<script[^>]+src="\$MANAGER_WIDGET/Common/API/TVKeyValue\.js"[^>]*></script>\s*'
            r'<script[^>]+src="\$MANAGER_WIDGET/Common/API/Plugin\.js"[^>]*></script>'
        )
        html = re.sub(
            orsay_scripts_pat,
            '\n    <script type="text/javascript" src="$WEBAPIS/webapis/webapis.js"></script>',
            html,
            flags=re.I,
        )
        html = re.sub(
            r"\s*<object[^>]+clsid:SAMSUNG-INFOLINK-AUDIO[^>]*></object>",
            "",
            html,
            flags=re.I,
        )
    if 'src="boot.js"' not in html:
        raise SystemExit("Falha ao manter boot.js em index.html")
    index_path.write_text(html, encoding="utf-8")
    return stage


def build_orsay(widget_ip: str, proxy_raw: str) -> None:
    proxy_url = normalize_proxy_url(proxy_raw or widget_ip)
    stage = _prepare_stage(proxy_url, platform="orsay")
    try:
        _sub_file(stage / "config.xml", [
            (r"(<link itemtype=\"string\">)http://[^<]+(</link>)", rf"\g<1>{proxy_url}\g<2>"),
        ])
        out_zips = [ROOT_DIR / "www" / "Widget" / "MeuTV2.zip", ROOT_DIR / "www" / "MeuTV2.zip"]
        for zp in out_zips:
            _write_zip_from_dir(stage, zp)
        size = out_zips[0].stat().st_size
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rsp stat="ok">
    <list>
        <widget id="MeuTV2">
            <title>MeuTV2</title>
            <compression type="zip" size="{size}"/>
            <description>YouTube, IPTV e Videos do PC - Samsung Orsay</description>
            <download>http://{widget_ip}/Widget/MeuTV2.zip</download>
        </widget>
    </list>
</rsp>
"""
        (ROOT_DIR / "www" / "widgetlist.xml").write_text(xml, encoding="utf-8")
        print(f"Widget MeuTV2 compilado para {widget_ip}: {out_zips[0]} ({size} bytes)")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def build_tizen(proxy_raw: str, out_root: Path | None = None) -> None:
    proxy_url = normalize_proxy_url(proxy_raw)
    tizen_dir = (out_root or (ROOT_DIR / "dist" / "tizen")).resolve()
    app_out = tizen_dir / "app"
    wgt_unsigned = tizen_dir / "MeuTV2-unsigned.wgt"

    stage = _prepare_stage(proxy_url, platform="tizen")
    try:
        (stage / "config.xml").write_text(_build_tizen_config_xml(proxy_url), encoding="utf-8")
        if app_out.exists():
            shutil.rmtree(app_out)
        tizen_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(stage, app_out)
        size = _write_zip_from_dir(stage, wgt_unsigned)

        guide = f"""MeuTV2 - Samsung Tizen 3.0+ (ex.: UN50MU6100G / UN50MU6100GXZD)
Servidor configurado: {proxy_url}

IMPORTANTE: Tizen 3.0 nao aceita .wgt sem assinatura por pendrive USB.
O pacote precisa ser assinado e enviado pela rede (porta 26101) a partir de um PC na mesma rede da TV:

1) Na TV Samsung (UN50MU6100G):
   - Abra Smart Hub -> Apps -> aperte "12345" no controle.
   - Ative "Developer Mode" (ON) e coloque o IP do PC da rede da TV.
   - Desligue a TV da tomada (ou segure Power 3s) e ligue novamente.

2) No PC da rede da TV (com Tizen Studio + TV Extensions instalado):
   - Tools -> Device Manager -> Remote Device Manager -> "+" -> IP da TV -> Conectar.
   - Tools -> Certificate Manager -> gere/use um perfil Samsung (Author + Distributor com o DUID da TV).
   - No terminal/prompt:
       tizen package -t wgt -s <NOME_DO_PERFIL> -- "{wgt_unsigned.name}"
       tizen install -n MeuTV2.wgt -t <ID_DA_TV>
   - Ou importe a pasta "{app_out.name}/" no Tizen Studio -> Run As -> Tizen Web Application.

3) Depois de instalado 1 vez, futuras atualizacoes de tela/app descem via OTA do servidor ({proxy_url}).
"""
        (tizen_dir / "INSTALAR_TIZEN.txt").write_text(guide, encoding="utf-8")
        print(f"Tizen MeuTV2 gerado para {proxy_url}:")
        print(f"  Projeto:  {app_out}")
        print(f"  Pacote:   {wgt_unsigned} ({size} bytes - requer assinatura Samsung)")
        print(f"  Guia:     {tizen_dir / 'INSTALAR_TIZEN.txt'}")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Empacota MeuTV2 para Samsung Orsay ou Tizen.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_o = sub.add_parser("orsay", help="Gera www/Widget/MeuTV2.zip + www/widgetlist.xml")
    p_o.add_argument("widget_ip")
    p_o.add_argument("proxy_url", nargs="?", default="")

    p_t = sub.add_parser("tizen", help="Gera dist/tizen/app e dist/tizen/MeuTV2-unsigned.wgt")
    p_t.add_argument("proxy_url", nargs="?", default="https://tv.agilsystem.com.br")

    args = ap.parse_args()
    if args.cmd == "orsay":
        build_orsay(args.widget_ip, args.proxy_url or args.widget_ip)
    elif args.cmd == "tizen":
        build_tizen(args.proxy_url)


if __name__ == "__main__":
    main()
