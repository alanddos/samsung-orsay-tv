"""Controlled direct IPTV offload leases and per-line connection budget.

The client resolves an IPTV URL through ``/api/iptv/resolve``. When a direct
upstream source is playable by the browser (native MP4/WebM, HLS or MPEG-TS)
we mint a short-lived signed lease bound to the device/account and to the
current IPTV line. The proxy owns the connection budget per line:

- active direct leases (one upstream slot each)
- active proxy/relay/VOD upstream connections for the same line

Leases expire unless renewed by heartbeats (sliding TTL) and can be released
explicitly when playback stops or falls back to the proxy.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from core import access

DEFAULT_LEASE_TTL_SEC = 180.0
DEFAULT_HEARTBEAT_INTERVAL_SEC = 5
_MAX_SOURCES = 8
_LEASE_SAVE_HEARTBEAT_SEC = 15.0

_lock = threading.RLock()
_leases: Dict[str, Dict[str, Any]] = {}
_loaded_cache_root: str = ""


def _cache_root() -> Path:
    raw = (os.environ.get("CACHE_DIR") or "").strip()
    if raw:
        return Path(raw).resolve()
    return (Path(__file__).resolve().parents[2] / "cache").resolve()


def _leases_file() -> Path:
    return _cache_root() / "iptv_leases.json"


def _ensure_loaded_locked(now: Optional[float] = None) -> None:
    global _loaded_cache_root
    root_s = str(_cache_root())
    if _loaded_cache_root == root_s:
        return
    _leases.clear()
    _loaded_cache_root = root_s
    p = _leases_file()
    if not p.is_file():
        return
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw.get("leases") if isinstance(raw, dict) else None
        now_f = float(now if now is not None else time.time())
        if isinstance(items, dict):
            for lid, rec in items.items():
                if not isinstance(rec, dict):
                    continue
                if float(rec.get("expires_at") or 0) <= now_f:
                    continue
                _leases[str(lid)] = rec
    except Exception:
        pass


def _save_leases_locked() -> None:
    try:
        p = _leases_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        payload = {
            "version": 1,
            "leases": dict(_leases),
        }
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass


def reset() -> None:
    """Clear in-memory and persisted leases (used by tests and in-process shutdown)."""
    global _loaded_cache_root
    with _lock:
        _leases.clear()
        _loaded_cache_root = ""
        try:
            p = _leases_file()
            if p.is_file():
                p.unlink()
        except Exception:
            pass


def clear_memory_only() -> None:
    """Simulate a process restart without deleting persisted leases (for tests)."""
    global _loaded_cache_root
    with _lock:
        _leases.clear()
        _loaded_cache_root = ""


def lease_ttl_sec() -> float:
    raw = (os.environ.get("MEUTV_IPTV_LEASE_TTL_SEC") or "").strip()
    try:
        val = float(raw)
        if val >= 15.0:
            return val
    except (TypeError, ValueError):
        pass
    return DEFAULT_LEASE_TTL_SEC


def max_connections_per_line() -> int:
    """Configured per-line simultaneous connection budget (0 = unlimited)."""
    raw = (os.environ.get("MEUTV_IPTV_MAX_CONNECTIONS") or "").strip()
    try:
        val = int(raw)
        return max(0, val)
    except (TypeError, ValueError):
        return 0


def line_key_for_url(url: str) -> str:
    """Return a stable, non-secret key identifying the IPTV line behind a URL.

    Xtream-style URLs embed ``user/password`` in the path. We hash those
    credentials together with the host so different providers/lines never
    share a budget, while the raw credentials are never stored in leases or
    logs. Non-Xtream URLs fall back to the hostname (e.g. HBO relay hosts).
    """
    raw = str(url or "").strip()
    try:
        parsed = urlsplit(raw)
    except Exception:
        return "host:unknown"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return "host:unknown"
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port:
        host = f"{host}:{port}"
    parts = [p for p in (parsed.path or "").split("/") if p]
    low = [p.lower() for p in parts]
    user = pwd = ""
    if len(parts) >= 4 and low[0] in ("live", "movie", "series", "hls") and parts[1] and parts[2]:
        # http://host/live/user/pass/123.ts (or /movie/... /series/...)
        user, pwd = parts[1], parts[2]
    elif len(parts) >= 3 and low[0] not in ("live", "movie", "series", "hls", "api"):
        # Xtream fallback style: http://host/user/pass/123.ts
        if re.match(r"^\d+(?:\.[A-Za-z0-9]+)?$", parts[2] or ""):
            user, pwd = parts[0], parts[1]
    if user or pwd:
        digest = hashlib.sha256(f"{user}\x00{pwd}".encode("utf-8")).hexdigest()[:16]
        return f"xtream:{host}:{digest}"
    return f"host:{host}"


def _proxy_connections_for_line(line_key: str) -> int:
    try:
        from routes import stream as stream_mod

        urls = stream_mod.active_upstream_connections()
    except Exception:
        urls = []
    count = 0
    for u in urls or []:
        if line_key_for_url(u) == line_key:
            count += 1
    return count


def _cleanup_locked(now: float) -> None:
    expired = [lid for lid, rec in _leases.items() if float(rec.get("expires_at") or 0) <= now]
    for lid in expired:
        _leases.pop(lid, None)


def _new_lease_id_locked() -> str:
    for _ in range(40):
        lid = "ls-" + secrets.token_hex(6)
        if lid not in _leases:
            return lid
    return "ls-" + secrets.token_hex(10)


def _make_token(lease_id: str) -> str:
    return f"{lease_id}.{access._sign(lease_id)}"


def _parse_token(token: str) -> str:
    raw = str(token or "").strip()
    if not raw or raw.count(".") != 1:
        return ""
    lid, sig = raw.split(".", 1)
    if not lid.startswith("ls-") or not sig:
        return ""
    try:
        expected = access._sign(lid)
    except Exception:
        return ""
    if not hmac.compare_digest(expected, sig):
        return ""
    return lid


def _public_lease(rec: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(rec)
    out["lease_token"] = _make_token(str(rec.get("id") or ""))
    out["ttl_sec"] = lease_ttl_sec()
    out["heartbeat_interval"] = DEFAULT_HEARTBEAT_INTERVAL_SEC
    return out


def _active_rec_by_token_locked(token: str, now: float) -> Optional[Dict[str, Any]]:
    lid = _parse_token(token)
    if not lid:
        return None
    _cleanup_locked(now)
    rec = _leases.get(lid)
    if not rec or float(rec.get("expires_at") or 0) <= now:
        return None
    return rec


def line_usage(line_key: str, exclude_device: str = "", now: Optional[float] = None) -> int:
    """Count active upstream slots for a line: direct leases + proxy streams."""
    now_f = float(now if now is not None else time.time())
    with _lock:
        _ensure_loaded_locked(now_f)
        _cleanup_locked(now_f)
        lease_count = 0
        for rec in _leases.values():
            if rec.get("line_key") != line_key:
                continue
            if not rec.get("direct_active", True):
                continue
            if exclude_device and rec.get("device_id") == exclude_device:
                continue
            lease_count += 1
        proxy_count = _proxy_connections_for_line(line_key)
    return lease_count + proxy_count


def create_lease(
    *,
    url: str,
    upstream_url: str,
    sources: List[Dict[str, str]],
    mode: str,
    device_id: str,
    account_id: str = "",
    account_name: str = "",
    title: str = "",
    name: str = "",
    group: str = "",
    logo: str = "",
    badge: str = "",
    kind: str = "",
    quality: str = "",
    cid: str = "",
    client: str = "",
    is_vod: bool = False,
    is_live: bool = True,
    is_series: bool = False,
    start_sec: float = 0.0,
    proxy_native_vod: bool = False,
    allow_hevc: bool = False,
    ttl_sec: Optional[float] = None,
    now: Optional[float] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Create/replace a device lease if the IPTV line budget allows it.

    Returns ``(lease, "")`` on success or ``(None, reason)`` when the line is
    already at its configured connection budget (``line_budget``).
    """
    now_f = float(now if now is not None else time.time())
    ttl = float(ttl_sec) if ttl_sec is not None else lease_ttl_sec()
    ttl = max(15.0, ttl)
    lk = line_key_for_url(upstream_url or url)
    limit = max_connections_per_line()
    clean_sources = []
    for src in sources or []:
        if not isinstance(src, dict):
            continue
        u = str(src.get("url") or "").strip()
        m = str(src.get("mode") or "").strip().lower()
        if not u or m not in ("native", "hls", "mpegts"):
            continue
        if len(clean_sources) >= _MAX_SOURCES:
            break
        clean_sources.append({"url": u, "mode": m})
    if not clean_sources:
        return None, "unsupported"

    device_key = str(device_id or "").strip()
    with _lock:
        _ensure_loaded_locked(now_f)
        _cleanup_locked(now_f)
        lease_count = 0
        for rec in _leases.values():
            if rec.get("line_key") != lk:
                continue
            if not rec.get("direct_active", True):
                continue
            if device_key and rec.get("device_id") == device_key:
                continue
            lease_count += 1
        proxy_count = _proxy_connections_for_line(lk)
        if limit > 0 and (lease_count + proxy_count) >= limit:
            return None, "line_budget"
        # One active lease per physical device: a channel switch / seek replaces it.
        if device_key:
            for old_id in [lid for lid, rec in _leases.items() if rec.get("device_id") == device_key]:
                _leases.pop(old_id, None)
        lid = _new_lease_id_locked()
        rec: Dict[str, Any] = {
            "id": lid,
            "created_at": now_f,
            "last_seen": now_f,
            "expires_at": now_f + ttl,
            "line_key": lk,
            "device_id": device_key,
            "account_id": str(account_id or "")[:60],
            "account_name": str(account_name or "")[:80],
            "client": str(client or ("tv" if device_key.startswith("tv-") else "web"))[:20],
            "url": str(url or "")[:4000],
            "upstream_url": str(upstream_url or "")[:4000],
            "sources": clean_sources,
            "mode": str(mode or clean_sources[0]["mode"]),
            "title": str(title or name or "IPTV")[:140],
            "name": str(name or title or "")[:140],
            "group": str(group or "")[:80],
            "logo": str(logo or "")[:500],
            "badge": str(badge or "")[:32],
            "kind": str(kind or ("vod" if is_vod else "iptv"))[:24],
            "quality": str(quality or "")[:16],
            "cid": str(cid or "")[:40],
            "is_vod": bool(is_vod),
            "is_live": bool(is_live),
            "is_series": bool(is_series),
            "start_sec": max(0.0, float(start_sec or 0.0)),
            "proxy_native_vod": bool(proxy_native_vod),
            "allow_hevc": bool(allow_hevc),
            "direct_active": True,
        }
        _leases[lid] = rec
        _save_leases_locked()
        return _public_lease(rec), ""


