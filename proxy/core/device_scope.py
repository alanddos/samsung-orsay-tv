"""Per-device identity and profile paths for the family/testing phase.

The legacy single-profile layout stays untouched at the cache root and is used
whenever a request does not identify a device (``device_id == "default"``).
New clients send ``X-Device-Id`` (or ``?device=``) and get their own profile
files under ``<cache>/devices/<device_id>/``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DEVICE_ID = "default"
DEVICE_ID_HEADER = "X-Device-Id"
MAX_DEVICE_ID_LEN = 64
MAX_DEVICE_NAME_LEN = 80
TOUCH_MIN_INTERVAL_SEC = 30
ONLINE_WINDOW_SEC = 90
PAIR_CODE_TTL_SEC = 600
_PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")

# Files that make up the old global profile and are copied on first claim.
LEGACY_PROFILE_FILES = (
    "iptv_profile.json",
    "yt_profile.json",
    "yt_history.json",
    "yt_feed_cache.json",
)

_lock = threading.RLock()
_last_touch: Dict[str, int] = {}


def _cache_root() -> Path:
    """Resolve cache root dynamically so tests can point CACHE_DIR at a temp dir."""
    env = os.environ.get("CACHE_DIR", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[1] / "cache"


def is_valid_device_id(raw: object) -> bool:
    value = str(raw or "").strip()
    if not value:
        return False
    if value == DEFAULT_DEVICE_ID:
        return True
    return bool(_DEVICE_ID_RE.match(value))


def normalize_device_id(raw: object, default: str = DEFAULT_DEVICE_ID) -> str:
    """Validate an incoming device id and fall back to ``default`` when invalid/empty."""
    value = str(raw or "").strip()
    if not value:
        return default
    if value == DEFAULT_DEVICE_ID:
        return DEFAULT_DEVICE_ID
    if _DEVICE_ID_RE.match(value):
        return value
    return default


def resolve_device_id(request: Any = None, payload: Optional[Dict[str, Any]] = None) -> str:
    """Resolve a device id from header, query string, or JSON payload."""
    raw = ""
    if request is not None:
        try:
            raw = request.headers.get(DEVICE_ID_HEADER) or ""
        except Exception:
            raw = ""
        if not raw:
            try:
                raw = request.args.get("device") or request.args.get("device_id") or ""
            except Exception:
                raw = ""
    if not raw and isinstance(payload, dict):
        raw = payload.get("device_id") or payload.get("deviceId") or payload.get("device") or ""
    if not raw and request is not None:
        try:
            data = request.get_json(silent=True)
            if isinstance(data, dict):
                raw = data.get("device_id") or data.get("deviceId") or data.get("device") or ""
        except Exception:
            raw = ""
    return normalize_device_id(raw, DEFAULT_DEVICE_ID)


def device_cache_dir(device_id: str = DEFAULT_DEVICE_ID) -> Path:
    """Directory holding profile files for a device (root cache for ``default``)."""
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    root = _cache_root()
    if dev == DEFAULT_DEVICE_ID:
        return root
    return root / "devices" / dev


def device_file(device_id: str, filename: str) -> Path:
    """Return the profile file path for a device; never allows path traversal."""
    if not filename or not _SAFE_FILENAME_RE.match(filename) or filename in (".", ".."):
        raise ValueError("invalid profile filename")
    return device_cache_dir(device_id) / filename


def _registry_file() -> Path:
    return _cache_root() / "devices.json"


def _default_registry() -> Dict[str, Any]:
    return {"version": 1, "legacy_claimed_by": "", "devices": {}}


def _load_registry_locked() -> Dict[str, Any]:
    path = _registry_file()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("devices"), dict):
                data.setdefault("version", 1)
                data.setdefault("legacy_claimed_by", "")
                return data
    except Exception:
        pass
    return _default_registry()


def _save_registry_locked(reg: Dict[str, Any]) -> None:
    path = _registry_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


_GENERIC_DEVICE_NAMES = ("", "Dispositivo", "Navegador", "TV")


def infer_client_from_device_id(device_id: str) -> str:
    """Infer client type from device ID prefix (tv- or web-) when omitted."""
    dev = str(device_id or "").strip().lower()
    if dev.startswith("tv-"):
        return "tv"
    if dev.startswith("web-"):
        return "web"
    return ""


def _default_name(client: str = "") -> str:
    c = (client or "").strip().lower()
    if c == "tv":
        return "TV"
    if c == "web":
        return "Navegador"
    return "Dispositivo"


def _apply_client_defaults(rec: Dict[str, Any], clean_client: str, default_name: str = "") -> None:
    """Upgrade empty client/generic placeholder names without overwriting custom names."""
    if clean_client and not str(rec.get("client") or "").strip():
        rec["client"] = clean_client
    cur_name = str(rec.get("name") or "")
    if cur_name in _GENERIC_DEVICE_NAMES:
        if default_name:
            rec["name"] = default_name
        elif clean_client and cur_name in ("", "Dispositivo"):
            rec["name"] = _default_name(clean_client)


def _claim_legacy_locked(reg: Dict[str, Any], device_id: str) -> bool:
    """Copy old global profile files into the first registered device (once)."""
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if dev == DEFAULT_DEVICE_ID:
        return False
    if reg.get("legacy_claimed_by"):
        return False
    src_root = _cache_root()
    dst_dir = device_cache_dir(dev)
    dst_dir.mkdir(parents=True, exist_ok=True)
    for fname in LEGACY_PROFILE_FILES:
        src = src_root / fname
        dst = dst_dir / fname
        if not src.is_file() or dst.exists():
            continue
        try:
            tmp = dst.with_name(dst.name + ".tmp")
            tmp.write_bytes(src.read_bytes())
            os.replace(tmp, dst)
        except Exception:
            pass
    reg["legacy_claimed_by"] = dev
    return True


def register_device(
    device_id: str,
    name: str = "",
    client: str = "",
    claim_legacy: bool = False,
    account_id: str = "",
    account_name: str = "",
    default_name: str = "",
) -> Dict[str, Any]:
    """Register/update a device and optionally migrate the legacy global profile."""
    if not is_valid_device_id(device_id):
        raise ValueError("invalid device_id")
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    clean_name = str(name or "").strip()[:MAX_DEVICE_NAME_LEN]
    clean_default_name = str(default_name or "").strip()[:MAX_DEVICE_NAME_LEN]
    clean_client = str(client or "").strip().lower()[:20]
    clean_acct = str(account_id or "").strip()[:64]
    clean_acct_name = str(account_name or "").strip()[:80]
    now = int(time.time())
    with _lock:
        reg = _load_registry_locked()
        devices = reg.setdefault("devices", {})
        rec = devices.get(dev)
        if not isinstance(rec, dict):
            rec = {
                "id": dev,
                "name": clean_name or clean_default_name or _default_name(clean_client),
                "client": clean_client,
                "created_at": now,
                "last_seen": now,
            }
            devices[dev] = rec
        else:
            if clean_name:
                rec["name"] = clean_name
            else:
                _apply_client_defaults(rec, clean_client, clean_default_name)
            if clean_client:
                rec["client"] = clean_client
            rec["last_seen"] = now
            rec.setdefault("created_at", now)
        if clean_acct:
            rec["account_id"] = clean_acct
            if clean_acct_name:
                rec["account_name"] = clean_acct_name
        claimed = False
        if claim_legacy:
            claimed = _claim_legacy_locked(reg, dev)
        _save_registry_locked(reg)
        if dev != DEFAULT_DEVICE_ID:
            try:
                device_cache_dir(dev).mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
        _last_touch[dev] = now
        return {"device": dict(rec), "claimed_legacy": claimed}


def touch_device(device_id: str, client: str = "", account_id: str = "", account_name: str = "") -> None:
    """Update last_seen (throttled) and auto-register unknown non-default devices."""
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if dev == DEFAULT_DEVICE_ID:
        return
    clean_client = str(client or "").strip().lower()[:20]
    clean_acct = str(account_id or "").strip()[:64]
    clean_acct_name = str(account_name or "").strip()[:80]
    now = int(time.time())
    with _lock:
        last = _last_touch.get(dev, 0)
        reg = _load_registry_locked()
        devices = reg.setdefault("devices", {})
        rec = devices.get(dev)
        acct_changed = bool(clean_acct and isinstance(rec, dict) and rec.get("account_id") != clean_acct)
        needs_meta_upgrade = bool(
            isinstance(rec, dict)
            and clean_client
            and (not str(rec.get("client") or "").strip() or str(rec.get("name") or "") in ("", "Dispositivo"))
        )
        if (now - last < TOUCH_MIN_INTERVAL_SEC) and isinstance(rec, dict) and not acct_changed and not needs_meta_upgrade:
            return
        if not isinstance(rec, dict):
            rec = {
                "id": dev,
                "name": _default_name(clean_client),
                "client": clean_client,
                "created_at": now,
                "last_seen": now,
            }
            devices[dev] = rec
        else:
            rec["last_seen"] = now
            _apply_client_defaults(rec, clean_client)
        if clean_acct:
            rec["account_id"] = clean_acct
            if clean_acct_name:
                rec["account_name"] = clean_acct_name
        _save_registry_locked(reg)
        _last_touch[dev] = now


def set_device_meta(
    device_id: str,
    name: Optional[str] = None,
    clear_account: bool = False,
    proc_mode: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update device display name, account binding, or processing mode."""
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if dev == DEFAULT_DEVICE_ID:
        return None
    with _lock:
        reg = _load_registry_locked()
        devices_map = reg.setdefault("devices", {})
        rec = devices_map.get(dev)
        if not isinstance(rec, dict):
            now_i = int(time.time())
            client = "tv" if dev.startswith("tv-") else "web"
            rec = {
                "id": dev,
                "name": _default_name(client),
                "client": client,
                "created_at": now_i,
                "last_seen": 0,
            }
            devices_map[dev] = rec
        if name is not None:
            clean = str(name).strip()[:MAX_DEVICE_NAME_LEN]
            if clean:
                rec["name"] = clean
        if clear_account:
            rec.pop("account_id", None)
            rec.pop("account_name", None)
        if proc_mode is not None:
            pm = normalize_device_proc_mode(proc_mode)
            if pm:
                rec["proc_mode"] = pm
            else:
                rec.pop("proc_mode", None)
        _save_registry_locked(reg)
        return dict(rec)


