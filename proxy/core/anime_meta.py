"""Zero-IPTV-load Anime metadata enricher backed by AniList GraphQL.

Populates ``rich_meta`` in ``catalog_db`` with stars/ratings, PT-BR sub-genres
(including themes like Aventura, Fantasia, Dungeon, Isekai, Magia), episode
counts, years, YouTube trailers, backdrops, and PT-BR synopses using public
AniList GraphQL batches — never touching upstream IPTV servers.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ANILIST_URL = "https://graphql.anilist.co"
_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"

_GENRE_PT: Dict[str, str] = {
    "action": "Ação",
    "adventure": "Aventura",
    "comedy": "Comédia",
    "drama": "Drama",
    "ecchi": "Ecchi",
    "fantasy": "Fantasia",
    "horror": "Terror",
    "mahou shoujo": "Mahou Shoujo",
    "mecha": "Mecha",
    "music": "Musical",
    "mystery": "Mistério",
    "psychological": "Psicológico",
    "romance": "Romance",
    "sci-fi": "Ficção",
    "slice of life": "Slice of Life",
    "sports": "Esportes",
    "supernatural": "Sobrenatural",
    "thriller": "Suspense",
}

_TAG_PT: Dict[str, str] = {
    "dungeon": "Dungeon",
    "isekai": "Isekai",
    "reincarnation": "Isekai",
    "video games": "Games / RPG",
    "virtual world": "Games / RPG",
    "magic": "Magia",
    "swordplay": "Espadachim",
    "martial arts": "Artes Marciais",
    "dark fantasy": "Fantasia Sombria",
    "survival": "Sobrevivência",
    "post-apocalyptic": "Pós-Apocalíptico",
    "demons": "Demônios",
    "super power": "Superpoderes",
    "shounen": "Shounen",
    "seinen": "Seinen",
    "school": "Escolar",
    "time manipulation": "Viagem no Tempo",
}

_ANIME_CAT_RE = re.compile(r"(?:anime|crunch)", re.I)
_LEAD_SYMBOL_RE = re.compile(r"^[\-\+\*\s•]+")
_TRAIL_TAGS_RE = re.compile(
    r"(?:\s*[\[(](?:dublado|legendado|dual|leg|dub|4k|uhd|fhd|hd|sd|h\.?265|hevc|tv|ova)[\])]"
    r"|\s+\b(?:dublado|legendado|temporada\s*\d+|season\s*\d+)\b)+$",
    re.I,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_SPACE_RE = re.compile(r"\s+")
_SEP_MARK = " ||| "

_WORKER_LOCK = threading.Lock()
_PENDING_TITLES: List[str] = []
_PENDING_SET: set = set()
_SEEN_THIS_RUN: set = set()
_WORKER_THREAD: Optional[threading.Thread] = None
_BOOT_STARTED = False


def is_anime_category(category: str) -> bool:
    """Return True when a playlist category name represents an Anime catalog."""
    return bool(_ANIME_CAT_RE.search(str(category or "")))


def clean_anime_query_title(title: str) -> str:
    """Normalize IPTV show title for accurate AniList matching."""
    txt = _LEAD_SYMBOL_RE.sub("", str(title or "").strip())
    txt = _TRAIL_TAGS_RE.sub("", txt).strip()
    low = txt.lower()
    if low.startswith("rezero ") or low == "rezero":
        txt = "Re:Zero" + txt[6:]
    txt = re.sub(r"\s+classico$", "", txt, flags=re.I)
    return _MULTI_SPACE_RE.sub(" ", txt).strip(" -:|")


def _pt_fallback_candidates(titles: Sequence[str]) -> List[str]:
    """Produce English fallback queries for Portuguese/adapted titles."""
    seeded: List[str] = []
    need_tx_idx: List[int] = []
    for idx, t in enumerate(titles):
        low = t.lower()
        if "cavaleiros do zod" in low:
            fixed = re.sub(r"(?:os\s+)?cavaleiros do zod[ií]aco", "Saint Seiya", t, flags=re.I)
            seeded.append(fixed)
        else:
            seeded.append(t)
            # Only spend a translate call when title looks Portuguese or has accents/articles.
            if any(ch in low for ch in "áéíóúãõçêôâ") or re.search(
                r"\b(?:di[aá]rios?|ilha|miss[aã]o|fam[ií]lia|reino|sombras|mundo|vida|cavaleiro|mago|her[oó]i)\b",
                low,
            ):
                need_tx_idx.append(idx)
    if need_tx_idx:
        to_tx = [seeded[i] for i in need_tx_idx]
        translated = _translate_batch(to_tx, sl="auto", tl="en")
        for i, tr in zip(need_tx_idx, translated):
            if tr and tr.strip():
                seeded[i] = tr.strip()
    return seeded


def _translate_batch(texts: Sequence[str], sl: str = "en", tl: str = "pt") -> List[str]:
    """Best-effort batch translation via Google GTX endpoint; falls back cleanly to inputs."""
    items = [str(t or "").strip() for t in texts]
    if not items:
        return []
    out = list(items)
    joined = f"\n{_SEP_MARK.strip()}\n".join(items)
    if len(joined) > 4200:
        # Split long batches into chunks of 4 so URLs stay short.
        merged: List[str] = []
        for s in range(0, len(items), 4):
            merged.extend(_translate_batch(items[s:s + 4], sl=sl, tl=tl))
        return merged
    url = (
        f"{_TRANSLATE_URL}?client=gtx&sl={urllib.parse.quote(sl)}"
        f"&tl={urllib.parse.quote(tl)}&dt=t&q={urllib.parse.quote(joined)}"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        translated = "".join(seg[0] for seg in (payload[0] or []) if seg and seg[0])
        parts = [p.strip() for p in re.split(r"\n?\s*\|\|\|\s*\n?", translated)]
        if len(parts) == len(items):
            return [p or orig for p, orig in zip(parts, items)]
    except Exception:
        pass
    return out


def _strip_description(desc: str) -> str:
    txt = _HTML_TAG_RE.sub(" ", str(desc or ""))
    txt = re.sub(r"\(Source:[^)]+\)", "", txt, flags=re.I)
    txt = _MULTI_SPACE_RE.sub(" ", txt).strip()
    return txt[:650]


def _normalize_anilist_genres(genres: Sequence[str], tags: Sequence[Dict[str, Any]]) -> str:
    picked: List[str] = []
    seen: set = set()

    def _add(label: str) -> None:
        clean = str(label or "").strip()
        kl = clean.lower()
        if clean and kl not in seen:
            seen.add(kl)
            picked.append(clean)

    for g in genres or ():
        gl = str(g or "").strip().lower()
        _add(_GENRE_PT.get(gl, str(g or "").strip()))
    for tg in tags or ():
        if not isinstance(tg, dict):
            continue
        rank = int(tg.get("rank") or 0)
        nm = str(tg.get("name") or "").strip().lower()
        mapped = _TAG_PT.get(nm)
        if mapped and (rank >= 55 or nm in ("dungeon", "isekai")):
            _add(mapped)
        if len(picked) >= 7:
            break
    return " / ".join(picked[:7])


def _titles_roughly_match(query_title: str, media: Dict[str, Any]) -> bool:
    """Reject completely unrelated SEARCH_MATCH guesses while tolerating subtitles/aliases."""
    from core import catalog_db

    qnorm = catalog_db.norm_text(query_title)
    if not qnorm:
        return False
    qwords = {w for w in qnorm.split() if len(w) >= 3}
    if not qwords:
        return True
    tmap = media.get("title") or {}
    cands = [tmap.get("english") or "", tmap.get("romaji") or "", tmap.get("native") or ""]
    cands.extend(media.get("synonyms") or ())
    for cand in cands:
        cnorm = catalog_db.norm_text(str(cand or ""))
        if not cnorm:
            continue
        if qnorm in cnorm or cnorm in qnorm:
            return True
        cwords = {w for w in cnorm.split() if len(w) >= 3}
        if qwords & cwords:
            return True
    # Translated PT->EN queries may share fewer words with romaji if english matched loosely; allow if close first letter/score
    return False


def _query_anilist_page_batch(queries: Sequence[str], timeout: float = 8.0) -> List[Optional[Dict[str, Any]]]:
    """Run one AniList GraphQL batch query using safe Page aliases."""
    if not queries:
        return []
    aliases = []
    for idx, q in enumerate(queries):
        aliases.append(
            f"q{idx}: Page(page: 1, perPage: 1) {{ "
            f"media(search: {json.dumps(q)}, type: ANIME, sort: SEARCH_MATCH) {{ "
            f"id title {{ romaji english native }} synonyms averageScore seasonYear episodes "
            f"genres tags {{ name rank }} description(asHtml: false) "
            f"trailer {{ id site }} bannerImage coverImage {{ large extraLarge }} "
            f"}} }}"
        )
    body = json.dumps({"query": "query {\n" + "\n".join(aliases) + "\n}"}).encode("utf-8")
    req = urllib.request.Request(
        ANILIST_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "MeuTV/2.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore")).get("data") or {}
    results: List[Optional[Dict[str, Any]]] = []
    for idx, q in enumerate(queries):
        arr = (data.get(f"q{idx}") or {}).get("media") or []
        media = arr[0] if arr and isinstance(arr[0], dict) else None
        if media and _titles_roughly_match(q, media):
            results.append(media)
        else:
            results.append(None)
    return results


def fetch_anilist_metadata_batch(
    titles: Sequence[str],
    translate_plots: bool = True,
) -> Dict[str, Optional[Dict[str, Any]]]:
    """Fetch normalized rich metadata dicts keyed by original input title."""
    cleaned = [clean_anime_query_title(t) for t in titles]
    if not cleaned:
        return {}
    raw_hits = _query_anilist_page_batch(cleaned)
    miss_indices = [i for i, m in enumerate(raw_hits) if m is None and cleaned[i]]
    if miss_indices:
        fb_queries = _pt_fallback_candidates([cleaned[i] for i in miss_indices])
        retry_indices = [
            idx for idx, fb in zip(miss_indices, fb_queries)
            if fb and fb.lower() != cleaned[idx].lower()
        ]
        if retry_indices:
            fb_map = {idx: fb for idx, fb in zip(miss_indices, fb_queries)}
            fb_hits = _query_anilist_page_batch([fb_map[idx] for idx in retry_indices])
            for idx, m in zip(retry_indices, fb_hits):
                if m is not None:
                    raw_hits[idx] = m

    # Batch-translate missing/English descriptions into Portuguese cleanly
    raw_descs: List[str] = []
    desc_indices: List[int] = []
    for i, m in enumerate(raw_hits):
        if m is None:
            continue
        d = _strip_description(m.get("description") or "")
        if d:
            raw_descs.append(d)
            desc_indices.append(i)
    pt_descs: Dict[int, str] = {}
    if raw_descs:
        translated = _translate_batch(raw_descs, sl="en", tl="pt") if translate_plots else raw_descs
        for i, d_txt in zip(desc_indices, translated):
            pt_descs[i] = d_txt

    out: Dict[str, Optional[Dict[str, Any]]] = {}
    for i, orig_title in enumerate(titles):
        m = raw_hits[i]
        if m is None:
            out[orig_title] = None
            continue
        avg = float(m.get("averageScore") or 0)
        rating = round(avg / 10.0, 1) if avg > 0 else 0.0
        yr = int(m.get("seasonYear") or 0)
        eps_cnt = int(m.get("episodes") or 0)
        tr = m.get("trailer") or {}
        trailer_id = str(tr.get("id") or "").strip() if str(tr.get("site") or "").lower() == "youtube" else ""
        cov = m.get("coverImage") or {}
        cover_url = str(cov.get("large") or cov.get("extraLarge") or "").strip()
        bdrop_url = str(m.get("bannerImage") or cov.get("extraLarge") or cover_url).strip()
        t_obj = m.get("title") or {}
        best_title = str(t_obj.get("english") or t_obj.get("romaji") or orig_title).strip()
        out[orig_title] = {
            "title": best_title,
            "plot": pt_descs.get(i, ""),
            "genre": _normalize_anilist_genres(m.get("genres") or [], m.get("tags") or []),
            "year": yr if yr >= 1960 else 0,
            "rating": rating,
            "episodes_count": eps_cnt if eps_cnt > 0 else 0,
            "trailer_id": trailer_id,
            "backdrop": bdrop_url,
            "cover": cover_url,
            "tmdb_id": f"anilist:{m.get('id') or 0}",
        }
    return out


def _persist_batch(
    titles: Sequence[str],
    path: Optional[Path] = None,
    translate_plots: bool = True,
) -> int:
    from core import catalog_db

    if not titles or not catalog_db.db_exists(path):
        return 0
    results = fetch_anilist_metadata_batch(titles, translate_plots=translate_plots)
    entries: List[Dict[str, Any]] = []
    for t in titles:
        sk = catalog_db.rich_meta_show_key(t)
        if not sk:
            continue
        meta = results.get(t)
        if meta is None:
            entries.append({
                "key": sk,
                "kind": "series_info",
                "title": clean_anime_query_title(t) or t,
                "tmdb_id": "anilist:miss",
            })
            continue
        entries.append({
            "key": sk,
            "kind": "series_info",
            "title": meta.get("title") or t,
            "plot": meta.get("plot") or "",
            "genre": meta.get("genre") or "",
            "year": int(meta.get("year") or 0),
            "rating": float(meta.get("rating") or 0.0),
            "episodes_count": int(meta.get("episodes_count") or 0),
            "trailer_id": meta.get("trailer_id") or "",
            "backdrop": meta.get("backdrop") or "",
            "cover": meta.get("cover") or "",
            "tmdb_id": meta.get("tmdb_id") or "",
        })
    if not entries:
        return 0
    written = catalog_db.upsert_rich_meta_batch(entries, path=path, preserve_existing=True)
    if written > 0:
        catalog_db.invalidate_facets_cache()
    return written


def ensure_anime_show_meta(
    show_title: str,
    path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Synchronously enrich one anime show via AniList if rich_meta lacks details."""
    from core import catalog_db

    sk = catalog_db.rich_meta_show_key(show_title)
    if not sk or not catalog_db.db_exists(path):
        return None
    existing = catalog_db.get_rich_meta_map([sk], path=path).get(sk)
    if existing and existing.get("plot") and existing.get("rating"):
        return existing
    if existing and existing.get("tmdbId") == "anilist:miss":
        return existing
    try:
        _persist_batch([show_title], path=path, translate_plots=True)
    except Exception:
        return existing
    return catalog_db.get_rich_meta_map([sk], path=path).get(sk)


