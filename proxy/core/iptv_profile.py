"""IPTV Watch Duration Profile for Favorites by Playback Time."""
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from core.channel_health import channel_id_for_url, health_registry
from core.config import CACHE_DIR
from core.sanitize import clean_http_url, clean_text, clean_url as sanitize_url

MAX_IPTV_PROFILE_CHANNELS = 300
MIN_WATCH_SESSION_SEC = 8.0

_INTERNAL_LOGO_RE = re.compile(r"^/logo\?b64=[A-Za-z0-9+/=%]+$")


def _clean_logo(raw: object) -> str:
    """Keep our own validated logo proxy path or a public http(s) image URL."""
    txt = str(raw or "").strip()
    if txt and _INTERNAL_LOGO_RE.match(txt):
        return txt
    return clean_http_url(txt, 1200)

_lock = threading.RLock()


def _profile_file() -> Path:
    cache_root = Path(os.environ.get("CACHE_DIR", str(CACHE_DIR)))
    return cache_root / "iptv_profile.json"


def fmt_watch_time(watch_sec: float) -> str:
    """Format cumulative seconds compactly for TV badges and /remote UI (e.g. '1h 25m', '42m')."""
    try:
        total = int(max(0, round(float(watch_sec))))
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    if total >= 3600:
        hours = total // 3600
        mins = (total % 3600) // 60
        return f"{hours}h {mins:02d}m" if mins else f"{hours}h"
    if total >= 60:
        return f"{total // 60}m"
    return f"{total}s"


def _default_profile() -> Dict[str, Any]:
    return {"channels": {}, "cat_scores": {}, "updated_at": 0}


def _load_profile_locked() -> Dict[str, Any]:
    pfile = _profile_file()
    try:
        if pfile.is_file():
            data = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict) and isinstance(data.get("channels"), dict):
                if not isinstance(data.get("cat_scores"), dict):
                    data["cat_scores"] = {}
                return data
    except Exception:
        pass
    return _default_profile()


def _save_profile_locked(data: Dict[str, Any]) -> None:
    pfile = _profile_file()
    try:
        pfile.parent.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = int(time.time())
        tmp = pfile.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, pfile)
    except Exception:
        pass


def _trim_channels_locked(channels: Dict[str, Any]) -> None:
    if len(channels) <= MAX_IPTV_PROFILE_CHANNELS:
        return
    ordered = sorted(
        channels.items(),
        key=lambda kv: (float(kv[1].get("watch_sec") or 0), int(kv[1].get("last_watched") or 0)),
        reverse=True,
    )
    trimmed = dict(ordered[:MAX_IPTV_PROFILE_CHANNELS])
    channels.clear()
    channels.update(trimmed)


def record_iptv_watch(
    url: str,
    delta_sec: float,
    name: str = "",
    group: str = "",
    logo: str = "",
    new_session: bool = False,
) -> None:
    """Accumulate playback duration (in seconds) for a watched IPTV channel."""
    clean_url = (url or "").strip()
    if not clean_url:
        return
    try:
        delta = float(delta_sec)
    except (TypeError, ValueError):
        return
    if delta < 1.0:
        return

    cid = channel_id_for_url(clean_url)
    rec = health_registry.get_record(clean_url)
    rec_name = (rec.get("name") or "") if isinstance(rec, dict) else ""
    rec_group = (rec.get("group") or "") if isinstance(rec, dict) else ""

    resolved_name = clean_text(name or rec_name, 120)
    resolved_group = clean_text(group or rec_group, 60)
    clean_logo = _clean_logo(logo)
    now_ts = int(time.time())

    with _lock:
        data = _load_profile_locked()
        channels = data.setdefault("channels", {})
        cur = channels.get(cid)
        if not isinstance(cur, dict):
            cur = {
                "cid": cid,
                "name": resolved_name,
                "group": resolved_group,
                "logo": clean_logo,
                "url": clean_url,
                "watch_sec": 0.0,
                "sessions": 0,
                "last_watched": now_ts,
            }
            channels[cid] = cur

        cur["cid"] = cid
        cur["url"] = clean_url
        if resolved_name:
            cur["name"] = resolved_name
        if resolved_group:
            cur["group"] = resolved_group
        if clean_logo:
            cur["logo"] = clean_logo

        cur["watch_sec"] = round(float(cur.get("watch_sec") or 0.0) + delta, 1)
        if new_session:
            cur["sessions"] = int(cur.get("sessions") or 0) + 1
        cur["last_watched"] = now_ts
        if resolved_group and resolved_group.lower() not in ("todas", "favoritos", "iptv"):
            cscores = data.setdefault("cat_scores", {})
            gkey = resolved_group.strip().lower()
            cscores[gkey] = round(float(cscores.get(gkey) or 0.0) + max(0.5, delta / 12.0), 2)
        _trim_channels_locked(channels)
        _save_profile_locked(data)


