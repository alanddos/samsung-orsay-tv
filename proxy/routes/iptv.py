"""IPTV Playlist (M3U/M3U8) Management Blueprint."""
import base64
import hashlib
import json
import os
import re
import ssl
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple
from flask import Blueprint, Response, jsonify, request

from core.config import background_disabled
from core.channel_health import (
    channel_id_for_url,
    health_registry,
    normalize_category,
    parse_quality_from_name,
    stream_tracker,
    viewers_active,
)
from core import catalog_db
from core.device_scope import device_from_request, resolve_device_id
from core.sanitize import clean_public_url, clean_text
from core.epg import (
    ensure_epg_loaded,
    get_epg_for_channel,
    get_epg_status,
    lookup_now_next,
    refresh_epg_sync,
    start_epg_refresh,
)
from core.iptv_profile import (
    add_favorite_channel,
    backfill_favorite_urls,
    clear_continue_watching,
    clear_favorites,
    clear_resumes,
    delete_continue_watching,
    delete_resume,
    fmt_watch_time,
    get_category_scores,
    get_completed,
    get_continue_watching,
    get_favorites_summary,
    get_hidden_cids,
    get_resumes,
    get_watch_map,
    get_watched_progress,
    hide_channel,
    is_favorite_channel,
    mark_continue_watching,
    record_category_access,
    remove_favorite_channel,
    save_resume,
    update_channel_meta,
)
from core.playlist_sync import (
    deduplicate_sources_list,
    get_sync_status,
    normalize_github_raw_url,
    start_sync_background,
    start_sync_scheduler,
    sync_playlists_now,
    update_sync_settings,
)

PLAYLISTS_DIR = Path(os.environ.get("PLAYLISTS_DIR", "/app/playlists"))
CACHE_DIR = PLAYLISTS_DIR / "_cache"
SOURCES_FILE = PLAYLISTS_DIR / "sources.json"

iptv_bp = Blueprint("iptv", __name__, url_prefix="/api/iptv")

_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')
_GH_BLOB_RE = re.compile(r'^https?://github\.com/([^/]+)/([^/]+)/blob/(.+)$')
_GIST_RE = re.compile(r'^https?://gist\.github\.com/([^/]+)/([0-9a-fA-F]+)(?:/.*)?$')


def _normalize_playlist_url(url: str) -> str:
    """Convert GitHub/Gist HTML and refs/heads URLs into canonical raw download URLs."""
    u = normalize_github_raw_url(url)
    m_gist = _GIST_RE.match(u)
    if m_gist:
        user, gist_id = m_gist.groups()
        return f"https://gist.githubusercontent.com/{user}/{gist_id}/raw"
    return u


def _cache_file_for_url(url: str) -> Path:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{digest}.m3u"


def _load_sources() -> List[Dict[str, str]]:
    """Load saved remote M3U sources from sources.json (auto-deduplicating URLs)."""
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    if not SOURCES_FILE.is_file():
        return []
    try:
        data = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        deduped, changed = deduplicate_sources_list(data)
        if changed:
            _save_sources(deduped)
        return deduped
    except Exception:
        return []


def _save_sources(sources: List[Dict[str, str]]) -> None:
    """Persist remote M3U sources to sources.json."""
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    SOURCES_FILE.write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")


def _parse_m3u(text: str, source_name: str, max_items: int = 6000, priority: int = 0) -> List[Dict[str, Any]]:
    """Parse M3U/M3U8 text into enriched channel dicts with category and quality."""
    channels: List[Dict[str, Any]] = []
    seen_urls: set = set()
    pending_name = ""
    pending_group = source_name
    pending_logo = ""
    pending_tvg_id = ""

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            attrs = dict(_ATTR_RE.findall(line))
            pending_group = clean_text(attrs.get("group-title") or source_name, 60, source_name)
            pending_logo = clean_public_url(attrs.get("tvg-logo") or "", 1000, ("http", "https"))
            pending_tvg_id = clean_text(attrs.get("tvg-id") or "", 80, "")
            comma_idx = line.find(",")
            pending_name = clean_text(line[comma_idx + 1:], 120, "Canal") if comma_idx != -1 else "Canal"
        elif line.startswith("#"):
            continue
        elif line.startswith("http://") or line.startswith("https://") or line.startswith("rtsp://"):
            stream_url = clean_public_url(line, 2000, ("http", "https", "rtsp"))
            if not stream_url:
                pending_name = ""
                pending_group = source_name
                pending_logo = ""
                pending_tvg_id = ""
                continue
            if stream_url in seen_urls:
                pending_name = ""
                pending_group = source_name
                pending_logo = ""
                pending_tvg_id = ""
                continue
            seen_urls.add(stream_url)
            b64_stream = base64.b64encode(stream_url.encode("utf-8")).decode("ascii")
            logo_proxy = ""
            if pending_logo:
                b64_logo = base64.b64encode(pending_logo.encode("utf-8")).decode("ascii")
                logo_proxy = f"/logo?b64={b64_logo}"
            cname = pending_name or "Canal"
            rec = health_registry.get_record(stream_url)
            probed_h = int(rec.get("height") or 0)
            qual_label, height = parse_quality_from_name(cname, probed_h, raw_group=pending_group)
            category = normalize_category(pending_group)
            health_status = rec.get("status") or "unknown"
            meta = catalog_db.extract_entry_metadata(cname, pending_group, stream_url)
            channels.append({
                "id": channel_id_for_url(stream_url),
                "name": cname,
                "kind": meta["kind"],
                "mediaType": meta["mediaType"],
                "audio": meta["audio"],
                "codec": meta["codec"],
                "year": meta["year"],
                "genre": meta["genre"],
                "group": category,
                "rawGroup": pending_group or "Geral",
                "quality": qual_label,
                "height": height,
                "health": health_status,
                "avgKbps": rec.get("avg_kbps") or 0,
                "stalls": rec.get("stalls") or 0,
                "ttfbMs": rec.get("ttfb_ms") or 0,
                "priority": priority,
                "logo": logo_proxy,
                "tvgId": pending_tvg_id,
                "url": stream_url,
                "streamPath": (
                    f"/stream.ts?b64={b64_stream}"
                    f"&name={urllib.parse.quote(cname)}"
                    f"&group={urllib.parse.quote(category)}"
                    + (f"&logo={urllib.parse.quote(logo_proxy)}" if logo_proxy else "")
                ),
            })
            pending_name = ""
            pending_group = source_name
            pending_logo = ""
            pending_tvg_id = ""
            if len(channels) >= max_items:
                break

    return channels


def _fetch_and_cache_remote(url: str, source_name: str, max_items: int = 1200) -> Tuple[List[Dict[str, str]], str]:
    """Stream-download remote M3U (handling large GitHub lists safely) and cache locally."""
    norm_url = _normalize_playlist_url(url)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    req = urllib.request.Request(norm_url, headers={"User-Agent": "Mozilla/5.0"})
    lines_buf: List[str] = ["#EXTM3U"]
    pending_ext = ""
    count = 0
    bytes_read = 0
    max_bytes = 16 * 1024 * 1024

    with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
        while bytes_read < max_bytes and count < max_items:
            raw_line = resp.readline(65536)
            if not raw_line:
                break
            bytes_read += len(raw_line)
            line = raw_line.decode("utf-8", errors="ignore").strip()
            if not line:
                continue
            if line.startswith("#EXTINF:"):
                pending_ext = line
            elif line.startswith("http://") or line.startswith("https://") or line.startswith("rtsp://"):
                if not pending_ext:
                    pending_ext = f"#EXTINF:-1 group-title=\"{source_name}\",Canal {count + 1}"
                lines_buf.append(pending_ext)
                lines_buf.append(line)
                pending_ext = ""
                count += 1

    text = "\n".join(lines_buf) + "\n"
    channels = _parse_m3u(text, source_name, max_items=max_items)
    if channels:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _cache_file_for_url(norm_url).write_text(text, encoding="utf-8")
    return channels, norm_url


_parse_cache_lock = threading.Lock()
_parsed_file_cache: Dict[str, Tuple[Tuple[int, int, int, str], List[Dict[str, Any]]]] = {}


def _is_vod_source(name: str, url: str) -> bool:
    txt = f"{name} {url}".lower()
    return any(tok in txt for tok in ("filmes", "series", "séries", "vod"))


def _parse_cached_file(path: Path, source_name: str, priority: int, max_items: int = 6000) -> List[Dict[str, Any]]:
    st = path.stat()
    sig = (int(st.st_mtime_ns), int(st.st_size), int(priority), source_name)
    pkey = str(path)
    with _parse_cache_lock:
        hit = _parsed_file_cache.get(pkey)
        if hit and hit[0] == sig:
            return hit[1]
    content = path.read_text(encoding="utf-8", errors="ignore")
    parsed = _parse_m3u(content, source_name, max_items=max_items, priority=priority)
    with _parse_cache_lock:
        _parsed_file_cache[pkey] = (sig, parsed)
    return parsed


_last_collect_stats: Dict[str, int] = {"duplicates_removed": 0}
_HEALTH_RANK = {"ok": 0, "unknown": 1, "unstable": 2, "bad": 3}


