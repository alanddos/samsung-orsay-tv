"""On-demand Xtream series episode expansion and smart series-stub probing.

Many public Xtream-backed M3U playlists publish only a single stub entry per
series whose URL ends with the Xtream ``series_id`` (e.g.
``.../series/user/pass/5438546.mp4``) rather than real episode URLs. Hitting
that ``series_id`` directly returns HTTP 403/404 on upstream panels, whereas
querying ``player_api.php?action=get_series_info&series_id=...`` returns every
season and playable episode ID.

This module detects Xtream series URLs, verifies whether a series host works
even when the catalog contains stub IDs, and expands individual shows into
real episode rows in ``catalog_db`` on demand without blocking browse views.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from core.channel_health import channel_id_for_url
from core.sanitize import safe_urlopen

_XTREAM_SERIES_RE = re.compile(
    r"^(https?://[^/?#]+)/series/([^/?#]+)/([^/?#]+)/(\d+)\.([a-z0-9]{2,5})(?:[?#].*)?$",
    re.I,
)
_XTREAM_VOD_RE = re.compile(
    r"^(https?://[^/?#]+)/movie/([^/?#]+)/([^/?#]+)/(\d+)\.([a-z0-9]{2,5})(?:[?#].*)?$",
    re.I,
)
_EP_MARKER_RE = re.compile(
    r"(?:[st]\d{1,2}\s*e\d{1,3}|\b\d{1,2}\s*x\s*\d{1,3}|\b(?:ep\.?|epis[oó]dio)\s*\d+)",
    re.I,
)
_EP_AFTER_TAG_RE = re.compile(
    r"(?:[st]\d{1,2}\s*e\d{1,3}|\b\d{1,2}\s*x\s*\d{1,3})(?!\d)\s*[-–—:|•\s]+(.+)$",
    re.I,
)
_GENERIC_EP_SUB_RE = re.compile(r"^(?:ep\.?|epis[oó]dio|episode)\s*\d+$", re.I)
_EXPAND_DB_WRITE_LOCK = threading.Lock()
_YT_ID_RE = re.compile(r"(?:[?&]v=|youtu\.be/|/embed/|/shorts/|^)([A-Za-z0-9_-]{11})(?:$|[?&#/])")
_YEAR_DATE_RE = re.compile(r"\b(19[2-9]\d|20[0-3]\d)\b")
_XTREAM_UA = "IPTVSmartersPlayer"

_LOCKS_GUARD = threading.Lock()
_HOST_SERIES_LOCKS: Dict[Tuple[str, str], threading.Lock] = {}
_PROBE_INFO_CACHE_LOCK = threading.Lock()
_PROBE_INFO_CACHE: Dict[Tuple[str, str], Tuple[float, Optional[List[Dict[str, Any]]]]] = {}
_SERIES_BUNDLE_CACHE: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}
_VOD_INFO_NEG_CACHE: Dict[str, float] = {}
_PROBE_INFO_TTL = 120.0
_VOD_NEG_TTL = 600.0
_EXPAND_EMPTY_TTL = 600
_EXPAND_OK_TTL = 21600


def _series_lock(host: str, series_id: str) -> threading.Lock:
    key = (host.lower(), str(series_id))
    with _LOCKS_GUARD:
        lk = _HOST_SERIES_LOCKS.get(key)
        if lk is None:
            if len(_HOST_SERIES_LOCKS) > 2048:
                _HOST_SERIES_LOCKS.clear()
            lk = threading.Lock()
            _HOST_SERIES_LOCKS[key] = lk
        return lk


def parse_xtream_series_url(url: str) -> Optional[Tuple[str, str, str, str, str]]:
    """Parse ``http(s)://host[:port]/series/user/pass/id.ext`` into its components."""
    m = _XTREAM_SERIES_RE.match((url or "").strip())
    if not m:
        return None
    base_url, username, password, item_id, ext = m.groups()
    clean_ext = re.sub(r"[^a-z0-9]", "", ext.lower()) or "mp4"
    return (base_url.rstrip("/"), username, password, item_id, clean_ext)


def parse_xtream_vod_url(url: str) -> Optional[Tuple[str, str, str, str, str]]:
    """Parse ``http(s)://host[:port]/movie/user/pass/id.ext`` into its components."""
    m = _XTREAM_VOD_RE.match((url or "").strip())
    if not m:
        return None
    base_url, username, password, item_id, ext = m.groups()
    clean_ext = re.sub(r"[^a-z0-9]", "", ext.lower()) or "mp4"
    return (base_url.rstrip("/"), username, password, item_id, clean_ext)


def is_xtream_series_stub(name: str, url: str) -> bool:
    """Return True when ``url`` is an Xtream series URL whose title lacks an episode marker."""
    if not parse_xtream_series_url(url):
        return False
    return _EP_MARKER_RE.search(name or "") is None


def _safe_int(val: Any, default: int) -> int:
    try:
        num = int(str(val or "").strip())
        return num if num > 0 else default
    except (TypeError, ValueError):
        return default


def _extract_episode_subtitle(raw_title: str, base_show: str) -> str:
    txt = str(raw_title or "").strip()
    if not txt:
        return ""
    m = _EP_AFTER_TAG_RE.search(txt)
    if not m:
        return ""
    sub = m.group(1).strip(" -–—:|•\t")
    if not sub or _GENERIC_EP_SUB_RE.match(sub):
        return ""
    if sub.lower() == base_show.strip().lower():
        return ""
    return sub[:100]


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(str(val or "").strip().replace(",", "."))
        return num if num > 0 else default
    except (TypeError, ValueError):
        return default