def record_category_access(category_name: str, weight: float = 1.0) -> None:
    """Increment usage affinity when user browses or selects an IPTV category."""
    clean = (category_name or "").strip().lower()
    if not clean or clean in ("todas", "favoritos", "geral"):
        return
    with _lock:
        data = _load_profile_locked()
        cscores = data.setdefault("cat_scores", {})
        cscores[clean] = round(float(cscores.get(clean) or 0.0) + float(weight), 2)
        if len(cscores) > 80:
            top = dict(sorted(cscores.items(), key=lambda kv: float(kv[1] or 0), reverse=True)[:80])
            data["cat_scores"] = top
        _save_profile_locked(data)


def get_category_scores() -> Dict[str, float]:
    """Return {lower_category_name: score} for ordering IPTV category pills."""
    with _lock:
        data = _load_profile_locked()
        raw = data.get("cat_scores") or {}
        return {str(k).lower(): float(v or 0.0) for k, v in raw.items()}


def update_channel_meta(url: str, name: str = "", group: str = "", logo: str = "") -> None:
    """Enrich stored metadata for an already-tracked channel ID without changing watch time."""
    clean_url = (url or "").strip()
    if not clean_url:
        return
    cid = channel_id_for_url(clean_url)
    with _lock:
        data = _load_profile_locked()
        cur = data.get("channels", {}).get(cid)
        if not isinstance(cur, dict):
            return
        changed = False
        if name and cur.get("name") != name:
            cur["name"] = name.strip()
            changed = True
        if group and cur.get("group") != group:
            cur["group"] = group.strip()
            changed = True
        if logo and cur.get("logo") != logo:
            cur["logo"] = logo.strip()
            changed = True
        if changed:
            _save_profile_locked(data)


def get_watch_map() -> Dict[str, Dict[str, Any]]:
    """Return {cid: {watch_sec, watch_label, sessions, last_watched}} for fast channel enrichment."""
    with _lock:
        data = _load_profile_locked()
        out: Dict[str, Dict[str, Any]] = {}
        for cid, entry in (data.get("channels") or {}).items():
            if not isinstance(entry, dict):
                continue
            wsec = int(round(float(entry.get("watch_sec") or 0)))
            if wsec <= 0:
                continue
            out[cid] = {
                "watch_sec": wsec,
                "watch_label": fmt_watch_time(wsec),
                "sessions": int(entry.get("sessions") or 0),
                "last_watched": int(entry.get("last_watched") or 0),
                "name": entry.get("name") or "",
                "group": entry.get("group") or "",
            }
        return out