def _dedupe_channels(items: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Drop repeated stream URLs, keeping the best-ranked entry for each one."""
    best: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    removed = 0

    def rank(ch: Dict[str, Any]) -> Tuple[int, int, int]:
        return (
            int(ch.get("priority") or 0),
            _HEALTH_RANK.get(ch.get("health") or "unknown", 1),
            0 if ch.get("logo") else 1,
        )

    for ch in items:
        url = (ch.get("url") or "").strip()
        if not url:
            continue
        prev = best.get(url)
        if prev is None:
            best[url] = ch
            order.append(url)
            continue
        removed += 1
        if rank(ch) < rank(prev):
            best[url] = ch

    return [best[url] for url in order], removed


def _collect_all_channels() -> Tuple[List[Dict[str, Any]], List[str]]:
    """Collect channels across remote user sources and local .m3u playlists with RAM mtime cache."""
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    raw_items: List[Dict[str, Any]] = []
    errors: List[str] = []

    for src in _load_sources():
        raw_url = (src.get("url") or "").strip()
        name = (src.get("name") or "IPTV").strip()
        if not raw_url:
            continue
        norm_url = _normalize_playlist_url(raw_url)
        cache_path = _cache_file_for_url(norm_url)
        src_prio = 2 if _is_vod_source(name, norm_url) else 0
        try:
            if cache_path.is_file() and cache_path.stat().st_size > 20:
                raw_items.extend(_parse_cached_file(cache_path, name, priority=src_prio, max_items=6000))
            else:
                parsed, _ = _fetch_and_cache_remote(norm_url, name, max_items=6000)
                raw_items.extend(parsed)
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    local_files = sorted(
        PLAYLISTS_DIR.glob("*.m3u*"),
        key=lambda p: (1 if p.name == "br_gratis.m3u" else 0, p.name.lower()),
    )
    synced_org = CACHE_DIR / "iptv_org_br.m3u"
    for m3u_file in local_files:
        prio = 1 if m3u_file.name == "br_gratis.m3u" else 0
        src_file = synced_org if (m3u_file.name == "br_gratis.m3u" and synced_org.is_file() and synced_org.stat().st_size > 30) else m3u_file
        try:
            raw_items.extend(_parse_cached_file(src_file, m3u_file.stem, priority=prio, max_items=6000))
        except Exception as exc:
            errors.append(f"{m3u_file.name}: {exc}")

    raw_items, duplicates_removed = _dedupe_channels(raw_items)
    _last_collect_stats["duplicates_removed"] = duplicates_removed

    # Refresh volatile health/metrics on shallow copies in ~2ms without reparsing M3U files
    all_channels: List[Dict[str, Any]] = []
    for base_ch in raw_items:
        ch = dict(base_ch)
        rec = health_registry.get_record(ch["url"])
        if rec:
            ch["health"] = rec.get("status") or ch["health"]
            ch["avgKbps"] = rec.get("avg_kbps") or 0
            ch["stalls"] = rec.get("stalls") or 0
            ch["ttfbMs"] = rec.get("ttfb_ms") or 0
            probed_h = int(rec.get("height") or 0)
            if probed_h > 0:
                qual_label, height = parse_quality_from_name(ch["name"], probed_h)
                ch["quality"] = qual_label
                ch["height"] = height
        all_channels.append(ch)

    return all_channels, errors


def _catalog_enabled() -> bool:
    if os.environ.get("IPTV_CATALOG_DB", "1") == "0":
        return False
    try:
        return catalog_db.catalog_ready()
    except Exception:
        return False


def _catalog_write_enabled() -> bool:
    """True whenever SQLite catalog writes are allowed (even before first import)."""
    return os.environ.get("IPTV_CATALOG_DB", "1") != "0"


def _attach_epg_fields(ch: Dict[str, Any]) -> None:
    if "nowProgram" in ch:
        return
    epg = lookup_now_next(ch.get("tvgId") or "", ch.get("name") or "")
    now_epg = epg.get("now")
    next_epg = epg.get("next")
    ch["nowProgram"] = now_epg.get("title") if now_epg else ""
    ch["nowTimeRange"] = now_epg.get("time_range") if now_epg else ""
    ch["nextProgram"] = (
        f"{next_epg.get('title')} ({next_epg.get('start_hm')})"
        if next_epg and next_epg.get("title") else ""
    )
    ch["epgProgress"] = int(now_epg.get("progress_pct") or 0) if now_epg else 0


def _is_family_request() -> bool:
    try:
        from flask import g, has_request_context
        return bool(has_request_context() and getattr(g, "access_role", "") == "family")
    except Exception:
        return False


_VOD_CAT_WORDS = (
    "filme", "filmes", "série", "serie", "séries", "series", "vod", "on demand",
    "netflix", "amazon", "disney", "premiere", "crunchy", "paramount", "apple",
    "globoplay", "hbo", "max", "star plus", "turcas", "coreanas", "indianas",
    "novelas", "novela", "coletanea", "coletânea", "coletaneas", "coletâneas",
    "colecao", "coleção", "lancamento", "lançamento", "lancamentos", "lançamentos",
    "especial", "dorama", "malhacao", "malhação", "desenho", "saga",
)
_FOREIGN_CAT_WORDS = (
    "usa ", "mexico", "méxico", "colombia", "colômbia", "argentina", "latinos",
    "equador", "chile", "peru", "italia", "itália", "portugal",
    "estados unidos", "canada", "canadá",
)
_TOPIC_SYNONYMS = {
    "adulto": "adultos",
    "adultos": "adultos",
    "infantis": "infantil",
    "infantil": "infantil",
    "documentario": "documentarios",
    "documentarios": "documentarios",
    "radio": "radios",
    "radios": "radios",
    "radios fm": "radios",
    "esporte": "esportes",
    "esportes": "esportes",
    "noticia": "noticias",
    "noticias": "noticias",
    "disney plus": "disney",
    "discovery plus": "discovery",
    "apple tv plus": "apple",
    "apple plus": "apple",
    "star plus": "star",
    "paramount plus": "paramount",
}


def _category_topic_key(name: str) -> Tuple[str, str]:
    """Normalize a category name into (scope, topic) so renamed lists match watch history."""
    norm = unicodedata.normalize("NFKD", str(name or ""))
    plain = "".join(ch for ch in norm if not unicodedata.combining(ch)).lower()
    words = [w for w in re.sub(r"[^a-z0-9]+", " ", plain).split() if w]
    if not words:
        return ("live", "")
    scope = "live"
    if words[0] in ("series", "serie", "novela", "novelas"):
        scope = "series"
        words = words[1:]
    elif words[0] in ("filmes", "filme", "coletanea", "coletaneas", "lancamento", "lancamentos"):
        scope = "filmes"
        words = words[1:]
    else:
        while words and words[0] in ("z", "canais", "canal"):
            words = words[1:]
    while words and words[-1] in ("24h", "fm") and len(words) > 1:
        words = words[:-1]
    topic = " ".join(words).strip()
    if topic.endswith(" plus") and len(topic) > 5:
        topic = topic[:-5].strip()
    topic = _TOPIC_SYNONYMS.get(topic, topic)
    return (scope, topic)


def _build_ranked_categories(
    cat_counts: Dict[str, int],
    cat_watch: Dict[str, int],
    cat_scores: Dict[str, float],
    fav_count: int = 0,
    category_meta: Optional[Dict[str, Dict[str, str]]] = None,
) -> List[Dict[str, Any]]:
    """Sort categories by inherited watch usage first, then live BR -> foreign -> VOD -> radios."""
    cmeta = category_meta or {}
    topic_watch: Dict[Tuple[str, str], int] = {}
    for gname, wsec in cat_watch.items():
        tk = _category_topic_key(gname)
        if tk[1]:
            topic_watch[tk] = max(topic_watch.get(tk, 0), int(wsec or 0))
    topic_scores: Dict[Tuple[str, str], float] = {}
    for gname, sc in cat_scores.items():
        tk = _category_topic_key(gname)
        if tk[1]:
            topic_scores[tk] = max(topic_scores.get(tk, 0.0), float(sc or 0.0))

    active_topics = {
        _category_topic_key(str(k))
        for k, v in cat_counts.items()
        if int(v or 0) > 0 and _category_topic_key(str(k))[1]
    }
    filtered = [
        (str(k), int(v or 0))
        for k, v in cat_counts.items()
        if int(v or 0) > 0 or _category_topic_key(str(k)) not in active_topics
    ]

    def _infer_media_type(cname: str) -> str:
        info = cmeta.get(cname) or {}
        mt = str(info.get("mediaType") or "").strip().lower()
        if mt in ("live", "movie", "series", "radio"):
            return mt
        low = cname.strip().lower()
        if "radios" in low or "rádios" in low:
            return "radio"
        if low.startswith(("série", "serie", "novela", "dorama")):
            return "series"
        if low.startswith(("filme", "colet", "lanç", "lanc", "especial")):
            return "movie"
        return "live"

    def _sort_key(kv: Tuple[str, int]) -> Tuple[int, int, float, int, int, str]:
        cname, ccount = kv
        low = cname.strip().lower()
        tk = _category_topic_key(cname)
        exact_u = float(cat_watch.get(low, 0)) + float(cat_scores.get(low, 0.0))
        topic_u = float(topic_watch.get(tk, 0)) + float(topic_scores.get(tk, 0.0))
        usage = max(exact_u, topic_u)
        mt = _infer_media_type(cname)
        is_channel_group = low.startswith("canais")
        is_vod = (
            mt in ("movie", "series")
            or low.startswith(("filme", "série", "serie", "colet", "lanç", "lanc", "especial", "malha", "on demand"))
            or ((not is_channel_group) and mt != "live" and any(w in low for w in _VOD_CAT_WORDS))
        )
        is_premiere = (not is_channel_group) and ("premiere" in low)
        is_foreign = any(w in f" {low} " for w in _FOREIGN_CAT_WORDS)
        has_usage = 1 if usage > 0 else 0
        if mt == "radio" or "radios" in low or "rádios" in low:
            tier = 3
        elif is_vod:
            tier = 2
        elif is_foreign or is_premiere or low in ("filmes", "series", "séries"):
            tier = 1
        else:
            tier = 0
        has_items = 1 if ccount > 0 else 0
        eff_usage = usage + (0.5 if ("premiere" in low and usage > 0) else 0.0)
        return (-has_items, -has_usage, -eff_usage, tier, -ccount, low)

    out: List[Dict[str, Any]] = []
    if fav_count > 0:
        out.append({"name": "Favoritos", "count": fav_count, "mediaType": "all", "genre": "Favoritos"})
    for k, v in sorted(filtered, key=_sort_key):
        info = cmeta.get(k) or {}
        out.append({
            "name": k,
            "count": v,
            "mediaType": _infer_media_type(k),
            "genre": str(info.get("genre") or ""),
        })
    return out


def _sanitize_sources_for_client(sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Strip raw playlist URLs (which may contain provider credentials) for family sessions."""
    if not _is_family_request():
        return sources
    return [{k: v for k, v in s.items() if k != "url"} for s in sources if isinstance(s, dict)]


def _parse_channel_filter_args(args: Any) -> Dict[str, Any]:
    """Parse common quality and structured metadata filter query arguments."""
    media_type = (args.get("type") or args.get("media_type") or "").strip().lower()
    if media_type == "all":
        media_type = ""
    audio_filter = (args.get("audio") or "").strip().lower()
    if audio_filter == "all":
        audio_filter = ""
    codec_filter = (args.get("codec") or "").strip().lower()
    if not codec_filter and args.get("no_hevc") == "1":
        codec_filter = "no_hevc"
    try:
        min_rating = max(0.0, min(10.0, float(args.get("min_rating") or 0.0)))
    except (TypeError, ValueError):
        min_rating = 0.0
    sort_mode = (args.get("sort") or "").strip().lower()
    return {
        "hide_bad": args.get("hide_bad", "1") != "0",
        "hide_unstable": args.get("hide_unstable", "0") == "1",
        "quality": (args.get("qual") or "").strip().lower(),
        "media_type": media_type,
        "audio": audio_filter,
        "codec": codec_filter,
        "genre": (args.get("genre") or "").strip(),
        "year": (args.get("year") or "").strip(),
        "min_rating": min_rating,
        "sort": sort_mode,
        "has_epg": args.get("epg") == "1",
        "group_series": args.get("group_series") == "1",
    }


def _merged_sources_and_errors() -> Tuple[List[Dict[str, Any]], List[str]]:
    """Combine configured M3U sources with SQLite import stats and error messages."""
    db_sources = catalog_db.list_sources()
    errors = [
        f"{s.get('label') or s.get('source_key')}: {s.get('last_error')}"
        for s in db_sources if s.get("last_error")
    ]
    by_url = {
        _normalize_playlist_url(s.get("url") or ""): s
        for s in db_sources if s.get("url")
    }
    by_label = {s.get("label") or "": s for s in db_sources}
    sources: List[Dict[str, Any]] = []
    for s in _load_sources():
        item: Dict[str, Any] = dict(s)
        db_s = (
            by_url.get(_normalize_playlist_url(item.get("url") or ""))
            or by_label.get((item.get("name") or "").strip())
        )
        if db_s:
            item["raw_count"] = int(db_s.get("raw_count") or 0)
            item["imported_count"] = int(db_s.get("imported_count") or 0)
            item["last_import_at"] = int(db_s.get("last_import_at") or 0)
        sources.append(item)
    if not sources:
        sources = [
            {
                "name": s.get("label") or "",
                "url": s.get("url") or "",
                "raw_count": int(s.get("raw_count") or 0),
                "imported_count": int(s.get("imported_count") or 0),
            }
            for s in db_sources if s.get("url")
        ]
    return sources, errors


def _catalog_list_channels():
    """SQL-backed /channels implementation (same response contract as legacy)."""
    device_id = device_from_request(request)
    ensure_epg_loaded()
    watch_map = get_watch_map(device_id)
    favorite_cids = [
        cid for cid, _ in sorted(watch_map.items(), key=lambda kv: -kv[1]["watch_sec"])
    ]

    fargs = _parse_channel_filter_args(request.args)
    hide_bad = fargs["hide_bad"]
    hide_unstable = fargs["hide_unstable"]
    category_filter = (request.args.get("cat") or "").strip()
    quality_filter = fargs["quality"]
    health_filter = (request.args.get("health") or "").strip().lower()
    query = (request.args.get("q") or "").strip()
    media_type = fargs["media_type"]
    audio_filter = fargs["audio"]
    codec_filter = fargs["codec"]
    genre_filter = fargs["genre"]
    year_filter = fargs["year"]
    has_epg = fargs["has_epg"]
    allowed_health = (
        {s.strip() for s in health_filter.split(",") if s.strip()}
        if health_filter else set()
    )
    if "bad" in allowed_health:
        hide_bad = False

    try:
        limit = min(500, max(1, int(request.args.get("limit", "300") or 300)))
    except (TypeError, ValueError):
        limit = 300
    try:
        offset = max(0, int(request.args.get("offset", "0") or 0))
    except (TypeError, ValueError):
        offset = 0

    compact = request.args.get("compact") == "1"
    fast_path = compact or limit <= 10

    page = catalog_db.list_channels(
        category=category_filter,
        quality=quality_filter,
        query=query,
        hide_bad=hide_bad,
        hide_unstable=hide_unstable,
        allowed_health=allowed_health,
        favorite_cids=favorite_cids,
        limit=limit,
        offset=offset,
        fast_order=fast_path,
        skip_total=fast_path,
        media_type=media_type,
        audio=audio_filter,
        codec=codec_filter,
        genre=genre_filter,
        year=year_filter,
        min_rating=fargs["min_rating"],
        sort=fargs["sort"],
        has_epg=has_epg,
        group_series=fargs["group_series"],
    )

    if query and len(query) >= 2 and offset == 0 and page["channels"]:
        from core import xtream_series

        max_exp = 3 if category_filter else 1
        if xtream_series.expand_matching_stubs(page["channels"], query=query, max_expand=max_exp):
            page = catalog_db.list_channels(
                category=category_filter,
                quality=quality_filter,
                query=query,
                hide_bad=hide_bad,
                hide_unstable=hide_unstable,
                allowed_health=allowed_health,
                favorite_cids=favorite_cids,
                limit=limit,
                offset=offset,
                fast_order=fast_path,
                skip_total=fast_path,
                media_type=media_type,
                audio=audio_filter,
                codec=codec_filter,
                genre=genre_filter,
                year=year_filter,
                min_rating=fargs["min_rating"],
                sort=fargs["sort"],
                has_epg=has_epg,
                group_series=fargs["group_series"],
            )

    is_fav_filter = category_filter.lower() == "favoritos"
    for ch in page["channels"]:
        w_entry = watch_map.get(ch.get("id") or "")
        w_sec = int(w_entry.get("watch_sec") or 0) if w_entry else 0
        ch["watchSec"] = w_sec
        ch["watchLabel"] = fmt_watch_time(w_sec) if w_sec > 0 else ""
        _attach_epg_fields(ch)

    if compact:
        # Lightweight path for category rails/pagination: skip facets, stats,
        # source lists and category scoring entirely.
        return jsonify({
            "channels": page["channels"],
            "total": page["total"],
            "offset": page["offset"],
            "has_more": page["has_more"],
        }), 200

    facets = catalog_db.facets(hide_bad=hide_bad, hide_unstable=hide_unstable)
    cat_counts: Dict[str, int] = dict(facets.get("categories") or {})
    qual_counts: Dict[str, int] = dict(facets.get("qualities") or {})
    fav_count = len(watch_map)

    # Category ordering uses the same watch-time + fallback logic as the legacy
    # in-memory implementation, but only over the (small) facets result.
    cat_watch: Dict[str, int] = {}
    if watch_map:
        fav_channels = catalog_db.get_channels_by_cids(list(watch_map.keys()))
        by_cid = {c.get("id"): c for c in fav_channels}
        for cid, entry in watch_map.items():
            ch = by_cid.get(cid)
            group = (ch or {}).get("group") or entry.get("group") or ""
            if group:
                cat_watch[group.strip().lower()] = cat_watch.get(group.strip().lower(), 0) + int(entry.get("watch_sec") or 0)
    cat_scores = get_category_scores(device_id)
    categories_list = _build_ranked_categories(
        cat_counts,
        cat_watch,
        cat_scores,
        fav_count=fav_count,
        category_meta=facets.get("category_meta"),
    )
    qual_order = ["4K", "1080p", "720p", "480p", "SD", "Auto"]
    qualities_list = [
        {"name": qn, "count": qual_counts[qn]}
        for qn in qual_order if qual_counts.get(qn)
    ]

    db_stats = catalog_db.stats()
    summary = health_registry.get_summary()
    sources, errors = _merged_sources_and_errors()

    response_total = page["total"]
    has_extra_meta = any((media_type, audio_filter, codec_filter, genre_filter, year_filter, has_epg))
    if not query and quality_filter in ("", "todas") and not has_extra_meta:
        if not category_filter or category_filter.lower() == "todas":
            response_total = sum(int(v) for v in cat_counts.values())

    if _is_family_request():
        hidden_cids = get_hidden_cids(device_id)
        if hidden_cids and page.get("channels"):
            page["channels"] = [c for c in page["channels"] if (c.get("id") or "") not in hidden_cids]

    return jsonify({
        "channels": page["channels"],
        "total": response_total,
        "offset": page["offset"],
        "has_more": page["has_more"],
        "favorites_count": fav_count,
        "categories": categories_list,
        "qualities": qualities_list,
        "filters": {
            "media_types": facets.get("media_types") or {},
            "audio": facets.get("audio") or {},
            "codecs": facets.get("codecs") or {},
            "genres": facets.get("genres") or {},
            "years": facets.get("years") or {},
        },
        "epg": get_epg_status(),
        "stats": {
            "raw_total": db_stats["raw_total"],
            "duplicates_removed": db_stats["duplicates_removed"],
            "hidden_bad": db_stats["hidden_bad"],
            "unstable": db_stats["unstable"],
            "ok": db_stats["ok"],
            "source_raw_total": db_stats.get("source_raw_total", 0),
            "source_imported_total": db_stats.get("source_imported_total", 0),
            "iptv_version": summary["iptv_version"],
            "cleanup": summary["cleanup"],
        },
        "sources": _sanitize_sources_for_client(sources),
        "errors": errors,
    }), 200


@iptv_bp.route("/categories", methods=["GET"])
def iptv_categories():
    """Lightweight category list for the TV home screen (uses cached facets)."""
    fargs = _parse_channel_filter_args(request.args)
    hide_bad = fargs["hide_bad"]
    hide_unstable = fargs["hide_unstable"]
    req_type = fargs["media_type"]
    qual_f = fargs["quality"]
    audio_f = fargs["audio"]
    codec_f = fargs["codec"]
    genre_f = fargs["genre"]
    year_f = fargs["year"]
    has_epg = fargs["has_epg"]
    hide_empty = request.args.get("hide_empty", "0") == "1"
    has_meta_filter = any((
        qual_f and qual_f != "todas",
        audio_f,
        codec_f,
        genre_f,
        year_f,
        has_epg,
    ))

    category_meta: Dict[str, Dict[str, str]] = {}
    if not _catalog_enabled():
        ensure_epg_loaded()
        all_channels, _ = _collect_all_channels()
        counts: Dict[str, int] = {}
        for ch in all_channels:
            g = ch.get("group") or "Outros"
            counts[g] = counts.get(g, 0) + 1
        cats = [{"name": k, "count": v} for k, v in counts.items()]
    else:
        facets = catalog_db.facets(hide_bad=hide_bad, hide_unstable=hide_unstable)
        category_meta = facets.get("category_meta") or {}
        if has_meta_filter:
            cat_counts_map = catalog_db.filtered_category_counts(
                hide_bad=hide_bad,
                hide_unstable=hide_unstable,
                quality=qual_f,
                audio=audio_f,
                codec=codec_f,
                genre=genre_f,
                year=year_f,
                has_epg=has_epg,
            )
            cats = [
                {"name": str(k), "count": int(v)}
                for k, v in cat_counts_map.items()
                if int(v) > 0
            ]
        else:
            cats = [
                {"name": str(k), "count": int(v)}
                for k, v in (facets.get("categories") or {}).items()
            ]
    device_id = device_from_request(request)
    watch_map = get_watch_map(device_id)
    cat_watch: Dict[str, int] = {}
    for entry in watch_map.values():
        g = entry.get("group") or ""
        if g:
            gkey = g.strip().lower()
            cat_watch[gkey] = cat_watch.get(gkey, 0) + int(entry.get("watch_sec") or 0)
    cat_scores = get_category_scores(device_id)
    cat_map = {str(c.get("name") or ""): int(c.get("count") or 0) for c in cats if c.get("name")}
    fav_count = len(watch_map)
    if fav_count > 0 and _catalog_enabled() and (has_meta_filter or req_type in ("live", "movie", "series", "radio")):
        fav_count = int(
            catalog_db.list_channels(
                category="Favoritos",
                favorite_cids=list(watch_map.keys()),
                limit=1,
                hide_bad=hide_bad,
                hide_unstable=hide_unstable,
                quality=qual_f,
                media_type=req_type if req_type in ("live", "movie", "series", "radio") else "",
                audio=audio_f,
                codec=codec_f,
                genre=genre_f,
                year=year_f,
                has_epg=has_epg,
                include_fallbacks=False,
            ).get("total")
            or 0
        )
    ranked = _build_ranked_categories(
        cat_map,
        cat_watch,
        cat_scores,
        fav_count=fav_count,
        category_meta=category_meta,
    )
    if req_type in ("live", "movie", "series", "radio"):
        ranked = [c for c in ranked if c.get("mediaType") in (req_type, "all")]
    if hide_empty or has_meta_filter:
        ranked = [c for c in ranked if int(c.get("count") or 0) > 0]
    return jsonify({"categories": ranked}), 200


@iptv_bp.route("/filters", methods=["GET"])
def iptv_filters():
    """Return available structured metadata facet counts (scoped to active filters when passed)."""
    if not _catalog_enabled():
        return jsonify({"media_types": {}, "qualities": {}, "audio": {}, "codecs": {}, "genres": {}, "years": {}}), 200
    fargs = _parse_channel_filter_args(request.args)
    only_facet = (request.args.get("facet") or "").strip().lower()
    cat = (request.args.get("cat") or "").strip()
    facets = catalog_db.scoped_facets(
        hide_bad=fargs["hide_bad"],
        hide_unstable=fargs["hide_unstable"],
        category=cat,
        media_type=fargs["media_type"],
        quality=fargs["quality"],
        audio=fargs["audio"],
        codec=fargs["codec"],
        genre=fargs["genre"],
        year=fargs["year"],
        min_rating=fargs["min_rating"],
        has_epg=fargs["has_epg"],
        only_facet=only_facet,
    )
    return jsonify({
        "media_types": facets.get("media_types") or {},
        "qualities": facets.get("qualities") or {},
        "audio": facets.get("audio") or {},
        "codecs": facets.get("codecs") or {},
        "genres": facets.get("genres") or {},
        "years": facets.get("years") or {},
        "ratings": facets.get("ratings") or {},
    }), 200


@iptv_bp.route("/summary", methods=["GET"])
def iptv_summary():
    """Lightweight catalog/source summary for admin dashboards & TV settings without scanning channel rows."""
    device_id = device_from_request(request)
    watch_map = get_watch_map(device_id)
    fav_count = len(watch_map)
    epg_stat = get_epg_status()
    summary = health_registry.get_summary()
    if _catalog_enabled():
        db_stats = catalog_db.summary_for_api()
        sources, errors = _merged_sources_and_errors()
        return jsonify({
            "total": int(db_stats.get("raw_total") or 0),
            "favorites_count": fav_count,
            "epg": epg_stat,
            "stats": {
                "raw_total": int(db_stats.get("raw_total") or 0),
                "duplicates_removed": int(db_stats.get("duplicates_removed") or 0),
                "source_raw_total": int(db_stats.get("source_raw_total") or 0),
                "source_imported_total": int(db_stats.get("source_imported_total") or 0),
                "hidden_bad": int(db_stats.get("hidden_bad") or 0),
                "unstable": int(db_stats.get("unstable") or 0),
                "ok": int(db_stats.get("ok") or 0),
                "unknown": int(db_stats.get("unknown") or 0),
                "iptv_version": summary["iptv_version"],
                "cleanup": summary["cleanup"],
            },
            "sources": _sanitize_sources_for_client(sources),
            "errors": errors,
        }), 200

    all_channels, errors = _collect_all_channels()
    return jsonify({
        "total": len(all_channels),
        "favorites_count": fav_count,
        "epg": epg_stat,
        "stats": {
            "raw_total": len(all_channels),
            "duplicates_removed": _last_collect_stats.get("duplicates_removed", 0),
            "hidden_bad": 0,
            "unstable": 0,
            "ok": 0,
            "iptv_version": summary["iptv_version"],
            "cleanup": summary["cleanup"],
        },
        "sources": _sanitize_sources_for_client(_load_sources()),
        "errors": errors,
    }), 200


@iptv_bp.route("/channels", methods=["GET"])
def list_channels():
    """Return channels filtered by category, quality, search query, and health qualification."""
    if _catalog_enabled():
        return _catalog_list_channels()
    device_id = device_from_request(request)
    ensure_epg_loaded()
    all_channels, errors = _collect_all_channels()
    watch_map = get_watch_map(device_id)

    hide_bad = request.args.get("hide_bad", "1") != "0"
    hide_unstable = request.args.get("hide_unstable", "0") == "1"
    category_filter = (request.args.get("cat") or "").strip()
    quality_filter = (request.args.get("qual") or "").strip().lower()
    health_filter = (request.args.get("health") or "").strip().lower()
    query = (request.args.get("q") or "").strip().lower()
    allowed_health = {s.strip() for s in health_filter.split(",") if s.strip()} if health_filter else set()
    if "bad" in allowed_health:
        hide_bad = False

    hidden_bad = 0
    unstable_count = 0
    ok_count = 0
    visible_base: List[Dict[str, Any]] = []

    def _attach_epg(ch: Dict[str, Any]) -> None:
        if "nowProgram" in ch:
            return
        epg = lookup_now_next(ch.get("tvgId") or "", ch.get("name") or "")
        now_epg = epg.get("now")
        next_epg = epg.get("next")
        ch["nowProgram"] = now_epg.get("title") if now_epg else ""
        ch["nowTimeRange"] = now_epg.get("time_range") if now_epg else ""
        ch["nextProgram"] = (
            f"{next_epg.get('title')} ({next_epg.get('start_hm')})"
            if next_epg and next_epg.get("title") else ""
        )
        ch["epgProgress"] = int(now_epg.get("progress_pct") or 0) if now_epg else 0

    cat_watch: Dict[str, int] = {}
    for ch in all_channels:
        h = ch["health"]
        if h == "bad":
            hidden_bad += 1
            if hide_bad:
                continue
        elif h == "unstable":
            unstable_count += 1
            if hide_unstable:
                continue
        elif h == "ok":
            ok_count += 1
        w_entry = watch_map.get(ch["id"])
        w_sec = int(w_entry.get("watch_sec") or 0) if w_entry else 0
        ch["watchSec"] = w_sec
        ch["watchLabel"] = fmt_watch_time(w_sec) if w_sec > 0 else ""
        if w_sec > 0:
            gkey = ch["group"].strip().lower()
            cat_watch[gkey] = cat_watch.get(gkey, 0) + w_sec
        visible_base.append(ch)

    # Category & quality facets derived from active non-bad channels
    cat_counts: Dict[str, int] = {}
    qual_counts: Dict[str, int] = {}
    fav_count = 0
    for ch in visible_base:
        if ch.get("watchSec", 0) > 0:
            fav_count += 1
        cat_counts[ch["group"]] = cat_counts.get(ch["group"], 0) + 1
        qual_counts[ch["quality"]] = qual_counts.get(ch["quality"], 0) + 1

    filtered = visible_base
    is_fav_filter = category_filter.lower() == "favoritos"
    if category_filter and category_filter.lower() != "todas":
        if is_fav_filter:
            filtered = [c for c in filtered if c.get("watchSec", 0) > 0]
        else:
            cf = category_filter.lower()
            filtered = [c for c in filtered if c["group"].lower() == cf]

    if quality_filter and quality_filter != "todas":
        if quality_filter == "estaveis":
            filtered = [c for c in filtered if c["health"] in ("ok", "unknown")]
        elif quality_filter == "hd":
            filtered = [c for c in filtered if c["quality"] in ("4K", "1080p", "720p")]
        else:
            filtered = [c for c in filtered if c["quality"].lower() == quality_filter]

    if allowed_health:
        filtered = [c for c in filtered if c["health"] in allowed_health]

    if query:
        matched_q: List[Dict[str, Any]] = []
        for c in filtered:
            if (
                query in c["name"].lower()
                or query in c["group"].lower()
                or query in c["quality"].lower()
            ):
                matched_q.append(c)
            else:
                _attach_epg(c)
                if query in (c.get("nowProgram") or "").lower():
                    matched_q.append(c)
        filtered = matched_q

    # When reviewing unstable/bad specifically, prioritize unstable first;
    # in Favoritos, rank by cumulative playback time DESC; otherwise ok > unknown > unstable
    if is_fav_filter:
        health_rank = {"ok": 0, "unknown": 1, "unstable": 2, "bad": 3}
        filtered.sort(key=lambda c: (-c.get("watchSec", 0), health_rank.get(c["health"], 1), c["priority"]))
    elif allowed_health and "unstable" in allowed_health:
        review_rank = {"unstable": 0, "bad": 1, "unknown": 2, "ok": 3}
        filtered.sort(key=lambda c: (review_rank.get(c["health"], 2), c["priority"]))
    else:
        health_rank = {"ok": 0, "unknown": 1, "unstable": 2, "bad": 3}
        # Most-watched channels first within each category, then stable/live over the rest
        filtered.sort(key=lambda c: (-c.get("watchSec", 0), c["priority"], health_rank.get(c["health"], 1)))

    if category_filter and not is_fav_filter and category_filter.lower() != "todas" and not query:
        record_category_access(category_filter, 1.0, device_id=device_id)

    cat_scores = get_category_scores(device_id)
    # Most-watched categories first; Premiere/live TV act as the fallback ordering
    # until enough watch time is recorded.
    def _cat_sort_key(kv: Tuple[str, int]) -> Tuple[int, float, int, int, str]:
        cname, ccount = kv
        low = cname.strip().lower()
        usage = float(cat_watch.get(cname.strip().lower(), 0)) + cat_scores.get(low, 0.0)
        is_premiere = 1 if "premiere" in low else 0
        has_usage = 1 if usage > 0 else 0
        if "radios" in low or "rádios" in low:
            base_tier = 3
        elif low in ("filmes", "series", "séries"):
            base_tier = 2
        elif is_premiere:
            base_tier = 0
        elif any(k in low for k in ("globo", "abertos", "sportv", "espn", "brasileir", "esportes", "discovery", "telecine", "hbo", "record", "sbt", "band", "notic", "disney", "ufc", "nba", "champions", "prime")):
            base_tier = 1
        else:
            base_tier = 2
        # Order: categories with watch time first (highest first), then fallback tier, count desc
        pinned = 1 if has_usage else 0
        has_items = 1 if int(ccount or 0) > 0 else 0
        eff_usage = usage + (0.5 if (is_premiere and usage > 0) else 0.0)
        return (-has_items, -pinned, -eff_usage, base_tier, -ccount, low)

    try:
        limit = min(500, max(1, int(request.args.get("limit", "300") or 300)))
    except (TypeError, ValueError):
        limit = 300
    try:
        offset = max(0, int(request.args.get("offset", "0") or 0))
    except (TypeError, ValueError):
        offset = 0
    categories_list: List[Dict[str, Any]] = []
    if fav_count > 0:
        categories_list.append({"name": "Favoritos", "count": fav_count})
    categories_list.extend([
        {"name": k, "count": v}
        for k, v in sorted(cat_counts.items(), key=_cat_sort_key)
    ])
    qual_order = ["4K", "1080p", "720p", "480p", "SD", "Auto"]
    qualities_list = [
        {"name": qn, "count": qual_counts[qn]}
        for qn in qual_order if qual_counts.get(qn)
    ]

    summary = health_registry.get_summary()
    epg_stat = get_epg_status()
    page_items = filtered[offset : offset + limit]
    if _is_family_request():
        hidden_cids = get_hidden_cids(device_id)
        if hidden_cids:
            page_items = [ch for ch in page_items if (ch.get("id") or "") not in hidden_cids]
    for ch in page_items:
        _attach_epg(ch)
    return jsonify({
        "channels": page_items,
        "total": len(filtered),
        "offset": offset,
        "has_more": (offset + len(page_items)) < len(filtered),
        "favorites_count": fav_count,
        "categories": categories_list,
        "qualities": qualities_list,
        "epg": epg_stat,
        "stats": {
            "raw_total": len(all_channels),
            "duplicates_removed": _last_collect_stats.get("duplicates_removed", 0),
            "hidden_bad": hidden_bad,
            "unstable": unstable_count,
            "ok": ok_count,
            "iptv_version": summary["iptv_version"],
            "cleanup": summary["cleanup"],
        },
        "sources": _sanitize_sources_for_client(_load_sources()),
        "errors": errors,
    }), 200


@iptv_bp.route("/series", methods=["GET"])
def list_series_shows():
    """Distinct show names (and episode counts) for a series category."""
    category_filter = (request.args.get("cat") or "").strip()
    if not category_filter:
        return jsonify({"shows": [], "total": 0}), 200
    try:
        limit = min(500, max(0, int(request.args.get("limit", "0") or 0)))
    except (TypeError, ValueError):
        limit = 0
    if _catalog_enabled():
        qual = (request.args.get("qual") or "").strip().lower()
        audio = (request.args.get("audio") or "").strip().lower()
        codec = "no_hevc" if request.args.get("no_hevc") == "1" else (request.args.get("codec") or "").strip().lower()
        genre = (request.args.get("genre") or "").strip()
        year = (request.args.get("year") or "").strip()
        try:
            min_rating = max(0.0, min(10.0, float(request.args.get("min_rating") or 0.0)))
        except (TypeError, ValueError):
            min_rating = 0.0
        sort_mode = (request.args.get("sort") or "").strip().lower()
        hide_bad = request.args.get("hide_bad", "1") != "0"
        result = catalog_db.list_series(
            category_filter,
            limit=limit,
            quality=qual,
            audio=audio,
            codec=codec,
            genre=genre,
            year=year,
            min_rating=min_rating,
            sort=sort_mode,
            hide_bad=hide_bad,
        )
        return jsonify(result), 200
    all_channels, _errors = _collect_all_channels()
    hide_bad = request.args.get("hide_bad", "1") != "0"
    genre_f = (request.args.get("genre") or "").strip().lower()
    year_f = (request.args.get("year") or "").strip().lower()
    cf = category_filter.lower()
    shows_map: Dict[str, Dict[str, Any]] = {}
    for ch in all_channels:
        if hide_bad and ch.get("health") == "bad":
            continue
        if (ch.get("group") or "").lower() != cf:
            continue
        if genre_f and (ch.get("genre") or "").strip().lower() != genre_f:
            continue
        if year_f and not catalog_db._channel_matches_meta(ch, year=year_f):
            continue
        key = catalog_db.series_show_key(ch.get("name") or "")
        if not key:
            continue
        item = shows_map.get(key)
        if item is None:
            shows_map[key] = {
                "title": key,
                "count": 1,
                "logo": ch.get("logo") or "",
            }
        else:
            item["count"] += 1
            if not item["logo"] and ch.get("logo"):
                item["logo"] = ch["logo"]
    shows = sorted(
        shows_map.values(),
        key=lambda s: (-int(s.get("count") or 0), catalog_db.norm_text(s.get("title") or "")),
    )
    return jsonify({
        "shows": shows[:limit] if limit > 0 else shows,
        "total": len(shows),
    }), 200


@iptv_bp.route("/details", methods=["GET"])
def iptv_item_details():
    """Return cached or on-demand TMDB/Xtream metadata (plot, rating, duration, trailer, backdrop)."""
    item_id = (request.args.get("id") or "").strip()
    show_title = (request.args.get("show") or "").strip()
    kind = (request.args.get("kind") or "").strip().lower()
    category = (request.args.get("cat") or "").strip()
    allow_iptv_fetch = request.args.get("preview") != "1"
    if not item_id and not show_title:
        return jsonify({"ok": False, "error": "Informe id ou show"}), 400
    if not _catalog_enabled():
        return jsonify({"ok": True, "found": False, "id": item_id, "title": show_title, "kind": kind}), 200
    from core import xtream_series

    data = xtream_series.get_or_fetch_item_details(
        item_id=item_id,
        show_title=show_title,
        kind=kind,
        category=category,
        allow_iptv_fetch=allow_iptv_fetch,
    )
    if data.get("kind") == "live" and item_id:
        rows = catalog_db.get_channels_by_cids([item_id], include_fallbacks=False)
        if rows:
            ensure_epg_loaded()
            _attach_epg_fields(rows[0])
            data["nowProgram"] = rows[0].get("nowProgram") or ""
            data["nextProgram"] = rows[0].get("nextProgram") or ""
            data["nowTimeRange"] = rows[0].get("nowTimeRange") or ""
            data["epgProgress"] = rows[0].get("epgProgress") or 0
    return jsonify(data), 200


@iptv_bp.route("/similar", methods=["GET"])
def iptv_similar():
    """Recommend similar playable titles based on a show/movie or user watch history."""
    if not _catalog_enabled():
        return jsonify({"ok": True, "items": [], "seeds": []}), 200
    mode = (request.args.get("mode") or "").strip().lower()
    show_title = (request.args.get("show") or "").strip()
    item_id = (request.args.get("id") or "").strip()
    kind = (request.args.get("kind") or "").strip().lower()
    category = (request.args.get("cat") or "").strip()
    try:
        limit = min(30, max(1, int(request.args.get("limit", "12") or 12)))
    except (TypeError, ValueError):
        limit = 12

    seed_titles: List[str] = []
    seed_ids: List[str] = []
    exclude_titles: List[str] = []
    if mode == "home":
        device_id = device_from_request(request)
        watch_map = get_watch_map(device_id)
        completed_map = get_completed(device_id)
        ranked_watched = sorted(
            watch_map.items(),
            key=lambda kv: (-int(kv[1].get("watch_sec") or 0), -int(kv[1].get("last_watched") or kv[1].get("last_at") or 0)),
        )
        # Resolve watched IDs in bulk so live TV / radio watching never crowds out movie or series seeds.
        watched_cids = [str(cid) for cid, _e in ranked_watched[:60] if cid]
        ch_meta_map: Dict[str, Dict[str, Any]] = {}
        if watched_cids:
            for ch in catalog_db.get_channels_by_cids(watched_cids, include_fallbacks=False):
                if ch.get("id"):
                    ch_meta_map[str(ch["id"])] = ch
        seen_seed_norm: set = set()
        for cid, entry in ranked_watched:
            ch_row = ch_meta_map.get(str(cid))
            if ch_row:
                mt = str(ch_row.get("mediaType") or ch_row.get("kind") or "").lower()
                if mt in ("live", "radio"):
                    continue
            else:
                grp_l = catalog_db.norm_text(str(entry.get("group") or ""))
                if not any(k in grp_l for k in ("filme", "vod", "cinema", "lancamento", "serie", "novela", "anime", "dorama", "crunch", "netflix", "coletanea", "4k", "uhd")):
                    continue
            nm = str((ch_row.get("name") if ch_row else "") or entry.get("name") or "").strip()
            sk = catalog_db.series_show_key(nm) or nm
            nk = catalog_db._strip_mirror_prefix(catalog_db.norm_text(sk))
            if nk and nk not in seen_seed_norm:
                exclude_titles.append(sk)
                if len(seed_titles) < 6:
                    seed_titles.append(sk)
                    if cid:
                        seed_ids.append(str(cid))
                    seen_seed_norm.add(nk)
        for _ck, cent in (completed_map or {}).items():
            cnm = str((cent or {}).get("t") or (cent or {}).get("name") or "").strip()
            csk = catalog_db.series_show_key(cnm) or cnm
            if csk:
                exclude_titles.append(csk)
                cnk = catalog_db._strip_mirror_prefix(catalog_db.norm_text(csk))
                if cnk and cnk not in seen_seed_norm and len(seed_titles) < 6:
                    seed_titles.append(csk)
                    seen_seed_norm.add(cnk)
        if not seed_titles:
            return jsonify({"ok": True, "items": [], "seeds": []}), 200

    items = catalog_db.find_similar_items(
        show_title=show_title,
        item_id=item_id,
        kind=kind,
        category=category,
        seed_titles=seed_titles,
        seed_ids=seed_ids,
        exclude_titles=exclude_titles,
        limit=limit,
    )
    return jsonify({"ok": True, "items": items, "seeds": seed_titles or ([show_title] if show_title else [])}), 200


@iptv_bp.route("/playlist", methods=["POST"])
def add_playlist():
    """Save and immediately validate/cache an M3U playlist URL or raw M3U text."""
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    name = (payload.get("name") or "Minha Lista").strip()
    url = (payload.get("url") or "").strip()
    raw_text = (payload.get("content") or "").strip()

    if raw_text:
        if "#EXTINF" not in raw_text and "http" not in raw_text:
            return jsonify({"error": "Nenhum canal valido encontrado no conteudo M3U."}), 400
        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", name) or "lista"
        dest = PLAYLISTS_DIR / f"{safe_name}.m3u"
        PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
        dest.write_text(raw_text, encoding="utf-8")
        if _catalog_write_enabled():
            try:
                result = catalog_db.import_text(
                    raw_text,
                    name,
                    source_key=f"local:{safe_name}",
                    source_url=str(dest),
                    kind_hint="vod" if _is_vod_source(name, str(dest)) else "mixed",
                    priority=2 if _is_vod_source(name, str(dest)) else 0,
                )
            except Exception as exc:
                return jsonify({"error": f"Falha ao importar lista: {exc}"}), 400
            channels_found = int(result.get("raw_count") or 0)
        else:
            parsed = _parse_m3u(raw_text, name)
            channels_found = len(parsed)
        if not channels_found:
            return jsonify({"error": "Nenhum canal valido encontrado no conteudo M3U."}), 400
        ver = health_registry.bump_iptv_version(f"Lista {name} adicionada (+{channels_found} canais)")
        if _catalog_write_enabled():
            _schedule_post_import_warmup(probe_hosts=True)
        return jsonify({"ok": True, "saved_file": f"{safe_name}.m3u", "channels_found": channels_found, "iptv_version": ver}), 200

    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return jsonify({"error": "Informe uma URL http/https valida ou conteudo M3U"}), 400

    norm_url = _normalize_playlist_url(url)
    priority = 2 if _is_vod_source(name, norm_url) else 0
    if _catalog_write_enabled():
        try:
            result = catalog_db.import_url(
                norm_url,
                name,
                priority=priority,
                kind_hint="vod" if priority == 2 else "mixed",
                timeout=180.0,
            )
        except Exception as exc:
            return jsonify({"error": f"Falha ao baixar lista: {exc}"}), 400
        channels_found = int(result.get("raw_count") or 0)
        imported_count = int(result.get("owned") or 0)
    else:
        try:
            parsed, norm_url = _fetch_and_cache_remote(url, name)
        except Exception as exc:
            return jsonify({"error": f"Falha ao baixar lista: {exc}"}), 400
        if not parsed:
            return jsonify({"error": "Nenhum canal encontrado nessa URL (verifique se e um arquivo .m3u/.m3u8 direto)."}), 400
        channels_found = len(parsed)
        imported_count = len(parsed)

    if not channels_found:
        return jsonify({"error": "Nenhum canal encontrado nessa URL (verifique se e um arquivo .m3u/.m3u8 direto)."}), 400

    sources = [s for s in _load_sources() if _normalize_playlist_url(s.get("url") or "") != norm_url]
    sources.insert(0, {"name": name, "url": norm_url})
    _save_sources(sources)
    ver = health_registry.bump_iptv_version(f"Lista {name} atualizada (+{channels_found} canais)")
    # The catalog scheduler verifies new channels incrementally; a full-list
    # blocking cleanup here would freeze imports of 300k-entry lists.
    if _catalog_write_enabled():
        _schedule_post_import_warmup(probe_hosts=True)
    elif not _catalog_enabled():
        health_registry.start_background_cleanup(parsed, probe_resolution=False, queue_if_busy=True)
    return jsonify({
        "ok": True,
        "url": norm_url,
        "channels_found": channels_found,
        "imported_count": imported_count,
        "sources": sources,
        "iptv_version": ver,
    }), 200


@iptv_bp.route("/playlist/remove", methods=["POST"])
def remove_playlist():
    """Remove one saved remote M3U URL and its cache."""
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    url = _normalize_playlist_url((payload.get("url") or "").strip())
    sources = [s for s in _load_sources() if _normalize_playlist_url(s.get("url") or "") != url]
    _save_sources(sources)
    if url:
        cf = _cache_file_for_url(url)
        if cf.is_file():
            cf.unlink(missing_ok=True)
        if _catalog_enabled():
            try:
                catalog_db.remove_source(url)
            except Exception:
                pass
    ver = health_registry.bump_iptv_version("Lista removida")
    return jsonify({"ok": True, "sources": sources, "iptv_version": ver}), 200


@iptv_bp.route("/playlist/clear", methods=["POST", "DELETE"])
def clear_playlists():
    """Remove all saved remote M3U URLs and cached files."""
    _save_sources([])
    if CACHE_DIR.is_dir():
        for cf in CACHE_DIR.glob("*.m3u"):
            cf.unlink(missing_ok=True)
    if _catalog_enabled():
        try:
            catalog_db.clear_remote_sources()
        except Exception:
            pass
    ver = health_registry.bump_iptv_version("Listas limpas")
    return jsonify({"ok": True, "iptv_version": ver}), 200


@iptv_bp.route("/feedback", methods=["POST"])
def channel_feedback():
    """Record live TV playback or reviewer qualification event."""
    device_id = device_from_request(request)
    raw_dev = resolve_device_id(request)
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    evt = (payload.get("event") or "ok").strip().lower()
    raw_url = (payload.get("url") or "").strip()
    raw_cid = (payload.get("id") or "").strip()
    raw_name = (payload.get("name") or "").strip()
    if evt in ("stop", "ended"):
        stream_tracker.clear_viewer(device_id=raw_dev)
        return jsonify({"ok": True}), 200
    if _is_family_request() and evt in ("bad", "mark_bad", "error"):
        cid = raw_cid or (channel_id_for_url(raw_url) if raw_url else "")
        if not cid:
            return jsonify({"error": "Informe 'id' ou 'url' do canal"}), 400
        if evt == "mark_bad":
            hide_channel(cid, name=raw_name, device_id=device_id)
        return jsonify({"ok": True, "local_only": True}), 200
    rec = health_registry.record_feedback(
        url=raw_url,
        cid=raw_cid,
        name=raw_name,
        event=evt,
        kbps=float(payload.get("kbps") or 0),
        ttfb_ms=int(payload.get("ttfb_ms") or 0),
        height=int(payload.get("height") or 0),
        notify=bool(payload.get("notify", True)),
    )
    if not rec:
        return jsonify({"error": "Informe 'id' ou 'url' do canal"}), 400
    update_channel_meta(
        url=(payload.get("url") or rec.get("url") or "").strip(),
        name=(payload.get("name") or rec.get("name") or "").strip(),
        group=(payload.get("group") or rec.get("group") or "").strip(),
        device_id=device_id,
    )
    return jsonify({"ok": True, "record": rec, **health_registry.get_event_info()}), 200


def _resolve_b64_url(raw_url: str, raw_b64: str) -> str:
    u = (raw_url or "").strip()
    if not u and raw_b64:
        try:
            u = base64.b64decode(raw_b64.strip()).decode("utf-8", errors="ignore").strip()
        except Exception:
            u = ""
    return u


def _lookup_healthy_mirrors(names: List[str]) -> Dict[str, Dict[str, Any]]:
    """Resolve normalized channel/episode titles to healthy mirror entries."""
    if not names:
        return {}
    if _catalog_enabled():
        return catalog_db.find_mirrors_by_names(names)
    want_norms = {catalog_db.norm_text(n) for n in names if n}
    if not want_norms:
        return {}
    all_channels, _ = _collect_all_channels()
    out: Dict[str, Dict[str, Any]] = {}
    for cc in all_channels:
        nn = catalog_db.norm_text(cc.get("name") or "")
        if nn in want_norms and nn not in out:
            out[nn] = cc
    return out


@iptv_bp.route("/favorites", methods=["GET", "POST", "DELETE"])
def iptv_favorites():
    """List, add/toggle, or remove favorite IPTV channels."""
    device_id = device_from_request(request)
    if request.method == "POST":
        payload: Dict[str, Any] = request.get_json(silent=True) or {}
        url = _resolve_b64_url(payload.get("url") or "", payload.get("b64") or "")
        cid = (payload.get("cid") or payload.get("id") or "").strip()
        if not cid and url:
            cid = channel_id_for_url(url)
        if not cid:
            return jsonify({"error": "Informe 'cid', 'url' ou 'b64' do canal"}), 400
        action = (payload.get("action") or "add").strip().lower()
        if action == "toggle" and is_favorite_channel(cid=cid, url=url, device_id=device_id):
            remove_favorite_channel(cid, device_id=device_id)
            return jsonify({"ok": True, "is_favorite": False, "cid": cid}), 200
        entry = add_favorite_channel(
            url=url,
            cid=cid,
            name=(payload.get("name") or "").strip(),
            group=(payload.get("group") or "").strip(),
            logo=(payload.get("logo") or "").strip(),
            device_id=device_id,
        )
        if not entry:
            return jsonify({"error": "Nao foi possivel favoritar o canal"}), 400
        return jsonify({"ok": True, "is_favorite": True, "cid": entry.get("cid") or cid, "favorite": entry}), 200

    if request.method == "DELETE":
        if request.args.get("clear") == "1":
            clear_favorites(device_id=device_id)
            return jsonify({"ok": True, "favorites": [], "is_favorite": False}), 200
        payload = request.get_json(silent=True) or {}
        url = _resolve_b64_url(
            request.args.get("url") or payload.get("url") or "",
            request.args.get("b64") or payload.get("b64") or "",
        )
        cid = (request.args.get("cid") or payload.get("cid") or "").strip()
        if not cid and url:
            cid = channel_id_for_url(url)
        removed = remove_favorite_channel(cid, device_id=device_id)
        return jsonify({"ok": True, "removed": removed, "is_favorite": False, "cid": cid, "favorites": get_favorites_summary(device_id=device_id)}), 200

    limit = min(50, max(1, int(request.args.get("limit", "25") or 25)))
    favs = get_favorites_summary(limit=limit, device_id=device_id)
    # Enrich missing display names / live EPG and swap dead-host URLs to healthy mirrors
    if favs:
        ensure_epg_loaded()
        dead_hosts = set(catalog_db.get_dead_hosts()) if _catalog_enabled() else set()
        if _catalog_enabled():
            by_cid = {
                ch["id"]: ch
                for ch in catalog_db.get_channels_by_cids([f["cid"] for f in favs])
            }
        else:
            all_channels, _ = _collect_all_channels()
            by_cid = {c["id"]: c for c in all_channels}
        url_backfill: Dict[str, str] = {}
        mirror_names: List[str] = []
        for fav in favs:
            rt = (fav.get("resume_title") or "").strip()
            ch_cur = by_cid.get(fav["cid"])
            cur_host = (urllib.parse.urlsplit(fav.get("url") or "").hostname or "").lower()
            cur_dead = bool(cur_host and cur_host in dead_hosts)
            ch_host = (urllib.parse.urlsplit((ch_cur or {}).get("url") or "").hostname or "").lower()
            if rt or cur_dead or not ch_cur or (ch_host and ch_host in dead_hosts):
                cand_name = rt or (ch_cur.get("name") if ch_cur else "") or (fav.get("name") or "")
                if cand_name:
                    mirror_names.append(cand_name)
        mirrors_by_norm = _lookup_healthy_mirrors(mirror_names)
        active_favs: List[Dict[str, Any]] = []
        for fav in favs:
            resume_t = (fav.pop("resume_title", "") or "").strip()
            ch = by_cid.get(fav["cid"])
            cur_host = (urllib.parse.urlsplit(fav.get("url") or "").hostname or "").lower()
            cur_dead = bool(cur_host and cur_host in dead_hosts)
            ch_host = (urllib.parse.urlsplit((ch or {}).get("url") or "").hostname or "").lower()
            if ch and ch_host and ch_host in dead_hosts:
                alt = None
                for fb in (ch.get("fallbacks") or []):
                    fb_h = (urllib.parse.urlsplit(fb.get("url") or "").hostname or "").lower()
                    if fb_h and fb_h not in dead_hosts:
                        alt = fb
                        break
                ch = alt
            if resume_t or not ch:
                lookup_title = resume_t or (fav.get("name") or "")
                rnorm = catalog_db.norm_text(lookup_title)
                mirrored = mirrors_by_norm.get(rnorm) if rnorm else None
                if mirrored:
                    ch = mirrored
                    fav["cid"] = ch.get("id") or fav["cid"]
            if cur_dead and not ch:
                # Host is confirmed down and no healthy mirror exists; keep in profile
                # JSON, just omit the broken dead button from the live Home shelf.
                continue
            if ch:
                if ch.get("name"):
                    fav["name"] = ch["name"]
                if ch.get("group"):
                    fav["group"] = ch["group"]
                fav["tvgId"] = ch.get("tvgId") or ""
                fav["kind"] = ch.get("kind") or ""
                fav["groupKey"] = ch.get("groupKey") or ""
                fav["fallbacks"] = ch.get("fallbacks") or []
                fav["streamPath"] = ch.get("streamPath") or ""
                sp = ch.get("streamPath") or ""
                b64 = sp.split("b64=", 1)[1] if "b64=" in sp else ""
                if b64:
                    try:
                        url_backfill[fav["cid"]] = base64.b64decode(b64).decode("utf-8")
                    except Exception:
                        pass
            epg = lookup_now_next(fav.get("tvgId") or "", fav.get("name") or "")
            now_epg = epg.get("now")
            next_epg = epg.get("next")
            fav["nowProgram"] = now_epg["title"] if now_epg else ""
            fav["nowTimeRange"] = now_epg["time_range"] if now_epg else ""
            fav["nextProgram"] = (
                f"{next_epg.get('title')} ({next_epg.get('start_hm')})"
                if next_epg and next_epg.get("title") else ""
            )
            fav["epgProgress"] = int(now_epg.get("progress_pct") or 0) if now_epg else 0
            active_favs.append(fav)
        favs = active_favs
        backfill_favorite_urls(url_backfill, device_id=device_id)
    return jsonify({"favorites": favs, "total": len(favs)}), 200


@iptv_bp.route("/continue", methods=["GET", "DELETE"])
def iptv_continue():
    """Return or dismiss persistent Continue Watching items (series/animes + unfinished VOD)."""
    device_id = device_from_request(request)
    if request.method == "DELETE":
        if request.args.get("clear") == "1":
            return jsonify({"ok": True, "cleared": clear_continue_watching(device_id=device_id)}), 200
        payload = request.get_json(silent=True) or {}
        key = str(request.args.get("key") or payload.get("key") or "").strip()
        return jsonify({"ok": True, "removed": delete_continue_watching(key, device_id=device_id)}), 200

    limit = min(30, max(1, int(request.args.get("limit", "16") or 16)))
    items = get_continue_watching(limit=limit, device_id=device_id)
    if not items:
        return jsonify({"items": [], "total": 0}), 200

    use_cat = _catalog_enabled()
    dead_hosts = set(catalog_db.get_dead_hosts()) if use_cat else set()
    cids = [it["cid"] for it in items if it.get("cid")]
    if use_cat:
        by_cid = {ch["id"]: ch for ch in catalog_db.get_channels_by_cids(cids)} if cids else {}
    else:
        all_channels, _ = _collect_all_channels()
        by_cid = {c["id"]: c for c in all_channels}

    mirror_names: List[str] = []
    for it in items:
        ch_cur = by_cid.get(it.get("cid") or "")
        cur_host = (urllib.parse.urlsplit(it.get("url") or "").hostname or "").lower()
        ch_host = (urllib.parse.urlsplit((ch_cur or {}).get("url") or "").hostname or "").lower()
        if not ch_cur or (cur_host and cur_host in dead_hosts) or (ch_host and ch_host in dead_hosts):
            cand = it.get("ep_title") or it.get("show_title") or ""
            if cand:
                mirror_names.append(cand)
    mirrors_by_norm = _lookup_healthy_mirrors(mirror_names)

    rich_keys: List[str] = []
    for it in items:
        st = it.get("show_title") or it.get("ep_title") or ""
        rk = catalog_db.rich_meta_show_key(st)
        if rk:
            rich_keys.append(rk)
    rich_map = catalog_db.get_rich_meta_map(rich_keys) if (use_cat and rich_keys) else {}

    out: List[Dict[str, Any]] = []
    for it in items:
        ch = by_cid.get(it.get("cid") or "")
        ch_host = (urllib.parse.urlsplit((ch or {}).get("url") or "").hostname or "").lower()
        if ch and ch_host and ch_host in dead_hosts:
            alt = None
            for fb in (ch.get("fallbacks") or []):
                fb_h = (urllib.parse.urlsplit(fb.get("url") or "").hostname or "").lower()
                if fb_h and fb_h not in dead_hosts:
                    alt = fb
                    break
            ch = alt
        if not ch:
            rnorm = catalog_db.norm_text(it.get("ep_title") or it.get("show_title") or "")
            mir = mirrors_by_norm.get(rnorm) if rnorm else None
            if mir:
                ch = mir

        show_t = it.get("show_title") or it.get("ep_title") or ""
        rk = catalog_db.rich_meta_show_key(show_t)
        rm = rich_map.get(rk) or {}
        next_ep = None
        if use_cat and it.get("media_type") == "series" and it.get("finished"):
            next_ep = catalog_db.find_next_series_episode(
                show_t,
                it.get("ep_title") or "",
                preferred_group=(ch.get("group") if ch else "") or (it.get("group") or ""),
                preferred_url=(ch.get("url") if ch else "") or (it.get("url") or ""),
            )

        row: Dict[str, Any] = {
            "key": it.get("key") or "",
            "mediaType": it.get("media_type") or "series",
            "showTitle": show_t,
            "epTitle": it.get("ep_title") or show_t,
            "epSeason": int(it.get("ep_season") or 0),
            "epNum": int(it.get("ep_num") or 0),
            "cid": (ch.get("id") if ch else "") or (it.get("cid") or ""),
            "url": (ch.get("url") if ch else "") or (it.get("url") or ""),
            "group": (ch.get("group") if ch else "") or (it.get("group") or ""),
            "logo": (ch.get("logo") if ch else "") or (it.get("logo") or ""),
            "streamPath": (ch.get("streamPath") if ch else "") or "",
            "kind": (ch.get("kind") if ch else "") or "vod",
            "groupKey": (ch.get("groupKey") if ch else "") or "",
            "fallbacks": (ch.get("fallbacks") if ch else []) or [],
            "posSec": int(it.get("pos") or 0),
            "posLabel": it.get("pos_label") or "",
            "durSec": int(it.get("dur_sec") or 0),
            "durLabel": it.get("dur_label") or "",
            "pct": int(it.get("pct") or 0),
            "finished": bool(it.get("finished")),
            "watchLabel": it.get("watch_label") or "",
            "updatedAt": int(it.get("updated_at") or 0),
            "rating": rm.get("rating") or (ch.get("rating") if ch else 0) or 0,
            "year": rm.get("year") or (ch.get("year") if ch else 0) or 0,
            "tmdbGenre": rm.get("tmdbGenre") or (ch.get("tmdbGenre") if ch else "") or "",
            "richThumb": rm.get("richThumb") or (ch.get("richThumb") if ch else "") or "",
            "plot": rm.get("plot") or (ch.get("plot") if ch else "") or "",
            "episodesCount": rm.get("episodesCount") or (ch.get("episodesCount") if ch else 0) or 0,
        }
        if next_ep:
            row["nextEpisode"] = next_ep
        out.append(row)
    return jsonify({"items": out, "total": len(out)}), 200


@iptv_bp.route("/resume", methods=["GET", "POST", "DELETE"])
def iptv_resume():
    """Get, save, or delete VOD resume positions for the active device/account."""
    device_id = device_from_request(request)
    if request.method == "GET":
        return jsonify({
            "ok": True,
            "resumes": get_resumes(device_id),
            "completed": get_completed(device_id),
            "watched": get_watched_progress(device_id),
        }), 200
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    keys = payload.get("keys")
    if not isinstance(keys, list):
        single = str(payload.get("key") or request.args.get("key") or "").strip()
        keys = [single] if single else []
    action = str(payload.get("action") or "").strip().lower()
    if (request.method == "DELETE" and request.args.get("clear") == "1") or action == "clear":
        cleared = clear_resumes(device_id=device_id)
        return jsonify({"ok": True, "cleared": cleared}), 200
    if action == "touch":
        cw_entry = mark_continue_watching(
            title=str(payload.get("title") or ""),
            url=str(payload.get("url") or ""),
            cid=str(payload.get("cid") or ""),
            group=str(payload.get("group") or ""),
            logo=str(payload.get("logo") or ""),
            pos=float(payload.get("pos") or 0),
            duration=float(payload.get("duration") or 0),
            finished=False,
            media_type=str(payload.get("media_type") or ""),
            device_id=device_id,
        )
        return jsonify({"ok": True, "continue": cw_entry}), 200
    if action == "finish":
        removed = delete_resume(keys, device_id=device_id)
        cw_entry = mark_continue_watching(
            title=str(payload.get("title") or ""),
            url=str(payload.get("url") or ""),
            cid=str(payload.get("cid") or ""),
            group=str(payload.get("group") or ""),
            logo=str(payload.get("logo") or ""),
            pos=0,
            duration=float(payload.get("duration") or 0),
            finished=True,
            media_type=str(payload.get("media_type") or ""),
            device_id=device_id,
        )
        return jsonify({"ok": True, "removed": removed, "continue": cw_entry}), 200
    if request.method == "DELETE" or action == "delete":
        removed = delete_resume(keys, device_id=device_id)
        return jsonify({"ok": True, "removed": removed}), 200
    entry = save_resume(
        keys,
        pos=payload.get("pos") or 0,
        duration=payload.get("duration") or 0,
        title=str(payload.get("title") or ""),
        device_id=device_id,
        cid=str(payload.get("cid") or ""),
        url=str(payload.get("url") or ""),
        group=str(payload.get("group") or ""),
        logo=str(payload.get("logo") or ""),
        media_type=str(payload.get("media_type") or ""),
    )
    if entry:
        try:
            from flask import g
            tok = getattr(g, "access_token", None)
            raw_dev = resolve_device_id(request)
            if isinstance(tok, dict) or raw_dev != "default":
                stream_tracker.touch_viewer(
                    raw_dev or device_id,
                    account_id=str(tok.get("id") or "") if isinstance(tok, dict) else "",
                    account_name=str(tok.get("name") or "") if isinstance(tok, dict) else "",
                    device_id=raw_dev,
                    client="tv" if raw_dev.startswith("tv-") else ("web" if raw_dev.startswith("web-") else ""),
                    title=str(entry.get("t") or payload.get("title") or "VOD"),
                    kind="vod",
                    state="playing",
                    pos_sec=int(entry.get("p") or 0),
                    dur_sec=int(round(float(entry.get("d") or 0))),
                )
        except Exception:
            pass
    return jsonify({"ok": bool(entry), "entry": entry}), 200


@iptv_bp.route("/mirrors", methods=["GET"])
def iptv_mirrors():
    """Return cross-provider stream mirrors for an episode, movie, or live channel."""
    title = (request.args.get("title") or "").strip()
    cid = (request.args.get("id") or "").strip()
    raw_url = (request.args.get("url") or "").strip()
    b64 = (request.args.get("b64") or "").strip()
    kind = (request.args.get("kind") or "").strip().lower()
    try:
        limit = int(request.args.get("limit") or 16)
    except Exception:
        limit = 16
    limit = max(1, min(limit, 40))

    if not raw_url and b64:
        try:
            padded = b64 + "=" * (-len(b64) % 4)
            raw_url = base64.b64decode(padded.encode("ascii")).decode("utf-8", errors="ignore").strip()
        except Exception:
            raw_url = ""

    if not title and not cid and not raw_url:
        return jsonify({"mirrors": [], "total": 0, "currentProvider": ""}), 400

    mirrors: List[Dict[str, Any]] = []
    if _catalog_enabled():
        mirrors = catalog_db.find_item_mirrors(
            title,
            url=raw_url,
            cid=cid,
            kind=kind,
            limit=limit,
        )
    else:
        channels, _ = _collect_all_channels()
        req_live = kind == "live"
        ep_t = (9999, 9999) if req_live else catalog_db._episode_sort_tuple(title or "")
        is_ep = ep_t != (9999, 9999)
        target_key = catalog_db._mirror_core_key(title or "", is_episode=is_ep, is_live=req_live)
        seen = set()
        for ch in channels:
            cname = str(ch.get("name") or "")
            if not cname:
                continue
            if target_key:
                ckind = str(ch.get("kind") or "live").lower()
                if is_ep and (ckind != "vod" or catalog_db._episode_sort_tuple(cname) != ep_t):
                    continue
                if catalog_db._mirror_core_key(cname, is_episode=is_ep, is_live=req_live) != target_key:
                    continue
            cu = str(ch.get("url") or "").strip()
            if not cu or cu in seen:
                continue
            seen.add(cu)
            copy = dict(ch)
            copy["host"] = catalog_db._host_port(cu)[0]
            copy["provider"] = catalog_db.provider_label(cu)
            copy["isCurrent"] = bool((cid and ch.get("id") == cid) or (raw_url and cu == raw_url))
            mirrors.append(copy)
            if len(mirrors) >= limit:
                break

    if mirrors and _catalog_enabled():
        catalog_db.attach_rich_meta_to_channels(mirrors)

    cur_prov = catalog_db.provider_label(raw_url) if raw_url else ""
    if not cur_prov:
        for m in mirrors:
            if m.get("isCurrent") and m.get("provider"):
                cur_prov = str(m["provider"])
                break

    return jsonify(
        {
            "mirrors": mirrors,
            "total": len(mirrors),
            "currentProvider": cur_prov,
        }
    ), 200


@iptv_bp.route("/epg", methods=["GET"])
def iptv_epg_lookup():
    """Return Now/Next EPG info + upcoming schedule + favorite state for a channel."""
    url = _resolve_b64_url(request.args.get("url") or "", request.args.get("b64") or "")
    cid = (request.args.get("cid") or "").strip()
    if not cid and url:
        cid = channel_id_for_url(url)
    tvg_id = (request.args.get("tvg_id") or "").strip()
    name = (request.args.get("name") or "").strip()
    device_id = device_from_request(request)
    res = get_epg_for_channel(url=url, tvg_id=tvg_id, name=name)
    res["is_favorite"] = is_favorite_channel(cid=cid, url=url, device_id=device_id)
    res["cid"] = cid
    return jsonify({**res, "status": get_epg_status()}), 200


@iptv_bp.route("/epg/refresh", methods=["GET", "POST"])
def iptv_epg_refresh():
    """Inspect EPG cache status or trigger background/sync refresh."""
    if request.method == "GET":
        ensure_epg_loaded()
        return jsonify(get_epg_status()), 200
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    if request.args.get("sync") == "1" or payload.get("sync"):
        st = refresh_epg_sync(force=True)
        return jsonify({"ok": True, "mode": "sync", **st}), 200
    started = start_epg_refresh(force=True)
    return jsonify({"ok": True, "started": started, **get_epg_status()}), 200


@iptv_bp.route("/review-slow", methods=["GET", "POST"])
def review_slow_connections():
    """Inspect or trigger the Slow-Connection Reviewer service."""
    from core.slow_reviewer import CMD_FILE, STATUS_FILE, SlowConnectionReviewer
    import threading
    import time as _time

    def _read_status() -> Dict[str, Any]:
        try:
            if STATUS_FILE.is_file():
                data = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
                data["service_online"] = (int(_time.time()) - int(data.get("last_heartbeat") or 0)) <= 20
                return data
        except Exception:
            pass
        return {"service": "orsay-slow-reviewer", "service_online": False, "running": False}

    if request.method == "GET":
        return jsonify({"reviewer": _read_status(), "health": health_registry.get_summary()}), 200

    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    action = (payload.get("action") or "start").strip().lower()
    if action == "notify":
        summary = (payload.get("summary") or "Revisao de conexoes concluida").strip()
        recovered = int(payload.get("recovered") or 0)
        ver = health_registry.notify_iptv_summary(summary, bump_version=(recovered > 0))
        return jsonify({"ok": True, "iptv_version": ver}), 200

    scope = (payload.get("scope") or "slow_and_bad").strip().lower()
    st = _read_status()
    if st.get("service_online"):
        STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        CMD_FILE.write_text(json.dumps({"scope": scope, "ts": int(_time.time())}), encoding="utf-8")
        return jsonify({"ok": True, "dispatched": "orsay-slow-reviewer", "scope": scope, "reviewer": st}), 200

    # Fallback in-process trigger if standalone reviewer container is stopped
    def _bg() -> None:
        SlowConnectionReviewer(proxy_url="http://127.0.0.1:7833").run_pass(
            scope=scope, ignore_playback_pause=True
        )

    threading.Thread(target=_bg, daemon=True).start()
    return jsonify({"ok": True, "dispatched": "in_process_fallback", "scope": scope}), 200


@iptv_bp.route("/cleanup", methods=["GET", "POST"])
def cleanup_channels():
    """Inspect health summary or launch fast host-level + channel cleanup."""
    if request.method == "GET":
        out = health_registry.get_summary()
        if _catalog_enabled():
            out["host_health"] = catalog_db.get_host_health_summary()
        return jsonify(out), 200

    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    mode = (payload.get("mode") or "scan").strip().lower()
    if viewers_active() and not payload.get("force"):
        health_registry.cleanup_state["last_summary"] = "Limpeza pausada: ha espectadores ativos."
        return jsonify({
            "ok": False,
            "paused": True,
            **health_registry.get_summary(),
        }), 200
    if mode == "reset":
        health_registry.reset_qualifications()
        out = {"ok": True, **health_registry.get_summary()}
        if _catalog_enabled():
            out["host_health"] = catalog_db.get_host_health_summary()
        return jsonify(out), 200

    if _catalog_enabled():
        # Probe every distinct host first (~5-10s) so dead servers (404/timeout)
        # vanish across all 900k+ channels immediately, then scan live channels.
        try:
            batch = min(2000, max(50, int(payload.get("batch") or 600)))
        except (TypeError, ValueError):
            batch = 600
        rows = catalog_db.select_for_check(
            limit=batch, kinds=("live",), recheck_after=0
        )
        all_channels = [
            {"id": row["id"], "url": row.get("url") or "", "name": row.get("name") or ""}
            for row in rows
        ]
        pending = catalog_db.count_pending_check(kinds=("live",), recheck_after=0)

        def _host_then_channels():
            try:
                with health_registry._lock:
                    health_registry.cleanup_state["running"] = True
                    health_registry.cleanup_state["last_summary"] = "Verificando servidores IPTV..."
                hres = catalog_db.probe_all_hosts()
                summary = (
                    f"Servidores testados ({hres.get('hosts_checked', 0)}): "
                    f"{hres.get('hosts_ok', 0)} online, {hres.get('hosts_bad', 0)} fora do ar ocultados."
                )
                with health_registry._lock:
                    health_registry.cleanup_state["last_summary"] = summary
                    health_registry.iptv_version += 1
                    health_registry.iptv_event = summary
                    health_registry._event_cond.notify_all()
            except Exception:
                pass
            health_registry.start_background_cleanup(
                all_channels,
                probe_resolution=(mode == "scan_res"),
                queue_if_busy=True,
            )

        threading.Thread(target=_host_then_channels, daemon=True).start()
        return jsonify({
            "ok": True,
            "started": True,
            "batch": len(all_channels),
            "pending": pending,
            "host_health": catalog_db.get_host_health_summary(),
            **health_registry.get_summary(),
        }), 200

    all_channels, _ = _collect_all_channels()
    pending = len(all_channels)
    started = health_registry.start_background_cleanup(
        all_channels,
        probe_resolution=(mode == "scan_res"),
        queue_if_busy=True,
    )
    return jsonify({
        "ok": True,
        "started": started,
        "batch": len(all_channels),
        "pending": pending,
        **health_registry.get_summary(),
    }), 200


@iptv_bp.route("/events", methods=["GET"])
def iptv_events_sse():
    """Server-Sent Events stream pushing instant IPTV and TV app updates."""
    def event_stream():
        info = health_registry.get_event_info()
        last_ver = info["iptv_version"]
        last_app = info.get("app_version") or ""
        yield f"event: hello\ndata: {json.dumps(info)}\n\n"
        try:
            while True:
                evt = health_registry.wait_for_event(
                    last_ver, timeout=15.0, last_app_version=last_app
                )
                if evt:
                    if evt.get("iptv_version", 0) > last_ver:
                        last_ver = evt["iptv_version"]
                        yield f"event: iptv_update\ndata: {json.dumps(evt)}\n\n"
                    if evt.get("app_version") and evt["app_version"] != last_app:
                        last_app = evt["app_version"]
                        yield f"event: app_update\ndata: {json.dumps(evt)}\n\n"
                else:
                    yield ": keepalive\n\n"
        except GeneratorExit:
            return

    resp = Response(event_stream(), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


@iptv_bp.route("/sync", methods=["GET", "POST"])
def iptv_git_sync():
    """Inspect or trigger GitHub commit-based M3U playlist updates."""
    if request.method == "GET":
        return jsonify(get_sync_status()), 200

    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    if "auto_sync_enabled" in payload or "iptv_org_enabled" in payload:
        update_sync_settings(
            auto_sync_enabled=payload.get("auto_sync_enabled"),
            iptv_org_enabled=payload.get("iptv_org_enabled"),
        )
    if payload.get("settings_only"):
        return jsonify({"ok": True, **get_sync_status()}), 200

    force_dl = bool(payload.get("force") or request.args.get("force") == "1")
    if payload.get("background"):
        started = start_sync_background(force_download=force_dl)
        return jsonify({"ok": True, "started": started, **get_sync_status()}), 200
    st = sync_playlists_now(force_download=force_dl)
    return jsonify({"ok": True, **st}), 200


_post_import_lock = threading.Lock()
_post_import_running = False
_post_import_pending_probe = False


def _schedule_post_import_warmup(probe_hosts: bool = True) -> None:
    """Coalesce background facets warmup and host probing after catalog imports."""
    if background_disabled() or not _catalog_write_enabled():
        return
    global _post_import_running, _post_import_pending_probe
    with _post_import_lock:
        if probe_hosts:
            _post_import_pending_probe = True
        if _post_import_running:
            return
        _post_import_running = True

    def _run() -> None:
        global _post_import_running, _post_import_pending_probe
        try:
            while True:
                with _post_import_lock:
                    do_probe = _post_import_pending_probe
                    _post_import_pending_probe = False
                if catalog_db.catalog_ready():
                    try:
                        catalog_db.facets()
                        catalog_db.stats()
                    except Exception:
                        pass
                    if do_probe:
                        try:
                            from routes.stream import active_viewer_count
                            if active_viewer_count() > 0:
                                time.sleep(30)
                            if active_viewer_count() <= 0:
                                hres = catalog_db.probe_all_hosts()
                                if int(hres.get("hosts_bad") or 0) > 0:
                                    health_registry.bump_iptv_version(
                                        f"Servidores testados: {hres.get('hosts_ok', 0)} online, {hres.get('hosts_bad', 0)} offline"
                                    )
                        except Exception:
                            pass
                with _post_import_lock:
                    if not _post_import_pending_probe:
                        _post_import_running = False
                        return
        except Exception:
            with _post_import_lock:
                _post_import_running = False

    threading.Thread(target=_run, daemon=True, name="Catalog-PostImport").start()


def _bootstrap_catalog_if_empty() -> None:
    """On a fresh install (no catalog.db yet), seed SQLite from local playlists/sources."""
    if not _catalog_write_enabled() or catalog_db.catalog_ready():
        return
    imported_any = False
    if PLAYLISTS_DIR.is_dir():
        local_files = sorted(
            [p for p in PLAYLISTS_DIR.iterdir() if p.is_file() and p.suffix.lower() in (".m3u", ".m3u8")]
        )
        for fp in local_files:
            try:
                res = catalog_db.import_file(
                    str(fp),
                    fp.stem,
                    source_key=f"file:{fp.name}",
                    priority=0,
                    kind_hint="vod" if _is_vod_source(fp.stem, fp.name) else "mixed",
                )
                if int(res.get("raw_count") or 0) > 0:
                    imported_any = True
            except Exception:
                pass

    has_github = False
    for src in _load_sources():
        s_url = _normalize_playlist_url(src.get("url") or "")
        s_name = (src.get("name") or "IPTV").strip()
        if not s_url:
            continue
        if parse_github_repo_info(s_url):
            has_github = True
            continue
        try:
            prio = 2 if _is_vod_source(s_name, s_url) else 0
            res = catalog_db.import_url(
                s_url,
                s_name,
                priority=prio,
                kind_hint="vod" if prio == 2 else "mixed",
                timeout=120.0,
            )
            if int(res.get("raw_count") or 0) > 0:
                imported_any = True
        except Exception:
            pass

    if imported_any:
        health_registry.bump_iptv_version("Catalogo inicializado")
        _schedule_post_import_warmup(probe_hosts=True)
    if has_github or not catalog_db.catalog_ready():
        start_sync_background(force_download=False)


def _warm_catalog_cache() -> None:
    """Seed catalog if empty on fresh boot, then precompute category facets."""
    _bootstrap_catalog_if_empty()
    for _ in range(24):
        if _catalog_enabled():
            try:
                catalog_db.facets()
                catalog_db.stats()
            except Exception:
                pass
            return
        time.sleep(5)


if not background_disabled():
    health_registry.start_auto_scheduler(_collect_all_channels)
    start_sync_scheduler()
    threading.Thread(target=_warm_catalog_cache, daemon=True).start()
