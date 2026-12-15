"""SQLite catalog for IPTV playlists.

The catalog is intentionally independent from the Flask routes: the same module
is used by the proxy, by the full importer and by the incremental health checker.
A single SQLite file keeps hundreds of thousands of channels cheap to query and
survives process restarts.

Schema summary:
  sources         one row per imported playlist/profile URL
  channels        unique stream URL + display metadata
  channel_health  latest probe/playback status per channel
  hosts           provider-level TCP health (dead host quarantine)
  meta            small key/value store (schema version, counters)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from core.channel_health import (
    channel_id_for_url,
    normalize_category,
    parse_quality_from_name,
)
from core.sanitize import clean_public_url, clean_text, safe_urlopen

SCHEMA_VERSION = 1
_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')

_CHANNEL_KINDS = ("live", "vod", "radio")

_LIVE_GROUP_TOKENS = (
    "CANAIS",
    "CANAL:",
    "CANAIS:",
    "ESPORTE",
    "PPV",
    "GLOBO",
    "ESPN",
    "HBO",
    "TELECINE",
    "PREMIERE",
    "DISCOVERY",
    "NOTICIA",
    "NOTÍCIA",
    "INFANTIL",
    "ABERTOS",
    "24H",
    "UFC",
    "NBA",
    "CHAMPIONS",
    "SPORTV",
)
_VOD_GROUP_TOKENS = (
    "FILME",
    "SÉRIE",
    "SERIE",
    "NOVELA",
    "ANIME",
    "ANIMÊ",
    "LANÇAMENTO",
    "LANCAMENTO",
    "TEMPORADA",
    "DOCUMENTÁRIO",
    "DOCUMENTARIO",
)
_RADIO_GROUP_TOKENS = ("RÁDIO", "RADIO", "RÁDIOS", "RADIOS")


def db_path() -> Path:
    override = (os.environ.get("CATALOG_DB") or "").strip()
    if override:
        return Path(override)
    cache = Path(os.environ.get("CACHE_DIR", "/app/cache"))
    return cache / "catalog.db"


def _connect(path: Optional[Path] = None) -> sqlite3.Connection:
    target = Path(path) if path else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


_SCHEMA_READY: set = set()


def ensure_schema(path: Optional[Path] = None) -> None:
    target = str(Path(path) if path else db_path())
    if target in _SCHEMA_READY:
        return
    with _connect(path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_key TEXT NOT NULL UNIQUE,
                label TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                kind_hint TEXT NOT NULL DEFAULT 'mixed',
                priority INTEGER NOT NULL DEFAULT 0,
                enabled INTEGER NOT NULL DEFAULT 1,
                raw_count INTEGER NOT NULL DEFAULT 0,
                imported_count INTEGER NOT NULL DEFAULT 0,
                duplicates_removed INTEGER NOT NULL DEFAULT 0,
                last_import_at INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS channels (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL DEFAULT 'Canal',
                name_norm TEXT NOT NULL DEFAULT '',
                group_key TEXT NOT NULL DEFAULT '',
                group_name TEXT NOT NULL DEFAULT 'Outros',
                raw_group TEXT NOT NULL DEFAULT '',
                quality TEXT NOT NULL DEFAULT 'Auto',
                height INTEGER NOT NULL DEFAULT 0,
                logo TEXT NOT NULL DEFAULT '',
                tvg_id TEXT NOT NULL DEFAULT '',
                source_key TEXT NOT NULL DEFAULT '',
                source_name TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT 'live',
                priority INTEGER NOT NULL DEFAULT 0,
                host TEXT NOT NULL DEFAULT '',
                port INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_channels_group
                ON channels(active, group_name, name);
            CREATE INDEX IF NOT EXISTS idx_channels_group_order
                ON channels(active, group_name COLLATE NOCASE, priority,
                            name COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_channels_kind
                ON channels(active, kind);
            CREATE INDEX IF NOT EXISTS idx_channels_quality
                ON channels(active, quality);
            CREATE INDEX IF NOT EXISTS idx_channels_source
                ON channels(source_key);
            CREATE INDEX IF NOT EXISTS idx_channels_host
                ON channels(host, port);
            CREATE INDEX IF NOT EXISTS idx_channels_name
                ON channels(name);
            CREATE INDEX IF NOT EXISTS idx_channels_priority_name
                ON channels(active, priority, name);

            CREATE TABLE IF NOT EXISTS channel_health (
                channel_id TEXT PRIMARY KEY,
                url TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'unknown',
                ok_plays INTEGER NOT NULL DEFAULT 0,
                stalls INTEGER NOT NULL DEFAULT 0,
                errors INTEGER NOT NULL DEFAULT 0,
                avg_kbps REAL NOT NULL DEFAULT 0,
                ttfb_ms INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                fail_streak INTEGER NOT NULL DEFAULT 0,
                checked_at INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_health_checked
                ON channel_health(checked_at);
            CREATE INDEX IF NOT EXISTS idx_health_status
                ON channel_health(status);

            CREATE TABLE IF NOT EXISTS hosts (
                host TEXT NOT NULL,
                port INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'unknown',
                fail_count INTEGER NOT NULL DEFAULT 0,
                last_ok INTEGER NOT NULL DEFAULT 0,
                last_check INTEGER NOT NULL DEFAULT 0,
                next_check INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(host, port)
            );
            """
        )
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(SCHEMA_VERSION),),
        )
        # Tiny in-place migrations for DBs created by earlier builds.
        cols = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(sources)").fetchall()
        }
        if "duplicates_removed" not in cols:
            conn.execute(
                "ALTER TABLE sources ADD COLUMN duplicates_removed "
                "INTEGER NOT NULL DEFAULT 0"
            )
        ccols = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(channels)").fetchall()
        }
        if "name_norm" not in ccols:
            conn.execute(
                "ALTER TABLE channels ADD COLUMN name_norm TEXT NOT NULL DEFAULT ''"
            )
        if "group_key" not in ccols:
            conn.execute(
                "ALTER TABLE channels ADD COLUMN group_key TEXT NOT NULL DEFAULT ''"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_group_key "
                "ON channels(active, group_key, priority)"
            )
        hcols = {
            str(r[1])
            for r in conn.execute("PRAGMA table_info(channel_health)").fetchall()
        }
        if "fail_streak" not in hcols:
            conn.execute(
                "ALTER TABLE channel_health ADD COLUMN fail_streak "
                "INTEGER NOT NULL DEFAULT 0"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_channels_name_norm ON channels(name_norm)"
        )
        conn.commit()
    _SCHEMA_READY.add(target)


def db_exists(path: Optional[Path] = None) -> bool:
    target = Path(path) if path else db_path()
    try:
        return target.is_file() and target.stat().st_size > 0
    except OSError:
        return False


def catalog_ready(path: Optional[Path] = None) -> bool:
    """True when the DB exists and has at least one active channel."""
    if not db_exists(path):
        return False
    try:
        with _connect(path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM channels WHERE active=1"
            ).fetchone()
            return bool(row and row[0] > 0)
    except sqlite3.Error:
        return False


# ---------------------------------------------------------------------------
# Parsing / import
# ---------------------------------------------------------------------------


