"""GitHub Commit-Based IPTV Playlist Updater.

Tracks GitHub commits (using lightweight Commits API + If-None-Match ETag and raw ETag fallback)
so bot-maintained lists such as iptv-org/iptv (streams/br.m3u) and GitHub M3U sources in sources.json
update automatically only when a new commit changes the file.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request

from core.channel_health import health_registry
from core.config import CACHE_DIR, background_disabled
from core import catalog_db

SYNC_INTERVAL_SEC = 2 * 3600  # 2 hours
MIN_AUTO_CHECK_GAP_SEC = 1800

_GH_BLOB_RE = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", re.I)
_GH_RAW_RE = re.compile(
    r"^https?://raw\.githubusercontent\.com/([^/]+)/([^/]+)/(?:refs/heads/)?([^/]+)/(.+)$",
    re.I,
)

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

_lock = threading.RLock()
_sync_lock = threading.Lock()
_syncing = False
_scheduler_started = False


def _active_viewers_streaming() -> bool:
    try:
        from routes.stream import active_viewer_count
        return active_viewer_count() > 0
    except Exception:
        return False


def _sync_state_file() -> Path:
    cache_root = Path(os.environ.get("CACHE_DIR", str(CACHE_DIR)))
    return cache_root / "playlist_sync.json"


def _playlists_dir() -> Path:
    return Path(os.environ.get("PLAYLISTS_DIR", "/app/playlists"))


def normalize_github_raw_url(url: str) -> str:
    """Normalize GitHub blob / refs/heads URLs to canonical raw.githubusercontent.com form."""
    u = (url or "").strip().split("#", 1)[0]
    m_blob = _GH_BLOB_RE.match(u)
    if m_blob:
        owner, repo, branch, path = m_blob.groups()
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
    m_raw = _GH_RAW_RE.match(u)
    if m_raw:
        owner, repo, branch, path = m_raw.groups()
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
    return u


def parse_github_repo_info(url: str) -> Optional[Dict[str, str]]:
    """Extract {owner, repo, branch, path, raw_url} if url points to a GitHub file."""
    clean = (url or "").strip().split("#", 1)[0]
    m = _GH_BLOB_RE.match(clean) or _GH_RAW_RE.match(clean)
    if not m:
        return None
    owner, repo, branch, path = m.groups()
    return {
        "owner": owner,
        "repo": repo,
        "branch": branch,
        "path": path,
        "raw_url": f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}",
    }


def _default_state() -> Dict[str, Any]:
    return {
        "auto_sync_enabled": True,
        "iptv_org_enabled": True,
        "iptv_org_path": "streams/br.m3u",
        "last_check_ts": 0,
        "last_summary": "",
        "entries": {},
    }


def _load_state_locked() -> Dict[str, Any]:
    sfile = _sync_state_file()
    try:
        if sfile.is_file():
            data = json.loads(sfile.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict):
                base = _default_state()
                base.update(data)
                if not isinstance(base.get("entries"), dict):
                    base["entries"] = {}
                return base
    except Exception:
        pass
    return _default_state()


def _save_state_locked(state: Dict[str, Any]) -> None:
    sfile = _sync_state_file()
    try:
        sfile.parent.mkdir(parents=True, exist_ok=True)
        tmp = sfile.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, sfile)
    except Exception:
        pass


def deduplicate_sources_list(sources: List[Dict[str, Any]]) -> Tuple[List[Dict[str, str]], bool]:
    """Normalize and deduplicate playlist source URLs (collapsing blob vs raw vs refs/heads duplicates)."""
    seen: set = set()
    cleaned: List[Dict[str, str]] = []
    changed = False
    for src in sources:
        if not isinstance(src, dict):
            changed = True
            continue
        raw_u = (src.get("url") or "").strip()
        if not raw_u:
            changed = True
            continue
        norm_u = normalize_github_raw_url(raw_u)
        if norm_u != raw_u:
            changed = True
        if norm_u in seen:
            changed = True
            continue
        seen.add(norm_u)
        cleaned.append({"name": (src.get("name") or "IPTV").strip(), "url": norm_u})
    return cleaned, changed


def _fetch_latest_commit(
    owner: str,
    repo: str,
    path: str,
    branch: str,
    prev_etag: str = "",
) -> Tuple[str, Optional[Dict[str, str]], str]:
    """Query GitHub Commits API with If-None-Match ETag.

    Returns (status: 'unchanged'|'ok'|'rate_limited'|'error', commit_dict, new_etag).
    """
    q_path = urllib.parse.quote(path)
    q_sha = urllib.parse.quote(branch)
    api_url = f"https://api.github.com/repos/{owner}/{repo}/commits?path={q_path}&sha={q_sha}&per_page=1"
    headers = {
        "User-Agent": "MeuTV-Proxy/1.0",
        "Accept": "application/vnd.github+json",
    }
    if prev_etag:
        headers["If-None-Match"] = prev_etag

    req = urllib.request.Request(api_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=12.0, context=_SSL_CTX) as resp:
            new_etag = resp.headers.get("ETag") or prev_etag
            arr = json.loads(resp.read().decode("utf-8", errors="ignore"))
            if isinstance(arr, list) and arr:
                c0 = arr[0]
                cinfo = c0.get("commit") or {}
                cdate = ((cinfo.get("committer") or cinfo.get("author") or {}).get("date") or "")
                cmsg = (cinfo.get("message") or "").splitlines()[0].strip()
                return (
                    "ok",
                    {
                        "sha": (c0.get("sha") or "").strip(),
                        "date": cdate,
                        "message": cmsg[:120],
                    },
                    new_etag,
                )
            return ("error", None, new_etag)
    except urllib.error.HTTPError as he:
        if he.code == 304:
            return ("unchanged", None, prev_etag)
        if he.code in (403, 429):
            return ("rate_limited", None, prev_etag)
        return ("error", None, prev_etag)
    except Exception:
        return ("error", None, prev_etag)


def _download_raw_if_changed(raw_url: str, prev_raw_etag: str = "", force_download: bool = False) -> Tuple[str, str, str]:
    """Fetch raw M3U file using optional If-None-Match ETag.

    Returns (status: 'unchanged'|'ok'|'error', content, new_etag).
    """
    headers = {"User-Agent": "MeuTV-Proxy/1.0"}
    if prev_raw_etag and not force_download:
        headers["If-None-Match"] = prev_raw_etag

    req = urllib.request.Request(raw_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20.0, context=_SSL_CTX) as resp:
            new_etag = resp.headers.get("ETag") or ""
            chunks: List[bytes] = []
            total = 0
            while total < 12 * 1024 * 1024:
                buf = resp.read(65536)
                if not buf:
                    break
                chunks.append(buf)
                total += len(buf)
            text = b"".join(chunks).decode("utf-8", errors="ignore")
            return ("ok", text, new_etag)
    except urllib.error.HTTPError as he:
        if he.code == 304:
            return ("unchanged", "", prev_raw_etag)
        return ("error", "", prev_raw_etag)
    except Exception:
        return ("error", "", prev_raw_etag)


def _count_extinf_channels(text: str) -> int:
    return sum(1 for ln in text.splitlines() if ln.strip().startswith("#EXTINF:"))


def _trim_m3u_entries(text: str, max_items: int = 2000) -> Tuple[str, int]:
    """Keep #EXTM3U header plus up to max_items channel entries so mobile CPU parses <0.5s."""
    out_lines: List[str] = ["#EXTM3U"]
    kept = 0
    seen_entry = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.upper().startswith("#EXTM3U"):
            continue
        out_lines.append(line)
        if not line.startswith("#") and (
            line.startswith("http://") or line.startswith("https://") or line.startswith("rtsp://")
        ):
            kept += 1
            seen_entry = True
            if kept >= max_items:
                break
        elif line.startswith("#EXTINF:"):
            seen_entry = True
    if not seen_entry:
        return text, 0
    return "\n".join(out_lines) + "\n", kept


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _gather_sync_targets(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    pdir = _playlists_dir()
    cache_dir = pdir / "_cache"
    targets: List[Dict[str, Any]] = []

    if state.get("iptv_org_enabled", True):
        org_path = str(state.get("iptv_org_path") or "streams/br.m3u").strip().lstrip("/")
        org_url = f"https://raw.githubusercontent.com/iptv-org/iptv/master/{org_path}"
        gh = parse_github_repo_info(org_url)
        if gh:
            dl_url = gh["raw_url"]
            if org_path == "streams/br.m3u":
                # Official iptv-org categorized build preserves group-title + tvg-logo while tracking commits on streams/br.m3u
                dl_url = "https://iptv-org.github.io/iptv/countries/br.m3u"
            targets.append({
                "key": f"local:{org_path}",
                "label": f"iptv-org ({Path(org_path).name})",
                "target_path": cache_dir / "iptv_org_br.m3u",
                "download_url": dl_url,
                **gh,
            })

    src_file = pdir / "sources.json"
    if src_file.is_file():
        try:
            raw_sources = json.loads(src_file.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(raw_sources, list):
                deduped, changed = deduplicate_sources_list(raw_sources)
                if changed:
                    _write_atomic(src_file, json.dumps(deduped, indent=2, ensure_ascii=False))
                for s in deduped:
                    gh = parse_github_repo_info(s["url"])
                    if not gh:
                        continue
                    digest = hashlib.sha1(gh["raw_url"].encode("utf-8")).hexdigest()[:16]
                    targets.append({
                        "key": f"source:{digest}",
                        "label": f"{s['name']} ({Path(gh['path']).name})",
                        "target_path": cache_dir / f"{digest}.m3u",
                        **gh,
                    })
        except Exception:
            pass

    return targets


def _fetch_raw_etag(raw_url: str) -> str:
    """Read a remote ETag with a lightweight HEAD request."""
    req = urllib.request.Request(raw_url, headers={"User-Agent": "MeuTV-Proxy/1.0"}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=12.0, context=_SSL_CTX) as resp:
            return str(resp.headers.get("ETag") or "")
    except Exception:
        return ""


def _target_priority(label: str, path: str) -> int:
    low = f"{label} {path}".lower()
    return 2 if any(tok in low for tok in ("filme", "serie", "série", "vod")) else 0


def sync_playlists_now(force_download: bool = False, defer_if_busy: bool = False) -> Dict[str, Any]:
    """Check GitHub commits/ETags for all tracked playlists and download updates."""
    global _syncing
    if defer_if_busy and not force_download and _active_viewers_streaming():
        return get_sync_status()
    if not _sync_lock.acquire(blocking=False):
        return get_sync_status()

    _syncing = True
    try:
        with _lock:
            state = _load_state_locked()
            targets = _gather_sync_targets(state)

        now_ts = int(time.time())
        updated_labels: List[str] = []
        unchanged_count = 0
        error_count = 0
        entries_out: Dict[str, Any] = dict(state.get("entries") or {})
        active_keys = {t["key"] for t in targets}

        # Prune stale source keys no longer in sources.json
        for k in list(entries_out.keys()):
            if k not in active_keys:
                del entries_out[k]

        for tgt in targets:
            key = tgt["key"]
            prev = dict(entries_out.get(key) or {})
            prev_sha = str(prev.get("sha") or "")
            prev_etag = str(prev.get("etag") or "")
            prev_raw_etag = str(prev.get("raw_etag") or "")
            tpath: Path = tgt["target_path"]
            file_missing = (not tpath.is_file()) or tpath.stat().st_size < 30

            catalog_mode = os.environ.get("IPTV_CATALOG_DB", "1") != "0"
            in_catalog = False
            if catalog_mode:
                for cand_u in (tgt.get("download_url") or "", tgt["raw_url"]):
                    if cand_u and catalog_db.source_is_synced(
                        catalog_db.source_key_for_url(cand_u)
                    ):
                        in_catalog = True
                        break
            source_missing = (not in_catalog) if catalog_mode else file_missing

            c_status, commit_meta, new_etag = _fetch_latest_commit(
                tgt["owner"],
                tgt["repo"],
                tgt["path"],
                tgt["branch"],
                prev_etag="" if (force_download or source_missing) else prev_etag,
            )

            entry = {
                "key": key,
                "label": tgt["label"],
                "repo": f"{tgt['owner']}/{tgt['repo']}",
                "path": tgt["path"],
                "branch": tgt["branch"],
                "raw_url": tgt["raw_url"],
                "sha": prev_sha,
                "commit_date": prev.get("commit_date") or "",
                "commit_msg": prev.get("commit_msg") or "",
                "etag": new_etag or prev_etag,
                "raw_etag": prev_raw_etag,
                "channels_count": int(prev.get("channels_count") or 0),
                "last_checked": now_ts,
                "last_updated": int(prev.get("last_updated") or 0),
                "last_status": "unchanged",
                "last_error": "",
            }

            need_download = source_missing or force_download
            if c_status == "ok" and commit_meta:
                new_sha = commit_meta["sha"]
                entry["sha"] = new_sha
                entry["commit_date"] = commit_meta["date"]
                entry["commit_msg"] = commit_meta["message"]
                if new_sha and new_sha != prev_sha:
                    need_download = True
            elif c_status == "unchanged" and not source_missing and not force_download:
                need_download = False
            elif c_status == "rate_limited":
                # Fallback cleanly to raw.githubusercontent.com ETag check
                need_download = True
            elif c_status == "error" and source_missing:
                need_download = True

            if need_download:
                dl_primary = tgt.get("download_url") or tgt["raw_url"]
                dl_force = bool(force_download or source_missing or (c_status == "ok" and entry["sha"] != prev_sha))
                if catalog_mode:
                    # Full lists are streamed straight into SQLite; nothing is
                    # trimmed to an arbitrary 6.000-channel cap anymore.
                    priority = _target_priority(tgt["label"], tgt["path"])
                    kind = "vod" if priority == 2 else "mixed"
                    import_error = ""
                    result: Optional[Dict[str, int]] = None
                    for dl_url in (dl_primary, tgt["raw_url"]):
                        if not dl_url:
                            continue
                        try:
                            result = catalog_db.import_url(
                                dl_url,
                                tgt["label"],
                                priority=priority,
                                kind_hint=kind,
                                timeout=180.0,
                            )
                            break
                        except Exception as exc:
                            import_error = str(exc)
                    if result and int(result.get("raw_count") or 0) >= 1:
                        entry["channels_count"] = int(result.get("owned") or 0)
                        entry["last_updated"] = now_ts
                        entry["last_status"] = "updated"
                        raw_etag = _fetch_raw_etag(dl_primary) or _fetch_raw_etag(tgt["raw_url"])
                        if raw_etag:
                            entry["raw_etag"] = raw_etag
                        updated_labels.append(
                            f"{tgt['label']} ({int(result.get('raw_count') or 0)})"
                        )
                    else:
                        entry["last_status"] = "error"
                        entry["last_error"] = (
                            f"Falha ao importar lista: {import_error or 'lista vazia'}"
                        )
                        error_count += 1
                    entries_out[key] = entry
                    continue
                r_status, txt, new_raw_etag = _download_raw_if_changed(
                    dl_primary,
                    prev_raw_etag=prev_raw_etag,
                    force_download=dl_force,
                )
                if r_status == "error" and dl_primary != tgt["raw_url"]:
                    r_status, txt, new_raw_etag = _download_raw_if_changed(
                        tgt["raw_url"],
                        prev_raw_etag=prev_raw_etag,
                        force_download=dl_force,
                    )
                if r_status == "ok":
                    raw_cnt = _count_extinf_channels(txt)
                    if raw_cnt >= 1:
                        trimmed_txt, kept_cnt = _trim_m3u_entries(txt, max_items=6000)
                        old_text = ""
                        try:
                            if tpath.is_file():
                                old_text = tpath.read_text(encoding="utf-8", errors="ignore")
                        except Exception:
                            pass
                        changed_bytes = (trimmed_txt != old_text)
                        if changed_bytes or file_missing:
                            _write_atomic(tpath, trimmed_txt)
                            entry["last_updated"] = now_ts
                            entry["last_status"] = "updated"
                            updated_labels.append(f"{tgt['label']} ({kept_cnt})")
                        else:
                            entry["last_status"] = "unchanged"
                            unchanged_count += 1
                        entry["channels_count"] = kept_cnt or raw_cnt
                        if new_raw_etag:
                            entry["raw_etag"] = new_raw_etag
                    else:
                        entry["last_status"] = "error"
                        entry["last_error"] = "Lista vazia ou sem canais #EXTINF"
                        error_count += 1
                elif r_status == "unchanged":
                    entry["last_status"] = "unchanged"
                    unchanged_count += 1
                else:
                    entry["last_status"] = "error"
                    entry["last_error"] = "Falha ao baixar arquivo do GitHub"
                    error_count += 1
            else:
                if entry["channels_count"] == 0 and tpath.is_file():
                    try:
                        entry["channels_count"] = _count_extinf_channels(tpath.read_text(encoding="utf-8", errors="ignore"))
                    except Exception:
                        pass
                unchanged_count += 1

            entries_out[key] = entry

        if updated_labels:
            summary = "Atualizado via GitHub: " + ", ".join(updated_labels)
            health_registry.bump_iptv_version(summary)
            if os.environ.get("IPTV_CATALOG_DB", "1") != "0" and not background_disabled():
                def _post_sync_warm() -> None:
                    try:
                        catalog_db.facets()
                        catalog_db.stats()
                        if _active_viewers_streaming():
                            return
                        hres = catalog_db.probe_all_hosts()
                        if int(hres.get("hosts_bad") or 0) > 0:
                            health_registry.bump_iptv_version(
                                f"Servidores verificados ({hres.get('hosts_bad', 0)} offline ocultados)"
                            )
                    except Exception:
                        pass

                threading.Thread(target=_post_sync_warm, daemon=True, name="PlaylistSync-Probe").start()
        elif error_count:
            summary = f"Verificado ({unchanged_count} em dia, {error_count} erro(s))"
        else:
            summary = f"Todas as {unchanged_count} listas estao no commit mais recente"

        with _lock:
            latest_state = _load_state_locked()
            latest_state["last_check_ts"] = now_ts
            latest_state["last_summary"] = summary
            latest_state["entries"] = entries_out
            _save_state_locked(latest_state)
    finally:
        _syncing = False
        _sync_lock.release()

    return get_sync_status()


def start_sync_background(force_download: bool = False) -> bool:
    if _syncing:
        return False
    threading.Thread(target=sync_playlists_now, args=(force_download,), daemon=True, name="PlaylistSync-Run").start()
    return True


def update_sync_settings(auto_sync_enabled: Optional[bool] = None, iptv_org_enabled: Optional[bool] = None) -> Dict[str, Any]:
    with _lock:
        state = _load_state_locked()
        if auto_sync_enabled is not None:
            state["auto_sync_enabled"] = bool(auto_sync_enabled)
        if iptv_org_enabled is not None:
            state["iptv_org_enabled"] = bool(iptv_org_enabled)
        _save_state_locked(state)
    return get_sync_status()


def get_sync_status() -> Dict[str, Any]:
    with _lock:
        state = _load_state_locked()
        entries = list((state.get("entries") or {}).values())
        entries.sort(key=lambda e: (0 if str(e.get("key", "")).startswith("local:") else 1, str(e.get("label", "")).lower()))
        return {
            "auto_sync_enabled": bool(state.get("auto_sync_enabled", True)),
            "iptv_org_enabled": bool(state.get("iptv_org_enabled", True)),
            "iptv_org_path": str(state.get("iptv_org_path") or "streams/br.m3u"),
            "last_check_ts": int(state.get("last_check_ts") or 0),
            "last_summary": str(state.get("last_summary") or ""),
            "syncing": bool(_syncing),
            "entries": entries,
        }


def start_sync_scheduler() -> None:
    """Start periodic GitHub commit sync background loop once."""
    global _scheduler_started
    with _lock:
        if _scheduler_started:
            return
        _scheduler_started = True

    def _loop() -> None:
        time.sleep(30)
        while True:
            deferred = False
            try:
                with _lock:
                    st = _load_state_locked()
                    enabled = bool(st.get("auto_sync_enabled", True))
                    last_ts = int(st.get("last_check_ts") or 0)
                if enabled and (time.time() - last_ts) >= MIN_AUTO_CHECK_GAP_SEC:
                    if _active_viewers_streaming():
                        deferred = True
                    else:
                        sync_playlists_now(force_download=False, defer_if_busy=True)
            except Exception as exc:
                print(f"[PlaylistSync] Scheduler error: {exc}")
            time.sleep(180 if deferred else SYNC_INTERVAL_SEC)

    threading.Thread(target=_loop, daemon=True, name="PlaylistSync-Scheduler").start()
