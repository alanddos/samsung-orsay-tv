"""Device registry, pairing, and management routes."""
import re

from flask import Blueprint, g, jsonify, request, Response

from core import access, device_scope, iptv_offload, remote_control
from core.cast_manager import drop_cast_manager

devices_bp = Blueprint("devices", __name__)


def _pair_base_url() -> str:
    """Return the externally-visible base URL for pairing links (tunnel-aware)."""
    fwd_host = (request.headers.get("X-Forwarded-Host") or "").split(",")[0].strip()
    host = fwd_host or (request.headers.get("Host") or request.host or "").strip()
    proto = (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    if not host:
        return access.public_url()
    if proto not in ("http", "https"):
        host_only = host.split(":")[0].lower()
        proto = "https" if (request.is_secure or host_only == "tv.agilsystem.com.br") else "http"
    return f"{proto}://{host}".rstrip("/")


def _caller_account() -> tuple[str, str]:
    tok = getattr(g, "access_token", None)
    if isinstance(tok, dict):
        return str(tok.get("id") or "").strip(), str(tok.get("name") or "").strip()
    return "", ""


@devices_bp.route("/api/device", methods=["GET"])
def get_current_device():
    """Return the device resolved for this request."""
    dev_id = device_scope.device_from_request(request)
    rec = device_scope.get_device(dev_id)
    return jsonify({
        "ok": True,
        "device_id": dev_id,
        "registered": bool(rec),
        "device": rec or {"id": dev_id, "name": ""},
    }), 200


@devices_bp.route("/api/device/register", methods=["POST"])
def register_current_device():
    """Register/update a device and bind it to the authenticated account if present."""
    payload = request.get_json(silent=True) or {}
    raw = (
        payload.get("device_id")
        or payload.get("deviceId")
        or request.headers.get(device_scope.DEVICE_ID_HEADER)
        or request.args.get("device")
        or ""
    )
    if not device_scope.is_valid_device_id(raw):
        return jsonify({"ok": False, "error": "device_id invalido"}), 400
    dev_id = device_scope.normalize_device_id(raw)
    name = str(payload.get("name") or "").strip()[:device_scope.MAX_DEVICE_NAME_LEN]
    default_name = str(payload.get("default_name") or "").strip()[:device_scope.MAX_DEVICE_NAME_LEN]
    client = str(payload.get("client") or device_scope.infer_client_from_device_id(dev_id)).strip().lower()[:20]
    claim = payload.get("claim_legacy")
    if claim is None:
        claim = True
    tok = getattr(g, "access_token", None)
    acct_id = str(tok.get("id") or "") if isinstance(tok, dict) else ""
    acct_name = str(tok.get("name") or "") if isinstance(tok, dict) else ""
    result = device_scope.register_device(
        dev_id,
        name=name,
        default_name=default_name,
        client=client,
        claim_legacy=bool(claim) and not acct_id,
        account_id=acct_id,
        account_name=acct_name,
    )
    if payload.get("set_proc_mode") and "proc_mode" in payload:
        pm_raw = str(payload.get("proc_mode") or "").strip().lower()
        if pm_raw in ("", "inherit", "auto", "client", "server"):
            device_scope.set_device_meta(dev_id, proc_mode=("" if pm_raw == "inherit" else pm_raw))
            dv_fresh = device_scope.get_device(dev_id)
            if dv_fresh:
                result["device"] = dv_fresh
    eff_pm, pm_src = device_scope.resolve_effective_proc_mode(acct_id, dev_id)
    if acct_id:
        try:
            access.touch_token(acct_id, dev_id)
        except Exception:
            pass
    return jsonify({
        "ok": True,
        "effective_proc_mode": eff_pm,
        "proc_mode_source": pm_src,
        **result,
    }), 200


@devices_bp.route("/api/device/heartbeat", methods=["POST"])
def device_heartbeat():
    """Update real-time player/screen state reported by a TV or Web player."""
    dev_id = device_scope.resolve_device_id(request)
    if not device_scope.is_valid_device_id(dev_id):
        dev_id = device_scope.DEFAULT_DEVICE_ID
    payload = request.get_json(silent=True) or {}
    tok = getattr(g, "access_token", None)
    acct_id = str(tok.get("id") or "") if isinstance(tok, dict) else ""
    acct_name = str(tok.get("name") or "") if isinstance(tok, dict) else ""
    if dev_id != device_scope.DEFAULT_DEVICE_ID:
        inferred = device_scope.infer_client_from_device_id(dev_id)
        device_scope.touch_device(
            dev_id,
            client=str(payload.get("client") or inferred),
            account_id=acct_id,
            account_name=acct_name,
        )
        if acct_id:
            try:
                access.touch_token(acct_id, dev_id)
            except Exception:
                pass
    lease_tok = str(payload.get("lease_token") or payload.get("lt") or "").strip()
    lease_rec = None
    if lease_tok:
        try:
            lease_rec = iptv_offload.heartbeat_lease(lease_tok, payload)
        except Exception:
            lease_rec = None
    snap = remote_control.update_heartbeat(
        dev_id,
        payload,
        account_name=acct_name,
        account_id=acct_id,
    )
    out = {"ok": True, "device_id": snap["device_id"]}
    if lease_tok:
        out["lease_ok"] = bool(lease_rec)
    return jsonify(out), 200


@devices_bp.route("/api/device/pair", methods=["POST"])
def pair_current_device():
    """Redeem a short-lived pairing code and bind this physical device to the code's account."""
    payload = request.get_json(silent=True) or {}
    code = str(payload.get("code") or "").strip()
    raw_dev = (
        payload.get("device_id")
        or payload.get("deviceId")
        or request.headers.get(device_scope.DEVICE_ID_HEADER)
        or request.args.get("device")
        or ""
    )
    if not device_scope.is_valid_device_id(raw_dev):
        return jsonify({"ok": False, "error": "device_id invalido"}), 400
    dev_id = device_scope.normalize_device_id(raw_dev)
    name = str(payload.get("name") or "").strip()[:device_scope.MAX_DEVICE_NAME_LEN]
    client = str(payload.get("client") or "").strip().lower()[:20]
    try:
        result = device_scope.redeem_pair_code(code, dev_id, name=name, client=client)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({
        "ok": True,
        "device_id": dev_id,
        "device": result["device"],
        "account_id": result["account_id"],
        "account_name": result["account_name"],
    }), 200


@devices_bp.route("/api/devices", methods=["GET"])
def list_registered_devices():
    """List registered devices with online/last_seen info."""
    acct_id, _ = _caller_account()
    return jsonify({
        "devices": device_scope.list_devices(),
        "legacy_claimed_by": device_scope.legacy_claimed_by(),
        "caller_account_id": acct_id,
    }), 200


@devices_bp.route("/api/devices/pair-code", methods=["POST"])
def create_device_pair_code():
    """Generate a one-time pairing code + link bound to the admin's account (admin only)."""
    acct_id, acct_name = _caller_account()
    if not acct_id:
        return jsonify({"ok": False, "error": "admin_required"}), 403
    payload = request.get_json(silent=True) or {}
    ttl = payload.get("ttl_sec")
    try:
        ttl_sec = int(ttl) if ttl is not None else device_scope.PAIR_CODE_TTL_SEC
    except (TypeError, ValueError):
        ttl_sec = device_scope.PAIR_CODE_TTL_SEC
    try:
        created = device_scope.create_pair_code(acct_id, acct_name, ttl_sec=ttl_sec)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    base = (str(payload.get("base_url") or "").strip() or _pair_base_url())
    pair_url = f"{base}/parear/{created['code']}"
    return jsonify({
        "ok": True,
        "code": created["code"],
        "pair_url": pair_url,
        "expires_at": created["expires_at"],
        "ttl_sec": created["ttl_sec"],
        "account_id": acct_id,
        "account_name": acct_name,
    }), 201


@devices_bp.route("/api/devices/<dev_id>/bind", methods=["POST"])
def bind_registered_device(dev_id: str):
    """Bind an existing device to the current admin account (pair by selection)."""
    if not device_scope.is_valid_device_id(dev_id):
        return jsonify({"ok": False, "error": "device_id invalido"}), 400
    norm = device_scope.normalize_device_id(dev_id)
    acct_id, acct_name = _caller_account()
    if not acct_id:
        return jsonify({"ok": False, "error": "admin_required"}), 403
    updated = device_scope.bind_device_account(norm, acct_id, acct_name)
    if not updated:
        return jsonify({"ok": False, "error": "not_found"}), 404
    try:
        access.touch_token(acct_id, norm)
    except Exception:
        pass
    return jsonify({"ok": True, "device": updated}), 200


@devices_bp.route("/api/devices/<dev_id>", methods=["PATCH", "DELETE"])
def manage_registered_device(dev_id: str):
    """Rename, unbind/remove a physical device (admin only)."""
    if not device_scope.is_valid_device_id(dev_id):
        return jsonify({"ok": False, "error": "device_id invalido"}), 400
    norm = device_scope.normalize_device_id(dev_id)
    if request.method == "DELETE":
        payload = request.get_json(silent=True) or {}
        tid = str(payload.get("token_id") or request.args.get("token_id") or "").strip()
        if tid:
            access.unlink_device(tid, norm)
        access.unlink_device_everywhere(norm)
        removed = device_scope.remove_device(norm)
        remote_control.forget_device(norm)
        drop_cast_manager(norm)
        try:
            iptv_offload.release_device_leases(norm)
        except Exception:
            pass
        return jsonify({"ok": True, "removed": removed, "device_id": norm}), 200
    payload = request.get_json(silent=True) or {}
    new_name = str(payload.get("name") or "").strip() if "name" in payload else None
    has_pm = "proc_mode" in payload
    if new_name is not None and not new_name:
        return jsonify({"ok": False, "error": "Informe o nome do dispositivo"}), 400
    pm_val = None
    if has_pm:
        pm_raw = str(payload.get("proc_mode") or "").strip().lower()
        if pm_raw in ("inherit", "default"):
            pm_raw = ""
        if pm_raw not in ("", "auto", "client", "server"):
            return jsonify({"ok": False, "error": "proc_mode invalido"}), 400
        pm_val = pm_raw
    if new_name is None and not has_pm:
        return jsonify({"ok": False, "error": "Informe o nome ou processamento do dispositivo"}), 400
    updated = device_scope.set_device_meta(norm, name=new_name, proc_mode=pm_val)
    if not updated:
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({"ok": True, "device": updated}), 200


PAIR_PAGE_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>Parear dispositivo - MeuTV</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: #0b0f17; color: #e2e8f0; margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 20px; }
  .box { max-width: 440px; width: 100%; background: #161e2e; border: 1px solid #26334d; border-radius: 14px; padding: 24px; }
  h1 { font-size: 20px; color: #60a5fa; margin: 0 0 8px; }
  p { font-size: 14px; line-height: 1.5; color: #cbd5e1; margin: 6px 0 14px; }
  label { display: block; font-size: 12px; color: #94a3b8; margin: 10px 0 5px; }
  input { width: 100%; padding: 11px 12px; border-radius: 9px; border: 1px solid #334155; background: #0b1220; color: #f8fafc; font-size: 15px; outline: none; }
  input:focus { border-color: #60a5fa; }
  input.code { text-transform: uppercase; letter-spacing: 0.12em; font-weight: 700; text-align: center; font-size: 18px; }
  button { width: 100%; margin-top: 14px; padding: 12px; border-radius: 10px; border: 0; background: #2563eb; color: #fff; font-size: 15px; font-weight: 700; cursor: pointer; }
  button:disabled { opacity: 0.6; cursor: default; }
  .msg { margin-top: 12px; font-size: 13px; padding: 10px 12px; border-radius: 9px; display: none; word-break: break-word; }
  .msg.ok { display: block; background: #064e3b; border: 1px solid #059669; color: #a7f3d0; }
  .msg.err { display: block; background: #450a0a; border: 1px solid #dc2626; color: #fca5a5; }
  a { color: #93c5fd; }
</style>
</head>
<body>
<div class="box">
  <h1>Parear dispositivo</h1>
  <p>Digite o código de pareamento exibido no <b>Controle Remoto (/remote)</b> para vincular este dispositivo à conta.</p>
  <label for="pairCode">Código de pareamento</label>
  <input id="pairCode" class="code" maxlength="12" placeholder="XXXX-XXXX" autocomplete="off" value="__CODE__" />
  <label for="pairDev">ID do dispositivo</label>
  <input id="pairDev" maxlength="64" placeholder="web-..." autocomplete="off" />
  <label for="pairName">Nome (opcional)</label>
  <input id="pairName" maxlength="80" placeholder="Ex.: TV da Sala" autocomplete="off" />
  <button id="pairBtn" type="button" onclick="doPair()">Parear dispositivo</button>
  <div id="pairMsg" class="msg"></div>
  <p style="margin-top:16px;"><a href="/tv">Abrir MeuTV</a></p>
</div>
<script>
var PAIR_CODE = "__PAIR_CODE__";
var DEVICE_KEY = "meutv_device_id";
function validDev(v) { return /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(String(v || "")); }
function genDev() {
  var chars = "abcdefghijklmnopqrstuvwxyz0123456789", r = "";
  for (var i = 0; i < 12; i++) r += chars.charAt(Math.floor(Math.random() * chars.length));
  return "web-" + (new Date().getTime()).toString(36) + "-" + r;
}
(function init() {
  var codeInp = document.getElementById("pairCode");
  var devInp = document.getElementById("pairDev");
  if (PAIR_CODE && !codeInp.value) codeInp.value = PAIR_CODE;
  var qs = String(window.location.search || "");
  var m = qs.match(/[?&]device=([^&]+)/);
  var qdev = m ? decodeURIComponent(m[1].replace(/\+/g, " ")) : "";
  var saved = "";
  try { saved = localStorage.getItem(DEVICE_KEY) || ""; } catch (e) {}
  if (validDev(qdev)) devInp.value = qdev;
  else if (validDev(saved) && saved !== "default") devInp.value = saved;
  else { devInp.value = genDev(); }
})();
function showMsg(text, ok) {
  var el = document.getElementById("pairMsg");
  el.className = "msg " + (ok ? "ok" : "err");
  el.textContent = text;
}
function doPair() {
  var code = document.getElementById("pairCode").value.trim();
  var dev = document.getElementById("pairDev").value.trim();
  var name = document.getElementById("pairName").value.trim();
  if (!code) { showMsg("Informe o código de pareamento.", false); return; }
  if (!validDev(dev)) { showMsg("ID do dispositivo inválido.", false); return; }
  var btn = document.getElementById("pairBtn");
  btn.disabled = true;
  fetch("/api/device/pair", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code: code, device_id: dev, name: name, client: dev.indexOf("tv-") === 0 ? "tv" : "web" })
  }).then(function(r){ return r.json(); }).then(function(d){
    btn.disabled = false;
    if (!d || !d.ok) { showMsg((d && d.error) || "Falha ao parear.", false); return; }
    try { localStorage.setItem(DEVICE_KEY, dev); } catch (e) {}
    showMsg("Dispositivo pareado com a conta " + (d.account_name || d.account_id || "") + "! Abrindo a TV...", true);
    setTimeout(function(){ window.location.href = "/tv?device=" + encodeURIComponent(dev); }, 900);
  }).catch(function(){ btn.disabled = false; showMsg("Erro de rede ao parear.", false); });
}
</script>
</body>
</html>
"""


@devices_bp.route("/parear", methods=["GET"])
@devices_bp.route("/parear/<code>", methods=["GET"])
def pairing_page(code: str = ""):
    """Public pairing page (requires a valid one-time code to actually bind a device)."""
    normalized = device_scope.normalize_pair_code(code) if code else ""
    safe_code = re.sub(r"[^A-Z0-9-]", "", device_scope.format_pair_code(normalized))
    body = PAIR_PAGE_HTML.replace("__CODE__", safe_code).replace("__PAIR_CODE__", safe_code)
    resp = Response(body, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    return resp