def _parse_rating(info: Dict[str, Any]) -> float:
    r = _safe_float(info.get("rating"), 0.0)
    if r > 0:
        if r <= 5.0 and _safe_float(info.get("rating_5based"), 0.0) == r:
            return round(r * 2.0, 1)
        return round(min(10.0, r), 1)
    r5 = _safe_float(info.get("rating_5based"), 0.0)
    if r5 > 0:
        return round(min(10.0, r5 * 2.0), 1)
    return 0.0


def _parse_year_from_date(val: Any) -> int:
    m = _YEAR_DATE_RE.search(str(val or ""))
    return int(m.group(1)) if m else 0


def _parse_duration_secs(secs_val: Any, dur_str: str = "") -> int:
    try:
        s = int(float(str(secs_val or 0)))
        if s > 0:
            return s
    except (TypeError, ValueError):
        pass
    parts = [p.strip() for p in str(dur_str or "").split(":")]
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return int(parts[0]) * 60 + int(parts[1])
    return 0


def _clean_yt_trailer_id(val: Any) -> str:
    txt = str(val or "").strip()
    if not txt:
        return ""
    m = _YT_ID_RE.search(txt)
    return m.group(1) if m else ""


def _pick_backdrop(info: Dict[str, Any]) -> str:
    b = info.get("backdrop")
    if isinstance(b, str) and b.strip().startswith(("http://", "https://")):
        return b.strip()
    bp = info.get("backdrop_path")
    if isinstance(bp, list) and bp:
        first = str(bp[0] or "").strip()
        if first.startswith(("http://", "https://")):
            return first
    elif isinstance(bp, str) and bp.strip().startswith(("http://", "https://")):
        return bp.strip()
    return ""


def _parse_show_info(data: Dict[str, Any]) -> Dict[str, Any]:
    raw_info = data.get("info") if isinstance(data.get("info"), dict) else {}
    rel = str(raw_info.get("releaseDate") or raw_info.get("releasedate") or "").strip()
    cover = str(raw_info.get("cover") or raw_info.get("movie_image") or "").strip()
    seasons_blob = data.get("seasons")
    seasons_cnt = len(seasons_blob) if isinstance(seasons_blob, list) else 0
    return {
        "title": str(raw_info.get("name") or "").strip(),
        "plot": str(raw_info.get("plot") or "").strip(),
        "genre": str(raw_info.get("genre") or "").strip(),
        "release_date": rel,
        "year": _parse_year_from_date(rel),
        "rating": _parse_rating(raw_info),
        "cast_names": str(raw_info.get("cast") or "").strip(),
        "director": str(raw_info.get("director") or "").strip(),
        "trailer_id": _clean_yt_trailer_id(raw_info.get("youtube_trailer") or ""),
        "backdrop": _pick_backdrop(raw_info),
        "cover": cover,
        "tmdb_id": str(raw_info.get("tmdb_id") or "").strip(),
        "seasons_count": seasons_cnt,
    }


def _build_rich_entries_from_bundle(
    base_show: str,
    show_info: Dict[str, Any],
    episodes: Sequence[Dict[str, Any]],
    *,
    fallback_logo: str = "",
    fallback_year: int = 0,
) -> List[Dict[str, Any]]:
    from core import catalog_db

    entries: List[Dict[str, Any]] = []
    sk = catalog_db.rich_meta_show_key(base_show)
    show_year = int(show_info.get("year") or fallback_year or 0)
    if sk and (
        show_info.get("plot")
        or show_info.get("genre")
        or show_info.get("trailer_id")
        or show_info.get("rating")
        or show_year
        or show_info.get("backdrop")
    ):
        entries.append({
            "key": sk,
            "kind": "series_info",
            "title": base_show,
            "plot": show_info.get("plot") or "",
            "genre": show_info.get("genre") or "",
            "release_date": show_info.get("release_date") or "",
            "year": show_year,
            "rating": show_info.get("rating") or 0.0,
            "cast_names": show_info.get("cast_names") or "",
            "director": show_info.get("director") or "",
            "trailer_id": show_info.get("trailer_id") or "",
            "backdrop": show_info.get("backdrop") or fallback_logo,
            "cover": show_info.get("cover") or fallback_logo,
            "tmdb_id": show_info.get("tmdb_id") or "",
        })
    for ep in episodes:
        ep_url = str(ep.get("url") or "")
        if not ep_url:
            continue
        ep_cid = channel_id_for_url(ep_url)
        ep_year = int(ep.get("year") or show_year or 0)
        ep_logo = str(ep.get("logo") or "") or fallback_logo
        if (
            ep.get("plot")
            or ep.get("duration_secs")
            or ep.get("duration")
            or ep.get("rating")
            or ep_year
            or ep.get("trailer_id")
        ):
            entries.append({
                "key": f"ep:{ep_cid}",
                "kind": "episode",
                "title": str(ep.get("title") or base_show),
                "plot": ep.get("plot") or "",
                "genre": show_info.get("genre") or "",
                "release_date": ep.get("release_date") or "",
                "year": ep_year,
                "rating": ep.get("rating") or 0.0,
                "duration_secs": int(ep.get("duration_secs") or 0),
                "duration": ep.get("duration") or "",
                "cast_names": ep.get("cast_names") or "",
                "director": ep.get("director") or "",
                "trailer_id": ep.get("trailer_id") or "",
                "backdrop": ep.get("backdrop") or ep_logo,
                "cover": ep_logo,
                "tmdb_id": show_info.get("tmdb_id") or "",
                "added_ts": int(ep.get("added_ts") or 0),
            })
    return entries


