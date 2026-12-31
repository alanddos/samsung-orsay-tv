"""OTA App Bundle Routes for Zero-Sync Smart TV Updates."""
from __future__ import annotations

import mimetypes
from pathlib import Path

from flask import Blueprint, Response, jsonify, send_from_directory

from core import app_bundle

app_ota_bp = Blueprint("app_ota", __name__)

_ALLOWED_FONT_EXTS = (".ttf", ".otf", ".woff", ".woff2")


def _no_store(resp: Response) -> Response:
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    return resp


@app_ota_bp.route("/api/app/version", methods=["GET"])
@app_ota_bp.route("/api/app/manifest", methods=["GET"])
def api_app_manifest():
    """Return current TV app bundle manifest and deterministic version hash."""
    manifest = app_bundle.get_manifest()
    if not manifest.get("ok"):
        return _no_store(jsonify({"ok": False, "error": "Pasta app nao disponivel"})), 404
    return _no_store(jsonify(manifest)), 200


@app_ota_bp.route("/api/app/body.html", methods=["GET"])
def api_app_body():
    html = app_bundle.get_asset("body_html")
    if html is None:
        return Response("Not available", status=404)
    return _no_store(Response(html, status=200, mimetype="text/html; charset=utf-8"))


@app_ota_bp.route("/api/app/sprite.html", methods=["GET"])
def api_app_sprite():
    html = app_bundle.get_asset("sprite_html")
    if html is None:
        return Response("Not available", status=404)
    return _no_store(Response(html, status=200, mimetype="text/html; charset=utf-8"))


@app_ota_bp.route("/api/app/css/bundle.css", methods=["GET"])
def api_app_bundle_css():
    css = app_bundle.get_asset("css_bundle")
    if css is None:
        return Response("Not available", status=404)
    return _no_store(Response(css, status=200, mimetype="text/css; charset=utf-8"))


@app_ota_bp.route("/api/app/js/bundle.js", methods=["GET"])
def api_app_bundle_js():
    js = app_bundle.get_asset("js_bundle")
    if js is None:
        return Response("Not available", status=404)
    return _no_store(Response(js, status=200, mimetype="application/javascript; charset=utf-8"))


@app_ota_bp.route("/api/app/fonts/<path:asset>", methods=["GET"])
def api_app_font(asset: str):
    root = app_bundle.resolve_app_dir()
    if not root:
        return Response("Not available", status=404)
    fonts_dir = (root / "fonts").resolve()
    candidate = (fonts_dir / asset).resolve()
    try:
        candidate.relative_to(fonts_dir)
    except ValueError:
        return Response("Forbidden", status=403)
    if candidate.suffix.lower() not in _ALLOWED_FONT_EXTS or not candidate.is_file():
        return Response("Not found", status=404)
    mime, _ = mimetypes.guess_type(str(candidate))
    resp = send_from_directory(str(fonts_dir), asset, mimetype=mime or "font/ttf")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp
