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

from flask import Blueprint, Response, redirect

from core.config import CACHE_DIR
from core.process import get_ffmpeg_binary, register_stream, unregister_stream

thumbs_bp = Blueprint("thumbs", __name__)

_CID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

THUMB_DIR = Path(os.environ.get("CACHE_DIR", str(CACHE_DIR))) / "thumbs"
THUMB_DIR.mkdir(parents=True, exist_ok=True)

_THUMB_TTL = 60 * 60        # regenerate a channel snapshot about once an hour
_CYCLE_INTERVAL = 30 * 60   # scheduler loop interval (30 min, idle-only)
_SNAPSHOT_TIMEOUT = 22      # per-channel ffmpeg timeout (seconds)
_MAX_WORKERS = 2
_FAV_LIMIT = 16             # snapshot this many top channels

_state = threading.Lock()
_started = False
_known: Dict[str, Dict[str, str]] = {}  # cid -> {"url": real_url, "logo": logo_url}


def _decode_stream_path(stream_path: str) -> str:
    """Extract the real URL from a '/stream.ts?b64=...' path."""
    try:
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(stream_path or "").query)
        b64 = (qs.get("b64") or [""])[0]
        if not b64:
            return ""
        return base64.b64decode(b64).decode("utf-8")
    except Exception:
        return ""


def _build_channel_map(limit: int) -> Dict[str, Dict[str, str]]:
    """Map favorite channel ids -> {real url, logo url} using cached playlists."""
    from core.iptv_profile import get_favorites_summary
    from routes.iptv import _collect_all_channels

    favs = get_favorites_summary(limit=limit)
    want = {f["cid"] for f in favs if f.get("cid")}

    result: Dict[str, Dict[str, str]] = {}
    if not want:
        return result
    try:
        channels, _ = _collect_all_channels()
    except Exception:
        return result

    for ch in channels:
        cid = ch.get("id") or ""
        if cid not in want:
            continue
        real = _decode_stream_path(ch.get("streamPath") or "")
        if not real:
            continue
        result[cid] = {"url": real, "logo": (ch.get("logo") or "").strip()}
    return result


def _snap_channel(cid: str, url: str) -> bool:
    out = THUMB_DIR / f"{cid}.jpg"
    tmp = THUMB_DIR / f"{cid}.tmp.jpg"
    cmd = [
        get_ffmpeg_binary(), "-hide_banner", "-loglevel", "error", "-y",
        "-t", "14",
        "-i", url,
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
            return False
    except Exception:
        return False
    finally:
        if proc is not None:
            unregister_stream(proc)

    try:
        if tmp.is_file() and tmp.stat().st_size > 500:
            os.replace(tmp, out)
            return True
    except Exception:
        pass
    return False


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
    # Skip when anyone is actively watching a channel: snapshotting would compete
    # for ffmpeg/bandwidth and could stall the stream. Only work while idle.
    try:
        from routes.stream import active_viewer_count
        if active_viewer_count() > 0:
            return
    except Exception:
        pass

    try:
        known = _build_channel_map(_FAV_LIMIT)
        with _state:
            _known = known
    except Exception as e:  # noqa: BLE001
        print(f"[thumbs] build map error: {e}")
        return

    if not known:
        return

    # Snapshot channels whose thumbnail is missing or stale.
    now = time.time()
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
        # If we still have no channel map (e.g. playlists not loaded yet at boot),
        # retry shortly instead of waiting the full interval.
        with _state:
            has_map = bool(_known)
        time.sleep(60 if not has_map else _CYCLE_INTERVAL)


def start_thumb_scheduler() -> None:
    """Launch the background thumbnail generator (idempotent)."""
    global _started
    with _state:
        if _started:
            return
        _started = True
    threading.Thread(target=_scheduler, daemon=True).start()


@thumbs_bp.route("/api/iptv/thumb/<cid>")
def thumb(cid: str):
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
    if logo:
        if logo.startswith("/logo"):
            return redirect(logo, code=302)
        b64 = base64.b64encode(logo.encode("utf-8")).decode("ascii")
        return redirect(f"/logo?b64={b64}", code=302)

    return Response(status=404)