def get_favorites_summary(limit: int = 30) -> List[Dict[str, Any]]:
    """Return favorite IPTV channels sorted by highest cumulative playback duration."""
    with _lock:
        data = _load_profile_locked()
        items: List[Dict[str, Any]] = []
        for cid, entry in (data.get("channels") or {}).items():
            if not isinstance(entry, dict):
                continue
            wsec = int(round(float(entry.get("watch_sec") or 0)))
            if wsec <= 0:
                continue
            items.append({
                "cid": cid,
                "name": clean_text(entry.get("name"), 120, f"Canal {cid[:6]}"),
                "group": clean_text(entry.get("group"), 60, "IPTV"),
                "logo": _clean_logo(entry.get("logo")),
                "url": sanitize_url(entry.get("url")),
                "watch_sec": wsec,
                "watch_label": fmt_watch_time(wsec),
                "sessions": int(entry.get("sessions") or 0),
                "last_watched": int(entry.get("last_watched") or 0),
            })
        items.sort(key=lambda c: (-c["watch_sec"], -c["last_watched"]))
        return items[:limit]


def is_favorite_channel(cid: str = "", url: str = "") -> bool:
    """Return True if a channel is currently marked or tracked in Favorites."""
    clean_url = (url or "").strip()
    key = (cid or "").strip() or (channel_id_for_url(clean_url) if clean_url else "")
    if not key:
        return False
    with _lock:
        data = _load_profile_locked()
        entry = (data.get("channels") or {}).get(key)
        if not isinstance(entry, dict):
            return False
        return bool(entry.get("manual_fav")) or float(entry.get("watch_sec") or 0) > 0


def add_favorite_channel(
    url: str = "",
    cid: str = "",
    name: str = "",
    group: str = "",
    logo: str = "",
) -> Dict[str, Any] | None:
    """Pin or add an IPTV channel directly to Favorites (survives across Home/App/Tray)."""
    clean_url_value = sanitize_url(url)
    key = (cid or "").strip() or (channel_id_for_url(clean_url_value) if clean_url_value else "")
    if not key:
        return None
    rec = health_registry.get_record(clean_url_value) if clean_url_value else None
    rec_name = (rec.get("name") or "") if isinstance(rec, dict) else ""
    rec_group = (rec.get("group") or "") if isinstance(rec, dict) else ""
    resolved_name = clean_text(name or rec_name, 120)
    resolved_group = clean_text(group or rec_group, 60, "IPTV")
    clean_logo = _clean_logo(logo)
    now_ts = int(time.time())
    with _lock:
        data = _load_profile_locked()
        channels = data.setdefault("channels", {})
        cur = channels.get(key)
        if not isinstance(cur, dict):
            cur = {
                "cid": key,
                "name": resolved_name,
                "group": resolved_group,
                "logo": clean_logo,
                "url": clean_url_value,
                "watch_sec": 60.0,
                "sessions": 1,
                "last_watched": now_ts,
            }
            channels[key] = cur
        cur["cid"] = key
        if clean_url_value:
            cur["url"] = clean_url_value
        if resolved_name:
            cur["name"] = resolved_name
        if resolved_group:
            cur["group"] = resolved_group
        if clean_logo:
            cur["logo"] = clean_logo
        cur["manual_fav"] = True
        cur["watch_sec"] = max(float(cur.get("watch_sec") or 0.0), 60.0)
        cur["last_watched"] = now_ts
        _trim_channels_locked(channels)
        _save_profile_locked(data)
        return dict(cur)


def remove_favorite_channel(cid: str) -> bool:
    """Remove a channel from IPTV watch favorites profile."""
    key = (cid or "").strip()
    if not key:
        return False
    with _lock:
        data = _load_profile_locked()
        channels = data.get("channels") or {}
        if key in channels:
            del channels[key]
            _save_profile_locked(data)
            return True
    return False


def clear_favorites() -> None:
    """Reset all tracked IPTV watch durations."""
    with _lock:
        _save_profile_locked(_default_profile())


def backfill_favorite_urls(cid_url_map: Dict[str, str]) -> None:
    """Persist real stream URLs for favorites that predate the URL field."""
    if not cid_url_map:
        return
    with _lock:
        data = _load_profile_locked()
        channels = data.get("channels") or {}
        changed = False
        for cid, url in cid_url_map.items():
            entry = channels.get(cid)
            if isinstance(entry, dict) and not (entry.get("url") or "").strip() and url:
                entry["url"] = url
                changed = True
        if changed:
            _save_profile_locked(data)
