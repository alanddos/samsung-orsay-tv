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
import concurrent.futures
import difflib
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from core.channel_health import (
    channel_id_for_url,
    normalize_category,
    parse_quality_from_name,
)
from core.sanitize import clean_public_url, clean_text, safe_urlopen

SCHEMA_VERSION = 2
_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')
_SCHEMA_LOCK = threading.RLock()
_METADATA_VERSION = "v3"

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
    for attempt in range(4):
        try:
            conn.execute("PRAGMA busy_timeout=15000")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=NORMAL")
            break
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt >= 3:
                conn.close()
                raise
            time.sleep(0.05 * (attempt + 1))
    return conn


_SCHEMA_READY: set = set()


def ensure_schema(path: Optional[Path] = None) -> None:
    target_path = Path(path) if path else db_path()
    target = str(target_path)
    if target in _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if target in _SCHEMA_READY:
            return
        if target_path.is_file() and target_path.stat().st_size > 0:
            try:
                with _connect(path) as conn:
                    meta_rows = {
                        str(r[0]): str(r[1])
                        for r in conn.execute(
                            "SELECT key, value FROM meta "
                            "WHERE key IN ('schema_version', 'metadata_version')"
                        ).fetchall()
                    }
                    idx_row = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='index' "
                        "AND name='idx_channels_priority_name_nocase'"
                    ).fetchone()
                    if (
                        meta_rows.get("schema_version") == str(SCHEMA_VERSION)
                        and meta_rows.get("metadata_version") == str(_METADATA_VERSION)
                        and idx_row
                    ):
                        _SCHEMA_READY.add(target)
                        return
            except sqlite3.Error:
                pass
        with _connect(path) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA wal_autocheckpoint=2000")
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
                    media_type TEXT NOT NULL DEFAULT 'live',
                    audio TEXT NOT NULL DEFAULT '',
                    codec TEXT NOT NULL DEFAULT '',
                    year INTEGER NOT NULL DEFAULT 0,
                    genre TEXT NOT NULL DEFAULT '',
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

                CREATE TABLE IF NOT EXISTS host_health (
                    host TEXT NOT NULL,
                    port INTEGER NOT NULL DEFAULT 80,
                    status TEXT NOT NULL DEFAULT 'unknown',
                    fail_count INTEGER NOT NULL DEFAULT 0,
                    last_ok INTEGER NOT NULL DEFAULT 0,
                    last_check INTEGER NOT NULL DEFAULT 0,
                    next_check INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(host, port)
                );

                CREATE INDEX IF NOT EXISTS idx_host_health_bad
                    ON host_health(status, next_check);

                CREATE TABLE IF NOT EXISTS vod_host_health (
                    host TEXT NOT NULL,
                    port INTEGER NOT NULL DEFAULT 80,
                    scope TEXT NOT NULL DEFAULT 'vod',
                    status TEXT NOT NULL DEFAULT 'unknown',
                    fail_count INTEGER NOT NULL DEFAULT 0,
                    last_ok INTEGER NOT NULL DEFAULT 0,
                    last_check INTEGER NOT NULL DEFAULT 0,
                    next_check INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(host, port, scope)
                );

                CREATE INDEX IF NOT EXISTS idx_vod_host_health_bad
                    ON vod_host_health(status, next_check);

                CREATE TABLE IF NOT EXISTS xtream_series_expanded (
                    host TEXT NOT NULL,
                    series_id TEXT NOT NULL,
                    expanded_at INTEGER NOT NULL DEFAULT 0,
                    ep_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT '',
                    first_ep_url TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(host, series_id)
                );

                CREATE TABLE IF NOT EXISTS rich_meta (
                    key TEXT PRIMARY KEY,
                    kind TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    plot TEXT NOT NULL DEFAULT '',
                    genre TEXT NOT NULL DEFAULT '',
                    release_date TEXT NOT NULL DEFAULT '',
                    year INTEGER NOT NULL DEFAULT 0,
                    rating REAL NOT NULL DEFAULT 0,
                    duration_secs INTEGER NOT NULL DEFAULT 0,
                    duration TEXT NOT NULL DEFAULT '',
                    cast_names TEXT NOT NULL DEFAULT '',
                    director TEXT NOT NULL DEFAULT '',
                    trailer_id TEXT NOT NULL DEFAULT '',
                    backdrop TEXT NOT NULL DEFAULT '',
                    cover TEXT NOT NULL DEFAULT '',
                    tmdb_id TEXT NOT NULL DEFAULT '',
                    added_ts INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            conn.execute(
                "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(SCHEMA_VERSION),),
            )
            # Migrate legacy 2-column vod_host_health tables to scoped (movie/series/vod) health.
            vhcols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(vod_host_health)").fetchall()
            }
            if "scope" not in vhcols:
                conn.execute("DROP TABLE IF EXISTS vod_host_health")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS vod_host_health (
                        host TEXT NOT NULL,
                        port INTEGER NOT NULL DEFAULT 80,
                        scope TEXT NOT NULL DEFAULT 'vod',
                        status TEXT NOT NULL DEFAULT 'unknown',
                        fail_count INTEGER NOT NULL DEFAULT 0,
                        last_ok INTEGER NOT NULL DEFAULT 0,
                        last_check INTEGER NOT NULL DEFAULT 0,
                        next_check INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY(host, port, scope)
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_vod_host_health_bad "
                    "ON vod_host_health(status, next_check)"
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
            for col_name, col_def in (
                ("media_type", "TEXT NOT NULL DEFAULT 'live'"),
                ("audio", "TEXT NOT NULL DEFAULT ''"),
                ("codec", "TEXT NOT NULL DEFAULT ''"),
                ("year", "INTEGER NOT NULL DEFAULT 0"),
                ("genre", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in ccols:
                    conn.execute(f"ALTER TABLE channels ADD COLUMN {col_name} {col_def}")
            rmcols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(rich_meta)").fetchall()
            }
            if "episodes_count" not in rmcols:
                conn.execute(
                    "ALTER TABLE rich_meta ADD COLUMN episodes_count "
                    "INTEGER NOT NULL DEFAULT 0"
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
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_active_name_norm ON channels(active, name_norm)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_host_active ON channels(host, active)"
            )
            # Run one-time backfill before creating metadata indexes so SQLite
            # builds the new indexes in one sorted pass instead of per-row updates.
            _backfill_metadata_if_needed(conn)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_media_type ON channels(active, media_type)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_audio ON channels(active, audio)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_codec ON channels(active, codec)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_genre ON channels(active, genre)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_genre_nocase ON channels(active, genre COLLATE NOCASE)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_year ON channels(active, year)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_priority_name_nocase "
                "ON channels(active, priority, name COLLATE NOCASE)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_channels_epg ON channels(active, group_name) WHERE tvg_id <> ''"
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


def source_has_active_channels(source_key: str, path: Optional[Path] = None) -> bool:
    """True when a given source_key already owns at least one active channel in catalog.db."""
    if not source_key or not db_exists(path):
        return False
    try:
        with _connect(path) as conn:
            row = conn.execute(
                "SELECT 1 FROM channels WHERE source_key=? AND active=1 LIMIT 1",
                (source_key,),
            ).fetchone()
            return row is not None
    except sqlite3.Error:
        return False


def source_is_synced(source_key: str, path: Optional[Path] = None) -> bool:
    """True when a source already has owned channels OR was cleanly imported into sources.

    Shadowed/duplicate M3U lists can end with owned == 0 while still recording
    raw_count > 0 in `sources`; checking `sources` avoids an endless re-import loop.
    """
    if not source_key or not db_exists(path):
        return False
    try:
        with _connect(path) as conn:
            row = conn.execute(
                "SELECT 1 FROM channels WHERE source_key=? AND active=1 LIMIT 1",
                (source_key,),
            ).fetchone()
            if row is not None:
                return True
            any_row = conn.execute(
                "SELECT 1 FROM channels WHERE active=1 LIMIT 1"
            ).fetchone()
            if any_row is None:
                return False
            src_row = conn.execute(
                "SELECT 1 FROM sources WHERE source_key=? AND raw_count>0 AND COALESCE(last_error,'')='' LIMIT 1",
                (source_key,),
            ).fetchone()
            return src_row is not None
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


_SERIES_HINT_GROUP_RE = re.compile(
    r"\b(?:s[eé]ries?|novelas?|doramas?|turcas?|crunch\w*|animes?|malha[cç][aã]o|mexicanas?)\b",
    re.I,
)
_AUDIO_DUAL_RE = re.compile(r"\b(?:dual|multi[- ]?audio)\b", re.I)
_AUDIO_LEG_RE = re.compile(r"(?:\[\s*l\s*\]|\bleg(?:endad[oa]s?|endas?|s)?\b)", re.I)
_AUDIO_LEG_GROUP_RE = re.compile(r"legendad[oa]s?", re.I)
_AUDIO_DUB_RE = re.compile(r"(?:\[\s*d\s*\]|\bdubl(?:ad[oa]s?)?\b)", re.I)
_AUDIO_DUB_GROUP_RE = re.compile(r"dublad[oa]s?", re.I)
_CODEC_HEVC_RE = re.compile(r"\b(?:h\.?\s*265|hevc|x265)\b", re.I)
_YEAR_PARENS_RE = re.compile(r"[\(\[](19[2-9]\d|20[0-2]\d|2030)[\)\]]")
_EPISODE_ANY_RE = re.compile(
    r"\b(?:[st]\d{1,2}\s*e\d{1,3}|\d{1,2}\s*x\s*\d{1,3}|ep\.?\s*\d{1,3})\b",
    re.I,
)
_GENRE_SYNONYMS = {
    "netflix": "Netflix",
    "amazon prime": "Prime Video",
    "amazon prime video": "Prime Video",
    "prime video": "Prime Video",
    "globoplay": "Globoplay",
    "novelas globoplay": "Globoplay",
    "disney": "Disney+",
    "disney plus": "Disney+",
    "max": "Max",
    "hbo max": "Max",
    "hbo": "HBO",
    "paramount": "Paramount+",
    "paramount plus": "Paramount+",
    "apple": "Apple TV+",
    "apple plus": "Apple TV+",
    "apple tv plus": "Apple TV+",
    "star": "Star+",
    "star plus": "Star+",
    "discovery": "Discovery+",
    "discovery plus": "Discovery+",
    "crunchoroll": "Crunchyroll",
    "crunchyroll": "Crunchyroll",
    "directv": "DirecTV",
    "dorama": "Doramas",
    "doramas": "Doramas",
    "turca": "Turcas",
    "turcas": "Turcas",
    "mexicanas": "Mexicanas",
    "novela": "Novelas",
    "novelas": "Novelas",
    "acao": "Ação",
    "comedia": "Comédia",
    "drama": "Drama",
    "dramas curtos": "Drama",
    "terror": "Terror",
    "suspense": "Suspense",
    "animacao": "Animação",
    "animadas": "Animação",
    "ficcao": "Ficção",
    "ficcao cientifica": "Ficção",
    "lancamento": "Lançamentos",
    "lancamentos": "Lançamentos",
    "nacionais": "Nacionais",
    "nacional": "Nacionais",
    "familia": "Família",
    "infantil": "Infantil",
    "infantis": "Infantil",
    "kids": "Infantil",
    "esporte": "Esportes",
    "esportes": "Esportes",
    "ppv esportes": "Esportes",
    "sports": "Esportes",
    "sport": "Esportes",
    "outdoor": "Esportes",
    "outdoors": "Esportes",
    "espn": "Esportes",
    "sportv": "Esportes",
    "spor tv": "Esportes",
    "premiere": "Esportes",
    "premiere fc": "Esportes",
    "premiere club": "Esportes",
    "combate": "Esportes",
    "ufc": "Esportes",
    "ufc fight": "Esportes",
    "ufc fight pass": "Esportes",
    "nba": "Esportes",
    "nba ppv": "Esportes",
    "nba league pass": "Esportes",
    "nfl": "Esportes",
    "jogos": "Esportes",
    "jogos de hoje": "Esportes",
    "futebol": "Esportes",
    "brasileirao": "Esportes",
    "paulistao": "Esportes",
    "copinha": "Esportes",
    "champions": "Esportes",
    "libertadores": "Esportes",
    "band sports": "Esportes",
    "bandsports": "Esportes",
    "tnt sports": "Esportes",
    "caze tv": "Esportes",
    "cazetv": "Esportes",
    "dazn": "Esportes",
    "nosso futebol": "Esportes",
    "paramount sports": "Esportes",
    "fox sports": "Esportes",
    "f1": "Esportes",
    "formula 1": "Esportes",
    "movies": "Filmes",
    "movie": "Filmes",
    "classic": "Filmes",
    "animation": "Animação",
    "comedy": "Comédia",
    "cooking": "Entretenimento",
    "entertainment": "Entretenimento",
    "lifestyle": "Entretenimento",
    "documentary": "Documentários",
    "auto": "Documentários",
    "travel": "Documentários",
    "music": "Música",
    "musica": "Música",
    "musicas": "Música",
    "religious": "Religiosos",
    "religion": "Religiosos",
    "general": "Abertos",
    "culture": "Educação",
    "education": "Educação",
    "educacao": "Educação",
    "legislative": "Educação",
    "weather": "Notícias",
    "business": "Notícias",
    "noticia": "Notícias",
    "noticias": "Notícias",
    "news": "Notícias",
    "documentario": "Documentários",
    "documentarios": "Documentários",
    "adulto": "Adultos",
    "adultos": "Adultos",
    "xxx": "Adultos",
    "religioso": "Religiosos",
    "religiosos": "Religiosos",
    "abertos": "Abertos",
    "abertos geral": "Abertos",
    "variedades": "Variedades",
    "filmes e series": "Filmes e Séries",
    "outras produtoras": "Outras Produtoras",
    "legendados": "Legendados",
    "legendadas": "Legendados",
    "dublados": "Dublados",
    "radios": "Rádios",
    "radios fm": "Rádios",
}


def extract_genre_from_group(raw_group: str) -> str:
    """Extract unified genre/platform tag from a raw M3U group-title."""
    clean = "".join(ch for ch in str(raw_group or "") if ord(ch) <= 0x024F)
    clean = clean.split(";")[0].strip()
    plain = norm_text(clean)
    if not plain:
        return ""
    tokens = [w for w in re.sub(r"[^a-z0-9\+]+", " ", plain).split() if w]
    while tokens and tokens[0] in ("z", "canais", "canal", "filmes", "filme", "series", "serie", "coletanea", "coletaneas"):
        tokens = tokens[1:]
    while tokens and tokens[-1] in ("plus", "uhd", "4k", "vip", "24h", "fm") and len(tokens) > 1:
        if tokens[-1] == "plus" and tokens[-2] in ("disney", "paramount", "apple", "star", "discovery"):
            break
        tokens = tokens[:-1]
    if not tokens:
        base_single = norm_text(clean)
        return _GENRE_SYNONYMS.get(base_single, "")
    joined = " ".join(tokens).replace(" +", " plus").strip()
    if joined in _GENRE_SYNONYMS:
        return _GENRE_SYNONYMS[joined]
    for cand in (" ".join(tokens[:2]), tokens[0], tokens[-1]):
        if cand in _GENRE_SYNONYMS:
            return _GENRE_SYNONYMS[cand]
    label = re.sub(r"\s+", " ", joined).strip(" +").title()
    return label[:28]


def extract_entry_metadata(name: str, raw_group: str, url: str, kind: str = "") -> Dict[str, Any]:
    """Derive structured media_type, audio, codec, year, and unified genre."""
    url_low = (url or "").lower().split("?", 1)[0]
    rg = str(raw_group or "")
    nm = str(name or "")
    resolved_kind = kind or classify_kind(rg, nm, url)

    if resolved_kind == "radio":
        media_type = "radio"
    elif "/series/" in url_low:
        media_type = "series"
    elif "/movie/" in url_low:
        media_type = "movie"
    elif resolved_kind == "vod":
        if _EPISODE_ANY_RE.search(nm) or (
            _SERIES_HINT_GROUP_RE.search(rg) and "filme" not in rg.lower()
        ):
            media_type = "series"
        else:
            media_type = "movie"
    else:
        media_type = "live"

    if _AUDIO_DUAL_RE.search(nm) or _AUDIO_DUAL_RE.search(rg):
        audio = "dual"
    elif _AUDIO_LEG_RE.search(nm) or _AUDIO_LEG_GROUP_RE.search(rg):
        audio = "leg"
    elif _AUDIO_DUB_RE.search(nm) or _AUDIO_DUB_GROUP_RE.search(rg):
        audio = "dub"
    else:
        audio = ""

    codec = "hevc" if (_CODEC_HEVC_RE.search(nm) or _CODEC_HEVC_RE.search(rg)) else ""
    ym = _YEAR_PARENS_RE.search(nm)
    year = int(ym.group(1)) if ym else 0
    genre = extract_genre_from_group(rg)

    return {
        "kind": resolved_kind,
        "mediaType": media_type,
        "audio": audio,
        "codec": codec,
        "year": year,
        "genre": genre,
    }


def _backfill_metadata_if_needed(conn: sqlite3.Connection) -> None:
    """Populate new metadata columns & preserved subgenres once on existing DBs."""
    cur_ver = ""
    try:
        row = conn.execute("SELECT value FROM meta WHERE key='metadata_version'").fetchone()
        cur_ver = str(row[0] or "") if row else ""
        if cur_ver == _METADATA_VERSION:
            return
    except Exception:
        pass
    cnt_row = conn.execute("SELECT COUNT(*) FROM channels").fetchone()
    if not cnt_row or int(cnt_row[0] or 0) == 0:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('metadata_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (_METADATA_VERSION,),
        )
        return
    if cur_ver == "v2":
        # Fast v2 -> v3 genre normalization without rewriting ~1M unchanged rows.
        pairs = conn.execute("SELECT DISTINCT raw_group, genre FROM channels").fetchall()
        pair_map: Dict[Tuple[str, str], str] = {}
        old_genres: set = set()
        for pr in pairs:
            rg = str(pr[0] or "")
            old_g = str(pr[1] or "")
            new_g = extract_genre_from_group(rg)
            if new_g and new_g != old_g:
                pair_map[(rg, old_g)] = new_g
                old_genres.add(old_g)
        if pair_map:
            placeholders = ",".join("?" for _ in old_genres)
            target_rows = conn.execute(
                f"SELECT id, raw_group, genre FROM channels WHERE genre IN ({placeholders})",
                tuple(old_genres),
            ).fetchall()
            id_updates: List[Tuple[str, str]] = []
            for tr in target_rows:
                ng = pair_map.get((str(tr[1] or ""), str(tr[2] or "")))
                if ng:
                    id_updates.append((ng, str(tr[0])))
            if id_updates:
                conn.executemany("UPDATE channels SET genre=? WHERE id=?", id_updates)
    else:
        cur = conn.execute(
            "SELECT id, name, raw_group, url, kind, height, quality FROM channels"
        )
        batch: List[Tuple[Any, ...]] = []
        while True:
            rows = cur.fetchmany(10000)
            if not rows:
                break
            for r in rows:
                nm = str(r["name"] or "Canal")
                rg = str(r["raw_group"] or "")
                u = str(r["url"] or "")
                kd = str(r["kind"] or "")
                meta = extract_entry_metadata(nm, rg, u, kd)
                gn = normalize_category(rg) if rg else "Outros"
                q_val, h_val = parse_quality_from_name(nm, int(r["height"] or 0), raw_group=rg)
                if int(r["height"] or 0) > 0 and str(r["quality"] or "") not in ("", "Auto"):
                    q_val = str(r["quality"])
                    h_val = int(r["height"] or 0)
                batch.append((
                    gn,
                    q_val,
                    int(h_val or 0),
                    meta["mediaType"],
                    meta["audio"],
                    meta["codec"],
                    int(meta["year"] or 0),
                    meta["genre"],
                    r["id"],
                ))
            conn.executemany(
                "UPDATE channels SET group_name=?, quality=?, height=?, "
                "media_type=?, audio=?, codec=?, year=?, genre=? WHERE id=?",
                batch,
            )
            batch.clear()
    conn.execute(
        "DELETE FROM meta WHERE key IN "
        "('base_facets_v1','base_facets_v2','base_facets_v3','base_facets_v5','series_cache_v1','series_cache_v2')"
    )
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('metadata_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (_METADATA_VERSION,),
    )
    _FACETS_CACHE.clear()
    _BASE_FACETS_CACHE.clear()
    _FILTERED_CATS_CACHE.clear()
    _SCOPED_FACETS_CACHE.clear()


_INFER_CATEGORY_RULES: Tuple[Tuple[str, re.Pattern], ...] = (
    ("HBO", re.compile(r"\bHBO\b", re.I)),
    ("PREMIERE", re.compile(r"\bPREMIERE\b", re.I)),
    ("TELECINE", re.compile(r"\bTELECINE\b", re.I)),
    ("ESPN", re.compile(r"\bESPN\b", re.I)),
    ("SPORTV", re.compile(r"\bSPORTV\b", re.I)),
    (
        "NOTÍCIAS",
        re.compile(
            r"\b(?:BAND\s*NEWS|CNN\b|GLOBO\s*NEWS|JOVEM\s*PAN\s*NEWS|RECORD\s*NEWS|BLOOMBERG|CNBC|BBC\s*(?:WORLD|NEWS))\b",
            re.I,
        ),
    ),
    ("DISCOVERY", re.compile(r"\bDISCOVERY\b", re.I)),
    (
        "DOCUMENTÁRIOS",
        re.compile(r"\b(?:ANIMAL\s*PLANET|HISTORY|ARTE\s*1|NAT\s*GEO|NATIONAL\s*GEOGRAPHIC)\b", re.I),
    ),
    (
        "ESPORTES",
        re.compile(
            r"\b(?:BAND\s*SPORTS|COMBATE|DAZN|CAZ[EÉ]\s*TV|CANAL\s*GOAT|GE\s*TV|OFF|WOOHOO|X\s*SPORTS|UFC\s*FIGHT|FOX\s*SPORTS|NOSSO\s*FUTEBOL)\b",
            re.I,
        ),
    ),
    (
        "Canais Desenhos 24h",
        re.compile(r"\b(?:ANIMES?(?:\s*24\w*)?|DRAGON\s*BALL|ADULT\s*SWI[MN]|NARUTO|ONE\s*PIECE|POK[EÉ]MON)\b", re.I),
    ),
    (
        "INFANTIS",
        re.compile(
            r"\b(?:CARTOON\s*NETWORK|CARTOONITO|GLOOB(?:INHO)?|NICKELODEON|NICK\s*JR|DISNEY\s*(?:CHANNEL|JR|XD)|TOONCAST|TV\s*RA\s*TIM\s*BUM|ZOOMOO|BOOMERANG)\b",
            re.I,
        ),
    ),
    (
        "RELIGIOSOS",
        re.compile(
            r"\b(?:CAN[CÇ][AÃ]O\s*NOVA|EVANGELIZAR|NOVO\s*TEMPO|REDE\s*GOSPEL|REDE\s*SUPER|REDE\s*VIDA|RIT\s*TV|TV\s*APARECIDA|TV\s*PAI\s*ETERNO|BOAS\s*NOVAS)\b",
            re.I,
        ),
    ),
    ("GLOBO REGIONAIS", re.compile(r"\bGLOBO\b", re.I)),
    ("RECORD", re.compile(r"\bRECORD\b", re.I)),
    ("BAND", re.compile(r"\bBAND\b", re.I)),
    ("SBT", re.compile(r"\bSBT\b", re.I)),
    (
        "Canais Abertos",
        re.compile(
            r"\b(?:REDETV|REDE\s*TV|TV\s*BRASIL|TV\s*C[AÂ]MARA|TV\s*DI[AÁ]RIO|TV\s*GAZETA|TV\s*JUSTI[CÇ]A|TV\s*SENADO|TV\s*TEM|TV\s*CULTURA|FUTURA)\b",
            re.I,
        ),
    ),
    (
        "FILMES E SÉRIES",
        re.compile(
            r"\b(?:A&E|AMC|AXN|CINEMAX|MEGAPIX|PARAMOUNT|PRIME\s*VIDEO|SONY|SPACE|STUDIO\s*UNIVERSAL|SYFY|TCM|TNT(?!\s*SPORTS)|UNIVERSAL\s*(?:CHANNEL|TV)|USA|WARNER|STAR\s*CHANNEL|FX)\b",
            re.I,
        ),
    ),
    (
        "VARIEDADES",
        re.compile(
            r"\b(?:BIS|CANAL\s*BRASIL|CANAL\s*DO\s*BOI|FISH\s*TV|FOOD\s*NETWORK|GNT|HGTV|LIFETIME|MODO\s*VIAGEM|MULTISHOW|VIVA)\b|\bE!(?=\s|$)",
            re.I,
        ),
    ),
    ("Pluto TV", re.compile(r"\bPLUTO\b", re.I)),
)


def infer_category_from_name(name: str, default_group: str = "Outros") -> str:
    """Infer a friendly channel category from name when #EXTINF lacks group-title."""
    clean = str(name or "").strip()
    if clean:
        for category, pattern in _INFER_CATEGORY_RULES:
            if pattern.search(clean):
                return category
    return default_group or "Outros"


def classify_kind(raw_group: str, name: str, url: str) -> str:
    """Classify an entry as live channel, VOD or radio using its group title."""
    group = (raw_group or "").upper()
    if any(tok in group for tok in _RADIO_GROUP_TOKENS):
        return "radio"
    # A direct media file is always on-demand, even when a sloppy group-title
    # says "CANAIS". This keeps VOD out of routine health maintenance.
    low_url = (url or "").lower().split("?", 1)[0]
    if (
        any(low_url.endswith(ext) for ext in (".mp4", ".mkv", ".avi", ".mov", ".m4v"))
        or "/movie/" in low_url
        or "/series/" in low_url
    ):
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
    pending_has_group = False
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
            explicit_group = clean_text(attrs.get("group-title") or "", 60, "")
            pending_has_group = bool(explicit_group)
            pending_group = explicit_group or source_name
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
        has_group = pending_has_group
        group = pending_group or source_name
        if not has_group:
            group = infer_category_from_name(name, group)
        logo = pending_logo
        tvg_id = pending_tvg_id
        pending_name = ""
        pending_group = source_name
        pending_has_group = False
        pending_logo = ""
        pending_tvg_id = ""

        if not stream_url:
            continue
        norm_group = normalize_category(group)
        host, port = _host_port(stream_url)
        quality, height = parse_quality_from_name(name, raw_group=group)
        meta = extract_entry_metadata(name, group, stream_url)
        yield {
            "id": channel_id_for_url(stream_url),
            "url": stream_url,
            "name": name,
            "nameNorm": norm_text(name),
            "groupKey": channel_group_key(name, norm_group),
            "group": norm_group,
            "rawGroup": group,
            "quality": quality,
            "height": height,
            "logo": logo,
            "tvgId": tvg_id,
            "kind": meta["kind"],
            "mediaType": meta["mediaType"],
            "audio": meta["audio"],
            "codec": meta["codec"],
            "year": meta["year"],
            "genre": meta["genre"],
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
            height, logo, tvg_id, source_key, source_name, kind, media_type,
            audio, codec, year, genre, priority, host, port, active,
            created_at, updated_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)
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
            media_type=CASE WHEN {_TAKE_EXCLUDED}
                            THEN excluded.media_type ELSE channels.media_type END,
            audio=CASE WHEN {_TAKE_EXCLUDED}
                       THEN excluded.audio ELSE channels.audio END,
            codec=CASE WHEN {_TAKE_EXCLUDED}
                       THEN excluded.codec ELSE channels.codec END,
            year=CASE WHEN ({_TAKE_EXCLUDED} OR channels.year = 0) AND excluded.year > 0
                      THEN excluded.year ELSE channels.year END,
            genre=CASE WHEN {_TAKE_EXCLUDED} AND excluded.genre <> ''
                       THEN excluded.genre ELSE channels.genre END,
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
                    entry.get("mediaType") or entry["kind"],
                    entry.get("audio") or "",
                    entry.get("codec") or "",
                    int(entry.get("year") or 0),
                    entry.get("genre") or "",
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
                if imported % (batch_size * 2) == 0:
                    time.sleep(0.002)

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


_QUALITY_CANONICAL = {
    "4k": "4K",
    "1080p": "1080p",
    "720p": "720p",
    "480p": "480p",
    "sd": "SD",
    "auto": "Auto",
}


def _quality_clause(quality_filter: str) -> Tuple[Optional[str], List[Any]]:
    q = (quality_filter or "").strip().lower()
    if not q or q == "todas":
        return None, []
    if q == "estaveis":
        return "COALESCE(h.status,'unknown') IN ('ok','unknown')", []
    if q == "hd":
        return "c.quality IN ('4K','1080p','720p')", []
    if q in _QUALITY_CANONICAL:
        return "c.quality=?", [_QUALITY_CANONICAL[q]]
    return "LOWER(c.quality)=?", [q]


_FACETS_CACHE: Dict[Any, Tuple[float, Dict[str, Dict[str, int]]]] = {}
_BASE_FACETS_CACHE: Dict[str, Tuple[float, Dict[str, Dict[str, int]]]] = {}
_FILTERED_CATS_CACHE: Dict[Any, Tuple[float, Dict[str, int]]] = {}
_STATS_CACHE: Dict[str, Tuple[float, Dict[str, int]]] = {}
_HOST_CACHE: Dict[str, Tuple[float, List[str]]] = {}
_HOST_FAIL_STREAK: Dict[Tuple[str, int], Tuple[float, set]] = {}
_HOST_SAMPLE_VERIFIED_AT: Dict[Tuple[str, int], float] = {}
_VOD_HOST_CACHE: Dict[str, Tuple[float, Dict[str, List[str]]]] = {}
_VOD_HOST_FAIL_STREAK: Dict[Tuple[str, int, str], Tuple[float, set]] = {}
_VOD_HOST_VERIFIED_AT: Dict[Tuple[str, int, str], float] = {}
_HOST_LOCK = threading.Lock()
_QUERY_CACHE_TTL = 20.0
_STATS_TTL = 60.0
_FACETS_TTL = 300.0
_FILTERED_CATS_TTL = 120.0
_BASE_FACETS_TTL = 86400.0
_HOST_CACHE_TTL = 15.0
_DEAD_HOST_TTL_SEC = 1800
_PROBE_BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"


def _db_key(path: Optional[Path] = None) -> str:
    return str(Path(path) if path else db_path())


def vod_scope_of_url(url: str) -> str:
    """Return VOD quarantine scope ('movie', 'series', 'vod') or '' for live URLs."""
    low = (url or "").lower().split("?", 1)[0]
    if "/movie/" in low:
        return "movie"
    if "/series/" in low:
        return "series"
    if low.endswith((".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm")):
        return "vod"
    return ""


def _is_vod_url_str(url: str) -> bool:
    return bool(vod_scope_of_url(url))


def _get_quarantined_hosts(
    table: str,
    cache_dict: Dict[str, Tuple[float, List[str]]],
    path: Optional[Path] = None,
) -> List[str]:
    if not db_exists(path):
        return []
    key = _db_key(path)
    now = time.time()
    with _HOST_LOCK:
        cached = cache_dict.get(key)
        if cached and (now - cached[0]) < _HOST_CACHE_TTL:
            return list(cached[1])
    hosts: List[str] = []
    try:
        with _connect(path) as conn:
            rows = conn.execute(
                f"SELECT DISTINCT host FROM {table} WHERE status='bad' AND next_check > ?",
                (int(now),),
            ).fetchall()
            hosts = [str(r[0]) for r in rows if r and r[0]]
    except Exception:
        hosts = []
    with _HOST_LOCK:
        cache_dict[key] = (now, hosts)
    return list(hosts)


def get_dead_hosts(path: Optional[Path] = None) -> List[str]:
    """Return hostnames quarantined in host_health (cached briefly)."""
    return _get_quarantined_hosts("host_health", _HOST_CACHE, path=path)


def get_dead_vod_hosts_by_scope(path: Optional[Path] = None) -> Dict[str, List[str]]:
    """Return quarantined VOD hostnames grouped by scope ('movie', 'series', 'vod')."""
    empty: Dict[str, List[str]] = {"movie": [], "series": [], "vod": []}
    if not db_exists(path):
        return empty
    key = _db_key(path)
    now = time.time()
    with _HOST_LOCK:
        cached = _VOD_HOST_CACHE.get(key)
        if cached and (now - cached[0]) < _HOST_CACHE_TTL:
            return {k: list(v) for k, v in cached[1].items()}
    by_scope: Dict[str, List[str]] = {"movie": [], "series": [], "vod": []}
    try:
        with _connect(path) as conn:
            rows = conn.execute(
                "SELECT DISTINCT scope, host FROM vod_host_health WHERE status='bad' AND next_check > ?",
                (int(now),),
            ).fetchall()
            for r in rows:
                if not r or not r[1]:
                    continue
                sc = str(r[0] or "vod").lower()
                bucket = sc if sc in ("movie", "series") else "vod"
                h = str(r[1])
                if h not in by_scope[bucket]:
                    by_scope[bucket].append(h)
    except Exception:
        by_scope = {"movie": [], "series": [], "vod": []}
    with _HOST_LOCK:
        _VOD_HOST_CACHE[key] = (now, by_scope)
    return {k: list(v) for k, v in by_scope.items()}


def get_dead_vod_hosts(path: Optional[Path] = None, scope: str = "") -> List[str]:
    """Return hostnames whose VOD endpoints are quarantined, optionally filtered by scope."""
    by_scope = get_dead_vod_hosts_by_scope(path)
    sc = (scope or "").strip().lower()
    if sc in ("movie", "series", "vod"):
        return sorted(set(by_scope.get(sc, ())) | set(by_scope.get("vod", ())))
    return sorted({h for hs in by_scope.values() for h in hs})


def _normalize_dead_vod_scopes(
    dead_hosts: Sequence[str],
    dead_vod_hosts: Union[Sequence[str], Dict[str, Sequence[str]]],
) -> Tuple[List[str], List[str], List[str]]:
    """Return non-overlapping (movie_only, series_only, generic_vod_only) dead host lists."""
    dead_set = {h for h in dead_hosts if h}
    if isinstance(dead_vod_hosts, dict):
        gen_only = sorted({h for h in dead_vod_hosts.get("vod", ()) if h and h not in dead_set})
        skip = dead_set | set(gen_only)
        movie_only = sorted({h for h in dead_vod_hosts.get("movie", ()) if h and h not in skip})
        series_only = sorted({h for h in dead_vod_hosts.get("series", ()) if h and h not in skip})
        return movie_only, series_only, gen_only
    gen_only = sorted({h for h in dead_vod_hosts if h and h not in dead_set})
    return [], [], gen_only


def _vod_only_bad_sql(
    dead_hosts: Sequence[str],
    dead_vod_hosts: Union[Sequence[str], Dict[str, Sequence[str]]],
) -> Tuple[str, List[Any]]:
    """Build non-overlapping SQL condition matching active rows hidden solely by VOD quarantine."""
    movie_only, series_only, gen_only = _normalize_dead_vod_scopes(dead_hosts, dead_vod_hosts)
    parts: List[str] = []
    params: List[Any] = []
    if gen_only:
        parts.append(f"c.host IN ({','.join('?' for _ in gen_only)})")
        params.extend(gen_only)
    if movie_only:
        parts.append(f"(c.media_type='movie' AND c.host IN ({','.join('?' for _ in movie_only)}))")
        params.extend(movie_only)
    if series_only:
        parts.append(f"(c.media_type='series' AND c.host IN ({','.join('?' for _ in series_only)}))")
        params.extend(series_only)
    if not parts:
        return "", []
    return f"c.kind='vod' AND ({' OR '.join(parts)})", params


def _host_visibility_clauses(
    dead_hosts: Sequence[str],
    dead_vod_hosts: Union[Sequence[str], Dict[str, Sequence[str]]],
) -> Tuple[List[str], List[Any]]:
    """Build SQL host exclusion clauses covering whole-host and scoped VOD quarantines."""
    clauses: List[str] = []
    params: List[Any] = []
    dead_list = [h for h in dead_hosts if h]
    if dead_list:
        clauses.append(f"c.host NOT IN ({','.join('?' for _ in dead_list)})")
        params.extend(dead_list)
    movie_only, series_only, gen_only = _normalize_dead_vod_scopes(dead_list, dead_vod_hosts)
    if gen_only:
        clauses.append(
            f"(c.kind <> 'vod' OR c.host NOT IN ({','.join('?' for _ in gen_only)}))"
        )
        params.extend(gen_only)
    if movie_only:
        clauses.append(
            f"(c.kind <> 'vod' OR c.media_type <> 'movie' OR c.host NOT IN ({','.join('?' for _ in movie_only)}))"
        )
        params.extend(movie_only)
    if series_only:
        clauses.append(
            f"(c.kind <> 'vod' OR c.media_type <> 'series' OR c.host NOT IN ({','.join('?' for _ in series_only)}))"
        )
        params.extend(series_only)
    return clauses, params


def get_host_health_summary(path: Optional[Path] = None) -> Dict[str, Any]:
    """Return counts and list of quarantined dead hosts."""
    if not db_exists(path):
        return {"ok": 0, "bad": 0, "bad_hosts": []}
    now = int(time.time())
    try:
        with _connect(path) as conn:
            ok_cnt = conn.execute(
                "SELECT COUNT(DISTINCT host) FROM host_health WHERE status='ok'"
            ).fetchone()[0]
            bad_rows = conn.execute(
                "SELECT DISTINCT host FROM host_health WHERE status='bad' AND next_check > ? ORDER BY host",
                (now,),
            ).fetchall()
            bad_hosts = [str(r[0]) for r in bad_rows if r and r[0]]
            return {"ok": int(ok_cnt or 0), "bad": len(bad_hosts), "bad_hosts": bad_hosts}
    except Exception:
        return {"ok": 0, "bad": 0, "bad_hosts": []}


def latest_host_probe_at(path: Optional[Path] = None) -> int:
    """Timestamp of the most recent probe recorded in host_health (0 if never)."""
    if not db_exists(path):
        return 0
    try:
        with _connect(path) as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(last_check), 0) FROM host_health"
            ).fetchone()
            return int(row[0] or 0) if row else 0
    except Exception:
        return 0


