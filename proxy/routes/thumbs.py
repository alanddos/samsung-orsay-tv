"""Background IPTV channel thumbnails (live-frame snapshots) for TV cards.

A daemon thread periodically snapshots the most-watched channels with ffmpeg
and caches a JPEG per channel. The TV app uses /api/iptv/thumb/<cid> as the
card image; on cache miss the route falls back to the channel logo, then 404.
"""
import base64
import os
import re
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Dict, Optional

from flask import Blueprint, Response, redirect, request

from core.config import CACHE_DIR
from core.process import get_ffmpeg_binary, register_stream, unregister_stream

thumbs_bp = Blueprint("thumbs", __name__)

_CID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

THUMB_DIR = Path(os.environ.get("CACHE_DIR", str(CACHE_DIR))) / "thumbs"
THUMB_DIR.mkdir(parents=True, exist_ok=True)

_THUMB_TTL = 60 * 60        # re-snapshot a given channel about once an hour
_CYCLE_INTERVAL = 120       # scheduler tick (checks for idle moments quickly)
_MAP_TTL = 10 * 60          # rebuild the cid->url map at most every 10 min
_SNAPSHOT_TIMEOUT = 20      # per-candidate ffmpeg timeout (seconds)
_MAX_WORKERS = 2
_FAV_LIMIT = 16             # snapshot this many top channels

_state = threading.Lock()
_started = False
_last_map_ts = 0.0
_known: Dict[str, Dict[str, str]] = {}  # cid -> {"url": real_url, "logo": logo_url}


