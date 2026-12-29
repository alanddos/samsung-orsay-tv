"""Personalized YouTube Watch Profile & Background Feed Pre-warmer."""
import base64
from datetime import datetime, timezone
import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from core.config import background_disabled
from core.device_scope import DEFAULT_DEVICE_ID, device_file, known_device_ids, normalize_device_id

FEED_TTL_SEC = 1200  # 20 minutes
MAX_WATCHED_VIDS = 80
MAX_FAVORITE_CHANNELS = 20

_lock = threading.RLock()
_refresh_lock = threading.Lock()
_refreshing_devices: Set[str] = set()
_scheduler_started = False

_YT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}


def _to_proxy_logo(url: str) -> str:
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    b64 = base64.b64encode(url.encode("utf-8")).decode("ascii")
    return f"/logo?b64={b64}"


def extract_video_id(url: str) -> str:
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", url or "")
    if m:
        return m.group(1)
    m2 = re.search(r"youtu\.be/([A-Za-z0-9_-]{11})", url or "")
    return m2.group(1) if m2 else ""


def _profile_file(device_id: str = DEFAULT_DEVICE_ID) -> Path:
    return device_file(normalize_device_id(device_id, DEFAULT_DEVICE_ID), "yt_profile.json")


def _feed_cache_file(device_id: str = DEFAULT_DEVICE_ID) -> Path:
    return device_file(normalize_device_id(device_id, DEFAULT_DEVICE_ID), "yt_feed_cache.json")


def _history_file(device_id: str = DEFAULT_DEVICE_ID) -> Path:
    return device_file(normalize_device_id(device_id, DEFAULT_DEVICE_ID), "yt_history.json")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _default_profile() -> Dict[str, Any]:
    return {
        "channels": {},
        "watched_vids": [],
        "updated_at": 0,
    }


def _norm_txt(raw: str) -> str:
    s = unicodedata.normalize("NFKD", str(raw or ""))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).strip().lower()


_GERMAN_UMLAUTS = re.compile(r"[äöüßÄÖÜ]")
_FOREIGN_MARKERS = (
    "sagen", "moskau", "danke", "bitte", " offiziell", "musikvideo",
    " und ", " der ", " die ", " das ", " mit ", " für ", " nicht",
    " ich ", " sie ", " ein ", " eine ", " was ", " ist ", " wie ",
)


def _looks_foreign_title(title: str) -> bool:
    """True when a title is clearly not Portuguese/English/Spanish (German, Cyrillic, CJK...).

    Used to keep the personalized feed free of drifted foreign content that has
    nothing to do with the user's watched interests.
    """
    t = str(title or "").strip()
    if not t:
        return False
    if _GERMAN_UMLAUTS.search(t):
        return True
    low = t.lower()
    for marker in _FOREIGN_MARKERS:
        if marker in low:
            return True
    for ch in t:
        o = ord(ch)
        if (
            0x0400 <= o <= 0x04FF  # Cyrillic
            or 0x4E00 <= o <= 0x9FFF  # CJK
            or 0x0600 <= o <= 0x06FF  # Arabic
            or 0x0590 <= o <= 0x05FF  # Hebrew
        ):
            return True
    return False