def fetch_series_bundle(
    base_url: str,
    username: str,
    password: str,
    series_id: str,
    default_ext: str = "mp4",
    timeout: float = 8.0,
) -> Optional[Dict[str, Any]]:
    """Query Xtream ``get_series_info`` and return both show metadata and sorted episodes."""
    api_url = (
        f"{base_url.rstrip('/')}/player_api.php?"
        f"username={urllib.parse.quote(username, safe='')}"
        f"&password={urllib.parse.quote(password, safe='')}"
        f"&action=get_series_info&series_id={urllib.parse.quote(str(series_id), safe='')}"
    )
    req = urllib.request.Request(
        api_url,
        headers={"User-Agent": _XTREAM_UA, "Connection": "close"},
    )
    try:
        with safe_urlopen(req, timeout=timeout) as resp:
            raw = resp.read(4 * 1024 * 1024).decode("utf-8", errors="ignore")
        data = json.loads(raw)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None

    show_info = _parse_show_info(data)
    episodes_blob = data.get("episodes")
    if not episodes_blob:
        return {"info": show_info, "episodes": []}

    items_with_season: List[Tuple[int, int, Dict[str, Any]]] = []
    if isinstance(episodes_blob, dict):
        for skey, slist in episodes_blob.items():
            if not isinstance(slist, list):
                continue
            s_default = _safe_int(skey, 1)
            for idx, ep in enumerate(slist, 1):
                if isinstance(ep, dict):
                    items_with_season.append((s_default, idx, ep))
    elif isinstance(episodes_blob, list):
        for idx, ep in enumerate(episodes_blob, 1):
            if isinstance(ep, dict):
                items_with_season.append((1, idx, ep))
    else:
        return {"info": show_info, "episodes": []}

    seen_ids: set = set()
    parsed_eps: List[Tuple[int, int, int, Dict[str, Any]]] = []
    for order_idx, (s_default, ep_default, ep) in enumerate(items_with_season):
        ep_id = str(ep.get("id") or "").strip()
        if not ep_id or ep_id in seen_ids:
            continue
        seen_ids.add(ep_id)
        sn = _safe_int(ep.get("season"), s_default)
        en = _safe_int(ep.get("episode_num"), ep_default)
        raw_ext = str(ep.get("container_extension") or default_ext or "mp4").strip().lstrip(".")
        ext = re.sub(r"[^a-z0-9]", "", raw_ext.lower()) or "mp4"
        ep_url = f"{base_url.rstrip('/')}/series/{username}/{password}/{ep_id}.{ext}"
        info = ep.get("info") if isinstance(ep.get("info"), dict) else {}
        ep_logo = str(info.get("movie_image") or info.get("cover_big") or "").strip()
        ep_rel = str(info.get("releaseDate") or info.get("releasedate") or "").strip()
        ep_dsecs = _parse_duration_secs(info.get("duration_secs"), str(info.get("duration") or ""))
        ep_dur = str(info.get("duration") or "").strip()
        ep_trailer = _clean_yt_trailer_id(info.get("youtube_trailer") or "") or show_info["trailer_id"]
        parsed_eps.append(
            (
                sn,
                en,
                order_idx,
                {
                    "id": ep_id,
                    "season": sn,
                    "episode": en,
                    "ext": ext,
                    "url": ep_url,
                    "title": str(ep.get("title") or "").strip(),
                    "logo": ep_logo,
                    "plot": str(info.get("plot") or "").strip(),
                    "release_date": ep_rel,
                    "year": _parse_year_from_date(ep_rel) or show_info["year"],
                    "rating": _parse_rating(info) or show_info["rating"],
                    "duration_secs": ep_dsecs,
                    "duration": ep_dur,
                    "cast_names": str(info.get("cast") or show_info["cast_names"]).strip(),
                    "director": str(info.get("director") or show_info["director"]).strip(),
                    "trailer_id": ep_trailer,
                    "backdrop": _pick_backdrop(info) or ep_logo or show_info["backdrop"],
                    "added_ts": _safe_int(ep.get("added"), 0),
                },
            )
        )

    parsed_eps.sort(key=lambda row: (row[0], row[1], row[2]))
    return {"info": show_info, "episodes": [row[3] for row in parsed_eps]}


def fetch_series_episodes(
    base_url: str,
    username: str,
    password: str,
    series_id: str,
    default_ext: str = "mp4",
    timeout: float = 8.0,
) -> Optional[List[Dict[str, Any]]]:
    """Query Xtream ``get_series_info`` and return sorted playable episodes."""
    bundle = fetch_series_bundle(
        base_url, username, password, series_id, default_ext=default_ext, timeout=timeout
    )
    if bundle is None:
        return None
    host_key = (urllib.parse.urlsplit(base_url).netloc or base_url).lower()
    with _PROBE_INFO_CACHE_LOCK:
        if len(_SERIES_BUNDLE_CACHE) > 256:
            _SERIES_BUNDLE_CACHE.clear()
        _SERIES_BUNDLE_CACHE[(host_key, str(series_id))] = (time.time(), bundle)
    return list(bundle.get("episodes") or [])


