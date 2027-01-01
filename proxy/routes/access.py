"""Token/code access gate, invite login, logout, and admin access APIs.

Public requests (tunnel/domain or CF headers) must present a valid signed
session cookie created via ``/entrar`` (access code) or ``/entrar/<token>``.
LAN requests stay open for the TV player/streaming endpoints so Samsung Orsay TV
keeps working, while admin/management endpoints (``/admin``, ``/remote``,
``/api/system/*``, ``/api/access/*``, playlists, cast controls) ALWAYS require an
authenticated ``admin`` session even on LAN.
"""
from __future__ import annotations

import html
import ipaddress
import os
from typing import Optional

from flask import Blueprint, Response, g, jsonify, redirect, request

from core import access, device_scope, iptv_offload

access_bp = Blueprint("access", __name__)

_PUBLIC_EXACT = {
    "/health",
    "/sair",
    "/entrar",
    "/parear",
    "/api/device/pair",
    "/api/access/me",
    "/api/access/enter",
    "/api/access/logout",
    "/api/access/setup-admin",
    "/api/iptv/lease/open",
    "/api/iptv/lease/heartbeat",
    "/api/iptv/lease/release",
}
_PUBLIC_PREFIXES = ("/entrar/", "/parear/")
_PUBLIC_PLAY_ASSETS = ("/play/player.js",)
_PUBLIC_PLAY_VENDOR_PREFIX = "/play/vendor/"
_PUBLIC_APP_PREFIX = "/api/app/"
_STREAM_LEASE_PATHS = ("/stream.ts", "/stream.mp4")
_LEASE_RELAY_PATHS = ("/api/iptv/hls", "/api/iptv/hls_seg", "/api/iptv/ts_relay")

# Paths reserved for the administrator token (required on public AND LAN).
ADMIN_EXACT = {"/admin", "/remote", "/api/devices"}
ADMIN_PREFIXES = (
    "/api/system/",
    "/api/access/",
    "/api/devices/",
    "/api/remote/",
    "/api/iptv/playlist",
    "/api/iptv/cleanup",
    "/api/iptv/review-slow",
    "/api/iptv/sync",
    "/api/iptv/epg/refresh",
)
ADMIN_CONTROL_EXACT = {
    "/pause",
    "/playpause",
    "/toggle",
    "/stop",
    "/next",
    "/previous",
    "/cast",
    "/queue/play",
    "/queue/clear",
}
# Local PC media stays blocked for family sessions (and unauthenticated public users).
FAMILY_BLOCKED_EXACT = {"/local_stream.ts"}
FAMILY_BLOCKED_PREFIXES = ("/api/local/", "/remote_media/")

_PAGE_STYLE = (
    "body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#0b0f17;color:#e2e8f0;"
    "margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;box-sizing:border-box}"
    ".box{max-width:440px;width:100%;background:#161e2e;border:1px solid #26334d;border-radius:14px;padding:26px;box-sizing:border-box}"
    "h1{font-size:20px;color:#60a5fa;margin:0 0 10px}p{font-size:15px;line-height:1.5;color:#cbd5e1;margin:8px 0}"
    "label{display:block;font-size:13px;color:#94a3b8;margin:12px 0 6px}"
    "input{width:100%;box-sizing:border-box;padding:12px 14px;border-radius:10px;border:1px solid #334155;background:#0b1220;"
    "color:#f8fafc;font-size:16px;outline:none}input:focus{border-color:#60a5fa}"
    "input.code{text-transform:uppercase;letter-spacing:0.14em;text-align:center;font-weight:700;font-size:19px}"
    "button{width:100%;margin-top:14px;padding:12px 16px;border-radius:10px;border:0;background:#2563eb;color:#fff;"
    "font-size:15px;font-weight:700;cursor:pointer}button:hover{background:#1d4ed8}"
    ".err{background:#450a0a;border:1px solid #dc2626;color:#fca5a5;border-radius:9px;padding:10px 12px;font-size:13px;margin:10px 0}"
    ".ok{background:#064e3b;border:1px solid #059669;color:#a7f3d0;border-radius:9px;padding:12px;font-size:13px;margin:12px 0;word-break:break-all}"
    ".mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:16px;font-weight:700;letter-spacing:0.12em}"
    "a{color:#93c5fd}small{color:#94a3b8;font-size:12px;display:block;margin-top:14px}"
)


