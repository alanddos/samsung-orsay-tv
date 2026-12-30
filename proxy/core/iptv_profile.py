"""IPTV Watch Duration Profile for Favorites by Playback Time."""
import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.channel_health import channel_id_for_url, health_registry
from core.config import CACHE_DIR
from core.device_scope import DEFAULT_DEVICE_ID, device_file, normalize_device_id
from core.sanitize import clean_http_url, clean_text, clean_url as sanitize_url

MAX_IPTV_PROFILE_CHANNELS = 300
MAX_IPTV_RESUMES = 80
MIN_WATCH_SESSION_SEC = 8.0

_INTERNAL_LOGO_RE = re.compile(r"^/logo\?b64=[A-Za-z0-9+/=%_-]+$")
_EMBEDDED_INTERNAL_LOGO_RE = re.compile(r"^(?:https?://[^/\s]+)+(/logo\?b64=[A-Za-z0-9+/=%_-]+)$", re.IGNORECASE)
_EP_SUFFIX_RE = re.compile(r"\s*(?:[ST]\d{1,2}\s*E\d{1,3}|\d{1,2}\s*x\s*\d{1,3}|\b(?:ep\.?|epis[oó]dio)\s*\d+).*$", re.I)
_EP_NUM_RE = re.compile(r"(?:[ST](\d{1,2})\s*E(\d{1,3})|(\d{1,2})\s*x\s*(\d{1,3})|(?:ep\.?|epis[oó]dio)\s*(\d{1,3}))", re.I)
_EP_YEAR_RE = re.compile(r"\s*\(\s*\d{4}\s*\)")
_EP_SEP_RE = re.compile(r"[\s\-–—:|•]+$")


def _norm_basic(val: str) -> str:
    txt = unicodedata.normalize("NFKD", str(val or ""))
    return "".join(c for c in txt if not unicodedata.combining(c)).lower().strip()


def _series_show_norm(title: str) -> str:
    """Return normalized show name when title is an episode, else ''."""
    raw = str(title or "").strip()
    if not raw:
        return ""
    stripped = _EP_SUFFIX_RE.sub("", raw).strip()
    stripped = _EP_YEAR_RE.sub("", stripped)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    stripped = _EP_SEP_RE.sub("", stripped).strip()
    norm_s = _norm_basic(stripped)
    norm_raw = _norm_basic(_EP_SEP_RE.sub("", raw).strip())
    if not norm_s or norm_s == norm_raw:
        return ""
    return norm_s


def _episode_order_tuple(title: str) -> Tuple[int, int]:
    m = _EP_NUM_RE.search(title or "")
    if not m:
        return (0, 0)
    if m.group(1) and m.group(2):
        return (int(m.group(1)), int(m.group(2)))
    if m.group(3) and m.group(4):
        return (int(m.group(3)), int(m.group(4)))
    if m.group(5):
        return (1, int(m.group(5)))
    return (0, 0)


def _clean_logo(raw: object) -> str:
    """Keep our own validated logo proxy path or a public http(s) image URL."""
    txt = str(raw or "").strip()
    if txt and _INTERNAL_LOGO_RE.match(txt):
        return txt
    m = _EMBEDDED_INTERNAL_LOGO_RE.match(txt) if txt else None
    if m:
        return m.group(1)
    return clean_http_url(txt, 1200)

_lock = threading.RLock()


def _profile_file(device_id: str = DEFAULT_DEVICE_ID) -> Path:
    return device_file(normalize_device_id(device_id, DEFAULT_DEVICE_ID), "iptv_profile.json")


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
    return {"channels": {}, "cat_scores": {}, "resumes": {}, "hidden": {}, "updated_at": 0}