def _load_profile_locked(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Any]:
    pfile = _profile_file(device_id)
    try:
        if pfile.is_file():
            data = json.loads(pfile.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("channels", {})
                data.setdefault("watched_vids", [])
                data.setdefault("updated_at", 0)
                return data
    except Exception:
        pass
    return _default_profile()


def _save_profile_locked(profile: Dict[str, Any], device_id: str = DEFAULT_DEVICE_ID) -> None:
    profile["updated_at"] = int(time.time())
    _atomic_write_text(
        _profile_file(device_id),
        json.dumps(profile, ensure_ascii=False, indent=2),
    )


def _load_search_history(device_id: str = DEFAULT_DEVICE_ID) -> List[str]:
    try:
        hfile = _history_file(device_id)
        if hfile.is_file():
            data = json.loads(hfile.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()]
    except Exception:
        pass
    return []


def _format_iso_pt(iso_str: str) -> Tuple[str, float]:
    """Convert YouTube Atom ISO8601 date into crisp Portuguese label + epoch."""
    if not iso_str:
        return "", 0.0
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = dt.timestamp()
        diff = max(0.0, time.time() - ts)
        if diff < 3600:
            mins = max(1, int(diff // 60))
            return f"há {mins} min", ts
        if diff < 86400:
            hrs = int(diff // 3600)
            return f"há {hrs} h", ts
        days = int(diff // 86400)
        if days == 1:
            return "Ontem", ts
        if days < 14:
            return f"há {days} dias", ts
        return dt.strftime("%d/%m/%Y"), ts
    except Exception:
        return "", 0.0


def _resolve_channel_id_from_video(video_id: str) -> Tuple[str, str]:
    """Fetch (channel_id, channel_name) from a watch page if not known yet."""
    if not video_id or len(video_id) != 11:
        return "", ""
    try:
        req = urllib.request.Request(f"https://www.youtube.com/watch?v={video_id}", headers=_YT_HEADERS)
        html = urllib.request.urlopen(req, timeout=6.0).read().decode("utf-8", errors="ignore")
        m_cid = re.search(r'"channelId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"', html)
        m_name = re.search(r'"author"\s*:\s*"([^"]+)"', html)
        cid = m_cid.group(1) if m_cid else ""
        cname = m_name.group(1) if m_name else ""
        return cid, cname
    except Exception:
        return "", ""


def _resolve_channel_id_by_name(channel_name: str) -> str:
    """Resolve UC... channelId from YouTube search results for a channel name."""
    if not channel_name:
        return ""
    try:
        q = urllib.parse.quote_plus(channel_name)
        req = urllib.request.Request(f"https://www.youtube.com/results?search_query={q}", headers=_YT_HEADERS)
        html = urllib.request.urlopen(req, timeout=6.5).read().decode("utf-8", errors="ignore")
        m = re.search(r'"browseId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"', html)
        return m.group(1) if m else ""
    except Exception:
        return ""


def _fetch_channel_rss(channel_id: str, fallback_name: str = "", limit: int = 5) -> List[Dict[str, Any]]:
    """Fetch latest uploads of a YouTube channel via official Atom feed (~0.15s)."""
    if not channel_id or not channel_id.startswith("UC"):
        return []
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    req = urllib.request.Request(url, headers={"User-Agent": _YT_HEADERS["User-Agent"]})
    xml_bytes = urllib.request.urlopen(req, timeout=6.0).read()
    root = ET.fromstring(xml_bytes)
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}

    author_name = root.findtext("a:author/a:name", "", ns) or fallback_name or "YouTube"
    out: List[Dict[str, Any]] = []
    for entry in root.findall("a:entry", ns)[:limit]:
        vid = (entry.findtext("yt:videoId", "", ns) or "").strip()
        title = (entry.findtext("a:title", "", ns) or "").strip()
        pub_iso = (entry.findtext("a:published", "", ns) or "").strip()
        if not vid or not title:
            continue
        pub_label, pub_ts = _format_iso_pt(pub_iso)
        thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
        out.append({
            "videoId": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "title": title,
            "channel": author_name,
            "channelId": channel_id,
            "duration": "",
            "published": pub_label,
            "sort_ts": pub_ts,
            "thumbnail": _to_proxy_logo(thumb),
            "source": "favorite_channel",
        })
    return out


def _ranked_channels_locked(profile: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any], float]]:
    now = time.time()
    ranked: List[Tuple[str, Dict[str, Any], float]] = []
    for key, rec in (profile.get("channels") or {}).items():
        if not isinstance(rec, dict):
            continue
        plays = max(1, int(rec.get("plays") or 1))
        # Sublinear affinity so binging one channel or topic does not erase older favorite channels
        base_score = min(4.5, 1.0 + math.log2(1.0 + plays))
        # Strong recency decay (hours) so what you watched NOW dominates the feed
        # and stale interests (old prank/search binges) stop crowding out fresh ones.
        age_hours = max(0.0, (now - float(rec.get("last_ts") or now)) / 3600.0)
        recency = 1.0 / (1.0 + age_hours * 0.25)
        eff_score = base_score * recency
        ranked.append((key, rec, eff_score))
    ranked.sort(key=lambda item: (item[2], int(item[1].get("last_ts") or 0)), reverse=True)
    return ranked


def get_watched_id_set(device_id: str = DEFAULT_DEVICE_ID) -> Set[str]:
    with _lock:
        prof = _load_profile_locked(device_id)
        return set(prof.get("watched_vids") or [])


def get_profile_summary(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Any]:
    with _lock:
        prof = _load_profile_locked(device_id)
        ranked = _ranked_channels_locked(prof)
        chans = [
            {
                "key": k,
                "name": rec.get("name") or k,
                "channel_id": rec.get("channel_id") or "",
                "plays": int(rec.get("plays") or 0),
                "score": round(score, 2),
                "last_ts": int(rec.get("last_ts") or 0),
            }
            for k, rec, score in ranked
        ]
        feed_info = _read_feed_cache(device_id) or {}
        return {
            "channels": chans,
            "watched_count": len(prof.get("watched_vids") or []),
            "feed_updated_at": int(feed_info.get("updated_at") or 0),
            "feed_count": len(feed_info.get("items") or []),
            "feed_mode": feed_info.get("mode") or "default",
        }


def record_watch(
    url: str = "",
    video_id: str = "",
    title: str = "",
    channel: str = "",
    channel_id: str = "",
    device_id: str = DEFAULT_DEVICE_ID,
) -> None:
    """Record a watched YouTube video and strengthen its channel affinity in background."""
    vid = (video_id or extract_video_id(url)).strip()
    ch_name = (channel or "").strip()
    cid = (channel_id or "").strip()
    if not vid and not ch_name and not cid:
        return

    # Skip generic non-YouTube URLs
    if url and "youtube.com" not in url and "youtu.be" not in url and not vid:
        return

    with _lock:
        prof = _load_profile_locked(device_id)
        watched = [v for v in (prof.get("watched_vids") or []) if v != vid]
        if vid:
            watched.insert(0, vid)
        prof["watched_vids"] = watched[:MAX_WATCHED_VIDS]

        key = cid if (cid and cid.startswith("UC")) else (ch_name.lower() if ch_name else "")
        if key:
            chans = prof["channels"]
            # Merge legacy name-key entry into channel_id entry if both exist
            if cid and ch_name and ch_name.lower() in chans and cid not in chans:
                old = chans.pop(ch_name.lower())
                old["channel_id"] = cid
                chans[cid] = old

            rec = chans.get(key) or {"name": ch_name or key, "channel_id": cid, "plays": 0, "score": 0.0}
            if ch_name:
                rec["name"] = ch_name
            if cid and cid.startswith("UC"):
                rec["channel_id"] = cid
            rec["plays"] = int(rec.get("plays") or 0) + 1
            rec["score"] = min(50.0, float(rec.get("score") or 0.0) + 2.0)
            rec["last_ts"] = int(time.time())
            if vid:
                rec["last_vid"] = vid
            if title:
                rec["last_title"] = title
            chans[key] = rec

            # Trim oldest low-score channels if exceeding MAX_FAVORITE_CHANNELS
            if len(chans) > MAX_FAVORITE_CHANNELS:
                ranked = _ranked_channels_locked(prof)
                keep_keys = {k for k, _, _ in ranked[:MAX_FAVORITE_CHANNELS]}
                prof["channels"] = {k: v for k, v in chans.items() if k in keep_keys}

        _save_profile_locked(prof, device_id)

    # Trigger async feed refresh so Home updates right after watching
    trigger_async_feed_refresh(force=True, device_id=device_id)


def remove_favorite_channel(key_or_name: str, device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Any]:
    target = (key_or_name or "").strip().lower()
    with _lock:
        prof = _load_profile_locked(device_id)
        chans = prof.get("channels") or {}
        removed = False
        for k in list(chans.keys()):
            rec = chans[k] or {}
            if k.lower() == target or str(rec.get("name") or "").strip().lower() == target:
                del chans[k]
                removed = True
        if removed:
            _save_profile_locked(prof, device_id)
    if removed:
        trigger_async_feed_refresh(force=True, device_id=device_id)
    return get_profile_summary(device_id)


def clear_profile(device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Any]:
    with _lock:
        _save_profile_locked(_default_profile(), device_id)
    try:
        _feed_cache_file(device_id).unlink(missing_ok=True)
    except Exception:
        pass
    return get_profile_summary(device_id)


def merge_profile_from(src_scope: str, dst_scope: str) -> Dict[str, int]:
    """Merge YouTube channel affinities, watched IDs, and search history into dst_scope."""
    src_id = normalize_device_id(src_scope, DEFAULT_DEVICE_ID)
    dst_id = normalize_device_id(dst_scope, DEFAULT_DEVICE_ID)
    if src_id == dst_id:
        return {"channels": 0, "history": 0}
    with _lock:
        src = _load_profile_locked(src_id)
        dst = _load_profile_locked(dst_id)
        merged_ch = 0
        dst_ch = dst.setdefault("channels", {})
        for k, rec in (src.get("channels") or {}).items():
            if not isinstance(rec, dict):
                continue
            cur = dst_ch.get(k)
            if not isinstance(cur, dict):
                dst_ch[k] = dict(rec)
                merged_ch += 1
            else:
                cur["plays"] = max(int(cur.get("plays") or 0), int(rec.get("plays") or 0))
                cur["score"] = max(float(cur.get("score") or 0), float(rec.get("score") or 0))
                cur["last_ts"] = max(int(cur.get("last_ts") or 0), int(rec.get("last_ts") or 0))
                if not cur.get("channel_id") and rec.get("channel_id"):
                    cur["channel_id"] = rec["channel_id"]
                merged_ch += 1
        seen_vids = list(dst.get("watched_vids") or [])
        seen_set = set(seen_vids)
        for vid in (src.get("watched_vids") or []):
            if vid and vid not in seen_set:
                seen_vids.append(vid)
                seen_set.add(vid)
        dst["watched_vids"] = seen_vids[-80:]
        _save_profile_locked(dst, dst_id)

        src_hist = _load_search_history(src_id)
        dst_hist = _load_search_history(dst_id)
        merged_hist = 0
        if src_hist:
            existing = {x.lower() for x in dst_hist}
            for item in src_hist:
                if item.lower() not in existing:
                    dst_hist.append(item)
                    existing.add(item.lower())
                    merged_hist += 1
            _atomic_write_text(
                _history_file(dst_id),
                json.dumps(dst_hist[:20], ensure_ascii=False, indent=2),
            )
        return {"channels": merged_ch, "history": merged_hist}


def _read_feed_cache(device_id: str = DEFAULT_DEVICE_ID) -> Optional[Dict[str, Any]]:
    try:
        cfile = _feed_cache_file(device_id)
        if cfile.is_file():
            data = json.loads(cfile.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
    except Exception:
        pass
    return None


def _write_feed_cache(payload: Dict[str, Any], device_id: str = DEFAULT_DEVICE_ID) -> None:
    _atomic_write_text(
        _feed_cache_file(device_id),
        json.dumps(payload, ensure_ascii=False, indent=2),
    )


def refresh_feed_sync(
    search_fn: Callable[[str, int], List[Dict[str, str]]],
    related_fn: Callable[[str, int], List[Dict[str, str]]],
    limit: int = 18,
    device_id: str = DEFAULT_DEVICE_ID,
) -> Dict[str, Any]:
    """Build personalized YouTube Home feed from favorite channels + similar channel recommendations."""
    with _refresh_lock:
        with _lock:
            prof = _load_profile_locked(device_id)
            ranked = _ranked_channels_locked(prof)
            watched_list = list(prof.get("watched_vids") or [])
            watched_set = set(watched_list)

        history = _load_search_history(device_id)
        fav_channels_meta: List[Dict[str, str]] = []
        channel_buckets: List[List[Dict[str, Any]]] = []

        # 1) Fetch newest uploads across up to 8 diverse watched/favorite channels
        for key, rec, _ in ranked[:8]:
            cname = rec.get("name") or key
            cid = rec.get("channel_id") or ""
            if not cid and rec.get("last_vid"):
                cid, resolved_name = _resolve_channel_id_from_video(rec["last_vid"])
                if cid:
                    cname = resolved_name or cname
                    with _lock:
                        p2 = _load_profile_locked(device_id)
                        if key in p2["channels"]:
                            p2["channels"][key]["channel_id"] = cid
                            p2["channels"][key]["name"] = cname
                            _save_profile_locked(p2, device_id)
            if not cid and cname:
                cid = _resolve_channel_id_by_name(cname)

            fav_channels_meta.append({"name": cname, "channel_id": cid})
            uploads: List[Dict[str, Any]] = []
            if cid:
                try:
                    uploads = _fetch_channel_rss(cid, fallback_name=cname, limit=3)
                except Exception:
                    uploads = []
            if not uploads and cname:
                try:
                    for it in search_fn(cname, 3):
                        uploads.append({**it, "source": "favorite_channel"})
                except Exception:
                    pass
            if uploads:
                channel_buckets.append(uploads)

        # 2) Fetch a few similar/related recommendations seeded ONLY by the user's top
        # interests (most-watched channels), so the feed never drifts into unrelated
        # foreign content.
        similar_buckets: List[List[Dict[str, Any]]] = []
        seed_vids: List[str] = []
        for _, rec, _ in ranked[:2]:
            lv = (rec.get("last_vid") or "").strip()
            if lv and lv not in seed_vids:
                seed_vids.append(lv)
        for wv in watched_list[:1]:
            if len(seed_vids) >= 2:
                break
            if wv and wv not in seed_vids:
                seed_vids.append(wv)

        for rv_vid in seed_vids[:2]:
            try:
                rels = related_fn(rv_vid, 3)
                if rels:
                    similar_buckets.append([{**it, "source": "similar"} for it in rels])
            except Exception:
                pass

        # 3) Blend a SINGLE recent saved search topic only as a light accent, and only
        # when watched channels are sparse — stale searches (old prank/nomade binges)
        # must never crowd out the channels you're actually watching now.
        history_buckets: List[List[Dict[str, Any]]] = []
        fav_name_norms = [_norm_txt(m.get("name") or "") for m in fav_channels_meta if m.get("name")]
        if history and len(channel_buckets) < 3:
            distinct_hist: List[str] = []
            for q in history:
                ql = _norm_txt(q)
                if not ql or any(ql in fn or fn in ql for fn in fav_name_norms):
                    continue
                distinct_hist.append(q)
                if len(distinct_hist) >= 1:
                    break
            if not distinct_hist and len(channel_buckets) < 2:
                distinct_hist = history[:1]
            for q in distinct_hist:
                try:
                    q_items = [{**it, "source": "history"} for it in search_fn(q, 2)]
                    if q_items:
                        history_buckets.append(q_items)
                except Exception:
                    pass

        # Balanced interleaving: cap max 2 items per channel so Page 1 (6 cards) represents ALL favorite interests
        MAX_PER_CHANNEL_IN_FEED = 2
        combined: List[Dict[str, Any]] = []
        seen_vids: Set[str] = set()
        channel_counts: Dict[str, int] = {}

        def _append_if_new(item: Dict[str, Any], skip_watched: bool = True, enforce_cap: bool = True) -> bool:
            vid = item.get("videoId") or ""
            if not vid or vid in seen_vids:
                return False
            # Keep the feed free of drifted foreign content (German/cyrillic/CJK titles)
            # that has nothing to do with the user's watched interests.
            if _looks_foreign_title(item.get("title") or ""):
                return False
            is_w = vid in watched_set
            if skip_watched and is_w:
                return False
            # Key by normalized channel name so RSS (with channelId) and search/related (name only) share the cap
            ch_key = _norm_txt(item.get("channel") or item.get("channelId") or "")
            if enforce_cap and ch_key and channel_counts.get(ch_key, 0) >= MAX_PER_CHANNEL_IN_FEED:
                return False
            seen_vids.add(vid)
            if ch_key:
                channel_counts[ch_key] = channel_counts.get(ch_key, 0) + 1
            clean_it = dict(item)
            clean_it.pop("sort_ts", None)
            clean_it["watched"] = is_w
            combined.append(clean_it)
            return True

        # Round 1 & Round 2: mix favorite channels + distinct history searches evenly
        primary_buckets = list(channel_buckets)
        # Interleave search-history buckets gently alongside watched channels (1 slot per round)
        for hb in history_buckets:
            primary_buckets.append(hb)

        max_primary = max((len(b) for b in primary_buckets), default=0)
        for idx in range(max_primary):
            for bucket in primary_buckets:
                if idx < len(bucket):
                    _append_if_new(bucket[idx], skip_watched=True, enforce_cap=True)

        # Interleave capped diverse similar items after core channels/interests (up to 1 per channel in similar)
        max_sim = max((len(b) for b in similar_buckets), default=0)
        sim_added = 0
        for idx in range(max_sim):
            for sb in similar_buckets:
                if idx < len(sb) and sim_added < 3:
                    if _append_if_new(sb[idx], skip_watched=True, enforce_cap=True):
                        sim_added += 1

        # Backfill with watched items or fallback buckets if feed still sparse (< 8)
        if len(combined) < 8:
            for bucket in primary_buckets:
                for it in bucket:
                    _append_if_new(it, skip_watched=False, enforce_cap=True)
            for sb in similar_buckets:
                for it in sb:
                    _append_if_new(it, skip_watched=False, enforce_cap=True)

        mode = "default"
        if channel_buckets:
            mode = "personalized"
        elif history_buckets:
            mode = "history"
        else:
            try:
                for it in search_fn("podcasts futebol noticias brasil", limit):
                    _append_if_new(it, skip_watched=False, enforce_cap=True)
            except Exception:
                pass

        payload = {
            "mode": mode,
            "favorite_channels": fav_channels_meta,
            "items": combined[:limit],
            "updated_at": int(time.time()),
        }
        _write_feed_cache(payload, device_id=device_id)
        return payload


_search_impl: Optional[Callable[[str, int], List[Dict[str, str]]]] = None
_related_impl: Optional[Callable[[str, int], List[Dict[str, str]]]] = None


def configure_feed_providers(
    search_fn: Callable[[str, int], List[Dict[str, str]]],
    related_fn: Callable[[str, int], List[Dict[str, str]]],
) -> None:
    global _search_impl, _related_impl
    _search_impl = search_fn
    _related_impl = related_fn


def trigger_async_feed_refresh(force: bool = False, device_id: str = DEFAULT_DEVICE_ID) -> None:
    """Refresh pre-warmed YouTube Home feed in background without blocking callers."""
    if background_disabled():
        return
    if not _search_impl or not _related_impl:
        return
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    if not force:
        cached = _read_feed_cache(dev)
        if cached and (time.time() - float(cached.get("updated_at") or 0)) < FEED_TTL_SEC:
            return
    with _lock:
        if dev in _refreshing_devices:
            return
        _refreshing_devices.add(dev)

    def _run() -> None:
        try:
            refresh_feed_sync(_search_impl, _related_impl, device_id=dev)
        except Exception as exc:
            print(f"[YT Profile] Background feed refresh error ({dev}): {exc}")
        finally:
            with _lock:
                _refreshing_devices.discard(dev)

    threading.Thread(target=_run, daemon=True, name=f"YTProfile-Refresh-{dev}").start()


def get_prepared_feed(limit: int = 18, device_id: str = DEFAULT_DEVICE_ID) -> Dict[str, Any]:
    """Return pre-warmed personalized feed immediately if available, else build once."""
    dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    cached = _read_feed_cache(dev)
    if cached and cached.get("items"):
        age = time.time() - float(cached.get("updated_at") or 0)
        if age >= FEED_TTL_SEC:
            trigger_async_feed_refresh(force=True, device_id=dev)
        # Re-annotate latest watched status cleanly from profile memory
        watched_set = get_watched_id_set(dev)
        items = []
        for it in cached["items"][:limit]:
            copy_it = dict(it)
            copy_it["watched"] = (copy_it.get("videoId") or "") in watched_set
            items.append(copy_it)
        return {**cached, "items": items}

    if _search_impl and _related_impl:
        return refresh_feed_sync(_search_impl, _related_impl, limit=limit, device_id=dev)
    return {"mode": "default", "favorite_channels": [], "items": [], "updated_at": 0}


def start_feed_scheduler() -> None:
    """Start periodic background feed warmer once when profile/history exists."""
    global _scheduler_started
    with _lock:
        if _scheduler_started:
            return
        _scheduler_started = True

    def _loop() -> None:
        time.sleep(15)
        while True:
            try:
                for dev in known_device_ids(include_default=True):
                    prof = _load_profile_locked(dev)
                    if prof.get("channels") or _load_search_history(dev):
                        trigger_async_feed_refresh(force=False, device_id=dev)
            except Exception:
                pass
            time.sleep(900)

    threading.Thread(target=_loop, daemon=True, name="YTProfile-Scheduler").start()