def _mark_quarantine_table(
    table: str,
    cache_dict: Dict[str, Tuple[float, List[str]]],
    streak_dict: Dict[Tuple[str, int], Tuple[float, set]],
    host: str,
    port: int = 80,
    status: str = "bad",
    fail_count: int = 1,
    ttl_sec: int = _DEAD_HOST_TTL_SEC,
    path: Optional[Path] = None,
) -> None:
    clean_host = (host or "").strip().lower()
    if not clean_host or not db_exists(path):
        return
    ensure_schema(path)
    now = int(time.time())
    nxt = (now + max(60, int(ttl_sec))) if status == "bad" else 0
    last_ok = now if status == "ok" else 0
    with _connect(path) as conn:
        conn.execute(
            f"""
            INSERT INTO {table}(host, port, status, fail_count, last_ok, last_check, next_check)
            VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(host, port) DO UPDATE SET
                status=excluded.status,
                fail_count=excluded.fail_count,
                last_ok=CASE WHEN excluded.last_ok > 0 THEN excluded.last_ok ELSE {table}.last_ok END,
                last_check=excluded.last_check,
                next_check=excluded.next_check
            """,
            (clean_host, int(port or 80), status, int(fail_count), last_ok, now, nxt),
        )
        conn.execute("DELETE FROM meta WHERE key=?", (_SERIES_META_KEY,))
        conn.commit()
    with _HOST_LOCK:
        cache_dict.pop(_db_key(path), None)
        if status == "ok":
            streak_dict.pop((clean_host, int(port or 80)), None)
    invalidate_query_cache()


def mark_host_health(
    host: str,
    port: int = 80,
    status: str = "bad",
    fail_count: int = 1,
    ttl_sec: int = _DEAD_HOST_TTL_SEC,
    path: Optional[Path] = None,
) -> None:
    """Persist host-level health ('ok' or 'bad') and refresh visibility caches."""
    _mark_quarantine_table(
        "host_health",
        _HOST_CACHE,
        _HOST_FAIL_STREAK,
        host=host,
        port=port,
        status=status,
        fail_count=fail_count,
        ttl_sec=ttl_sec,
        path=path,
    )


def mark_vod_host_health(
    host: str,
    port: int = 80,
    status: str = "bad",
    fail_count: int = 1,
    ttl_sec: int = _DEAD_HOST_TTL_SEC,
    path: Optional[Path] = None,
    scope: str = "vod",
) -> None:
    """Persist scoped VOD host health ('movie', 'series', 'vod') without affecting live TV."""
    clean_host = (host or "").strip().lower()
    clean_scope = scope if scope in ("movie", "series") else "vod"
    if not clean_host or not db_exists(path):
        return
    ensure_schema(path)
    now = int(time.time())
    nxt = (now + max(60, int(ttl_sec))) if status == "bad" else 0
    last_ok = now if status == "ok" else 0
    with _connect(path) as conn:
        conn.execute(
            """
            INSERT INTO vod_host_health(host, port, scope, status, fail_count, last_ok, last_check, next_check)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(host, port, scope) DO UPDATE SET
                status=excluded.status,
                fail_count=excluded.fail_count,
                last_ok=CASE WHEN excluded.last_ok > 0 THEN excluded.last_ok ELSE vod_host_health.last_ok END,
                last_check=excluded.last_check,
                next_check=excluded.next_check
            """,
            (clean_host, int(port or 80), clean_scope, status, int(fail_count), last_ok, now, nxt),
        )
        conn.execute("DELETE FROM meta WHERE key=?", (_SERIES_META_KEY,))
        conn.commit()
    with _HOST_LOCK:
        _VOD_HOST_CACHE.pop(_db_key(path), None)
        if status == "ok":
            _VOD_HOST_FAIL_STREAK.pop((clean_host, int(port or 80), clean_scope), None)
    invalidate_query_cache()


def clear_host_health(path: Optional[Path] = None) -> None:
    with _HOST_LOCK:
        _HOST_CACHE.clear()
        _HOST_FAIL_STREAK.clear()
        _HOST_SAMPLE_VERIFIED_AT.clear()
        _VOD_HOST_CACHE.clear()
        _VOD_HOST_FAIL_STREAK.clear()
        _VOD_HOST_VERIFIED_AT.clear()
    if not db_exists(path):
        return
    try:
        ensure_schema(path)
        with _connect(path) as conn:
            conn.execute("DELETE FROM host_health")
            conn.execute("DELETE FROM vod_host_health")
            conn.execute("DELETE FROM meta WHERE key=?", (_SERIES_META_KEY,))
            conn.commit()
    except Exception:
        pass
    invalidate_query_cache()


def _sample_urls_for_host(
    conn: sqlite3.Connection,
    host: str,
    port: int,
    exclude_url: str = "",
    limit: int = 4,
    kind: str = "",
    media_type: str = "",
) -> List[str]:
    """Pick bounded sample URLs for a host via idx_channels_host (active+0 avoids active-index scans)."""
    urls: List[str] = []
    seen: set = {exclude_url} if exclude_url else set()
    kind_sql = " AND kind=?" if kind else ""
    mt_sql = ""
    q_params: List[Any] = [host, int(port or 80)]
    if kind:
        q_params.append(kind)
    if media_type in ("movie", "series"):
        mt_sql = " AND media_type=?"
        q_params.append(media_type)
    elif media_type == "other":
        mt_sql = " AND COALESCE(media_type,'') NOT IN ('movie','series')"
    q_params.append(int(limit) + (1 if exclude_url else 0))
    rows = conn.execute(
        f"SELECT url FROM channels WHERE host=? AND port=? AND active+0=1{kind_sql}{mt_sql} LIMIT ?",
        q_params,
    ).fetchall()
    for r in rows:
        u = str(r[0] or "")
        if u and u not in seen:
            seen.add(u)
            urls.append(u)
            if len(urls) >= limit:
                return urls
    return urls


def note_host_probe(
    url: str,
    ok: bool = True,
    status_code: int = 0,
    path: Optional[Path] = None,
) -> None:
    """Update runtime host health from playback/probe results without penalizing 429 or partial catalogs."""
    if not url or int(status_code or 0) == 429:
        return
    host, port = _host_port(url)
    if not host or not db_exists(path):
        return
    now = time.time()
    key = (host, port)
    vscope = vod_scope_of_url(url)
    is_vod = bool(vscope)
    vkey = (host, port, vscope)
    if ok:
        was_bad = host in get_dead_hosts(path)
        was_vod_bad = is_vod and (host in get_dead_vod_hosts(path, scope=vscope))
        with _HOST_LOCK:
            _HOST_FAIL_STREAK.pop(key, None)
            _HOST_SAMPLE_VERIFIED_AT[key] = now
            if is_vod:
                _VOD_HOST_FAIL_STREAK.pop(vkey, None)
                _VOD_HOST_VERIFIED_AT[vkey] = now
        if was_bad:
            mark_host_health(host, port=port, status="ok", fail_count=0, path=path)
        if was_vod_bad:
            mark_vod_host_health(host, port=port, status="ok", fail_count=0, path=path, scope=vscope)
        return

    with _HOST_LOCK:
        last_verified = float(_HOST_SAMPLE_VERIFIED_AT.get(key) or 0.0)
        if (now - last_verified) < 60.0:
            _HOST_FAIL_STREAK.pop(key, None)
            count = 0
        else:
            ts0, urls = _HOST_FAIL_STREAK.get(key, (now, set()))
            if (now - ts0) > 600.0:
                ts0, urls = now, set()
            urls.add(str(url)[:180])
            _HOST_FAIL_STREAK[key] = (ts0, urls)
            count = len(urls)

        vod_count = 0
        if is_vod:
            last_vod_ok = float(_VOD_HOST_VERIFIED_AT.get(vkey) or 0.0)
            if (now - last_vod_ok) < 60.0:
                _VOD_HOST_FAIL_STREAK.pop(vkey, None)
            else:
                vts0, vurls = _VOD_HOST_FAIL_STREAK.get(vkey, (now, set()))
                if (now - vts0) > 600.0:
                    vts0, vurls = now, set()
                vurls.add(str(url)[:180])
                _VOD_HOST_FAIL_STREAK[vkey] = (vts0, vurls)
                vod_count = len(vurls)

    if count >= 3:
        sample_urls: List[str] = []
        try:
            with _connect(path) as conn:
                sample_urls = _sample_urls_for_host(
                    conn, host, port, exclude_url=url, limit=4
                )
        except Exception:
            sample_urls = []
        any_ok = False
        for su in sample_urls:
            ok_res, _code = _probe_single_url(su, timeout=2.5)
            if ok_res:
                any_ok = True
                break
        if any_ok:
            with _HOST_LOCK:
                _HOST_SAMPLE_VERIFIED_AT[key] = time.time()
                _HOST_FAIL_STREAK.pop(key, None)
        else:
            mark_host_health(host, port=port, status="bad", fail_count=count, path=path)

    if is_vod and vod_count >= 2:
        vod_samples: List[str] = []
        sample_mt = vscope if vscope in ("movie", "series") else "other"
        try:
            with _connect(path) as conn:
                vod_samples = _sample_urls_for_host(
                    conn, host, port, exclude_url=url, limit=3, kind="vod", media_type=sample_mt
                )
                if not vod_samples and sample_mt == "other":
                    vod_samples = _sample_urls_for_host(
                        conn, host, port, exclude_url=url, limit=3, kind="vod"
                    )
        except Exception:
            vod_samples = []
        vod_ok = False
        for vs in vod_samples:
            ok_v, _code = _probe_vod_candidate(vs, timeout=2.5, path=path)
            if ok_v:
                vod_ok = True
                break
        if vod_ok:
            with _HOST_LOCK:
                _VOD_HOST_VERIFIED_AT[vkey] = time.time()
                _VOD_HOST_FAIL_STREAK.pop(vkey, None)
        else:
            mark_vod_host_health(host, port=port, status="bad", fail_count=vod_count, path=path, scope=vscope)


def _probe_vod_candidate(
    url: str,
    timeout: float = 4.5,
    path: Optional[Path] = None,
) -> Tuple[bool, int]:
    """Probe a stream URL, verifying episode IDs when a series URL is an Xtream series_id stub."""
    from core import xtream_series

    if xtream_series.parse_xtream_series_url(url):
        is_stub = True
        if db_exists(path):
            try:
                with _connect(path) as conn:
                    row = conn.execute(
                        "SELECT name FROM channels WHERE url=? LIMIT 1", (url,)
                    ).fetchone()
                    if row:
                        is_stub = xtream_series.is_xtream_series_stub(row[0] or "", url)
            except Exception:
                pass
        if is_stub:
            return xtream_series.probe_series_url(url, _probe_single_url, timeout=timeout)
    return _probe_single_url(url, timeout=timeout)


def _probe_single_url(url: str, timeout: float = 4.5) -> Tuple[bool, int]:
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": _PROBE_BROWSER_UA,
                "Range": "bytes=0-63",
                "Connection": "close",
            },
        )
        with safe_urlopen(req, timeout=timeout) as resp:
            resp.read(128)
            return True, int(getattr(resp, "status", 200) or 200)
    except urllib.error.HTTPError as he:
        code = int(getattr(he, "code", 0) or 0)
        try:
            he.close()
        except Exception:
            pass
        if code in (200, 206, 416, 429):
            return True, code
        return False, code
    except Exception:
        return False, 0


