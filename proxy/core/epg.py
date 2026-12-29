"""Lightweight XMLTV & Xtream EPG Cache + On-Demand Short EPG Lookup."""
import base64
import concurrent.futures
from datetime import datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
import re
import ssl
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request
import zlib

from core.config import CACHE_DIR
from core.sanitize import clean_epg_title, clean_text, is_safe_remote_url, safe_urlopen

EPG_TTL_SEC = 4 * 3600  # 4 hours
WINDOW_PAST_SEC = 600   # keep programs active within last 10m
WINDOW_FUTURE_SEC = 10 * 3600
MAX_SLOTS_PER_CHANNEL = 8
SHORT_EPG_TTL_SEC = 600
MAX_XMLTV_BYTES = 6 * 1024 * 1024  # 6MB decompressed XMLTV safety cap (~600 channels)
MAX_XMLTV_READ_SEC = 20.0          # Bounded network budget per EPG refresh

_XTREAM_STREAM_RE = re.compile(
    r"^(https?://[^/\r\n]+)/(?:live/|movie/|series/)?([^/\r\n]+)/([^/\r\n]+)/(\d+)\.(?:ts|m3u8|mp4)(?:\?[^\r\n]*)?\r?$",
    re.I | re.M,
)
_XML_TAG_ATTR_RE = re.compile(r'([a-zA-Z0-9_:-]+)\s*=\s*"([^"]*)"')
_CHANNEL_BLOCK_RE = re.compile(r"<channel\b([^>]*)>(.*?)</channel>", re.I | re.S)
_PROG_BLOCK_RE = re.compile(r"<programme\b([^>]*)>(.*?)</programme>", re.I | re.S)
_DISPLAY_NAME_RE = re.compile(r"<display-name\b[^>]*>(.*?)</display-name>", re.I | re.S)
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.I | re.S)
_DESC_RE = re.compile(r"<desc\b[^>]*>(.*?)</desc>", re.I | re.S)
_XMLTV_DT_RE = re.compile(r"^(\d{14})(?:\s*([+-]\d{4}))?$")
_NO_PROG_RE = re.compile(
    r"(no\s*program|sem\s*program|sem\s*informa|^--+\s*\[|"
    r"does not exist|no longer available|video unavailable|"
    r"not a bot|sign in to confirm|access denied|forbidden|unauthorized)",
    re.I,
)
_NAME_CLEAN_RE = re.compile(
    r"\b(?:fhd|uhd|4k|hd|sd|h\.?265|hevc|br|pt|l|alt|backup|bk|vip|h264)\b|[\[\]\(\)|•\-_:]+",
    re.I,
)

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

_lock = threading.RLock()
_refresh_lock = threading.Lock()
_refreshing = False
_loaded_from_disk = False
_epg_data: Dict[str, Any] = {"channels": {}, "name_map": {}, "updated_at": 0, "sources": 0}
_last_error: str = ""
_short_epg_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def _epg_cache_file() -> Path:
    cache_root = Path(os.environ.get("CACHE_DIR", str(CACHE_DIR)))
    return cache_root / "epg_cache.json"


def _playlists_dir() -> Path:
    return Path(os.environ.get("PLAYLISTS_DIR", "/app/playlists"))