_DEVICE_PROC_MODE_VALUES = ("auto", "client", "server")


def normalize_device_proc_mode(raw: object) -> str:
    """Return 'auto'|'client'|'server' for an explicit device setting, else '' (inherit)."""
    val = str(raw or "").strip().lower()
    if val in _DEVICE_PROC_MODE_VALUES:
        return val
    return ""


def resolve_effective_proc_mode(
    account_id: str = "",
    device_id: str = "",
    client_hint: str = "",
) -> Tuple[str, str]:
    """Resolve effective processing/buffer mode: (mode, source).

    Precedence:
      1) Per-device override set on the server ('device')
      2) Account-level setting ('account') when client/server
      3) Client's own preference hint ('local') when client/server
      4) 'auto' ('default')
    """
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if dev != DEFAULT_DEVICE_ID:
        dv = get_device(dev)
        dev_pm = normalize_device_proc_mode((dv or {}).get("proc_mode"))
        if dev_pm:
            return dev_pm, "device"
        if not account_id and dv:
            account_id = str(dv.get("account_id") or "").strip()

    acct_id = str(account_id or "").strip()
    if acct_id:
        try:
            from core import access
            tok = access.get_token(acct_id)
        except Exception:
            tok = None
        acct_pm = normalize_device_proc_mode((tok or {}).get("proc_mode"))
        if acct_pm in ("client", "server"):
            return acct_pm, "account"

    hint_pm = normalize_device_proc_mode(client_hint)
    if hint_pm in ("client", "server"):
        return hint_pm, "local"
    return "auto", "default"


