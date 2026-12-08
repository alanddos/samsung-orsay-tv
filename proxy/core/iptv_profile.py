"""IPTV Watch Duration Profile for Favorites by Playback Time."""
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from core.channel_health import channel_id_for_url, health_registry
from core.config import CACHE_DIR

MAX_IPTV_PROFILE_CHANNELS = 300
MIN_WATCH_SESSION_SEC = 8.0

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
    return {"channels": {}, "updated_at": 0}


def _load_profile_locked() -> Dict[str, Any]:
    pfile = _profile_file()
    try:
        if pfile.is_file():
            data = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict) and isinstance(data.get("channels"), dict):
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

    resolved_name = (name or rec_name or "").strip()
    resolved_group = (group or rec_group or "").strip()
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
                "logo": (logo or "").strip(),
                "watch_sec": 0.0,
                "sessions": 0,
                "last_watched": now_ts,
            }
            channels[cid] = cur

        cur["cid"] = cid
        if resolved_name:
            cur["name"] = resolved_name
        if resolved_group:
            cur["group"] = resolved_group
        if logo:
            cur["logo"] = logo.strip()

        cur["watch_sec"] = round(float(cur.get("watch_sec") or 0.0) + delta, 1)
        if new_session:
            cur["sessions"] = int(cur.get("sessions") or 0) + 1
        cur["last_watched"] = now_ts
        _trim_channels_locked(channels)
        _save_profile_locked(data)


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
                "name": entry.get("name") or f"Canal {cid[:6]}",
                "group": entry.get("group") or "IPTV",
                "logo": entry.get("logo") or "",
                "watch_sec": wsec,
                "watch_label": fmt_watch_time(wsec),
                "sessions": int(entry.get("sessions") or 0),
                "last_watched": int(entry.get("last_watched") or 0),
            })
        items.sort(key=lambda c: (-c["watch_sec"], -c["last_watched"]))
        return items[:limit]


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