def norm_text(value: str) -> str:
    """Lowercase, accent-free text for case/accents-insensitive search."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


_SERIES_EP_SUFFIX_RE = re.compile(r"\s*[ST]\d{1,2}\s*E\d{1,3}.*$", re.I)
_SERIES_ALT_EP_RE = re.compile(r"\s+\d{1,2}\s*x\s*\d{1,3}.*$", re.I)
_SERIES_EP_WORD_RE = re.compile(r"\s*\b(?:ep\.?|epis[oó]dio)\s*\d+.*$", re.I)
_SERIES_YEAR_RE = re.compile(r"\s*\(\s*\d{4}\s*\)")
_SERIES_SEP_RE = re.compile(r"[\s\-–—:|•]+$")
_SERIES_SPACES_RE = re.compile(r"\s+")


def series_show_key(title: str) -> str:
    """Show name behind an episode title (mirrors UI.seriesShowKey)."""
    text = _SERIES_EP_SUFFIX_RE.sub("", str(title or ""))
    text = _SERIES_ALT_EP_RE.sub("", text)
    text = _SERIES_EP_WORD_RE.sub("", text)
    text = _SERIES_YEAR_RE.sub("", text)
    text = _SERIES_SPACES_RE.sub(" ", text).strip()
    return _SERIES_SEP_RE.sub("", text).strip()


def channel_group_key(name: str, group: str) -> str:
    """Stable key for equivalent channels across providers (name + category)."""
    raw = norm_text(name) + "|" + norm_text(group)
    return hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]


def source_key_for_url(url: str) -> str:
    """Stable source key shared by the importer, sync and removal routes."""
    return "remote:" + hashlib.sha1((url or "").strip().encode("utf-8")).hexdigest()[:16]


def _host_port(url: str) -> Tuple[str, int]:
    try:
        parsed = urllib.parse.urlsplit(url or "")
        scheme = (parsed.scheme or "http").lower()
        port = parsed.port or (443 if scheme == "https" else 554 if scheme == "rtsp" else 80)
        return ((parsed.hostname or "").lower(), int(port))
    except ValueError:
        return ("", 0)


def classify_kind(raw_group: str, name: str, url: str) -> str:
    """Classify an entry as live channel, VOD or radio using its group title."""
    group = (raw_group or "").upper()
    if any(tok in group for tok in _RADIO_GROUP_TOKENS):
        return "radio"
    # A direct media file is always on-demand, even when a sloppy group-title
    # says "CANAIS". This keeps VOD out of routine health maintenance.
    low_url = (url or "").lower().split("?", 1)[0]
    if any(low_url.endswith(ext) for ext in (".mp4", ".mkv", ".avi", ".mov", ".m4v")):
        return "vod"
    # Live markers win over "filmes" because groups such as
    # "CANAIS: FILMES E SÉRIES" are live movie channels.
    if any(tok in group for tok in _LIVE_GROUP_TOKENS):
        return "live"
    if any(tok in group for tok in _VOD_GROUP_TOKENS):
        return "vod"
    return "live"


def iter_m3u_entries(
    stream: Iterable[bytes],
    source_name: str,
) -> Iterable[Dict[str, Any]]:
    """Yield sanitized entries from a binary M3U stream without buffering it."""
    pending_name = ""
    pending_group = source_name
    pending_logo = ""
    pending_tvg_id = ""

    for raw_line in stream:
        try:
            line = raw_line.decode("utf-8", errors="ignore").strip()
        except Exception:
            continue
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            attrs = dict(_ATTR_RE.findall(line))
            pending_group = clean_text(
                attrs.get("group-title") or source_name, 60, source_name
            )
            pending_logo = clean_public_url(
                attrs.get("tvg-logo") or "", 1000, ("http", "https")
            )
            pending_tvg_id = clean_text(attrs.get("tvg-id") or "", 80, "")
            comma_idx = line.find(",")
            pending_name = (
                clean_text(line[comma_idx + 1 :], 120, "Canal")
                if comma_idx != -1
                else "Canal"
            )
            continue
        if line.startswith("#"):
            continue
        if not line.startswith(("http://", "https://", "rtsp://")):
            continue

        stream_url = clean_public_url(line, 2000, ("http", "https", "rtsp"))
        name = pending_name or "Canal"
        group = pending_group or source_name
        logo = pending_logo
        tvg_id = pending_tvg_id
        pending_name = ""
        pending_group = source_name
        pending_logo = ""
        pending_tvg_id = ""

        if not stream_url:
            continue
        host, port = _host_port(stream_url)
        quality, height = parse_quality_from_name(name)
        yield {
            "id": channel_id_for_url(stream_url),
            "url": stream_url,
            "name": name,
            "nameNorm": norm_text(name),
            "groupKey": channel_group_key(name, group),
            "group": normalize_category(group),
            "rawGroup": group,
            "quality": quality,
            "height": height,
            "logo": logo,
            "tvgId": tvg_id,
            "kind": classify_kind(group, name, stream_url),
            "host": host,
            "port": port,
        }


_TAKE_EXCLUDED = (
    "(excluded.priority < channels.priority OR "
    "(excluded.priority = channels.priority AND "
    "excluded.source_key = channels.source_key))"
)


def _batch_upsert(conn: sqlite3.Connection, rows: Sequence[Tuple[Any, ...]]) -> None:
    if not rows:
        return
    conn.executemany(
        f"""
        INSERT INTO channels (
            id, url, name, name_norm, group_key, group_name, raw_group, quality,
            height, logo, tvg_id, source_key, source_name, kind, priority, host,
            port, active, created_at, updated_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)
        ON CONFLICT(url) DO UPDATE SET
            name=CASE WHEN {_TAKE_EXCLUDED}
                      THEN excluded.name ELSE channels.name END,
            name_norm=CASE WHEN {_TAKE_EXCLUDED}
                           THEN excluded.name_norm ELSE channels.name_norm END,
            group_key=CASE WHEN {_TAKE_EXCLUDED}
                           THEN excluded.group_key ELSE channels.group_key END,
            group_name=CASE WHEN {_TAKE_EXCLUDED}
                            THEN excluded.group_name ELSE channels.group_name END,
            raw_group=CASE WHEN {_TAKE_EXCLUDED}
                           THEN excluded.raw_group ELSE channels.raw_group END,
            quality=CASE WHEN {_TAKE_EXCLUDED} AND excluded.height > 0
                         THEN excluded.quality ELSE channels.quality END,
            height=CASE WHEN {_TAKE_EXCLUDED} AND excluded.height > 0
                        THEN excluded.height ELSE channels.height END,
            logo=CASE WHEN ({_TAKE_EXCLUDED}) OR channels.logo = ''
                      THEN excluded.logo ELSE channels.logo END,
            tvg_id=CASE WHEN {_TAKE_EXCLUDED}
                        THEN excluded.tvg_id ELSE channels.tvg_id END,
            source_key=CASE WHEN {_TAKE_EXCLUDED}
                            THEN excluded.source_key ELSE channels.source_key END,
            source_name=CASE WHEN {_TAKE_EXCLUDED}
                             THEN excluded.source_name ELSE channels.source_name END,
            priority=MIN(channels.priority, excluded.priority),
            kind=CASE WHEN {_TAKE_EXCLUDED}
                      THEN excluded.kind ELSE channels.kind END,
            host=CASE WHEN {_TAKE_EXCLUDED} AND excluded.host <> ''
                      THEN excluded.host ELSE channels.host END,
            port=CASE WHEN {_TAKE_EXCLUDED} AND excluded.port > 0
                      THEN excluded.port ELSE channels.port END,
            active=1,
            updated_at=excluded.updated_at
        """,
        rows,
    )


def backfill_group_keys(path: Optional[Path] = None) -> int:
    """Fill group_key for channels imported before URL fallback grouping."""
    if not db_exists(path):
        return 0
    updated = 0
    with _connect(path) as conn:
        while True:
            rows = conn.execute(
                "SELECT id, name, group_name FROM channels WHERE group_key='' LIMIT 5000"
            ).fetchall()
            if not rows:
                break
            conn.executemany(
                "UPDATE channels SET group_key=? WHERE id=?",
                [
                    (channel_group_key(r["name"], r["group_name"]), r["id"])
                    for r in rows
                ],
            )
            conn.commit()
            updated += len(rows)
    if updated:
        invalidate_query_cache()
    return updated


def backfill_name_norms(path: Optional[Path] = None) -> int:
    """Fill name_norm for rows imported before accent-free search existed."""
    if not db_exists(path):
        return 0
    updated = 0
    with _connect(path) as conn:
        while True:
            rows = conn.execute(
                "SELECT id, name FROM channels WHERE name_norm='' LIMIT 5000"
            ).fetchall()
            if not rows:
                break
            conn.executemany(
                "UPDATE channels SET name_norm=? WHERE id=?",
                [(norm_text(r["name"]), r["id"]) for r in rows],
            )
            conn.commit()
            updated += len(rows)
    if updated:
        invalidate_query_cache()
    return updated


def import_stream(
    stream: Iterable[bytes],
    source_key: str,
    label: str,
    source_url: str = "",
    priority: int = 0,
    kind_hint: str = "mixed",
    path: Optional[Path] = None,
    batch_size: int = 2000,
    progress: Optional[Any] = None,
) -> Dict[str, int]:
    """Import a binary M3U stream into the catalog, batched in transactions."""
    ensure_schema(path)
    now = int(time.time())
    raw_count = 0
    imported = 0
    invalid = 0
    duplicates = 0
    seen_urls: set = set()
    batch: List[Tuple[Any, ...]] = []

    with _connect(path) as conn:
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(
            """
            INSERT INTO sources(source_key, label, url, kind_hint, priority,
                                last_import_at, last_error)
            VALUES (?,?,?,?,?,?,'')
            ON CONFLICT(source_key) DO UPDATE SET
                label=excluded.label,
                url=excluded.url,
                kind_hint=excluded.kind_hint,
                priority=excluded.priority,
                last_import_at=excluded.last_import_at,
                last_error=''
            """,
            (source_key, label, source_url, kind_hint, priority, now),
        )

        for entry in iter_m3u_entries(stream, label):
            raw_count += 1
            if not entry.get("url") or not entry.get("id"):
                invalid += 1
                continue
            if entry["url"] in seen_urls:
                duplicates += 1
                continue
            seen_urls.add(entry["url"])
            batch.append(
                (
                    entry["id"],
                    entry["url"],
                    entry["name"],
                    norm_text(entry["name"]),
                    entry["groupKey"],
                    entry["group"],
                    entry["rawGroup"],
                    entry["quality"],
                    int(entry["height"] or 0),
                    entry["logo"],
                    entry["tvgId"],
                    source_key,
                    label,
                    entry["kind"],
                    priority,
                    entry["host"],
                    int(entry["port"] or 0),
                    now,
                    now,
                )
            )
            if len(batch) >= batch_size:
                _batch_upsert(conn, batch)
                imported += len(batch)
                batch.clear()
                conn.commit()
                if progress:
                    progress(imported)

        if batch:
            _batch_upsert(conn, batch)
            imported += len(batch)
            batch.clear()
            conn.commit()

        count_row = conn.execute(
            "SELECT COUNT(*) FROM channels WHERE source_key=? AND active=1",
            (source_key,),
        ).fetchone()
        owned = int(count_row[0]) if count_row else 0
        conn.execute(
            "UPDATE sources SET raw_count=?, imported_count=?, "
            "duplicates_removed=?, last_import_at=? WHERE source_key=?",
            (raw_count, owned, duplicates, now, source_key),
        )
        conn.execute(
            "INSERT INTO meta(key,value) VALUES('last_import_at',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(now),),
        )
        conn.commit()

    invalidate_query_cache()
    return {
        "raw_count": raw_count,
        "imported": imported,
        "owned": owned,
        "invalid": invalid,
        "duplicates": duplicates,
    }


def import_url(
    url: str,
    label: str,
    source_key: Optional[str] = None,
    priority: int = 0,
    kind_hint: str = "mixed",
    path: Optional[Path] = None,
    timeout: float = 120.0,
    progress: Optional[Any] = None,
) -> Dict[str, int]:
    """Stream a remote M3U directly into the catalog."""
    key = source_key or source_key_for_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 MeuTV"})
    with safe_urlopen(req, timeout=timeout) as resp:
        result = import_stream(
            resp,
            key,
            label,
            source_url=url,
            priority=priority,
            kind_hint=kind_hint,
            path=path,
            progress=progress,
        )
    return result


def import_file(
    file_path: str,
    label: str,
    source_key: Optional[str] = None,
    priority: int = 0,
    kind_hint: str = "mixed",
    path: Optional[Path] = None,
    progress: Optional[Any] = None,
) -> Dict[str, int]:
    key = source_key or ("file:" + Path(file_path).name)
    with open(file_path, "rb") as fh:
        return import_stream(
            fh,
            key,
            label,
            source_url=file_path,
            priority=priority,
            kind_hint=kind_hint,
            path=path,
            progress=progress,
        )


def import_text(
    text: str,
    label: str,
    source_key: str,
    source_url: str = "",
    priority: int = 0,
    kind_hint: str = "mixed",
    path: Optional[Path] = None,
) -> Dict[str, int]:
    data = (text or "").encode("utf-8", errors="ignore")
    return import_stream(
        data.splitlines(keepends=True),
        source_key,
        label,
        source_url=source_url,
        priority=priority,
        kind_hint=kind_hint,
        path=path,
    )


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _visibility_clauses(
    hide_bad: bool, hide_unstable: bool, allowed_health: Optional[set] = None
) -> Tuple[List[str], List[Any]]:
    clauses: List[str] = ["c.active=1"]
    params: List[Any] = []
    if hide_bad:
        clauses.append("COALESCE(h.status,'unknown') <> 'bad'")
    if hide_unstable:
        clauses.append("COALESCE(h.status,'unknown') <> 'unstable'")
    if allowed_health:
        cleaned = [s for s in allowed_health if s in ("ok", "unstable", "bad", "unknown")]
        if cleaned:
            clauses.append(
                "COALESCE(h.status,'unknown') IN (%s)"
                % ",".join("?" for _ in cleaned)
            )
            params.extend(cleaned)
    return clauses, params


def _quality_clause(quality_filter: str) -> Tuple[Optional[str], List[Any]]:
    q = (quality_filter or "").strip().lower()
    if not q or q == "todas":
        return None, []
    if q == "estaveis":
        return "COALESCE(h.status,'unknown') IN ('ok','unknown')", []
    if q == "hd":
        return "c.quality IN ('4K','1080p','720p')", []
    return "LOWER(c.quality)=?", [q]


_FACETS_CACHE: Dict[Any, Tuple[float, Dict[str, Dict[str, int]]]] = {}
_BASE_FACETS_CACHE: Dict[str, Tuple[float, Dict[str, Dict[str, int]]]] = {}
_STATS_CACHE: Dict[str, Tuple[float, Dict[str, int]]] = {}
_QUERY_CACHE_TTL = 20.0
_FACETS_TTL = 300.0
_BASE_FACETS_TTL = 86400.0


def invalidate_query_cache() -> None:
    """Drop cached aggregates after catalog writes."""
    _FACETS_CACHE.clear()
    _BASE_FACETS_CACHE.clear()
    _STATS_CACHE.clear()
    _SERIES_CACHE.clear()
    try:
        with _connect() as conn:
            conn.execute("DELETE FROM meta WHERE key='base_facets_v1'")
            conn.execute("DELETE FROM meta WHERE key='base_facets_v2'")
            conn.execute("DELETE FROM meta WHERE key='series_cache_v1'")
            conn.commit()
    except Exception:
        pass


def invalidate_health_cache() -> None:
    """Drop only health-dependent aggregates, keeping category facets.

    The catalog checker writes health batches continuously. Clearing the
    facets cache on every batch forced a full GROUP BY over 600k rows and made
    the categories endpoint take seconds. Facets already expire by TTL.
    """
    _STATS_CACHE.clear()


def invalidate_facets_cache() -> None:
    """Force category counts to be rebuilt after a bulk health recovery.

    This is only used when a whole host comes back online; doing it on every
    health batch would bring back the 600k-row GROUP BY stall.
    """
    _FACETS_CACHE.clear()


def stats(path: Optional[Path] = None) -> Dict[str, int]:
    key = str(path or db_path())
    cached = _STATS_CACHE.get(key)
    if cached and (time.time() - cached[0]) < _QUERY_CACHE_TTL:
        return cached[1]
    if not db_exists(path):
        result = {
            "raw_total": 0,
            "hidden_bad": 0,
            "unstable": 0,
            "ok": 0,
            "duplicates_removed": 0,
            "source_raw_total": 0,
            "source_imported_total": 0,
        }
    else:
        with _connect(path) as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM channels WHERE active=1"
            ).fetchone()
            # Health rows are only a few thousand even in a 600k channel catalog,
            # so aggregate them separately instead of joining every channel.
            rows = conn.execute(
                """
                SELECT h.status, COUNT(*)
                FROM channel_health h
                JOIN channels c ON c.id=h.channel_id
                WHERE c.active=1
                GROUP BY h.status
                """
            ).fetchall()
            by_status = {str(r[0] or "unknown"): int(r[1] or 0) for r in rows}
            src = conn.execute(
                "SELECT COALESCE(SUM(raw_count),0), COALESCE(SUM(imported_count),0), "
                "COALESCE(SUM(duplicates_removed),0) FROM sources"
            ).fetchone()
        result = {
            "raw_total": int(total[0]) if total else 0,
            "hidden_bad": by_status.get("bad", 0),
            "unstable": by_status.get("unstable", 0),
            "ok": by_status.get("ok", 0),
            "duplicates_removed": int(src[2] or 0) if src else 0,
            "source_raw_total": int(src[0] or 0) if src else 0,
            "source_imported_total": int(src[1] or 0) if src else 0,
        }
    _STATS_CACHE[key] = (time.time(), result)
    return result


def facets(
    hide_bad: bool = True,
    hide_unstable: bool = False,
    path: Optional[Path] = None,
) -> Dict[str, Dict[str, int]]:
    """Return category and quality counts for the visible catalog.

    Counting is done from the index-only base totals and then adjusted by the
    (small) health table. Joining 600k channels against health forced a full
    scan and took seconds on every cache expiry.
    """
    key = (str(path or db_path()), bool(hide_bad), bool(hide_unstable))
    cached = _FACETS_CACHE.get(key)
    if cached and (time.time() - cached[0]) < _FACETS_TTL:
        return cached[1]
    if not db_exists(path):
        result = {"categories": {}, "qualities": {}}
        _FACETS_CACHE[key] = (time.time(), result)
        return result
    with _connect(path) as conn:
        base_key = str(path or db_path())
        base = _BASE_FACETS_CACHE.get(base_key)
        if not base or (time.time() - base[0]) >= _BASE_FACETS_TTL:
            stored = None
            try:
                row = conn.execute(
                    "SELECT value FROM meta WHERE key='base_facets_v2'"
                ).fetchone()
                if row and row[0]:
                    stored = json.loads(row[0])
            except Exception:
                stored = None
            if (
                isinstance(stored, dict)
                and isinstance(stored.get("categories"), dict)
                and isinstance(stored.get("qualities"), dict)
            ):
                base = (time.time(), stored)
            else:
                base_cats = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT MAX(c.group_name), COUNT(*) FROM channels c "
                        "INDEXED BY idx_channels_group_order "
                        "WHERE c.active=1 "
                        "GROUP BY c.group_name COLLATE NOCASE"
                    ).fetchall()
                }
                base_quals = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT c.quality, COUNT(*) FROM channels c "
                        "WHERE c.active=1 GROUP BY c.quality"
                    ).fetchall()
                }
                base = (
                    time.time(),
                    {"categories": base_cats, "qualities": base_quals},
                )
                try:
                    conn.execute(
                        "INSERT INTO meta(key,value) VALUES('base_facets_v2',?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (json.dumps(base[1]),),
                    )
                    conn.commit()
                except Exception:
                    pass
            _BASE_FACETS_CACHE[base_key] = base
        cats = dict(base[1]["categories"])
        quals = dict(base[1]["qualities"])
        excluded = set()
        if hide_bad:
            excluded.add("bad")
        if hide_unstable:
            excluded.add("unstable")
        if excluded:
            # Health has only a few thousand rows; start from it and probe the
            # channel by primary key. CROSS JOIN prevents SQLite from inverting
            # the order and scanning all 600k channels.
            rows = conn.execute(
                "SELECT c.group_name, c.quality, h.status, COUNT(*) "
                "FROM channel_health h CROSS JOIN channels c "
                "WHERE c.id=h.channel_id AND c.active=1 "
                "GROUP BY c.group_name COLLATE NOCASE, c.quality, h.status"
            ).fetchall()
            by_lower = {str(k).lower(): str(k) for k in cats}
            for r in rows:
                status = str(r[2] or "unknown")
                if status not in excluded:
                    continue
                n = int(r[3] or 0)
                g = str(r[0])
                gkey = by_lower.get(g.lower())
                q = str(r[1])
                if gkey and gkey in cats:
                    cats[gkey] = max(0, cats[gkey] - n)
                if q in quals:
                    quals[q] = max(0, quals[q] - n)
            # Keep categories that lost every visible channel: dropping them
            # made Dorama/Turcas/Netflix disappear from the home entirely.
            # They render as "Sem canais agora" and stay reachable.
            quals = {k: v for k, v in quals.items() if v > 0}
    result = {"categories": cats, "qualities": quals}
    _FACETS_CACHE[key] = (time.time(), result)
    return result


def _logo_proxy_url(logo: str) -> str:
    if not logo:
        return ""
    return "/logo?b64=" + base64.b64encode(str(logo).encode("utf-8")).decode("ascii")


def _row_to_channel(row: sqlite3.Row) -> Dict[str, Any]:
    url = row["url"] or ""
    name = row["name"] or "Canal"
    group = row["group_name"] or "Outros"
    logo = row["logo"] or ""
    logo_proxy = _logo_proxy_url(logo)
    b64_stream = base64.b64encode(url.encode("utf-8")).decode("ascii")
    stream_path = (
        f"/stream.ts?b64={b64_stream}"
        f"&name={urllib.parse.quote(name)}"
        f"&group={urllib.parse.quote(group)}"
        + (f"&logo={urllib.parse.quote(logo_proxy)}" if logo_proxy else "")
    )
    health = row["health"] or "unknown"
    quality = row["quality"] or "Auto"
    height = int(row["height"] or 0)
    probed_h = int(row["h_height"] or 0)
    if probed_h > 0:
        quality, height = parse_quality_from_name(name, probed_h)
    return {
        "id": row["id"],
        "kind": row["kind"] or "live",
        "name": name,
        "group": group,
        "rawGroup": row["raw_group"] or group,
        "quality": quality,
        "height": height,
        "health": health,
        "avgKbps": row["h_avg_kbps"] or 0,
        "stalls": row["h_stalls"] or 0,
        "ttfbMs": row["h_ttfb_ms"] or 0,
        "priority": int(row["priority"] or 0),
        "logo": logo_proxy,
        "tvgId": row["tvg_id"] or "",
        "url": url,
        "streamPath": stream_path,
    }


_SELECT_CHANNEL = """
    SELECT c.*, COALESCE(h.status,'unknown') AS health,
           h.avg_kbps AS h_avg_kbps, h.stalls AS h_stalls,
           h.ttfb_ms AS h_ttfb_ms, h.height AS h_height
    FROM channels c
    LEFT JOIN channel_health h ON h.channel_id=c.id