def _authenticated_account_profile() -> str:
    """Return 'acct_<token_id>' for any authenticated session (family or admin).

    Using the token id rather than the client-supplied X-Device-Id ensures
    that (1) a client cannot spoof another device/account via ?device=,
    and (2) reusing the same access code across TV, PC, and mobile keeps
    favorites, history, and resume progress unified under one account.
    """
    try:
        from flask import g, has_request_context
        if not has_request_context():
            return ""
        role = str(getattr(g, "access_role", "") or "").lower()
        tok = getattr(g, "access_token", None)
        if role in ("family", "admin") and isinstance(tok, dict):
            tid = str(tok.get("id") or "").strip()
            if tid:
                return normalize_device_id(f"acct_{tid}", "")
    except Exception:
        pass
    return ""


def device_from_request(request: Any, touch: bool = True) -> str:
    """Resolve the active profile id for this request and record physical device activity."""
    dev = resolve_device_id(request)
    acct_id = ""
    acct_name = ""
    try:
        from flask import g, has_request_context
        if has_request_context():
            tok = getattr(g, "access_token", None)
            if isinstance(tok, dict):
                acct_id = str(tok.get("id") or "").strip()
                acct_name = str(tok.get("name") or "").strip()
    except Exception:
        pass
    if touch and dev != DEFAULT_DEVICE_ID:
        try:
            touch_device(
                dev,
                client=infer_client_from_device_id(dev),
                account_id=acct_id,
                account_name=acct_name,
            )
        except Exception:
            pass
    acct = _authenticated_account_profile()
    if acct:
        return acct
    return dev


