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
MAX_CONTINUE_WATCHING = 30
MIN_WATCH_SESSION_SEC = 8.0

_INTERNAL_LOGO_RE = re.compile(r"^/logo\?b64=[A-Za-z0-9+/=%_-]+$")
_EMBEDDED_INTERNAL_LOGO_RE = re.compile(r"^(?:https?://[^/\s]+)+(/logo\?b64=[A-Za-z0-9+/=%_-]+)$", re.IGNORECASE)
_EP_SUFFIX_RE = re.compile(r"\s*(?:[ST]\d{1,2}\s*E\d{1,3}|\d{1,2}\s*x\s*\d{1,3}|\b(?:ep\.?|epis[oó]dio)\s*\d+).*$", re.I)
_EP_NUM_RE = re.compile(r"(?:[ST](\d{1,2})\s*E(\d{1,3})|(\d{1,2})\s*x\s*(\d{1,3})|(?:ep\.?|epis[oó]dio)\s*(\d{1,3}))", re.I)
_EP_YEAR_RE = re.compile(r"\s*\(\s*\d{4}\s*\)")
_EP_SEP_RE = re.compile(r"[\s\-–—:|•]+$")
_VOD_EXT_RE = re.compile(r"\.(mp4|mkv|avi|mov|m4v|webm)(?:\?|$)", re.I)
_RADIO_GROUP_RE = re.compile(r"\b(?:r[aá]dios?|web\s*r[aá]dio|podcast)\b", re.I)
_LIVE_GROUP_RE = re.compile(
    r"\b(?:canais|canal|tv\s*aberta|ao\s*vivo|live|esportes?|not[ií]cias?|telecine|hbo|premiere|combate|24\s*h)\b",
    re.I,
)
_VOD_GROUP_RE = re.compile(
    r"\b(?:filmes?|cinema|vod|on[\s\-]*demand|s[eé]ries?|animes?|doramas?|novelas?|crunch[yo]roll|netflix|disney|hbo\s*max|prime\s*video|paramount|apple\s*tv|star\+)\b",
    re.I,
)


def _norm_basic(val: str) -> str:
    txt = unicodedata.normalize("NFKD", str(val or ""))
    return "".join(c for c in txt if not unicodedata.combining(c)).lower().strip()


