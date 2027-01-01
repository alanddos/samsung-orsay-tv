"""Access tokens (invite links) and signed session cookies for public access.

Design goals:
- Keep testing with family simple: each person receives an invite link with a
  random token, clicks it once and gets an HttpOnly session cookie.
- Keep the data model ready for later: token records carry owner name, role,
  plan, expiry, revocation, rotation and last device/activity.
- Store only SHA-256 token hashes on disk; the plaintext secret is shown once
  when the token is created/rotated.
- Keep LAN access (TV widget, local tests) working: enforcement happens in the
  HTTP guard only for public hosts/tunnel traffic (or when forced via env).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TOKEN_PREFIX = "mtv_"
COOKIE_NAME = "meutv_session"
DEFAULT_PLAN = "teste"
DEFAULT_TTL_DAYS = 90
DEFAULT_ADMIN_TTL_DAYS = 365
SESSION_MAX_AGE_SEC = 30 * 24 * 3600
TOUCH_MIN_INTERVAL_SEC = 60
DEFAULT_PUBLIC_URL = "https://tv.agilsystem.com.br"
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
DEFAULT_CODE_LEN = 8
MAX_DEVICES_PER_TOKEN = 20

_TOKEN_RE = re.compile(r"^mtv_[A-Za-z0-9_-]{20,120}$")
_CODE_RE = re.compile(r"^[A-Z0-9]{6,24}$")
_ROLE_VALUES = ("family", "admin")
_PROC_MODE_VALUES = ("auto", "client", "server")


def normalize_proc_mode(raw: object, default: str = "auto") -> str:
    val = str(raw or "").strip().lower()
    if val in _PROC_MODE_VALUES:
        return val
    return default

_lock = threading.RLock()
_last_touch: Dict[str, int] = {}


def _cache_root() -> Path:
    env = os.environ.get("CACHE_DIR", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[1] / "cache"


def _access_dir() -> Path:
    d = _cache_root() / "access"
    try:
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
    except Exception:
        pass
    return d


def _tokens_file() -> Path:
    return _access_dir() / "tokens.json"


def _secret_file() -> Path:
    return _access_dir() / "secret.key"


def _default_store() -> Dict[str, Any]:
    return {"version": 1, "tokens": {}}


def _load_store_locked() -> Dict[str, Any]:
    path = _tokens_file()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("tokens"), dict):
                data.setdefault("version", 1)
                return data
    except Exception:
        pass
    return _default_store()


def _save_store_locked(store: Dict[str, Any]) -> None:
    path = _tokens_file()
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


def _get_signing_secret_locked() -> bytes:
    path = _secret_file()
    try:
        if path.is_file():
            raw = path.read_text(encoding="ascii").strip()
            if raw:
                return bytes.fromhex(raw)
    except Exception:
        pass
    secret = secrets.token_bytes(32)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(secret.hex(), encoding="ascii")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        pass
    return secret


def hash_secret(secret: str) -> str:
    return hashlib.sha256(str(secret or "").encode("utf-8")).hexdigest()


def public_url() -> str:
    base = (os.environ.get("MEUTV_PUBLIC_URL") or DEFAULT_PUBLIC_URL).strip().rstrip("/")
    return base or DEFAULT_PUBLIC_URL


def invite_url(secret: str, base_url: str = "") -> str:
    base = (base_url or public_url()).strip().rstrip("/")
    return f"{base}/entrar/{secret}"


def is_valid_secret_format(secret: object) -> bool:
    return bool(_TOKEN_RE.match(str(secret or "").strip()))


def normalize_access_code(raw: object) -> str:
    """Strip spaces/dashes and uppercase a short access code for comparison/hashing."""
    return re.sub(r"[\s\-_.]+", "", str(raw or "").strip()).upper()


def format_access_code(norm_code: str) -> str:
    """Format an 8-char code as XXXX-XXXX for readable sharing."""
    clean = normalize_access_code(norm_code)
    if len(clean) == 8:
        return clean[:4] + "-" + clean[4:]
    return clean


def is_valid_code_format(raw: object) -> bool:
    return bool(_CODE_RE.match(normalize_access_code(raw)))


def _new_secret() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def _new_code(length: int = DEFAULT_CODE_LEN) -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))


def _code_taken_locked(store: Dict[str, Any], norm_code: str, exclude_id: str = "") -> bool:
    digest = hash_secret(norm_code)
    for rec in (store.get("tokens") or {}).values():
        if not isinstance(rec, dict):
            continue
        if exclude_id and rec.get("id") == exclude_id:
            continue
        stored = str(rec.get("code_hash") or "")
        if stored and hmac.compare_digest(stored, digest):
            return True
    return False


def _assign_code_locked(store: Dict[str, Any], custom_code: str = "", exclude_id: str = "") -> str:
    if custom_code and str(custom_code).strip():
        norm = normalize_access_code(custom_code)
        if not is_valid_code_format(norm):
            raise ValueError("codigo deve ter 6 a 24 letras/numeros")
        if _code_taken_locked(store, norm, exclude_id=exclude_id):
            raise ValueError("codigo ja esta em uso")
        return norm
    for _ in range(40):
        candidate = _new_code()
        if not _code_taken_locked(store, candidate, exclude_id=exclude_id):
            return candidate
    return _new_code(10)


def _new_id_locked(store: Dict[str, Any]) -> str:
    tokens = store.setdefault("tokens", {})
    for _ in range(50):
        candidate = "tk-" + secrets.token_hex(4)
        if candidate not in tokens:
            return candidate
    return "tk-" + secrets.token_hex(8)


def _record_status(rec: Dict[str, Any], now: Optional[int] = None) -> str:
    now = int(now if now is not None else time.time())
    if int(rec.get("revoked_at") or 0):
        return "revoked"
    expires_at = int(rec.get("expires_at") or 0)
    if expires_at and expires_at <= now:
        return "expired"
    return "active"


def public_record(rec: Dict[str, Any], now: Optional[int] = None) -> Dict[str, Any]:
    now = int(now if now is not None else time.time())
    expires_at = int(rec.get("expires_at") or 0)
    revoked_at = int(rec.get("revoked_at") or 0)
    status = _record_status(rec, now)
    devices = [str(d) for d in (rec.get("devices") or []) if str(d).strip()]
    out = {
        "id": rec.get("id", ""),
        "name": rec.get("name", ""),
        "role": rec.get("role", "family"),
        "plan": rec.get("plan", DEFAULT_PLAN),
        "proc_mode": normalize_proc_mode(rec.get("proc_mode"), "auto"),
        "created_at": int(rec.get("created_at") or 0),
        "expires_at": expires_at,
        "revoked_at": revoked_at,
        "auth_version": int(rec.get("auth_version") or 1),
        "last_seen": int(rec.get("last_seen") or 0),
        "last_device": rec.get("last_device", ""),
        "devices_seen": devices,
        "devices_count": len(devices),
        "has_code": bool(rec.get("code_hash")),
        "notes": rec.get("notes", ""),
        "status": status,
    }
    if expires_at:
        out["expires_in_days"] = max(0, int((expires_at - now) // 86400))
    return out


def create_token(
    name: str,
    days: int = DEFAULT_TTL_DAYS,
    role: str = "family",
    plan: str = DEFAULT_PLAN,
    notes: str = "",
    code: str = "",
    proc_mode: str = "auto",
) -> Dict[str, Any]:
    """Create a token + short access code; return {'token', 'code', 'record'}."""
    clean_name = str(name or "").strip()[:80] or "Convidado"
    clean_role = str(role or "family").strip().lower()
    if clean_role not in _ROLE_VALUES:
        raise ValueError("role must be 'family' or 'admin'")
    clean_plan = str(plan or DEFAULT_PLAN).strip()[:40] or DEFAULT_PLAN
    clean_pm = str(proc_mode or "auto").strip().lower() or "auto"
    if clean_pm not in _PROC_MODE_VALUES:
        raise ValueError("proc_mode must be 'auto', 'client', or 'server'")
    try:
        ttl_days = int(days)
    except (TypeError, ValueError):
        ttl_days = DEFAULT_TTL_DAYS
    if ttl_days < 0:
        raise ValueError("days must be >= 0 (0 = no expiry)")
    now = int(time.time())
    secret = _new_secret()
    with _lock:
        store = _load_store_locked()
        norm_code = _assign_code_locked(store, custom_code=code)
        tokens = store.setdefault("tokens", {})
        token_id = _new_id_locked(store)
        rec = {
            "id": token_id,
            "name": clean_name,
            "role": clean_role,
            "plan": clean_plan,
            "proc_mode": clean_pm,
            "created_at": now,
            "expires_at": (now + ttl_days * 86400) if ttl_days > 0 else 0,
            "revoked_at": 0,
            "token_hash": hash_secret(secret),
            "code_hash": hash_secret(norm_code),
            "auth_version": 1,
            "last_seen": 0,
            "last_device": "",
            "devices": [],
            "notes": str(notes or "").strip()[:200],
        }
        tokens[token_id] = rec
        _save_store_locked(store)
        return {
            "token": secret,
            "code": format_access_code(norm_code),
            "record": public_record(rec, now),
        }


def get_token(token_id: str) -> Optional[Dict[str, Any]]:
    tid = str(token_id or "").strip()
    if not tid:
        return None
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if isinstance(rec, dict):
            return public_record(rec)
    return None


def list_tokens() -> List[Dict[str, Any]]:
    now = int(time.time())
    with _lock:
        store = _load_store_locked()
        rows = [
            public_record(rec, now)
            for rec in (store.get("tokens") or {}).values()
            if isinstance(rec, dict)
        ]
    rows.sort(key=lambda r: (int(r.get("created_at") or 0), int(r.get("auth_version") or 0)), reverse=True)
    return rows


def has_active_admin() -> bool:
    """Return True when at least one active admin token exists."""
    now = int(time.time())
    with _lock:
        store = _load_store_locked()
        for rec in (store.get("tokens") or {}).values():
            if isinstance(rec, dict) and rec.get("role") == "admin" and _record_status(rec, now) == "active":
                return True
    return False


def _find_record_by_hash_locked(store: Dict[str, Any], field: str, plain: str) -> Optional[Dict[str, Any]]:
    digest = hash_secret(plain)
    for rec in (store.get("tokens") or {}).values():
        if not isinstance(rec, dict):
            continue
        stored = str(rec.get(field) or "")
        if stored and hmac.compare_digest(stored, digest):
            return rec
    return None


def _validate_found_record(rec: Optional[Dict[str, Any]], now: int) -> Tuple[Optional[Dict[str, Any]], str]:
    if not isinstance(rec, dict):
        return None, "invalid"
    status = _record_status(rec, now)
    if status != "active":
        return None, status
    return public_record(rec, now), "ok"


def validate_token(secret: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Return (public_record, 'ok') or (None, reason) for a full mtv_ token."""
    raw = str(secret or "").strip()
    if not is_valid_secret_format(raw):
        return None, "invalid"
    now = int(time.time())
    with _lock:
        store = _load_store_locked()
        rec = _find_record_by_hash_locked(store, "token_hash", raw)
        return _validate_found_record(rec, now)


