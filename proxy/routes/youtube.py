"""YouTube Video Search Blueprint for Samsung Orsay TV."""
import base64
import json
import re
import threading
import urllib.request
from typing import Any, Dict, List
from flask import Blueprint, jsonify, request

from core.process import release_os_memory

youtube_bp = Blueprint("youtube", __name__, url_prefix="/api/youtube")

_search_lock = threading.Lock()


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


@youtube_bp.route("/search", methods=["GET"])
def search_youtube():
    """Search YouTube videos via yt-dlp without downloading streams."""
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({"error": "Parametro 'q' vazio"}), 400

    try:
        limit = min(20, max(1, int(request.args.get("limit", "12"))))
    except ValueError:
        limit = 12

    try:
        import yt_dlp

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
            "ignoreerrors": True,
        }

        with _search_lock:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                data = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)

        entries = (data or {}).get("entries") or []
        results: List[Dict[str, str]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            vid = entry.get("id") or ""
            entry_url = entry.get("url") or ""
            # Skip channel/playlist cards returned inside ytsearch (e.g. UC... channel IDs)
            if not vid or (vid.startswith("UC") and len(vid) >= 20) or "/channel/" in entry_url or "/@" in entry_url:
                continue
            raw_thumb = _pick_thumbnail(entry, vid)
            results.append({
                "videoId": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": entry.get("title") or "Sem titulo",
                "channel": entry.get("channel") or entry.get("uploader") or "YouTube",
                "duration": _format_duration(entry.get("duration")),
                "thumbnail": _to_proxy_logo(raw_thumb),
            })

        return jsonify(results), 200
    except Exception as exc:
        print(f"[YouTube Search] Error for '{query}': {exc}")
        return jsonify({"error": str(exc)}), 500
    finally:
        release_os_memory()


def _extract_watch_related(video_id: str, limit: int = 10) -> List[Dict[str, str]]:
    """Fetch real YouTube recommended videos from the watch page ytInitialData."""
    req = urllib.request.Request(
        f"https://www.youtube.com/watch?v={video_id}",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
        },
    )
    html = urllib.request.urlopen(req, timeout=7).read().decode("utf-8", errors="ignore")
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", html)
    if not m:
        return []
    data = json.loads(m.group(1))
    sec = (
        data.get("contents", {})
        .get("twoColumnWatchNextResults", {})
        .get("secondaryResults", {})
        .get("secondaryResults", {})
        .get("results", [])
    )

    items: List[Dict[str, str]] = []
    seen = {video_id}

    def add_item(vid: str, title: str, channel: str = "YouTube", dur: str = "") -> None:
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
            "thumbnail": _to_proxy_logo(thumb),
        })

    def walk(obj: Any) -> None:
        if len(items) >= limit:
            return
        if isinstance(obj, dict):
            if "lockupViewModel" in obj:
                lv = obj["lockupViewModel"]
                vid = lv.get("contentId") or ""
                meta = lv.get("metadata", {}).get("lockupMetadataViewModel", {})
                title = meta.get("title", {}).get("content") or ""
                rows = meta.get("metadata", {}).get("contentMetadataViewModel", {}).get("metadataRows", [])
                ch = ""
                if rows and isinstance(rows, list):
                    parts = rows[0].get("metadataParts", [])
                    if parts and isinstance(parts, list):
                        ch = parts[0].get("text", {}).get("content") or ""
                add_item(vid, title, ch)
            elif "compactVideoRenderer" in obj:
                r = obj["compactVideoRenderer"]
                vid = r.get("videoId") or ""
                t = "".join(x.get("text", "") for x in r.get("title", {}).get("runs", [])) or r.get("title", {}).get("simpleText", "")
                ch = "".join(x.get("text", "") for x in r.get("longBylineText", {}).get("runs", []))
                dur = r.get("lengthText", {}).get("simpleText", "")
                add_item(vid, t, ch, dur)
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(sec)
    return items


@youtube_bp.route("/related", methods=["GET"])
def youtube_related():
    """Return recommended/next YouTube videos for continuous playback."""
    vid = (request.args.get("video_id") or "").strip()
    title_hint = (request.args.get("q") or "").strip()
    try:
        limit = min(15, max(1, int(request.args.get("limit", "8"))))
    except ValueError:
        limit = 8

    if not vid and not title_hint:
        return jsonify([]), 200

    try:
        items = _extract_watch_related(vid, limit=limit) if vid else []
        if not items and title_hint:
            import yt_dlp
            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": "in_playlist",
                "skip_download": True,
                "ignoreerrors": True,
            }
            with _search_lock:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    data = ydl.extract_info(f"ytsearch{limit + 2}:{title_hint}", download=False)
            for entry in (data or {}).get("entries") or []:
                if not isinstance(entry, dict):
                    continue
                evid = entry.get("id") or ""
                if not evid or evid == vid or (evid.startswith("UC") and len(evid) >= 20):
                    continue
                items.append({
                    "videoId": evid,
                    "url": f"https://www.youtube.com/watch?v={evid}",
                    "title": entry.get("title") or "Sem titulo",
                    "channel": entry.get("channel") or entry.get("uploader") or "YouTube",
                    "duration": _format_duration(entry.get("duration")),
                    "thumbnail": _to_proxy_logo(_pick_thumbnail(entry, evid)),
                })
                if len(items) >= limit:
                    break
        return jsonify(items), 200
    except Exception as exc:
        print(f"[YouTube Related] Error for '{vid}': {exc}")
        return jsonify([]), 200
    finally:
        release_os_memory()
