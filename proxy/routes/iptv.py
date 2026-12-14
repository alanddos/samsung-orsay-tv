"""IPTV Playlist (M3U/M3U8) Management Blueprint."""
import base64
import hashlib
import json
import os
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple
from flask import Blueprint, Response, jsonify, request

from core.channel_health import (
    channel_id_for_url,
    health_registry,
    normalize_category,
    parse_quality_from_name,
    viewers_active,
)
from core import catalog_db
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
    clear_favorites,
    fmt_watch_time,
    get_category_scores,
    get_favorites_summary,
    get_watch_map,
    is_favorite_channel,
    record_category_access,
    remove_favorite_channel,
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
            qual_label, height = parse_quality_from_name(cname, probed_h)
            category = normalize_category(pending_group)
            health_status = rec.get("status") or "unknown"
            channels.append({
                "id": channel_id_for_url(stream_url),
                "name": cname,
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


def _catalog_list_channels():
    """SQL-backed /channels implementation (same response contract as legacy)."""
    ensure_epg_loaded()
    watch_map = get_watch_map()
    favorite_cids = [
        cid for cid, _ in sorted(watch_map.items(), key=lambda kv: -kv[1]["watch_sec"])
    ]

    hide_bad = request.args.get("hide_bad", "1") != "0"
    hide_unstable = request.args.get("hide_unstable", "0") == "1"
    category_filter = (request.args.get("cat") or "").strip()
    quality_filter = (request.args.get("qual") or "").strip().lower()
    health_filter = (request.args.get("health") or "").strip().lower()
    query = (request.args.get("q") or "").strip()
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
    cat_scores = get_category_scores()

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
        elif any(k in low for k in (
            "globo", "abertos", "sportv", "espn", "brasileir", "esportes",
            "discovery", "telecine", "hbo", "record", "sbt", "band", "notic",
            "disney", "ufc", "nba", "champions", "prime",
        )):
            base_tier = 1
        else:
            base_tier = 2
        pinned = 1 if has_usage else 0
        eff_usage = usage + (0.5 if (is_premiere and usage > 0) else 0.0)
        return (-pinned, -eff_usage, base_tier, -ccount, low)

    categories_list: List[Dict[str, Any]] = []
    if fav_count > 0:
        categories_list.append({"name": "Favoritos", "count": fav_count})
    categories_list.extend(
        {"name": k, "count": v}
        for k, v in sorted(cat_counts.items(), key=_cat_sort_key)
    )
    qual_order = ["4K", "1080p", "720p", "480p", "SD", "Auto"]
    qualities_list = [
        {"name": qn, "count": qual_counts[qn]}
        for qn in qual_order if qual_counts.get(qn)
    ]

    db_stats = catalog_db.stats()
    summary = health_registry.get_summary()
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

    response_total = page["total"]
    if not query and quality_filter in ("", "todas"):
        if category_filter and category_filter in cat_counts:
            response_total = int(cat_counts[category_filter])
        elif not category_filter or category_filter.lower() == "todas":
            response_total = sum(int(v) for v in cat_counts.values())

    return jsonify({
        "channels": page["channels"],
        "total": response_total,
        "offset": page["offset"],
        "has_more": page["has_more"],
        "favorites_count": fav_count,
        "categories": categories_list,
        "qualities": qualities_list,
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
        "sources": sources,
        "errors": errors,
    }), 200


@iptv_bp.route("/categories", methods=["GET"])
def iptv_categories():
    """Lightweight category list for the TV home screen (uses cached facets)."""
    if not _catalog_enabled():
        ensure_epg_loaded()
        all_channels, _ = _collect_all_channels()
        counts: Dict[str, int] = {}
        for ch in all_channels:
            g = ch.get("group") or "Outros"
            counts[g] = counts.get(g, 0) + 1
        cats = [{"name": k, "count": v} for k, v in counts.items()]
    else:
        hide_bad = request.args.get("hide_bad", "1") != "0"
        hide_unstable = request.args.get("hide_unstable", "0") == "1"
        facets = catalog_db.facets(hide_bad=hide_bad, hide_unstable=hide_unstable)
        cats = [
            {"name": str(k), "count": int(v)}
            for k, v in (facets.get("categories") or {}).items()
        ]
    watch_map = get_watch_map()
    cat_watch: Dict[str, int] = {}
    for entry in watch_map.values():
        g = entry.get("group") or ""
        if g:
            gkey = g.strip().lower()
            cat_watch[gkey] = cat_watch.get(gkey, 0) + int(entry.get("watch_sec") or 0)
    cat_scores = get_category_scores()
    vod_words = (
        "filme", "série", "serie", "vod", "on demand", "netflix", "amazon",
        "disney", "premiere", "crunchy", "paramount", "apple", "globoplay",
        "hbo", "max", "star plus", "turcas", "coreanas", "indianas", "novelas",
    )

    def _sort_key(c: Dict[str, Any]):
        name = str(c.get("name") or "")
        low = name.lower()
        usage = float(cat_watch.get(name.strip().lower(), 0)) + float(cat_scores.get(low, 0.0))
        is_vod = any(w in low for w in vod_words)
        is_premiere = "premiere" in low
        has_usage = 1 if usage > 0 else 0
        if "radios" in low or "rádios" in low:
            tier = 3
        elif is_vod:
            tier = 2
        elif (not is_premiere) and (low not in ("filmes", "series", "séries")):
            tier = 0
        else:
            tier = 1
        # Usage always wins: the categories the user actually watches/opens
        # come first, regardless of being live or VOD. Tier only breaks ties
        # for categories with no usage yet (live before VOD), then volume.
        return (-has_usage, -usage, tier, -int(c.get("count") or 0), low)

    cats.sort(key=_sort_key)
    fav_count = len(watch_map)
    if fav_count:
        cats.insert(0, {"name": "Favoritos", "count": fav_count})
    return jsonify({"categories": cats}), 200


@iptv_bp.route("/channels", methods=["GET"])
def list_channels():
    """Return channels filtered by category, quality, search query, and health qualification."""
    if _catalog_enabled():
        return _catalog_list_channels()
    ensure_epg_loaded()
    all_channels, errors = _collect_all_channels()
    watch_map = get_watch_map()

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
        record_category_access(category_filter, 1.0)

    cat_scores = get_category_scores()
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
        eff_usage = usage + (0.5 if (is_premiere and usage > 0) else 0.0)
        return (-pinned, -eff_usage, base_tier, -ccount, low)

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
        "sources": _load_sources(),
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
        result = catalog_db.list_series(category_filter, limit=limit)
        return jsonify(result), 200
    all_channels, _errors = _collect_all_channels()
    hide_bad = request.args.get("hide_bad", "1") != "0"
    cf = category_filter.lower()
    shows_map: Dict[str, Dict[str, Any]] = {}
    for ch in all_channels:
        if hide_bad and ch.get("health") == "bad":
            continue
        if (ch.get("group") or "").lower() != cf:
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
        if _catalog_enabled():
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
        return jsonify({"ok": True, "saved_file": f"{safe_name}.m3u", "channels_found": channels_found, "iptv_version": ver}), 200

    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return jsonify({"error": "Informe uma URL http/https valida ou conteudo M3U"}), 400

    norm_url = _normalize_playlist_url(url)
    priority = 2 if _is_vod_source(name, norm_url) else 0
    if _catalog_enabled():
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
    if not _catalog_enabled():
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
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    rec = health_registry.record_feedback(
        url=(payload.get("url") or "").strip(),
        cid=(payload.get("id") or "").strip(),
        name=(payload.get("name") or "").strip(),
        event=(payload.get("event") or "ok").strip(),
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


@iptv_bp.route("/favorites", methods=["GET", "POST", "DELETE"])
def iptv_favorites():
    """List, add/toggle, or remove favorite IPTV channels."""
    if request.method == "POST":
        payload: Dict[str, Any] = request.get_json(silent=True) or {}
        url = _resolve_b64_url(payload.get("url") or "", payload.get("b64") or "")
        cid = (payload.get("cid") or payload.get("id") or "").strip()
        if not cid and url:
            cid = channel_id_for_url(url)
        if not cid:
            return jsonify({"error": "Informe 'cid', 'url' ou 'b64' do canal"}), 400
        action = (payload.get("action") or "add").strip().lower()
        if action == "toggle" and is_favorite_channel(cid=cid, url=url):
            remove_favorite_channel(cid)
            return jsonify({"ok": True, "is_favorite": False, "cid": cid}), 200
        entry = add_favorite_channel(
            url=url,
            cid=cid,
            name=(payload.get("name") or "").strip(),
            group=(payload.get("group") or "").strip(),
            logo=(payload.get("logo") or "").strip(),
        )
        if not entry:
            return jsonify({"error": "Nao foi possivel favoritar o canal"}), 400
        return jsonify({"ok": True, "is_favorite": True, "cid": entry.get("cid") or cid, "favorite": entry}), 200

    if request.method == "DELETE":
        if request.args.get("clear") == "1":
            clear_favorites()
            return jsonify({"ok": True, "favorites": [], "is_favorite": False}), 200
        payload = request.get_json(silent=True) or {}
        url = _resolve_b64_url(
            request.args.get("url") or payload.get("url") or "",
            request.args.get("b64") or payload.get("b64") or "",
        )
        cid = (request.args.get("cid") or payload.get("cid") or "").strip()
        if not cid and url:
            cid = channel_id_for_url(url)
        removed = remove_favorite_channel(cid)
        return jsonify({"ok": True, "removed": removed, "is_favorite": False, "cid": cid, "favorites": get_favorites_summary()}), 200

    limit = min(50, max(1, int(request.args.get("limit", "25") or 25)))
    favs = get_favorites_summary(limit=limit)
    # Enrich missing display names / live EPG from active playlists cleanly
    if favs:
        ensure_epg_loaded()
        if _catalog_enabled():
            by_cid = {
                ch["id"]: ch
                for ch in catalog_db.get_channels_by_cids([f["cid"] for f in favs])
            }
        else:
            all_channels, _ = _collect_all_channels()
            by_cid = {c["id"]: c for c in all_channels}
        url_backfill: Dict[str, str] = {}
        for fav in favs:
            ch = by_cid.get(fav["cid"])
            if ch:
                if ch.get("name"):
                    fav["name"] = ch["name"]
                if ch.get("group"):
                    fav["group"] = ch["group"]
                fav["tvgId"] = ch.get("tvgId") or ""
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
        backfill_favorite_urls(url_backfill)
    return jsonify({"favorites": favs, "total": len(favs)}), 200


@iptv_bp.route("/epg", methods=["GET"])
def iptv_epg_lookup():
    """Return Now/Next EPG info + upcoming schedule + favorite state for a channel."""
    url = _resolve_b64_url(request.args.get("url") or "", request.args.get("b64") or "")
    cid = (request.args.get("cid") or "").strip()
    if not cid and url:
        cid = channel_id_for_url(url)
    tvg_id = (request.args.get("tvg_id") or "").strip()
    name = (request.args.get("name") or "").strip()
    res = get_epg_for_channel(url=url, tvg_id=tvg_id, name=name)
    res["is_favorite"] = is_favorite_channel(cid=cid, url=url)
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
    """Inspect health summary or launch background dead-channel/resolution cleanup."""
    if request.method == "GET":
        return jsonify(health_registry.get_summary()), 200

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
        return jsonify({"ok": True, **health_registry.get_summary()}), 200

    if _catalog_enabled():
        # Resumable maintenance: check the least-recently verified live
        # channels in a bounded batch; the SQLite cursor continues next time.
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
    else:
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
    """Server-Sent Events stream pushing instant IPTV updates and cleanup notices to the TV."""
    def event_stream():
        info = health_registry.get_event_info()
        last_ver = info["iptv_version"]
        yield f"event: hello\ndata: {json.dumps(info)}\n\n"
        try:
            while True:
                evt = health_registry.wait_for_event(last_ver, timeout=15.0)
                if evt:
                    last_ver = evt["iptv_version"]
                    yield f"event: iptv_update\ndata: {json.dumps(evt)}\n\n"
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


health_registry.start_auto_scheduler(_collect_all_channels)
start_sync_scheduler()


def _warm_catalog_cache() -> None:
    """Precompute category facets so the TV's first request is not slow."""
    for _ in range(24):
        if _catalog_enabled():
            try:
                catalog_db.facets()
                catalog_db.stats()
            except Exception:
                pass
            return
        time.sleep(5)


threading.Thread(target=_warm_catalog_cache, daemon=True).start()