def probe_all_hosts(
    max_workers: int = 24,
    timeout: float = 4.5,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Quickly test sample URLs per distinct host to quarantine dead servers in seconds."""
    if not db_exists(path):
        return {"hosts_checked": 0, "hosts_ok": 0, "hosts_bad": 0, "bad_host_list": []}
    ensure_schema(path)
    with _connect(path) as conn:
        groups = conn.execute(
            """
            SELECT host, port, COUNT(*) AS cnt, MIN(url) AS u1, MAX(url) AS u2
            FROM channels
            WHERE active=1 AND host <> ''
            GROUP BY host, port
            ORDER BY cnt DESC
            """
        ).fetchall()
        vod_groups = conn.execute(
            """
            SELECT host, port, media_type, MIN(url) AS u1, MAX(url) AS u2
            FROM channels
            WHERE active=1 AND host <> '' AND kind='vod'
            GROUP BY host, port, media_type
            """
        ).fetchall()
        samples: Dict[Tuple[str, int], List[str]] = {}
        vod_samples: Dict[Tuple[str, int], Dict[str, List[str]]] = {}
        for vg in vod_groups:
            vh, vp = str(vg[0]), int(vg[1] or 80)
            vmt = str(vg[2] or "").lower()
            vsc = vmt if vmt in ("movie", "series") else "vod"
            sc_map = vod_samples.setdefault((vh, vp), {})
            bucket = sc_map.setdefault(vsc, [])
            for vc in (vg[3], vg[4]):
                vu = str(vc or "")
                if vu and vu not in bucket:
                    bucket.append(vu)
            sc_map[vsc] = bucket[:2]

        for r in groups:
            h, p, cnt = str(r[0]), int(r[1] or 80), int(r[2] or 0)
            ulist: List[str] = []
            for cand in (r[3], r[4]):
                u = str(cand or "")
                if u and u not in ulist:
                    ulist.append(u)
            if cnt >= 20:
                for off in (250, 1200):
                    if off >= cnt:
                        continue
                    extra = conn.execute(
                        "SELECT url FROM channels WHERE host=? AND port=? AND active+0=1 LIMIT 1 OFFSET ?",
                        (h, p, off),
                    ).fetchone()
                    if extra and extra[0]:
                        eu = str(extra[0])
                        if eu not in ulist:
                            ulist.append(eu)
            krow = conn.execute(
                "SELECT url FROM channels WHERE host=? AND port=? AND active+0=1 AND kind='live' LIMIT 1",
                (h, p),
            ).fetchone()
            if krow and krow[0]:
                ku = str(krow[0])
                if ku not in ulist:
                    ulist.append(ku)
            if ulist:
                # Probe live streams first and cap per-host samples to avoid upstream rate limits.
                ulist.sort(key=lambda u: 0 if "/live/" in u.lower() else 1)
                samples[(h, p)] = ulist[:4]

    if not samples:
        return {"hosts_checked": 0, "hosts_ok": 0, "hosts_bad": 0, "bad_host_list": []}

    def _probe_host(
        hp: Tuple[str, int], ulist: List[str]
    ) -> Tuple[int, int, Dict[str, Tuple[int, int]]]:
        ok_cnt = 0
        fail_cnt = 0
        checked_cache: Dict[str, bool] = {}
        for u in ulist:
            try:
                ok, _ = (
                    _probe_vod_candidate(u, timeout, path=path)
                    if "/series/" in u.lower()
                    else _probe_single_url(u, timeout)
                )
                checked_cache[u] = ok
                if ok:
                    ok_cnt += 1
                    break
                fail_cnt += 1
            except Exception:
                checked_cache[u] = False
                fail_cnt += 1

        vod_scope_res: Dict[str, Tuple[int, int]] = {}
        for sc, vurls in (vod_samples.get(hp) or {}).items():
            vod_ok_cnt = 0
            vod_fail_cnt = 0
            for vu in vurls:
                if vu in checked_cache:
                    v_ok = checked_cache[vu]
                else:
                    try:
                        v_ok, _ = _probe_vod_candidate(vu, timeout, path=path)
                        checked_cache[vu] = v_ok
                    except Exception:
                        v_ok = False
                if v_ok:
                    vod_ok_cnt += 1
                    break
                vod_fail_cnt += 1
            vod_scope_res[sc] = (vod_ok_cnt, vod_fail_cnt)
        return ok_cnt, fail_cnt, vod_scope_res

    results: Dict[Tuple[str, int], Tuple[int, int, Dict[str, Tuple[int, int]]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(samples)))) as ex:
        fut_map = {ex.submit(_probe_host, hp, ulist): hp for hp, ulist in samples.items()}
        for fut in concurrent.futures.as_completed(fut_map):
            hp = fut_map[fut]
            try:
                results[hp] = fut.result()
            except Exception:
                fallback_scopes = {
                    sc: (0, len(vurls)) for sc, vurls in (vod_samples.get(hp) or {}).items()
                }
                results[hp] = (0, len(samples.get(hp) or ()), fallback_scopes)

    total_ok_probes = sum(
        v[0] + sum(sc_res[0] for sc_res in v[2].values()) for v in results.values()
    )
    if total_ok_probes < 2:
        # Local network looks offline; avoid quarantining valid lists.
        return {"hosts_checked": len(results), "hosts_ok": 0, "hosts_bad": 0, "bad_host_list": [], "aborted": True}

    now = int(time.time())
    nxt_bad = now + _DEAD_HOST_TTL_SEC
    ok_hosts = 0
    bad_host_names: List[str] = []
    with _connect(path) as conn:
        for (h, p), (ok_cnt, fail_cnt, vod_scope_res) in results.items():
            if ok_cnt > 0:
                ok_hosts += 1
                conn.execute(
                    """
                    INSERT INTO host_health(host, port, status, fail_count, last_ok, last_check, next_check)
                    VALUES(?, ?, 'ok', 0, ?, ?, 0)
                    ON CONFLICT(host, port) DO UPDATE SET
                        status='ok', fail_count=0, last_ok=excluded.last_ok,
                        last_check=excluded.last_check, next_check=0
                    """,
                    (h, p, now, now),
                )
            elif fail_cnt > 0:
                bad_host_names.append(h)
                conn.execute(
                    """
                    INSERT INTO host_health(host, port, status, fail_count, last_ok, last_check, next_check)
                    VALUES(?, ?, 'bad', ?, 0, ?, ?)
                    ON CONFLICT(host, port) DO UPDATE SET
                        status='bad', fail_count=excluded.fail_count,
                        last_check=excluded.last_check, next_check=excluded.next_check
                    """,
                    (h, p, fail_cnt, now, nxt_bad),
                )
            for sc, (vod_ok_cnt, vod_fail_cnt) in vod_scope_res.items():
                if vod_ok_cnt > 0:
                    conn.execute(
                        """
                        INSERT INTO vod_host_health(host, port, scope, status, fail_count, last_ok, last_check, next_check)
                        VALUES(?, ?, ?, 'ok', 0, ?, ?, 0)
                        ON CONFLICT(host, port, scope) DO UPDATE SET
                            status='ok', fail_count=0, last_ok=excluded.last_ok,
                            last_check=excluded.last_check, next_check=0
                        """,
                        (h, p, sc, now, now),
                    )
                elif vod_fail_cnt > 0:
                    conn.execute(
                        """
                        INSERT INTO vod_host_health(host, port, scope, status, fail_count, last_ok, last_check, next_check)
                        VALUES(?, ?, ?, 'bad', ?, 0, ?, ?)
                        ON CONFLICT(host, port, scope) DO UPDATE SET
                            status='bad', fail_count=excluded.fail_count,
                            last_check=excluded.last_check, next_check=excluded.next_check
                        """,
                        (h, p, sc, vod_fail_cnt, now, nxt_bad),
                    )
        conn.execute("DELETE FROM meta WHERE key=?", (_SERIES_META_KEY,))
        conn.commit()
    with _HOST_LOCK:
        _HOST_CACHE.pop(_db_key(path), None)
        _HOST_FAIL_STREAK.clear()
        _VOD_HOST_CACHE.pop(_db_key(path), None)
        _VOD_HOST_FAIL_STREAK.clear()
    invalidate_query_cache()
    bad_unique = sorted(set(bad_host_names))
    return {
        "hosts_checked": len(results),
        "hosts_ok": ok_hosts,
        "hosts_bad": len(bad_unique),
        "bad_host_list": bad_unique,
    }


def reprobe_dead_hosts(
    max_workers: int = 16,
    timeout: float = 4.5,
    min_recheck_sec: int = 300,
    path: Optional[Path] = None,
) -> Dict[str, int]:
    """Re-probe quarantined hosts/VOD-scopes periodically so recovered servers return quickly."""
    if not db_exists(path):
        return {"checked": 0, "recovered": 0}
    ensure_schema(path)
    now = int(time.time())
    cutoff = now - max(60, int(min_recheck_sec))
    targets: Dict[Tuple[str, int], Dict[str, Any]] = {}
    with _connect(path) as conn:
        for r in conn.execute(
            "SELECT host, port FROM host_health WHERE status='bad' AND last_check <= ?",
            (cutoff,),
        ).fetchall():
            hp = (str(r[0]), int(r[1] or 80))
            entry = targets.setdefault(hp, {"live_bad": False, "live_urls": [], "vod_scopes": {}})
            entry["live_bad"] = True
            entry["live_urls"] = _sample_urls_for_host(conn, hp[0], hp[1], limit=3)

        for r in conn.execute(
            "SELECT host, port, scope FROM vod_host_health WHERE status='bad' AND last_check <= ?",
            (cutoff,),
        ).fetchall():
            hp = (str(r[0]), int(r[1] or 80))
            sc = str(r[2] or "vod")
            entry = targets.setdefault(hp, {"live_bad": False, "live_urls": [], "vod_scopes": {}})
            sample_mt = sc if sc in ("movie", "series") else ""
            entry["vod_scopes"][sc] = _sample_urls_for_host(
                conn, hp[0], hp[1], limit=2, kind="vod", media_type=sample_mt
            )

    if not targets:
        return {"checked": 0, "recovered": 0}

    def _check(hp: Tuple[str, int], meta: Dict[str, Any]) -> Tuple[bool, Dict[str, bool]]:
        live_ok = False
        if meta["live_bad"]:
            for u in meta["live_urls"]:
                ok, _ = _probe_vod_candidate(u, timeout, path=path)
                if ok:
                    live_ok = True
                    break
        vod_res: Dict[str, bool] = {}
        for sc, vurls in (meta.get("vod_scopes") or {}).items():
            sc_ok = False
            for u in vurls:
                ok, _ = _probe_vod_candidate(u, timeout, path=path)
                if ok:
                    sc_ok = True
                    break
            vod_res[sc] = sc_ok
        return live_ok, vod_res

    outcomes: Dict[Tuple[str, int], Tuple[bool, Dict[str, bool]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(targets)))) as ex:
        futs = {ex.submit(_check, hp, meta): hp for hp, meta in targets.items()}
        for fut in concurrent.futures.as_completed(futs):
            hp = futs[fut]
            try:
                outcomes[hp] = fut.result()
            except Exception:
                outcomes[hp] = (False, {sc: False for sc in targets[hp].get("vod_scopes") or {}})

    recovered = 0
    nxt_bad = now + _DEAD_HOST_TTL_SEC
    with _connect(path) as conn:
        for (h, p), (live_ok, vod_res) in outcomes.items():
            meta = targets[(h, p)]
            if meta["live_bad"]:
                if live_ok:
                    recovered += 1
                    conn.execute(
                        "UPDATE host_health SET status='ok', fail_count=0, last_ok=?, last_check=?, next_check=0 WHERE host=? AND port=?",
                        (now, now, h, p),
                    )
                else:
                    conn.execute(
                        "UPDATE host_health SET last_check=?, next_check=? WHERE host=? AND port=?",
                        (now, nxt_bad, h, p),
                    )
            for sc, sc_ok in vod_res.items():
                if sc_ok:
                    recovered += 1
                    conn.execute(
                        "UPDATE vod_host_health SET status='ok', fail_count=0, last_ok=?, last_check=?, next_check=0 WHERE host=? AND port=? AND scope=?",
                        (now, now, h, p, sc),
                    )
                else:
                    conn.execute(
                        "UPDATE vod_host_health SET last_check=?, next_check=? WHERE host=? AND port=? AND scope=?",
                        (now, nxt_bad, h, p, sc),
                    )
        if recovered > 0:
            conn.execute("DELETE FROM meta WHERE key=?", (_SERIES_META_KEY,))
        conn.commit()
    with _HOST_LOCK:
        _HOST_CACHE.pop(_db_key(path), None)
        _VOD_HOST_CACHE.pop(_db_key(path), None)
    if recovered > 0:
        invalidate_query_cache()
    return {"checked": len(outcomes), "recovered": recovered}


def invalidate_query_cache() -> None:
    """Drop cached aggregates after catalog writes."""
    _FACETS_CACHE.clear()
    _BASE_FACETS_CACHE.clear()
    _FILTERED_CATS_CACHE.clear()
    _SCOPED_FACETS_CACHE.clear()
    _STATS_CACHE.clear()
    _SERIES_CACHE.clear()
    with _HOST_LOCK:
        _HOST_CACHE.clear()
        _VOD_HOST_CACHE.clear()
    try:
        with _connect() as conn:
            conn.execute("DELETE FROM meta WHERE key='base_facets_v1'")
            conn.execute("DELETE FROM meta WHERE key='base_facets_v2'")
            conn.execute("DELETE FROM meta WHERE key='base_facets_v3'")
            conn.execute("DELETE FROM meta WHERE key='base_facets_v5'")
            conn.execute("DELETE FROM meta WHERE key='series_cache_v1'")
            conn.execute("DELETE FROM meta WHERE key='series_cache_v2'")
            conn.commit()
    except Exception:
        pass


def invalidate_series_category_cache(
    category: str,
    path: Optional[Path] = None,
    delta_count: int = 0,
) -> None:
    """Refresh series/query caches for one category without rebuilding base_facets."""
    cat_str = (category or "").strip()
    cat_norm = norm_text(cat_str)
    db_str = str(path or db_path())
    _SERIES_CACHE.pop((db_str, cat_norm), None)
    _FILTERED_CATS_CACHE.clear()
    _STATS_CACHE.clear()
    if delta_count and cat_str:
        for cache_dict in (_FACETS_CACHE, _BASE_FACETS_CACHE):
            for entry in list(cache_dict.values()):
                if not isinstance(entry, tuple) or len(entry) != 2 or not isinstance(entry[1], dict):
                    continue
                cats = entry[1].get("categories")
                if isinstance(cats, dict):
                    for ck in list(cats.keys()):
                        if ck.lower() == cat_str.lower():
                            cats[ck] = max(0, int(cats[ck] or 0) + int(delta_count))
                            break
                mtypes = entry[1].get("media_types")
                if isinstance(mtypes, dict) and "series" in mtypes:
                    mtypes["series"] = max(0, int(mtypes["series"] or 0) + int(delta_count))
    if db_exists(path):
        try:
            with _connect(path) as conn:
                stored = _series_cache_read(conn)
                if cat_norm in stored:
                    stored.pop(cat_norm, None)
                    _series_cache_write(conn, stored)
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
    _FILTERED_CATS_CACHE.clear()


def stats(path: Optional[Path] = None) -> Dict[str, int]:
    key = str(path or db_path())
    cached = _STATS_CACHE.get(key)
    if cached and (time.time() - cached[0]) < _STATS_TTL:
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
            # Drive the join from channel_health (~few thousand rows) via CROSS JOIN
            # so SQLite never scans all 600k+ channels just to count status totals.
            rows = conn.execute(
                """
                SELECT h.status, COUNT(*)
                FROM channel_health h
                CROSS JOIN channels c ON c.id=h.channel_id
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
) -> Dict[str, Any]:
    """Return category, quality, and structured metadata counts for the catalog."""
    key = (str(path or db_path()), bool(hide_bad), bool(hide_unstable))
    cached = _FACETS_CACHE.get(key)
    if cached and (time.time() - cached[0]) < _FACETS_TTL:
        return cached[1]
    if not db_exists(path):
        result: Dict[str, Any] = {
            "categories": {},
            "qualities": {},
            "media_types": {},
            "genres": {},
            "audio": {},
            "codecs": {},
            "years": {},
            "category_meta": {},
        }
        _FACETS_CACHE[key] = (time.time(), result)
        return result
    ensure_schema(path)
    with _connect(path) as conn:
        base_key = str(path or db_path())
        base = _BASE_FACETS_CACHE.get(base_key)
        if not base or (time.time() - base[0]) >= _BASE_FACETS_TTL:
            stored = None
            try:
                row = conn.execute(
                    "SELECT value FROM meta WHERE key='base_facets_v5'"
                ).fetchone()
                if row and row[0]:
                    stored = json.loads(row[0])
            except Exception:
                stored = None
            if (
                isinstance(stored, dict)
                and isinstance(stored.get("categories"), dict)
                and isinstance(stored.get("qualities"), dict)
                and isinstance(stored.get("category_meta"), dict)
            ):
                base = (time.time(), stored)
            else:
                mt_counts: Dict[str, Tuple[int, str]] = {}
                for mr in conn.execute(
                    "SELECT c.group_name, c.media_type, COUNT(*) "
                    "FROM channels c WHERE c.active=1 "
                    "GROUP BY c.group_name COLLATE NOCASE, c.media_type"
                ).fetchall():
                    gk = str(mr[0] or "").lower()
                    mt_n = int(mr[2] or 0)
                    mt_v = str(mr[1] or "live")
                    prev = mt_counts.get(gk)
                    if not prev or mt_n > prev[0]:
                        mt_counts[gk] = (mt_n, mt_v)
                base_cats: Dict[str, int] = {}
                cat_meta: Dict[str, Dict[str, str]] = {}
                for r in conn.execute(
                    "SELECT MAX(c.group_name), COUNT(*), MAX(c.genre) "
                    "FROM channels c "
                    "INDEXED BY idx_channels_group_order "
                    "WHERE c.active=1 "
                    "GROUP BY c.group_name COLLATE NOCASE"
                ).fetchall():
                    cname = str(r[0] or "")
                    if not cname:
                        continue
                    base_cats[cname] = int(r[1] or 0)
                    dom = mt_counts.get(cname.lower())
                    cat_meta[cname] = {
                        "mediaType": dom[1] if dom else "live",
                        "genre": str(r[2] or ""),
                    }
                base_quals = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT c.quality, COUNT(*) FROM channels c "
                        "WHERE c.active=1 GROUP BY c.quality"
                    ).fetchall()
                }
                base_types = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT c.media_type, COUNT(*) FROM channels c "
                        "WHERE c.active=1 GROUP BY c.media_type"
                    ).fetchall()
                }
                base_audio = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT c.audio, COUNT(*) FROM channels c "
                        "WHERE c.active=1 AND c.audio<>'' GROUP BY c.audio"
                    ).fetchall()
                }
                base_codecs = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT c.codec, COUNT(*) FROM channels c "
                        "WHERE c.active=1 AND c.codec<>'' GROUP BY c.codec"
                    ).fetchall()
                }
                base_genres = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT c.genre, COUNT(*) AS n FROM channels c "
                        "WHERE c.active=1 AND c.genre<>'' "
                        "GROUP BY c.genre ORDER BY n DESC LIMIT 250"
                    ).fetchall()
                }
                base_years = {
                    str(r[0]): int(r[1])
                    for r in conn.execute(
                        "SELECT c.year, COUNT(*) AS n FROM channels c "
                        "WHERE c.active=1 AND c.year>=1980 "
                        "GROUP BY c.year ORDER BY c.year DESC LIMIT 80"
                    ).fetchall()
                }
                base = (
                    time.time(),
                    {
                        "categories": base_cats,
                        "qualities": base_quals,
                        "media_types": base_types,
                        "audio": base_audio,
                        "codecs": base_codecs,
                        "genres": base_genres,
                        "years": base_years,
                        "category_meta": cat_meta,
                    },
                )
                try:
                    conn.execute(
                        "INSERT INTO meta(key,value) VALUES('base_facets_v5',?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (json.dumps(base[1]),),
                    )
                    conn.commit()
                except Exception:
                    pass
            _BASE_FACETS_CACHE[base_key] = base
        cats = dict(base[1]["categories"])
        quals = dict(base[1]["qualities"])
        mtypes = dict(base[1].get("media_types") or {})
        dead_hosts = get_dead_hosts(path) if hide_bad else []
        dead_vod_map = get_dead_vod_hosts_by_scope(path) if hide_bad else {}
        by_lower = {str(k).lower(): str(k) for k in cats}
        if dead_hosts:
            placeholders = ",".join("?" for _ in dead_hosts)
            drows = conn.execute(
                f"SELECT c.group_name, c.quality, c.media_type, COUNT(*) "
                f"FROM channels c WHERE c.active=1 AND c.host IN ({placeholders}) "
                f"GROUP BY c.group_name COLLATE NOCASE, c.quality, c.media_type",
                dead_hosts,
            ).fetchall()
            for r in drows:
                n = int(r[3] or 0)
                gkey = by_lower.get(str(r[0] or "").lower())
                q = str(r[1] or "")
                mt = str(r[2] or "")
                if gkey and gkey in cats:
                    cats[gkey] = max(0, cats[gkey] - n)
                if q in quals:
                    quals[q] = max(0, quals[q] - n)
                if mt in mtypes:
                    mtypes[mt] = max(0, mtypes[mt] - n)
        vod_bad_sql, vod_bad_params = _vod_only_bad_sql(dead_hosts, dead_vod_map)
        if vod_bad_sql:
            vdrows = conn.execute(
                f"SELECT c.group_name, c.quality, c.media_type, COUNT(*) "
                f"FROM channels c WHERE c.active=1 AND {vod_bad_sql} "
                f"GROUP BY c.group_name COLLATE NOCASE, c.quality, c.media_type",
                vod_bad_params,
            ).fetchall()
            for r in vdrows:
                n = int(r[3] or 0)
                gkey = by_lower.get(str(r[0] or "").lower())
                q = str(r[1] or "")
                mt = str(r[2] or "")
                if gkey and gkey in cats:
                    cats[gkey] = max(0, cats[gkey] - n)
                if q in quals:
                    quals[q] = max(0, quals[q] - n)
                if mt in mtypes:
                    mtypes[mt] = max(0, mtypes[mt] - n)
        excluded = set()
        if hide_bad:
            excluded.add("bad")
        if hide_unstable:
            excluded.add("unstable")
        if excluded:
            h_clauses, h_params = _host_visibility_clauses(dead_hosts, dead_vod_map)
            host_excl_sql = (" AND " + " AND ".join(h_clauses)) if h_clauses else ""
            rows = conn.execute(
                f"SELECT c.group_name, c.quality, c.media_type, h.status, COUNT(*) "
                f"FROM channel_health h CROSS JOIN channels c "
                f"WHERE c.id=h.channel_id AND c.active=1{host_excl_sql} "
                f"GROUP BY c.group_name COLLATE NOCASE, c.quality, c.media_type, h.status",
                h_params,
            ).fetchall()
            for r in rows:
                status = str(r[3] or "unknown")
                if status not in excluded:
                    continue
                n = int(r[4] or 0)
                g = str(r[0])
                gkey = by_lower.get(g.lower())
                q = str(r[1])
                mt = str(r[2] or "")
                if gkey and gkey in cats:
                    cats[gkey] = max(0, cats[gkey] - n)
                if q in quals:
                    quals[q] = max(0, quals[q] - n)
                if mt in mtypes:
                    mtypes[mt] = max(0, mtypes[mt] - n)
            quals = {k: v for k, v in quals.items() if v > 0}
            mtypes = {k: v for k, v in mtypes.items() if v > 0}
    result = {
        "categories": cats,
        "qualities": quals,
        "media_types": mtypes,
        "audio": dict(base[1].get("audio") or {}),
        "codecs": dict(base[1].get("codecs") or {}),
        "genres": dict(base[1].get("genres") or {}),
        "years": dict(base[1].get("years") or {}),
        "category_meta": dict(base[1].get("category_meta") or {}),
    }
    _FACETS_CACHE[key] = (time.time(), result)
    return result


_SCOPED_FACETS_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_SCOPED_FACETS_TTL = 120.0