def get_lease(token: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    now_f = float(now if now is not None else time.time())
    with _lock:
        _ensure_loaded_locked(now_f)
        rec = _active_rec_by_token_locked(token, now_f)
        return _public_lease(rec) if rec else None


def get_lease_by_id(lease_id: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    now_f = float(now if now is not None else time.time())
    with _lock:
        _ensure_loaded_locked(now_f)
        _cleanup_locked(now_f)
        rec = _leases.get(str(lease_id or "").strip())
        return _public_lease(rec) if rec else None


def open_lease(token: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Validate a lease for the public /play page and extend its TTL."""
    now_f = float(now if now is not None else time.time())
    ttl = lease_ttl_sec()
    with _lock:
        _ensure_loaded_locked(now_f)
        rec = _active_rec_by_token_locked(token, now_f)
        if not rec:
            return None
        rec["last_seen"] = now_f
        rec["expires_at"] = now_f + ttl
        rec["direct_active"] = True
        _save_leases_locked()
        return _public_lease(rec)


def heartbeat_lease(token: str, payload: Optional[Dict[str, Any]] = None, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Sliding TTL renewal; tracks whether the lease is actually direct-active."""
    now_f = float(now if now is not None else time.time())
    ttl = lease_ttl_sec()
    pl = payload if isinstance(payload, dict) else {}
    with _lock:
        _ensure_loaded_locked(now_f)
        rec = _active_rec_by_token_locked(token, now_f)
        if not rec:
            return None
        prev_direct = bool(rec.get("direct_active", True))
        prev_saved = float(rec.get("_saved_at") or rec.get("created_at") or 0.0)
        rec["last_seen"] = now_f
        rec["expires_at"] = now_f + ttl
        nested = pl.get("playing") if isinstance(pl.get("playing"), dict) else {}
        if "offload" in nested:
            rec["direct_active"] = bool(nested.get("offload"))
        elif "offload" in pl:
            rec["direct_active"] = bool(pl.get("offload"))
        if (bool(rec.get("direct_active", True)) != prev_direct) or ((now_f - prev_saved) >= _LEASE_SAVE_HEARTBEAT_SEC):
            rec["_saved_at"] = now_f
            _save_leases_locked()
        return _public_lease(rec)


def release_lease(token: str, now: Optional[float] = None) -> bool:
    """Release a lease by its signed token (idempotent)."""
    lid = _parse_token(token)
    if not lid:
        return False
    with _lock:
        _ensure_loaded_locked(now)
        rec = _leases.pop(lid, None)
        if rec is not None:
            _save_leases_locked()
    return rec is not None


def release_device_leases(device_id: str) -> int:
    """Drop any active lease owned by a device (used when removing a device)."""
    dev = str(device_id or "").strip()
    if not dev:
        return 0
    removed = 0
    with _lock:
        _ensure_loaded_locked()
        for lid in [k for k, v in _leases.items() if v.get("device_id") == dev]:
            _leases.pop(lid, None)
            removed += 1
        if removed:
            _save_leases_locked()
    return removed


def _relay_sig_for(lease_id: str, url: str) -> str:
    return access._sign(f"relay:{lease_id}:{url}")


def sign_relay_url(token: str, url: str) -> str:
    """Return an HMAC signature binding ``url`` to the lease behind ``token``."""
    lid = _parse_token(token)
    if not lid or not url:
        return ""
    return _relay_sig_for(lid, str(url))


def verify_relay_url(
    token: str,
    b64_url: str,
    sig: str,
    now: Optional[float] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Verify an active lease token + URL HMAC signature and decode the target URL."""
    token_s = str(token or "").strip()
    b64_s = str(b64_url or "").strip()
    sig_s = str(sig or "").strip()
    if not token_s or not b64_s or not sig_s:
        return None, ""
    lid = _parse_token(token_s)
    if not lid:
        return None, ""
    try:
        padded = b64_s + ("=" * (-len(b64_s) % 4))
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    except Exception:
        return None, ""
    try:
        expected = _relay_sig_for(lid, decoded)
    except Exception:
        return None, ""
    if not hmac.compare_digest(expected, sig_s):
        return None, ""
    now_f = float(now if now is not None else time.time())
    with _lock:
        _ensure_loaded_locked(now_f)
        rec = _active_rec_by_token_locked(token_s, now_f)
        if not rec:
            return None, ""
        return _public_lease(rec), decoded


def authorize_proxy_stream_request(token: str, b64_url: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Authorize a public /stream proxy request carrying ``lt=<lease_token>``.

    The request must be for the exact stream URL bound to the lease, so the
    token can't be reused to proxy arbitrary URLs.
    """
    token_s = str(token or "").strip()
    b64_s = str(b64_url or "").strip()
    if not token_s or not b64_s:
        return None
    try:
        decoded = base64.b64decode(b64_s).decode("utf-8")
    except Exception:
        return None
    now_f = float(now if now is not None else time.time())
    with _lock:
        _ensure_loaded_locked(now_f)
        rec = _active_rec_by_token_locked(token_s, now_f)
        if not rec:
            return None
        if decoded != str(rec.get("url") or ""):
            return None
        return _public_lease(rec)