def validate_code(code: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Return (public_record, 'ok') or (None, reason) for a short access code."""
    norm = normalize_access_code(code)
    if not is_valid_code_format(norm):
        return None, "invalid"
    now = int(time.time())
    with _lock:
        store = _load_store_locked()
        rec = _find_record_by_hash_locked(store, "code_hash", norm)
        return _validate_found_record(rec, now)


def validate_credential(raw: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Accept either an invite token (mtv_...) or a short access code."""
    cleaned = str(raw or "").strip()
    if is_valid_secret_format(cleaned):
        return validate_token(cleaned)
    return validate_code(cleaned)


def revoke_token(token_id: str) -> bool:
    tid = str(token_id or "").strip()
    if not tid:
        return False
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if not isinstance(rec, dict):
            return False
        rec["revoked_at"] = int(time.time())
        rec["auth_version"] = int(rec.get("auth_version") or 1) + 1
        _save_store_locked(store)
        _last_touch.pop(tid, None)
        return True


def rotate_token(token_id: str, days: Optional[int] = None, code: str = "") -> Optional[Dict[str, Any]]:
    """Generate a new link secret + short code; invalidates old credentials and sessions."""
    tid = str(token_id or "").strip()
    if not tid:
        return None
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if not isinstance(rec, dict):
            return None
        if int(rec.get("revoked_at") or 0):
            raise ValueError("token is revoked")
        secret = _new_secret()
        norm_code = _assign_code_locked(store, custom_code=code, exclude_id=tid)
        rec["token_hash"] = hash_secret(secret)
        rec["code_hash"] = hash_secret(norm_code)
        rec["auth_version"] = int(rec.get("auth_version") or 1) + 1
        if days is not None:
            ttl_days = int(days)
            if ttl_days < 0:
                raise ValueError("days must be >= 0")
            now = int(time.time())
            rec["expires_at"] = (now + ttl_days * 86400) if ttl_days > 0 else 0
        _save_store_locked(store)
        _last_touch.pop(tid, None)
        return {
            "token": secret,
            "code": format_access_code(norm_code),
            "record": public_record(rec),
        }


def update_token(
    token_id: str,
    name: Optional[str] = None,
    role: Optional[str] = None,
    plan: Optional[str] = None,
    notes: Optional[str] = None,
    proc_mode: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update mutable metadata on an existing access account."""
    tid = str(token_id or "").strip()
    if not tid:
        return None
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if not isinstance(rec, dict):
            return None
        if name is not None:
            clean_name = str(name).strip()[:80]
            if not clean_name:
                raise ValueError("nome nao pode ser vazio")
            rec["name"] = clean_name
        if role is not None:
            clean_role = str(role).strip().lower()
            if clean_role not in _ROLE_VALUES:
                raise ValueError("role must be 'family' or 'admin'")
            rec["role"] = clean_role
        if plan is not None:
            rec["plan"] = str(plan).strip()[:40] or DEFAULT_PLAN
        if notes is not None:
            rec["notes"] = str(notes).strip()[:200]
        if proc_mode is not None:
            clean_pm = str(proc_mode or "auto").strip().lower() or "auto"
            if clean_pm not in _PROC_MODE_VALUES:
                raise ValueError("proc_mode must be 'auto', 'client', or 'server'")
            rec["proc_mode"] = clean_pm
        _save_store_locked(store)
        return public_record(rec)


def unlink_device(token_id: str, device_id: str) -> Optional[Dict[str, Any]]:
    """Detach a physical device id from an account's linked devices list."""
    tid = str(token_id or "").strip()
    dev = str(device_id or "").strip()[:64]
    if not tid or not dev:
        return None
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if not isinstance(rec, dict):
            return None
        devs = [str(d) for d in (rec.get("devices") or []) if str(d).strip() and str(d).strip() != dev]
        rec["devices"] = devs
        if rec.get("last_device") == dev:
            rec["last_device"] = devs[-1] if devs else ""
        _save_store_locked(store)
        _last_touch.pop(tid, None)
        return public_record(rec)


def _detach_device_from_tokens_locked(store: Dict[str, Any], dev: str, keep_tid: str = "") -> int:
    """Remove ``dev`` from every token's devices list except ``keep_tid``."""
    changed = 0
    for other_tid, rec in (store.get("tokens") or {}).items():
        if other_tid == keep_tid or not isinstance(rec, dict):
            continue
        devs = [str(d) for d in (rec.get("devices") or []) if str(d).strip()]
        if dev not in devs:
            continue
        devs = [d for d in devs if d != dev]
        rec["devices"] = devs
        if rec.get("last_device") == dev:
            rec["last_device"] = devs[-1] if devs else ""
        _last_touch.pop(str(rec.get("id") or other_tid), None)
        changed += 1
    return changed


def unlink_device_everywhere(device_id: str) -> int:
    """Remove a physical device id from every account's linked devices list."""
    dev = str(device_id or "").strip()[:64]
    if not dev:
        return 0
    with _lock:
        store = _load_store_locked()
        changed = _detach_device_from_tokens_locked(store, dev)
        if changed:
            _save_store_locked(store)
    return changed


def delete_token(token_id: str) -> bool:
    """Permanently delete a revoked account record (active accounts must be revoked first)."""
    tid = str(token_id or "").strip()
    if not tid:
        return False
    with _lock:
        store = _load_store_locked()
        tokens = store.get("tokens") or {}
        rec = tokens.get(tid)
        if not isinstance(rec, dict):
            return False
        if not int(rec.get("revoked_at") or 0):
            raise ValueError("revogue a conta antes de excluir")
        del tokens[tid]
        _save_store_locked(store)
        _last_touch.pop(tid, None)
        return True


def extend_token(token_id: str, days: int) -> Optional[Dict[str, Any]]:
    """Extend validity by N days from now (or from current expiry if in future)."""
    tid = str(token_id or "").strip()
    try:
        add_days = int(days)
    except (TypeError, ValueError):
        raise ValueError("days must be an integer")
    if add_days == 0:
        raise ValueError("days must be non-zero")
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if not isinstance(rec, dict):
            return None
        now = int(time.time())
        current = int(rec.get("expires_at") or 0)
        if current == 0:  # already never expires
            return public_record(rec, now)
        base = max(now, current)
        new_exp = base + add_days * 86400
        if new_exp <= now:
            raise ValueError("new expiry must be in the future")
        rec["expires_at"] = new_exp
        _save_store_locked(store)
        return public_record(rec, now)


def _touch_token_locked(rec: Dict[str, Any], device_id: str = "") -> None:
    now = int(time.time())
    tid = str(rec.get("id") or "")
    last = _last_touch.get(tid, 0)
    dev = str(device_id or "").strip()[:64]
    devs = [str(d) for d in (rec.get("devices") or []) if str(d).strip()]
    is_new_dev = bool(dev and dev != "default" and dev not in devs)
    if (now - last < TOUCH_MIN_INTERVAL_SEC) and not is_new_dev:
        return
    rec["last_seen"] = now
    if dev and dev != "default":
        rec["last_device"] = dev
        if dev not in devs and len(devs) < MAX_DEVICES_PER_TOKEN:
            devs.append(dev)
            rec["devices"] = devs
    _last_touch[tid] = now


def touch_token(token_id: str, device_id: str = "") -> None:
    """Record token activity and keep each physical device attached to one account at a time."""
    tid = str(token_id or "").strip()
    if not tid:
        return
    dev = str(device_id or "").strip()[:64]
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if not isinstance(rec, dict):
            return
        before = (rec.get("last_seen"), rec.get("last_device"), list(rec.get("devices") or []))
        _touch_token_locked(rec, dev)
        after = (rec.get("last_seen"), rec.get("last_device"), list(rec.get("devices") or []))
        detached = _detach_device_from_tokens_locked(store, dev, keep_tid=tid) if (dev and dev != "default") else 0
        if detached or after != before:
            _save_store_locked(store)


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign(payload_b64: str) -> str:
    with _lock:
        key = _get_signing_secret_locked()
    digest = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
    return _b64e(digest)


def make_session(record: Dict[str, Any], now: Optional[int] = None) -> Tuple[str, int]:
    """Create signed cookie value + max-age for a validated token record."""
    now = int(now if now is not None else time.time())
    expires_at = int(record.get("expires_at") or 0)
    exp = now + SESSION_MAX_AGE_SEC
    if expires_at:
        exp = min(exp, expires_at)
    max_age = max(0, exp - now)
    payload = {
        "tid": str(record.get("id") or ""),
        "role": str(record.get("role") or "family"),
        "ver": int(record.get("auth_version") or 1),
        "iat": now,
        "exp": exp,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64e(raw)
    return payload_b64 + "." + _sign(payload_b64), max_age


def parse_session(cookie_value: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Validate signed session cookie against live token state."""
    raw = str(cookie_value or "").strip()
    if not raw or raw.count(".") != 1:
        return None, "invalid"
    payload_b64, sig = raw.split(".", 1)
    try:
        expected = _sign(payload_b64)
    except Exception:
        return None, "invalid"
    if not hmac.compare_digest(expected, sig):
        return None, "invalid"
    try:
        payload = json.loads(_b64d(payload_b64).decode("utf-8"))
    except Exception:
        return None, "invalid"
    if not isinstance(payload, dict):
        return None, "invalid"
    now = int(time.time())
    try:
        exp = int(payload.get("exp") or 0)
    except (TypeError, ValueError):
        return None, "invalid"
    if exp <= now:
        return None, "expired"
    tid = str(payload.get("tid") or "")
    if not tid:
        return None, "invalid"
    with _lock:
        store = _load_store_locked()
        rec = (store.get("tokens") or {}).get(tid)
        if not isinstance(rec, dict):
            return None, "invalid"
        if int(rec.get("revoked_at") or 0):
            return None, "revoked"
        expires_at = int(rec.get("expires_at") or 0)
        if expires_at and expires_at <= now:
            return None, "expired"
        if int(rec.get("auth_version") or 1) != int(payload.get("ver") or 0):
            return None, "invalid"
        if str(rec.get("role") or "family") != str(payload.get("role") or ""):
            return None, "invalid"
        return public_record(rec, now), "ok"


def _fmt_ts(ts: int) -> str:
    if not ts:
        return "nunca"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(ts)))


def _print_record(rec: Dict[str, Any]) -> None:
    exp = _fmt_ts(int(rec.get("expires_at") or 0)) if rec.get("expires_at") else "nunca"
    print(f"id={rec.get('id')}  nome={rec.get('name')}  papel={rec.get('role')}  plano={rec.get('plan')}")
    print(f"  status={rec.get('status')}  expira={exp}")
    if rec.get("last_seen"):
        print(f"  ultimo_acesso={_fmt_ts(int(rec.get('last_seen') or 0))}  ultimo_device={rec.get('last_device') or '-'}")
    if rec.get("notes"):
        print(f"  notas={rec.get('notes')}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m core.access",
        description="Gerencia tokens de acesso (links de convite) do MeuTV.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Cria um token e codigo de acesso")
    p_create.add_argument("--name", required=True, help="Nome de quem vai usar (ex: Mae)")
    p_create.add_argument("--days", type=int, default=None, help="Validade em dias (0 = sem validade)")
    p_create.add_argument("--role", choices=_ROLE_VALUES, default="family")
    p_create.add_argument("--plan", default=DEFAULT_PLAN)
    p_create.add_argument("--notes", default="")
    p_create.add_argument("--code", default="", help="Opcional: codigo curto personalizado (6-24 chars)")
    p_create.add_argument("--base-url", default="", help="URL base do link (padrao: MEUTV_PUBLIC_URL)")

    sub.add_parser("list", help="Lista tokens cadastrados")

    p_show = sub.add_parser("show", help="Mostra um token")
    p_show.add_argument("--id", required=True)

    p_revoke = sub.add_parser("revoke", help="Revoga um token e derruba sessoes ativas")
    p_revoke.add_argument("--id", required=True)

    p_rotate = sub.add_parser("rotate", help="Gera novo link/codigo e invalida os antigos")
    p_rotate.add_argument("--id", required=True)
    p_rotate.add_argument("--days", type=int, default=None, help="Opcional: redefine validade em dias")
    p_rotate.add_argument("--code", default="", help="Opcional: codigo curto personalizado")
    p_rotate.add_argument("--base-url", default="")

    p_extend = sub.add_parser("extend", help="Estende a validade de um token")
    p_extend.add_argument("--id", required=True)
    p_extend.add_argument("--days", type=int, required=True)

    args = parser.parse_args(argv)

    if args.cmd == "create":
        role = args.role
        if args.days is None:
            days = DEFAULT_ADMIN_TTL_DAYS if role == "admin" else DEFAULT_TTL_DAYS
        else:
            days = args.days
        try:
            result = create_token(
                args.name,
                days=days,
                role=role,
                plan=args.plan,
                notes=args.notes,
                code=args.code,
            )
        except ValueError as exc:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        rec = result["record"]
        print("Acesso criado.")
        _print_record(rec)
        print(f"Codigo: {result['code']}")
        print(f"Link:   {invite_url(result['token'], args.base_url)}")
        print("Guarde este codigo e link: eles nao serao mostrados de novo (so os hashes ficam salvos).")
        return 0

    if args.cmd == "list":
        rows = list_tokens()
        if not rows:
            print("Nenhum token cadastrado.")
            return 0
        for rec in rows:
            exp = _fmt_ts(int(rec.get("expires_at") or 0)) if rec.get("expires_at") else "nunca"
            last = _fmt_ts(int(rec.get("last_seen") or 0)) if rec.get("last_seen") else "-"
            print(
                f"{rec['id']}  {rec['status']:<7}  {rec['role']:<6}  {rec['name'][:24]:<24}  "
                f"plano={rec['plan']:<10}  expira={exp:<16}  ultimo={last}"
            )
        return 0

    if args.cmd == "show":
        rec = get_token(args.id)
        if not rec:
            print("token nao encontrado", file=sys.stderr)
            return 1
        _print_record(rec)
        return 0

    if args.cmd == "revoke":
        if not revoke_token(args.id):
            print("token nao encontrado", file=sys.stderr)
            return 1
        print(f"Token {args.id} revogado.")
        return 0

    if args.cmd == "rotate":
        try:
            result = rotate_token(args.id, days=args.days, code=args.code)
        except ValueError as exc:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        if not result:
            print("token nao encontrado", file=sys.stderr)
            return 1
        print("Novo codigo e link gerados (anteriores e sessoes invalidados).")
        _print_record(result["record"])
        print(f"Codigo: {result['code']}")
        print(f"Link:   {invite_url(result['token'], args.base_url)}")
        return 0

    if args.cmd == "extend":
        try:
            rec = extend_token(args.id, args.days)
        except ValueError as exc:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        if not rec:
            print("token nao encontrado", file=sys.stderr)
            return 1
        print(f"Token {args.id} estendido. Expira em: {_fmt_ts(int(rec.get('expires_at') or 0))}")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
