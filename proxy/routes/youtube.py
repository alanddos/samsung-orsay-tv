"""YouTube Video Search, Dates, Related Recommendations & Shared TV Search History."""
import base64
import json
import os
import re
import subprocess
import threading
import urllib.parse
import urllib.request
from typing import Any, Dict, List
from flask import Blueprint, Response, jsonify, request

from core.cast_manager import get_youtube_preview_streams
from core.config import background_disabled, ytdlp_cookie_opts
from core.device_scope import device_file, device_from_request
from core.process import kill_process, release_os_memory
from core.yt_profile import (
    clear_profile,
    configure_feed_providers,
    get_prepared_feed,
    get_profile_summary,
    get_watched_id_set,
    record_watch,
    refresh_feed_sync,
    remove_favorite_channel,
    start_feed_scheduler,
    trigger_async_feed_refresh,
)

youtube_bp = Blueprint("youtube", __name__, url_prefix="/api/youtube")

_search_lock = threading.Lock()
_history_lock = threading.Lock()

MAX_HISTORY_ITEMS = 12

_YT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}


def _to_proxy_logo(url: str) -> str:
    """Wrap remote HTTPS thumbnail URL through local /logo proxy for legacy Orsay TV."""
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    b64 = base64.b64encode(url.encode("utf-8")).decode("ascii")
    return f"/logo?b64={b64}"


def _format_duration(seconds: Any) -> str:
    """Format duration seconds as M:SS or H:MM:SS."""
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _pick_thumbnail(entry: Dict[str, Any], video_id: str) -> str:
    """Pick a compact thumbnail URL for a YouTube result."""
    thumbs = entry.get("thumbnails")
    if isinstance(thumbs, list) and thumbs:
        for t in thumbs:
            w = t.get("width") or 0
            if 240 <= w <= 480 and t.get("url"):
                return t["url"]
        if thumbs[0].get("url"):
            return thumbs[0]["url"]
    if entry.get("thumbnail"):
        return entry["thumbnail"]
    if video_id:
        return f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"
    return ""


def _clean_published_text(raw: str) -> str:
    """Keep concise Portuguese relative date string suitable for TV badges."""
    txt = (raw or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"^Transmitido\s+", "", txt, flags=re.I)
    txt = re.sub(r"^Estreou\s+", "", txt, flags=re.I)
    return txt.strip()


def _extract_yt_initial_data(url: str, timeout: float = 7.0) -> Dict[str, Any]:
    """Fetch a YouTube HTML page and parse embedded ytInitialData JSON."""
    req = urllib.request.Request(url, headers=_YT_HEADERS)
    html = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", errors="ignore")
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", html)
    if not m:
        return {}
    return json.loads(m.group(1))


def _is_view_count_text(txt: str) -> bool:
    low = (txt or "").lower()
    return ("visualiza" in low) or ("views" in low) or bool(re.match(r"^[\d.,]+\s*(?:mil|mi|k|m)?$", low))


def _extract_lockup_item(lv: Dict[str, Any]) -> Dict[str, str]:
    """Extract metadata (including duration & published date) from YouTube lockupViewModel."""
    vid = lv.get("contentId") or ""
    meta = lv.get("metadata", {}).get("lockupMetadataViewModel", {})
    title = meta.get("title", {}).get("content") or ""
    rows = meta.get("metadata", {}).get("contentMetadataViewModel", {}).get("metadataRows", [])

    channel = ""
    published = ""
    if isinstance(rows, list):
        for r_idx, row in enumerate(rows):
            parts = row.get("metadataParts", [])
            texts = [p.get("text", {}).get("content") or "" for p in parts if isinstance(p, dict)]
            texts = [t.strip() for t in texts if t.strip()]
            if not texts:
                continue
            if r_idx == 0 and not channel and not _is_view_count_text(texts[0]):
                channel = texts[0]
                continue
            for t in texts:
                if not _is_view_count_text(t) and ("há" in t.lower() or "ago" in t.lower() or "vivo" in t.lower() or "transmit" in t.lower()):
                    published = _clean_published_text(t)
            if not published and len(texts) >= 2 and not _is_view_count_text(texts[-1]):
                published = _clean_published_text(texts[-1])

    duration = ""
    overlays = lv.get("contentImage", {}).get("thumbnailViewModel", {}).get("overlays", [])
    if isinstance(overlays, list):
        for ov in overlays:
            badges = ov.get("thumbnailBottomOverlayViewModel", {}).get("badges", [])
            for b in badges:
                txt = (b.get("thumbnailBadgeViewModel", {}).get("text") or "").strip()
                if txt:
                    duration = txt
                    break
            if duration:
                break

    if not duration:
        # Check live badge text if present in lockup overlays
        pass

    return {
        "videoId": vid,
        "title": title,
        "channel": channel or "YouTube",
        "duration": duration,
        "published": published,
    }