def _norm_channel_name(raw: str) -> str:
    txt = (raw or "").strip().lower()
    if not txt:
        return ""
    txt = _NAME_CLEAN_RE.sub(" ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _compact_name(raw: str) -> str:
    return _norm_channel_name(raw).replace(" ", "")


def _parse_xmltv_ts(raw_dt: str, ts_attr: str = "") -> int:
    if ts_attr:
        try:
            val = int(float(ts_attr))
            if val > 100000000:
                return val
        except (TypeError, ValueError):
            pass
    m = _XMLTV_DT_RE.match((raw_dt or "").strip())
    if not m:
        return 0
    dt_str, tz_str = m.group(1), m.group(2)
    try:
        dt = datetime.strptime(dt_str, "%Y%m%d%H%M%S")
        if tz_str:
            sign = 1 if tz_str[0] == "+" else -1
            oh = int(tz_str[1:3])
            om = int(tz_str[3:5])
            tz = timezone(timedelta(hours=oh * sign, minutes=om * sign))
            dt = dt.replace(tzinfo=tz)
        else:
            dt = dt.astimezone()
        return int(dt.timestamp())
    except Exception:
        return 0


def _strip_xml_text(raw: str) -> str:
    if not raw:
        return ""
    txt = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", raw, flags=re.S)
    txt = re.sub(r"<[^>]+>", "", txt)
    return html.unescape(txt).strip()


def _format_slot(slot: List[Any], now_ts: float, is_now: bool = False) -> Dict[str, Any]:
    start_ts = int(slot[0])
    stop_ts = int(slot[1])
    title = clean_epg_title(slot[2], 90)
    desc = clean_text(slot[3], 180) if len(slot) > 3 else ""
    start_hm = time.strftime("%H:%M", time.localtime(start_ts))
    stop_hm = time.strftime("%H:%M", time.localtime(stop_ts))
    pct = 0
    if is_now and stop_ts > start_ts:
        pct = max(0, min(100, int(round(((now_ts - start_ts) / float(stop_ts - start_ts)) * 100))))
    return {
        "title": title,
        "desc": desc[:180],
        "start_ts": start_ts,
        "stop_ts": stop_ts,
        "start_hm": start_hm,
        "stop_hm": stop_hm,
        "time_range": f"{start_hm}-{stop_hm}",
        "progress_pct": pct,
    }


def _discover_xtream_endpoints() -> List[Tuple[str, str, str]]:
    """Discover unique (host, username, password) Xtream feeds without exposing credentials."""
    endpoints: Dict[Tuple[str, str, str], None] = {}
    pdir = _playlists_dir()

    # 1) Check sources.json URLs with username/password query params
    src_file = pdir / "sources.json"
    if src_file.is_file():
        try:
            sources = json.loads(src_file.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(sources, list):
                for s in sources:
                    u = (s.get("url") or "").strip() if isinstance(s, dict) else ""
                    if not u:
                        continue
                    sp = urllib.parse.urlsplit(u)
                    qs = urllib.parse.parse_qs(sp.query)
                    user = (qs.get("username") or [""])[0]
                    pwd = (qs.get("password") or [""])[0]
                    if sp.scheme and sp.netloc and user and pwd and is_safe_remote_url(u):
                        endpoints[(f"{sp.scheme}://{sp.netloc}", user, pwd)] = None
        except Exception:
            pass

    # 2) Check cached and local M3U playlists for Xtream stream URLs
    candidates: List[Path] = []
    cache_sub = pdir / "_cache"
    if cache_sub.is_dir():
        candidates.extend(sorted(cache_sub.glob("*.m3u*")))
    if pdir.is_dir():
        candidates.extend(sorted(pdir.glob("*.m3u*")))

    for m3u in candidates:
        try:
            txt = m3u.read_text(encoding="utf-8", errors="ignore")
            for m in _XTREAM_STREAM_RE.finditer(txt):
                host, user, pwd, _ = m.groups()
                if not is_safe_remote_url(host.rstrip("/")):
                    continue
                endpoints[(host.rstrip("/"), user, pwd)] = None
                if len(endpoints) >= 4:
                    break
        except Exception:
            continue
        if len(endpoints) >= 4:
            break

    return list(endpoints.keys())


def _parse_xmltv_stream(
    host: str,
    user: str,
    pwd: str,
    now_ts: float,
    channels_out: Dict[str, List[List[Any]]],
    name_map_out: Dict[str, str],
) -> int:
    """Stream-download and parse XMLTV in small chunks keeping only active time window."""
    xmltv_url = (
        f"{host}/xmltv.php?"
        f"username={urllib.parse.quote(user)}&password={urllib.parse.quote(pwd)}"
    )
    req = urllib.request.Request(
        xmltv_url,
        headers={
            "User-Agent": "VLC/3.0.18 LibVLC/3.0.18",
            "Accept-Encoding": "gzip, deflate",
        },
    )
    min_stop = now_ts - WINDOW_PAST_SEC
    max_start = now_ts + WINDOW_FUTURE_SEC

    buf = ""
    total_read = 0
    progs_kept = 0
    t_start = time.monotonic()
    decomp = None

    with safe_urlopen(req, timeout=15, context=_SSL_CTX) as resp:
        cenc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in cenc or "deflate" in cenc:
            decomp = zlib.decompressobj(16 + zlib.MAX_WBITS if "gzip" in cenc else zlib.MAX_WBITS)
        while total_read < MAX_XMLTV_BYTES and (time.monotonic() - t_start) < MAX_XMLTV_READ_SEC:
            raw_chunk = resp.read(32768)
            if not raw_chunk:
                break
            chunk = decomp.decompress(raw_chunk) if decomp else raw_chunk
            if not chunk:
                continue
            total_read += len(chunk)
            buf += chunk.decode("utf-8", errors="ignore")

            # Consume complete <channel ...>...</channel> blocks
            last_ch_end = 0
            for m_ch in _CHANNEL_BLOCK_RE.finditer(buf):
                last_ch_end = m_ch.end()
                attrs = dict(_XML_TAG_ATTR_RE.findall(m_ch.group(1)))
                cid = (attrs.get("id") or "").strip().lower()
                if not cid:
                    continue
                for m_dn in _DISPLAY_NAME_RE.finditer(m_ch.group(2)):
                    dname = _strip_xml_text(m_dn.group(1))
                    nkey = _norm_channel_name(dname)
                    if nkey:
                        name_map_out.setdefault(nkey, cid)
                        ckey = nkey.replace(" ", "")
                        if ckey:
                            name_map_out.setdefault(ckey, cid)

            # Consume complete <programme ...>...</programme> blocks
            last_pr_end = 0
            for m_pr in _PROG_BLOCK_RE.finditer(buf):
                last_pr_end = m_pr.end()
                attrs = dict(_XML_TAG_ATTR_RE.findall(m_pr.group(1)))
                cid = (attrs.get("channel") or "").strip().lower()
                if not cid:
                    continue
                stop_ts = _parse_xmltv_ts(attrs.get("stop", ""), attrs.get("stop_timestamp", ""))
                if stop_ts and stop_ts < min_stop:
                    continue
                start_ts = _parse_xmltv_ts(attrs.get("start", ""), attrs.get("start_timestamp", ""))
                if not start_ts or start_ts > max_start:
                    continue
                if stop_ts and stop_ts <= start_ts:
                    continue
                body = m_pr.group(2)
                mt = _TITLE_RE.search(body)
                if not mt:
                    continue
                title = clean_epg_title(_strip_xml_text(mt.group(1)), 90)
                if not title or _NO_PROG_RE.search(title):
                    continue
                md = _DESC_RE.search(body)
                desc = clean_text(_strip_xml_text(md.group(1)), 160) if md else ""
                arr = channels_out.setdefault(cid, [])
                if len(arr) < MAX_SLOTS_PER_CHANNEL:
                    arr.append([start_ts, stop_ts or (start_ts + 3600), title, desc])
                    progs_kept += 1

            cut = max(last_ch_end, last_pr_end)
            if cut > 0:
                buf = buf[cut:]
            elif len(buf) > 512 * 1024:
                buf = buf[-131072:]

    return progs_kept


def _load_disk_cache_locked() -> bool:
    global _loaded_from_disk, _epg_data
    _loaded_from_disk = True
    cfile = _epg_cache_file()
    try:
        if cfile.is_file() and cfile.stat().st_size > 20:
            raw = json.loads(cfile.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(raw, dict) and isinstance(raw.get("channels"), dict):
                _epg_data = {
                    "channels": raw.get("channels") or {},
                    "name_map": raw.get("name_map") or {},
                    "updated_at": int(raw.get("updated_at") or 0),
                    "sources": int(raw.get("sources") or 0),
                }
                return True
    except Exception:
        pass
    return False


def _save_disk_cache(data: Dict[str, Any]) -> None:
    cfile = _epg_cache_file()
    try:
        cfile.parent.mkdir(parents=True, exist_ok=True)
        tmp = cfile.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, cfile)
    except Exception:
        pass


def _collect_short_epg_targets(max_targets: int = 120) -> List[Tuple[str, str, str, str, str, str]]:
    """Collect deduplicated Xtream (priority_key, tvg_id, name, host, user, pwd, sid) targets."""
    pdir = _playlists_dir()
    candidates: List[Path] = []
    cache_sub = pdir / "_cache"
    if cache_sub.is_dir():
        candidates.extend(sorted(cache_sub.glob("*.m3u*")))
    if pdir.is_dir():
        candidates.extend(sorted(pdir.glob("*.m3u*")))

    watch_map = {}
    try:
        from core.iptv_profile import get_watch_map
        from core.channel_health import channel_id_for_url
        from core.device_scope import known_device_ids
        for _dev in known_device_ids(include_default=True):
            try:
                watch_map.update(get_watch_map(_dev))
            except Exception:
                pass
    except Exception:
        watch_map = {}
        channel_id_for_url = None

    fav_names = {_norm_channel_name(v.get("name") or "") for v in watch_map.values() if v.get("name")}
    core_kw = (
        "globo", "sbt", "record", "band", "redetv", "cultura", "sportv", "espn",
        "premiere", "telecine", "hbo", "cnn", "news", "discovery", "history",
        "multishow", "gnt", "viva", "warner", "tnt", "axn", "space", "cartoon",
        "canal do boi", "a&e", "amc", "bis", "universal", "paramount", "megapix",
    )

    seen_keys: set = set()
    prioritized: List[Tuple[int, str, str, str, str, str, str]] = []
    attr_re = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')

    for m3u in candidates:
        try:
            txt = m3u.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        pending_tid = ""
        pending_name = ""
        for raw_line in txt.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#EXTINF:"):
                attrs = dict(attr_re.findall(line))
                pending_tid = (attrs.get("tvg-id") or "").strip().lower()
                cidx = line.find(",")
                pending_name = line[cidx + 1:].strip() if cidx != -1 else ""
            elif line.startswith("#"):
                continue
            else:
                m = _XTREAM_STREAM_RE.match(line)
                if not m:
                    pending_tid = ""
                    pending_name = ""
                    continue
                host, user, pwd, sid = m.groups()
                dedup_key = pending_tid or _norm_channel_name(pending_name) or sid
                if not dedup_key or dedup_key in seen_keys:
                    pending_tid = ""
                    pending_name = ""
                    continue
                seen_keys.add(dedup_key)

                prio = 2
                n_low = (pending_name or "").lower()
                nn = _norm_channel_name(pending_name)
                cid = channel_id_for_url(line) if channel_id_for_url else ""
                if (cid and cid in watch_map) or (nn and nn in fav_names):
                    prio = 0
                elif pending_tid and any(k in n_low for k in core_kw):
                    prio = 1
                elif pending_tid:
                    prio = 2
                else:
                    prio = 3
                prioritized.append((prio, pending_tid, pending_name, host.rstrip("/"), user, pwd, sid))
                pending_tid = ""
                pending_name = ""

    prioritized.sort(key=lambda item: item[0])
    return [(tid, nm, h, u, p, s) for _, tid, nm, h, u, p, s in prioritized[:max_targets]]


def refresh_epg_sync(force: bool = False) -> Dict[str, Any]:
    """Refresh EPG cache cleanly via concurrent Xtream short-EPG batches (+ XMLTV fallback)."""
    global _refreshing, _epg_data, _last_error
    with _lock:
        if not _loaded_from_disk:
            _load_disk_cache_locked()
        age = time.time() - int(_epg_data.get("updated_at") or 0)
        if not force and _epg_data.get("channels") and age < EPG_TTL_SEC:
            return get_epg_status()

    if not _refresh_lock.acquire(blocking=False):
        return get_epg_status()

    _refreshing = True
    try:
        now_ts = time.time()
        channels_out: Dict[str, List[List[Any]]] = {}
        name_map_out: Dict[str, str] = {}
        last_err = ""
        sources_ok = 0

        targets = _collect_short_epg_targets(max_targets=120)
        if targets:
            t_batch = time.monotonic()

            def _worker(tgt: Tuple[str, str, str, str, str, str]) -> Optional[Tuple[str, str, List[List[Any]]]]:
                if (time.monotonic() - t_batch) > 15.0:
                    return None
                tid, nm, host, user, pwd, sid = tgt
                slots = _fetch_short_epg_slots(host, user, pwd, sid, now_ts)
                if not slots:
                    return None
                return (tid or f"sid:{sid}", nm, slots)

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                for res in ex.map(_worker, targets):
                    if not res:
                        continue
                    key, nm, slots = res
                    channels_out[key] = slots
                    nkey = _norm_channel_name(nm)
                    if nkey:
                        name_map_out.setdefault(nkey, key)
                        ckey = nkey.replace(" ", "")
                        if ckey:
                            name_map_out.setdefault(ckey, key)
            if channels_out:
                sources_ok = 1

        if not channels_out:
            endpoints = _discover_xtream_endpoints()
            for host, user, pwd in endpoints:
                try:
                    kept = _parse_xmltv_stream(host, user, pwd, now_ts, channels_out, name_map_out)
                    if kept > 0:
                        sources_ok += 1
                except Exception as exc:
                    netloc = urllib.parse.urlsplit(host).netloc or "xtream"
                    last_err = f"{netloc}: {type(exc).__name__}"

        for arr in channels_out.values():
            arr.sort(key=lambda s: int(s[0]))

        if channels_out:
            # Merge with any on-demand slots already cached unless expired
            with _lock:
                old_ch = _epg_data.get("channels") or {}
                old_nm = _epg_data.get("name_map") or {}
                merged_ch = dict(old_ch)
                merged_ch.update(channels_out)
                merged_nm = dict(old_nm)
                merged_nm.update(name_map_out)
                new_data = {
                    "channels": merged_ch,
                    "name_map": merged_nm,
                    "updated_at": int(now_ts),
                    "sources": max(1, sources_ok),
                }
                _epg_data = new_data
                _last_error = last_err
            _save_disk_cache(new_data)
        else:
            with _lock:
                _last_error = last_err or ("Nenhuma fonte Xtream com EPG encontrada" if not targets else "EPG vazio")
    finally:
        _refreshing = False
        _refresh_lock.release()

    return get_epg_status()


def start_epg_refresh(force: bool = False) -> bool:
    """Trigger non-blocking background EPG refresh."""
    if _refreshing:
        return False
    threading.Thread(target=refresh_epg_sync, args=(force,), daemon=True).start()
    return True


def ensure_epg_loaded() -> None:
    """Lazy-load cached EPG from disk once and refresh in background when stale."""
    should_refresh = False
    with _lock:
        if not _loaded_from_disk:
            _load_disk_cache_locked()
        updated_at = int(_epg_data.get("updated_at") or 0)
        if not _epg_data.get("channels") or (time.time() - updated_at) >= EPG_TTL_SEC:
            should_refresh = True
    if should_refresh:
        start_epg_refresh(force=False)


def _lookup_slots_locked(tvg_id: str, name: str) -> List[List[Any]]:
    ch_map = _epg_data.get("channels") or {}
    if not ch_map:
        return []
    tid = (tvg_id or "").strip().lower()
    if tid and tid in ch_map:
        return ch_map[tid]
    name_map = _epg_data.get("name_map") or {}
    if name:
        nkey = _norm_channel_name(name)
        if nkey:
            mapped = name_map.get(nkey) or name_map.get(nkey.replace(" ", ""))
            if mapped and mapped in ch_map:
                return ch_map[mapped]
    return []


def lookup_now_next(tvg_id: str = "", name: str = "", now_ts: Optional[float] = None) -> Dict[str, Any]:
    """Return {'now': ..., 'next': ...} immediately from memory cache (never blocks on network)."""
    now = float(now_ts if now_ts is not None else time.time())
    with _lock:
        if not _loaded_from_disk:
            _load_disk_cache_locked()
        slots = _lookup_slots_locked(tvg_id, name)
        if not slots:
            return {"now": None, "next": None}
        now_slot = None
        next_slot = None
        for slot in slots:
            st = int(slot[0])
            en = int(slot[1])
            if st <= now < en:
                fmt = _format_slot(slot, now, is_now=True)
                if fmt.get("title"):
                    now_slot = fmt
            elif st >= now and next_slot is None:
                fmt = _format_slot(slot, now, is_now=False)
                if fmt.get("title"):
                    next_slot = fmt
                    if now_slot is not None:
                        break
        return {"now": now_slot, "next": next_slot}


def lookup_schedule(tvg_id: str = "", name: str = "", now_ts: Optional[float] = None, limit: int = 8) -> List[Dict[str, Any]]:
    """Return active and upcoming EPG slots from memory cache."""
    now = float(now_ts if now_ts is not None else time.time())
    with _lock:
        if not _loaded_from_disk:
            _load_disk_cache_locked()
        slots = _lookup_slots_locked(tvg_id, name)
        out: List[Dict[str, Any]] = []
        for slot in slots:
            st, en = int(slot[0]), int(slot[1])
            if en <= now:
                continue
            item = _format_slot(slot, now, is_now=(st <= now < en))
            if not item.get("title"):
                continue
            item["is_now"] = bool(st <= now < en)
            out.append(item)
            if len(out) >= limit:
                break
        return out


def _decode_xtream_text(raw: str) -> str:
    txt = (raw or "").strip()
    if not txt:
        return ""
    try:
        decoded = base64.b64decode(txt, validate=True).decode("utf-8", errors="ignore").strip()
        if decoded:
            return decoded
    except Exception:
        pass
    return txt


def _fetch_short_epg_slots(host: str, user: str, pwd: str, sid: str, now_ts: float) -> List[List[Any]]:
    """Fetch upcoming & active EPG slots for one Xtream stream_id."""
    api_url = (
        f"{host.rstrip('/')}/player_api.php?"
        f"username={urllib.parse.quote(user)}&password={urllib.parse.quote(pwd)}"
        f"&action=get_short_epg&stream_id={sid}&limit=8"
    )
    req = urllib.request.Request(api_url, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"})
    slots: List[List[Any]] = []
    try:
        with safe_urlopen(req, timeout=5.5, context=_SSL_CTX) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        listings = payload.get("epg_listings") or []
        for item in listings:
            if not isinstance(item, dict):
                continue
            try:
                st = int(float(item.get("start_timestamp") or 0))
                en = int(float(item.get("stop_timestamp") or 0))
            except (TypeError, ValueError):
                continue
            if st <= 0 or en <= st or en < now_ts - 120:
                continue
            title = clean_epg_title(_decode_xtream_text(str(item.get("title") or "")), 90)
            if not title or _NO_PROG_RE.search(title):
                continue
            desc = clean_text(_decode_xtream_text(str(item.get("description") or "")), 160)
            slots.append([st, en, title, desc])
        slots.sort(key=lambda s: int(s[0]))
    except Exception:
        return []
    return slots


def get_epg_for_channel(url: str = "", tvg_id: str = "", name: str = "") -> Dict[str, Any]:
    """Lookup channel Now/Next EPG and upcoming schedule, falling back to Xtream get_short_epg."""
    ensure_epg_loaded()
    cached = lookup_now_next(tvg_id=tvg_id, name=name)
    if cached.get("now") or cached.get("next"):
        cached["schedule"] = lookup_schedule(tvg_id=tvg_id, name=name)
        return cached

    m = _XTREAM_STREAM_RE.match((url or "").strip())
    if not m:
        return {"now": None, "next": None, "schedule": []}
    host, user, pwd, sid = m.groups()
    cache_key = f"{urllib.parse.urlsplit(host).netloc}:{sid}"
    now = time.time()

    with _lock:
        hit = _short_epg_cache.get(cache_key)
        if hit and (now - hit[0]) < SHORT_EPG_TTL_SEC:
            return hit[1]

    slots = _fetch_short_epg_slots(host, user, pwd, sid, now)
    res: Dict[str, Any] = {"now": None, "next": None, "schedule": []}
    for slot in slots:
        st, en = int(slot[0]), int(slot[1])
        is_now = bool(st <= now < en)
        if is_now and res["now"] is None:
            res["now"] = _format_slot(slot, now, is_now=True)
        elif st >= now and res["next"] is None:
            res["next"] = _format_slot(slot, now, is_now=False)
        if en > now and len(res["schedule"]) < 8:
            item = _format_slot(slot, now, is_now=is_now)
            item["is_now"] = is_now
            res["schedule"].append(item)

    with _lock:
        if len(_short_epg_cache) > 120:
            _short_epg_cache.clear()
        _short_epg_cache[cache_key] = (now, res)
        if slots:
            ch_key = (tvg_id or "").strip().lower() or f"sid:{sid}"
            _epg_data.setdefault("channels", {})[ch_key] = slots
            nkey = _norm_channel_name(name)
            if nkey:
                _epg_data.setdefault("name_map", {}).setdefault(nkey, ch_key)
                ckey = nkey.replace(" ", "")
                if ckey:
                    _epg_data["name_map"].setdefault(ckey, ch_key)
    return res


def get_epg_status() -> Dict[str, Any]:
    """Return safe EPG cache status summary (without exposing stream credentials)."""
    with _lock:
        if not _loaded_from_disk:
            _load_disk_cache_locked()
        return {
            "channels_cached": len(_epg_data.get("channels") or {}),
            "name_aliases": len(_epg_data.get("name_map") or {}),
            "updated_at": int(_epg_data.get("updated_at") or 0),
            "sources": int(_epg_data.get("sources") or 0),
            "refreshing": bool(_refreshing),
            "last_error": _last_error,
        }