def _load_profile_locked(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Any]:
    pfile = _profile_file(device_id)
    try:
        if pfile.is_file():
            data = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict) and isinstance(data.get("channels"), dict):
                if not isinstance(data.get("cat_scores"), dict):
                    data["cat_scores"] = {}
                if not isinstance(data.get("resumes"), dict):
                    data["resumes"] = {}
                if not isinstance(data.get("hidden"), dict):
                    data["hidden"] = {}
                for ch in data.get("channels", {}).values():
                    if isinstance(ch, dict) and ch.get("logo"):
                        fixed_logo = _clean_logo(ch.get("logo"))
                        if fixed_logo:
                            ch["logo"] = fixed_logo
                        else:
                            ch.pop("logo", None)
                return data
    except Exception:
        pass
    return _default_profile()


def _save_profile_locked(data: Dict[str, Any], device_id: str = DEFAULT_DEVICE_ID) -> None:
    pfile = _profile_file(device_id)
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
    device_id: str = DEFAULT_DEVICE_ID,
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
        data = _load_profile_locked(device_id)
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
        _save_profile_locked(data, device_id)


def record_category_access(category_name: str, weight: float = 1.0, device_id: str = DEFAULT_DEVICE_ID) -> None:
    """Increment usage affinity when user browses or selects an IPTV category."""
    clean = (category_name or "").strip().lower()
    if not clean or clean in ("todas", "favoritos", "geral"):
        return
    with _lock:
        data = _load_profile_locked(device_id)
        cscores = data.setdefault("cat_scores", {})
        cscores[clean] = round(float(cscores.get(clean) or 0.0) + float(weight), 2)
        if len(cscores) > 80:
            top = dict(sorted(cscores.items(), key=lambda kv: float(kv[1] or 0), reverse=True)[:80])
            data["cat_scores"] = top
        _save_profile_locked(data, device_id)


def get_category_scores(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, float]:
    """Return {lower_category_name: score} for ordering IPTV category pills."""
    with _lock:
        data = _load_profile_locked(device_id)
        raw = data.get("cat_scores") or {}
        return {str(k).lower(): float(v or 0.0) for k, v in raw.items()}


def update_channel_meta(url: str, name: str = "", group: str = "", logo: str = "", device_id: str = DEFAULT_DEVICE_ID) -> None:
    """Enrich stored metadata for an already-tracked channel ID without changing watch time."""
    clean_url = (url or "").strip()
    if not clean_url:
        return
    cid = channel_id_for_url(clean_url)
    with _lock:
        data = _load_profile_locked(device_id)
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
        clean_logo = _clean_logo(logo)
        if clean_logo and cur.get("logo") != clean_logo:
            cur["logo"] = clean_logo
            changed = True
        if changed:
            _save_profile_locked(data, device_id)


def _trim_resumes_locked(resumes: Dict[str, Any]) -> None:
    if len(resumes) <= MAX_IPTV_RESUMES:
        return
    ordered = sorted(
        resumes.items(),
        key=lambda kv: int((kv[1] or {}).get("u") or 0) if isinstance(kv[1], dict) else 0,
        reverse=True,
    )
    trimmed = dict(ordered[:MAX_IPTV_RESUMES])
    resumes.clear()
    resumes.update(trimmed)


def get_resumes(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Dict[str, Any]]:
    """Return VOD resume positions saved on the server for this device/account."""
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.get("resumes") or {}
        out: Dict[str, Dict[str, Any]] = {}
        for k, v in resumes.items():
            if isinstance(v, dict) and float(v.get("p") or 0) > 3:
                out[str(k)] = dict(v)
        return out


def save_resume(
    keys: List[str],
    pos: float,
    duration: float = 0.0,
    title: str = "",
    device_id: str = DEFAULT_DEVICE_ID,
) -> Dict[str, Any]:
    """Persist VOD resume seconds under one or more canonical/fallback keys."""
    try:
        pos_sec = int(round(float(pos)))
    except (TypeError, ValueError):
        pos_sec = 0
    if pos_sec <= 3:
        return {}
    clean_keys = [str(k).strip()[:240] for k in (keys or []) if str(k).strip()]
    if not clean_keys:
        return {}
    now_ms = int(time.time() * 1000)
    entry: Dict[str, Any] = {"p": pos_sec, "u": now_ms}
    try:
        dur_val = round(float(duration or 0.0), 1)
        if dur_val > 0:
            entry["d"] = dur_val
    except (TypeError, ValueError):
        pass
    clean_title = clean_text(title, 120)
    if clean_title:
        entry["t"] = clean_title
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.setdefault("resumes", {})
        for k in clean_keys[:6]:
            resumes[k] = dict(entry)
        _trim_resumes_locked(resumes)
        _save_profile_locked(data, device_id)
    return entry