def get_device(device_id: str) -> Optional[Dict[str, Any]]:
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    with _lock:
        reg = _load_registry_locked()
        rec = (reg.get("devices") or {}).get(dev)
        if isinstance(rec, dict):
            out = dict(rec)
            out["online"] = (int(time.time()) - int(out.get("last_seen") or 0)) <= ONLINE_WINDOW_SEC
            return out
    return None


def list_devices() -> List[Dict[str, Any]]:
    now = int(time.time())
    with _lock:
        reg = _load_registry_locked()
        rows: List[Dict[str, Any]] = []
        for rec in (reg.get("devices") or {}).values():
            if not isinstance(rec, dict):
                continue
            item = dict(rec)
            item["online"] = (now - int(item.get("last_seen") or 0)) <= ONLINE_WINDOW_SEC
            rows.append(item)
    rows.sort(key=lambda r: (int(r.get("last_seen") or 0), int(r.get("created_at") or 0)), reverse=True)
    return rows


def _pair_file() -> Path:
    return _cache_root() / "pair_codes.json"


def _load_pairs_locked() -> Dict[str, Any]:
    path = _pair_file()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("codes"), dict):
                return data
    except Exception:
        pass
    return {"version": 1, "codes": {}}


def _save_pairs_locked(store: Dict[str, Any]) -> None:
    path = _pair_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        pass


def format_pair_code(norm_code: str) -> str:
    clean = re.sub(r"[\s\-]+", "", str(norm_code or "").strip()).upper()
    if len(clean) == 8:
        return clean[:4] + "-" + clean[4:]
    return clean


def normalize_pair_code(raw: object) -> str:
    return re.sub(r"[\s\-]+", "", str(raw or "").strip()).upper()


def _pair_hash(norm_code: str) -> str:
    return hashlib.sha256(norm_code.encode("ascii", "ignore")).hexdigest()


def create_pair_code(account_id: str, account_name: str = "", ttl_sec: int = PAIR_CODE_TTL_SEC) -> Dict[str, Any]:
    """Create a short-lived one-time pairing code bound to an account."""
    acct_id = str(account_id or "").strip()
    if not acct_id:
        raise ValueError("account_id obrigatorio")
    try:
        ttl = int(ttl_sec)
    except (TypeError, ValueError):
        ttl = PAIR_CODE_TTL_SEC
    ttl = max(60, min(ttl, 3600))
    now = int(time.time())
    norm = "".join(secrets.choice(_PAIR_ALPHABET) for _ in range(8))
    digest = _pair_hash(norm)
    with _lock:
        store = _load_pairs_locked()
        codes = store.setdefault("codes", {})
        # Drop long-expired/used entries to keep the small store tidy.
        for k in list(codes.keys()):
            rec = codes.get(k) or {}
            exp = int(rec.get("expires_at") or 0)
            if exp and exp + 86400 < now:
                del codes[k]
        codes[digest] = {
            "account_id": acct_id,
            "account_name": str(account_name or "").strip()[:80],
            "created_at": now,
            "expires_at": now + ttl,
            "used_at": 0,
            "device_id": "",
        }
        _save_pairs_locked(store)
    code = format_pair_code(norm)
    return {
        "code": code,
        "code_norm": norm,
        "expires_at": now + ttl,
        "ttl_sec": ttl,
        "created_at": now,
    }