def _log(msg: str) -> None:
    try:
        with open(str(THUMB_DIR / "debug.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _build_channel_map(limit: int) -> Dict[str, Dict[str, str]]:
    """Map favorite channel ids -> {real url, logo url} from the watch profile.

    Uses the profile only (fast, no playlist re-collection) so it can run inside
    the worker process without competing with the health scheduler.
    """
    from core.device_scope import known_device_ids
    from core.iptv_profile import get_favorites_summary

    result: Dict[str, Dict[str, str]] = {}
    _log("build map: fetching favorites")
    favs = []
    seen = set()
    for dev in known_device_ids(include_default=True):
        try:
            dev_favs = get_favorites_summary(limit=limit, device_id=dev)
        except Exception:
            continue
        for f in dev_favs:
            cid = (f.get("cid") or "").strip()
            if not cid or cid in seen:
                continue
            seen.add(cid)
            favs.append(f)
            if len(favs) >= limit:
                break
        if len(favs) >= limit:
            break
    _log(f"build map: got {len(favs)} favorites")
    for f in favs:
        cid = (f.get("cid") or "").strip()
        if not cid:
            continue
        result[cid] = {
            "url": (f.get("url") or "").strip(),
            "logo": (f.get("logo") or "").strip(),
        }
    return result


def _snap_channel(cid: str, url: str) -> bool:
    """Capture a live frame for one channel, trying HLS first then the raw URL.

    Xtream .ts endpoints often start mid-GOP and drop the connection early, so we
    prefer the /live/...m3u8 variant (clean keyframes) and retry once on flaky
    servers. Each attempt is capped so a dead channel can't stall the cycle.
    """
    out = THUMB_DIR / f"{cid}.jpg"
    tmp = THUMB_DIR / f"{cid}.tmp.jpg"

    candidates: list = []
    try:
        from routes.stream import _candidate_upstream_urls
        candidates = _candidate_upstream_urls(url or "")
    except Exception:
        candidates = []
    if not candidates:
        candidates = [url]

    for attempt in range(2):
        for cand in candidates:
            try:
                if _snap_once(cand, tmp) and tmp.is_file() and tmp.stat().st_size > 500:
                    os.replace(tmp, out)
                    return True
            except Exception:
                continue
    return False


def _snap_once(url: str, tmp: Path) -> bool:
    cmd = [
        get_ffmpeg_binary(), "-hide_banner", "-loglevel", "error", "-y",
        "-probesize", "2M", "-analyzeduration", "2M",
        "-t", "15", "-i", url,
        "-frames:v", "1",
        "-vf", "scale=480:-2",
        "-q:v", "5",
        str(tmp),
    ]
    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=(os.name != "nt"),
        )
        register_stream(proc)
        try:
            proc.communicate(timeout=_SNAPSHOT_TIMEOUT)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            return False
        return True
    except Exception:
        return False
    finally:
        if proc is not None:
            unregister_stream(proc)


def _worker(cids: list) -> None:
    for cid in cids:
        with _state:
            info = _known.get(cid)
        if not info or not info.get("url"):
            continue
        try:
            _snap_channel(cid, info["url"])
        except Exception:
            pass


def _cycle() -> None:
    global _last_map_ts, _known
    now = time.time()
    _log("cycle start")

    # Rebuild the cid -> {url, logo} map when missing or stale, so the thumbnail
    # route can at least fall back to channel logos even while streaming.
    with _state:
        have_map = bool(_known)
    if not have_map or (now - _last_map_ts) >= _MAP_TTL:
        try:
            known = _build_channel_map(_FAV_LIMIT)
            with _state:
                _known = known
            _last_map_ts = now
            _log(f"map built: {len(known)} channels")
        except Exception as e:  # noqa: BLE001
            _log(f"build map error: {e}")
            return
    else:
        with _state:
            known = _known

    if not known:
        return

    # Only take live-frame snapshots while idle: ffmpeg would otherwise compete
    # for CPU/bandwidth and could stall the channel being watched.
    try:
        from routes.stream import active_viewer_count
        if active_viewer_count() > 0:
            _log("busy, skipping snapshots")
            return
    except Exception as e:  # noqa: BLE001
        _log(f"idle check error: {e}")

    # Snapshot channels whose thumbnail is missing or stale.
    todo = []
    for cid in known:
        fp = THUMB_DIR / f"{cid}.jpg"
        try:
            age = now - fp.stat().st_mtime
        except OSError:
            age = _THUMB_TTL + 1
        if age >= _THUMB_TTL:
            todo.append(cid)

    if not todo:
        return

    # Split work across a couple of sequential workers (phone-friendly).
    per = max(1, len(todo) // _MAX_WORKERS + 1)
    threads = []
    for i in range(0, len(todo), per):
        t = threading.Thread(target=_worker, args=(todo[i:i + per],), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()


def _scheduler() -> None:
    while True:
        try:
            _cycle()
        except Exception as e:  # noqa: BLE001
            print(f"[thumbs] cycle error: {e}")
        time.sleep(_CYCLE_INTERVAL)


def start_thumb_scheduler() -> None:
    """Launch the background thumbnail generator (idempotent)."""
    global _started
    with _state:
        if _started:
            return
        _started = True
    _log("scheduler started")
    threading.Thread(target=_scheduler, daemon=True).start()


@thumbs_bp.route("/api/iptv/thumb/<cid>")
def thumb(cid: str):
    # Start the generator lazily in the worker process (gunicorn forks workers;
    # a thread started at import time would live only in the master and couldn't
    # see the worker's active relays for idle detection).
    start_thumb_scheduler()

    cid = (cid or "").strip()
    if not _CID_RE.match(cid):
        return Response(status=404)

    fp = THUMB_DIR / f"{cid}.jpg"
    if fp.is_file():
        try:
            data = fp.read_bytes()
            resp = Response(data, mimetype="image/jpeg")
            resp.headers["Cache-Control"] = "public, max-age=600"
            return resp
        except Exception:
            pass

    # Fallback to the channel logo while the snapshot is not ready yet.
    with _state:
        info = _known.get(cid)
    logo = (info or {}).get("logo") or ""
    if not logo:
        try:
            from core import catalog_db
            if catalog_db.db_exists():
                found = catalog_db.get_channels_by_cids([cid], include_fallbacks=False)
                if found:
                    logo = str(found[0].get("logo") or "")
        except Exception:
            logo = ""
    if logo:
        st_tok = (request.args.get("st") or "").strip()
        if logo.startswith("/logo"):
            target = logo
        else:
            b64 = base64.b64encode(logo.encode("utf-8")).decode("ascii")
            target = f"/logo?b64={b64}"
        if st_tok and "st=" not in target:
            sep = "&" if "?" in target else "?"
            target = f"{target}{sep}st={urllib.parse.quote(st_tok, safe='')}"
        return redirect(target, code=302)

    return Response(status=404)
