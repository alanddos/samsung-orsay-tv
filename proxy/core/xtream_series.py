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
_EP_MARKER_RE = re.compile(
    r"(?:[st]\d{1,2}\s*e\d{1,3}|\b\d{1,2}\s*x\s*\d{1,3}|\b(?:ep\.?|epis[oó]dio)\s*\d+)",
    re.I,
)
_EP_AFTER_TAG_RE = re.compile(
    r"(?:[st]\d{1,2}\s*e\d{1,3}|\b\d{1,2}\s*x\s*\d{1,3})(?!\d)\s*[-–—:|•\s]+(.+)$",
    re.I,
)
_GENERIC_EP_SUB_RE = re.compile(r"^(?:ep\.?|epis[oó]dio|episode)\s*\d+$", re.I)
_XTREAM_UA = "IPTVSmartersPlayer"

_LOCKS_GUARD = threading.Lock()
_HOST_SERIES_LOCKS: Dict[Tuple[str, str], threading.Lock] = {}
_PROBE_INFO_CACHE_LOCK = threading.Lock()
_PROBE_INFO_CACHE: Dict[Tuple[str, str], Tuple[float, Optional[List[Dict[str, Any]]]]] = {}
_PROBE_INFO_TTL = 120.0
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


def fetch_series_episodes(
    base_url: str,
    username: str,
    password: str,
    series_id: str,
    default_ext: str = "mp4",
    timeout: float = 8.0,
) -> Optional[List[Dict[str, Any]]]:
    """Query Xtream ``get_series_info`` and return sorted playable episodes.

    Returns ``None`` on network/HTTP/JSON error so callers can distinguish an
    unreachable server from a valid empty response (``[]``).
    """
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

    episodes_blob = data.get("episodes")
    if not episodes_blob:
        return []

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
        return []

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
                },
            )
        )

    parsed_eps.sort(key=lambda row: (row[0], row[1], row[2]))
    return [row[3] for row in parsed_eps]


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
                            conn.execute(
                                "UPDATE channels SET active=0, updated_at=? WHERE url=?",
                                (now, url),
                            )
                            conn.commit()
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
        with catalog_db._connect(path) as conn:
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
                        year,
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

        delta = len(eps) - deactivated
        catalog_db.invalidate_series_category_cache(group_name, path=path, delta_count=delta)
        return {
            "expanded": True,
            "ep_count": len(eps),
            "first_url": first_ep_url,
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