def redeem_pair_code(code: str, device_id: str, name: str = "", client: str = "") -> Dict[str, Any]:
    """Validate a pairing code, bind the physical device to its account, and consume the code."""
    if not is_valid_device_id(device_id):
        raise ValueError("device_id invalido")
    norm = normalize_pair_code(code)
    if not norm:
        raise ValueError("Informe o codigo de pareamento")
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if dev == DEFAULT_DEVICE_ID:
        raise ValueError("device_id invalido")
    digest = _pair_hash(norm)
    now = int(time.time())
    with _lock:
        store = _load_pairs_locked()
        codes = store.setdefault("codes", {})
        rec = codes.get(digest)
        if not isinstance(rec, dict):
            raise ValueError("Codigo de pareamento invalido")
        if int(rec.get("used_at") or 0):
            raise ValueError("Codigo de pareamento ja utilizado")
        if int(rec.get("expires_at") or 0) <= now:
            codes.pop(digest, None)
            _save_pairs_locked(store)
            raise ValueError("Codigo de pareamento expirado")
        acct_id = str(rec.get("account_id") or "")
        acct_name = str(rec.get("account_name") or "")
        if not acct_id:
            raise ValueError("Codigo de pareamento invalido")
        reg_res = register_device(
            dev,
            name=name,
            client=client,
            claim_legacy=False,
            account_id=acct_id,
            account_name=acct_name,
        )
        rec["used_at"] = now
        rec["device_id"] = dev
        rec["device_name"] = str((reg_res.get("device") or {}).get("name") or "")
        _save_pairs_locked(store)
    try:
        from core import access
        access.touch_token(acct_id, dev)
    except Exception:
        pass
    return {
        "device": reg_res["device"],
        "account_id": acct_id,
        "account_name": acct_name,
    }


def bind_device_account(device_id: str, account_id: str, account_name: str = "") -> Optional[Dict[str, Any]]:
    """Bind an existing physical device to an account (admin pairing by selection)."""
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    acct = str(account_id or "").strip()[:64]
    if dev == DEFAULT_DEVICE_ID or not acct:
        return None
    with _lock:
        reg = _load_registry_locked()
        rec = (reg.get("devices") or {}).get(dev)
        if not isinstance(rec, dict):
            return None
        rec["account_id"] = acct
        if account_name:
            rec["account_name"] = str(account_name).strip()[:80]
        rec["last_seen"] = int(time.time())
        _save_registry_locked(reg)
        out = dict(rec)
        out["online"] = True
        return out


def remove_device(device_id: str) -> bool:
    """Remove a physical device record from the registry (profile files are preserved)."""
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if dev == DEFAULT_DEVICE_ID:
        return False
    with _lock:
        reg = _load_registry_locked()
        devices = reg.setdefault("devices", {})
        existed = devices.pop(dev, None) is not None
        if reg.get("legacy_claimed_by") == dev:
            reg["legacy_claimed_by"] = ""
        if existed:
            _save_registry_locked(reg)
        _last_touch.pop(dev, None)
        return existed


def legacy_claimed_by() -> str:
    with _lock:
        reg = _load_registry_locked()
        return str(reg.get("legacy_claimed_by") or "")


def known_device_ids(include_default: bool = True) -> List[str]:
    """Return registered device ids (+ account profiles + default) for background jobs."""
    with _lock:
        reg = _load_registry_locked()
        ids = {k for k in (reg.get("devices") or {}).keys() if is_valid_device_id(k)}
    try:
        devs_dir = _cache_root() / "devices"
        if devs_dir.is_dir():
            for child in devs_dir.iterdir():
                if child.is_dir() and child.name.startswith("acct_") and is_valid_device_id(child.name):
                    ids.add(child.name)
    except Exception:
        pass
    ordered = sorted(ids)
    if include_default and DEFAULT_DEVICE_ID not in ordered:
        ordered.insert(0, DEFAULT_DEVICE_ID)
    return ordered