"""


def fallbacks_for_channels(
    rows: Sequence[sqlite3.Row], path: Optional[Path] = None, per_group: int = 5
) -> Dict[str, List[Dict[str, Any]]]:
    """Alternative URLs for the same channel (normalized name + category)."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    keys = sorted({str(r["group_key"] or "") for r in rows if r["group_key"]})
    current_ids = {str(r["id"]) for r in rows}
    if not keys or not db_exists(path):
        return out
    for start in range(0, len(keys), 400):
        chunk = keys[start : start + 400]
        with _connect(path) as conn:
            found = conn.execute(
                f"""
                SELECT c.*, COALESCE(h.status,'unknown') AS health,
                       h.avg_kbps AS h_avg_kbps, h.stalls AS h_stalls,
                       h.ttfb_ms AS h_ttfb_ms, h.height AS h_height
                FROM channels c
                LEFT JOIN channel_health h ON h.channel_id=c.id
                WHERE c.active=1
                  AND c.group_key IN ({','.join('?' for _ in chunk)})
                ORDER BY c.group_key, c.priority ASC, c.name COLLATE NOCASE ASC
                LIMIT ?
                """,
                chunk + [max(50, len(chunk) * per_group * 4)],
            ).fetchall()
        for r in found:
            if str(r["id"]) in current_ids or str(r["health"] or "") == "bad":
                continue
            key = str(r["group_key"])
            bucket = out.setdefault(key, [])
            if len(bucket) >= per_group:
                continue
            ch = _row_to_channel(r)
            bucket.append({
                "id": ch["id"],
                "url": ch["url"],
                "name": ch["name"],
                "group": ch["group"],
                "quality": ch["quality"],
                "health": ch["health"],
                "logo": ch["logo"],
                "streamPath": ch["streamPath"],
            })
            if len(out[key]) >= per_group:
                continue
    return out