def _extract_search_from_html(query: str, limit: int = 12) -> List[Dict[str, str]]:
    """Scrape YouTube pt-BR search results including publication dates and durations."""
    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
    data = _extract_yt_initial_data(url, timeout=7.5)
    if not data:
        return []

    items: List[Dict[str, str]] = []
    seen = set()

    def push(vid: str, title: str, channel: str, dur: str, pub: str, channel_id: str = "") -> None:
        if not vid or len(vid) != 11 or vid in seen or not title:
            return
        seen.add(vid)
        thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
        items.append({
            "videoId": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "title": title,
            "channel": channel or "YouTube",
            "channelId": channel_id or "",
            "duration": dur or "",
            "published": _clean_published_text(pub),
            "thumbnail": _to_proxy_logo(thumb),
        })

    def walk(obj: Any) -> None:
        if len(items) >= limit:
            return
        if isinstance(obj, dict):
            if "videoRenderer" in obj:
                r = obj["videoRenderer"]
                vid = r.get("videoId") or ""
                title = "".join(x.get("text", "") for x in r.get("title", {}).get("runs", [])) or r.get("title", {}).get("simpleText", "")
                ch_runs = r.get("ownerText", {}).get("runs", []) or r.get("shortBylineText", {}).get("runs", [])
                ch = "".join(x.get("text", "") for x in ch_runs)
                ch_id = ""
                if ch_runs and isinstance(ch_runs[0], dict):
                    ch_id = ch_runs[0].get("navigationEndpoint", {}).get("browseEndpoint", {}).get("browseId", "") or ""
                dur = r.get("lengthText", {}).get("simpleText", "")
                pub = r.get("publishedTimeText", {}).get("simpleText", "")
                if not dur:
                    for ov in r.get("thumbnailOverlays", []):
                        st = ov.get("thumbnailOverlayTimeStatusRenderer", {})
                        if st.get("style") == "LIVE":
                            dur = "AO VIVO"
                            if not pub:
                                pub = "AO VIVO"
                            break
                push(vid, title, ch, dur, pub, ch_id)
                return
            if "lockupViewModel" in obj:
                info = _extract_lockup_item(obj["lockupViewModel"])
                push(info["videoId"], info["title"], info["channel"], info["duration"], info["published"])
                return
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(data)
    return items


@youtube_bp.route("/search", methods=["GET"])
def search_youtube():
    """Search YouTube videos returning titles, channels, durations, and published dates."""
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({"error": "Parametro 'q' vazio"}), 400
    device_id = device_from_request(request)

    try:
        limit = min(20, max(1, int(request.args.get("limit", "12"))))
    except ValueError:
        limit = 12

    try:
        results = _extract_search_from_html(query, limit=limit)
        if not results:
            import yt_dlp

            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": "in_playlist",
                "skip_download": True,
                "ignoreerrors": True,
            }
            ydl_opts.update(ytdlp_cookie_opts())
            with _search_lock:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    data = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)

            for entry in (data or {}).get("entries") or []:
                if not isinstance(entry, dict):
                    continue
                vid = entry.get("id") or ""
                entry_url = entry.get("url") or ""
                if not vid or (vid.startswith("UC") and len(vid) >= 20) or "/channel/" in entry_url or "/@" in entry_url:
                    continue
                raw_thumb = _pick_thumbnail(entry, vid)
                results.append({
                    "videoId": vid,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "title": entry.get("title") or "Sem titulo",
                    "channel": entry.get("channel") or entry.get("uploader") or "YouTube",
                    "duration": _format_duration(entry.get("duration")),
                    "published": "",
                    "thumbnail": _to_proxy_logo(raw_thumb),
                })

        watched_set = get_watched_id_set(device_id)
        for it in results:
            it["watched"] = (it.get("videoId") or "") in watched_set
        return jsonify(results), 200
    except Exception as exc:
        print(f"[YouTube Search] Error for '{query}': {exc}")
        return jsonify({"error": str(exc)}), 500
    finally:
        release_os_memory()