def _norm_show_key(val: str) -> str:
    txt = _norm_basic(val)
    txt = re.sub(r"[^\w\s]+", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _extract_show_title(title: str) -> str:
    """Return human-readable series/anime show title when *title* has an episode marker."""
    raw = clean_text(title, 120)
    if not raw:
        return ""
    raw = re.sub(r"^[+\-•]+\s+", "", raw).strip()
    if not raw:
        return ""
    ep_stripped = _EP_SUFFIX_RE.sub("", raw).strip()
    norm_raw = _norm_basic(_EP_SEP_RE.sub("", raw).strip())
    if _norm_basic(_EP_SEP_RE.sub("", ep_stripped).strip()) == norm_raw:
        return ""
    stripped = _EP_YEAR_RE.sub("", ep_stripped)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    stripped = _EP_SEP_RE.sub("", stripped).strip()
    norm_s = _norm_basic(stripped)
    if not norm_s or norm_s == norm_raw:
        return ""
    return stripped


def _series_show_norm(title: str) -> str:
    """Return normalized show name when title is an episode, else ''."""
    show = _extract_show_title(title)
    return _norm_show_key(show) if show else ""


def _series_ep_canon_key(title: str) -> str:
    """Return punctuation-agnostic (show, season, ep) key for episode dedup/resume."""
    show_norm = _series_show_norm(title)
    if not show_norm:
        return ""
    ep_ord = _episode_order_tuple(title)
    if ep_ord == (0, 0):
        return ""
    return f"{show_norm}|s{ep_ord[0]}e{ep_ord[1]}"


def _classify_vod_entry(
    name: str,
    group: str = "",
    url: str = "",
    media_type: str = "",
    force_vod: bool = False,
) -> Tuple[str, str, str]:
    """Return (media_type, cw_key, show_title) for VOD/series items, or ('', '', '') for live/radio."""
    clean_name = clean_text(name, 120)
    clean_group = clean_text(group, 60)
    low_url = (url or "").strip().lower().split("?", 1)[0]
    mt = (media_type or "").strip().lower()
    if mt in ("live", "radio") or _RADIO_GROUP_RE.search(clean_group):
        return ("", "", "")

    is_direct_vod = bool(_VOD_EXT_RE.search(low_url) or "/series/" in low_url or "/movie/" in low_url)
    show_title = _extract_show_title(clean_name)
    if mt not in ("series", "movie") and not is_direct_vod and not force_vod:
        if _LIVE_GROUP_RE.search(clean_group):
            return ("", "", "")
        if not show_title and not _VOD_GROUP_RE.search(clean_group):
            return ("", "", "")

    if mt == "series" or "/series/" in low_url or show_title:
        resolved_show = show_title or re.sub(r"^[+\-•]+\s+", "", clean_name).strip()
        norm_show = _norm_show_key(resolved_show)
        if not norm_show:
            return ("", "", "")
        return ("series", f"series:{norm_show}", resolved_show)

    cid = channel_id_for_url(url.strip()) if (url or "").strip() else ""
    fallback_norm = _norm_basic(clean_name)
    if not cid and not fallback_norm:
        return ("", "", "")
    return ("movie", f"movie:{cid or fallback_norm}", clean_name)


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
    return {
        "channels": {},
        "cat_scores": {},
        "resumes": {},
        "continue_watching": {},
        "cw_dismissed": {},
        "hidden": {},
        "updated_at": 0,
    }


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
                if not isinstance(data.get("continue_watching"), dict):
                    data["continue_watching"] = {}
                if not isinstance(data.get("cw_dismissed"), dict):
                    data["cw_dismissed"] = {}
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


def _trim_continue_locked(cw: Dict[str, Any]) -> None:
    if len(cw) <= MAX_CONTINUE_WATCHING:
        return
    ordered = sorted(
        cw.items(),
        key=lambda kv: (
            int((kv[1] or {}).get("updated_at") or 0) if isinstance(kv[1], dict) else 0,
            float((kv[1] or {}).get("watch_sec") or 0) if isinstance(kv[1], dict) else 0.0,
        ),
        reverse=True,
    )
    trimmed = dict(ordered[:MAX_CONTINUE_WATCHING])
    cw.clear()
    cw.update(trimmed)


def _upsert_continue_locked(
    data: Dict[str, Any],
    *,
    name: str,
    group: str = "",
    url: str = "",
    cid: str = "",
    logo: str = "",
    pos: float = 0.0,
    duration: float = 0.0,
    watch_delta: float = 0.0,
    finished: Optional[bool] = None,
    media_type: str = "",
    force_vod: bool = False,
    explicit_event: bool = False,
    updated_at: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Create or update a show/movie entry in ``continue_watching`` (never Live TV)."""
    clean_url = sanitize_url(url)
    clean_name = clean_text(name, 120)
    clean_group = clean_text(group, 60)
    resolved_cid = (cid or "").strip() or (channel_id_for_url(clean_url) if clean_url else "")
    mt, cw_key, show_title = _classify_vod_entry(
        clean_name, clean_group, clean_url, media_type=media_type, force_vod=force_vod
    )
    if not cw_key:
        return None

    cw = data.setdefault("continue_watching", {})
    dismissed = data.get("cw_dismissed")
    if isinstance(dismissed, dict):
        dismissed.pop(cw_key, None)
    now_ts = int(updated_at or time.time())
    cur = cw.get(cw_key)
    cur_dict: Dict[str, Any] = dict(cur) if isinstance(cur, dict) else {}
    # Migrate any legacy punctuation-split series key (e.g. "series:- show: sub") into cw_key.
    if mt == "series":
        for old_k in list(cw.keys()):
            if old_k == cw_key or not str(old_k).startswith("series:"):
                continue
            old_v = cw.get(old_k)
            if not isinstance(old_v, dict):
                continue
            old_norm = _norm_show_key(
                old_v.get("show_title") or _extract_show_title(old_v.get("ep_title") or "") or str(old_k)[7:]
            )
            if f"series:{old_norm}" != cw_key:
                continue
            cw.pop(old_k, None)
            if isinstance(dismissed, dict):
                dismissed.pop(old_k, None)
            if not cur_dict or int(old_v.get("updated_at") or 0) > int(cur_dict.get("updated_at") or 0):
                prev_ws = float(cur_dict.get("watch_sec") or 0.0) if cur_dict else 0.0
                cur_dict = dict(old_v)
                cur_dict["watch_sec"] = round(max(float(cur_dict.get("watch_sec") or 0.0), prev_ws), 1)
            else:
                cur_dict["watch_sec"] = round(
                    max(float(cur_dict.get("watch_sec") or 0.0), float(old_v.get("watch_sec") or 0.0)), 1
                )

    ep_ord = _episode_order_tuple(clean_name) if mt == "series" else (0, 0)
    cur_ep_name = clean_text(cur_dict.get("ep_title"), 120)
    cur_ord = _episode_order_tuple(cur_ep_name) if (mt == "series" and cur_ep_name) else (0, 0)
    same_ep = bool(
        cur_ep_name and (
            _norm_basic(cur_ep_name) == _norm_basic(clean_name)
            or (mt == "series" and ep_ord != (0, 0) and ep_ord == cur_ord)
        )
    )

    should_update_ep = (
        not cur_dict
        or same_ep
        or explicit_event
        or ep_ord >= cur_ord
        or now_ts >= int(cur_dict.get("updated_at") or 0)
    )

    out: Dict[str, Any] = {
        "key": cw_key,
        "media_type": mt,
        "show_title": show_title or cur_dict.get("show_title") or clean_name,
        "ep_title": cur_ep_name or clean_name,
        "ep_season": int(cur_dict.get("ep_season") or 0),
        "ep_num": int(cur_dict.get("ep_num") or 0),
        "cid": cur_dict.get("cid") or resolved_cid,
        "url": cur_dict.get("url") or clean_url,
        "group": clean_group or cur_dict.get("group") or "",
        "logo": _clean_logo(logo) or _clean_logo(cur_dict.get("logo")),
        "pos": int(cur_dict.get("pos") or 0),
        "duration": round(float(cur_dict.get("duration") or 0.0), 1),
        "finished": bool(cur_dict.get("finished")),
        "watch_sec": round(float(cur_dict.get("watch_sec") or 0.0) + max(0.0, float(watch_delta or 0.0)), 1),
        "updated_at": max(now_ts, int(cur_dict.get("updated_at") or 0)),
    }

    if should_update_ep:
        if clean_name:
            out["ep_title"] = clean_name
        if ep_ord != (0, 0):
            out["ep_season"] = ep_ord[0]
            out["ep_num"] = ep_ord[1]
        if resolved_cid:
            out["cid"] = resolved_cid
        if clean_url:
            out["url"] = clean_url
        if clean_group:
            out["group"] = clean_group
        try:
            dur_v = round(float(duration or 0.0), 1)
            if dur_v > 0:
                out["duration"] = dur_v
        except (TypeError, ValueError):
            pass
        if finished is True:
            out["finished"] = True
            out["pos"] = 0
        elif finished is False:
            out["finished"] = False
            try:
                pos_v = int(round(float(pos or 0)))
            except (TypeError, ValueError):
                pos_v = 0
            if pos_v > 3:
                out["pos"] = pos_v
            elif not same_ep:
                out["pos"] = 0
        elif not same_ep:
            out["finished"] = False
            out["pos"] = 0

    cw[cw_key] = out
    _trim_continue_locked(cw)
    return out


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
        _upsert_continue_locked(
            data,
            name=resolved_name or str(cur.get("name") or ""),
            group=resolved_group or str(cur.get("group") or ""),
            url=clean_url,
            cid=cid,
            logo=clean_logo or str(cur.get("logo") or ""),
            watch_delta=delta,
            updated_at=now_ts,
        )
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


def get_completed(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Dict[str, Any]]:
    """Return completed VOD/episode keys and duration hints for this device/account."""
    with _lock:
        data = _load_profile_locked(device_id)
        comp = data.get("completed") or {}
        out: Dict[str, Dict[str, Any]] = {}
        for k, v in comp.items():
            if isinstance(v, dict):
                out[str(k)] = dict(v)
        return out


def get_watched_progress(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Dict[str, Any]]:
    """Return lightweight watched-duration hints derived from watched channels/episodes."""
    with _lock:
        data = _load_profile_locked(device_id)
        out: Dict[str, Dict[str, Any]] = {}
        for cid, ch in (data.get("channels") or {}).items():
            if not isinstance(ch, dict):
                continue
            wsec = float(ch.get("watch_sec") or 0.0)
            if wsec < 45.0:
                continue
            cname = clean_text(ch.get("name"), 120)
            cgroup = clean_text(ch.get("group"), 60)
            curl = sanitize_url(ch.get("url"))
            mt, _, _ = _classify_vod_entry(cname, cgroup, curl)
            if mt not in ("series", "movie"):
                continue
            rec = {
                "w": round(wsec, 1),
                "u": int(ch.get("last_watched") or 0),
                "t": cname,
            }
            if cid:
                out[f"id:{cid}"] = dict(rec)
            epk = _series_ep_canon_key(cname) if mt == "series" else ""
            if epk:
                key_ep = f"ep:{epk}"
                prev = out.get(key_ep)
                if not prev or rec["w"] > prev["w"]:
                    out[key_ep] = dict(rec)
        return out


def _record_completed_locked(
    data: Dict[str, Any],
    keys: List[str],
    duration: float = 0.0,
) -> None:
    comp = data.setdefault("completed", {})
    now_ms = int(time.time() * 1000)
    try:
        dur_val = round(float(duration or 0.0), 1)
    except (TypeError, ValueError):
        dur_val = 0.0
    entry: Dict[str, Any] = {"u": now_ms, "f": 1}
    if dur_val > 0:
        entry["d"] = dur_val
    for raw_k in (keys or [])[:8]:
        k = str(raw_k).strip()[:240]
        if k:
            comp[k] = dict(entry)
    if len(comp) > 400:
        ordered = sorted(comp.items(), key=lambda kv: int((kv[1] or {}).get("u") or 0), reverse=True)
        trimmed = dict(ordered[:400])
        comp.clear()
        comp.update(trimmed)


def _clear_completed_locked(data: Dict[str, Any], keys: List[str]) -> None:
    comp = data.get("completed")
    if not isinstance(comp, dict) or not comp:
        return
    for raw_k in (keys or []):
        k = str(raw_k).strip()[:240]
        if k in comp:
            comp.pop(k, None)


def save_resume(
    keys: List[str],
    pos: float,
    duration: float = 0.0,
    title: str = "",
    device_id: str = DEFAULT_DEVICE_ID,
    cid: str = "",
    url: str = "",
    group: str = "",
    logo: str = "",
    media_type: str = "",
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
    dur_val = 0.0
    try:
        dur_val = round(float(duration or 0.0), 1)
        if dur_val > 0:
            entry["d"] = dur_val
    except (TypeError, ValueError):
        dur_val = 0.0
    clean_title = clean_text(title, 120)
    if clean_title:
        entry["t"] = clean_title
    inferred_cid = (cid or "").strip()
    if not inferred_cid:
        for k in clean_keys:
            if k.startswith("id:") and len(k) > 3:
                inferred_cid = k[3:]
                break
    has_vod_key = any(k.startswith("vod:") for k in clean_keys)
    with _lock:
        data = _load_profile_locked(device_id)
        resumes = data.setdefault("resumes", {})
        for k in clean_keys[:6]:
            resumes[k] = dict(entry)
        if dur_val > 0 and pos_sec < dur_val * 0.85:
            _clear_completed_locked(data, clean_keys)
        _trim_resumes_locked(resumes)
        if clean_title or url:
            _upsert_continue_locked(
                data,
                name=clean_title or _resume_display_title(clean_keys[0], entry),
                group=group,
                url=url,
                cid=inferred_cid,
                logo=logo,
                pos=pos_sec,
                duration=dur_val,
                finished=False,
                media_type=media_type,
                force_vod=bool(media_type in ("series", "movie") or has_vod_key),
                explicit_event=True,
                updated_at=now_ms // 1000,
            )
        _save_profile_locked(data, device_id)
    return entry


def _delete_matching_resumes_locked(
    data: Dict[str, Any],
    *,
    cid: str = "",
    ep_norm: str = "",
    show_norm: str = "",
    ep_canon: str = "",
) -> bool:
    """Remove second-level resume entries matching *cid*, episode title, canonical episode, or show title."""
    resumes = data.get("resumes") or {}
    removed = False
    for rk in list(resumes.keys()):
        rv = resumes.get(rk)
        rt = _resume_display_title(str(rk), rv) if isinstance(rv, dict) else ""
        rtn = _norm_basic(rt) if rt else ""
        match_cid = bool(cid and (rk == f"id:{cid}"))
        match_ep = bool(ep_norm and rtn == ep_norm)
        match_canon = bool(ep_canon and (rk == f"ep:{ep_canon}" or _series_ep_canon_key(rt) == ep_canon))
        match_show = bool(show_norm and (_series_show_norm(rt) == show_norm or rtn == show_norm))
        if match_cid or match_ep or match_canon or match_show:
            del resumes[rk]
            removed = True
    return removed


def mark_continue_watching(
    title: str = "",
    url: str = "",
    cid: str = "",
    group: str = "",
    logo: str = "",
    pos: float = 0.0,
    duration: float = 0.0,
    finished: Optional[bool] = None,
    media_type: str = "",
    device_id: str = DEFAULT_DEVICE_ID,
) -> Optional[Dict[str, Any]]:
    """Explicitly record a VOD/series playback start or natural completion in Continue Watching."""
    if not (title or url):
        return None
    with _lock:
        data = _load_profile_locked(device_id)
        res = _upsert_continue_locked(
            data,
            name=title,
            group=group,
            url=url,
            cid=cid,
            logo=logo,
            pos=pos,
            duration=duration,
            finished=finished,
            media_type=media_type,
            force_vod=True,
            explicit_event=True,
        )
        if res is not None:
            if finished is True:
                _delete_matching_resumes_locked(
                    data,
                    cid=str(res.get("cid") or ""),
                    ep_norm=_norm_basic(res.get("ep_title") or title),
                    ep_canon=_series_ep_canon_key(res.get("ep_title") or title),
                    show_norm=_norm_basic(res.get("show_title") or "") if res.get("media_type") == "movie" else "",
                )
                comp_keys: List[str] = []
                rcid = str(res.get("cid") or "").strip()
                if rcid:
                    comp_keys.append(f"id:{rcid}")
                rep_canon = _series_ep_canon_key(res.get("ep_title") or title)
                if rep_canon:
                    comp_keys.append(f"ep:{rep_canon}")
                ep_n = _norm_basic(res.get("ep_title") or title)
                if ep_n:
                    comp_keys.append(f"vod:{ep_n}")
                _record_completed_locked(data, comp_keys, duration=duration or float(res.get("duration") or 0.0))
            _save_profile_locked(data, device_id)
        return dict(res) if res else None


def get_continue_watching(limit: int = 20, device_id: str = DEFAULT_DEVICE_ID) -> List[Dict[str, Any]]:
    """Return Continue Watching items deduplicated by show (series/animes + unfinished VOD)."""
    with _lock:
        data = _load_profile_locked(device_id)
        hidden = {str(k) for k in (data.get("hidden") or {}).keys() if str(k)}
        dismissed = data.get("cw_dismissed") or {}
        stored = data.get("continue_watching") or {}
        by_key: Dict[str, Dict[str, Any]] = {}
        for k, v in stored.items():
            if not isinstance(v, dict):
                continue
            item = dict(v)
            orig_key = str(item.get("key") or k)
            canon_key = orig_key
            if str(item.get("media_type") or "") == "series" or orig_key.startswith("series:"):
                raw_show = item.get("show_title") or _extract_show_title(item.get("ep_title") or "") or (
                    orig_key[7:] if orig_key.startswith("series:") else ""
                )
                norm_cw = _norm_show_key(re.sub(r"^[+\-•]+\s+", "", str(raw_show or "")))
                if norm_cw:
                    canon_key = f"series:{norm_cw}"
                    if item.get("show_title"):
                        item["show_title"] = re.sub(r"^[+\-•]+\s+", "", str(item["show_title"])).strip()
            item["key"] = canon_key
            if int(dismissed.get(orig_key) or 0) >= int(item.get("updated_at") or 0):
                continue
            if int(dismissed.get(canon_key) or 0) >= int(item.get("updated_at") or 0):
                continue
            prev_it = by_key.get(canon_key)
            if not prev_it:
                by_key[canon_key] = item
                continue
            it_upd = int(item.get("updated_at") or 0)
            pr_upd = int(prev_it.get("updated_at") or 0)
            it_ord = (int(item.get("ep_season") or 0), int(item.get("ep_num") or 0))
            pr_ord = (int(prev_it.get("ep_season") or 0), int(prev_it.get("ep_num") or 0))
            it_pos = int(item.get("pos") or 0)
            pr_pos = int(prev_it.get("pos") or 0)
            if it_upd > pr_upd or (it_upd == pr_upd and (it_ord, it_pos) > (pr_ord, pr_pos)):
                merged = dict(item)
                if merged.get("pos", 0) <= 3 and pr_pos > 3 and it_ord == pr_ord and not merged.get("finished"):
                    merged["pos"] = pr_pos
            else:
                merged = dict(prev_it)
                if merged.get("pos", 0) <= 3 and it_pos > 3 and it_ord == pr_ord and not merged.get("finished"):
                    merged["pos"] = it_pos
            merged["watch_sec"] = round(
                max(float(item.get("watch_sec") or 0.0), float(prev_it.get("watch_sec") or 0.0)), 1
            )
            by_key[canon_key] = merged

        # Backfill seamlessly from existing watch history and resumes without mutating disk.
        resumes_by_norm: Dict[str, Tuple[int, int, float]] = {}
        resumes_by_ep: Dict[str, Tuple[int, int, float]] = {}
        for rkey, rval in (data.get("resumes") or {}).items():
            if not isinstance(rval, dict):
                continue
            try:
                rp = int(round(float(rval.get("p") or 0)))
            except (TypeError, ValueError):
                rp = 0
            rt = _resume_display_title(str(rkey), rval)
            rts = int(rval.get("u") or 0)
            rts_sec = rts // 1000 if rts > 10_000_000_000 else rts
            try:
                rd = round(float(rval.get("d") or 0.0), 1)
            except (TypeError, ValueError):
                rd = 0.0
            if rt and rp > 3:
                rn = _norm_basic(rt)
                prev_r = resumes_by_norm.get(rn)
                if not prev_r or rts_sec >= prev_r[0]:
                    resumes_by_norm[rn] = (rts_sec, rp, rd)
                epk = str(rkey)[3:] if str(rkey).startswith("ep:") else _series_ep_canon_key(rt)
                if epk:
                    prev_e = resumes_by_ep.get(epk)
                    if not prev_e or rts_sec >= prev_e[0]:
                        resumes_by_ep[epk] = (rts_sec, rp, rd)

        for ch_cid, ch in (data.get("channels") or {}).items():
            if not isinstance(ch, dict) or float(ch.get("watch_sec") or 0.0) <= 0:
                continue
            cname = clean_text(ch.get("name"), 120)
            cgroup = clean_text(ch.get("group"), 60)
            curl = sanitize_url(ch.get("url"))
            mt, cw_key, show_title = _classify_vod_entry(cname, cgroup, curl)
            if not cw_key:
                continue
            last_w = int(ch.get("last_watched") or 0)
            r_norm = resumes_by_norm.get(_norm_basic(cname))
            r_ep = resumes_by_ep.get(_series_ep_canon_key(cname)) if mt == "series" else None
            r_info = r_ep if (r_ep and (not r_norm or r_ep[0] >= r_norm[0])) else r_norm
            pos_v = r_info[1] if r_info else 0
            dur_v = r_info[2] if r_info else 0.0
            r_ts_v = r_info[0] if r_info else 0
            upd_v = max(last_w, r_ts_v)
            if int(dismissed.get(cw_key) or 0) >= upd_v:
                continue
            cand_ord = _episode_order_tuple(cname) if mt == "series" else (0, 0)
            existing = by_key.get(cw_key)
            if not existing:
                by_key[cw_key] = {
                    "key": cw_key,
                    "media_type": mt,
                    "show_title": show_title or cname,
                    "ep_title": cname,
                    "ep_season": cand_ord[0],
                    "ep_num": cand_ord[1],
                    "cid": str(ch.get("cid") or ch_cid),
                    "url": curl,
                    "group": cgroup,
                    "logo": _clean_logo(ch.get("logo")),
                    "pos": pos_v,
                    "duration": dur_v,
                    "finished": (mt == "movie" and pos_v <= 3),
                    "watch_sec": round(float(ch.get("watch_sec") or 0.0), 1),
                    "updated_at": upd_v,
                }
            else:
                ex_ord = _episode_order_tuple(existing.get("ep_title") or "") if mt == "series" else (0, 0)
                ex_upd = int(existing.get("updated_at") or 0)
                if upd_v > ex_upd and cand_ord >= ex_ord:
                    existing["ep_title"] = cname
                    existing["ep_season"] = cand_ord[0]
                    existing["ep_num"] = cand_ord[1]
                    if curl:
                        existing["url"] = curl
                    existing["cid"] = str(ch.get("cid") or ch_cid)
                    if pos_v > 3 and (r_ts_v >= ex_upd or cand_ord > ex_ord or int(existing.get("pos") or 0) <= 3):
                        existing["pos"] = pos_v
                        existing["finished"] = False
                    if dur_v > 0:
                        existing["duration"] = dur_v
                    existing["updated_at"] = upd_v

        for rkey, rval in (data.get("resumes") or {}).items():
            if not isinstance(rval, dict):
                continue
            try:
                rp = int(round(float(rval.get("p") or 0)))
            except (TypeError, ValueError):
                rp = 0
            if rp <= 3:
                continue
            rt = _resume_display_title(str(rkey), rval)
            if not rt:
                continue
            mt, cw_key, show_title = _classify_vod_entry(rt, force_vod=True)
            if not cw_key:
                continue
            rts = int(rval.get("u") or 0)
            rts_sec = rts // 1000 if rts > 10_000_000_000 else rts
            if int(dismissed.get(cw_key) or 0) >= rts_sec:
                continue
            try:
                rd = round(float(rval.get("d") or 0.0), 1)
            except (TypeError, ValueError):
                rd = 0.0
            cid_hint = str(rkey)[3:] if str(rkey).startswith("id:") else ""
            existing = by_key.get(cw_key)
            if not existing:
                rt_norm = _norm_basic(rt)
                for ex in by_key.values():
                    if (cid_hint and ex.get("cid") == cid_hint) or (
                        rt_norm and _norm_basic(ex.get("ep_title") or ex.get("show_title") or "") == rt_norm
                    ):
                        existing = ex
                        cw_key = str(ex.get("key") or cw_key)
                        break
            if not existing or rts_sec > int(existing.get("updated_at") or 0):
                ep_ord = _episode_order_tuple(rt) if mt == "series" else (0, 0)
                by_key[cw_key] = {
                    "key": cw_key,
                    "media_type": mt,
                    "show_title": show_title or rt,
                    "ep_title": rt,
                    "ep_season": ep_ord[0],
                    "ep_num": ep_ord[1],
                    "cid": cid_hint or (existing.get("cid") if existing else ""),
                    "url": existing.get("url") if existing else "",
                    "group": existing.get("group") if existing else "",
                    "logo": existing.get("logo") if existing else "",
                    "pos": rp,
                    "duration": rd or (existing.get("duration") if existing else 0.0),
                    "finished": False,
                    "watch_sec": existing.get("watch_sec") if existing else float(rp),
                    "updated_at": rts_sec,
                }

        results: List[Dict[str, Any]] = []
        for entry in by_key.values():
            mt = str(entry.get("media_type") or "")
            cid_e = str(entry.get("cid") or "")
            if cid_e and cid_e in hidden and mt == "movie":
                continue
            pos_e = int(entry.get("pos") or 0)
            dur_e = float(entry.get("duration") or 0.0)
            fin_e = bool(entry.get("finished"))
            if mt == "movie" and (fin_e or pos_e <= 3):
                continue
            item = dict(entry)
            item["pos_label"] = fmt_watch_time(pos_e) if pos_e > 0 else ""
            item["dur_sec"] = int(round(dur_e)) if dur_e > 0 else 0
            item["dur_label"] = fmt_watch_time(dur_e) if dur_e > 0 else ""
            item["pct"] = min(99, max(1, int(round((pos_e / dur_e) * 100)))) if (not fin_e and dur_e > 1 and pos_e > 3) else 0
            item["watch_label"] = fmt_watch_time(float(item.get("watch_sec") or 0.0))
            results.append(item)

        results.sort(
            key=lambda c: (int(c.get("updated_at") or 0), float(c.get("watch_sec") or 0.0)),
            reverse=True,
        )
        return results[:max(1, int(limit or 20))]


def delete_continue_watching(key: str, device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Remove a single show/movie from Continue Watching (and matching resume entries)."""
    clean_key = (key or "").strip()[:240]
    if not clean_key:
        return False
    with _lock:
        data = _load_profile_locked(device_id)
        cw = data.get("continue_watching") or {}
        dismissed = data.setdefault("cw_dismissed", {})
        removed = False
        now_ts = int(time.time())
        if clean_key in cw:
            entry = cw.pop(clean_key, None)
            dismissed[clean_key] = now_ts
            removed = True
            if isinstance(entry, dict):
                show_norm = _norm_basic(entry.get("show_title") or entry.get("ep_title") or "")
                _delete_matching_resumes_locked(
                    data,
                    cid=str(entry.get("cid") or ""),
                    show_norm=show_norm,
                )
        else:
            # Even if the entry only came from legacy channels/resumes backfill, remember dismissal.
            for ch in (data.get("channels") or {}).values():
                if not isinstance(ch, dict):
                    continue
                _, ck, _ = _classify_vod_entry(
                    clean_text(ch.get("name"), 120),
                    clean_text(ch.get("group"), 60),
                    sanitize_url(ch.get("url")),
                )
                if ck == clean_key:
                    dismissed[clean_key] = now_ts
                    removed = True
            if clean_key.startswith(("series:", "movie:")):
                sn = clean_key.split(":", 1)[1]
                if _delete_matching_resumes_locked(data, show_norm=sn):
                    dismissed[clean_key] = now_ts
                    removed = True
        if len(dismissed) > 100:
            top = dict(sorted(dismissed.items(), key=lambda kv: int(kv[1] or 0), reverse=True)[:100])
            data["cw_dismissed"] = top
        if removed:
            _save_profile_locked(data, device_id)
        return removed


def clear_continue_watching(device_id: str = DEFAULT_DEVICE_ID) -> bool:
    """Clear explicit Continue Watching list (and suppress legacy backfill) for this device/account."""
    with _lock:
        data = _load_profile_locked(device_id)
        cw = data.get("continue_watching") or {}
        now_ts = int(time.time())
        dismissed = data.setdefault("cw_dismissed", {})
        had_any = bool(cw)
        for ck in list(cw.keys()):
            dismissed[str(ck)] = now_ts
        for ch in (data.get("channels") or {}).values():
            if not isinstance(ch, dict) or float(ch.get("watch_sec") or 0.0) <= 0:
                continue
            _, ck, _ = _classify_vod_entry(
                clean_text(ch.get("name"), 120),
                clean_text(ch.get("group"), 60),
                sanitize_url(ch.get("url")),
            )
            if ck:
                dismissed[ck] = now_ts
                had_any = True
        if not had_any:
            return False
        data["continue_watching"] = {}
        _save_profile_locked(data, device_id)
        return True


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
        comp = data.get("completed") or {}
        if not resumes and not comp:
            return False
        data["resumes"] = {}
        data["completed"] = {}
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
        return clean_text(raw_key[3:].replace("|", " "), 120)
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

        dst_cw = dst.setdefault("continue_watching", {})
        for ckey, cval in (src.get("continue_watching") or {}).items():
            if not isinstance(cval, dict):
                continue
            cur_c = dst_cw.get(ckey)
            if not isinstance(cur_c, dict) or int(cval.get("updated_at") or 0) > int(cur_c.get("updated_at") or 0):
                dst_cw[ckey] = dict(cval)

        dst_hid = dst.setdefault("hidden", {})
        for hcid, hval in (src.get("hidden") or {}).items():
            if hcid not in dst_hid:
                dst_hid[hcid] = dict(hval) if isinstance(hval, dict) else hval
                merged_hid += 1

        _trim_channels_locked(dst_ch)
        _trim_resumes_locked(dst_res)
        _trim_continue_locked(dst_cw)
        _save_profile_locked(dst, dst_id)
        return {"channels": merged_ch, "resumes": merged_res, "hidden": merged_hid}