def scoped_facets(
    *,
    hide_bad: bool = True,
    hide_unstable: bool = False,
    category: str = "",
    media_type: str = "",
    quality: str = "",
    audio: str = "",
    codec: str = "",
    genre: str = "",
    year: str = "",
    min_rating: float = 0.0,
    has_epg: bool = False,
    only_facet: str = "",
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return metadata facet counts scoped to currently active cross-filters."""
    cat_norm = (category or "").strip()
    if cat_norm.lower() == "todas":
        cat_norm = ""
    q_norm = (quality or "").strip().lower()
    if q_norm == "todas":
        q_norm = ""
    mt_norm = (media_type or "").strip().lower()
    if mt_norm == "all":
        mt_norm = ""
    au_norm = (audio or "").strip().lower()
    if au_norm == "all":
        au_norm = ""
    co_norm = (codec or "").strip().lower()
    gn_norm = (genre or "").strip()
    yr_norm = (year or "").strip().lower()
    try:
        mr_norm = max(0.0, float(min_rating or 0.0))
    except (TypeError, ValueError):
        mr_norm = 0.0
    epg_flag = bool(has_epg)
    facet_req = (only_facet or "").strip().lower()

    if not any((cat_norm, q_norm, mt_norm, au_norm, co_norm, gn_norm, yr_norm, mr_norm > 0, epg_flag)):
        base = facets(hide_bad=hide_bad, hide_unstable=hide_unstable, path=path)
        return {
            "media_types": dict(base.get("media_types") or {}),
            "qualities": dict(base.get("qualities") or {}),
            "audio": dict(base.get("audio") or {}),
            "codecs": dict(base.get("codecs") or {}),
            "genres": dict(base.get("genres") or {}),
            "years": dict(base.get("years") or {}),
            "ratings": {},
        }
    if not db_exists(path):
        return {"media_types": {}, "qualities": {}, "audio": {}, "codecs": {}, "genres": {}, "years": {}, "ratings": {}}

    ckey = (
        str(path or db_path()),
        bool(hide_bad),
        bool(hide_unstable),
        cat_norm.lower(),
        mt_norm,
        q_norm,
        au_norm,
        co_norm,
        gn_norm.lower(),
        yr_norm,
        round(mr_norm, 1),
        epg_flag,
        facet_req,
    )
    hit = _SCOPED_FACETS_CACHE.get(ckey)
    if hit and (time.time() - hit[0]) < _SCOPED_FACETS_TTL:
        return {k: dict(v) if isinstance(v, dict) else v for k, v in hit[1].items()}

    base = (
        {}
        if (cat_norm and facet_req in ("", "genre", "genres", "year", "years", "audio", "qual", "quality", "qualities", "codec", "codecs", "media_type", "media_types", "rating", "ratings"))
        else facets(hide_bad=hide_bad, hide_unstable=hide_unstable, path=path)
    )
    ensure_schema(path)
    dead_hosts = get_dead_hosts(path) if hide_bad else []
    dead_vod_hosts = get_dead_vod_hosts_by_scope(path) if hide_bad else {}
    host_clauses, host_params = _host_visibility_clauses(dead_hosts, dead_vod_hosts)

    if cat_norm and not facet_req and not any((q_norm, mt_norm, au_norm, co_norm, gn_norm, yr_norm, mr_norm > 0, epg_flag)):
        sp_clauses = ["c.active=1", "c.group_name = ? COLLATE NOCASE"] + list(host_clauses)
        sp_params: List[Any] = [cat_norm] + list(host_params)
        sp_need_h = bool(hide_bad or hide_unstable)
        if hide_bad:
            sp_clauses.append("COALESCE(h.status,'unknown') <> 'bad'")
        if hide_unstable:
            sp_clauses.append("COALESCE(h.status,'unknown') <> 'unstable'")
        sp_join = " LEFT JOIN channel_health h ON h.channel_id=c.id" if sp_need_h else ""
        media_types_out: Dict[str, int] = {}
        qualities_out: Dict[str, int] = {}
        audio_out: Dict[str, int] = {}
        codecs_out: Dict[str, int] = {}
        genres_out: Dict[str, int] = {}
        years_out: Dict[str, int] = {}
        with _connect(path) as conn:
            sp_rows = conn.execute(
                f"SELECT c.media_type, c.quality, c.audio, c.codec, c.genre, c.year, COUNT(*) AS n "
                f"FROM channels c{sp_join} WHERE {' AND '.join(sp_clauses)} "
                f"GROUP BY c.media_type, c.quality, c.audio, c.codec, c.genre, c.year",
                sp_params,
            ).fetchall()
        for r in sp_rows:
            cnt = int(r[6] or 0)
            if cnt <= 0:
                continue
            mt_v, q_v, au_v, co_v, gn_v, yr_v = r[0], r[1], r[2], r[3], r[4], r[5]
            if mt_v:
                media_types_out[str(mt_v)] = media_types_out.get(str(mt_v), 0) + cnt
            if q_v:
                qualities_out[str(q_v)] = qualities_out.get(str(q_v), 0) + cnt
            if au_v:
                audio_out[str(au_v)] = audio_out.get(str(au_v), 0) + cnt
            if co_v:
                codecs_out[str(co_v)] = codecs_out.get(str(co_v), 0) + cnt
            if gn_v:
                genres_out[str(gn_v)] = genres_out.get(str(gn_v), 0) + cnt
            if yr_v and int(yr_v) >= 1980:
                yk = str(int(yr_v))
                years_out[yk] = years_out.get(yk, 0) + cnt
        years_sorted = dict(sorted(years_out.items(), key=lambda kv: -int(kv[0]))[:80])
        genres_sorted = dict(sorted(genres_out.items(), key=lambda kv: -kv[1])[:250])
        ratings_out: Dict[str, int] = {}
        if media_types_out.get("series", 0) > 0 or re.search(r"s[eé]rie|series|novela|dorama|turca|crunch|anime", cat_norm, re.I):
            genres_sorted, years_sorted, ratings_out = _merge_series_rich_facets(
                cat_norm,
                genres_sorted,
                years_sorted,
                hide_bad=hide_bad,
                path=path,
            )
        out = {
            "media_types": media_types_out,
            "qualities": qualities_out,
            "audio": audio_out,
            "codecs": codecs_out,
            "genres": genres_sorted,
            "years": years_sorted,
            "ratings": ratings_out,
        }
        if len(_SCOPED_FACETS_CACHE) > 256:
            _SCOPED_FACETS_CACHE.clear()
        _SCOPED_FACETS_CACHE[ckey] = (time.time(), out)
        return {k: dict(v) for k, v in out.items()}

    def _run_grouped(
        select_col: str,
        extra_nonempty: str,
        *,
        skip_quality: bool = False,
        skip_audio: bool = False,
        skip_codec: bool = False,
        skip_genre: bool = False,
        skip_year: bool = False,
        order_desc_key: bool = False,
        lim: int = 40,
    ) -> Dict[str, int]:
        clauses = ["c.active=1", extra_nonempty] + list(host_clauses)
        params: List[Any] = list(host_params)
        if cat_norm:
            clauses.append("c.group_name = ? COLLATE NOCASE")
            params.append(cat_norm)
        need_h = False
        qf, qp = ("", []) if skip_quality else _quality_clause(q_norm)
        if qf:
            clauses.append(qf)
            params.extend(qp)
            if "h." in qf or "COALESCE" in qf:
                need_h = True
        if hide_bad:
            clauses.append("COALESCE(h.status,'unknown') <> 'bad'")
            need_h = True
        if hide_unstable:
            clauses.append("COALESCE(h.status,'unknown') <> 'unstable'")
            need_h = True
        mc, mp = _build_meta_clauses(
            media_type=mt_norm,
            audio="" if skip_audio else au_norm,
            codec="" if skip_codec else co_norm,
            genre="" if skip_genre else gn_norm,
            year="" if skip_year else yr_norm,
            has_epg=epg_flag,
        )
        clauses.extend(mc)
        params.extend(mp)
        join_sql = " LEFT JOIN channel_health h ON h.channel_id=c.id" if need_h else ""
        ord_sql = f"{select_col} DESC" if order_desc_key else "n DESC"
        with _connect(path) as conn:
            rows = conn.execute(
                f"SELECT {select_col}, COUNT(*) AS n FROM channels c{join_sql} "
                f"WHERE {' AND '.join(clauses)} GROUP BY {select_col} "
                f"ORDER BY {ord_sql} LIMIT ?",
                params + [lim],
            ).fetchall()
        return {str(r[0]): int(r[1]) for r in rows if r[0] not in (None, "")}

    has_other_filters = any((cat_norm, q_norm, mt_norm, au_norm, co_norm, epg_flag))
    media_types_out = (
        _run_grouped("c.media_type", "c.media_type<>''", lim=10)
        if cat_norm and facet_req in ("", "media_type", "media_types")
        else dict(base.get("media_types") or {})
    )
    qualities_out = (
        _run_grouped("c.quality", "c.quality<>''", skip_quality=True, lim=15)
        if cat_norm and facet_req in ("", "qual", "quality", "qualities")
        else dict(base.get("qualities") or {})
    )
    audio_out = (
        _run_grouped("c.audio", "c.audio<>''", skip_audio=True, lim=10)
        if cat_norm and facet_req in ("", "audio")
        else dict(base.get("audio") or {})
    )
    codecs_out = (
        _run_grouped("c.codec", "c.codec<>''", skip_codec=True, lim=10)
        if cat_norm and facet_req in ("", "codec", "codecs")
        else dict(base.get("codecs") or {})
    )
    genres_out = dict(base.get("genres") or {})
    years_out = dict(base.get("years") or {})
    if facet_req in ("", "genre", "genres"):
        if has_other_filters or yr_norm:
            genres_out = _run_grouped("c.genre", "c.genre<>''", skip_genre=True, lim=250)
    if facet_req in ("", "year", "years"):
        if has_other_filters or gn_norm:
            years_out = _run_grouped("c.year", "c.year>=1980", skip_year=True, order_desc_key=True, lim=80)

    ratings_out = {}
    if cat_norm and (
        media_types_out.get("series", 0) > 0
        or re.search(r"s[eé]rie|series|novela|dorama|turca|crunch|anime", cat_norm, re.I)
    ):
        genres_out, years_out, ratings_out = _merge_series_rich_facets(
            cat_norm,
            genres_out,
            years_out,
            quality=q_norm,
            audio=au_norm,
            codec=co_norm,
            genre="" if facet_req in ("genre", "genres") else gn_norm,
            year="" if facet_req in ("year", "years") else yr_norm,
            min_rating=0.0 if facet_req in ("rating", "ratings") else mr_norm,
            hide_bad=hide_bad,
            path=path,
        )

    out = {
        "media_types": media_types_out,
        "qualities": qualities_out,
        "audio": audio_out,
        "codecs": codecs_out,
        "genres": genres_out,
        "years": years_out,
        "ratings": ratings_out,
    }
    if len(_SCOPED_FACETS_CACHE) > 256:
        _SCOPED_FACETS_CACHE.clear()
    _SCOPED_FACETS_CACHE[ckey] = (time.time(), out)
    return {k: dict(v) for k, v in out.items()}


def filtered_category_counts(
    *,
    hide_bad: bool = True,
    hide_unstable: bool = False,
    quality: str = "",
    media_type: str = "",
    audio: str = "",
    codec: str = "",
    genre: str = "",
    year: str = "",
    has_epg: bool = False,
    path: Optional[Path] = None,
) -> Dict[str, int]:
    """Return per-category counts honoring quality and structured metadata filters."""
    q_norm = (quality or "").strip().lower()
    if q_norm == "todas":
        q_norm = ""
    mt_norm = (media_type or "").strip().lower()
    if mt_norm == "all":
        mt_norm = ""
    au_norm = (audio or "").strip().lower()
    if au_norm == "all":
        au_norm = ""
    co_norm = (codec or "").strip().lower()
    gn_norm = (genre or "").strip()
    yr_norm = (year or "").strip().lower()
    epg_flag = bool(has_epg)

    base_facets = facets(hide_bad=hide_bad, hide_unstable=hide_unstable, path=path)
    base_cats = dict(base_facets.get("categories") or {})
    if not any((q_norm, mt_norm, au_norm, co_norm, gn_norm, yr_norm, epg_flag)):
        return base_cats
    if not db_exists(path) or not base_cats:
        return {}

    fkey = (
        str(path or db_path()),
        bool(hide_bad),
        bool(hide_unstable),
        q_norm,
        mt_norm,
        au_norm,
        co_norm,
        gn_norm.lower(),
        yr_norm,
        epg_flag,
    )
    cached = _FILTERED_CATS_CACHE.get(fkey)
    if cached and (time.time() - cached[0]) < _FILTERED_CATS_TTL:
        return dict(cached[1])

    ensure_schema(path)
    by_lower = {str(k).lower(): str(k) for k in base_cats}
    dead_hosts = get_dead_hosts(path) if hide_bad else []
    dead_vod_hosts = get_dead_vod_hosts_by_scope(path) if hide_bad else {}
    host_clauses, host_params = _host_visibility_clauses(dead_hosts, dead_vod_hosts)

    # Fast subtraction paths for negative predicates (`codec <> 'hevc'` or
    # `audio <> 'leg'`) avoid scanning all 970k+ active rows when possible.
    neg_sub_clause = ""
    if co_norm in ("no_hevc", "nohevc", "h264") and not any((q_norm, mt_norm, au_norm, gn_norm, yr_norm, epg_flag)):
        neg_sub_clause = "c.codec = 'hevc'"
    elif au_norm in ("dub", "dublado", "pt") and not any((q_norm, mt_norm, co_norm, gn_norm, yr_norm, epg_flag)):
        neg_sub_clause = "c.audio = 'leg'"

    with _connect(path) as conn:
        if neg_sub_clause:
            counts = dict(base_cats)
            clauses = ["c.active=1", neg_sub_clause] + list(host_clauses)
            params: List[Any] = list(host_params)
            if hide_bad:
                clauses.append("COALESCE(h.status,'unknown') <> 'bad'")
            if hide_unstable:
                clauses.append("COALESCE(h.status,'unknown') <> 'unstable'")
            join_h = " LEFT JOIN channel_health h ON h.channel_id=c.id" if (hide_bad or hide_unstable) else ""
            rows = conn.execute(
                f"SELECT c.group_name, COUNT(*) FROM channels c{join_h} "
                f"WHERE {' AND '.join(clauses)} GROUP BY c.group_name COLLATE NOCASE",
                params,
            ).fetchall()
            for r in rows:
                gkey = by_lower.get(str(r[0] or "").lower())
                if gkey and gkey in counts:
                    counts[gkey] = max(0, counts[gkey] - int(r[1] or 0))
            _FILTERED_CATS_CACHE[fkey] = (time.time(), counts)
            return dict(counts)

        clauses = ["c.active=1"] + list(host_clauses)
        params = list(host_params)
        need_health_join = bool(hide_bad or hide_unstable)
        qf, qparams = _quality_clause(q_norm)
        if qf:
            clauses.append(qf)
            params.extend(qparams)
            if "h." in qf or "COALESCE" in qf:
                need_health_join = True
        if hide_bad:
            clauses.append("COALESCE(h.status,'unknown') <> 'bad'")
        if hide_unstable:
            clauses.append("COALESCE(h.status,'unknown') <> 'unstable'")
        mclauses, mparams = _build_meta_clauses(
            media_type=mt_norm,
            audio=au_norm,
            codec=co_norm,
            genre=gn_norm,
            year=yr_norm,
            has_epg=epg_flag,
        )
        clauses.extend(mclauses)
        params.extend(mparams)
        join_sql = " LEFT JOIN channel_health h ON h.channel_id=c.id" if need_health_join else ""
        rows = conn.execute(
            f"SELECT MAX(c.group_name), COUNT(*) FROM channels c{join_sql} "
            f"WHERE {' AND '.join(clauses)} GROUP BY c.group_name COLLATE NOCASE",
            params,
        ).fetchall()
        counts = {}
        for r in rows:
            raw_name = str(r[0] or "")
            gkey = by_lower.get(raw_name.lower()) or raw_name
            if gkey:
                counts[gkey] = int(r[1] or 0)
    _FILTERED_CATS_CACHE[fkey] = (time.time(), counts)
    return dict(counts)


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
        "mediaType": row["media_type"] if "media_type" in row.keys() and row["media_type"] else (row["kind"] or "live"),
        "audio": row["audio"] if "audio" in row.keys() else "",
        "codec": row["codec"] if "codec" in row.keys() else "",
        "year": int(row["year"] or 0) if "year" in row.keys() else 0,
        "genre": row["genre"] if "genre" in row.keys() else "",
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


def _fallback_entry_from_row(r: sqlite3.Row) -> Dict[str, Any]:
    ch = _row_to_channel(r)
    return {
        "id": ch["id"],
        "url": ch["url"],
        "name": ch["name"],
        "group": ch["group"],
        "quality": ch["quality"],
        "health": ch["health"],
        "logo": ch["logo"],
        "streamPath": ch["streamPath"],
    }


def fallbacks_for_channels(
    rows: Sequence[sqlite3.Row], path: Optional[Path] = None, per_group: int = 5
) -> Dict[str, List[Dict[str, Any]]]:
    """Alternative URLs for the same channel across group_key AND exact normalized title."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    keys = sorted({str(r["group_key"] or "") for r in rows if r["group_key"]})
    current_ids = {str(r["id"]) for r in rows}
    seen_urls_per_key: Dict[str, set] = {}
    if not rows or not db_exists(path):
        return out

    health_rank_sql = (
        "CASE COALESCE(h.status,'unknown') "
        "WHEN 'ok' THEN 0 WHEN 'unknown' THEN 1 WHEN 'unstable' THEN 2 ELSE 3 END"
    )
    dead_hosts = get_dead_hosts(path)
    dead_vod_hosts = get_dead_vod_hosts_by_scope(path)
    h_clauses, h_params = _host_visibility_clauses(dead_hosts, dead_vod_hosts)
    host_filter_sql = (" AND " + " AND ".join(h_clauses)) if h_clauses else ""
    ensure_schema(path)
    if keys:
        for start in range(0, len(keys), 400):
            chunk = keys[start : start + 400]
            with _connect(path) as conn:
                found = conn.execute(
                    f"""
                    SELECT c.*, COALESCE(h.status,'unknown') AS health,
                           h.avg_kbps AS h_avg_kbps, h.stalls AS h_stalls,
                           h.ttfb_ms AS h_ttfb_ms, h.height AS h_height
                    FROM channels c INDEXED BY idx_channels_group_key
                    LEFT JOIN channel_health h ON h.channel_id=c.id
                    WHERE c.active=1{host_filter_sql}
                      AND c.group_key IN ({','.join('?' for _ in chunk)})
                    ORDER BY c.group_key, {health_rank_sql}, c.priority ASC, c.name COLLATE NOCASE ASC
                    LIMIT ?
                    """,
                    h_params + chunk + [max(50, len(chunk) * per_group * 4)],
                ).fetchall()
            for r in found:
                if str(r["id"]) in current_ids or str(r["health"] or "") == "bad":
                    continue
                key = str(r["group_key"])
                bucket = out.setdefault(key, [])
                urls_set = seen_urls_per_key.setdefault(key, set())
                u = str(r["url"] or "")
                if len(bucket) >= per_group or not u or u in urls_set:
                    continue
                urls_set.add(u)
                bucket.append(_fallback_entry_from_row(r))

    # Also match exact normalized title + kind across lists whose category names differ
    # (e.g. "SÉRIES / DISNEY +" vs "SÉRIES | DISNEY PLUS").
    norm_pairs: Dict[Tuple[str, str], List[str]] = {}
    row_host_by_gk: Dict[str, str] = {}
    row_id_by_gk: Dict[str, str] = {}
    row_url_by_gk: Dict[str, str] = {}
    for r in rows:
        gk = str(r["group_key"] or "")
        if not gk:
            continue
        row_host_by_gk[gk] = str(r["host"] or "")
        row_id_by_gk[gk] = str(r["id"] or "")
        row_url_by_gk[gk] = str(r["url"] or "")
        nn = str(r["name_norm"] or "")
        kd = str(r["kind"] or "live")
        if nn:
            norm_pairs.setdefault((nn, kd), [])
            if gk not in norm_pairs[(nn, kd)]:
                norm_pairs[(nn, kd)].append(gk)

    unique_norms = sorted({nn for (nn, _kd) in norm_pairs.keys() if nn})
    if unique_norms:
        for start in range(0, len(unique_norms), 200):
            chunk_n = unique_norms[start : start + 200]
            with _connect(path) as conn:
                found_n = conn.execute(
                    f"""
                    SELECT c.*, COALESCE(h.status,'unknown') AS health,
                           h.avg_kbps AS h_avg_kbps, h.stalls AS h_stalls,
                           h.ttfb_ms AS h_ttfb_ms, h.height AS h_height
                    FROM channels c INDEXED BY idx_channels_active_name_norm
                    LEFT JOIN channel_health h ON h.channel_id=c.id
                    WHERE c.active=1{host_filter_sql}
                      AND c.name_norm IN ({','.join('?' for _ in chunk_n)})
                    ORDER BY {health_rank_sql}, c.priority ASC, c.id ASC
                    LIMIT ?
                    """,
                    h_params + chunk_n + [max(80, len(chunk_n) * per_group * 5)],
                ).fetchall()
            # Group candidate mirrors by (name_norm, kind), preferring distinct hosts.
            by_nk: Dict[Tuple[str, str], List[sqlite3.Row]] = {}
            for r in found_n:
                if str(r["health"] or "") == "bad":
                    continue
                by_nk.setdefault((str(r["name_norm"] or ""), str(r["kind"] or "live")), []).append(r)
            for nk, target_gks in norm_pairs.items():
                cands = by_nk.get(nk) or []
                if not cands:
                    continue
                for gk in target_gks:
                    prim_host = row_host_by_gk.get(gk, "")
                    prim_id = row_id_by_gk.get(gk, "")
                    prim_url = row_url_by_gk.get(gk, "")
                    ordered = sorted(
                        cands,
                        key=lambda cr: (0 if str(cr["host"] or "") != prim_host else 1, int(cr["priority"] or 0)),
                    )
                    bucket = out.setdefault(gk, [])
                    urls_set = seen_urls_per_key.setdefault(gk, set())
                    for cr in ordered:
                        if len(bucket) >= per_group:
                            break
                        u = str(cr["url"] or "")
                        if not u or u in urls_set or u == prim_url or str(cr["id"] or "") == prim_id:
                            continue
                        urls_set.add(u)
                        bucket.append(_fallback_entry_from_row(cr))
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
    return attach_rich_meta_to_channels(channels, path=path)


_SEARCH_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_SEARCH_EP_NUM_RE = re.compile(
    r"(?:S(\d{1,2})\s*E(\d{1,3})|(\d{1,2})\s*x\s*(\d{1,3})|(?:ep\.?|epis[oó]dio)\s*(\d{1,3}))",
    re.I,
)
_QUERY_EP_HINT_RE = re.compile(
    r"\b(?:[st]\d{1,2}\s*e\d{1,3}|s\d{1,2}|e\d{1,3}|\d{1,2}x\d{1,3}|ep\.?\s*\d+|temporada)\b",
    re.I,
)


def _episode_sort_tuple(name: str) -> Tuple[int, int]:
    m = _SEARCH_EP_NUM_RE.search(name or "")
    if not m:
        return (9999, 9999)
    if m.group(1) and m.group(2):
        return (int(m.group(1)), int(m.group(2)))
    if m.group(3) and m.group(4):
        return (int(m.group(3)), int(m.group(4)))
    if m.group(5):
        return (1, int(m.group(5)))
    return (9999, 9999)


def _prefix_upper_bound(prefix: str) -> Optional[str]:
    if not prefix:
        return None
    last = ord(prefix[-1])
    if last >= 0x10FFFF:
        return None
    return prefix[:-1] + chr(last + 1)


def _fuzzy_row_score(tokens: Sequence[str], row: sqlite3.Row) -> Optional[float]:
    """Score a catalog row against query tokens allowing minor spelling differences."""
    nn = str(row["name_norm"] or "")
    gn = norm_text(str(row["group_name"] or ""))
    ge = norm_text(str(row["genre"] or "")) if "genre" in row.keys() else ""
    rg = norm_text(str(row["raw_group"] or ""))
    blob = f"{nn} {gn} {ge} {rg}"
    cwords = [w for w in _SEARCH_NON_ALNUM_RE.sub(" ", blob).split() if w]
    if not cwords:
        return None
    total = 0.0
    for tok in tokens:
        if tok in blob:
            total += 1.0
            continue
        if len(tok) <= 2:
            return None
        best = 0.0
        max_len_diff = max(3, len(tok) // 2)
        for cw in cwords:
            if abs(len(cw) - len(tok)) > max_len_diff:
                continue
            r = difflib.SequenceMatcher(None, tok, cw).ratio()
            if r > best:
                best = r
                if best >= 0.95:
                    break
        if best < 0.72:
            return None
        total += best
    avg = total / len(tokens)
    return avg if avg >= 0.80 else None


def _search_channels(
    *,
    category: str,
    quality: str,
    query: str,
    hide_bad: bool,
    hide_unstable: bool,
    allowed_health: Optional[set],
    simple_clauses: List[str],
    simple_params: List[Any],
    full_where: str,
    full_params: List[Any],
    limit: int,
    offset: int,
    path: Optional[Path],
    skip_total: bool,
    group_series: bool = False,
) -> Dict[str, Any]:
    """Fast, tokenized, relevance-ranked IPTV search over live + VOD catalog."""
    q_norm = norm_text(query)
    tokens = [t for t in q_norm.split() if t]
    if not tokens:
        low = (query or "").strip().lower()
        tokens = [low] if low else []
    if not tokens:
        return {"channels": [], "total": 0, "offset": offset, "has_more": False}

    # Preserve non-health category/quality filters from simple_clauses cleanly
    # and enforce health status + 'estaveis' uniformly in Python over the
    # small candidate pool (never scanning health across 900k+ rows).
    q_norm_quality = (quality or "").strip().lower()
    base_where = " AND ".join(simple_clauses)
    has_ep_hint = bool(_QUERY_EP_HINT_RE.search(q_norm))
    group_shows = bool(group_series and not has_ep_hint)
    pool_limit = max(offset + limit * 15, 1200) if group_shows else max(offset + limit + 250, 450)
    raw_by_id: Dict[str, sqlite3.Row] = {}
    truncated = False

    def _collect(rows_seq: Sequence[sqlite3.Row]) -> None:
        for r in rows_seq:
            rid = str(r["id"])
            if rid not in raw_by_id:
                raw_by_id[rid] = r

    def _row_matches_tokens(r: sqlite3.Row) -> bool:
        nn = str(r["name_norm"] or "")
        gn = norm_text(str(r["group_name"] or ""))
        ge = norm_text(str(r["genre"] or "")) if "genre" in r.keys() else ""
        rg = norm_text(str(r["raw_group"] or ""))
        ql = str(r["quality"] or "").lower()
        for t in tokens:
            if t not in nn and t not in gn and t not in ge and t not in rg and t not in ql:
                return False
        return True

    def _hydrate_ids(conn: sqlite3.Connection, ids: List[str]) -> List[sqlite3.Row]:
        out: List[sqlite3.Row] = []
        for idx in range(0, len(ids), 400):
            chunk = ids[idx : idx + 400]
            out.extend(
                conn.execute(
                    f"{_SELECT_CHANNEL} WHERE c.id IN ({','.join('?' for _ in chunk)})",
                    chunk,
                ).fetchall()
            )
        return out

    with _connect(path) as conn:
        # Pass 1: Live & radio channels (~4k rows). Scanning them takes ~2ms
        # and guarantees live TV channels aren't crowded out by 900k+ VOD rows.
        live_name_conds = " AND ".join("c.name_norm LIKE ? ESCAPE '\\'" for _ in tokens)
        live_likes = ["%" + _like_escape(t) + "%" for t in tokens]
        live_rows = conn.execute(
            f"""
            {_SELECT_CHANNEL}
            WHERE {base_where}
              AND c.kind IN ('live', 'radio')
              AND ({live_name_conds} OR LOWER(c.group_name) LIKE ? ESCAPE '\\' OR LOWER(c.genre) LIKE ? ESCAPE '\\' OR LOWER(c.quality) LIKE ? ESCAPE '\\')
            LIMIT ?
            """,
            simple_params
            + live_likes
            + [
                "%" + _like_escape(q_norm) + "%",
                "%" + _like_escape(q_norm) + "%",
                "%" + _like_escape(q_norm) + "%",
                pool_limit,
            ],
        ).fetchall()
        _collect([r for r in live_rows if _row_matches_tokens(r)])

        # Pass 2: B-tree prefix lookup on name_norm via idx_channels_name_norm.
        first_tok = tokens[0]
        hi_bound = _prefix_upper_bound(first_tok)
        if hi_bound:
            extra_conds = "".join(" AND c.name_norm LIKE ? ESCAPE '\\'" for _ in tokens[1:])
            extra_params = ["%" + _like_escape(t) + "%" for t in tokens[1:]]
            prefix_ids = [
                str(r["id"])
                for r in conn.execute(
                    f"""
                    SELECT c.id FROM channels c
                    WHERE {base_where}
                      AND c.name_norm >= ? AND c.name_norm < ?{extra_conds}
                    LIMIT ?
                    """,
                    simple_params + [first_tok, hi_bound] + extra_params + [pool_limit],
                ).fetchall()
            ]
            new_prefix = [cid for cid in prefix_ids if cid not in raw_by_id]
            if new_prefix:
                _collect(_hydrate_ids(conn, new_prefix))
            if len(prefix_ids) >= pool_limit:
                truncated = True

        # Pass 3: Bounded substring scan on name_norm if pool still has room.
        if len(raw_by_id) < pool_limit:
            name_conds = " AND ".join("c.name_norm LIKE ? ESCAPE '\\'" for _ in tokens)
            name_likes = ["%" + _like_escape(t) + "%" for t in tokens]
            sub_ids = [
                str(r["id"])
                for r in conn.execute(
                    f"""
                    SELECT c.id FROM channels c
                    WHERE {base_where} AND {name_conds}
                    LIMIT ?
                    """,
                    simple_params + name_likes + [pool_limit],
                ).fetchall()
            ]
            if len(sub_ids) >= pool_limit:
                truncated = True
            new_sub = [cid for cid in sub_ids if cid not in raw_by_id]
            if new_sub:
                _collect(_hydrate_ids(conn, new_sub))

        # Pass 4: Category/quality match fallback using cached facets index
        # when user searches a category/genre/quality (e.g. "acao", "terror", "globoplay").
        if len(raw_by_id) < pool_limit:
            known_cats = list((facets(hide_bad=hide_bad, hide_unstable=hide_unstable, path=path).get("categories") or {}).keys())
            matched_cats = [
                g for g in known_cats
                if all(t in norm_text(g) for t in tokens)
            ]
            rem = pool_limit - len(raw_by_id)
            if matched_cats:
                cat_chunk = matched_cats[:40]
                cat_rows = conn.execute(
                    f"""
                    SELECT c.id FROM channels c
                    WHERE {base_where}
                      AND c.group_name IN ({','.join('?' for _ in cat_chunk)})
                    LIMIT ?
                    """,
                    simple_params + cat_chunk + [rem],
                ).fetchall()
                if len(cat_rows) >= rem:
                    truncated = True
                new_cat = [str(r["id"]) for r in cat_rows if str(r["id"]) not in raw_by_id]
                if new_cat:
                    _collect(_hydrate_ids(conn, new_cat))
            elif len(tokens) >= 2:
                # Combined category + title tokens (e.g. "filmes aranha" or "globo sp")
                any_cats = [g for g in known_cats if any(t in norm_text(g) for t in tokens)]
                if any_cats:
                    cat_chunk = any_cats[:30]
                    sub_tok_rows = conn.execute(
                        f"""
                        SELECT c.* FROM channels c
                        WHERE {base_where}
                          AND c.group_name IN ({','.join('?' for _ in cat_chunk)})
                        LIMIT ?
                        """,
                        simple_params + cat_chunk + [rem * 3],
                    ).fetchall()
                    matched_combo = [str(r["id"]) for r in sub_tok_rows if _row_matches_tokens(r) and str(r["id"]) not in raw_by_id][:rem]
                    if matched_combo:
                        _collect(_hydrate_ids(conn, matched_combo))

        # Pass 5: Typo-tolerant fuzzy fallback only when strict passes found 0 matches
        # (e.g. "my hero academy" -> "My Hero Academia", "dunfeon" -> "Dungeon Meshi").
        fuzzy_scores: Dict[str, float] = {}
        if not raw_by_id and offset == 0 and tokens:
            fuzz_ids: List[str] = []
            seen_fuzz: set = set()

            def _gather_fuzzy(cand_rows: Sequence[sqlite3.Row]) -> None:
                for cr in cand_rows:
                    cid_s = str(cr["id"] or "")
                    if not cid_s or cid_s in seen_fuzz:
                        continue
                    seen_fuzz.add(cid_s)
                    sc = _fuzzy_row_score(tokens, cr)
                    if sc is not None:
                        fuzzy_scores[cid_s] = sc
                        fuzz_ids.append(cid_s)

            # 5a: Multi-word drop-one-token subsets using fast B-tree prefix + LIKE.
            if len(tokens) >= 2:
                subsets = [
                    [tokens[k] for k in range(len(tokens)) if k != drop_idx]
                    for drop_idx in range(len(tokens) - 1, -1, -1)
                ]
                for sub in subsets:
                    if len(fuzz_ids) >= pool_limit:
                        break
                    s0 = sub[0]
                    sub_likes = ["%" + _like_escape(t) + "%" for t in sub[1:]]
                    sub_conds = "".join(" AND c.name_norm LIKE ? ESCAPE '\\'" for _ in sub[1:])
                    for pref in (s0, f"- {s0}", f"+ {s0}"):
                        hi = _prefix_upper_bound(pref)
                        if not hi:
                            continue
                        rows = conn.execute(
                            f"""
                            SELECT c.id, c.name_norm, c.group_name, c.genre, c.raw_group
                            FROM channels c INDEXED BY idx_channels_active_name_norm
                            WHERE {base_where}
                              AND c.name_norm >= ? AND c.name_norm < ?{sub_conds}
                            LIMIT 250
                            """,
                            simple_params + [pref, hi] + sub_likes,
                        ).fetchall()
                        _gather_fuzzy(rows)
                if len(fuzz_ids) < 20:
                    for sub in subsets:
                        if len(fuzz_ids) >= 80:
                            break
                        longest_sub = max(sub, key=len)
                        if len(longest_sub) >= 3:
                            sub_all_conds = " AND ".join("c.name_norm LIKE ? ESCAPE '\\'" for _ in sub)
                            sub_all_likes = ["%" + _like_escape(t) + "%" for t in sub]
                            rows = conn.execute(
                                f"""
                                SELECT c.id, c.name_norm, c.group_name, c.genre, c.raw_group
                                FROM channels c
                                WHERE {base_where} AND {sub_all_conds}
                                LIMIT 300
                                """,
                                simple_params + sub_all_likes,
                            ).fetchall()
                            _gather_fuzzy(rows)

            # 5b: Stem + 3-char B-tree prefix scan when 5a didn't find enough (e.g. single-word typos).
            if not fuzz_ids:
                for tok in sorted(tokens, key=len, reverse=True):
                    if len(tok) < 3 or len(fuzz_ids) >= pool_limit:
                        continue
                    p3 = tok[:3]
                    for pref in (p3, f"- {p3}", f"+ {p3}"):
                        hi = _prefix_upper_bound(pref)
                        if not hi:
                            continue
                        rows = conn.execute(
                            f"""
                            SELECT c.id, c.name_norm, c.group_name, c.genre, c.raw_group
                            FROM channels c INDEXED BY idx_channels_active_name_norm
                            WHERE {base_where}
                              AND c.name_norm >= ? AND c.name_norm < ?
                            LIMIT 250
                            """,
                            simple_params + [pref, hi],
                        ).fetchall()
                        _gather_fuzzy(rows)

            if fuzz_ids:
                _collect(_hydrate_ids(conn, fuzz_ids[:pool_limit]))
                truncated = False

        exact_total = None
        if not skip_total:
            if not truncated:
                exact_total = None  # Computed cleanly after visibility + dedup below.
            else:
                total_row = conn.execute(
                    f"""
                    SELECT COUNT(*) FROM channels c
                    LEFT JOIN channel_health h ON h.channel_id=c.id
                    WHERE {full_where}
                    """,
                    full_params,
                ).fetchone()
                exact_total = int(total_row[0]) if total_row else 0

    def _health_ok(health: str) -> bool:
        if hide_bad and health == "bad":
            return False
        if hide_unstable and health == "unstable":
            return False
        if allowed_health and health not in allowed_health:
            return False
        if q_norm_quality == "estaveis" and health not in ("ok", "unknown"):
            return False
        return True

    filtered_rows: List[sqlite3.Row] = []
    for r in raw_by_id.values():
        h = str(r["health"] or "unknown")
        if _health_ok(h):
            filtered_rows.append(r)

    health_rank_map = {"ok": 0, "unknown": 1, "unstable": 2, "bad": 3}
    qual_rank_map = {"4K": 0, "1080p": 1, "720p": 2, "480p": 3, "SD": 4, "Auto": 5}
    has_ep_hint = bool(_QUERY_EP_HINT_RE.search(q_norm))

    def _base_score(r: sqlite3.Row) -> Tuple[Any, ...]:
        name = str(r["name"] or "")
        name_n = str(r["name_norm"] or norm_text(name))
        kind = str(r["kind"] or "live").lower()
        prio = int(r["priority"] or 0)
        hr = health_rank_map.get(str(r["health"] or "unknown"), 1)
        qr = qual_rank_map.get(str(r["quality"] or "Auto"), 5)
        all_in_name = all(t in name_n for t in tokens)

        name_n_nopfx = _strip_mirror_prefix(name_n)
        show_k = series_show_key(name)
        is_ep = bool(show_k and norm_text(show_k) != name_n)
        mtype = str(r["media_type"] or kind) if "media_type" in r.keys() else kind

        if name_n == q_norm or name_n_nopfx == q_norm:
            match_tier = 0
        elif name_n.startswith(q_norm + " ") or name_n.startswith(q_norm) or name_n_nopfx.startswith(q_norm + " ") or name_n_nopfx.startswith(q_norm):
            match_tier = 1
        elif all_in_name and (" " + q_norm + " " in " " + name_n + " "):
            match_tier = 2
        elif all_in_name:
            match_tier = 3
        else:
            match_tier = 4

        core_key = _mirror_core_key(name, is_episode=is_ep, is_live=(mtype == "live"))
        core_no_year = " ".join(_VOD_YEAR_RE.sub(" ", core_key).split())
        q_clean = _SEARCH_NON_ALNUM_RE.sub(" ", q_norm).strip()
        exact_core_rank = 0 if (core_key == q_clean or core_no_year == q_clean) else 1

        kind_tier = (
            0 if mtype == "live"
            else (1 if mtype == "movie" else (2 if (mtype == "series" and not is_ep) else (3 if mtype == "series" else 4)))
        )
        ep_tuple = _episode_sort_tuple(name) if is_ep else (0, 0)
        yr = -(int(r["year"] or 0)) if "year" in r.keys() else 0
        return (match_tier, exact_core_rank, -round(fuzzy_scores.get(str(r["id"] or ""), 0.0), 3), kind_tier, hr, prio, qr, yr, ep_tuple, name.lower())

    # Sort preliminarily before deduplication so best quality/health survives.
    filtered_rows.sort(key=_base_score)

    from core import xtream_series

    # Collapse punctuation/mirror clones within same category and either collapse
    # matching series/animes into Show cards (when group_series=True without episode
    # hint) or keep series diversity so 50 episodes don't crowd out other shows.
    deduped: List[Tuple[int, sqlite3.Row]] = []
    seen_cards: set = set()
    show_counts: Dict[str, int] = {}
    show_groups: Dict[str, Dict[str, Any]] = {}
    for r in filtered_rows:
        name = str(r["name"] or "")
        name_n = str(r["name_norm"] or norm_text(name))
        clean_key = _SEARCH_NON_ALNUM_RE.sub(" ", name_n).strip()
        grp_clean = _SEARCH_NON_ALNUM_RE.sub(" ", norm_text(str(r["group_name"] or ""))).strip()
        show_k = series_show_key(name)
        show_n = _SEARCH_NON_ALNUM_RE.sub(" ", norm_text(show_k)).strip()
        mtype = str(r["media_type"] or r["kind"] or "").lower()
        is_ep = bool(show_n and _EPISODE_ANY_RE.search(name))

        if group_shows and show_n and ((is_ep and mtype != "live") or mtype == "series"):
            s_key = f"show:{show_n}|{grp_clean}"
            is_stub = xtream_series.is_xtream_series_stub(name, str(r["url"] or ""))
            meta_s = show_groups.get(s_key)
            if meta_s is None:
                meta_s = {
                    "row": r,
                    "rep_id": str(r["id"]),
                    "show_title": show_k or name,
                    "ep_keys": set() if is_stub else {clean_key},
                    "has_non_stub": (not is_stub),
                    "logo": str(r["logo"] or ""),
                }
                show_groups[s_key] = meta_s
                deduped.append((0, r))
            else:
                if not is_stub:
                    meta_s["ep_keys"].add(clean_key)
                    meta_s["has_non_stub"] = True
                if not meta_s["logo"] and r["logo"]:
                    meta_s["logo"] = str(r["logo"])
            continue

        card_key = f"{clean_key}|{grp_clean}"
        if card_key in seen_cards:
            continue
        seen_cards.add(card_key)

        burst_tier = 0
        if is_ep and not has_ep_hint:
            seen_ep_cnt = show_counts.get(show_n, 0) + 1
            show_counts[show_n] = seen_ep_cnt
            if seen_ep_cnt > 2:
                burst_tier = 1
        deduped.append((burst_tier, r))

    deduped.sort(key=lambda pair: (pair[0],) + _base_score(pair[1]))
    ordered_rows = [pair[1] for pair in deduped]
    page_rows = ordered_rows[offset : offset + limit]
    channels = _channels_with_fallbacks(page_rows, path=path)
    if group_shows and show_groups:
        by_rep_id = {m["rep_id"]: m for m in show_groups.values()}
        show_stubs: List[Dict[str, Any]] = []
        show_targets: List[Dict[str, Any]] = []
        for ch in channels:
            m = by_rep_id.get(str(ch.get("id") or ""))
            if not m:
                continue
            ep_cnt = len(m["ep_keys"]) if m["has_non_stub"] else 1
            show_title = m["show_title"]
            ch["isShow"] = True
            ch["showKey"] = show_title
            ch["name"] = show_title
            ch["mediaType"] = "series"
            ch["count"] = ep_cnt
            ch["stub"] = (not m["has_non_stub"]) or (truncated and ep_cnt <= 2)
            if not ch.get("logo") and m["logo"]:
                ch["logo"] = _logo_proxy_url(m["logo"])
            show_stubs.append({"title": show_title})
            show_targets.append(ch)
        if show_stubs:
            enriched_s = enrich_shows_with_rich_meta(show_stubs, path=path)
            for ch, enr in zip(show_targets, enriched_s):
                if enr.get("rating"):
                    ch["rating"] = enr["rating"]
                if enr.get("year") and not ch.get("year"):
                    ch["year"] = enr["year"]
                if enr.get("tmdbGenre"):
                    ch["tmdbGenre"] = enr["tmdbGenre"]
                if enr.get("trailerId"):
                    ch["trailerId"] = enr["trailerId"]
                if enr.get("plot"):
                    ch["plot"] = enr["plot"]
                if enr.get("backdrop"):
                    ch["backdrop"] = enr["backdrop"]
                if enr.get("episodesCount"):
                    ch["episodesCount"] = int(enr["episodesCount"])
                    if ch.get("stub"):
                        ch["count"] = int(enr["episodesCount"])

    if group_shows:
        total = len(ordered_rows)
        has_more = (offset + len(page_rows)) < total
    else:
        total = len(ordered_rows) if not truncated else (exact_total if exact_total is not None else len(ordered_rows))
        has_more = ((offset + len(page_rows)) < total) or (truncated and len(page_rows) >= limit)
    return {
        "channels": channels,
        "total": total,
        "offset": offset,
        "has_more": has_more,
    }


def _build_meta_clauses(
    media_type: str = "",
    audio: str = "",
    codec: str = "",
    genre: str = "",
    year: str = "",
    has_epg: bool = False,
) -> Tuple[List[str], List[Any]]:
    """Build indexed SQL filter clauses from structured channel metadata."""
    clauses: List[str] = []
    params: List[Any] = []
    mt = (media_type or "").strip().lower()
    if mt in ("live", "movie", "series", "radio"):
        clauses.append("c.media_type = ?")
        params.append(mt)
    au = (audio or "").strip().lower()
    if au in ("leg", "legendado"):
        clauses.append("c.audio = 'leg'")
    elif au in ("dual", "multi"):
        clauses.append("c.audio = 'dual'")
    elif au in ("dub", "dublado", "pt"):
        clauses.append("c.audio <> 'leg'")
    co = (codec or "").strip().lower()
    if co in ("no_hevc", "nohevc", "h264"):
        clauses.append("c.codec <> 'hevc'")
    elif co in ("hevc", "h265"):
        clauses.append("c.codec = 'hevc'")
    gn = (genre or "").strip()
    if gn:
        clauses.append("c.genre = ? COLLATE NOCASE")
        params.append(gn)
    yr = (year or "").strip().lower()
    if yr:
        if yr in ("classic", "antigos", "<2000"):
            clauses.append("c.year > 0 AND c.year < 2000")
        elif yr in ("recent", "recentes"):
            clauses.append("c.year >= 2023")
        elif yr.endswith("+") and yr[:-1].isdigit():
            clauses.append("c.year >= ?")
            params.append(int(yr[:-1]))
        elif yr.isdigit():
            clauses.append("c.year = ?")
            params.append(int(yr))
    if has_epg:
        clauses.append("c.tvg_id <> ''")
    return clauses, params


def _channel_matches_meta(
    ch: Dict[str, Any],
    media_type: str = "",
    audio: str = "",
    codec: str = "",
    genre: str = "",
    year: str = "",
    has_epg: bool = False,
) -> bool:
    """In-memory equivalent of _build_meta_clauses for Favoritos and fallbacks."""
    mt = (media_type or "").strip().lower()
    if mt in ("live", "movie", "series", "radio") and (ch.get("mediaType") or ch.get("kind") or "").lower() != mt:
        return False
    au = (audio or "").strip().lower()
    ch_au = (ch.get("audio") or "").lower()
    if au in ("leg", "legendado") and ch_au != "leg":
        return False
    if au in ("dual", "multi") and ch_au != "dual":
        return False
    if au in ("dub", "dublado", "pt") and ch_au == "leg":
        return False
    co = (codec or "").strip().lower()
    ch_co = (ch.get("codec") or "").lower()
    if co in ("no_hevc", "nohevc", "h264") and ch_co == "hevc":
        return False
    if co in ("hevc", "h265") and ch_co != "hevc":
        return False
    gn = (genre or "").strip().lower()
    if gn and (ch.get("genre") or "").strip().lower() != gn:
        return False
    yr = (year or "").strip().lower()
    ch_yr = int(ch.get("year") or 0)
    if yr:
        if yr in ("classic", "antigos", "<2000") and not (0 < ch_yr < 2000):
            return False
        if yr in ("recent", "recentes") and ch_yr < 2023:
            return False
        if yr.endswith("+") and yr[:-1].isdigit() and ch_yr < int(yr[:-1]):
            return False
        if yr.isdigit() and ch_yr != int(yr):
            return False
    if has_epg and not (ch.get("tvgId") or ""):
        return False
    return True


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
    media_type: str = "",
    audio: str = "",
    codec: str = "",
    genre: str = "",
    year: str = "",
    min_rating: float = 0.0,
    sort: str = "",
    has_epg: bool = False,
    include_fallbacks: bool = True,
    dedupe: bool = True,
    group_series: bool = False,
) -> Dict[str, Any]:
    """Return one page of channels plus the total count for the same filters."""
    cat = (category or "").strip()
    is_fav = cat.lower() == "favoritos"
    favorite_cids = [c for c in (favorite_cids or []) if c]
    if db_exists(path):
        ensure_schema(path)

    if is_fav:
        rows = get_channels_by_cids(favorite_cids, path=path, include_fallbacks=include_fallbacks)
        # Preserve the profile order (highest watch time first).
        order = {cid: idx for idx, cid in enumerate(favorite_cids)}
        rows.sort(key=lambda ch: order.get(ch.get("id") or "", 999999))
        if hide_bad and not (allowed_health and "bad" in allowed_health):
            dead_hosts = set(get_dead_hosts(path))
            if dead_hosts:
                need_names: List[str] = []
                for ch in rows:
                    h = (urllib.parse.urlsplit(ch.get("url") or "").hostname or "").lower()
                    if h and h in dead_hosts:
                        has_live_fb = any(
                            ((urllib.parse.urlsplit(fb.get("url") or "").hostname or "").lower() not in dead_hosts)
                            for fb in (ch.get("fallbacks") or [])
                            if fb.get("url")
                        )
                        if not has_live_fb and ch.get("name"):
                            need_names.append(str(ch["name"]))
                mirrors_by_norm = find_mirrors_by_names(need_names, path=path) if need_names else {}
                swapped: List[Dict[str, Any]] = []
                seen_ids: set = set()
                for ch in rows:
                    h = (urllib.parse.urlsplit(ch.get("url") or "").hostname or "").lower()
                    chosen: Optional[Dict[str, Any]] = ch
                    if h and h in dead_hosts:
                        chosen = None
                        for fb in (ch.get("fallbacks") or []):
                            fb_h = (urllib.parse.urlsplit(fb.get("url") or "").hostname or "").lower()
                            if fb_h and fb_h not in dead_hosts:
                                chosen = {
                                    **ch,
                                    "id": fb.get("id") or ch.get("id") or "",
                                    "url": fb.get("url") or "",
                                    "group": fb.get("group") or ch.get("group") or "",
                                    "quality": fb.get("quality") or ch.get("quality") or "Auto",
                                    "streamPath": fb.get("streamPath") or ch.get("streamPath") or "",
                                }
                                break
                        if not chosen:
                            nn = norm_text(ch.get("name") or "")
                            mirrored = mirrors_by_norm.get(nn) if nn else None
                            if mirrored:
                                chosen = mirrored
                    if not chosen:
                        continue
                    cid_key = str(chosen.get("id") or chosen.get("url") or "")
                    if cid_key and cid_key in seen_ids:
                        continue
                    if cid_key:
                        seen_ids.add(cid_key)
                    swapped.append(chosen)
                rows = swapped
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
        if any((media_type, audio, codec, genre, year, has_epg)):
            rows = [
                ch for ch in rows
                if _channel_matches_meta(
                    ch,
                    media_type=media_type,
                    audio=audio,
                    codec=codec,
                    genre=genre,
                    year=year,
                    has_epg=has_epg,
                )
            ]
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
    dead_hosts = get_dead_hosts(path) if hide_bad else []
    dead_vod_hosts = get_dead_vod_hosts_by_scope(path) if hide_bad else {}
    host_clauses, host_params = _host_visibility_clauses(dead_hosts, dead_vod_hosts)
    if host_clauses:
        clauses.extend(host_clauses)
        params.extend(host_params)
        simple_clauses.extend(host_clauses)
        simple_params.extend(host_params)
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
    mclauses, mparams = _build_meta_clauses(
        media_type=media_type,
        audio=audio,
        codec=codec,
        genre=genre,
        year=year,
        has_epg=has_epg,
    )
    if mclauses:
        clauses.extend(mclauses)
        params.extend(mparams)
        simple_clauses.extend(mclauses)
        simple_params.extend(mparams)
    qtext = (query or "").strip()
    if qtext:
        like = "%" + _like_escape(qtext.lower()) + "%"
        nlike = "%" + _like_escape(norm_text(qtext)) + "%"
        query_clause = (
            "(c.name_norm LIKE ? ESCAPE '\\' OR LOWER(c.name) LIKE ? ESCAPE '\\' "
            "OR LOWER(c.group_name) LIKE ? ESCAPE '\\' "
            "OR LOWER(c.genre) LIKE ? ESCAPE '\\' "
            "OR LOWER(c.quality) LIKE ? ESCAPE '\\')"
        )
        clauses.append(query_clause)
        params.extend([nlike, like, like, like, like])
        simple_clauses.append(query_clause)
        simple_params.extend([nlike, like, like, like, like])
        return _search_channels(
            category=cat,
            quality=quality,
            query=qtext,
            hide_bad=hide_bad,
            hide_unstable=hide_unstable,
            allowed_health=allowed_health,
            simple_clauses=simple_clauses[:-1],
            simple_params=simple_params[:-5],
            full_where=" AND ".join(clauses),
            full_params=params,
            limit=limit,
            offset=offset,
            path=path,
            skip_total=skip_total,
            group_series=group_series,
        )

    sort_norm = (sort or "").strip().lower()
    try:
        mr_val = max(0.0, float(min_rating or 0.0))
    except (TypeError, ValueError):
        mr_val = 0.0
    if mr_val > 0 or sort_norm in ("rating", "year", "az"):
        fast_order = False

    where = " AND ".join(clauses)
    rm_join = ""
    if mr_val > 0 or sort_norm == "rating":
        rm_join = " LEFT JOIN rich_meta rm ON rm.key = (CASE WHEN c.media_type='movie' THEN 'vod:' || c.id ELSE 'ep:' || c.id END)"
    if mr_val > 0:
        clauses.append("COALESCE(rm.rating, 0) >= ?")
        params.append(mr_val)
        where = " AND ".join(clauses)
    health_rank = (
        "CASE COALESCE(h.status,'unknown') "
        "WHEN 'ok' THEN 0 WHEN 'unknown' THEN 1 "
        "WHEN 'unstable' THEN 2 ELSE 3 END"
    )
    # Category rails only need a few cards; skipping the computed health rank
    # lets SQLite use an index and return the first rows immediately.
    if sort_norm == "rating":
        order_by = f"COALESCE(rm.rating, 0) DESC, c.priority ASC, {health_rank} ASC, c.name COLLATE NOCASE ASC"
    elif sort_norm == "year":
        order_by = f"c.year DESC, c.priority ASC, {health_rank} ASC, c.name COLLATE NOCASE ASC"
    elif sort_norm == "az":
        order_by = "c.name COLLATE NOCASE ASC, c.priority ASC"
    else:
        order_by = (
            "c.priority ASC, c.name COLLATE NOCASE ASC"
            if fast_order
            else f"c.priority ASC, {health_rank} ASC, c.name COLLATE NOCASE ASC"
        )
    dedupe_cat = bool(dedupe and cat and cat.lower() != "todas")
    # Within a single category, different providers may have imported under
    # slightly different raw group strings before normalize_category() (giving
    # different group_key hashes for the exact same normalized channel name).
    dedupe_key_expr = "COALESCE(NULLIF(c.name_norm,''), NULLIF(c.group_key,''), c.id)"
    # Prefer lowest priority, then healthiest row, then lowest rowid within each unique channel.
    dedupe_pick_expr = f"MIN((c.priority * 10 + {health_rank}) * 100000000 + c.rowid) AS _dedupe_rank"
    with _connect(path) as conn:
        if dedupe_cat:
            total_row = conn.execute(
                f"""
                SELECT COUNT(DISTINCT {dedupe_key_expr}) FROM channels c
                LEFT JOIN channel_health h ON h.channel_id=c.id{rm_join}
                WHERE {where}
                """,
                params,
            ).fetchone()
            total = int(total_row[0]) if total_row else 0
            sel_dedupe = _SELECT_CHANNEL.replace(
                "FROM channels c",
                f", {dedupe_pick_expr}\n    FROM channels c",
                1,
            )
            if rm_join:
                sel_dedupe = sel_dedupe.replace(
                    "LEFT JOIN channel_health h ON h.channel_id=c.id",
                    f"LEFT JOIN channel_health h ON h.channel_id=c.id{rm_join}",
                    1,
                )
            rows = conn.execute(
                f"""
                {sel_dedupe}
                WHERE {where}
                GROUP BY {dedupe_key_expr}
                ORDER BY {order_by}
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset],
            ).fetchall()
        else:
            unfiltered_host_only = bool(
                skip_total
                and not rm_join
                and not (cat and cat.lower() != "todas")
                and not qf
                and not mclauses
            )
            if unfiltered_host_only and host_clauses:
                union_dead = sorted(
                    {str(h) for h in dead_hosts if h}
                    | {str(h) for vs in dead_vod_hosts.values() for h in (vs or ()) if h}
                )
                raw_row = conn.execute("SELECT COUNT(*) FROM channels WHERE active=1").fetchone()
                raw_cnt = int(raw_row[0]) if raw_row else 0
                if union_dead:
                    uph = ",".join("?" for _ in union_dead)
                    bad_row = conn.execute(
                        f"SELECT COUNT(*) FROM channels c WHERE c.active=1 "
                        f"AND c.host IN ({uph}) AND NOT ({' AND '.join(host_clauses)})",
                        union_dead + list(host_params),
                    ).fetchone()
                    bad_cnt = int(bad_row[0]) if bad_row else 0
                else:
                    bad_cnt = 0
                total = max(0, raw_cnt - bad_cnt)
            elif skip_total and not rm_join:
                total_row = conn.execute(
                    f"SELECT COUNT(*) FROM channels c WHERE {' AND '.join(simple_clauses)}",
                    simple_params,
                ).fetchone()
                total = int(total_row[0]) if total_row else 0
            else:
                total_row = conn.execute(
                    f"""
                    SELECT COUNT(*) FROM channels c
                    LEFT JOIN channel_health h ON h.channel_id=c.id{rm_join}
                    WHERE {where}
                    """,
                    params,
                ).fetchone()
                total = int(total_row[0]) if total_row else 0
            if fast_order and not rm_join:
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
                rows = []
                for _attempt in range(3):
                    rows = conn.execute(
                        page_sql,
                        simple_params + [pool] + outer_params + [limit, offset],
                    ).fetchall()
                    if len(rows) >= limit or pool >= 50000:
                        break
                    pool *= 4
            else:
                sel_sql = _SELECT_CHANNEL
                if rm_join:
                    sel_sql = sel_sql.replace(
                        "LEFT JOIN channel_health h ON h.channel_id=c.id",
                        f"LEFT JOIN channel_health h ON h.channel_id=c.id{rm_join}",
                        1,
                    )
                rows = conn.execute(
                    f"""
                    {sel_sql}
                    WHERE {where}
                    ORDER BY {order_by}
                    LIMIT ? OFFSET ?
                    """,
                    params + [limit, offset],
                ).fetchall()
            if dedupe and rows:
                seen_gk: set = set()
                uniq_rows: List[sqlite3.Row] = []
                for r in rows:
                    dk = (
                        f"{r['name_norm'] or r['group_key'] or r['id']}|"
                        f"{str(r['group_name'] or '').lower()}"
                    )
                    if dk in seen_gk:
                        continue
                    seen_gk.add(dk)
                    uniq_rows.append(r)
                rows = uniq_rows
    return {
        "channels": _channels_with_fallbacks(rows, path=path) if include_fallbacks else [_row_to_channel(r) for r in rows],
        "total": total,
        "offset": offset,
        "has_more": (offset + len(rows)) < total,
    }


_GENRE_ALIAS_PT: Dict[str, Tuple[str, ...]] = {
    "action & adventure": ("Ação", "Aventura"),
    "sci-fi & fantasy": ("Ficção", "Fantasia"),
    "war & politics": ("Guerra",),
    "action": ("Ação",),
    "adventure": ("Aventura",),
    "fantasy": ("Fantasia",),
    "comedy": ("Comédia",),
    "mystery": ("Mistério",),
    "horror": ("Terror",),
    "thriller": ("Suspense",),
    "sci-fi": ("Ficção",),
    "science fiction": ("Ficção",),
    "animation": ("Animação",),
    "supernatural": ("Sobrenatural",),
    "sports": ("Esportes",),
    "psychological": ("Psicológico",),
    "romance": ("Romance",),
    "drama": ("Drama",),
}
_DUNGEON_HINT_RE = re.compile(r"\b(?:dungeon|masmorra|calabou[cç]o|labirinto)\b", re.I)


def _split_norm_genres(raw_genre: str) -> List[str]:
    """Split slash/comma-separated TMDB/AniList genre strings into normalized PT-BR tokens."""
    out: List[str] = []
    seen: set = set()
    for part in re.split(r"[/,|]", str(raw_genre or "")):
        tok = part.strip()
        if not tok:
            continue
        mapped = _GENRE_ALIAS_PT.get(tok.lower())
        cands = mapped if mapped else (tok,)
        for label in cands:
            kl = label.lower()
            if kl not in seen:
                seen.add(kl)
                out.append(label)
    return out


def _show_genre_tokens(show: Dict[str, Any]) -> List[str]:
    """Return normalized sub-genre tokens plus Dungeon inference for a show card."""
    toks = _split_norm_genres(show.get("tmdbGenre") or "")
    seen = {t.lower() for t in toks}
    if "dungeon" not in seen:
        hay = f"{show.get('title') or ''} {show.get('plot') or ''}"
        if _DUNGEON_HINT_RE.search(hay):
            toks.append("Dungeon")
    return toks


def _show_matches_genre(show: Dict[str, Any], genre_q: str) -> bool:
    gq = norm_text(genre_q)
    if not gq:
        return True
    for cg in show.get("_cg") or ():
        if norm_text(str(cg)) == gq:
            return True
    for tok in _show_genre_tokens(show):
        if norm_text(tok) == gq:
            return True
    return False


def _year_val_matches(yr: int, year_q: str) -> bool:
    yq = (year_q or "").strip().lower()
    if not yq:
        return True
    if yr <= 0:
        return False
    if yq in ("classic", "antigos", "<2000"):
        return yr < 2000
    if yq in ("recent", "recentes"):
        return yr >= 2023
    if yq.endswith("+") and yq[:-1].isdigit():
        return yr >= int(yq[:-1])
    if yq.isdigit():
        return yr == int(yq)
    return False


def _show_matches_year(show: Dict[str, Any], year_q: str) -> bool:
    yq = (year_q or "").strip()
    if not yq:
        return True
    for cy in show.get("_cy") or ():
        if _year_val_matches(int(cy or 0), yq):
            return True
    return _year_val_matches(int(show.get("year") or 0), yq)


def _merge_series_rich_facets(
    cat_name: str,
    genres_out: Dict[str, int],
    years_out: Dict[str, int],
    *,
    quality: str = "",
    audio: str = "",
    codec: str = "",
    genre: str = "",
    year: str = "",
    min_rating: float = 0.0,
    hide_bad: bool = True,
    path: Optional[Path] = None,
) -> Tuple[Dict[str, int], Dict[str, int], Dict[str, int]]:
    """Augment series category facets with rich sub-genres, years, and rating buckets."""
    res = list_series(
        cat_name,
        quality=quality,
        audio=audio,
        codec=codec,
        hide_bad=hide_bad,
        path=path,
    )
    all_shows = res.get("shows") or []
    rich_genres: Dict[str, int] = {}
    rich_years: Dict[str, int] = {}
    ratings: Dict[str, int] = {"9+": 0, "8+": 0, "7+": 0, "6+": 0}
    has_rich_subgenres = False
    for s in all_shows:
        rval = float(s.get("rating") or 0.0)
        yr_ok = _show_matches_year(s, year)
        gn_ok = _show_matches_genre(s, genre)
        rt_ok = rval >= min_rating if min_rating > 0 else True
        if yr_ok and rt_ok:
            for tok in _show_genre_tokens(s):
                rich_genres[tok] = rich_genres.get(tok, 0) + 1
                has_rich_subgenres = True
        if gn_ok and rt_ok:
            sy = int(s.get("year") or 0)
            if sy >= 1980:
                yk = str(sy)
                rich_years[yk] = rich_years.get(yk, 0) + 1
        if gn_ok and yr_ok and rval > 0:
            for thresh, lbl in ((9.0, "9+"), (8.0, "8+"), (7.0, "7+"), (6.0, "6+")):
                if rval >= thresh:
                    ratings[lbl] += 1

    merged_genres = dict(genres_out)
    if has_rich_subgenres:
        if len(merged_genres) == 1 and len(rich_genres) >= 2:
            only_k = next(iter(merged_genres.keys()))
            ok_norm = norm_text(only_k)
            cn_norm = norm_text(cat_name)
            if ok_norm in cn_norm or (len(ok_norm) >= 5 and ok_norm[:5] in cn_norm):
                merged_genres.clear()
        for k, v in rich_genres.items():
            if v > merged_genres.get(k, 0):
                merged_genres[k] = v
    merged_genres = dict(sorted(merged_genres.items(), key=lambda kv: -kv[1])[:250])

    merged_years = dict(years_out)
    for yk, yv in rich_years.items():
        if yk not in merged_years:
            merged_years[yk] = yv
    merged_years = dict(sorted(merged_years.items(), key=lambda kv: -int(kv[0]))[:80])
    clean_ratings = {k: v for k, v in ratings.items() if v > 0}
    return merged_genres, merged_years, clean_ratings


_SERIES_CACHE: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}
_SERIES_CACHE_TTL = 3600.0
_SERIES_META_KEY = "series_cache_v3"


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
    category: str = "",
    limit: int = 0,
    path: Optional[Path] = None,
    quality: str = "",
    audio: str = "",
    codec: str = "",
    genre: str = "",
    year: str = "",
    min_rating: float = 0.0,
    sort: str = "",
    hide_bad: bool = True,
) -> Dict[str, Any]:
    """Distinct shows in a category, with episode counts.

    The grouping is computed once per category and persisted in meta; health
    changes never alter the show list, while catalog imports clear the cache.
    """
    cat = (category or "").strip()
    if not cat or not db_exists(path):
        return {"shows": [], "total": 0}
    ensure_schema(path)
    gn_q = (genre or "").strip()
    yr_q = (year or "").strip()
    try:
        mr_q = max(0.0, float(min_rating or 0.0))
    except (TypeError, ValueError):
        mr_q = 0.0
    sort_q = (sort or "").strip().lower()
    has_channel_extra = bool(
        (quality and quality.lower() != "todas")
        or audio
        or codec
    )
    dead_hosts = get_dead_hosts(path) if hide_bad else []
    dead_vod_map = get_dead_vod_hosts_by_scope(path) if hide_bad else {}
    host_clauses, host_params = _host_visibility_clauses(dead_hosts, dead_vod_map)
    use_cache = not has_channel_extra and not host_clauses
    cache_key = (str(path or db_path()), norm_text(cat))

    shows: Optional[List[Dict[str, Any]]] = None
    if use_cache:
        hit = _SERIES_CACHE.get(cache_key)
        if hit and (time.time() - hit[0]) < _SERIES_CACHE_TTL:
            shows = hit[1]

    if shows is None:
        with _connect(path) as conn:
            stored = _series_cache_read(conn) if use_cache else {}
            entry = stored.get(cache_key[1])
            if (
                use_cache
                and isinstance(entry, dict)
                and isinstance(entry.get("shows"), list)
                and (time.time() - float(entry.get("at") or 0)) < _SERIES_CACHE_TTL
            ):
                shows = entry["shows"]
                _SERIES_CACHE[cache_key] = (time.time(), shows)
            else:
                extra_sql = ""
                extra_params: List[Any] = [cat]
                if host_clauses:
                    extra_sql += " AND " + " AND ".join(host_clauses)
                    extra_params.extend(host_params)
                if has_channel_extra:
                    qf, qparams = _quality_clause(quality)
                    if qf and "h." not in qf and "COALESCE" not in qf:
                        extra_sql += f" AND {qf}"
                        extra_params.extend(qparams)
                    mclauses, mparams = _build_meta_clauses(
                        audio=audio, codec=codec
                    )
                    for mc in mclauses:
                        extra_sql += f" AND {mc}"
                    extra_params.extend(mparams)
                from core import xtream_series

                rows = conn.execute(
                    f"SELECT c.name, c.logo, c.url, c.genre, c.year FROM channels c "
                    f"WHERE c.active=1 AND c.group_name = ? COLLATE NOCASE{extra_sql}",
                    extra_params,
                ).fetchall()
                shows_map: Dict[str, Dict[str, Any]] = {}
                for row in rows:
                    key = series_show_key(row[0] or "")
                    if not key:
                        continue
                    row_is_stub = xtream_series.is_xtream_series_stub(row[0] or "", row[2] or "")
                    cg_val = str(row[3] or "").strip().lower()
                    cy_val = int(row[4] or 0)
                    item = shows_map.get(key)
                    if item is None:
                        entry_d: Dict[str, Any] = {
                            "title": key,
                            "count": 1,
                            "logo": _logo_proxy_url(row[1] or ""),
                            "_cg": [cg_val] if cg_val else [],
                            "_cy": [cy_val] if cy_val > 0 else [],
                        }
                        if row_is_stub:
                            entry_d["stub"] = True
                        shows_map[key] = entry_d
                    else:
                        item["count"] += 1
                        if not row_is_stub:
                            item.pop("stub", None)
                        if not item["logo"] and row[1]:
                            item["logo"] = _logo_proxy_url(row[1])
                        if cg_val and cg_val not in item["_cg"] and len(item["_cg"]) < 8:
                            item["_cg"].append(cg_val)
                        if cy_val > 0 and cy_val not in item["_cy"] and len(item["_cy"]) < 8:
                            item["_cy"].append(cy_val)
                shows = sorted(
                    shows_map.values(),
                    key=lambda s: (-int(s.get("count") or 0), norm_text(s.get("title") or "")),
                )
                if use_cache:
                    stored[cache_key[1]] = {"at": int(time.time()), "shows": shows}
                    _series_cache_write(conn, stored)
                    _SERIES_CACHE[cache_key] = (time.time(), shows)

    enriched_shows = enrich_shows_with_rich_meta(shows, path=path)
    try:
        from core import anime_meta

        if anime_meta.is_anime_category(cat):
            anime_meta.schedule_anime_enrichment(enriched_shows, path=path)
    except Exception:
        pass

    if gn_q or yr_q or mr_q > 0:
        filtered: List[Dict[str, Any]] = []
        for s in enriched_shows:
            if gn_q and not _show_matches_genre(s, gn_q):
                continue
            if yr_q and not _show_matches_year(s, yr_q):
                continue
            if mr_q > 0 and float(s.get("rating") or 0.0) < mr_q:
                continue
            filtered.append(s)
        enriched_shows = filtered

    if sort_q == "rating":
        enriched_shows.sort(
            key=lambda s: (-float(s.get("rating") or 0.0), -int(s.get("count") or 0), norm_text(s.get("title") or ""))
        )
    elif sort_q == "year":
        enriched_shows.sort(
            key=lambda s: (-int(s.get("year") or 0), -float(s.get("rating") or 0.0), norm_text(s.get("title") or ""))
        )
    elif sort_q == "episodes":
        enriched_shows.sort(
            key=lambda s: (-max(int(s.get("count") or 0), int(s.get("episodesCount") or 0)), -float(s.get("rating") or 0.0), norm_text(s.get("title") or ""))
        )
    elif sort_q == "az":
        enriched_shows.sort(key=lambda s: norm_text(s.get("title") or ""))

    for s in enriched_shows:
        s.pop("_cg", None)
        s.pop("_cy", None)
    return {
        "shows": enriched_shows[:limit] if limit > 0 else enriched_shows,
        "total": len(enriched_shows),
    }


def format_duration_short(duration_secs: Any = 0, duration_str: str = "") -> str:
    """Format duration cleanly for UI badges (e.g. '24m', '1h42m')."""
    secs = 0
    try:
        secs = int(duration_secs or 0)
    except (TypeError, ValueError):
        secs = 0
    if secs <= 0 and duration_str:
        parts = [p.strip() for p in str(duration_str).split(":")]
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            secs = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        elif len(parts) == 2 and all(p.isdigit() for p in parts):
            secs = int(parts[0]) * 60 + int(parts[1])
    if secs <= 0:
        return ""
    mins = max(1, (secs + 30) // 60)
    if mins >= 60:
        h = mins // 60
        m = mins % 60
        return f"{h}h{m:02d}m" if m else f"{h}h"
    return f"{mins}m"


def rich_meta_show_key(title: str) -> str:
    sk = series_show_key(title or "") or str(title or "")
    clean = _strip_mirror_prefix(norm_text(sk))
    return f"show:{clean}" if clean else ""


def rich_meta_item_key(item_id: str, kind: str = "") -> str:
    cid = str(item_id or "").strip()
    if not cid:
        return ""
    k = (kind or "").strip().lower()
    if k in ("episode", "series", "ep"):
        return f"ep:{cid}"
    return f"vod:{cid}"


def upsert_rich_meta_batch(
    entries: Sequence[Dict[str, Any]],
    path: Optional[Path] = None,
    preserve_existing: bool = False,
) -> int:
    """Persist structured TMDB/Xtream/AniList metadata entries into ``rich_meta``."""
    if not entries or not db_exists(path):
        return 0
    ensure_schema(path)
    now = int(time.time())
    rows: List[Tuple[Any, ...]] = []
    for e in entries:
        k = str(e.get("key") or "").strip()
        if not k:
            continue
        rows.append((
            k,
            str(e.get("kind") or "")[:24],
            clean_text(e.get("title") or "", 160, ""),
            clean_text(e.get("plot") or "", 1500, ""),
            clean_text(e.get("genre") or "", 160, ""),
            clean_text(e.get("release_date") or "", 32, ""),
            int(e.get("year") or 0),
            float(e.get("rating") or 0.0),
            int(e.get("episodes_count") or 0),
            int(e.get("duration_secs") or 0),
            clean_text(e.get("duration") or "", 24, ""),
            clean_text(e.get("cast_names") or "", 400, ""),
            clean_text(e.get("director") or "", 200, ""),
            clean_text(e.get("trailer_id") or "", 32, ""),
            clean_public_url(e.get("backdrop") or "", 1000, ("http", "https")),
            clean_public_url(e.get("cover") or "", 1000, ("http", "https")),
            clean_text(e.get("tmdb_id") or "", 32, ""),
            int(e.get("added_ts") or 0),
            int(e.get("updated_at") or now),
        ))
    if not rows:
        return 0
    if preserve_existing:
        update_sql = """
            ON CONFLICT(key) DO UPDATE SET
                kind=CASE WHEN rich_meta.kind='' THEN excluded.kind ELSE rich_meta.kind END,
                title=CASE WHEN rich_meta.title='' THEN excluded.title ELSE rich_meta.title END,
                plot=CASE WHEN rich_meta.plot='' THEN excluded.plot ELSE rich_meta.plot END,
                genre=CASE WHEN rich_meta.genre='' THEN excluded.genre ELSE rich_meta.genre END,
                release_date=CASE WHEN rich_meta.release_date='' THEN excluded.release_date ELSE rich_meta.release_date END,
                year=CASE WHEN rich_meta.year<=0 THEN excluded.year ELSE rich_meta.year END,
                rating=CASE WHEN rich_meta.rating<=0 THEN excluded.rating ELSE rich_meta.rating END,
                episodes_count=CASE WHEN rich_meta.episodes_count<=0 THEN excluded.episodes_count ELSE rich_meta.episodes_count END,
                duration_secs=CASE WHEN rich_meta.duration_secs<=0 THEN excluded.duration_secs ELSE rich_meta.duration_secs END,
                duration=CASE WHEN rich_meta.duration='' THEN excluded.duration ELSE rich_meta.duration END,
                cast_names=CASE WHEN rich_meta.cast_names='' THEN excluded.cast_names ELSE rich_meta.cast_names END,
                director=CASE WHEN rich_meta.director='' THEN excluded.director ELSE rich_meta.director END,
                trailer_id=CASE WHEN rich_meta.trailer_id='' THEN excluded.trailer_id ELSE rich_meta.trailer_id END,
                backdrop=CASE WHEN rich_meta.backdrop='' THEN excluded.backdrop ELSE rich_meta.backdrop END,
                cover=CASE WHEN rich_meta.cover='' THEN excluded.cover ELSE rich_meta.cover END,
                tmdb_id=CASE WHEN rich_meta.tmdb_id='' OR rich_meta.tmdb_id='anilist:miss' THEN excluded.tmdb_id ELSE rich_meta.tmdb_id END,
                added_ts=CASE WHEN rich_meta.added_ts<=0 THEN excluded.added_ts ELSE rich_meta.added_ts END,
                updated_at=excluded.updated_at
        """
    else:
        update_sql = """
            ON CONFLICT(key) DO UPDATE SET
                kind=CASE WHEN excluded.kind<>'' THEN excluded.kind ELSE rich_meta.kind END,
                title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE rich_meta.title END,
                plot=CASE WHEN excluded.plot<>'' THEN excluded.plot ELSE rich_meta.plot END,
                genre=CASE WHEN excluded.genre<>'' THEN excluded.genre ELSE rich_meta.genre END,
                release_date=CASE WHEN excluded.release_date<>'' THEN excluded.release_date ELSE rich_meta.release_date END,
                year=CASE WHEN excluded.year>0 THEN excluded.year ELSE rich_meta.year END,
                rating=CASE WHEN excluded.rating>0 THEN excluded.rating ELSE rich_meta.rating END,
                episodes_count=CASE WHEN excluded.episodes_count>0 THEN excluded.episodes_count ELSE rich_meta.episodes_count END,
                duration_secs=CASE WHEN excluded.duration_secs>0 THEN excluded.duration_secs ELSE rich_meta.duration_secs END,
                duration=CASE WHEN excluded.duration<>'' THEN excluded.duration ELSE rich_meta.duration END,
                cast_names=CASE WHEN excluded.cast_names<>'' THEN excluded.cast_names ELSE rich_meta.cast_names END,
                director=CASE WHEN excluded.director<>'' THEN excluded.director ELSE rich_meta.director END,
                trailer_id=CASE WHEN excluded.trailer_id<>'' THEN excluded.trailer_id ELSE rich_meta.trailer_id END,
                backdrop=CASE WHEN excluded.backdrop<>'' THEN excluded.backdrop ELSE rich_meta.backdrop END,
                cover=CASE WHEN excluded.cover<>'' THEN excluded.cover ELSE rich_meta.cover END,
                tmdb_id=CASE WHEN excluded.tmdb_id<>'' THEN excluded.tmdb_id ELSE rich_meta.tmdb_id END,
                added_ts=CASE WHEN excluded.added_ts>0 THEN excluded.added_ts ELSE rich_meta.added_ts END,
                updated_at=excluded.updated_at
        """
    with _connect(path) as conn:
        conn.executemany(
            f"""
            INSERT INTO rich_meta(
                key, kind, title, plot, genre, release_date, year, rating, episodes_count,
                duration_secs, duration, cast_names, director, trailer_id,
                backdrop, cover, tmdb_id, added_ts, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            {update_sql}
            """,
            rows,
        )
        conn.commit()
    return len(rows)


def _format_rich_meta_row(r: sqlite3.Row) -> Dict[str, Any]:
    dsecs = int(r["duration_secs"] or 0)
    raw_d = str(r["duration"] or "")
    short_d = format_duration_short(dsecs, raw_d)
    rating_val = round(float(r["rating"] or 0.0), 1)
    backdrop_raw = str(r["backdrop"] or "")
    cover_raw = str(r["cover"] or "")
    eps_cnt = int(r["episodes_count"] or 0) if "episodes_count" in r.keys() else 0
    return {
        "key": str(r["key"] or ""),
        "kind": str(r["kind"] or ""),
        "title": str(r["title"] or ""),
        "plot": str(r["plot"] or ""),
        "tmdbGenre": str(r["genre"] or ""),
        "releaseDate": str(r["release_date"] or ""),
        "year": int(r["year"] or 0),
        "rating": rating_val if rating_val > 0 else 0,
        "episodesCount": eps_cnt,
        "durationSecs": dsecs,
        "duration": short_d,
        "cast": str(r["cast_names"] or ""),
        "director": str(r["director"] or ""),
        "trailerId": str(r["trailer_id"] or ""),
        "backdrop": _logo_proxy_url(backdrop_raw) if backdrop_raw else "",
        "cover": _logo_proxy_url(cover_raw) if cover_raw else "",
        "tmdbId": str(r["tmdb_id"] or ""),
        "addedTs": int(r["added_ts"] or 0),
        "updatedAt": int(r["updated_at"] or 0),
    }


def get_rich_meta_map(
    keys: Sequence[str], path: Optional[Path] = None
) -> Dict[str, Dict[str, Any]]:
    cleaned = sorted({str(k).strip() for k in keys if str(k or "").strip()})
    if not cleaned or not db_exists(path):
        return {}
    ensure_schema(path)
    out: Dict[str, Dict[str, Any]] = {}
    with _connect(path) as conn:
        for start in range(0, len(cleaned), 400):
            chunk = cleaned[start : start + 400]
            rows = conn.execute(
                f"SELECT * FROM rich_meta WHERE key IN ({','.join('?' for _ in chunk)})",
                chunk,
            ).fetchall()
            for r in rows:
                out[str(r["key"])] = _format_rich_meta_row(r)
    return out


def attach_rich_meta_to_channels(
    channels: List[Dict[str, Any]], path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    """Fast batched PK lookup attaching saved TMDB/Xtream metadata to channels."""
    if not channels or not db_exists(path):
        return channels
    lookup_keys: List[str] = []
    per_ch_keys: List[Tuple[Dict[str, Any], str, str, str]] = []
    for ch in channels:
        cid = str(ch.get("id") or "").strip()
        mt = (ch.get("mediaType") or ch.get("kind") or "").lower()
        if not cid or mt not in ("series", "movie", "vod"):
            continue
        k_item = f"ep:{cid}" if mt == "series" else f"vod:{cid}"
        k_alt = f"vod:{cid}" if k_item.startswith("ep:") else ""
        k_show = rich_meta_show_key(ch.get("name") or "") if mt == "series" else ""
        lookup_keys.append(k_item)
        if k_alt:
            lookup_keys.append(k_alt)
        if k_show:
            lookup_keys.append(k_show)
        per_ch_keys.append((ch, k_item, k_alt, k_show))
    if not lookup_keys:
        return channels
    rm_map = get_rich_meta_map(lookup_keys, path=path)
    if not rm_map:
        return channels
    for ch, k_item, k_alt, k_show in per_ch_keys:
        ep_m = rm_map.get(k_item) or (rm_map.get(k_alt) if k_alt else None)
        sh_m = rm_map.get(k_show) if k_show else None
        if not ep_m and not sh_m:
            continue
        dur = (ep_m and ep_m.get("duration")) or ""
        dsecs = (ep_m and ep_m.get("durationSecs")) or 0
        rating = (ep_m and ep_m.get("rating")) or (sh_m and sh_m.get("rating")) or 0
        plot = (ep_m and ep_m.get("plot")) or (sh_m and sh_m.get("plot")) or ""
        tgenre = (sh_m and sh_m.get("tmdbGenre")) or (ep_m and ep_m.get("tmdbGenre")) or ""
        trailer = (ep_m and ep_m.get("trailerId")) or (sh_m and sh_m.get("trailerId")) or ""
        rdate = (ep_m and ep_m.get("releaseDate")) or (sh_m and sh_m.get("releaseDate")) or ""
        yr = int((ep_m and ep_m.get("year")) or (sh_m and sh_m.get("year")) or 0)
        bdrop = (sh_m and sh_m.get("backdrop")) or (ep_m and ep_m.get("backdrop")) or ""
        if dur:
            ch["duration"] = dur
        if dsecs:
            ch["durationSecs"] = int(dsecs)
        if rating:
            ch["rating"] = rating
        if plot:
            ch["plot"] = plot[:320]
        if tgenre:
            ch["tmdbGenre"] = tgenre
        if trailer:
            ch["trailerId"] = trailer
        if rdate:
            ch["releaseDate"] = rdate
        if bdrop:
            ch["backdrop"] = bdrop
        if yr > 0 and not int(ch.get("year") or 0):
            ch["year"] = yr
    return channels


def enrich_shows_with_rich_meta(
    shows: Sequence[Dict[str, Any]], path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    """Attach show-level rich metadata (plot, rating, year, tmdbGenre, trailerId) to series cards."""
    if not shows:
        return []
    out = [dict(s) for s in shows]
    if not db_exists(path):
        return out
    keys = [rich_meta_show_key(s.get("title") or "") for s in out]
    rm_map = get_rich_meta_map([k for k in keys if k], path=path)
    if not rm_map:
        return out
    for s, k in zip(out, keys):
        m = rm_map.get(k) if k else None
        if not m:
            continue
        if m.get("rating"):
            s["rating"] = m["rating"]
        if m.get("year"):
            s["year"] = m["year"]
        if m.get("tmdbGenre"):
            s["tmdbGenre"] = m["tmdbGenre"]
        if m.get("trailerId"):
            s["trailerId"] = m["trailerId"]
        if m.get("plot"):
            s["plot"] = m["plot"][:320]
        if m.get("backdrop"):
            s["backdrop"] = m["backdrop"]
        if m.get("episodesCount"):
            s["episodesCount"] = int(m["episodesCount"])
    return out


def find_show_sample_candidates(
    title: str, path: Optional[Path] = None, limit: int = 8
) -> List[Dict[str, Any]]:
    """Locate representative channel rows (stub or episode) matching a show title."""
    raw = str(title or "").strip()
    clean = _strip_mirror_prefix(norm_text(series_show_key(raw) or raw))
    if not clean or not db_exists(path):
        return []
    ensure_schema(path)
    dead = set(get_dead_hosts(path))
    dead_vod = get_dead_vod_hosts_by_scope(path)
    dead |= set(dead_vod.get("series") or ()) | set(dead_vod.get("vod") or ())
    cand_norms = sorted({norm_text(raw), clean, f"- {clean}", f"+ {clean}"})
    with _connect(path) as conn:
        rows = list(
            conn.execute(
                f"""
                SELECT * FROM channels INDEXED BY idx_channels_active_name_norm
                WHERE active=1 AND name_norm IN ({','.join('?' for _ in cand_norms)})
                ORDER BY priority ASC
                LIMIT ?
                """,
                cand_norms + [limit * 2],
            ).fetchall()
        )
        if not rows:
            like = f"%{_like_escape(clean)}%"
            rows = list(
                conn.execute(
                    """
                    SELECT * FROM channels
                    WHERE active=1 AND media_type='series'
                      AND name_norm LIKE ? ESCAPE '\\'
                    ORDER BY priority ASC
                    LIMIT ?
                    """,
                    (like, limit * 2),
                ).fetchall()
            )
    ordered = sorted(
        (dict(r) for r in rows),
        key=lambda r: (
            1 if str(r.get("host") or "").lower() in dead else 0,
            0 if "/series/" in str(r.get("url") or "").lower() else 1,
            int(r.get("priority") or 0),
        ),
    )
    return ordered[:limit]


_SIMILAR_GENERIC_GENRES = {"animacao", "animação"}
_SIMILAR_BROAD_GENRES = {
    "acao", "ação", "aventura", "fantasia", "comedia", "comédia",
    "drama", "ficcao", "ficção", "romance",
}
_SIMILAR_THEME_PATTERNS: Tuple[Tuple[str, str, re.Pattern], ...] = (
    ("dungeon", "Dungeon", re.compile(r"\b(?:dungeon|masmorra\w*|labirinto\w*|calabou[cç]o)\b", re.I)),
    ("vrmmo", "VRMMO", re.compile(r"\b(?:mmorpg|vrmmo\w*|realidade virtual|videogame)\b", re.I)),
    ("isekai", "Outro Mundo", re.compile(r"\b(?:outro mundo|reencarn\w*|universo paralelo|mundo de fantasia)\b", re.I)),
    ("demon", "Rei Demônio", re.compile(r"\b(?:lorde dem[oô]nio|rei dem[oô]nio|maou|dem[oô]nio\w*)\b", re.I)),
    ("level", "Níveis & Skills", re.compile(r"\b(?:n[ií]vel|level|guilda|aventureir\w*|invocad[oa]|status)\b", re.I)),
    ("magic", "Magia", re.compile(r"\b(?:magia|feiti[cç]\w*|m[aá]gic[oa]|academia de magia)\b", re.I)),
)


def _similar_tag_weight(tag: str) -> float:
    nt = norm_text(tag)
    if not nt:
        return 0.0
    if nt in _SIMILAR_GENERIC_GENRES:
        return 0.3
    if nt in _SIMILAR_BROAD_GENRES:
        return 1.4
    return 3.8


def _similar_theme_keys(title: str, plot: str) -> Dict[str, str]:
    blob = f"{title or ''} {plot or ''}"
    found: Dict[str, str] = {}
    for tkey, label, pat in _SIMILAR_THEME_PATTERNS:
        if pat.search(blob):
            found[tkey] = label
    return found


_SIM_STRIP_TAG_RE = re.compile(r"\s*(?:\(\d{4}\)|\[[^\]]+\])", re.I)


def _similar_clean_key(title: str, is_show: bool = False) -> str:
    raw = str(title or "").strip()
    if not raw:
        return ""
    base = series_show_key(raw) or raw if is_show else _SIM_STRIP_TAG_RE.sub("", raw)
    return _strip_mirror_prefix(norm_text(base or raw))


def find_similar_items(
    *,
    show_title: str = "",
    item_id: str = "",
    kind: str = "",
    category: str = "",
    seed_titles: Sequence[str] = (),
    seed_ids: Sequence[str] = (),
    exclude_titles: Sequence[str] = (),
    limit: int = 12,
    path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Recommend similar playable catalog titles scored by shared sub-genres and plot themes."""
    if not db_exists(path):
        return []
    ensure_schema(path)
    want_limit = max(1, min(30, int(limit or 12)))
    raw_seeds = [str(s).strip() for s in seed_titles if str(s or "").strip()]
    if show_title and show_title.strip():
        raw_seeds.insert(0, show_title.strip())
    clean_seed_ids = [str(sid).strip() for sid in seed_ids if str(sid or "").strip()]
    if item_id and item_id.strip() and item_id.strip() not in clean_seed_ids:
        clean_seed_ids.insert(0, item_id.strip())

    excluded_ids: set = set(clean_seed_ids)

    excluded_cleans: set = set()
    for ex in list(raw_seeds) + [str(e).strip() for e in exclude_titles if str(e or "").strip()]:
        for is_s in (True, False):
            c_ex = _similar_clean_key(ex, is_show=is_s)
            if c_ex:
                excluded_cleans.add(c_ex)

    seed_rm_rows: List[Dict[str, Any]] = []
    lookup_keys: List[str] = []
    for sid in clean_seed_ids[:8]:
        lookup_keys.extend([f"ep:{sid}", f"vod:{sid}"])
    for st in raw_seeds:
        sk = rich_meta_show_key(st)
        if sk:
            lookup_keys.append(sk)
        vc = rich_meta_item_key(st, "movie")
        if vc:
            lookup_keys.append(vc)
    rm_hit_map = get_rich_meta_map(lookup_keys, path=path) if lookup_keys else {}
    for k in lookup_keys:
        if k in rm_hit_map:
            seed_rm_rows.append(rm_hit_map[k])

    seed_channel_genres: List[str] = []
    seed_channel_cats: List[str] = []
    seed_ch_media_types: set = set()
    if category and category.strip():
        seed_channel_cats.append(category.strip())
    with _connect(path) as conn:
        seed_ch_rows: List[sqlite3.Row] = []
        if clean_seed_ids:
            q_ids = clean_seed_ids[:8]
            ph = ",".join("?" for _ in q_ids)
            seed_ch_rows.extend(
                conn.execute(
                    f"SELECT id, name, group_name, genre, media_type FROM channels WHERE id IN ({ph})",
                    q_ids,
                ).fetchall()
            )
        for st in raw_seeds[:6]:
            sn = norm_text(st)
            if not sn:
                continue
            for pref in (sn, f"- {sn}"):
                hi_s = _prefix_upper_bound(pref)
                if not hi_s:
                    continue
                sr2 = conn.execute(
                    "SELECT id, name, group_name, genre, media_type FROM channels WHERE active=1 AND name_norm >= ? AND name_norm < ? AND media_type IN ('series','movie') LIMIT 2",
                    (pref, hi_s),
                ).fetchall()
                seed_ch_rows.extend(sr2)
                if sr2:
                    break
        for sr in seed_ch_rows:
            mt = str(sr["media_type"] or "").lower()
            if mt in ("live", "radio") and not kind:
                continue
            if mt in ("series", "movie"):
                seed_ch_media_types.add(mt)
            sid = str(sr["id"] or "").strip()
            if sid:
                excluded_ids.add(sid)
            sname = str(sr["name"] or "").strip()
            if sname:
                for is_s in (True, False):
                    cs = _similar_clean_key(sname, is_show=is_s)
                    if cs:
                        excluded_cleans.add(cs)
            sgrp = str(sr["group_name"] or "").strip()
            if sgrp and sgrp not in seed_channel_cats:
                seed_channel_cats.append(sgrp)
            sgen = str(sr["genre"] or "").strip()
            if sgen and sgen not in seed_channel_genres:
                seed_channel_genres.append(sgen)

    seed_genre_weights: Dict[str, Tuple[str, float]] = {}
    seed_themes: Dict[str, str] = {}
    seed_kinds: set = set()
    if kind in ("series", "movie"):
        seed_kinds.add(kind)

    for srm in seed_rm_rows:
        sk = str(srm.get("kind") or "").lower()
        if sk in ("series", "movie"):
            seed_kinds.add(sk)
        srm_title = str(srm.get("title") or "").strip()
        if srm_title:
            for is_s in (True, False):
                cs = _similar_clean_key(srm_title, is_show=is_s)
                if cs:
                    excluded_cleans.add(cs)
        for tok in _show_genre_tokens(srm):
            ntok = norm_text(tok)
            if not ntok:
                continue
            w = _similar_tag_weight(tok)
            prev = seed_genre_weights.get(ntok)
            if prev is None or w > prev[1]:
                seed_genre_weights[ntok] = (tok, w)
        seed_themes.update(_similar_theme_keys(srm_title, srm.get("plot") or ""))

    if kind not in ("series", "movie"):
        seed_kinds |= seed_ch_media_types

    for sg in seed_channel_genres:
        clean_sg = re.sub(r"plus$", "", sg.strip(), flags=re.I).strip()
        if clean_sg and norm_text(clean_sg) not in ("lancamentos", "legendados", "nacionais", "4k", "uhd", "uhd 4k", "cinema", "pedidos"):
            ntok = norm_text(clean_sg)
            if ntok and ntok not in seed_genre_weights:
                seed_genre_weights[ntok] = (clean_sg, _similar_tag_weight(clean_sg))

    if not seed_genre_weights and not seed_themes:
        for st in raw_seeds:
            seed_themes.update(_similar_theme_keys(st, ""))
    if not seed_genre_weights and not seed_themes and not seed_channel_cats:
        return []

    if seed_kinds == {"movie"}:
        key_filter_sql = "key LIKE 'vod:%'"
    elif seed_kinds == {"series"} or not seed_kinds:
        key_filter_sql = "key LIKE 'show:%'"
    else:
        key_filter_sql = "(key LIKE 'show:%' OR key LIKE 'vod:%')"

    dead = set(get_dead_hosts(path))
    dead_vod = get_dead_vod_hosts_by_scope(path)
    dead |= set(dead_vod.get("series") or ()) | set(dead_vod.get("vod") or ())
    cat_low = norm_text(category)
    prefer_anime = any(k in cat_low for k in ("anime", "crunch"))
    seed_is_adult = any("adult" in norm_text(c) or "xxx" in norm_text(c) for c in seed_channel_cats + seed_channel_genres)

    scored_candidates: List[Tuple[float, Dict[str, Any], List[str]]] = []
    seen_cand_clean: set = set()
    results: List[Dict[str, Any]] = []
    extra_shows: List[Dict[str, Any]] = []
    reserve_movies = (
        want_limit - max(2, want_limit // 3)
        if ("movie" in seed_kinds and "series" in seed_kinds and want_limit >= 6)
        else want_limit
    )
    show_added = 0

    with _connect(path) as conn:
        if seed_genre_weights or seed_themes:
            rm_rows = conn.execute(
                f"""
                SELECT * FROM rich_meta
                WHERE {key_filter_sql}
                  AND (genre <> '' OR plot <> '')
                ORDER BY rating DESC, year DESC
                LIMIT 2800
                """
            ).fetchall()

            for row in rm_rows:
                r = _format_rich_meta_row(row)
                rkey = str(row["key"] or "")
                raw_title = str(r.get("title") or "")
                if not raw_title:
                    continue
                is_show_row = rkey.startswith("show:")
                if not is_show_row and rkey[4:] in excluded_ids:
                    continue
                c_clean = _similar_clean_key(raw_title, is_show=is_show_row)
                if not c_clean or c_clean in excluded_cleans or c_clean in seen_cand_clean:
                    continue

                cand_tokens = _show_genre_tokens(r)
                cand_norm_toks = {norm_text(t): t for t in cand_tokens if norm_text(t)}
                tag_score = 0.0
                shared_labels: List[Tuple[float, str]] = []
                for ntok, (orig_label, w) in seed_genre_weights.items():
                    if ntok in cand_norm_toks:
                        tag_score += w
                        if w >= 1.0:
                            shared_labels.append((w, orig_label))

                cand_themes = _similar_theme_keys(raw_title, r.get("plot") or "")
                theme_score = 0.0
                for tkey, tlabel in cand_themes.items():
                    if tkey in seed_themes:
                        theme_score += 2.4
                        if tlabel not in [sl[1] for sl in shared_labels]:
                            shared_labels.append((3.0, tlabel))

                total_aff = tag_score + theme_score
                if total_aff < 2.0:
                    continue

                seen_cand_clean.add(c_clean)
                rating_val = float(r.get("rating") or 0.0)
                rank_score = total_aff + min(rating_val, 9.5) * 0.25 + (0.35 if is_show_row else 0.0)
                shared_labels.sort(key=lambda x: (-x[0], x[1]))
                scored_candidates.append(
                    (rank_score, {"key": rkey, "is_show": is_show_row, "clean": c_clean, "meta": r}, [sl[1] for sl in shared_labels[:3]])
                )

            scored_candidates.sort(key=lambda x: (-x[0], -float(x[1]["meta"].get("rating") or 0)))
            shortlist = scored_candidates[: max(want_limit * 4, 40)]

            for _score, cinfo, tags in shortlist:
                if len(results) >= want_limit:
                    break
                c_clean = cinfo["clean"]
                rm = cinfo["meta"]
                if cinfo["is_show"]:
                    cand_rows = []
                    for pref in (c_clean, f"- {c_clean}", f"+ {c_clean}"):
                        phi = _prefix_upper_bound(pref)
                        if not phi:
                            continue
                        cand_rows.extend(
                            conn.execute(
                                f"""
                                {_SELECT_CHANNEL}
                                WHERE c.active=1 AND c.media_type='series'
                                  AND c.name_norm >= ? AND c.name_norm < ?
                                  AND COALESCE(h.status,'unknown') <> 'bad'
                                ORDER BY c.priority ASC
                                LIMIT 6
                                """,
                                (pref, phi),
                            ).fetchall()
                        )
                    if not cand_rows:
                        continue
                    matched_rows: List[sqlite3.Row] = []
                    for cr in cand_rows:
                        cr_host = str(cr["host"] or "").lower()
                        if cr_host and cr_host in dead:
                            continue
                        cr_clean = _similar_clean_key(cr["name"] or "", is_show=True)
                        if cr_clean == c_clean and cr_clean not in excluded_cleans:
                            matched_rows.append(cr)
                    if not matched_rows:
                        continue
                    matched_rows.sort(
                        key=lambda cr: (
                            0 if (cat_low and norm_text(cr["group_name"] or "") == cat_low) else 1,
                            0 if (prefer_anime and any(ak in norm_text(cr["group_name"] or "") for ak in ("anime", "crunch"))) else 1,
                            int(cr["priority"] or 0),
                        )
                    )
                    rep = matched_rows[0]
                    show_key_rep = series_show_key(rep["name"] or "") or rm.get("title") or c_clean
                    from core import xtream_series

                    has_ep_row = any(
                        not xtream_series.is_xtream_series_stub(str(mr["name"] or ""), str(mr["url"] or ""))
                        for mr in matched_rows
                    )
                    ep_count = int(rm.get("episodesCount") or 0) or (len(matched_rows) if has_ep_row else 1)
                    ch = _row_to_channel(rep)
                    ch["isShow"] = True
                    ch["showKey"] = show_key_rep
                    ch["name"] = show_key_rep
                    ch["title"] = show_key_rep
                    ch["mediaType"] = "series"
                    ch["count"] = ep_count
                    ch["episodesCount"] = ep_count
                    ch["stub"] = not has_ep_row
                    ch["rating"] = float(rm.get("rating") or ch.get("rating") or 0.0)
                    ch["year"] = int(rm.get("year") or ch.get("year") or 0)
                    ch["tmdbGenre"] = str(rm.get("tmdbGenre") or "")
                    ch["plot"] = str(rm.get("plot") or "")[:320]
                    ch["trailerId"] = str(rm.get("trailerId") or "")
                    ch["backdrop"] = str(rm.get("backdrop") or "")
                    ch["sharedTags"] = tags
                    if show_added < reserve_movies:
                        results.append(ch)
                        show_added += 1
                    else:
                        extra_shows.append(ch)
                else:
                    vid_id = str(cinfo["key"])[4:]
                    if vid_id in excluded_ids:
                        continue
                    vrow = conn.execute(
                        f"{_SELECT_CHANNEL} WHERE c.active=1 AND c.id=? AND COALESCE(h.status,'unknown') <> 'bad'",
                        (vid_id,),
                    ).fetchone()
                    if not vrow:
                        continue
                    if str(vrow["host"] or "").lower() in dead:
                        continue
                    v_clean = _similar_clean_key(vrow["name"] or "", is_show=False)
                    if not v_clean or v_clean in excluded_cleans or v_clean in seen_cand_clean and False:
                        pass
                    if not v_clean or v_clean in excluded_cleans:
                        continue
                    ch = _row_to_channel(vrow)
                    ch["title"] = str(ch.get("name") or "")
                    ch["mediaType"] = "movie"
                    ch["rating"] = float(rm.get("rating") or ch.get("rating") or 0.0)
                    ch["year"] = int(rm.get("year") or ch.get("year") or 0)
                    ch["tmdbGenre"] = str(rm.get("tmdbGenre") or "")
                    ch["plot"] = str(rm.get("plot") or "")[:320]
                    ch["trailerId"] = str(rm.get("trailerId") or "")
                    ch["backdrop"] = str(rm.get("backdrop") or "")
                    ch["sharedTags"] = tags
                    if show_added < reserve_movies:
                        results.append(ch)
                        show_added += 1
                    else:
                        extra_shows.append(ch)

        if len(results) < want_limit and ("movie" in seed_kinds or kind == "movie"):
            fb_rows: List[sqlite3.Row] = []
            seen_ids: set = set(excluded_ids)
            for r_ex in results:
                if r_ex.get("id"):
                    seen_ids.add(str(r_ex["id"]))

            # 1) Indexed exact genre match from top weighted genres
            sorted_seed_genres = sorted(seed_genre_weights.items(), key=lambda kv: -kv[1][1])
            tried_genre_q: set = set()
            for _nt, (orig_lbl, _w) in sorted_seed_genres[:4]:
                if norm_text(orig_lbl) in _SIMILAR_GENERIC_GENRES:
                    continue
                for gq in (orig_lbl, f"{orig_lbl}plus"):
                    gq_low = gq.lower()
                    if gq_low in tried_genre_q:
                        continue
                    tried_genre_q.add(gq_low)
                    fb_rows.extend(
                        conn.execute(
                            f"""
                            {_SELECT_CHANNEL}
                            WHERE c.active=1 AND c.media_type='movie'
                              AND c.genre = ? COLLATE NOCASE
                              AND COALESCE(h.status,'unknown') <> 'bad'
                            LIMIT 80
                            """,
                            (gq,),
                        ).fetchall()
                    )
            for sg in seed_channel_genres[:2]:
                if sg and sg.lower() not in tried_genre_q:
                    tried_genre_q.add(sg.lower())
                    fb_rows.extend(
                        conn.execute(
                            f"""
                            {_SELECT_CHANNEL}
                            WHERE c.active=1 AND c.media_type='movie'
                              AND c.genre = ? COLLATE NOCASE
                              AND COALESCE(h.status,'unknown') <> 'bad'
                            LIMIT 80
                            """,
                            (sg,),
                        ).fetchall()
                    )
            for sc in seed_channel_cats[:2]:
                if not sc or ("adult" in norm_text(sc) and not seed_is_adult):
                    continue
                fb_rows.extend(
                    conn.execute(
                        f"""
                        {_SELECT_CHANNEL}
                        WHERE c.active=1 AND c.group_name = ?
                          AND c.media_type='movie'
                          AND COALESCE(h.status,'unknown') <> 'bad'
                        ORDER BY c.priority ASC
                        LIMIT 80
                        """,
                        (sc,),
                    ).fetchall()
                )

            fb_scored: List[Tuple[float, sqlite3.Row, List[str]]] = []
            for fr in fb_rows:
                fid = str(fr["id"] or "").strip()
                if not fid or fid in seen_ids:
                    continue
                seen_ids.add(fid)
                fhost = str(fr["host"] or "").lower()
                if fhost and fhost in dead:
                    continue
                fgrp = str(fr["group_name"] or "")
                if not seed_is_adult and ("adult" in norm_text(fgrp) or "xxx" in norm_text(fgrp)):
                    continue
                f_clean = _similar_clean_key(fr["name"] or "", is_show=False)
                if not f_clean or f_clean in excluded_cleans or f_clean in seen_cand_clean:
                    continue

                fgen_raw = re.sub(r"plus$", "", str(fr["genre"] or "").strip(), flags=re.I).strip()
                fgen_norm = norm_text(fgen_raw)
                score = 0.0
                ftags: List[str] = []
                if fgen_norm and fgen_norm in seed_genre_weights:
                    lbl, w = seed_genre_weights[fgen_norm]
                    score += w + 1.0
                    ftags.append(lbl)
                elif fgen_raw and fgen_raw.lower() in tried_genre_q:
                    score += 1.8
                    ftags.append(fgen_raw)
                if cat_low and norm_text(fgrp) == cat_low:
                    score += 1.2
                    if not ftags:
                        ftags.append(fgen_raw or fgrp)
                fthemes = _similar_theme_keys(str(fr["name"] or ""), "")
                for tk, tl in fthemes.items():
                    if tk in seed_themes:
                        score += 2.4
                        if tl not in ftags:
                            ftags.insert(0, tl)
                if score <= 0.0:
                    continue
                if int(fr["year"] or 0) >= 2020:
                    score += 0.4
                fb_scored.append((score, fr, ftags[:3]))

            fb_scored.sort(key=lambda x: (-x[0], -int(x[1]["year"] or 0), int(x[1]["priority"] or 0)))
            fb_ids = [str(x[1]["id"]) for x in fb_scored[: want_limit * 3]]
            fb_rm_map = get_rich_meta_map([f"vod:{fid}" for fid in fb_ids], path=path) if fb_ids else {}
            for _fsc, fr, ftags in fb_scored:
                if len(results) >= want_limit:
                    break
                f_clean = _similar_clean_key(fr["name"] or "", is_show=False)
                if not f_clean or f_clean in excluded_cleans or f_clean in seen_cand_clean:
                    continue
                seen_cand_clean.add(f_clean)
                ch = _row_to_channel(fr)
                ch["title"] = str(ch.get("name") or "")
                ch["mediaType"] = "movie"
                rm_f = fb_rm_map.get(f"vod:{fr['id']}")
                if rm_f:
                    ch["rating"] = float(rm_f.get("rating") or ch.get("rating") or 0.0)
                    ch["year"] = int(rm_f.get("year") or ch.get("year") or 0)
                    ch["tmdbGenre"] = str(rm_f.get("tmdbGenre") or "")
                    ch["plot"] = str(rm_f.get("plot") or "")[:320]
                    ch["trailerId"] = str(rm_f.get("trailerId") or "")
                    ch["backdrop"] = str(rm_f.get("backdrop") or "")
                ch["sharedTags"] = ftags
                results.append(ch)

        if len(results) < want_limit and extra_shows:
            for ech in extra_shows:
                if len(results) >= want_limit:
                    break
                results.append(ech)

    return results


def find_next_series_episode(
    show_title: str,
    current_ep_title: str = "",
    path: Optional[Path] = None,
    preferred_group: str = "",
    preferred_url: str = "",
) -> Optional[Dict[str, Any]]:
    """Return the next healthy episode for *show_title* after *current_ep_title* using local SQLite."""
    cur_order = _episode_sort_tuple(current_ep_title)
    if cur_order[0] >= 9999:
        return None
    clean_show = _mirror_core_key(show_title, is_episode=True, is_live=False)
    if not clean_show or not db_exists(path):
        return None
    ensure_schema(path)
    dead = set(get_dead_hosts(path))
    dead_vod = get_dead_vod_hosts_by_scope(path)
    dead |= set(dead_vod.get("series") or ()) | set(dead_vod.get("vod") or ())
    words = [w for w in clean_show.split() if w]
    like = (
        "%" + "%".join(_like_escape(w) for w in words[:4]) + "%"
        if words
        else f"%{_like_escape(clean_show)}%"
    )
    pref_prov = provider_label(preferred_url) if preferred_url else ""
    pref_group = norm_text(preferred_group)
    with _connect(path) as conn:
        rows = list(
            conn.execute(
                f"""
                {_SELECT_CHANNEL}
                WHERE c.active=1 AND c.media_type='series'
                  AND c.name_norm LIKE ? ESCAPE '\\'
                ORDER BY c.priority ASC
                LIMIT 500
                """,
                (like,),
            ).fetchall()
        )
    best_row: Optional[sqlite3.Row] = None
    best_key: Optional[Tuple[int, Tuple[int, int], int, int, int]] = None
    for r in rows:
        r_name = str(r["name"] or "")
        r_show = _mirror_core_key(r_name, is_episode=True, is_live=False)
        if r_show != clean_show:
            continue
        ep_ord = _episode_sort_tuple(r_name)
        if ep_ord[0] >= 9999 or ep_ord <= cur_order:
            continue
        host = str(r["host"] or "").lower()
        is_dead = 1 if (host and host in dead) else 0
        if is_dead:
            continue
        r_prov = provider_label(str(r["url"] or ""))
        r_group = norm_text(str(r["group_name"] or ""))
        prov_rank = 0 if (pref_prov and r_prov == pref_prov) else 1
        group_rank = 0 if (pref_group and r_group == pref_group) else 1
        cand_key = (is_dead, ep_ord, prov_rank, group_rank, int(r["priority"] or 0))
        if best_key is None or cand_key < best_key:
            best_key = cand_key
            best_row = r
    if best_row is None:
        return None
    enriched = _channels_with_fallbacks([best_row], path=path)
    return enriched[0] if enriched else None


def get_channels_by_cids(
    cids: Sequence[str], path: Optional[Path] = None, include_fallbacks: bool = True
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
        if include_fallbacks:
            out.extend(_channels_with_fallbacks(rows, path=path))
        else:
            for r in rows:
                ch = _row_to_channel(r)
                ch["groupKey"] = str(r["group_key"] or "")
                ch["fallbacks"] = []
                out.append(ch)
    if not include_fallbacks and out:
        attach_rich_meta_to_channels(out, path=path)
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


_MIRROR_PREFIX_RE = re.compile(r"^[+\-]\s+")
_GENERIC_PROVIDER_LABEL_RE = re.compile(
    r"^(?:www|cdn\d*|cdn-\d+|live|stream\d*|vod\d*|tv|play|app|stmv\d*|video\d*|edge\d*|srv\d*|s\d+)$"
)
_IPV4_HOST_RE = re.compile(r"^\d+(?:\.\d+){3}$")
_MIRROR_TAG_RE = re.compile(
    r"(?:^|\s*)(?:\[(?:l|leg|dub|dual|legendado|dublado|4k|uhd|fhd|hd|sd|dv|hdr|hdr10|dolby|atmos|h265|hevc|3d|cam|ts|hdts|cine|cinema|lancamento|pedidos)\]|\((?:l|leg|dub|dual|legendado|dublado|4k|uhd|fhd|hd|sd|dv|hdr|hdr10|h265|hevc|3d|cam|ts|hdts|cine|cinema|lancamento|pedidos)\))",
    re.IGNORECASE,
)
_LIVE_QUAL_TOKEN_RE = re.compile(r"\b(?:uhd|fhd|hd|sd|4k|h265|hevc|60fps)\b", re.IGNORECASE)
_VOD_QUAL_TOKEN_RE = re.compile(r"\b(?:uhd|fhd|4k|hdr10?|dv|dolby|atmos|h265|hevc|3d)\b", re.IGNORECASE)
_VOD_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def _strip_mirror_prefix(nn: str) -> str:
    return _MIRROR_PREFIX_RE.sub("", nn).strip()


def provider_label(url: str) -> str:
    """Return a concise readable server/provider label extracted from a stream URL host."""
    host, _ = _host_port(url or "")
    if not host:
        return ""
    if ":" in host or _IPV4_HOST_RE.match(host):
        return host
    parts = [p for p in host.split(".") if p]
    if not parts:
        return host
    if len(parts) >= 3 and _GENERIC_PROVIDER_LABEL_RE.match(parts[0]):
        return parts[1]
    return parts[0]


def _canonical_poster_key(logo: str) -> str:
    """Normalize a VOD poster URL (especially TMDB size variants) for identity matching."""
    raw = str(logo or "").strip()
    if not raw:
        return ""
    low = raw.split("?", 1)[0].split("#", 1)[0].lower()
    if not low:
        return ""
    m_tmdb = re.search(r"/t/p/[^/]+/([^/]+)$", low)
    if m_tmdb:
        return "tmdb:" + m_tmdb.group(1)
    if "play-lh.googleusercontent.com" in low:
        return ""
    m_file = re.search(r"/([^/]+\.(?:jpg|jpeg|png|webp))$", low)
    if m_file:
        stem = m_file.group(1).rsplit(".", 1)[0]
        if len(stem) >= 10:
            return "img:" + m_file.group(1)
    return ""


def _vod_title_has_bang(name: str) -> bool:
    """Return True when title carries an explicit exclamation marker outside tags."""
    clean = re.sub(r"\[[^\]]*\]", " ", str(name or ""))
    clean = re.sub(r"\([^)]*\)", " ", clean)
    return "!" in clean


def _mirror_core_key(name: str, is_episode: bool, is_live: bool) -> str:
    """Build punctuation-agnostic comparison key for cross-provider mirror matching."""
    raw = (series_show_key(name) or name) if is_episode else name
    clean = _strip_mirror_prefix(norm_text(raw or ""))
    clean = _MIRROR_TAG_RE.sub(" ", clean)
    clean_alnum = _SEARCH_NON_ALNUM_RE.sub(" ", clean).strip()
    if is_live:
        stripped = _LIVE_QUAL_TOKEN_RE.sub(" ", clean_alnum)
        clean_alnum = " ".join(stripped.split()) or clean_alnum
    elif not is_episode:
        stripped = _VOD_QUAL_TOKEN_RE.sub(" ", clean_alnum)
        clean_alnum = " ".join(stripped.split()) or clean_alnum
    return clean_alnum


def find_item_mirrors(
    title: str,
    *,
    url: str = "",
    cid: str = "",
    kind: str = "",
    limit: int = 16,
    path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Find cross-provider mirror streams for the same episode, movie, or live channel.

    Uses punctuation-agnostic normalization so titles like
    '- My Hero Academia: Vigilantes S01E02 - Take off' match
    'My Hero Academia Vigilantes S01E02' across different providers/categories
    while excluding dead or quarantined hosts.
    """
    if not db_exists(path):
        return []
    ensure_schema(path)
    cur_url = (url or "").strip()
    cur_cid = (cid or "").strip()
    raw_title = (title or "").strip()
    req_kind = (kind or "").strip().lower()

    seed_row: Optional[Dict[str, Any]] = None
    if cur_cid or cur_url:
        seed = (
            get_channels_by_cids([cur_cid], include_fallbacks=False, path=path)
            if cur_cid
            else get_channels_by_urls([cur_url], path=path)
        )
        if seed:
            seed_row = seed[0]
            if not raw_title:
                raw_title = str(seed_row.get("name") or "").strip()
            if not req_kind:
                req_kind = str(seed_row.get("kind") or "").strip().lower()
    if not raw_title:
        return []

    is_live = req_kind == "live"
    ep_tuple = (9999, 9999) if is_live else _episode_sort_tuple(raw_title)
    is_episode = ep_tuple != (9999, 9999)
    target_key = _mirror_core_key(raw_title, is_episode=is_episode, is_live=is_live)
    target_no_year = " ".join(_VOD_YEAR_RE.sub(" ", target_key).split())
    words = [w for w in target_key.split() if w]
    if not words:
        return []
    words_no_year = [w for w in target_no_year.split() if w] if (not is_episode and not is_live and target_no_year) else []

    base_prefixes_set: set = set()
    for wlist in (words, words_no_year):
        if not wlist:
            continue
        if len(wlist) >= 2:
            w0, w1 = wlist[0], wlist[1]
            for sep in (" ", ": ", ". ", "-", ":", ""):
                base_prefixes_set.add(f"{w0}{sep}{w1}")
        else:
            base_prefixes_set.add(wlist[0])
    search_prefixes = sorted(
        {p for bp in base_prefixes_set for p in (bp, f"- {bp}", f"+ {bp}") if p}
    )

    # Exact + punctuation/tag prefix probes avoid LIMIT 300 starvation when a common
    # prefix like "a noiva" precedes hundreds of unrelated "a noiva do ..." rows
    # (note '!' ASCII 33 sorts after ' ' ASCII 32 in SQLite index ranges).
    tight_bases: set = set()
    if target_no_year:
        tight_bases.add(target_no_year)
    if target_key and target_key != target_no_year:
        tight_bases.add(target_key)
    lead_prefixes = ("", "- ", "+ ", "[4k] ", "[l] ")
    exact_names = sorted({f"{ld}{tb}" for ld in lead_prefixes for tb in tight_bases if tb})
    tight_ranges: set = set()
    for tb in tight_bases:
        if not tb:
            continue
        for ld in lead_prefixes:
            for suf in ("!", ":", "?", ".", " (", " [", " 4k", " uhd", " fhd", " hd", " dub", " leg", " 19", " 20"):
                tight_ranges.add(f"{ld}{tb}{suf}")

    dead_hosts = get_dead_hosts(path)
    dead_vod_hosts = get_dead_vod_hosts_by_scope(path)
    h_clauses, h_params = _host_visibility_clauses(dead_hosts, dead_vod_hosts)
    base_clauses = ["c.active=1", "COALESCE(h.status,'unknown') <> 'bad'"] + h_clauses
    base_params: List[Any] = list(h_params)
    if is_episode or req_kind == "vod":
        base_clauses.append("c.kind='vod'")
    elif is_live:
        base_clauses.append("c.kind='live'")

    if is_episode:
        _s_num, e_num = ep_tuple
        ep_pats = sorted(
            {
                f"%e{e_num:02d}%",
                f"%x{e_num:02d}%",
                f"%e{e_num}%",
                f"%x{e_num}%",
                f"% {e_num:02d}%",
                f"% {e_num}%",
            }
        )
        base_clauses.append(
            "(" + " OR ".join("c.name_norm LIKE ? ESCAPE '\\'" for _ in ep_pats) + ")"
        )
        base_params.extend(ep_pats)

    where_base = " AND ".join(base_clauses)
    sel_sql = _SELECT_CHANNEL.replace(
        "FROM channels c",
        "FROM channels c INDEXED BY idx_channels_active_name_norm",
        1,
    )

    rows_by_id: Dict[str, sqlite3.Row] = {}
    with _connect(path) as conn:
        if exact_names:
            placeholders = ",".join("?" for _ in exact_names)
            ex_rows = conn.execute(
                f"""
                {sel_sql}
                WHERE {where_base}
                  AND c.name_norm IN ({placeholders})
                LIMIT 100
                """,
                base_params + exact_names,
            ).fetchall()
            for r in ex_rows:
                rid = str(r["id"] or "")
                if rid and rid not in rows_by_id:
                    rows_by_id[rid] = r

        for tpref in sorted(tight_ranges):
            thi = _prefix_upper_bound(tpref)
            if not thi:
                continue
            trows = conn.execute(
                f"""
                {sel_sql}
                WHERE {where_base}
                  AND c.name_norm >= ? AND c.name_norm < ?
                LIMIT 80
                """,
                base_params + [tpref, thi],
            ).fetchall()
            for r in trows:
                rid = str(r["id"] or "")
                if rid and rid not in rows_by_id:
                    rows_by_id[rid] = r

        for pref in search_prefixes:
            hi = _prefix_upper_bound(pref)
            if not hi:
                continue
            rows = conn.execute(
                f"""
                {sel_sql}
                WHERE {where_base}
                  AND c.name_norm >= ? AND c.name_norm < ?
                LIMIT 300
                """,
                base_params + [pref, hi],
            ).fetchall()
            for r in rows:
                rid = str(r["id"] or "")
                if rid and rid not in rows_by_id:
                    rows_by_id[rid] = r
            if len(rows_by_id) >= 500:
                break

    if not rows_by_id:
        return []

    target_years = _VOD_YEAR_RE.findall(target_key)
    seed_year = int((seed_row or {}).get("year") or 0) or (int(target_years[-1]) if target_years else 0)
    seed_poster = _canonical_poster_key(str((seed_row or {}).get("logo") or ""))
    seed_bang = _vod_title_has_bang(str((seed_row or {}).get("name") or raw_title))
    seed_qual = str((seed_row or {}).get("quality") or "").upper()
    if not seed_qual and "4k" in norm_text(raw_title):
        seed_qual = "4K"

    poster_years: Dict[str, set] = {}
    poster_bangs: Dict[str, set] = {}
    host_bangs: Dict[str, set] = {}
    if not is_episode and not is_live:
        for row in rows_by_id.values():
            cname = str(row["name"] or "")
            ckind = str(row["kind"] or "live").lower()
            if ckind == "live" or _episode_sort_tuple(cname) != (9999, 9999):
                continue
            ckey = _mirror_core_key(cname, is_episode=False, is_live=False)
            c_no_year = " ".join(_VOD_YEAR_RE.sub(" ", ckey).split())
            if not c_no_year or c_no_year != target_no_year:
                continue
            r_host = _host_port(str(row["url"] or ""))[0] or "unknown"
            r_bang = _vod_title_has_bang(cname)
            host_bangs.setdefault(r_host, set()).add(r_bang)
            r_poster = _canonical_poster_key(str(row["logo"] or ""))
            if r_poster:
                poster_bangs.setdefault(r_poster, set()).add(r_bang)
                ry_val = int(row["year"] or 0) if "year" in row.keys() else 0
                if not ry_val:
                    ry_list = _VOD_YEAR_RE.findall(norm_text(cname))
                    ry_val = int(ry_list[-1]) if ry_list else 0
                if ry_val > 0:
                    poster_years.setdefault(r_poster, set()).add(ry_val)
        if not seed_year and seed_poster:
            py_set = poster_years.get(seed_poster)
            if py_set and len(py_set) == 1:
                seed_year = next(iter(py_set))
    any_host_has_both_bangs = any(len(bs) > 1 for bs in host_bangs.values())

    def _effective_vod_year(row: sqlite3.Row, cname: str, r_poster: str) -> int:
        ry_val = int(row["year"] or 0) if "year" in row.keys() else 0
        if not ry_val:
            ry_list = _VOD_YEAR_RE.findall(norm_text(cname))
            ry_val = int(ry_list[-1]) if ry_list else 0
        if not ry_val and r_poster:
            py_set = poster_years.get(r_poster)
            if py_set and len(py_set) == 1:
                ry_val = next(iter(py_set))
        return ry_val

    def _matches_row(row: sqlite3.Row) -> bool:
        cname = str(row["name"] or "")
        ckind = str(row["kind"] or "live").lower()
        if is_episode:
            if ckind != "vod":
                return False
            if _episode_sort_tuple(cname) != ep_tuple:
                return False
            return _mirror_core_key(cname, is_episode=True, is_live=False) == target_key
        if is_live:
            if ckind != "live":
                return False
            return _mirror_core_key(cname, is_episode=False, is_live=True) == target_key
        if ckind == "live":
            return False
        if _episode_sort_tuple(cname) != (9999, 9999):
            return False
        ckey = _mirror_core_key(cname, is_episode=False, is_live=False)
        c_no_year = " ".join(_VOD_YEAR_RE.sub(" ", ckey).split())
        if ckey != target_key:
            if not c_no_year or c_no_year != target_no_year:
                return False
            c_years = _VOD_YEAR_RE.findall(ckey)
            if target_years and c_years and target_years[-1] != c_years[-1]:
                return False
        r_poster = _canonical_poster_key(str(row["logo"] or ""))
        r_year = _effective_vod_year(row, cname, r_poster)
        if seed_year > 0 and r_year > 0 and abs(seed_year - r_year) > 1:
            return False
        if any_host_has_both_bangs:
            r_bang = _vod_title_has_bang(cname)
            if r_bang != seed_bang and not (seed_poster and r_poster == seed_poster):
                if not (r_poster and seed_bang in poster_bangs.get(r_poster, set())):
                    return False
        return True

    health_rank = {"ok": 0, "unknown": 1, "unstable": 2, "bad": 3}
    buckets: Dict[Tuple[str, ...], Tuple[Tuple[int, ...], sqlite3.Row]] = {}
    for row in rows_by_id.values():
        if not _matches_row(row):
            continue
        r_url = str(row["url"] or "").strip()
        r_cid = str(row["id"] or "").strip()
        r_host = _host_port(r_url)[0] or "unknown"
        r_group = norm_text(str(row["group_name"] or "outros"))
        is_cur = bool((cur_cid and r_cid == cur_cid) or (cur_url and r_url == cur_url))
        r_name = str(row["name"] or "")
        has_tag = 1 if _MIRROR_TAG_RE.search(r_name) else 0
        r_qual = str(row["quality"] or "").upper()
        qual_mismatch = 0 if (not seed_qual or r_qual == seed_qual) else 1
        r_poster = _canonical_poster_key(str(row["logo"] or "")) if (not is_episode and not is_live) else ""
        r_year = _effective_vod_year(row, r_name, r_poster) if (not is_episode and not is_live) else (
            int(row["year"] or 0) if "year" in row.keys() else 0
        )
        year_mismatch = 0 if (not seed_year or not r_year or abs(r_year - seed_year) <= 1) else 1
        poster_mismatch = 0 if (not seed_poster or not r_poster or r_poster == seed_poster) else 1
        bang_mismatch = 0 if (is_episode or is_live or _vod_title_has_bang(r_name) == seed_bang) else 1
        rank = (
            0 if is_cur else 1,
            health_rank.get(str(row["health"] or "unknown").lower(), 1),
            year_mismatch,
            bang_mismatch,
            poster_mismatch,
            qual_mismatch,
            has_tag,
            int(row["priority"] or 0),
            r_name.lower(),
        )
        bkey: Tuple[str, ...] = (r_host, r_group, r_poster) if (not is_episode and not is_live and r_poster) else (r_host, r_group)
        prev = buckets.get(bkey)
        if prev is None or rank < prev[0]:
            buckets[bkey] = (rank, row)

    if not buckets:
        return []

    ordered = sorted(
        buckets.values(),
        key=lambda item: (
            item[0],
            provider_label(str(item[1]["url"] or "")),
            str(item[1]["group_name"] or "").lower(),
        ),
    )
    cap = max(1, min(int(limit or 16), 40))
    chosen_rows = [item[1] for item in ordered[:cap]]
    hydrated = _channels_with_fallbacks(chosen_rows, path=path)
    out: List[Dict[str, Any]] = []
    seen_urls: set = set()
    for ch in hydrated:
        cu = str(ch.get("url") or "").strip()
        if not cu or cu in seen_urls:
            continue
        seen_urls.add(cu)
        c_id = str(ch.get("id") or "").strip()
        ch["host"] = _host_port(cu)[0]
        ch["provider"] = provider_label(cu)
        ch["isCurrent"] = bool((cur_cid and c_id == cur_cid) or (cur_url and cu == cur_url))
        out.append(ch)
    return out


def find_mirrors_by_names(
    names: Sequence[str], path: Optional[Path] = None
) -> Dict[str, Dict[str, Any]]:
    """Fast batched lookup of healthy channels/VODs matching normalized names (including +/- prefixes)."""
    norms = sorted({norm_text(n) for n in names if norm_text(n)})
    if not norms or not db_exists(path):
        return {}
    ensure_schema(path)
    req_by_clean: Dict[str, set] = {}
    query_norms_set: set = set()
    for nn in norms:
        clean = _strip_mirror_prefix(nn) or nn
        req_by_clean.setdefault(clean, set()).update((nn, clean))
        query_norms_set.update((nn, clean, f"- {clean}", f"+ {clean}"))
    query_norms = sorted(q for q in query_norms_set if q)

    dead_hosts = get_dead_hosts(path)
    dead_vod_hosts = get_dead_vod_hosts_by_scope(path)
    h_clauses, h_params = _host_visibility_clauses(dead_hosts, dead_vod_hosts)
    host_excl = (" AND " + " AND ".join(h_clauses)) if h_clauses else ""
    rows_by_norm: Dict[str, sqlite3.Row] = {}
    with _connect(path) as conn:
        for start in range(0, len(query_norms), 200):
            chunk = query_norms[start : start + 200]
            rows = conn.execute(
                f"""
                {_SELECT_CHANNEL.replace('FROM channels c', 'FROM channels c INDEXED BY idx_channels_active_name_norm', 1)}
                WHERE c.active=1
                  AND COALESCE(h.status,'unknown') <> 'bad'
                  {host_excl}
                  AND c.name_norm IN ({','.join('?' for _ in chunk)})
                ORDER BY
                  CASE COALESCE(h.status,'unknown') WHEN 'ok' THEN 0 WHEN 'unknown' THEN 1 ELSE 2 END,
                  c.priority ASC,
                  CASE c.kind WHEN 'live' THEN 0 ELSE 1 END
                """,
                h_params + chunk,
            ).fetchall()
            for r in rows:
                nn = str(r["name_norm"] or "")
                if nn and nn not in rows_by_norm:
                    rows_by_norm[nn] = r
    if not rows_by_norm:
        return {}
    hydrated = _channels_with_fallbacks(list(rows_by_norm.values()), path=path)
    health_rank = {"ok": 0, "unknown": 1, "unstable": 2, "bad": 3}
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for ch in hydrated:
        nn = norm_text(ch.get("name") or "")
        clean = _strip_mirror_prefix(nn) or nn
        if clean:
            buckets.setdefault(clean, []).append(ch)

    out: Dict[str, Dict[str, Any]] = {}
    for clean_nn, bucket in buckets.items():
        # Prefer healthy streams, then exact unprefixed titles over "- "/"+ " panel variants, then priority/kind.
        bucket.sort(
            key=lambda ch: (
                health_rank.get(str(ch.get("health") or "unknown").lower(), 1),
                0 if norm_text(ch.get("name") or "") == clean_nn else 1,
                int(ch.get("priority") or 0),
                0 if ch.get("kind") == "live" else 1,
            )
        )
        primary = bucket[0]
        seen_urls = {str(primary.get("url") or "").strip()}
        merged_fbs = list(primary.get("fallbacks") or [])
        for fb in merged_fbs:
            fb_u = str(fb.get("url") or "").strip()
            if fb_u:
                seen_urls.add(fb_u)
        for extra in bucket[1:]:
            extra_u = str(extra.get("url") or "").strip()
            if extra_u and extra_u not in seen_urls:
                seen_urls.add(extra_u)
                merged_fbs.append({
                    "id": extra.get("id") or "",
                    "url": extra_u,
                    "quality": extra.get("quality") or "Auto",
                    "health": extra.get("health") or "unknown",
                    "priority": int(extra.get("priority") or 0),
                })
            for fb in (extra.get("fallbacks") or []):
                fb_u = str(fb.get("url") or "").strip()
                if fb_u and fb_u not in seen_urls:
                    seen_urls.add(fb_u)
                    merged_fbs.append(fb)
        if merged_fbs:
            primary["fallbacks"] = merged_fbs
        keys = set(req_by_clean.get(clean_nn, ()))
        keys.add(clean_nn)
        keys.add(norm_text(primary.get("name") or ""))
        for k in keys:
            if k and k not in out:
                out[k] = primary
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
    ensure_schema(path)
    with _connect(path) as conn:
        conn.execute("DELETE FROM channel_health")
        conn.execute("DELETE FROM host_health")
        conn.commit()
    with _HOST_LOCK:
        _HOST_CACHE.clear()
        _HOST_FAIL_STREAK.clear()
        _HOST_SAMPLE_VERIFIED_AT.clear()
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