def fetch_vod_info(
    base_url: str,
    username: str,
    password: str,
    vod_id: str,
    timeout: float = 5.0,
) -> Optional[Dict[str, Any]]:
    """Query Xtream ``get_vod_info`` for a movie ID and return structured metadata."""
    host_key = (urllib.parse.urlsplit(base_url).netloc or base_url).lower()
    neg_key = f"{host_key}:{vod_id}"
    now = time.time()
    with _PROBE_INFO_CACHE_LOCK:
        neg_at = _VOD_INFO_NEG_CACHE.get(neg_key)
        if neg_at and (now - neg_at) < _VOD_NEG_TTL:
            return None
    api_url = (
        f"{base_url.rstrip('/')}/player_api.php?"
        f"username={urllib.parse.quote(username, safe='')}"
        f"&password={urllib.parse.quote(password, safe='')}"
        f"&action=get_vod_info&vod_id={urllib.parse.quote(str(vod_id), safe='')}"
    )
    req = urllib.request.Request(
        api_url,
        headers={"User-Agent": _XTREAM_UA, "Connection": "close"},
    )
    try:
        with safe_urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2 * 1024 * 1024).decode("utf-8", errors="ignore")
        data = json.loads(raw)
    except Exception:
        with _PROBE_INFO_CACHE_LOCK:
            if len(_VOD_INFO_NEG_CACHE) > 1024:
                _VOD_INFO_NEG_CACHE.clear()
            _VOD_INFO_NEG_CACHE[neg_key] = now
        return None
    info = data.get("info") if isinstance(data, dict) and isinstance(data.get("info"), dict) else None
    if not info:
        with _PROBE_INFO_CACHE_LOCK:
            _VOD_INFO_NEG_CACHE[neg_key] = now
        return None
    rel = str(info.get("releasedate") or info.get("releaseDate") or "").strip()
    mdata = data.get("movie_data") if isinstance(data.get("movie_data"), dict) else {}
    return {
        "title": str(info.get("name") or mdata.get("name") or "").strip(),
        "plot": str(info.get("plot") or info.get("description") or "").strip(),
        "genre": str(info.get("genre") or "").strip(),
        "release_date": rel,
        "year": _parse_year_from_date(rel),
        "rating": _parse_rating(info),
        "duration_secs": _parse_duration_secs(info.get("duration_secs"), str(info.get("duration") or "")),
        "duration": str(info.get("duration") or "").strip(),
        "cast_names": str(info.get("cast") or info.get("actors") or "").strip(),
        "director": str(info.get("director") or "").strip(),
        "trailer_id": _clean_yt_trailer_id(info.get("youtube_trailer") or ""),
        "backdrop": _pick_backdrop(info),
        "cover": str(info.get("movie_image") or info.get("cover_big") or "").strip(),
        "tmdb_id": str(info.get("tmdb_id") or "").strip(),
        "added_ts": _safe_int(mdata.get("added"), 0),
    }


def _cached_fetch_series_episodes(
    base_url: str,
    username: str,
    password: str,
    series_id: str,
    default_ext: str = "mp4",
    timeout: float = 4.5,
) -> Optional[List[Dict[str, Any]]]:
    host_key = (urllib.parse.urlsplit(base_url).netloc or base_url).lower()
    ckey = (host_key, str(series_id))
    now = time.time()
    with _PROBE_INFO_CACHE_LOCK:
        hit = _PROBE_INFO_CACHE.get(ckey)
        if hit and (now - hit[0]) < _PROBE_INFO_TTL:
            return hit[1]
    eps = fetch_series_episodes(
        base_url, username, password, series_id, default_ext=default_ext, timeout=timeout
    )
    if eps is not None:
        with _PROBE_INFO_CACHE_LOCK:
            if len(_PROBE_INFO_CACHE) > 256:
                _PROBE_INFO_CACHE.clear()
            _PROBE_INFO_CACHE[ckey] = (now, eps)
    return eps


def probe_series_url(
    url: str,
    probe_fn: Callable[[str, float], Tuple[bool, int]],
    timeout: float = 4.5,
) -> Tuple[bool, int]:
    """Probe a series URL, transparently checking real episode IDs if it is an Xtream stub."""
    ok, code = probe_fn(url, timeout)
    if ok:
        return True, code
    parsed = parse_xtream_series_url(url)
    if not parsed:
        return ok, code
    base_url, username, password, series_id, ext = parsed
    eps = _cached_fetch_series_episodes(
        base_url, username, password, series_id, default_ext=ext, timeout=timeout
    )
    if not eps:
        return ok, code
    last_code = code
    for ep in eps[:2]:
        ep_ok, ep_code = probe_fn(ep["url"], timeout)
        if ep_ok:
            return True, ep_code
        last_code = ep_code
    return False, last_code


def _load_full_channel_row(conn, url: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM channels WHERE url=? LIMIT 1", (url,)
    ).fetchone()
    return dict(row) if row else None