def _page(title: str, message: str, extra: str = "", status: int = 403) -> Response:
    body = (
        "<!DOCTYPE html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<meta name=\"referrer\" content=\"no-referrer\">"
        f"<title>{html.escape(title)} - MeuTV</title><style>{_PAGE_STYLE}</style></head>"
        f"<body><div class=\"box\"><h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(message)}</p>{extra}"
        "<small>MeuTV</small></div></body></html>"
    )
    resp = Response(body, status=status, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _is_https(req) -> bool:
    proto = (req.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    return bool(req.is_secure or proto == "https")


def _clear_cookie(resp: Response, req) -> None:
    secure = _is_https(req)
    try:
        resp.delete_cookie(access.COOKIE_NAME, path="/", secure=secure, httponly=True, samesite="Lax")
    except TypeError:
        resp.delete_cookie(access.COOKIE_NAME, path="/")


def _set_session_cookie(resp: Response, req, rec: dict) -> None:
    cookie_val, max_age = access.make_session(rec)
    resp.set_cookie(
        access.COOKIE_NAME,
        cookie_val,
        max_age=max_age,
        httponly=True,
        secure=_is_https(req),
        samesite="Lax",
        path="/",
    )
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"


def _is_lan_host(host_header: str) -> bool:
    host = str(host_header or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):
        host = host.split("]")[0].lstrip("[")
    else:
        host = host.split(":")[0]
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return bool(ip.is_private or ip.is_loopback or ip.is_link_local)
    except ValueError:
        return False


def _is_strict_lan_request(req) -> bool:
    if req.headers.get("CF-Connecting-IP") or req.headers.get("CF-Ray"):
        return False
    return _is_lan_host(req.host)


def _extract_session_token(req) -> Tuple[str, str]:
    """Read signed session token from cookie, Authorization Bearer, X-Access-Token, or ?st=."""
    cookie_val = (req.cookies.get(access.COOKIE_NAME) or "").strip()
    if cookie_val:
        return cookie_val, "cookie"
    auth_hdr = (req.headers.get("Authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        if tok:
            return tok, "bearer"
    hdr_tok = (req.headers.get("X-Access-Token") or "").strip()
    if hdr_tok:
        return hdr_tok, "header"
    q_tok = (req.args.get("st") or "").strip()
    if q_tok:
        return q_tok, "query"
    return "", "none"


def auth_required_for_request(req) -> bool:
    """True when general app/TV routes require a valid session token/cookie.

    Rules:
    - Public/tunnel/CF requests always require auth.
    - Explicit ``MEUTV_AUTH_REQUIRED=1`` enforces auth everywhere.
    - Explicit ``MEUTV_AUTH_OPEN_LAN=1`` (or ``MEUTV_AUTH_REQUIRED=0`` on LAN)
      allows anonymous LAN fallback only if desired.
    - By default, once an active admin exists, LAN devices also require a code
      so no anonymous device slips through without an account.
    """
    raw_force = (os.environ.get("MEUTV_AUTH_REQUIRED") or "").strip().lower()
    if raw_force in ("1", "true", "yes", "on"):
        return True
    if not _is_strict_lan_request(req):
        return True
    raw_open = os.environ.get("MEUTV_AUTH_OPEN_LAN")
    if raw_open is not None and raw_open.strip() != "":
        return raw_open.strip().lower() in ("0", "false", "no", "off")
    if raw_force in ("0", "false", "no", "off"):
        return False
    return access.has_active_admin()


def is_admin_path(path: str, method: str = "GET") -> bool:
    p = str(path or "/")
    m = str(method or "GET").upper()
    if p == "/api/access/stream-token":
        return False
    if p in ADMIN_EXACT:
        return True
    for pfx in ADMIN_PREFIXES:
        if p == pfx or p.startswith(pfx):
            return True
    if p == "/play":
        return m == "POST"
    if p in ADMIN_CONTROL_EXACT:
        return True
    if p.startswith("/queue/"):
        return True
    if p == "/queue" and m != "GET":
        return True
    return False


def _is_public_request(path: str, method: str) -> bool:
    """Pages/assets and lease-token APIs that must work without a session cookie.

    ``/play`` GET is the public HTTP offload player page (authenticated by its
    signed lease token); POST ``/play`` remains an admin cast control.
    """
    if path in _PUBLIC_EXACT or any(path.startswith(p) for p in _PUBLIC_PREFIXES):
        return True
    if str(method or "GET").upper() == "GET":
        if path == "/play" or path in _PUBLIC_PLAY_ASSETS:
            return True
        if path.startswith(_PUBLIC_PLAY_VENDOR_PREFIX) or path.startswith(_PUBLIC_APP_PREFIX):
            return True
    return False


def _account_for_lease(lease: dict) -> Optional[dict]:
    acct_id = str(lease.get("account_id") or "").strip()
    if not acct_id:
        return {"id": "", "name": str(lease.get("account_name") or ""), "role": "family", "status": "active"}
    try:
        acct = access.get_token(acct_id)
    except Exception:
        acct = None
    if not acct or str(acct.get("status") or "active") != "active":
        return None
    return acct


def _lease_stream_auth(req, path: str) -> Optional[dict]:
    """Authorize a /stream or client relay request carrying a valid ``?lt=`` lease."""
    if req.method not in ("GET", "HEAD"):
        return None
    if path in _LEASE_RELAY_PATHS:
        lt = (req.args.get("lt") or "").strip()
        u = (req.args.get("u") or "").strip()
        sig = (req.args.get("sig") or "").strip()
        try:
            lease, target = iptv_offload.verify_relay_url(lt, u, sig)
        except Exception:
            lease, target = None, ""
        if not lease or not target:
            return None
        return _account_for_lease(lease)
    if path not in _STREAM_LEASE_PATHS:
        return None
    lt = (req.args.get("lt") or "").strip()
    b64 = (req.args.get("b64") or "").strip()
    if not lt or not b64:
        return None
    try:
        lease = iptv_offload.authorize_proxy_stream_request(lt, b64)
    except Exception:
        lease = None
    if not lease:
        return None
    acct = _account_for_lease(lease)
    if not acct:
        return None
    return acct


def _is_family_blocked_path(path: str) -> bool:
    p = str(path or "/")
    if p in FAMILY_BLOCKED_EXACT:
        return True
    return any(p == pfx or p.startswith(pfx) for pfx in FAMILY_BLOCKED_PREFIXES)


def _safe_next_target(raw_next: str, role: str) -> str:
    if role != "admin":
        return "/tv"
    nxt = str(raw_next or "").strip()
    if nxt.startswith("/") and not nxt.startswith("//") and not nxt.startswith("/\\"):
        return nxt
    return "/admin"


def _access_message(reason: str) -> str:
    if reason == "expired":
        return "Seu acesso expirou. Peça um novo código ao administrador."
    if reason == "revoked":
        return "Este acesso foi revogado. Peça um novo código ao administrador."
    if reason == "missing":
        return "Digite o código de acesso que você recebeu para abrir a MeuTV."
    return "Código inválido ou sessão expirada. Confira o código com o administrador."


def _wants_json(req) -> bool:
    path = req.path or ""
    if path.startswith("/api/"):
        return True
    if req.is_json:
        return True
    if (req.headers.get("Accept") or "").lower().startswith("application/json"):
        return True
    if req.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    return False


def _render_login_page(
    next_url: str = "",
    error_msg: str = "",
    title: str = "Entrar na MeuTV",
    subtitle: str = "Digite o código de acesso que você recebeu (ou abra o link de convite).",
    status: int = 200,
) -> Response:
    err_html = f'<div class="err">{html.escape(error_msg)}</div>' if error_msg else ""
    safe_next = html.escape(next_url or "", quote=True)
    extra = (
        f'{err_html}'
        '<form method="post" action="/entrar">'
        f'<input type="hidden" name="next" value="{safe_next}">'
        '<label for="codeInp">Código de acesso</label>'
        '<input id="codeInp" name="code" class="code" type="text" autocomplete="one-time-code" '
        'placeholder="ABCD-EFGH" maxlength="64" autofocus required>'
        '<button type="submit">Entrar</button>'
        '</form>'
    )
    return _page(title, subtitle, extra=extra, status=status)


def _render_admin_setup_page() -> Response:
    extra = (
        '<div id="setupBox">'
        '<label for="admName">Nome do Administrador</label>'
        '<input id="admName" type="text" value="Alan" maxlength="60">'
        '<label for="admCode">Código Admin pessoal (mín. 6 letras/números, ou deixe vazio para gerar)</label>'
        '<input id="admCode" class="code" type="text" placeholder="Ex: MEUTV99">'
        '<button id="setupBtn" type="button" onclick="createAdmin()">Criar Acesso Admin</button>'
        '<div id="setupMsg"></div>'
        '</div>'
        '<script>'
        'function createAdmin(){'
        'var btn=document.getElementById("setupBtn"),msg=document.getElementById("setupMsg");'
        'btn.disabled=true;msg.innerHTML="";'
        'fetch("/api/access/setup-admin",{method:"POST",headers:{"Content-Type":"application/json"},'
        'body:JSON.stringify({name:document.getElementById("admName").value,code:document.getElementById("admCode").value})})'
        '.then(function(r){return r.json().then(function(d){return{ok:r.ok,d:d};});})'
        '.then(function(res){'
        'btn.disabled=false;'
        'if(!res.ok||!res.d.ok){msg.innerHTML="<div class=\\"err\\">"+(res.d.error||"Erro ao criar admin")+"</div>";return;}'
        'msg.innerHTML="<div class=\\"ok\\"><div><b>Acesso admin criado e conectado!</b></div>'
        '<div style=\\"margin-top:8px\\">Seu código: <span class=\\"mono\\">"+res.d.code+"</span></div>'
        '<div style=\\"margin-top:10px\\"><a href=\\"/admin\\" style=\\"color:#fff;font-weight:700\\">Abrir Painel Admin →</a></div></div>";'
        '}).catch(function(e){btn.disabled=false;msg.innerHTML="<div class=\\"err\\">Erro de rede: "+e+"</div>";});'
        '}'
        '</script>'
    )
    return _page(
        "Configurar Administrador",
        "Nenhum administrador foi cadastrado ainda. Defina seu código de administrador na rede local para liberar /admin.",
        extra=extra,
        status=200,
    )


def _record_login_device(rec: Dict[str, Any], payload: Optional[Dict[str, Any]] = None) -> None:
    """Attach the incoming physical device to the newly authenticated account."""
    pl = payload if isinstance(payload, dict) else {}
    dev = (
        request.headers.get("X-Device-Id")
        or pl.get("device_id")
        or pl.get("deviceId")
        or request.args.get("device")
        or ""
    ).strip()
    try:
        access.touch_token(rec["id"], dev)
        if dev and device_scope.is_valid_device_id(dev) and dev != device_scope.DEFAULT_DEVICE_ID:
            inferred = device_scope.infer_client_from_device_id(dev)
            client_kind = str(pl.get("client") or inferred or ("web" if pl else "")).strip()
            dev_name = str(pl.get("device_name") or "").strip()
            def_name = str(pl.get("default_name") or "").strip()
            device_scope.register_device(
                dev,
                name=dev_name,
                default_name=def_name,
                client=client_kind,
                claim_legacy=False,
                account_id=rec["id"],
                account_name=rec.get("name") or "",
            )
    except Exception:
        pass


@access_bp.route("/entrar", methods=["GET", "POST"])
@access_bp.route("/api/access/enter", methods=["POST"])
def enter_form():
    """Render code entry form or exchange an access code/token for a signed session."""
    if request.method == "GET":
        nxt = request.args.get("next") or ""
        return _render_login_page(next_url=nxt, status=200)

    payload = request.get_json(silent=True) or {}
    raw_cred = (
        request.form.get("code")
        or request.form.get("token")
        or payload.get("code")
        or payload.get("token")
        or ""
    ).strip()
    raw_next = (request.form.get("next") or payload.get("next") or "").strip()

    rec, reason = access.validate_credential(raw_cred)
    if not rec:
        msg = _access_message(reason)
        if _wants_json(request):
            return jsonify({"ok": False, "error": "invalid_code", "reason": reason, "message": msg}), 403
        return _render_login_page(next_url=raw_next, error_msg=msg, status=403)

    role = rec.get("role") or "family"
    target = _safe_next_target(raw_next, role)
    _record_login_device(rec, payload)

    session_token, max_age = access.make_session(rec)
    if _wants_json(request):
        resp = jsonify({
            "ok": True,
            "id": rec["id"],
            "role": role,
            "name": rec.get("name") or "",
            "plan": rec.get("plan") or "",
            "account_profile": f"acct_{rec['id']}",
            "session_token": session_token,
            "expires_in": max_age,
            "redirect": target,
        })
    else:
        resp = redirect(target, code=302)
    _set_session_cookie(resp, request, rec)
    return resp


@access_bp.route("/entrar/<secret>", methods=["GET"])
def enter_with_token(secret: str):
    """Validate invite token (or code), set HttpOnly session cookie and redirect."""
    rec, reason = access.validate_credential(secret)
    if not rec:
        msg = _access_message(reason)
        return _render_login_page(error_msg=msg, title="Acesso não autorizado", subtitle=msg, status=403)
    target = "/admin" if rec.get("role") == "admin" else "/tv"
    resp = redirect(target, code=302)
    _set_session_cookie(resp, request, rec)
    _record_login_device(rec)
    return resp


@access_bp.route("/sair", methods=["GET"])
@access_bp.route("/api/access/logout", methods=["GET", "POST"])
def logout():
    """Clear the session cookie (used to switch access or leave admin mode)."""
    if _wants_json(request) or request.path == "/api/access/logout":
        resp = jsonify({"ok": True})
    else:
        resp = _page(
            "Acesso encerrado",
            "Você saiu neste navegador.",
            extra='<p><a href="/entrar">Entrar com outro código</a></p>',
            status=200,
        )
    _clear_cookie(resp, request)
    return resp


@access_bp.route("/api/access/me", methods=["GET"])
def access_me():
    """Describe the active session (safe metadata only, never exposes secrets)."""
    tok_val, via = _extract_session_token(request)
    rec, reason = access.parse_session(tok_val) if tok_val else (None, "missing")
    role = (rec.get("role") or "family") if rec else ""
    account_profile = f"acct_{rec['id']}" if (rec and role in ("family", "admin")) else ""
    return jsonify({
        "authenticated": bool(rec),
        "reason": "ok" if rec else reason,
        "via": via if rec else "none",
        "auth_required": auth_required_for_request(request),
        "is_lan": _is_strict_lan_request(request),
        "id": rec["id"] if rec else "",
        "role": role,
        "name": (rec.get("name") or "") if rec else "",
        "plan": (rec.get("plan") or "") if rec else "",
        "account_profile": account_profile,
        "expires_at": int(rec.get("expires_at") or 0) if rec else 0,
        "devices_count": len(rec.get("devices_seen") or []) if rec else 0,
        "device_id": device_scope.resolve_device_id(request),
        "has_admin": access.has_active_admin(),
    }), 200


@access_bp.route("/api/access/stream-token", methods=["POST"])
def issue_stream_token():
    """Exchange an active session cookie/header for a stream query token (?st=).

    Smart TV native <video> players often omit browser HttpOnly cookies, so when an
    authenticated client lost its localStorage sessionToken copy it can recover a
    fresh signed ?st= token as long as its session cookie is still valid.
    """
    rec = getattr(g, "access_token", None)
    if not rec:
        if not auth_required_for_request(request):
            return jsonify({"ok": True, "session_token": "", "auth_required": False}), 200
        return jsonify({"ok": False, "error": "auth_required"}), 401
    tok, max_age = access.make_session(rec)
    resp = jsonify({
        "ok": True,
        "session_token": tok,
        "expires_in": max_age,
    })
    resp.headers["Cache-Control"] = "no-store"
    return resp, 200


@access_bp.route("/api/access/setup-admin", methods=["POST"])
def setup_first_admin():
    """Bootstrap the very first admin credential from strict LAN when none exists."""
    if not _is_strict_lan_request(request):
        return jsonify({"ok": False, "error": "lan_only"}), 403
    if access.has_active_admin():
        return jsonify({"ok": False, "error": "admin_already_exists"}), 403
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "Admin").strip() or "Admin"
    custom_code = str(payload.get("code") or "").strip()
    try:
        created = access.create_token(
            name=name,
            days=access.DEFAULT_ADMIN_TTL_DAYS,
            role="admin",
            plan="admin",
            code=custom_code,
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    session_token, _ = access.make_session(created["record"])
    resp = jsonify({
        "ok": True,
        "code": created["code"],
        "invite_url": access.invite_url(created["token"], request.host_url.rstrip("/")),
        "session_token": session_token,
        "account_profile": f"acct_{created['record']['id']}",
        "record": created["record"],
    })
    _set_session_cookie(resp, request, created["record"])
    return resp, 201


@access_bp.route("/api/access/tokens", methods=["GET", "POST"])
def admin_tokens_collection():
    """List or create access codes/invite links (admin only)."""
    if request.method == "GET":
        return jsonify({
            "tokens": access.list_tokens(),
            "devices": device_scope.list_devices(),
            "public_url": access.public_url(),
        }), 200
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Informe um nome"}), 400
    role = str(payload.get("role") or "family").strip().lower()
    if role not in ("family", "admin"):
        return jsonify({"ok": False, "error": "Papel invalido"}), 400
    try:
        days = int(payload.get("days") if payload.get("days") is not None else (
            access.DEFAULT_ADMIN_TTL_DAYS if role == "admin" else access.DEFAULT_TTL_DAYS
        ))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Validade invalida"}), 400
    plan = str(payload.get("plan") or access.DEFAULT_PLAN).strip()
    notes = str(payload.get("notes") or "").strip()
    custom_code = str(payload.get("code") or "").strip()
    proc_mode = str(payload.get("proc_mode") or "auto").strip().lower() or "auto"
    try:
        created = access.create_token(
            name=name,
            days=days,
            role=role,
            plan=plan,
            notes=notes,
            code=custom_code,
            proc_mode=proc_mode,
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    base_url = str(payload.get("base_url") or "").strip()
    return jsonify({
        "ok": True,
        "code": created["code"],
        "token": created["token"],
        "invite_url": access.invite_url(created["token"], base_url),
        "record": created["record"],
    }), 201


@access_bp.route("/api/access/tokens/<tid>/revoke", methods=["POST"])
def admin_revoke_token(tid: str):
    if not access.revoke_token(tid):
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({"ok": True}), 200


@access_bp.route("/api/access/tokens/<tid>/extend", methods=["POST"])
def admin_extend_token(tid: str):
    payload = request.get_json(silent=True) or {}
    try:
        days = int(payload.get("days") or 30)
        rec = access.extend_token(tid, days)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not rec:
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({"ok": True, "record": rec}), 200


@access_bp.route("/api/access/tokens/<tid>/rotate", methods=["POST"])
def admin_rotate_token(tid: str):
    payload = request.get_json(silent=True) or {}
    days = payload.get("days")
    custom_code = str(payload.get("code") or "").strip()
    try:
        rotated = access.rotate_token(tid, days=(int(days) if days is not None else None), code=custom_code)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not rotated:
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({
        "ok": True,
        "code": rotated["code"],
        "token": rotated["token"],
        "invite_url": access.invite_url(rotated["token"]),
        "record": rotated["record"],
    }), 200


@access_bp.route("/api/access/accounts", methods=["GET"])
def admin_accounts_summary():
    """Return full account-centric dashboard: accounts, devices, live viewers, favorites, resumes."""
    from core import iptv_profile, yt_profile
    from core.channel_health import stream_tracker

    tokens = access.list_tokens()
    all_devs = device_scope.list_devices()
    dev_map = {d["id"]: d for d in all_devs}
    live_viewers = stream_tracker.get_active_viewers()
    claimed_devices = set()
    accounts_out = []

    for tok in tokens:
        tid = tok["id"]
        acct_scope = f"acct_{tid}"
        overview = iptv_profile.get_account_overview(acct_scope, fav_limit=10, resume_limit=10)
        yt_sum = yt_profile.get_profile_summary(acct_scope)

        # Link devices seen on this token (unless currently owned by another account)
        # plus any device pointing to account_id == tid.
        linked_ids = []
        seen_set = set()
        for d in (tok.get("devices_seen") or []):
            if not d or d in seen_set:
                continue
            dv_cur = dev_map.get(d)
            cur_owner = str(dv_cur.get("account_id") or "").strip() if dv_cur else ""
            if cur_owner and cur_owner != tid:
                continue
            linked_ids.append(d)
            seen_set.add(d)
        for dv in all_devs:
            if dv.get("account_id") == tid and dv["id"] not in seen_set:
                linked_ids.append(dv["id"])
                seen_set.add(dv["id"])

        devices_out = []
        for did in linked_ids:
            claimed_devices.add(did)
            dv = dev_map.get(did)
            if dv:
                dv_pm = device_scope.normalize_device_proc_mode(dv.get("proc_mode"))
                devices_out.append({
                    "id": did,
                    "name": dv.get("name") or did,
                    "client": dv.get("client") or ("tv" if did.startswith("tv-") else "web"),
                    "proc_mode": dv_pm,
                    "effective_proc_mode": device_scope.resolve_effective_proc_mode(tid, did)[0],
                    "online": bool(dv.get("online")),
                    "last_seen": int(dv.get("last_seen") or 0),
                    "created_at": int(dv.get("created_at") or 0),
                })
            else:
                devices_out.append({
                    "id": did,
                    "name": "TV" if did.startswith("tv-") else ("Navegador" if did.startswith("web-") else did),
                    "client": "tv" if did.startswith("tv-") else ("web" if did.startswith("web-") else ""),
                    "proc_mode": "",
                    "effective_proc_mode": device_scope.resolve_effective_proc_mode(tid, did)[0],
                    "online": False,
                    "last_seen": 0,
                    "created_at": 0,
                })
        devices_out.sort(key=lambda x: (1 if x["online"] else 0, x["last_seen"]), reverse=True)

        acct_live = [v for v in live_viewers if v.get("account_id") == tid]
        accounts_out.append({
            **tok,
            "account_profile": acct_scope,
            "devices": devices_out,
            "devices_count": len(devices_out),
            "online_devices": sum(1 for d in devices_out if d["online"]),
            "watching_now": acct_live,
            "iptv": overview,
            "youtube": {
                "channels_count": len(yt_sum.get("channels") or []),
                "channels": (yt_sum.get("channels") or [])[:6],
                "watched_count": int(yt_sum.get("watched_count") or 0),
            },
        })

    # Surface unassigned or legacy device scopes that still hold non-empty profile data
    # or remain standalone so the admin can migrate/assign or inspect them.
    known_scopes = set(device_scope.known_device_ids(include_default=True))
    unassigned = []
    extra_scopes = [d["id"] for d in all_devs if d["id"] not in claimed_devices]
    if "default" in known_scopes and "default" not in extra_scopes:
        extra_scopes.append("default")
    for scope_id in extra_scopes:
        dv = dev_map.get(scope_id)
        ov = iptv_profile.get_account_overview(scope_id, fav_limit=5, resume_limit=5)
        has_data = bool(ov["total_watch_sec"] > 0 or ov["resumes_count"] > 0 or ov["favorites_count"] > 0)
        if scope_id == "default" and not has_data:
            continue
        unassigned.append({
            "id": scope_id,
            "name": (dv.get("name") if dv else "Legado (Padrão)") or scope_id,
            "client": (dv.get("client") if dv else "legacy") or "",
            "proc_mode": device_scope.normalize_device_proc_mode((dv or {}).get("proc_mode")),
            "online": bool(dv.get("online")) if dv else False,
            "last_seen": int(dv.get("last_seen") or 0) if dv else 0,
            "has_data": has_data,
            "iptv": ov,
        })

    return jsonify({
        "ok": True,
        "public_url": access.public_url(),
        "live_viewers": live_viewers,
        "accounts": accounts_out,
        "unassigned_devices": unassigned,
        "summary": {
            "live_count": len(live_viewers),
            "active_accounts": sum(1 for a in accounts_out if a.get("status") == "active"),
            "total_accounts": len(accounts_out),
            "online_devices": sum(1 for d in all_devs if d.get("online")),
        },
    }), 200


@access_bp.route("/api/access/tokens/<tid>", methods=["PATCH", "DELETE"])
def admin_manage_token(tid: str):
    if request.method == "DELETE":
        try:
            ok = access.delete_token(tid)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        if not ok:
            return jsonify({"ok": False, "error": "not_found"}), 404
        return jsonify({"ok": True}), 200
    payload = request.get_json(silent=True) or {}
    try:
        rec = access.update_token(
            tid,
            name=payload.get("name"),
            role=payload.get("role"),
            plan=payload.get("plan"),
            notes=payload.get("notes"),
            proc_mode=payload.get("proc_mode"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not rec:
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({"ok": True, "record": rec}), 200


@access_bp.route("/api/access/tokens/<tid>/unlink-device", methods=["POST"])
def admin_unlink_device(tid: str):
    payload = request.get_json(silent=True) or {}
    dev_id = str(payload.get("device_id") or "").strip()
    if not dev_id:
        return jsonify({"ok": False, "error": "Informe device_id"}), 400
    rec = access.unlink_device(tid, dev_id)
    if not rec:
        return jsonify({"ok": False, "error": "not_found"}), 404
    device_scope.set_device_meta(dev_id, clear_account=True)
    return jsonify({"ok": True, "record": rec}), 200


@access_bp.route("/api/access/tokens/<tid>/migrate", methods=["POST"])
def admin_migrate_to_account(tid: str):
    """Merge watch history, favorites, resumes, and YT profile from a device scope into an account."""
    from core import iptv_profile, yt_profile

    tok = access.get_token(tid)
    if not tok:
        return jsonify({"ok": False, "error": "not_found"}), 404
    payload = request.get_json(silent=True) or {}
    src = str(payload.get("source_scope") or payload.get("device_id") or "").strip()
    if not src or not device_scope.is_valid_device_id(src):
        return jsonify({"ok": False, "error": "source_scope invalido"}), 400
    dst = f"acct_{tid}"
    iptv_res = iptv_profile.merge_profile_from(src, dst)
    yt_res = yt_profile.merge_profile_from(src, dst)
    if src != device_scope.DEFAULT_DEVICE_ID and not src.startswith("acct_"):
        access.touch_token(tid, src)
        device_scope.register_device(src, account_id=tid, account_name=tok.get("name") or "", claim_legacy=False)
    return jsonify({"ok": True, "target": dst, "iptv": iptv_res, "youtube": yt_res}), 200


@access_bp.route("/api/access/accounts/<tid>/resumes", methods=["DELETE"])
def admin_delete_account_resume(tid: str):
    from core import iptv_profile

    tok = access.get_token(tid)
    if not tok:
        return jsonify({"ok": False, "error": "not_found"}), 404
    key = str(request.args.get("key") or (request.get_json(silent=True) or {}).get("key") or "").strip()
    if not key:
        return jsonify({"ok": False, "error": "Informe key"}), 400
    removed = iptv_profile.delete_resume([key], device_id=f"acct_{tid}")
    return jsonify({"ok": True, "removed": removed}), 200


@access_bp.route("/api/access/accounts/<tid>/favorites", methods=["DELETE"])
def admin_delete_account_favorite(tid: str):
    from core import iptv_profile

    tok = access.get_token(tid)
    if not tok:
        return jsonify({"ok": False, "error": "not_found"}), 404
    cid = str(request.args.get("cid") or (request.get_json(silent=True) or {}).get("cid") or "").strip()
    if not cid:
        return jsonify({"ok": False, "error": "Informe cid"}), 400
    removed = iptv_profile.remove_favorite_channel(cid, device_id=f"acct_{tid}")
    return jsonify({"ok": True, "removed": removed}), 200


def guard():
    """Global before_request hook: protect admin everywhere and require auth on all devices once active."""
    req = request
    path = req.path or "/"

    if req.method == "OPTIONS":
        return None

    if _is_public_request(path, req.method):
        return None

    tok_val, via = _extract_session_token(req)
    rec, reason = access.parse_session(tok_val) if tok_val else (None, "missing")
    clear_bad_cookie = bool(via == "cookie" and tok_val and not rec)

    if rec:
        g.access_token = rec
        g.access_tier = rec.get("role") or "family"
        g.access_role = g.access_tier
        try:
            dev = req.headers.get("X-Device-Id") or req.args.get("device") or ""
            access.touch_token(rec["id"], dev)
        except Exception:
            pass
    else:
        g.access_token = None
        g.access_role = ""
        g.access_tier = "lan" if not auth_required_for_request(req) else ""

    # Public HTTP /play page has no session cookie; its proxy fallback authorizes
    # only the exact stream URL bound to a signed, active lease.
    lease_acct = None
    if not rec and (path in _STREAM_LEASE_PATHS or path in _LEASE_RELAY_PATHS):
        lease_acct = _lease_stream_auth(req, path)
        if lease_acct:
            g.access_token = lease_acct
            g.access_role = str(lease_acct.get("role") or "family")
            g.access_tier = g.access_role

    # Admin/management endpoints ALWAYS require an active admin session (even on LAN).
    if is_admin_path(path, req.method) and g.access_role != "admin":
        if path in ("/admin", "/remote") and req.method == "GET" and _is_strict_lan_request(req) and not access.has_active_admin():
            return _render_admin_setup_page()
        if _wants_json(req):
            status = 403 if g.access_role == "family" else 401
            err_code = "admin_required" if g.access_role == "family" else ("admin_required" if not auth_required_for_request(req) else "auth_required")
            resp = jsonify({"ok": False, "error": err_code, "reason": reason})
            resp.status_code = status
            resp.headers["Cache-Control"] = "no-store"
        elif g.access_role == "family":
            resp = _page(
                "Acesso restrito",
                "Este acesso é apenas para assistir TV. O gerenciamento é restrito ao administrador.",
                extra='<p><a href="/tv">Voltar para a MeuTV</a></p>',
                status=403,
            )
        elif req.method == "GET" and path in ("/admin", "/remote"):
            return redirect(f"/entrar?next={path}", code=302)
        else:
            resp = _render_login_page(
                next_url=path if req.method == "GET" else "",
                error_msg=_access_message(reason) if tok_val else "",
                title="Acesso Administrativo",
                subtitle="Entre com o código de administrador para acessar o gerenciamento.",
                status=403,
            )
        if clear_bad_cookie:
            _clear_cookie(resp, req)
        return resp

    # Unauthenticated access to TV player, streams & APIs requires a valid session.
    if auth_required_for_request(req) and not rec and not lease_acct:
        if _wants_json(req):
            resp = jsonify({"ok": False, "error": "auth_required", "reason": reason})
            resp.status_code = 401
            resp.headers["Cache-Control"] = "no-store"
        elif path == "/":
            return redirect("/entrar", code=302)
        else:
            resp = _render_login_page(
                error_msg=_access_message(reason) if tok_val else "",
                subtitle=_access_message(reason),
                status=403,
            )
        if clear_bad_cookie:
            _clear_cookie(resp, req)
        return resp

    # Family sessions cannot list or stream local PC folders.
    if g.access_role == "family" and _is_family_blocked_path(path):
        if _wants_json(req):
            resp = jsonify({"ok": False, "error": "admin_required"})
            resp.status_code = 403
        else:
            resp = _page("Acesso restrito", "Arquivos locais do servidor são restritos ao administrador.", status=403)
        return resp

    # Root never serves the management page anymore.
    if path == "/":
        return redirect("/tv", code=302)

    return None


def install_access_guard(app) -> None:
    app.before_request(guard)