def delete_resume(keys: List[str], device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Remove VOD resume entries (e.g. when playback completes naturally)."""
    clean_keys = [str(k).strip()[:240] for k in (keys or []) if str(k).strip()]
    if not clean_keys:
        return False
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.get("resumes") or {}
        removed = False
        for k in clean_keys:
            if k in resumes:
                del resumes[k]
                removed = True
        if removed:
            _save_profile_locked(data, device_id)
        return removed


def hide_channel(cid: str, name: str = "", device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Hide a channel locally for this device/account without marking it bad globally."""
    key = (cid or "").strip()
    if not key:
        return False
    with _lock:
        data = _load_profile_locked(device_id)
        hidden = data.setdefault("hidden", {})
        hidden[key] = {"name": clean_text(name, 120), "at": int(time.time())}
        _save_profile_locked(data, device_id)
        return True


def get_hidden_cids(device_id: str = DEFAULT_DEVICE_ID) -> set:
    with _lock:
        data = _load_profile_locked(device_id)
        hidden = data.get("hidden") or {}
        return {str(k) for k in hidden.keys() if str(k)}


def get_watch_map(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Dict[str, Any]]:
    """Return {cid: {watch_sec, watch_label, sessions, last_watched}} for fast channel enrichment."""
    with _lock:
        data = _load_profile_locked(device_id)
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


def get_favorites_summary(limit: int = 30, device_id: str = DEFAULT_DEVICE_ID) -> List[Dict[str, Any]]:
    """Return favorite IPTV items sorted by watch duration, keeping only the latest episode per series."""
    with _lock:
        data = _load_profile_locked(device_id)
        latest_resume_by_show: Dict[str, Tuple[int, str]] = {}
        for _, rval in (data.get("resumes") or {}).items():
            if not isinstance(rval, dict):
                continue
            rt = clean_text(rval.get("t"), 120)
            if not rt:
                continue
            sn = _series_show_norm(rt)
            if not sn:
                continue
            r_sec = int((int(rval.get("u") or 0)) // 1000)
            prev_r = latest_resume_by_show.get(sn)
            if not prev_r or (r_sec, _episode_order_tuple(rt)) > (prev_r[0], _episode_order_tuple(prev_r[1])):
                latest_resume_by_show[sn] = (r_sec, rt)

        raw_items: List[Dict[str, Any]] = []
        for cid, entry in (data.get("channels") or {}).items():
            if not isinstance(entry, dict):
                continue
            wsec = int(round(float(entry.get("watch_sec") or 0)))
            if wsec <= 0:
                continue
            raw_items.append({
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

        series_buckets: Dict[str, List[Dict[str, Any]]] = {}
        items: List[Dict[str, Any]] = []
        for it in raw_items:
            sn = _series_show_norm(it["name"])
            if sn:
                series_buckets.setdefault(sn, []).append(it)
            else:
                it["_sort_sec"] = it["watch_sec"]
                items.append(it)

        for sn, eps in series_buckets.items():
            total_w = sum(e["watch_sec"] for e in eps)
            eps.sort(
                key=lambda e: (e["last_watched"], _episode_order_tuple(e["name"]), e["watch_sec"]),
                reverse=True,
            )
            rep = dict(eps[0])
            rep["watch_sec"] = total_w
            rep["watch_label"] = fmt_watch_time(total_w)
            rep["_sort_sec"] = total_w
            rinfo = latest_resume_by_show.get(sn)
            if rinfo and (
                rinfo[0] >= rep["last_watched"]
                or _episode_order_tuple(rinfo[1]) > _episode_order_tuple(rep["name"])
            ):
                if _norm_basic(rinfo[1]) != _norm_basic(rep["name"]):
                    rep["resume_title"] = rinfo[1]
                    rep["last_watched"] = max(rep["last_watched"], rinfo[0])
            items.append(rep)

        items.sort(key=lambda c: (-c["_sort_sec"], -c["last_watched"]))
        for it in items:
            it.pop("_sort_sec", None)
        return items[:limit]


def is_favorite_channel(cid: str = "", url: str = "", device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Return True if a channel is currently marked or tracked in Favorites."""
    clean_url = (url or "").strip()
    key = (cid or "").strip() or (channel_id_for_url(clean_url) if clean_url else "")
    if not key:
        return False
    with _lock:
        data = _load_profile_locked(device_id)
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
    device_id: str = DEFAULT_DEVICE_ID,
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
        data = _load_profile_locked(device_id)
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
        _save_profile_locked(data, device_id)
        return dict(cur)


def remove_favorite_channel(cid: str, device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Remove a channel from IPTV watch favorites profile."""
    key = (cid or "").strip()
    if not key:
        return False
    with _lock:
        data = _load_profile_locked(device_id)
        channels = data.get("channels") or {}
        if key in channels:
            del channels[key]
            _save_profile_locked(data, device_id)
            return True
    return False


def clear_favorites(device_id: str = DEFAULT_DEVICE_ID) -> None:
    """Reset all tracked IPTV watch durations."""
    with _lock:
        _save_profile_locked(_default_profile(), device_id)


def backfill_favorite_urls(cid_url_map: Dict[str, str], device_id: str = DEFAULT_DEVICE_ID) -> None:
    """Persist real stream URLs for favorites that predate the URL field."""
    if not cid_url_map:
        return
    with _lock:
        data = _load_profile_locked(device_id)
        channels = data.get("channels") or {}
        changed = False
        for cid, url in cid_url_map.items():
            entry = channels.get(cid)
            if isinstance(entry, dict) and not (entry.get("url") or "").strip() and url:
                entry["url"] = url
                changed = True
        if changed:
            _save_profile_locked(data, device_id)


def _trim_resumes_locked(resumes: Dict[str, Any]) -> None:
    if len(resumes) <= MAX_IPTV_RESUMES:
        return
    ordered = sorted(
        resumes.items(),
        key=lambda kv: int((kv[1] or {}).get("u") or 0) if isinstance(kv[1], dict) else 0,
        reverse=True,
    )
    trimmed = dict(ordered[:MAX_IPTV_RESUMES])
    resumes.clear()
    resumes.update(trimmed)


def get_resumes(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Dict[str, Any]]:
    """Return VOD resume positions saved on the server for this device/account."""
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.get("resumes") or {}
        out: Dict[str, Dict[str, Any]] = {}
        for k, v in resumes.items():
            if isinstance(v, dict) and float(v.get("p") or 0) > 3:
                out[str(k)] = dict(v)
        return out


def save_resume(
    keys: List[str],
    pos: float,
    duration: float = 0.0,
    title: str = "",
    device_id: str = DEFAULT_DEVICE_ID,
) -> Dict[str, Any]:
    """Persist VOD resume seconds under one or more canonical/fallback keys."""
    try:
        pos_sec = int(round(float(pos)))
    except (TypeError, ValueError):
        pos_sec = 0
    if pos_sec <= 3:
        return {}
    clean_keys = [str(k).strip()[:240] for k in (keys or []) if str(k).strip()]
    if not clean_keys:
        return {}
    now_ms = int(time.time() * 1000)
    entry: Dict[str, Any] = {"p": pos_sec, "u": now_ms}
    try:
        dur_val = round(float(duration or 0.0), 1)
        if dur_val > 0:
            entry["d"] = dur_val
    except (TypeError, ValueError):
        pass
    clean_title = clean_text(title, 120)
    if clean_title:
        entry["t"] = clean_title
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.setdefault("resumes", {})
        for k in clean_keys[:6]:
            resumes[k] = dict(entry)
        _trim_resumes_locked(resumes)
        _save_profile_locked(data, device_id)
    return entry


def delete_resume(keys: List[str], device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Remove VOD resume entries (e.g. when playback completes naturally)."""
    clean_keys = [str(k).strip()[:240] for k in (keys or []) if str(k).strip()]
    if not clean_keys:
        return False
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.get("resumes") or {}
        removed = False
        for k in clean_keys:
            if k in resumes:
                del resumes[k]
                removed = True
        if removed:
            _save_profile_locked(data, device_id)
        return removed


def clear_resumes(device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Remove all VOD resume entries for a single device/account profile."""
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.get("resumes") or {}
        if not resumes:
            return False
        data["resumes"] = {}
        _save_profile_locked(data, device_id)
        return True


def hide_channel(cid: str, name: str = "", device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Hide a channel locally for this device/account without marking it bad globally."""
    key = (cid or "").strip()
    if not key:
        return False
    with _lock:
        data = _load_profile_locked(device_id)
        hidden = data.setdefault("hidden", {})
        hidden[key] = {"name": clean_text(name, 120), "at": int(time.time())}
        _save_profile_locked(data, device_id)
        return True


def get_hidden_cids(device_id: str = DEFAULT_DEVICE_ID) -> set:
    with _lock:
        data = _load_profile_locked(device_id)
        hidden = data.get("hidden") or {}
        return {str(k) for k in hidden.keys() if str(k)}


def _resume_display_title(raw_key: str, val: Dict[str, Any]) -> str:
    title = clean_text(val.get("t"), 120)
    if title:
        return title
    if raw_key.startswith("vod:"):
        return clean_text(raw_key[4:], 120)
    if raw_key.startswith("ep:"):
        return clean_text(raw_key[3:], 120)
    return clean_text(raw_key, 120) or "Vídeo"


def get_account_overview(device_id: str = DEFAULT_DEVICE_ID, fav_limit: int = 8, resume_limit: int = 8) -> Dict[str, Any]:
    """Summarize watch time, favorites, and resume progress for an account/device scope."""
    with _lock:
        data = _load_profile_locked(device_id)
        channels = data.get("channels") or {}
        total_watch_sec = 0
        raw_favs_count = 0
        for entry in channels.values():
            if not isinstance(entry, dict):
                continue
            wsec = int(round(float(entry.get("watch_sec") or 0)))
            if wsec > 0 or entry.get("manual_fav"):
                raw_favs_count += 1
            total_watch_sec += max(0, wsec)

        favorites = get_favorites_summary(limit=fav_limit, device_id=device_id)
        favs_compact = [
            {
                "cid": f.get("cid") or "",
                "name": f.get("resume_title") or f.get("name") or "",
                "group": f.get("group") or "IPTV",
                "watch_sec": int(f.get("watch_sec") or 0),
                "watch_label": f.get("watch_label") or "",
                "last_watched": int(f.get("last_watched") or 0),
            }
            for f in favorites
        ]

        resumes_raw = data.get("resumes") or {}
        dedup_resumes: Dict[str, Dict[str, Any]] = {}
        for rkey, rval in resumes_raw.items():
            if not isinstance(rval, dict):
                continue
            try:
                pos = int(round(float(rval.get("p") or 0)))
            except (TypeError, ValueError):
                pos = 0
            if pos <= 3:
                continue
            try:
                dur = round(float(rval.get("d") or 0.0), 1)
            except (TypeError, ValueError):
                dur = 0.0
            updated_ms = int(rval.get("u") or 0)
            title = _resume_display_title(str(rkey), rval)
            group_key = _norm_basic(title) or str(rkey)
            cur = {
                "key": str(rkey),
                "title": title,
                "pos_sec": pos,
                "pos_label": fmt_watch_time(pos) or f"{pos}s",
                "dur_sec": int(round(dur)) if dur > 0 else 0,
                "dur_label": fmt_watch_time(dur) if dur > 0 else "",
                "pct": min(100, int(round((pos / dur) * 100))) if dur > 1 else 0,
                "updated_at": updated_ms // 1000 if updated_ms > 10_000_000_000 else updated_ms,
            }
            prev = dedup_resumes.get(group_key)
            if not prev or (cur["updated_at"], len(cur["key"])) > (prev["updated_at"], len(prev["key"])):
                dedup_resumes[group_key] = cur

        resume_list = sorted(dedup_resumes.values(), key=lambda r: r["updated_at"], reverse=True)[:resume_limit]
        hidden_count = len([k for k in (data.get("hidden") or {}).keys() if str(k)])
        return {
            "scope_id": normalize_device_id(device_id, DEFAULT_DEVICE_ID),
            "total_watch_sec": total_watch_sec,
            "total_watch_label": fmt_watch_time(total_watch_sec) or "0m",
            "favorites_count": len(favorites) or raw_favs_count,
            "favorites": favs_compact,
            "resumes_count": len(dedup_resumes),
            "resumes": resume_list,
            "hidden_count": hidden_count,
            "updated_at": int(data.get("updated_at") or 0),
        }


def merge_profile_from(src_scope: str, dst_scope: str) -> Dict[str, int]:
    """Merge channels, category scores, resumes, and hidden list from src_scope into dst_scope."""
    src_id = normalize_device_id(src_scope, DEFAULT_DEVICE_ID)
    dst_id = normalize_device_id(dst_scope, DEFAULT_DEVICE_ID)
    if src_id == dst_id:
        return {"channels": 0, "resumes": 0, "hidden": 0}
    with _lock:
        src = _load_profile_locked(src_id)
        dst = _load_profile_locked(dst_id)
        merged_ch = 0
        merged_res = 0
        merged_hid = 0

        dst_ch = dst.setdefault("channels", {})
        for cid, entry in (src.get("channels") or {}).items():
            if not isinstance(entry, dict):
                continue
            cur = dst_ch.get(cid)
            if not isinstance(cur, dict):
                dst_ch[cid] = dict(entry)
                merged_ch += 1
            else:
                cur["watch_sec"] = round(max(float(cur.get("watch_sec") or 0), float(entry.get("watch_sec") or 0)), 1)
                cur["sessions"] = max(int(cur.get("sessions") or 0), int(entry.get("sessions") or 0))
                cur["last_watched"] = max(int(cur.get("last_watched") or 0), int(entry.get("last_watched") or 0))
                if entry.get("manual_fav"):
                    cur["manual_fav"] = True
                for fld in ("name", "group", "logo", "url"):
                    if not cur.get(fld) and entry.get(fld):
                        cur[fld] = entry[fld]
                merged_ch += 1

        dst_cat = dst.setdefault("cat_scores", {})
        for ckey, score in (src.get("cat_scores") or {}).items():
            dst_cat[ckey] = round(max(float(dst_cat.get(ckey) or 0), float(score or 0)), 2)

        dst_res = dst.setdefault("resumes", {})
        for rkey, rval in (src.get("resumes") or {}).items():
            if not isinstance(rval, dict):
                continue
            cur_r = dst_res.get(rkey)
            if not isinstance(cur_r, dict) or int(rval.get("u") or 0) > int(cur_r.get("u") or 0):
                dst_res[rkey] = dict(rval)
                merged_res += 1

        dst_hid = dst.setdefault("hidden", {})
        for hcid, hval in (src.get("hidden") or {}).items():
            if hcid not in dst_hid:
                dst_hid[hcid] = dict(hval) if isinstance(hval, dict) else hval
                merged_hid += 1

        _trim_channels_locked(dst_ch)
        _trim_resumes_locked(dst_res)
        _save_profile_locked(dst, dst_id)
        return {"channels": merged_ch, "resumes": merged_res, "hidden": merged_hid}