def expand_stub_url(
    url: str,
    path: Optional[Path] = None,
    timeout: float = 8.0,
) -> Optional[Dict[str, Any]]:
    """Expand an Xtream ``series_id`` stub URL into real episode rows in ``catalog.db``."""
    from core import catalog_db

    parsed = parse_xtream_series_url(url)
    if not parsed or not catalog_db.db_exists(path):
        return None
    base_url, username, password, series_id, ext = parsed
    catalog_db.ensure_schema(path)
    host_only = (urllib.parse.urlsplit(base_url).hostname or "").lower()
    if not host_only:
        return None

    with _series_lock(host_only, series_id):
        now = int(time.time())
        with catalog_db._connect(path) as conn:
            stub = _load_full_channel_row(conn, url)
            if not stub:
                return None
            rec = conn.execute(
                "SELECT expanded_at, ep_count, status, first_ep_url "
                "FROM xtream_series_expanded WHERE host=? AND series_id=?",
                (host_only, str(series_id)),
            ).fetchone()
            base_show = catalog_db.series_show_key(stub.get("name") or "") or str(
                stub.get("name") or ""
            ).strip()
            group_name = str(stub.get("group_name") or "Séries")
            if rec:
                rec_status = str(rec["status"] or "")
                rec_at = int(rec["expanded_at"] or 0)
                rec_cnt = int(rec["ep_count"] or 0)
                rec_first = str(rec["first_ep_url"] or "")
                if rec_status == "ok" and rec_cnt > 0 and (now - rec_at) < _EXPAND_OK_TTL:
                    # Verify episodes are still present and active.
                    cnt_active = conn.execute(
                        "SELECT COUNT(*) FROM channels WHERE active=1 AND group_name=? COLLATE NOCASE "
                        "AND name_norm LIKE ?",
                        (group_name, f"%{catalog_db.norm_text(base_show)}%"),
                    ).fetchone()[0]
                    if int(cnt_active or 0) > 0:
                        if int(stub.get("active") or 0) == 1 and rec_first and rec_first != url:
                            try:
                                with _EXPAND_DB_WRITE_LOCK:
                                    conn.execute(
                                        "UPDATE channels SET active=0, updated_at=? WHERE url=?",
                                        (now, url),
                                    )
                                    conn.commit()
                            except sqlite3.OperationalError:
                                pass
                        return {
                            "expanded": False,
                            "already": True,
                            "ep_count": rec_cnt,
                            "first_url": rec_first,
                        }
                if rec_status == "empty" and (now - rec_at) < _EXPAND_EMPTY_TTL:
                    return {"expanded": False, "ep_count": 0, "first_url": ""}

        eps = fetch_series_episodes(
            base_url, username, password, series_id, default_ext=ext, timeout=timeout
        )
        if eps is None:
            return None
        host_key = (urllib.parse.urlsplit(base_url).netloc or base_url).lower()
        with _PROBE_INFO_CACHE_LOCK:
            cached_bundle = _SERIES_BUNDLE_CACHE.get((host_key, str(series_id)))
            show_info = dict(cached_bundle[1].get("info") or {}) if cached_bundle else {}
        try:
            with _EXPAND_DB_WRITE_LOCK, catalog_db._connect(path) as conn:
                if not eps:
                    conn.execute(
                        """
                        INSERT INTO xtream_series_expanded(host, series_id, expanded_at, ep_count, status, first_ep_url)
                        VALUES(?, ?, ?, 0, 'empty', '')
                        ON CONFLICT(host, series_id) DO UPDATE SET
                            expanded_at=excluded.expanded_at, ep_count=0, status='empty', first_ep_url=''
                        """,
                        (host_only, str(series_id), now),
                    )
                    conn.commit()
                    return {"expanded": False, "ep_count": 0, "first_url": ""}

                # Re-read stub fields inside transaction so concurrent updates stay safe.
                stub = _load_full_channel_row(conn, url)
                if not stub:
                    return None
                base_show = catalog_db.series_show_key(stub.get("name") or "") or str(
                    stub.get("name") or ""
                ).strip()
                group_name = str(stub.get("group_name") or "Séries")
                raw_group = str(stub.get("raw_group") or group_name)
                stub_logo = str(stub.get("logo") or "")
                source_key = str(stub.get("source_key") or "")
                source_name = str(stub.get("source_name") or "")
                priority = int(stub.get("priority") or 0)
                audio = str(stub.get("audio") or "")
                codec = str(stub.get("codec") or "")
                year = int(stub.get("year") or 0)
                genre = str(stub.get("genre") or "")
                quality = str(stub.get("quality") or "Auto")
                height = int(stub.get("height") or 0)
                host_col = str(stub.get("host") or host_only)
                port_col = int(stub.get("port") or 80)

                show_year = int(show_info.get("year") or year or 0)
                batch: List[Tuple[Any, ...]] = []
                ep_urls: set = set()
                for ep in eps:
                    sn = int(ep["season"])
                    en = int(ep["episode"])
                    sub = _extract_episode_subtitle(ep.get("title") or "", base_show)
                    ep_name = f"{base_show} S{sn:02d}E{en:02d}" + (f" - {sub}" if sub else "")
                    ep_url = str(ep["url"])
                    ep_urls.add(ep_url)
                    ep_logo = str(ep.get("logo") or "") or stub_logo
                    ep_year = int(ep.get("year") or show_year or 0)
                    batch.append(
                        (
                            channel_id_for_url(ep_url),
                            ep_url,
                            ep_name,
                            catalog_db.norm_text(ep_name),
                            catalog_db.channel_group_key(ep_name, group_name),
                            group_name,
                            raw_group,
                            quality,
                            height,
                            ep_logo,
                            "",
                            source_key,
                            source_name,
                            "vod",
                            "series",
                            audio,
                            codec,
                            ep_year,
                            genre,
                            priority,
                            host_col,
                            port_col,
                            now,
                            now,
                        )
                    )

                catalog_db._batch_upsert(conn, batch)
                was_active = int(stub.get("active") or 0) == 1
                deactivated = 0
                if was_active and url not in ep_urls:
                    conn.execute(
                        "UPDATE channels SET active=0, updated_at=? WHERE url=?",
                        (now, url),
                    )
                    deactivated = 1
                first_ep_url = str(eps[0]["url"])
                conn.execute(
                    """
                    INSERT INTO xtream_series_expanded(host, series_id, expanded_at, ep_count, status, first_ep_url)
                    VALUES(?, ?, ?, ?, 'ok', ?)
                    ON CONFLICT(host, series_id) DO UPDATE SET
                        expanded_at=excluded.expanded_at,
                        ep_count=excluded.ep_count,
                        status='ok',
                        first_ep_url=excluded.first_ep_url
                    """,
                    (host_only, str(series_id), now, len(eps), first_ep_url),
                )
                conn.commit()
        except sqlite3.OperationalError:
            return None

        rich_entries = _build_rich_entries_from_bundle(
            base_show,
            show_info,
            eps,
            fallback_logo=stub_logo,
            fallback_year=year,
        )
        if rich_entries:
            catalog_db.upsert_rich_meta_batch(rich_entries, path=path)
        delta = len(eps) - deactivated
        catalog_db.invalidate_series_category_cache(group_name, path=path, delta_count=delta)
        return {
            "expanded": True,
            "ep_count": len(eps),
            "first_url": first_ep_url,
            "show_info": show_info,
        }