def _extract_watch_related(video_id: str, limit: int = 10) -> List[Dict[str, str]]:
    """Fetch real YouTube recommended videos including dates & durations from watch page."""
    data = _extract_yt_initial_data(f"https://www.youtube.com/watch?v={video_id}", timeout=7.0)
    if not data:
        return []
    sec = (
        data.get("contents", {})
        .get("twoColumnWatchNextResults", {})
        .get("secondaryResults", {})
        .get("secondaryResults", {})
        .get("results", [])
    )

    items: List[Dict[str, str]] = []
    seen = {video_id}

    def add_item(vid: str, title: str, channel: str = "YouTube", dur: str = "", pub: str = "") -> None:
        if not vid or len(vid) != 11 or vid in seen or not title:
            return
        seen.add(vid)
        thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
        items.append({
            "videoId": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "title": title,
            "channel": channel or "YouTube",
            "duration": dur,
            "published": _clean_published_text(pub),
            "thumbnail": _to_proxy_logo(thumb),
        })

    def walk(obj: Any) -> None:
        if len(items) >= limit:
            return
        if isinstance(obj, dict):
            if "lockupViewModel" in obj:
                info = _extract_lockup_item(obj["lockupViewModel"])
                add_item(info["videoId"], info["title"], info["channel"], info["duration"], info["published"])
                return
            if "compactVideoRenderer" in obj:
                r = obj["compactVideoRenderer"]
                vid = r.get("videoId") or ""
                t = "".join(x.get("text", "") for x in r.get("title", {}).get("runs", [])) or r.get("title", {}).get("simpleText", "")
                ch = "".join(x.get("text", "") for x in r.get("longBylineText", {}).get("runs", []))
                dur = r.get("lengthText", {}).get("simpleText", "")
                pub = r.get("publishedTimeText", {}).get("simpleText", "")
                add_item(vid, t, ch, dur, pub)
                return
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(sec)
    return items


@youtube_bp.route("/related", methods=["GET"])
def youtube_related():
    """Return recommended/next YouTube videos with thumbnails, durations, and dates."""
    vid = (request.args.get("video_id") or "").strip()
    title_hint = (request.args.get("q") or "").strip()
    device_id = device_from_request(request)
    try:
        limit = min(15, max(1, int(request.args.get("limit", "10"))))
    except ValueError:
        limit = 10

    if not vid and not title_hint:
        return jsonify([]), 200

    try:
        items = _extract_watch_related(vid, limit=limit) if vid else []
        if not items and title_hint:
            fallback = _extract_search_from_html(title_hint, limit=limit + 2)
            items = [it for it in fallback if it.get("videoId") != vid][:limit]
        watched_set = get_watched_id_set(device_id)
        for it in items:
            it["watched"] = (it.get("videoId") or "") in watched_set
        return jsonify(items), 200
    except Exception as exc:
        print(f"[YouTube Related] Error for '{vid}': {exc}")
        return jsonify([]), 200
    finally:
        release_os_memory()


def _history_file(device_id: str):
    return device_file(device_id, "yt_history.json")


def _load_history(device_id: str = "default") -> List[str]:
    try:
        hfile = _history_file(device_id)
        if hfile.is_file():
            data = json.loads(hfile.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()][:MAX_HISTORY_ITEMS]
    except Exception:
        pass
    return []


def _save_history(items: List[str], device_id: str = "default") -> List[str]:
    clean = [x.strip() for x in items if x and x.strip()][:MAX_HISTORY_ITEMS]
    hfile = _history_file(device_id)
    hfile.parent.mkdir(parents=True, exist_ok=True)
    tmp = hfile.with_name(hfile.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, hfile)
    return clean


@youtube_bp.route("/history", methods=["GET", "POST", "DELETE"])
def youtube_history():
    """Persist and share recent/favorite YouTube search terms between TV and Web Remote."""
    device_id = device_from_request(request)
    with _history_lock:
        hist = _load_history(device_id)
        if request.method == "GET":
            return jsonify({"history": hist}), 200

        payload: Dict[str, Any] = request.get_json(silent=True) or {}
        q = (payload.get("query") or request.args.get("q") or "").strip()

        if request.method == "DELETE":
            if not q:
                saved = _save_history([], device_id)
            else:
                low = q.lower()
                saved = _save_history([x for x in hist if x.lower() != low], device_id)
            return jsonify({"ok": True, "history": saved}), 200

        if not q:
            return jsonify({"ok": False, "error": "Informe 'query'"}), 400
        low = q.lower()
        next_list = [q] + [x for x in hist if x.lower() != low]
        saved = _save_history(next_list, device_id)
        trigger_async_feed_refresh(force=True, device_id=device_id)
        return jsonify({"ok": True, "history": saved}), 200