def _run_worker(path: Optional[Path] = None) -> None:
    global _WORKER_THREAD
    while True:
        batch: List[str] = []
        with _WORKER_LOCK:
            while _PENDING_TITLES and len(batch) < 10:
                sk, t = _PENDING_TITLES.pop(0)
                _PENDING_SET.discard(sk)
                batch.append(t)
            if not batch:
                _WORKER_THREAD = None
                return
        try:
            _persist_batch(batch, path=path, translate_plots=True)
        except urllib.error.HTTPError as he:
            if he.code == 429:
                time.sleep(8.0)
        except Exception:
            pass
        time.sleep(0.95)


def schedule_anime_enrichment(
    shows: Sequence[Dict[str, Any]],
    path: Optional[Path] = None,
) -> int:
    """Queue anime shows missing rich metadata for zero-IPTV background AniList sync."""
    if not shows or "unittest" in sys.modules:
        return 0
    from core import catalog_db

    candidates: List[Tuple[str, str]] = []
    for s in shows:
        title = str((s.get("title") if isinstance(s, dict) else s) or "").strip()
        if not title:
            continue
        sk = catalog_db.rich_meta_show_key(title)
        if not sk:
            continue
        # Only queue when missing rating, genre, plot or episodesCount.
        if (
            isinstance(s, dict)
            and float(s.get("rating") or 0) > 0
            and s.get("tmdbGenre")
            and s.get("plot")
        ):
            continue
        candidates.append((title, sk))
    if not candidates:
        return 0

    existing = catalog_db.get_rich_meta_map([sk for _, sk in candidates], path=path)
    queued = 0
    global _WORKER_THREAD
    with _WORKER_LOCK:
        for title, sk in candidates:
            if sk in _SEEN_THIS_RUN:
                continue
            row = existing.get(sk)
            if row and (
                row.get("tmdbId") == "anilist:miss"
                or (float(row.get("rating") or 0) > 0 and row.get("plot") and row.get("tmdbGenre"))
            ):
                _SEEN_THIS_RUN.add(sk)
                continue
            _SEEN_THIS_RUN.add(sk)
            if sk not in _PENDING_SET:
                _PENDING_SET.add(sk)
                _PENDING_TITLES.append((sk, title))
                queued += 1
        if queued and (_WORKER_THREAD is None or not _WORKER_THREAD.is_alive()):
            _WORKER_THREAD = threading.Thread(target=_run_worker, args=(path,), daemon=True)
            _WORKER_THREAD.start()
    return queued


def start_background_anime_warmup(path: Optional[Path] = None, delay_sec: float = 4.0) -> None:
    """Warm AniList metadata for all anime categories in catalog_db shortly after boot."""
    global _BOOT_STARTED
    if "unittest" in sys.modules or _BOOT_STARTED:
        return
    _BOOT_STARTED = True

    def _boot() -> None:
        time.sleep(max(0.0, delay_sec))
        try:
            from core import catalog_db

            if not catalog_db.db_exists(path):
                return
            with catalog_db._connect(path) as conn:
                rows = conn.execute(
                    "SELECT DISTINCT group_name FROM channels "
                    "WHERE active=1 AND (LOWER(group_name) LIKE '%anime%' OR LOWER(group_name) LIKE '%crunch%')"
                ).fetchall()
            cats = [str(r[0]) for r in rows if r and r[0]]
            all_shows: List[Dict[str, Any]] = []
            for cat in cats:
                res = catalog_db.list_series(cat, path=path)
                all_shows.extend(res.get("shows") or [])
            if all_shows:
                schedule_anime_enrichment(all_shows, path=path)
        except Exception:
            pass

    threading.Thread(target=_boot, daemon=True).start()