_SHOW_PREFIX_RE = re.compile(r"^[+\-]\s+")


def _iter_channel_variants(channels: Sequence[Dict[str, Any]]):
    for ch in channels:
        nm = str(ch.get("name") or "")
        u = str(ch.get("url") or "")
        if u:
            yield nm, u
        for fb in (ch.get("fallbacks") or []):
            fb_u = str(fb.get("url") or "")
            if fb_u:
                yield str(fb.get("name") or nm), fb_u


def expand_matching_stubs(
    channels: Sequence[Dict[str, Any]],
    query: str = "",
    path: Optional[Path] = None,
    max_expand: int = 3,
) -> int:
    """Expand Xtream series stubs present in a channel query result (including fallbacks) on demand."""
    from core import catalog_db

    if not channels:
        return 0
    q_norm = catalog_db.norm_text(query or "")
    candidates: List[Tuple[int, str]] = []
    for nm, u in _iter_channel_variants(channels):
        if not is_xtream_series_stub(nm, u):
            continue
        sk_norm = catalog_db.norm_text(catalog_db.series_show_key(nm))
        exact_rank = 0 if (q_norm and sk_norm == q_norm) else 1
        candidates.append((exact_rank, u))

    if not candidates:
        return 0
    candidates.sort(key=lambda item: item[0])
    expanded_shows = 0
    seen_pairs: set = set()
    for _, stub_u in candidates:
        parsed = parse_xtream_series_url(stub_u)
        if not parsed:
            continue
        pair = (parsed[0].lower(), parsed[3])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        res = expand_stub_url(stub_u, path=path)
        if res and res.get("expanded"):
            expanded_shows += 1
        if len(seen_pairs) >= max(1, int(max_expand)):
            break
    return expanded_shows


def expand_show_for_episode_name(
    ep_title: str,
    path: Optional[Path] = None,
    max_expand: int = 2,
) -> int:
    """Expand unexpanded Xtream series stubs matching the show behind ``ep_title``."""
    from core import catalog_db

    raw_title = str(ep_title or "").strip()
    if not raw_title or not _EP_MARKER_RE.search(raw_title):
        return 0
    raw_sk = catalog_db.norm_text(catalog_db.series_show_key(raw_title))
    clean_sk = _SHOW_PREFIX_RE.sub("", raw_sk).strip()
    if not clean_sk or not catalog_db.db_exists(path):
        return 0

    catalog_db.ensure_schema(path)
    dead = set(catalog_db.get_dead_hosts(path))
    dead_vod = catalog_db.get_dead_vod_hosts_by_scope(path)
    dead |= set(dead_vod.get("series") or ()) | set(dead_vod.get("vod") or ())

    cand_norms = sorted({raw_sk, clean_sk, f"- {clean_sk}", f"+ {clean_sk}"})
    with catalog_db._connect(path) as conn:
        rows = conn.execute(
            f"""
            SELECT c.name, c.url, c.host
            FROM channels c INDEXED BY idx_channels_active_name_norm
            WHERE c.active=1
              AND c.name_norm IN ({','.join('?' for _ in cand_norms)})
            ORDER BY c.priority ASC
            """,
            cand_norms,
        ).fetchall()

    expanded = 0
    seen_pairs: set = set()
    for r in rows:
        host = str(r["host"] or "").lower()
        if host and host in dead:
            continue
        u = str(r["url"] or "")
        nm = str(r["name"] or "")
        if not is_xtream_series_stub(nm, u):
            continue
        parsed = parse_xtream_series_url(u)
        if not parsed:
            continue
        pair = (parsed[0].lower(), parsed[3])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        res = expand_stub_url(u, path=path)
        if res and res.get("expanded"):
            expanded += 1
        if len(seen_pairs) >= max(1, int(max_expand)):
            break
    return expanded