@youtube_bp.route("/feed", methods=["GET"])
def youtube_feed():
    """Return pre-warmed personalized YouTube Home feed (favorite channels + similar channels)."""
    try:
        limit = min(24, max(4, int(request.args.get("limit", "18"))))
    except ValueError:
        limit = 18
    device_id = device_from_request(request)
    try:
        feed = get_prepared_feed(limit=limit, device_id=device_id)
        return jsonify(feed), 200
    except Exception as exc:
        print(f"[YouTube Feed] Error: {exc}")
        return jsonify({"mode": "default", "favorite_channels": [], "items": [], "error": str(exc)}), 200


@youtube_bp.route("/feed/refresh", methods=["POST"])
def youtube_feed_refresh():
    """Force immediate rebuild of the personalized YouTube Home feed cache."""
    device_id = device_from_request(request)
    try:
        feed = refresh_feed_sync(
            _extract_search_from_html,
            _extract_watch_related,
            limit=18,
            device_id=device_id,
        )
        return jsonify({"ok": True, **feed}), 200
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@youtube_bp.route("/profile", methods=["GET", "DELETE"])
def youtube_profile():
    """Inspect or clear learned favorite channels & watched video history."""
    device_id = device_from_request(request)
    if request.method == "DELETE":
        return jsonify({"ok": True, **clear_profile(device_id)}), 200
    return jsonify(get_profile_summary(device_id)), 200


@youtube_bp.route("/profile/channel", methods=["POST", "DELETE"])
def youtube_profile_channel():
    """Manually add or remove a favorite channel in the TV profile."""
    device_id = device_from_request(request)
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    if request.method == "DELETE":
        key = (payload.get("key") or request.args.get("key") or "").strip()
        if not key:
            return jsonify({"ok": False, "error": "Informe 'key'"}), 400
        return jsonify({"ok": True, **remove_favorite_channel(key, device_id=device_id)}), 200

    name = (payload.get("name") or payload.get("channel") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Informe o nome do canal"}), 400
    record_watch(
        channel=name,
        channel_id=(payload.get("channel_id") or "").strip(),
        device_id=device_id,
    )
    return jsonify({"ok": True, **get_profile_summary(device_id)}), 200


@youtube_bp.route("/preview", methods=["GET"])
@youtube_bp.route("/preview.mp4", methods=["GET"])
@youtube_bp.route("/preview.ts", methods=["GET"])
def youtube_trailer_preview():
    """Stream a YouTube video (trailer) directly without touching CastManager queue/history."""
    vid = (request.args.get("v") or request.args.get("video_id") or "").strip()
    if not re.match(r"^[A-Za-z0-9_-]{11}$", vid):
        return jsonify({"ok": False, "error": "Invalid YouTube video ID"}), 400
    info = get_youtube_preview_streams(vid)
    if not info or not info.get("inputs"):
        return jsonify({"ok": False, "error": "Trailer unavailable"}), 404

    fmt = (
        request.args.get("fmt")
        or ("mp4" if request.path.endswith(".mp4") else "ts")
    ).strip().lower()
    if fmt not in ("ts", "mp4"):
        fmt = "mp4"

    from routes.cast import build_cast_ffmpeg_cmd

    ffmpeg_cmd, out_mime, _ = build_cast_ffmpeg_cmd(
        info["inputs"],
        fmt=fmt,
        start_sec=0.0,
        has_video=bool(info.get("has_video", True)),
        video_codec=str(info.get("video_codec") or ""),
    )
    popen_kwargs: Dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
    }
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(ffmpeg_cmd, **popen_kwargs)

    cleaned = [False]

    def _cleanup() -> None:
        if cleaned[0]:
            return
        cleaned[0] = True
        try:
            if proc.stdout:
                proc.stdout.close()
        except Exception:
            pass
        kill_process(proc)

    def _generate():
        read_chunk = getattr(proc.stdout, "read1", proc.stdout.read)
        try:
            while True:
                chunk = read_chunk(65536)
                if not chunk:
                    break
                yield chunk
        except GeneratorExit:
            pass
        finally:
            _cleanup()

    resp = Response(_generate(), mimetype=out_mime)
    resp.call_on_close(_cleanup)
    resp.headers["Content-Disposition"] = f'inline; filename="preview.{fmt}"'
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    resp.headers["X-Accel-Buffering"] = "no"
    resp.headers["Accept-Ranges"] = "none"
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


configure_feed_providers(_extract_search_from_html, _extract_watch_related)
if not background_disabled():
    start_feed_scheduler()