def _channels_with_fallbacks(rows: Sequence[sqlite3.Row], path: Optional[Path] = None) -> List[Dict[str, Any]]:
    channels = []
    for r in rows:
        ch = _row_to_channel(r)
        ch["groupKey"] = str(r["group_key"] or "")
        ch["fallbacks"] = []
        channels.append(ch)
    fallbacks = fallbacks_for_channels(rows, path=path)
    for ch in channels:
        ch["fallbacks"] = fallbacks.get(ch["groupKey"]) or []
    return channels


def list_channels(
    category: str = "",
    quality: str = "",
    query: str = "",
    hide_bad: bool = True,
    hide_unstable: bool = False,
    allowed_health: Optional[set] = None,
    favorite_cids: Optional[Sequence[str]] = None,
    limit: int = 300,
    offset: int = 0,
    path: Optional[Path] = None,
    fast_order: bool = False,
    skip_total: bool = False,
) -> Dict[str, Any]:
    """Return one page of channels plus the total count for the same filters."""
    cat = (category or "").strip()
    is_fav = cat.lower() == "favoritos"
    favorite_cids = [c for c in (favorite_cids or []) if c]

    if is_fav:
        rows = get_channels_by_cids(favorite_cids, path=path)
        # Preserve the profile order (highest watch time first).
        order = {cid: idx for idx, cid in enumerate(favorite_cids)}
        rows.sort(key=lambda ch: order.get(ch.get("id") or "", 999999))
        q = (query or "").strip().lower()
        if q:
            rows = [
                ch
                for ch in rows
                if q in (ch.get("name") or "").lower()
                or q in (ch.get("group") or "").lower()
                or q in (ch.get("quality") or "").lower()
            ]
        qf, qparams = _quality_clause(quality)
        if qf:
            # Quality filters on the small favorites set are cheap in Python.
            def _qual_ok(ch: Dict[str, Any]) -> bool:
                ql = (quality or "").strip().lower()
                if ql == "estaveis":
                    return ch.get("health") in ("ok", "unknown")
                if ql == "hd":
                    return ch.get("quality") in ("4K", "1080p", "720p")
                return (ch.get("quality") or "").lower() == ql

            rows = [ch for ch in rows if _qual_ok(ch)]
        # Never hide a user's favorites/watch history because of health.
        # A stale probe (or a temporary provider outage) must not make the
        # channels the user actually watches disappear from the Favoritos row.
        if allowed_health:
            rows = [ch for ch in rows if ch.get("health") in allowed_health]
        total = len(rows)
        page = rows[offset : offset + limit]
        return {"channels": page, "total": total, "offset": offset, "has_more": offset + len(page) < total}

    if not db_exists(path):
        return {"channels": [], "total": 0, "offset": offset, "has_more": False}

    vis_clauses, vis_params = _visibility_clauses(hide_bad, hide_unstable, allowed_health)
    clauses, params = list(vis_clauses), list(vis_params)
    outer_clauses, outer_params = list(vis_clauses[1:]), list(vis_params)
    # The compact count skips the health join: for a category rail the exact
    # hidden-bad difference is irrelevant, but the index-only count is instant.
    simple_clauses: List[str] = ["c.active=1"]
    simple_params: List[Any] = []
    if cat and cat.lower() != "todas":
        clauses.append("c.group_name = ? COLLATE NOCASE")
        params.append(cat)
        simple_clauses.append("c.group_name = ? COLLATE NOCASE")
        simple_params.append(cat)
    qf, qparams = _quality_clause(quality)
    if qf:
        clauses.append(qf)
        params.extend(qparams)
        if "h." in qf or "COALESCE" in qf:
            outer_clauses.append(qf)
            outer_params.extend(qparams)
        else:
            simple_clauses.append(qf)
            simple_params.extend(qparams)
    qtext = (query or "").strip()
    if qtext:
        like = "%" + _like_escape(qtext.lower()) + "%"
        nlike = "%" + _like_escape(norm_text(qtext)) + "%"
        query_clause = (
            "(c.name_norm LIKE ? ESCAPE '\\' OR LOWER(c.name) LIKE ? ESCAPE '\\' "
            "OR LOWER(c.group_name) LIKE ? ESCAPE '\\' "
            "OR LOWER(c.quality) LIKE ? ESCAPE '\\')"
        )
        clauses.append(query_clause)
        params.extend([nlike, like, like, like])
        simple_clauses.append(query_clause)
        simple_params.extend([nlike, like, like, like])

    where = " AND ".join(clauses)
    health_rank = (
        "CASE COALESCE(h.status,'unknown') "
        "WHEN 'ok' THEN 0 WHEN 'unknown' THEN 1 "
        "WHEN 'unstable' THEN 2 ELSE 3 END"
    )
    # Category rails only need a few cards; skipping the computed health rank
    # lets SQLite use an index and return the first rows immediately.
    order_by = (
        "c.priority ASC, c.name COLLATE NOCASE ASC"
        if fast_order
        else f"c.priority ASC, {health_rank} ASC, c.name COLLATE NOCASE ASC"
    )
    with _connect(path) as conn:
        if skip_total:
            total_row = conn.execute(
                f"SELECT COUNT(*) FROM channels c WHERE {' AND '.join(simple_clauses)}",
                simple_params,
            ).fetchone()
        else:
            total_row = conn.execute(
                f"""
                SELECT COUNT(*) FROM channels c
                LEFT JOIN channel_health h ON h.channel_id=c.id
                WHERE {where}
                """,
                params,
            ).fetchone()
        total = int(total_row[0]) if total_row else 0
        if fast_order:
            # Only touch a small candidate pool with the health join. The base
            # query uses idx_channels_group/idx_channels_priority_name and
            # stops immediately; the outer filter hides bad/unstable channels.
            outer_where = " AND ".join(outer_clauses) if outer_clauses else "1=1"
            base_sql = (
                f"SELECT c.* FROM channels c WHERE {' AND '.join(simple_clauses)} "
                f"ORDER BY {order_by} LIMIT ?"
            )
            page_sql = _SELECT_CHANNEL.replace(
                "FROM channels c", f"FROM ({base_sql}) c", 1
            )
            page_sql += f" WHERE {outer_where} ORDER BY {order_by} LIMIT ? OFFSET ?"
            pool = offset + limit + 400
            rows: List[sqlite3.Row] = []
            for _attempt in range(3):
                rows = conn.execute(
                    page_sql,
                    simple_params + [pool] + outer_params + [limit, offset],
                ).fetchall()
                if len(rows) >= limit or pool >= 50000:
                    break
                pool *= 4
        else:
            rows = conn.execute(
                f"""
                {_SELECT_CHANNEL}
                WHERE {where}
                ORDER BY {order_by}
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset],
            ).fetchall()
    return {
        "channels": _channels_with_fallbacks(rows, path=path),
        "total": total,
        "offset": offset,
        "has_more": (offset + len(rows)) < total,
    }


_SERIES_CACHE: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}
_SERIES_CACHE_TTL = 3600.0
_SERIES_META_KEY = "series_cache_v1"


def _series_cache_read(conn: sqlite3.Connection) -> Dict[str, Any]:
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key=?", (_SERIES_META_KEY,)
        ).fetchone()
        if row and row[0]:
            data = json.loads(row[0])
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _series_cache_write(conn: sqlite3.Connection, data: Dict[str, Any]) -> None:
    now = int(time.time())
    # Drop stale categories so the meta row cannot grow forever.
    data = {
        k: v
        for k, v in data.items()
        if isinstance(v, dict) and now - int(v.get("at") or 0) < 21600
    }
    if len(data) > 20:
        keep = sorted(data.items(), key=lambda kv: -int(kv[1].get("at") or 0))[:20]
        data = dict(keep)
    try:
        conn.execute(
            "INSERT INTO meta(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (_SERIES_META_KEY, json.dumps(data, ensure_ascii=False)),
        )
        conn.commit()
    except Exception:
        pass


def list_series(
    category: str = "", limit: int = 0, path: Optional[Path] = None
) -> Dict[str, Any]:
    """Distinct shows in a category, with episode counts.

    The grouping is computed once per category and persisted in meta; health
    changes never alter the show list, while catalog imports clear the cache.
    """
    cat = (category or "").strip()
    if not cat or not db_exists(path):
        return {"shows": [], "total": 0}
    cache_key = (str(path or db_path()), norm_text(cat))
    hit = _SERIES_CACHE.get(cache_key)
    if hit and (time.time() - hit[0]) < _SERIES_CACHE_TTL:
        shows = hit[1]
        return {
            "shows": shows[:limit] if limit > 0 else shows,
            "total": len(shows),
        }
    with _connect(path) as conn:
        stored = _series_cache_read(conn)
        entry = stored.get(cache_key[1])
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("shows"), list)
            and (time.time() - float(entry.get("at") or 0)) < _SERIES_CACHE_TTL
        ):
            shows = entry["shows"]
            _SERIES_CACHE[cache_key] = (time.time(), shows)
            return {
                "shows": shows[:limit] if limit > 0 else shows,
                "total": len(shows),
            }
        rows = conn.execute(
            "SELECT c.name, c.logo FROM channels c "
            "WHERE c.active=1 AND c.group_name = ? COLLATE NOCASE",
            (cat,),
        ).fetchall()
        shows_map: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            key = series_show_key(row[0] or "")
            if not key:
                continue
            item = shows_map.get(key)
            if item is None:
                shows_map[key] = {
                    "title": key,
                    "count": 1,
                    "logo": _logo_proxy_url(row[1] or ""),
                }
            else:
                item["count"] += 1
                if not item["logo"] and row[1]:
                    item["logo"] = _logo_proxy_url(row[1])
        shows = sorted(
            shows_map.values(),
            key=lambda s: (-int(s.get("count") or 0), norm_text(s.get("title") or "")),
        )
        stored[cache_key[1]] = {"at": int(time.time()), "shows": shows}
        _series_cache_write(conn, stored)
    _SERIES_CACHE[cache_key] = (time.time(), shows)
    return {
        "shows": shows[:limit] if limit > 0 else shows,
        "total": len(shows),
    }


def get_channels_by_cids(
    cids: Sequence[str], path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    cleaned = [c for c in cids if c]
    if not cleaned or not db_exists(path):
        return []
    out: List[Dict[str, Any]] = []
    # Keep the placeholder list under SQLite's default variable limit.
    for start in range(0, len(cleaned), 500):
        chunk = cleaned[start : start + 500]
        with _connect(path) as conn:
            rows = conn.execute(
                f"{_SELECT_CHANNEL} WHERE c.id IN ({','.join('?' for _ in chunk)})",
                chunk,
            ).fetchall()
        out.extend(_channels_with_fallbacks(rows, path=path))
    return out


def get_channels_by_urls(
    urls: Sequence[str], path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    cleaned = [u for u in urls if u]
    if not cleaned or not db_exists(path):
        return []
    out: List[Dict[str, Any]] = []
    for start in range(0, len(cleaned), 500):
        chunk = cleaned[start : start + 500]
        with _connect(path) as conn:
            rows = conn.execute(
                f"{_SELECT_CHANNEL} WHERE c.url IN ({','.join('?' for _ in chunk)})",
                chunk,
            ).fetchall()
        out.extend(_channels_with_fallbacks(rows, path=path))
    return out


def list_sources(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    if not db_exists(path):
        return []
    with _connect(path) as conn:
        rows = conn.execute(
            "SELECT source_key,label,url,kind_hint,priority,raw_count,"
            "imported_count,duplicates_removed,last_import_at,last_error "
            "FROM sources ORDER BY priority ASC, label COLLATE NOCASE ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def source_counts(path: Optional[Path] = None) -> Dict[str, Dict[str, int]]:
    if not db_exists(path):
        return {}
    with _connect(path) as conn:
        rows = conn.execute(
            "SELECT source_key, COUNT(*) AS n FROM channels "
            "WHERE active=1 GROUP BY source_key"
        ).fetchall()
    return {str(r[0]): int(r[1]) for r in rows}


def _delete_channels_where(
    conn: sqlite3.Connection, where: str, params: Sequence[Any]
) -> int:
    ids = [
        str(r[0])
        for r in conn.execute(
            f"SELECT id FROM channels WHERE {where}", params
        ).fetchall()
    ]
    if not ids:
        return 0
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        conn.execute(
            f"DELETE FROM channel_health WHERE channel_id IN "
            f"({','.join('?' for _ in chunk)})",
            chunk,
        )
    conn.execute(f"DELETE FROM channels WHERE {where}", params)
    return len(ids)


def remove_source(url: str, path: Optional[Path] = None) -> int:
    """Delete a remote source and every channel that belongs to it."""
    key = source_key_for_url(url)
    if not db_exists(path):
        return 0
    with _connect(path) as conn:
        removed = _delete_channels_where(conn, "source_key=?", [key])
        conn.execute("DELETE FROM sources WHERE source_key=?", (key,))
        conn.commit()
    invalidate_query_cache()
    return removed


def clear_remote_sources(path: Optional[Path] = None) -> int:
    """Remove every remote-imported channel, keeping local playlists intact."""
    if not db_exists(path):
        return 0
    with _connect(path) as conn:
        removed = _delete_channels_where(conn, "source_key LIKE 'remote:%'", [])
        conn.execute("DELETE FROM sources WHERE source_key LIKE 'remote:%'")
        conn.commit()
    invalidate_query_cache()
    return removed


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


def load_health_records(path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    if not db_exists(path):
        return {}
    with _connect(path) as conn:
        rows = conn.execute("SELECT * FROM channel_health").fetchall()
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        out[str(r["channel_id"])] = {
            "id": r["channel_id"],
            "url": r["url"] or "",
            "name": r["name"] or "",
            "status": r["status"] or "unknown",
            "ok_plays": int(r["ok_plays"] or 0),
            "stalls": int(r["stalls"] or 0),
            "errors": int(r["errors"] or 0),
            "avg_kbps": float(r["avg_kbps"] or 0),
            "ttfb_ms": int(r["ttfb_ms"] or 0),
            "height": int(r["height"] or 0),
            "reviewed_at": int(r["checked_at"] or 0),
            "updated_at": int(r["updated_at"] or 0),
        }
    return out


def upsert_health_records(
    records: Iterable[Dict[str, Any]], path: Optional[Path] = None
) -> int:
    rows: List[Tuple[Any, ...]] = []
    now = int(time.time())
    for rec in records:
        cid = (rec.get("id") or "").strip()
        if not cid:
            continue
        rows.append(
            (
                cid,
                rec.get("url") or "",
                rec.get("name") or "",
                rec.get("status") or "unknown",
                int(rec.get("ok_plays") or 0),
                int(rec.get("stalls") or 0),
                int(rec.get("errors") or 0),
                float(rec.get("avg_kbps") or 0),
                int(rec.get("ttfb_ms") or 0),
                int(rec.get("height") or 0),
                int(rec.get("reviewed_at") or rec.get("checked_at") or rec.get("updated_at") or now),
                int(rec.get("updated_at") or now),
            )
        )
    if not rows:
        return 0
    ensure_schema(path)
    with _connect(path) as conn:
        conn.executemany(
            """
            INSERT INTO channel_health(
                channel_id,url,name,status,ok_plays,stalls,errors,avg_kbps,
                ttfb_ms,height,checked_at,updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(channel_id) DO UPDATE SET
                url=excluded.url,
                name=excluded.name,
                status=excluded.status,
                ok_plays=excluded.ok_plays,
                stalls=excluded.stalls,
                errors=excluded.errors,
                avg_kbps=excluded.avg_kbps,
                ttfb_ms=excluded.ttfb_ms,
                height=excluded.height,
                checked_at=excluded.checked_at,
                updated_at=excluded.updated_at
            """,
            rows,
        )
        conn.commit()
    invalidate_health_cache()
    return len(rows)


def insert_missing_health_records(
    records: Iterable[Dict[str, Any]], path: Optional[Path] = None
) -> int:
    """Import legacy health records without overwriting fresher DB results."""
    rows: List[Tuple[Any, ...]] = []
    now = int(time.time())
    for rec in records:
        cid = (rec.get("id") or "").strip()
        if not cid:
            continue
        rows.append(
            (
                cid,
                rec.get("url") or "",
                rec.get("name") or "",
                rec.get("status") or "unknown",
                int(rec.get("ok_plays") or 0),
                int(rec.get("stalls") or 0),
                int(rec.get("errors") or 0),
                float(rec.get("avg_kbps") or 0),
                int(rec.get("ttfb_ms") or 0),
                int(rec.get("height") or 0),
                int(rec.get("reviewed_at") or rec.get("updated_at") or now),
                int(rec.get("updated_at") or now),
            )
        )
    if not rows:
        return 0
    ensure_schema(path)
    inserted = 0
    with _connect(path) as conn:
        for start in range(0, len(rows), 500):
            chunk = rows[start : start + 500]
            cur = conn.executemany(
                """
                INSERT INTO channel_health(
                    channel_id,url,name,status,ok_plays,stalls,errors,avg_kbps,
                    ttfb_ms,height,checked_at,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(channel_id) DO NOTHING
                """,
                chunk,
            )
            inserted += max(0, cur.rowcount)
        conn.commit()
    invalidate_query_cache()
    return inserted


def clear_health(path: Optional[Path] = None) -> None:
    if not db_exists(path):
        return
    with _connect(path) as conn:
        conn.execute("DELETE FROM channel_health")
        conn.commit()
    invalidate_query_cache()


def health_summary(path: Optional[Path] = None) -> Dict[str, int]:
    if not db_exists(path):
        return {"ok": 0, "unstable": 0, "bad": 0, "unknown": 0}
    with _connect(path) as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) FROM channel_health GROUP BY status"
        ).fetchall()
    out = {"ok": 0, "unstable": 0, "bad": 0, "unknown": 0}
    for status, count in rows:
        key = str(status or "unknown")
        out[key] = out.get(key, 0) + int(count)
    return out


def select_for_check(
    limit: int = 100,
    kinds: Sequence[str] = ("live",),
    recheck_after: int = 6 * 3600,
    path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Pick the least-recently checked channels; the DB itself is the cursor."""
    if not db_exists(path):
        return []
    kind_list = [k for k in kinds if k in _CHANNEL_KINDS] or ["live"]
    cutoff = int(time.time()) - max(0, int(recheck_after))
    with _connect(path) as conn:
        rows = conn.execute(
            f"""
            SELECT c.id,c.url,c.name,c.kind,c.host,c.port,
                   COALESCE(h.checked_at,0) AS checked_at
            FROM channels c
            LEFT JOIN channel_health h ON h.channel_id=c.id
            WHERE c.active=1
              AND c.kind IN ({','.join('?' for _ in kind_list)})
              AND COALESCE(h.checked_at,0) <= ?
            ORDER BY COALESCE(h.checked_at,0) ASC
            LIMIT ?
            """,
            kind_list + [cutoff, limit],
        ).fetchall()
    return [dict(r) for r in rows]


def count_pending_check(
    kinds: Sequence[str] = ("live",),
    recheck_after: int = 6 * 3600,
    path: Optional[Path] = None,
) -> int:
    if not db_exists(path):
        return 0
    kind_list = [k for k in kinds if k in _CHANNEL_KINDS] or ["live"]
    cutoff = int(time.time()) - max(0, int(recheck_after))
    with _connect(path) as conn:
        row = conn.execute(
            f"""
            SELECT COUNT(*) FROM channels c
            LEFT JOIN channel_health h ON h.channel_id=c.id
            WHERE c.active=1
              AND c.kind IN ({','.join('?' for _ in kind_list)})
              AND COALESCE(h.checked_at,0) <= ?
            """,
            kind_list + [cutoff],
        ).fetchone()
    return int(row[0]) if row else 0


def record_host_result(
    host: str,
    port: int,
    ok: bool,
    fail_threshold: int = 2,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Update provider-level TCP health and return the host row."""
    host = (host or "").lower()
    if not host:
        return {}
    now = int(time.time())
    ensure_schema(path)
    recovered = 0
    with _connect(path) as conn:
        row = conn.execute(
            "SELECT * FROM hosts WHERE host=? AND port=?", (host, int(port))
        ).fetchone()
        fail_count = int(row["fail_count"] or 0) if row else 0
        prev_status = str(row["status"] or "") if row else ""
        if ok:
            fail_count = 0
            status = "ok"
            last_ok = now
        else:
            fail_count += 1
            status = "bad" if fail_count >= fail_threshold else "unknown"
            last_ok = int(row["last_ok"] or 0) if row else 0
        conn.execute(
            """
            INSERT INTO hosts(host,port,status,fail_count,last_ok,last_check,next_check)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(host,port) DO UPDATE SET
                status=excluded.status,
                fail_count=excluded.fail_count,
                last_ok=excluded.last_ok,
                last_check=excluded.last_check,
                next_check=excluded.next_check
            """,
            (host, int(port), status, fail_count, last_ok, now, now + 3600),
        )
        if ok and prev_status == "bad":
            # mark_host_bad() hides live channels on a provider as a block.
            # When the provider is reachable again those channels must come
            # back immediately; the next individual probe re-marks only the
            # streams that are still dead.
            cur = conn.execute(
                """
                UPDATE channel_health
                SET status='unknown', checked_at=0, fail_streak=0, updated_at=?
                WHERE status='bad'
                  AND channel_id IN (
                      SELECT id FROM channels
                      WHERE active=1 AND kind='live' AND host=? AND port=?
                  )
                """,
                (now, host, int(port)),
            )
            recovered = int(cur.rowcount or 0)
        conn.commit()
    if recovered > 0:
        invalidate_health_cache()
        invalidate_facets_cache()
        print(f"[catalog] host {host}:{port} recuperado -> {recovered} canais voltaram")
    return {"host": host, "port": int(port), "status": status, "fail_count": fail_count}


def mark_host_bad(
    host: str, port: int, path: Optional[Path] = None, limit: int = 250
) -> int:
    """Hide a bounded number of live channels on a confirmed-dead provider."""
    host = (host or "").lower()
    if not host:
        return 0
    now = int(time.time())
    if not db_exists(path):
        return 0
    with _connect(path) as conn:
        ids = [
            str(r[0])
            for r in conn.execute(
                """
                SELECT id FROM channels
                WHERE active=1 AND kind='live' AND host=? AND port=?
                ORDER BY priority, name LIMIT ?
                """,
                (host, int(port), max(1, limit)),
            ).fetchall()
        ]
        rows = [
            (cid, now, now)
            for cid in ids
        ]
        conn.executemany(
            """
            INSERT INTO channel_health(channel_id,status,fail_streak,checked_at,updated_at)
            VALUES (?,'bad',2,?,?)
            ON CONFLICT(channel_id) DO UPDATE SET
                status='bad',
                fail_streak=2,
                checked_at=excluded.checked_at,
                updated_at=excluded.updated_at
            """,
            rows,
        )
        changed = len(ids)
        conn.commit()
    invalidate_health_cache()
    return int(changed)


def mark_channels_checked(
    results: Sequence[Dict[str, Any]], path: Optional[Path] = None
) -> int:
    """Persist probe results without wiping playback counters already learned."""
    now = int(time.time())
    rows: List[Tuple[Any, ...]] = []
    for item in results:
        cid = (item.get("id") or "").strip()
        if not cid:
            continue
        rows.append(
            (
                cid,
                item.get("url") or "",
                item.get("name") or "",
                item.get("status") or "unknown",
                int(item.get("ttfb_ms") or 0),
                int(item.get("height") or 0),
                now,
                now,
            )
        )
    if not rows:
        return 0
    ensure_schema(path)
    with _connect(path) as conn:
        conn.executemany(
            """
            INSERT INTO channel_health(
                channel_id,url,name,status,ttfb_ms,height,checked_at,updated_at
            ) VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(channel_id) DO UPDATE SET
                url=excluded.url,
                name=CASE WHEN excluded.name <> '' THEN excluded.name
                          ELSE channel_health.name END,
                fail_streak=CASE WHEN excluded.status='bad'
                                 THEN channel_health.fail_streak + 1
                                 ELSE 0 END,
                status=CASE
                    WHEN excluded.status='bad' THEN
                        CASE WHEN channel_health.fail_streak + 1 >= 2
                             THEN 'bad' ELSE 'unknown' END
                    WHEN channel_health.status='unstable' AND excluded.status='ok'
                        THEN 'ok'
                    ELSE excluded.status END,
                ttfb_ms=CASE WHEN excluded.ttfb_ms > 0
                             THEN excluded.ttfb_ms ELSE channel_health.ttfb_ms END,
                height=CASE WHEN excluded.height > 0
                            THEN excluded.height ELSE channel_health.height END,
                checked_at=excluded.checked_at,
                updated_at=excluded.updated_at
            """,
            rows,
        )
        conn.commit()
    return len(rows)


def summary_for_api(path: Optional[Path] = None) -> Dict[str, int]:
    s = stats(path)
    h = health_summary(path)
    return {
        "raw_total": s["raw_total"],
        "hidden_bad": s["hidden_bad"],
        "unstable": s["unstable"],
        "ok": s["ok"],
        "unknown": h.get("unknown", 0),
        "duplicates_removed": s["duplicates_removed"],
        "source_raw_total": s.get("source_raw_total", 0),
        "source_imported_total": s.get("source_imported_total", 0),
    }