def resolve_playable_series_url(
    url: str,
    name: str = "",
    path: Optional[Path] = None,
    timeout: float = 8.0,
) -> Optional[str]:
    """If ``url`` points to an unexpanded (or already superseded) Xtream series stub, return Ep 1 URL."""
    from core import catalog_db

    parsed = parse_xtream_series_url(url)
    if not parsed:
        return None
    if name and _EP_MARKER_RE.search(name):
        return None
    base_url, username, password, series_id, ext = parsed
    host_only = (urllib.parse.urlsplit(base_url).hostname or "").lower()
    if catalog_db.db_exists(path):
        catalog_db.ensure_schema(path)
        with catalog_db._connect(path) as conn:
            rec = conn.execute(
                "SELECT status, first_ep_url FROM xtream_series_expanded WHERE host=? AND series_id=?",
                (host_only, str(series_id)),
            ).fetchone()
            if rec and rec["status"] == "ok" and rec["first_ep_url"]:
                return str(rec["first_ep_url"])
            row = conn.execute(
                "SELECT name, active FROM channels WHERE url=? LIMIT 1", (url,)
            ).fetchone()
            if row:
                if _EP_MARKER_RE.search(str(row["name"] or "")) and int(row["active"] or 0) == 1:
                    return None
                res = expand_stub_url(url, path=path, timeout=timeout)
                if res and res.get("first_url"):
                    return str(res["first_url"])
    return None


def get_or_fetch_item_details(
    *,
    item_id: str = "",
    show_title: str = "",
    kind: str = "",
    category: str = "",
    allow_iptv_fetch: bool = True,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return full cached/on-demand TMDB/Xtream metadata for a show, episode or VOD movie."""
    from core import catalog_db

    out: Dict[str, Any] = {
        "ok": True,
        "found": False,
        "kind": kind or "",
        "title": show_title or "",
    }
    if not catalog_db.db_exists(path):
        return out
    catalog_db.ensure_schema(path)
    cid = str(item_id or "").strip()
    ch_row: Optional[Dict[str, Any]] = None
    if cid:
        rows = catalog_db.get_channels_by_cids([cid], path=path, include_fallbacks=False)
        if rows:
            ch_row = rows[0]

    mt = (kind or (ch_row.get("mediaType") if ch_row else "") or "").strip().lower()
    raw_name = show_title or (ch_row.get("name") if ch_row else "") or ""
    clean_show = _SHOW_PREFIX_RE.sub("", catalog_db.series_show_key(raw_name) or raw_name).strip()
    is_series_ctx = mt in ("series", "show", "episode") or (bool(show_title) and not cid)
    keys_to_check: List[str] = []
    sk = catalog_db.rich_meta_show_key(clean_show or raw_name)
    if cid:
        keys_to_check.extend([f"ep:{cid}", f"vod:{cid}"])
    if sk and is_series_ctx:
        keys_to_check.append(sk)

    rm_map = catalog_db.get_rich_meta_map(keys_to_check, path=path)
    ep_rm = rm_map.get(f"ep:{cid}") if cid else None
    vod_rm = rm_map.get(f"vod:{cid}") if cid else None
    show_rm = rm_map.get(sk) if sk else None

    if is_series_ctx and allow_iptv_fetch and not show_rm and clean_show:
        cand_norms = sorted({
            catalog_db.norm_text(clean_show),
            f"- {catalog_db.norm_text(clean_show)}",
            f"+ {catalog_db.norm_text(clean_show)}",
        })
        with catalog_db._connect(path) as conn:
            stub_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT * FROM channels INDEXED BY idx_channels_active_name_norm
                    WHERE name_norm IN ({','.join('?' for _ in cand_norms)})
                      AND url LIKE '%/series/%'
                    ORDER BY active DESC, priority ASC
                    LIMIT 6
                    """,
                    cand_norms,
                ).fetchall()
            ]
        for sr in stub_rows:
            su = str(sr.get("url") or "")
            parsed_s = parse_xtream_series_url(su)
            if not parsed_s:
                continue
            if int(sr.get("active") or 0) == 1 and is_xtream_series_stub(sr.get("name") or "", su):
                expand_stub_url(su, path=path, timeout=5.5)
            else:
                b_url, u_nm, pw, sid, d_ext = parsed_s
                bundle = fetch_series_bundle(b_url, u_nm, pw, sid, default_ext=d_ext, timeout=5.5)
                if bundle and (bundle.get("info") or bundle.get("episodes")):
                    entries = _build_rich_entries_from_bundle(
                        clean_show,
                        dict(bundle.get("info") or {}),
                        bundle.get("episodes") or [],
                        fallback_logo=str(sr.get("logo") or ""),
                    )
                    if entries:
                        catalog_db.upsert_rich_meta_batch(entries, path=path)
            rm_map = catalog_db.get_rich_meta_map(keys_to_check, path=path)
            ep_rm = rm_map.get(f"ep:{cid}") if cid else None
            show_rm = rm_map.get(sk) if sk else None
            if show_rm or ep_rm:
                break

    if is_series_ctx and clean_show and (not show_rm or not show_rm.get("plot") or not show_rm.get("rating")):
        from core import anime_meta

        cat_hint = category or ((ch_row.get("group") if ch_row else "") or "")
        is_anime_hint = anime_meta.is_anime_category(cat_hint)
        if not is_anime_hint and clean_show:
            # Check quickly whether any channel row matching this show belongs to an Anime group.
            cnorm = catalog_db.norm_text(clean_show)
            if cnorm:
                with catalog_db._connect(path) as conn:
                    hit_a = conn.execute(
                        "SELECT 1 FROM channels WHERE name_norm LIKE ? AND (LOWER(group_name) LIKE '%anime%' OR LOWER(group_name) LIKE '%crunch%') LIMIT 1",
                        (f"{cnorm}%",),
                    ).fetchone()
                is_anime_hint = bool(hit_a)
        if is_anime_hint:
            anime_meta.ensure_anime_show_meta(clean_show, path=path)
            rm_map = catalog_db.get_rich_meta_map(keys_to_check, path=path)
            ep_rm = rm_map.get(f"ep:{cid}") if cid else None
            show_rm = rm_map.get(sk) if sk else None

    elif not is_series_ctx and allow_iptv_fetch and cid and not vod_rm and ch_row:
        parsed_v = parse_xtream_vod_url(ch_row.get("url") or "")
        if parsed_v:
            b_url, u_nm, pw, vid, _ = parsed_v
            vinfo = fetch_vod_info(b_url, u_nm, pw, vid, timeout=5.0)
            if vinfo:
                catalog_db.upsert_rich_meta_batch([{
                    "key": f"vod:{cid}",
                    "kind": "vod",
                    "title": vinfo.get("title") or raw_name,
                    "plot": vinfo.get("plot") or "",
                    "genre": vinfo.get("genre") or "",
                    "release_date": vinfo.get("release_date") or "",
                    "year": int(vinfo.get("year") or ch_row.get("year") or 0),
                    "rating": vinfo.get("rating") or 0.0,
                    "duration_secs": int(vinfo.get("duration_secs") or 0),
                    "duration": vinfo.get("duration") or "",
                    "cast_names": vinfo.get("cast_names") or "",
                    "director": vinfo.get("director") or "",
                    "trailer_id": vinfo.get("trailer_id") or "",
                    "backdrop": vinfo.get("backdrop") or "",
                    "cover": vinfo.get("cover") or "",
                    "tmdb_id": vinfo.get("tmdb_id") or "",
                    "added_ts": int(vinfo.get("added_ts") or 0),
                }], path=path)
                rm_map = catalog_db.get_rich_meta_map([f"vod:{cid}"], path=path)
                vod_rm = rm_map.get(f"vod:{cid}")

    primary = ep_rm or vod_rm or show_rm
    secondary = show_rm if ep_rm else None
    merged: Dict[str, Any] = {
        "ok": True,
        "found": bool(primary or secondary or ch_row),
        "id": cid,
        "kind": "series" if is_series_ctx else (mt or "vod"),
        "title": clean_show if (is_series_ctx and show_title and not cid) else (
            (ch_row.get("name") if ch_row else "") or show_title or ""
        ),
        "showTitle": clean_show,
        "group": (ch_row.get("group") if ch_row else "") or "",
        "quality": (ch_row.get("quality") if ch_row else "") or "",
        "audio": (ch_row.get("audio") if ch_row else "") or "",
        "codec": (ch_row.get("codec") if ch_row else "") or "",
        "genre": (ch_row.get("genre") if ch_row else "") or "",
        "cover": (ch_row.get("logo") if ch_row else "") or "",
        "plot": "",
        "showPlot": (secondary.get("plot") if secondary else "") or (show_rm.get("plot") if show_rm else ""),
        "tmdbGenre": "",
        "releaseDate": "",
        "year": int((ch_row.get("year") if ch_row else 0) or 0),
        "rating": 0,
        "episodesCount": int((show_rm.get("episodesCount") if show_rm else 0) or 0),
        "duration": "",
        "durationSecs": 0,
        "cast": "",
        "director": "",
        "trailerId": "",
        "backdrop": "",
    }
    for src in (secondary, primary):
        if not src:
            continue
        for fld in ("plot", "tmdbGenre", "releaseDate", "duration", "cast", "director", "trailerId", "backdrop", "cover"):
            if not merged[fld] and src.get(fld):
                merged[fld] = src[fld]
        if not merged["year"] and int(src.get("year") or 0) > 0:
            merged["year"] = int(src["year"])
        if not merged["rating"] and src.get("rating"):
            merged["rating"] = src["rating"]
        if not merged["durationSecs"] and int(src.get("durationSecs") or 0) > 0:
            merged["durationSecs"] = int(src["durationSecs"])
    if ch_row and merged["kind"] == "live":
        merged["nowProgram"] = ch_row.get("nowProgram") or ""
        merged["nextProgram"] = ch_row.get("nextProgram") or ""
        merged["nowTimeRange"] = ch_row.get("nowTimeRange") or ""
    return merged
