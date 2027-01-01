import base64
from collections import deque
import json
import os
import queue
import re
import ssl
import subprocess
import threading
import time
from typing import Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request
from flask import Blueprint, Response, jsonify, request

from core import catalog_db
from core.channel_health import health_registry, stream_tracker
from core.device_scope import DEFAULT_DEVICE_ID, device_from_request, normalize_device_id, resolve_device_id
from core.iptv_profile import MIN_WATCH_SESSION_SEC, record_iptv_watch
from core.sanitize import is_safe_remote_url, safe_urlopen
from core.process import (
    get_ffmpeg_binary,
    kill_process,
    register_stream,
    unregister_stream,
)

stream_bp = Blueprint('stream', __name__)


def _sleep(seconds: float) -> None:
    """Module-local sleep helper so unit tests don't mutate global time.sleep."""
    time.sleep(seconds)

_relays_lock = threading.Lock()
_active_relays: Dict[str, "StreamRelay"] = {}

_active_vod_lock = threading.Lock()
_active_vod_hosts: Dict[str, int] = {}
_active_vod_urls: Dict[str, int] = {}

_balanced_vod_lock = threading.Lock()
_balanced_vod_cache: Dict[str, Tuple[str, float]] = {}
_BALANCED_VOD_TTL = 600.0


def _host_of(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    except Exception:
        return ""


def _track_vod_host_enter(url: str):
    host = _host_of(url)
    if not host:
        return ""
    clean_url = str(url or "")
    with _active_vod_lock:
        _active_vod_hosts[host] = _active_vod_hosts.get(host, 0) + 1
        if clean_url:
            _active_vod_urls[clean_url] = _active_vod_urls.get(clean_url, 0) + 1
    return (host, clean_url)


def _track_vod_host_exit(handle) -> None:
    if not handle:
        return
    if isinstance(handle, tuple):
        host = handle[0] if len(handle) > 0 else ""
        url = handle[1] if len(handle) > 1 else ""
    else:
        host, url = str(handle or ""), ""
    with _active_vod_lock:
        if host:
            cur = _active_vod_hosts.get(host, 0)
            if cur <= 1:
                _active_vod_hosts.pop(host, None)
            else:
                _active_vod_hosts[host] = cur - 1
        if url:
            cur_u = _active_vod_urls.get(url, 0)
            if cur_u <= 1:
                _active_vod_urls.pop(url, None)
            else:
                _active_vod_urls[url] = cur_u - 1


def _active_host_loads() -> Dict[str, int]:
    """Count active upstream slots per hostname across shared relays and VOD streams."""
    loads: Dict[str, int] = {}
    with _relays_lock:
        relay_urls = {
            getattr(r, "url", "")
            for r in _active_relays.values()
            if r is not None and not getattr(r, "done", False) and getattr(r, "url", "")
        }
    for ru in relay_urls:
        h = _host_of(ru)
        if h:
            loads[h] = loads.get(h, 0) + 1
    with _active_vod_lock:
        for h, cnt in _active_vod_hosts.items():
            if h and cnt > 0:
                loads[h] = loads.get(h, 0) + int(cnt)
    return loads


def active_upstream_connections() -> List[str]:
    """Return one URL per active upstream connection (shared relays count once).

    Used by the controlled offload budget: each relay process/VOD HTTP stream
    consumes a connection slot on its IPTV line even if several viewers share
    the same relay.
    """
    out: List[str] = []
    with _relays_lock:
        relay_urls = [
            getattr(r, "url", "")
            for r in _active_relays.values()
            if r is not None and not getattr(r, "done", False) and getattr(r, "url", "")
        ]
    for ru in relay_urls:
        out.append(ru)
    with _active_vod_lock:
        for u, cnt in _active_vod_urls.items():
            if not u or cnt <= 0:
                continue
            for _ in range(int(cnt)):
                out.append(u)
    return out


def _has_active_relay_for(url: str, start_sec: float = 0.0) -> bool:
    key = url if start_sec <= 0 else f"{url}|seek:{int(start_sec)}"
    with _relays_lock:
        relay = _active_relays.get(key)
        return bool(relay is not None and not relay.done)


def _get_balanced_vod_url(url: str, dead_hosts: Set[str]) -> str:
    now = time.time()
    with _balanced_vod_lock:
        entry = _balanced_vod_cache.get(url)
        if not entry:
            return ""
        chosen, ts = entry
        if (now - ts) > _BALANCED_VOD_TTL or _host_of(chosen) in dead_hosts:
            _balanced_vod_cache.pop(url, None)
            return ""
        return chosen


def _remember_balanced_vod_url(url: str, chosen: str) -> None:
    if not url or not chosen:
        return
    now = time.time()
    with _balanced_vod_lock:
        if len(_balanced_vod_cache) > 512:
            _balanced_vod_cache.clear()
        _balanced_vod_cache[url] = (chosen, now)


def _collect_mirror_candidates(url: str, name: str) -> Tuple[str, str, List[Dict[str, str]]]:
    """Return (primary_quality, primary_health, candidate_dicts) from catalog_db."""
    primary_qual = ""
    primary_health = "unknown"
    raw_cands: List[Dict[str, str]] = []
    seen_urls: Set[str] = {url}

    for ch_row in catalog_db.get_channels_by_urls([url]):
        primary_qual = str(ch_row.get("quality") or "").strip()
        primary_health = str(ch_row.get("health") or "unknown").strip().lower()
        for fb in (ch_row.get("fallbacks") or []):
            fb_u = str(fb.get("url") or "").strip()
            if fb_u and fb_u not in seen_urls:
                seen_urls.add(fb_u)
                raw_cands.append({
                    "url": fb_u,
                    "quality": str(fb.get("quality") or "").strip(),
                    "health": str(fb.get("health") or "unknown").strip().lower(),
                })

    if name:
        mirrors = catalog_db.find_mirrors_by_names([name])
        mir = mirrors.get(catalog_db.norm_text(name))
        if isinstance(mir, dict):
            mir_u = str(mir.get("url") or "").strip()
            if mir_u and mir_u not in seen_urls:
                seen_urls.add(mir_u)
                raw_cands.append({
                    "url": mir_u,
                    "quality": str(mir.get("quality") or "").strip(),
                    "health": str(mir.get("health") or "unknown").strip().lower(),
                })
            for fb in (mir.get("fallbacks") or []):
                fb_u = str(fb.get("url") or "").strip()
                if fb_u and fb_u not in seen_urls:
                    seen_urls.add(fb_u)
                    raw_cands.append({
                        "url": fb_u,
                        "quality": str(fb.get("quality") or "").strip(),
                        "health": str(fb.get("health") or "unknown").strip().lower(),
                    })

    return primary_qual, primary_health, raw_cands


def _select_upstream_url(
    url: str,
    name: str = "",
    start_sec: float = 0.0,
    is_head: bool = False,
    range_hdr: str = "",
) -> Tuple[Optional[str], str]:
    """Select an upstream URL: rescue dead hosts or balance new streams onto less-loaded mirrors."""
    req_host = _host_of(url)
    if not req_host:
        return url, ""

    dead_hosts = set(catalog_db.get_dead_hosts())
    is_vod = _is_vod_url(url)
    if is_vod:
        vscope = catalog_db.vod_scope_of_url(url)
        dead_hosts |= set(catalog_db.get_dead_vod_hosts(scope=vscope))
    req_dead = req_host in dead_hosts

    if not req_dead:
        if is_head or start_sec > 0:
            return url, ""
        if not is_vod and _has_active_relay_for(url, start_sec=0.0):
            return url, ""
        if is_vod:
            pinned = _get_balanced_vod_url(url, dead_hosts)
            if pinned:
                return pinned, ""
            if range_hdr:
                parsed = _parse_byte_range_header(range_hdr)
                if parsed and (parsed[0] == "suffix" or (parsed[1] is not None and parsed[1] > 0)):
                    return url, ""
        loads = _active_host_loads()
        req_load = loads.get(req_host, 0)
        if req_load <= 0 or not catalog_db.db_exists():
            return url, ""
    else:
        loads = _active_host_loads()
        req_load = loads.get(req_host, 0)

    health_rank_map = {"ok": 0, "unknown": 1, "unstable": 2}

    def _score_candidates(cands: List[Dict[str, str]]) -> List[Tuple[int, int, int, str]]:
        out_scored: List[Tuple[int, int, int, str]] = []
        for idx, c in enumerate(cands):
            safe_u = is_safe_remote_url(c["url"], schemes=("http", "https", "rtsp"))
            if not safe_u:
                continue
            ch = _host_of(safe_u)
            if not ch or ch in dead_hosts:
                continue
            h_stat = c.get("health") or "unknown"
            if h_stat == "bad":
                continue
            if not req_dead:
                if h_stat == "unstable" and primary_health != "unstable":
                    continue
                c_qual = c.get("quality") or ""
                if primary_qual and primary_qual != "Auto" and c_qual and c_qual != "Auto" and c_qual != primary_qual:
                    continue
            c_load = loads.get(ch, 0)
            if not req_dead and c_load >= req_load:
                continue
            hr = health_rank_map.get(h_stat, 1)
            out_scored.append((c_load, hr, idx, safe_u))
        return out_scored

    primary_qual, primary_health, raw_cands = _collect_mirror_candidates(url, name)
    scored = _score_candidates(raw_cands)
    if not scored and req_dead and is_vod and name and catalog_db.db_exists():
        from core import xtream_series

        if xtream_series.expand_show_for_episode_name(name) > 0:
            primary_qual, primary_health, raw_cands = _collect_mirror_candidates(url, name)
            scored = _score_candidates(raw_cands)

    if not scored:
        # Attempt the direct upstream URL rather than blind-failing with 404 when
        # no healthy mirror exists; host_health entries can reflect transient flaps.
        return url, ""

    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    best_load, _, _, best_url = scored[0]
    if is_vod and not req_dead:
        _remember_balanced_vod_url(url, best_url)
    return best_url, ("dead_host" if req_dead else "balanced")

# Total media duration & codec metadata per VOD URL.
_duration_lock = threading.Lock()
_duration_cache: Dict[str, Tuple[float, float]] = {}
_codec_cache: Dict[str, Tuple[str, str, float]] = {}
_dim_cache: Dict[str, Tuple[int, int, float]] = {}
_probe_inflight: Dict[str, threading.Event] = {}

_vod_fmp4_lock = threading.Lock()
_active_vod_fmp4: Dict[str, Tuple[subprocess.Popen, str]] = {}

_vod_status_lock = threading.Lock()
_dead_vod_cache: Dict[str, Tuple[float, int]] = {}
_ok_vod_cache: Dict[str, float] = {}

_resolved_vod_lock = threading.Lock()
_resolved_vod_cache: Dict[str, Tuple[str, float]] = {}
_RESOLVED_VOD_TTL = 900.0


def _get_cached_vod_final_url(url: str) -> str:
    if not url:
        return ""
    now = time.time()
    with _resolved_vod_lock:
        entry = _resolved_vod_cache.get(url)
        if not entry:
            return ""
        final_url, ts = entry
        if (now - ts) > _RESOLVED_VOD_TTL:
            _resolved_vod_cache.pop(url, None)
            return ""
        return final_url


def _remember_vod_final_url(url: str, final_url: str) -> None:
    if not url or not final_url or final_url == url:
        return
    if not final_url.lower().startswith(("http://", "https://")):
        return
    now = time.time()
    with _resolved_vod_lock:
        if len(_resolved_vod_cache) > 512:
            _resolved_vod_cache.clear()
        _resolved_vod_cache[url] = (final_url, now)


def _forget_vod_final_url(url: str, final_url: str = "") -> None:
    if not url:
        return
    with _resolved_vod_lock:
        cur = _resolved_vod_cache.get(url)
        if not cur:
            return
        if not final_url or cur[0] == final_url:
            _resolved_vod_cache.pop(url, None)


def _record_vod_status(url: str, status_code: int = 0, ok: bool = False) -> None:
    if not url:
        return
    now = time.time()
    with _vod_status_lock:
        if ok:
            _dead_vod_cache.pop(url, None)
            if len(_ok_vod_cache) > 512:
                _ok_vod_cache.clear()
            _ok_vod_cache[url] = now
        elif int(status_code or 0) in (404, 410):
            _ok_vod_cache.pop(url, None)
            if len(_dead_vod_cache) > 512:
                _dead_vod_cache.clear()
            _dead_vod_cache[url] = (now, int(status_code))


def _get_cached_dead_vod(url: str) -> Optional[int]:
    if not url:
        return None
    now = time.time()
    with _vod_status_lock:
        entry = _dead_vod_cache.get(url)
        if not entry:
            return None
        if (now - entry[0]) > 90.0:
            _dead_vod_cache.pop(url, None)
            return None
        return entry[1]


def _ensure_vod_fmp4_reachable(url: str) -> Optional[int]:
    """Fail fast with real HTTP 404/410 before sending chunked 200 headers on dead VODs."""
    dead_code = _get_cached_dead_vod(url)
    if dead_code:
        return dead_code
    now = time.time()
    with _vod_status_lock:
        ok_ts = _ok_vod_cache.get(url)
        if ok_ts and (now - ok_ts) < 600.0:
            return None
    hdrs = {
        'User-Agent': _VOD_BROWSER_UA,
        'Range': 'bytes=0-63',
        'Connection': 'close',
    }
    last_code = 0
    for cand in _candidate_upstream_urls(url):
        try:
            req = urllib.request.Request(cand, headers=hdrs, method='GET')
            with urllib.request.urlopen(req, timeout=5.0, context=_SSL_CTX) as resp:
                st = int(getattr(resp, 'status', 200) or 200)
                if st in (200, 206):
                    cl = str((resp.headers.get('Content-Length') if resp.headers else '') or '').strip()
                    if cl == '0':
                        # HTTP 200 placeholder with an empty body is a dead file; try next mirror.
                        last_code = 502
                        continue
                    _record_vod_status(url, ok=True)
                    return None
        except urllib.error.HTTPError as he:
            code = int(getattr(he, 'code', 0) or 0)
            try:
                he.close()
            except Exception:
                pass
            if code in (200, 206, 416, 429):
                _record_vod_status(url, ok=True)
                return None
            last_code = code
            if code not in (404, 410):
                break
        except Exception:
            break
    if last_code in (404, 410):
        _record_vod_status(url, status_code=last_code, ok=False)
        catalog_db.note_host_probe(url, ok=False, status_code=last_code)
        health_registry.record_feedback(url=url, event="bad", notify=False)
        return last_code
    if last_code in (401, 403):
        catalog_db.note_host_probe(url, ok=False, status_code=last_code)
        health_registry.record_feedback(url=url, event="bad", notify=False)
        return last_code
    if last_code == 502:
        catalog_db.note_host_probe(url, ok=False, status_code=502)
        return 502
    return None


_XTREAM_TS_RE = re.compile(r"^(https?://[^/]+)/([^/]+)/([^/]+)/(\d+)\.ts(?:\?.*)?$", re.I)
_VOD_EXT_RE = re.compile(r"\.(?:mp4|m4v|mkv|avi|mov|flv|webm)(?:\?.*)?$", re.I)
_BROWSER_VOD_EXT_RE = re.compile(r"\.(?:mp4|m4v|webm|mov)(?:\?.*)?$", re.I)
_VOD_BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE


def _is_hls_url(url: str) -> bool:
    lower = (url or "").lower()
    return ".m3u8" in lower or "/hls/" in lower or "playlist.m3u" in lower


def _is_vod_url(url: str) -> bool:
    lower = (url or "").lower()
    if _is_hls_url(lower):
        return False
    if _VOD_EXT_RE.search(lower):
        return True
    path = urllib.parse.urlsplit(lower).path
    return ("/movie/" in path or "/series/" in path) and not path.endswith(".ts")


def _is_direct_browser_vod_url(url: str) -> bool:
    lower = (url or "").lower()
    if _is_hls_url(lower):
        return False
    return bool(_BROWSER_VOD_EXT_RE.search(lower))


def _probe_vod_codecs(url: str, timeout: float = 10.0) -> Tuple[str, str]:
    """Return cached (video_codec, audio_codec) for a VOD URL via ffprobe."""
    now = time.time()
    wait_ev: Optional[threading.Event] = None
    own_ev: Optional[threading.Event] = None
    with _duration_lock:
        cached = _codec_cache.get(url)
        if cached and (now - cached[2]) < 6 * 3600:
            return cached[0], cached[1]
        wait_ev = _probe_inflight.get(url)
        if wait_ev is None:
            own_ev = threading.Event()
            _probe_inflight[url] = own_ev
    if wait_ev is not None:
        wait_ev.wait(timeout=min(12.0, float(timeout or 10.0)))
        now2 = time.time()
        with _duration_lock:
            cached2 = _codec_cache.get(url)
            if cached2 and (now2 - cached2[2]) < 6 * 3600:
                return cached2[0], cached2[1]
        return "", ""
    v_codec, a_codec = "", ""
    v_width, v_height = 0, 0
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error",
                "-user_agent", _VOD_BROWSER_UA,
                "-rw_timeout", "8000000",
                "-probesize", "2000000",
                "-analyzeduration", "2000000",
                "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
                "-of", "json",
                url,
            ],
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        ).decode("utf-8", errors="ignore")
        data = json.loads(out or "{}") or {}
        for s in data.get("streams") or []:
            ctype = (s.get("codec_type") or "").lower()
            cname = (s.get("codec_name") or "").lower()
            if ctype == "video" and not v_codec:
                v_codec = cname
                try:
                    v_width = int(s.get("width") or 0)
                    v_height = int(s.get("height") or 0)
                except (TypeError, ValueError):
                    v_width, v_height = 0, 0
            elif ctype == "audio" and not a_codec:
                a_codec = cname
        try:
            dur = float((data.get("format") or {}).get("duration") or 0.0)
            if 0 < dur < 24 * 3600:
                with _duration_lock:
                    _duration_cache[url] = (round(dur, 1), now)
        except (TypeError, ValueError):
            pass
    except Exception:
        return "", ""
    finally:
        if own_ev is not None:
            with _duration_lock:
                if _probe_inflight.get(url) is own_ev:
                    _probe_inflight.pop(url, None)
            own_ev.set()
    if v_codec or a_codec:
        with _duration_lock:
            _codec_cache[url] = (v_codec, a_codec, now)
            if v_width > 0 or v_height > 0:
                _dim_cache[url] = (v_width, v_height, now)
            if len(_codec_cache) > 500:
                oldest = sorted(_codec_cache.items(), key=lambda kv: kv[1][2])[:100]
                for key, _ in oldest:
                    _codec_cache.pop(key, None)
                    _dim_cache.pop(key, None)
    return v_codec, a_codec


def _cached_vod_dims(url: str) -> Tuple[int, int]:
    now = time.time()
    with _duration_lock:
        rec = _dim_cache.get(url)
        if rec and (now - rec[2]) < 6 * 3600:
            return rec[0], rec[1]
    return 0, 0


def _vod_needs_browser_transcode(url: str, allow_hevc: bool = False) -> bool:
    """Return True when VOD streams require transcoding for the target client."""
    v_codec, a_codec = _probe_vod_codecs(url, timeout=10.0)
    ok_v = ('h264', 'vp8', 'vp9', 'av1', 'hevc', 'h265') if allow_hevc else ('h264', 'vp8', 'vp9', 'av1')
    if v_codec and v_codec not in ok_v:
        return True
    if a_codec and a_codec not in ('aac', 'mp3', 'opus'):
        return True
    return False


def _candidate_upstream_urls(url: str) -> List[str]:
    """For Xtream-style /user/pass/id.ts URLs that close TCP every ~2-3s, try HLS /live/...m3u8 first with raw .ts fallback."""
    cleaned = (url or "").strip()
    m = _XTREAM_TS_RE.match(cleaned)
    if m and m.group(2).lower() not in ("live", "movie", "series", "hls"):
        origin, user, pwd, sid = m.groups()
        return [f"{origin}/live/{user}/{pwd}/{sid}.m3u8", cleaned]
    return [cleaned]


def _fetch_text_follow_redirect(url: str, timeout: float = 6.0) -> Tuple[str, str]:
    """Fetch an M3U8 playlist starting from the canonical URL so rotating 302 tokens stay fresh."""
    req = urllib.request.Request(url, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"})
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        final_url = resp.geturl() or url
        body = resp.read(524288).decode("utf-8", errors="ignore")
        return final_url, body


def _parse_media_playlist(text: str, base_url: str) -> Tuple[bool, bool, Optional[str], float, List[Tuple[str, str]]]:
    """Inspect HLS playlist text.

    Returns (use_native_ffmpeg, ended, variant_url, target_duration, segments[(dedupe_key, url)]).
    """
    if "#EXTM3U" not in text[:512]:
        return True, False, None, 4.0, []
    if "#EXT-X-KEY" in text or "#EXT-X-MAP" in text:
        return True, False, None, 4.0, []

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    target_dur = 4.0
    media_seq: Optional[int] = None
    ended = False
    is_variant_next = False
    segments: List[Tuple[str, str]] = []

    for ln in lines:
        if ln.startswith("#EXT-X-TARGETDURATION:"):
            try:
                target_dur = max(1.0, float(ln.split(":", 1)[1].strip()))
            except Exception:
                pass
        elif ln.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                media_seq = int(ln.split(":", 1)[1].strip())
            except Exception:
                pass
        elif ln == "#EXT-X-ENDLIST":
            ended = True
        elif ln.startswith("#EXT-X-STREAM-INF"):
            is_variant_next = True
        elif ln.startswith("#"):
            continue
        else:
            abs_u = urllib.parse.urljoin(base_url, ln)
            if is_variant_next:
                return False, False, abs_u, target_dur, []
            if media_seq is not None:
                key = f"seq:{media_seq + len(segments)}"
            else:
                key = "path:" + (urllib.parse.urlsplit(abs_u).path or ln)
            segments.append((key, abs_u))

    return False, ended, None, target_dur, segments


_TS_PACKET_SIZE = 188
_TS_VIDEO_STREAM_TYPES = {0x01, 0x02, 0x10, 0x1B, 0x24}


def _sync_ts_offset(buf: bytes) -> int:
    """Return byte index of first valid 188-byte MPEG-TS sync byte (0x47)."""
    n = len(buf)
    i = 0
    while i < n:
        pos = buf.find(0x47, i)
        if pos < 0:
            return n
        if pos + _TS_PACKET_SIZE >= n:
            return pos
        if buf[pos + _TS_PACKET_SIZE] == 0x47:
            return pos
        i = pos + 1
    return n


def _ts_payload_offset(pkt: bytes) -> int:
    """Compute payload start offset inside a 188-byte TS packet, or 188 if absent."""
    afc = (pkt[3] >> 4) & 0x3
    if not (afc & 1):
        return _TS_PACKET_SIZE
    off = 4
    if afc & 2:
        off = 5 + pkt[4]
    return off if off < _TS_PACKET_SIZE else _TS_PACKET_SIZE


def _extract_pmt_pid(pkt: bytes) -> Optional[int]:
    """Parse PMT PID from a 188-byte PAT packet."""
    off = _ts_payload_offset(pkt)
    if off >= _TS_PACKET_SIZE:
        return None
    off += 1 + pkt[off]  # skip pointer_field
    if off + 8 >= _TS_PACKET_SIZE or pkt[off] != 0x00:
        return None
    sec_len = ((pkt[off + 1] & 0x0F) << 8) | pkt[off + 2]
    end = min(184, off + 3 + sec_len - 4)
    p = off + 8
    while p + 4 <= end:
        prog_num = (pkt[p] << 8) | pkt[p + 1]
        pid = ((pkt[p + 2] & 0x1F) << 8) | pkt[p + 3]
        if prog_num != 0:
            return pid
        p += 4
    return None


def _extract_video_pid(pkt: bytes) -> Optional[int]:
    """Parse primary video PID from a 188-byte PMT packet."""
    off = _ts_payload_offset(pkt)
    if off >= _TS_PACKET_SIZE:
        return None
    off += 1 + pkt[off]  # skip pointer_field
    if off + 12 > _TS_PACKET_SIZE or pkt[off] != 0x02:
        return None
    sec_len = ((pkt[off + 1] & 0x0F) << 8) | pkt[off + 2]
    prog_info_len = ((pkt[off + 10] & 0x0F) << 8) | pkt[off + 11]
    end = min(184, off + 3 + sec_len - 4)
    p = off + 12 + prog_info_len
    while p + 5 <= end:
        stype = pkt[p]
        epid = ((pkt[p + 1] & 0x1F) << 8) | pkt[p + 2]
        es_len = ((pkt[p + 3] & 0x0F) << 8) | pkt[p + 4]
        if stype in _TS_VIDEO_STREAM_TYPES:
            return epid
        p += 5 + es_len
    return None


def _ts_diff_33bit(pts_a: int, pts_b: int) -> int:
    """Signed 33-bit MPEG-TS timestamp difference (pts_a - pts_b) in 90kHz ticks."""
    return ((pts_a - pts_b + (1 << 32)) % (1 << 33)) - (1 << 32)


def _parse_pes_pts_dts(pkt: bytes) -> Optional[Tuple[int, int]]:
    """Return (pts, dts) in 90kHz ticks from a 188-byte TS PUSI packet, or None."""
    if len(pkt) < _TS_PACKET_SIZE or pkt[0] != 0x47 or not (pkt[1] & 0x40):
        return None
    off = _ts_payload_offset(pkt)
    if off + 14 > _TS_PACKET_SIZE or pkt[off:off + 3] != b'\x00\x00\x01':
        return None
    flags2 = pkt[off + 7]
    pts_dts_flag = (flags2 >> 6) & 0x3
    if pts_dts_flag not in (2, 3):
        return None
    b = pkt[off + 9:off + 14]
    pts = (((b[0] >> 1) & 0x07) << 30) | (b[1] << 22) | (((b[2] >> 1) & 0x7F) << 15) | (b[3] << 7) | ((b[4] >> 1) & 0x7F)
    if pts_dts_flag == 3 and off + 19 <= _TS_PACKET_SIZE:
        d = pkt[off + 14:off + 19]
        dts = (((d[0] >> 1) & 0x07) << 30) | (d[1] << 22) | (((d[2] >> 1) & 0x7F) << 15) | (d[3] << 7) | ((d[4] >> 1) & 0x7F)
    else:
        dts = pts
    return pts, dts


class _LeadingAudioTsAligner:
    """Drop leading audio TS packets earlier than the initial video frame before fMP4 muxing.

    FFmpeg MPEG-TS interleaving frequently places audio PES packets 80-500ms ahead
    of the first video keyframe at byte offset. With `-avoid_negative_ts make_zero`
    in the fMP4 remuxer, that shifts frame 0 video duration out by 80-500ms and leaves
    audio permanently ahead of video. After aligning the first audio PES packet per
    audio PID to >= initial video TS - 10ms, becomes a zero-cost passthrough.
    """

    def __init__(self, max_probe_bytes: int = 262144) -> None:
        self._finished = False
        self._tail = bytearray()
        self._pre_buf = bytearray()
        self._max_probe_bytes = max_probe_bytes
        self.pmt_pid: Optional[int] = None
        self.video_pid: Optional[int] = None
        self.v0_ts: Optional[int] = None
        self._skip_pids: Set[int] = set()
        self._kept_pids: Set[int] = set()

    def _inspect_pkt(self, pkt: bytes) -> None:
        pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
        pusi = bool(pkt[1] & 0x40)
        afc = (pkt[3] >> 4) & 0x3
        if pid == 0 and pusi and (afc & 1):
            pmt = _extract_pmt_pid(pkt)
            if pmt is not None:
                self.pmt_pid = pmt
        elif self.pmt_pid is not None and pid == self.pmt_pid and pusi and (afc & 1):
            vpid = _extract_video_pid(pkt)
            if vpid is not None:
                self.video_pid = vpid
        elif self.video_pid is not None and pid == self.video_pid and self.v0_ts is None:
            ts = _parse_pes_pts_dts(pkt)
            if ts is not None:
                pts, dts = ts
                self.v0_ts = dts if _ts_diff_33bit(dts, pts) < 0 else pts

    def _filter_aligned(self, raw: bytes) -> bytes:
        out = bytearray()
        for pos in range(0, len(raw), _TS_PACKET_SIZE):
            pkt = raw[pos:pos + _TS_PACKET_SIZE]
            if pkt[0] != 0x47:
                continue
            pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
            if pid in (0, self.pmt_pid, self.video_pid, 0x1FFF):
                out.extend(pkt)
                continue
            if pid in self._kept_pids:
                out.extend(pkt)
                continue
            pusi = bool(pkt[1] & 0x40)
            if pusi:
                ts = _parse_pes_pts_dts(pkt)
                if ts is not None:
                    pts, _dts = ts
                    # Allow up to 10ms (900 ticks @ 90kHz) pre-roll; discard earlier audio PES.
                    if _ts_diff_33bit(pts, self.v0_ts) < -900:  # type: ignore[arg-type]
                        self._skip_pids.add(pid)
                        continue
                    self._skip_pids.discard(pid)
                    self._kept_pids.add(pid)
                    out.extend(pkt)
                    continue
            if pid in self._skip_pids or pid not in self._kept_pids:
                continue
            out.extend(pkt)
        return bytes(out)

    def feed(self, data: bytes) -> bytes:
        if not data or self._finished:
            return data
        self._tail.extend(data)
        sync = _sync_ts_offset(self._tail)
        if sync > 0:
            del self._tail[:sync]
        avail = (len(self._tail) // _TS_PACKET_SIZE) * _TS_PACKET_SIZE
        if avail <= 0:
            return b''
        raw = bytes(self._tail[:avail])
        del self._tail[:avail]

        if self.v0_ts is None:
            for pos in range(0, len(raw), _TS_PACKET_SIZE):
                pkt = raw[pos:pos + _TS_PACKET_SIZE]
                self._inspect_pkt(pkt)
                if self.v0_ts is not None:
                    break
            if self.v0_ts is None:
                self._pre_buf.extend(raw)
                if len(self._pre_buf) >= self._max_probe_bytes:
                    # Audio-only / no-video fallback: flush intact.
                    flushed = bytes(self._pre_buf) + bytes(self._tail)
                    self._pre_buf.clear()
                    self._tail.clear()
                    self._finished = True
                    return flushed
                return b''
            raw = bytes(self._pre_buf) + raw
            self._pre_buf.clear()

        filtered = self._filter_aligned(raw)
        if self._kept_pids:
            # Audio stream reached >= initial video PTS; switch to zero-overhead passthrough.
            tail_rest = bytes(self._tail)
            self._tail.clear()
            self._finished = True
            return filtered + tail_rest
        return filtered


class _TsKeyframeChunker:
    """Align MPEG-TS output to 188-byte boundaries and split cleanly at video keyframes."""

    def __init__(self) -> None:
        self._tail = bytearray()
        self.pat_pkt: Optional[bytes] = None
        self.pmt_pkt: Optional[bytes] = None
        self.pmt_pid: Optional[int] = None
        self.video_pid: Optional[int] = None

    def feed(self, data: bytes) -> List[Tuple[bytes, Optional[bytes]]]:
        if not data:
            return []
        self._tail.extend(data)
        sync = _sync_ts_offset(self._tail)
        if sync > 0:
            del self._tail[:sync]
        avail = (len(self._tail) // _TS_PACKET_SIZE) * _TS_PACKET_SIZE
        if avail <= 0:
            return []

        raw = bytes(self._tail[:avail])
        del self._tail[:avail]

        out: List[Tuple[bytes, Optional[bytes]]] = []
        cur = bytearray()
        pending_hdr: Optional[bytes] = None

        for pos in range(0, len(raw), _TS_PACKET_SIZE):
            pkt = raw[pos:pos + _TS_PACKET_SIZE]
            if pkt[0] != 0x47:
                continue
            pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
            pusi = bool(pkt[1] & 0x40)
            afc = (pkt[3] >> 4) & 0x3

            if pid == 0 and pusi and (afc & 1):
                self.pat_pkt = pkt
                pmt = _extract_pmt_pid(pkt)
                if pmt is not None:
                    self.pmt_pid = pmt
            elif self.pmt_pid is not None and pid == self.pmt_pid and pusi and (afc & 1):
                self.pmt_pkt = pkt
                vpid = _extract_video_pid(pkt)
                if vpid is not None:
                    self.video_pid = vpid

            is_rai = (
                bool(afc & 2)
                and pkt[4] > 0
                and bool(pkt[5] & 0x40)
                and (self.video_pid is None or pid == self.video_pid)
            )
            if is_rai and self.pat_pkt and self.pmt_pkt:
                if cur:
                    out.append((bytes(cur), pending_hdr))
                    cur = bytearray()
                pending_hdr = self.pat_pkt + self.pmt_pkt

            cur.extend(pkt)
            if len(cur) >= 32768:
                out.append((bytes(cur), pending_hdr))
                cur = bytearray()
                pending_hdr = None

        if cur:
            out.append((bytes(cur), pending_hdr))
        return out


class StreamRelay:
    """Single-upstream FFmpeg relay shared across dual TV WebKit/native-player connections.

    A relay is keyed by stream URL, not by device. Watch time from the shared
    upstream is credited to every device that currently has a real subscriber
    on this relay (plus the relay creator as fallback). Two devices watching
    the same channel at the same time therefore both receive the duration;
    a device joining midway can inherit at most one reporting interval.
    """

    def __init__(
        self,
        url: str,
        name: str = "",
        group: str = "",
        logo: str = "",
        start_offset: float = 0.0,
        device_id: str = DEFAULT_DEVICE_ID,
        night_mode: bool = False,
    ) -> None:
        self.url = url
        self.key = url
        self.device_id = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
        self.start_offset = max(0.0, float(start_offset or 0.0))
        self.night_mode = bool(night_mode)
        self.name = (name or "").strip()
        self.group = (group or "").strip()
        self.logo = (logo or "").strip()
        self.candidate_urls = _candidate_upstream_urls(url)
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.chunks: deque = deque(maxlen=1024)  # ~32MB sliding TS-aligned buffer for live TV & VOD
        self._gop_points: deque = deque(maxlen=48)
        self._gop_headers: Dict[int, bytes] = {}
        self.seq = 0
        self.subscribers = 0
        self.real_subscribers = 0
        self._saw_real_subscriber = False
        self.empty_since: Optional[float] = None
        self.done = False
        self.proc: Optional[subprocess.Popen] = None
        self.sid: int = 0
        self.err_lines: deque = deque(maxlen=6)
        self._stop_flag = False
        self._stop_event = threading.Event()
        self._clean_stop = False
        self._offline_timeout = False
        self._start_wall = time.time()
        self._upstream_alive_ts = self._start_wall
        self._reported_watch_sec: float = 0.0
        self._watch_session_devices: Set[str] = set()
        self._device_subs: Dict[str, int] = {}
        self._seen_devices: Set[str] = set()
        self._start_process()

    def _build_ffmpeg_cmd(self, target_url: str, stdin_pipe: bool = False) -> List[str]:
        is_hls = (not stdin_pipe) and _is_hls_url(target_url)
        user_agent = (
            'VLC/3.0.18 LibVLC/3.0.18'
            if is_hls else
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        ffmpeg_cmd = [
            get_ffmpeg_binary(),
            '-hide_banner',
            '-loglevel', 'warning',
            '-dts_delta_threshold', '3600',
        ]
        if self.start_offset > 0:
            ffmpeg_cmd.extend(['-noaccurate_seek', '-ss', str(int(self.start_offset))])
        if stdin_pipe:
            # Live HLS segments fed by _feed_hls_loop already follow origin cadence;
            # forcing -readrate on pipe:0 creates artificial 10s stalls on jitter.
            if self.start_offset > 0:
                ffmpeg_cmd.extend([
                    '-readrate', '1.0',
                    '-readrate_initial_burst', '24',
                ])
            ffmpeg_cmd.extend([
                '-fflags', '+discardcorrupt',
                '-probesize', '250000',
                '-analyzeduration', '600000',
                '-f', 'mpegts',
                '-i', 'pipe:0',
            ])
        else:
            if _is_vod_url(target_url) or self.start_offset > 0:
                ffmpeg_cmd.extend([
                    '-readrate', '1.0',
                    '-readrate_initial_burst', '24',
                ])
            ffmpeg_cmd.extend([
                '-timeout', '6000000',
                '-rw_timeout', '6000000',
            ])
            # Avoid -reconnect_streamed on direct .ts endpoints so bursty servers don't loop 2s forever
            if is_hls:
                ffmpeg_cmd.extend([
                    '-reconnect', '1',
                    '-reconnect_delay_max', '3',
                    '-reconnect_on_http_error', '5xx',
                ])
            elif _is_vod_url(target_url):
                ffmpeg_cmd.extend([
                    '-reconnect', '1',
                    '-reconnect_streamed', '1',
                    '-reconnect_delay_max', '3',
                    '-reconnect_on_http_error', '5xx',
                ])
            ffmpeg_cmd.extend([
                '-probesize', '2000000' if _is_vod_url(target_url) else '350000',
                '-analyzeduration', '2000000' if _is_vod_url(target_url) else '800000',
                '-user_agent', user_agent,
                '-i', target_url,
            ])
        vod_audio_copy = False
        if _is_vod_url(target_url) and not getattr(self, "night_mode", False) and not stdin_pipe:
            with _duration_lock:
                cached_codecs = _codec_cache.get(target_url)
            if cached_codecs and (time.time() - cached_codecs[2]) < 6 * 3600:
                if str(cached_codecs[1] or "").lower() in ("aac", "mp3"):
                    vod_audio_copy = True
        ffmpeg_cmd.extend([
            '-map', '0:v:0?',
            '-map', '0:a:0?',
            '-c:v', 'copy',
        ])
        if vod_audio_copy:
            ffmpeg_cmd.extend(['-c:a', 'copy'])
        else:
            ffmpeg_cmd.extend([
                '-c:a', 'aac',
                '-b:a', '192k',
                '-ar', '44100',
                '-ac', '2',
                '-af', f"{_NIGHT_AUDIO_AF},aresample=async=1000" if getattr(self, "night_mode", False) else "aresample=async=1000",
            ])
        ffmpeg_cmd.extend([
            '-avoid_negative_ts', 'make_zero',
            '-max_muxing_queue_size', '1024',
            '-f', 'mpegts',
            '-pes_payload_size', '0',
            '-flush_packets', '1',
            '-max_delay', '100000',
            '-mpegts_flags', '+resend_headers+initial_discontinuity',
            'pipe:1'
        ])
        return ffmpeg_cmd

    def _launch_ffmpeg(self, target_url: str, stdin_pipe: bool = False) -> subprocess.Popen:
        popen_kwargs = {
            'stdout': subprocess.PIPE,
            'stderr': subprocess.PIPE,
        }
        if stdin_pipe:
            popen_kwargs['stdin'] = subprocess.PIPE
        if os.name != 'nt':
            popen_kwargs['start_new_session'] = True
        proc = subprocess.Popen(self._build_ffmpeg_cmd(target_url, stdin_pipe=stdin_pipe), **popen_kwargs)
        self.proc = proc
        register_stream(proc)
        if self._stop_flag:
            unregister_stream(proc)
            kill_process(proc)
        else:
            threading.Thread(target=self._drain_stderr, args=(proc,), daemon=True).start()
        return proc

    def _feed_hls_loop(self, hls_url: str, proc: subprocess.Popen, init_base: str, init_text: str) -> None:
        """Progressively fetch HLS segments chunk-by-chunk (188B-aligned, monotonic seq) into FFmpeg."""
        seen_order: deque = deque(maxlen=150)
        seen_set = set()
        highest_seq: Optional[int] = None
        variant_url: Optional[str] = None
        first_poll = True
        err_streak = 0
        cur_base, cur_text = init_base, init_text
        chunk_q: "queue.Queue[Optional[Tuple[bytes, float, int]]]" = queue.Queue(maxsize=512)
        seg_idx = [0]

        def _parse_seq_num(key: str) -> Optional[int]:
            if key.startswith("seq:"):
                try:
                    return int(key[4:])
                except ValueError:
                    return None
            return None

        def _mark_seen(key: str, snum: Optional[int]) -> None:
            nonlocal highest_seq
            if key not in seen_set:
                if len(seen_order) == seen_order.maxlen:
                    seen_set.discard(seen_order[0])
                seen_order.append(key)
                seen_set.add(key)
            if snum is not None:
                highest_seq = snum if highest_seq is None else max(highest_seq, snum)

        def _download_segment(seg_url: str, seg_pace_sec: float = 0.0) -> Tuple[bool, bool]:
            """Stream TS-aligned chunks to chunk_q. Returns (ok, sent_any_bytes)."""
            safe_seg = is_safe_remote_url(seg_url)
            if not safe_seg:
                return False, False
            req = urllib.request.Request(safe_seg, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"})
            sent_any = False
            ts_rem = bytearray()
            synced = False
            try:
                with safe_urlopen(req, timeout=8.0, context=_SSL_CTX) as sresp:
                    if sresp.status != 200:
                        return False, False
                    hdrs = getattr(sresp, "headers", None)
                    try:
                        clen = int(hdrs.get("Content-Length") or 0) if hdrs else 0
                    except (TypeError, ValueError, AttributeError):
                        clen = 0
                    est_bytes = max(clen, 393216) if seg_pace_sec > 0 else 0
                    while not self._stop_flag and proc.poll() is None:
                        chunk = sresp.read(32768)
                        if not chunk:
                            break
                        ts_rem.extend(chunk)
                        if not synced:
                            if len(ts_rem) <= _TS_PACKET_SIZE:
                                continue
                            off = _sync_ts_offset(ts_rem)
                            if off > 0:
                                del ts_rem[:off]
                            if len(ts_rem) > _TS_PACKET_SIZE and ts_rem[0] == 0x47 and ts_rem[_TS_PACKET_SIZE] == 0x47:
                                synced = True
                            else:
                                continue
                        avail = (len(ts_rem) // _TS_PACKET_SIZE) * _TS_PACKET_SIZE
                        if avail <= 0:
                            continue
                        aligned = bytes(ts_rem[:avail])
                        del ts_rem[:avail]
                        sent_any = True
                        self._upstream_alive_ts = time.time()
                        while not self._stop_flag and proc.poll() is None:
                            try:
                                chunk_q.put((aligned, seg_pace_sec, est_bytes), timeout=0.5)
                                break
                            except queue.Full:
                                continue
                if not synced and len(ts_rem) >= _TS_PACKET_SIZE:
                    off = _sync_ts_offset(ts_rem)
                    if off > 0:
                        del ts_rem[:off]
                    avail = (len(ts_rem) // _TS_PACKET_SIZE) * _TS_PACKET_SIZE
                    if avail > 0 and ts_rem[0] == 0x47:
                        aligned = bytes(ts_rem[:avail])
                        sent_any = True
                        while not self._stop_flag and proc.poll() is None:
                            try:
                                chunk_q.put((aligned, seg_pace_sec, 0), timeout=0.5)
                                break
                            except queue.Full:
                                continue
                return sent_any, sent_any
            except Exception:
                return False, sent_any

        def _stdin_writer() -> None:
            slice_bytes = (24576 // _TS_PACKET_SIZE) * _TS_PACKET_SIZE
            try:
                while not self._stop_flag and proc.poll() is None:
                    try:
                        item = chunk_q.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    if item is None:
                        break
                    chunk_data, seg_pace, est_bytes = item
                    if not proc.stdin:
                        continue
                    # Smooth out long-segment HLS bursts (e.g. 10s segments downloading in 0.4s)
                    # so Samsung TVs never see 9s dead-air TCP gaps after initial startup.
                    if seg_pace > 0.0 and est_bytes > 0:
                        qdepth = chunk_q.qsize()
                        rate_scale = 0.4 if qdepth >= 64 else 1.0
                        eff_pace = seg_pace * rate_scale
                        pos = 0
                        total_c = len(chunk_data)
                        while pos < total_c and not self._stop_flag and proc.poll() is None:
                            sub = chunk_data[pos:pos + slice_bytes]
                            pos += len(sub)
                            proc.stdin.write(sub)
                            proc.stdin.flush()
                            self._upstream_alive_ts = time.time()
                            wait_dt = eff_pace * (len(sub) / float(max(est_bytes, len(sub))))
                            if wait_dt >= 0.015 and chunk_q.qsize() < 96:
                                self._sleep_interruptible(min(0.45, wait_dt))
                    else:
                        proc.stdin.write(chunk_data)
                        proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass
            finally:
                if proc.stdin:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass

        writer_thread = threading.Thread(target=_stdin_writer, daemon=True)
        writer_thread.start()

        try:
            while not self._stop_flag and proc.poll() is None:
                if cur_text is None:
                    try:
                        poll_src = variant_url or hls_url
                        cur_base, cur_text = _fetch_text_follow_redirect(poll_src, timeout=6.0)
                        err_streak = 0
                    except Exception:
                        # If cached variant expired, reset to root URL for fresh 302 token
                        if variant_url:
                            variant_url = None
                        err_streak += 1
                        if first_poll or err_streak >= 4:
                            break
                        self._sleep_interruptible(1.5)
                        continue

                use_native, ended, sub_variant, target_dur, segments = _parse_media_playlist(cur_text, cur_base)
                cur_text = None
                if use_native:
                    break
                if sub_variant:
                    variant_url = sub_variant
                    continue

                if highest_seq is not None and segments:
                    seq_nums = [s for s in (_parse_seq_num(k) for k, _ in segments) if s is not None]
                    if seq_nums and max(seq_nums) + 20 < highest_seq:
                        # Origin encoder restarted sequence numbering from zero.
                        seen_order.clear()
                        seen_set.clear()
                        highest_seq = None

                if first_poll:
                    init_keep = 3
                    if len(segments) > init_keep:
                        segments = segments[-init_keep:]
                first_poll = False

                fetched_any = False
                for idx_s, (seg_key, seg_url) in enumerate(segments):
                    if self._stop_flag or proc.poll() is not None:
                        break
                    snum = _parse_seq_num(seg_key)
                    if seg_key in seen_set or (snum is not None and highest_seq is not None and snum <= highest_seq):
                        continue

                    seg_pace = 0.0
                    if not ended and target_dur >= 6.0 and seg_idx[0] >= 1:
                        seg_pace = max(3.5, min(9.2, target_dur * 0.90))
                    seg_idx[0] += 1
                    ok, sent_any = _download_segment(seg_url, seg_pace)

                    has_newer = idx_s < len(segments) - 1
                    if not ok and not sent_any and not self._stop_flag and proc.poll() is None:
                        self._sleep_interruptible(0.4)
                        ok, sent_any = _download_segment(seg_url, seg_pace)

                    if ok:
                        _mark_seen(seg_key, snum)
                        fetched_any = True
                    elif sent_any or has_newer:
                        # Never go backward in time later if we already emitted partial data
                        # or are advancing to a newer segment in the playlist.
                        _mark_seen(seg_key, snum)

                if ended:
                    break
                if target_dur >= 6.0:
                    wait_s = max(1.0, min(2.0, target_dur * 0.22)) if fetched_any else 1.0
                else:
                    wait_s = max(1.0, min(3.0, target_dur * 0.3)) if fetched_any else 1.2
                self._sleep_interruptible(wait_s)
        finally:
            try:
                chunk_q.put(None, timeout=0.2)
            except Exception:
                pass
            writer_thread.join(timeout=1.5)

    def _sleep_interruptible(self, seconds: float) -> None:
        ev = getattr(self, "_stop_event", None)
        if ev is not None:
            ev.wait(max(0.0, float(seconds or 0.0)))
            return
        end_t = time.monotonic() + seconds
        while not self._stop_flag and time.monotonic() < end_t:
            _sleep(min(0.25, max(0.0, end_t - time.monotonic())))

    def _start_process(self) -> None:
        rec = health_registry.get_record(self.url)
        ch_title = (rec.get("name") or "IPTV") if isinstance(rec, dict) else "IPTV"
        self.sid = stream_tracker.begin_stream(title=ch_title, kind="iptv", url=self.url)
        threading.Thread(target=self._read_loop, daemon=True).start()
        threading.Thread(target=self._reap_loop, daemon=True).start()

    def _record_watch_for(self, devices: Set[str], delta: float) -> None:
        for dev in devices:
            try:
                record_iptv_watch(
                    self.url,
                    delta,
                    name=self.name,
                    group=self.group,
                    logo=self.logo,
                    new_session=dev not in self._watch_session_devices,
                    device_id=dev,
                )
                self._watch_session_devices.add(dev)
            except Exception:
                pass

    def _drain_stderr(self, proc: Optional[subprocess.Popen] = None) -> None:
        proc = proc or self.proc
        if not proc or not proc.stderr:
            return
        try:
            for raw in iter(proc.stderr.readline, b''):
                line = raw.decode('utf-8', errors='ignore').strip()
                if line:
                    self.err_lines.append(line)
        except Exception:
            pass

    def _read_loop(self) -> None:
        try:
            for attempt in range(2):
                bytes_from_target = 0
                for idx, target_url in enumerate(self.candidate_urls):
                    if self._stop_flag:
                        break
                    proc = None
                    if _is_hls_url(target_url):
                        try:
                            init_base, init_text = _fetch_text_follow_redirect(target_url, timeout=4.0)
                            use_native, _, sub_variant, _, segs = _parse_media_playlist(init_text, init_base)
                            if not use_native and sub_variant:
                                try:
                                    v_base, v_text = _fetch_text_follow_redirect(sub_variant, timeout=4.0)
                                    v_native, _, _, _, v_segs = _parse_media_playlist(v_text, v_base)
                                    if v_native:
                                        use_native = True
                                    elif v_segs:
                                        init_base, init_text, segs = v_base, v_text, v_segs
                                except Exception:
                                    pass
                            if not use_native and (sub_variant or segs):
                                self._upstream_alive_ts = time.time()
                                proc = self._launch_ffmpeg(target_url, stdin_pipe=True)
                                threading.Thread(
                                    target=self._feed_hls_loop,
                                    args=(target_url, proc, init_base, init_text),
                                    daemon=True,
                                ).start()
                        except Exception:
                            proc = None

                    if proc is None and not self._stop_flag:
                        # Wait briefly if primary HLS failed before falling back to raw .ts
                        if _is_hls_url(target_url) and idx < len(self.candidate_urls) - 1:
                            print(f"[IPTV Relay] HLS manifest unreachable -> falling back to raw URL for {self.url[:60]}")
                            continue
                        self._upstream_alive_ts = time.time()
                        proc = self._launch_ffmpeg(target_url, stdin_pipe=False)

                    if not proc or not proc.stdout:
                        continue
                    read_chunk = getattr(proc.stdout, 'read1', proc.stdout.read)
                    bytes_from_target = 0
                    first_byte_ts: Optional[float] = None
                    chunker = _TsKeyframeChunker()
                    try:
                        while not self._stop_flag:
                            data = read_chunk(32768)
                            if not data:
                                break
                            bytes_from_target += len(data)
                            if first_byte_ts is None:
                                first_byte_ts = time.time()
                            else:
                                watched_now = time.time() - first_byte_ts
                                if self.real_subscribers > 0 and watched_now >= MIN_WATCH_SESSION_SEC and (watched_now - self._reported_watch_sec) >= 15.0:
                                    delta = watched_now - self._reported_watch_sec
                                    self._reported_watch_sec = watched_now
                                    with self.lock:
                                        active_devs = {d for d, c in self._device_subs.items() if c > 0}
                                    self._record_watch_for(active_devs or {self.device_id}, delta)
                            stream_tracker.record_chunk(self.sid, len(data))
                            pieces = chunker.feed(data)
                            if pieces:
                                with self.cond:
                                    for piece_bytes, gop_hdr in pieces:
                                        cseq = self.seq
                                        self.chunks.append((cseq, piece_bytes))
                                        if gop_hdr is not None:
                                            self._gop_points.append((cseq, gop_hdr))
                                            self._gop_headers[cseq] = gop_hdr
                                        self.seq += 1
                                    if self.chunks:
                                        oldest = self.chunks[0][0]
                                        while self._gop_points and self._gop_points[0][0] < oldest:
                                            old_gseq, _ = self._gop_points.popleft()
                                            self._gop_headers.pop(old_gseq, None)
                                    self.cond.notify_all()
                    except Exception:
                        pass
                    # Stop/cleanup this attempt before finishing or falling back to next candidate URL
                    unregister_stream(proc)
                    kill_process(proc)
                    if self.proc is proc:
                        self.proc = None
                    if bytes_from_target > 0 or self._stop_flag:
                        break
                    if idx < len(self.candidate_urls) - 1:
                        print(f"[IPTV Relay] Fallback after 0B on primary URL -> trying raw fallback for {self.url[:60]}")
                if bytes_from_target > 0 or self._stop_flag or attempt >= 1:
                    break
                # Single-slot IPTV providers frequently return transient 502 while closing
                # a freshly dropped connection; pause briefly and retry once before failing.
                print(f"[IPTV Relay] 0B across candidates -> retrying once after 1.5s for {self.url[:60]}")
                self._upstream_alive_ts = time.time()
                self._sleep_interruptible(1.5)
        finally:
            self._finish()

    def _reap_loop(self) -> None:
        ev = getattr(self, "_stop_event", None)
        while not self.done and not self._stop_flag:
            if ev is not None:
                ev.wait(0.5)
            else:
                _sleep(0.5)
            should_stop = False
            with self.lock:
                now = time.time()
                alive_ts = getattr(self, "_upstream_alive_ts", self._start_wall)
                if self.subscribers <= 0 and self.empty_since is not None:
                    empty_grace = 0.4 if not self._saw_real_subscriber else 1.8
                    if (now - self.empty_since) >= empty_grace:
                        self._clean_stop = True
                        should_stop = True
                elif self.seq == 0 and (
                    (now - self._start_wall) >= 24.0
                    or ((now - self._start_wall) >= 12.0 and (now - alive_ts) >= 10.0)
                ):
                    # Fail fast when upstream stays silent, while allowing encrypted HLS
                    # streams (e.g. Pluto AES-128) enough time to fetch key + first GOP.
                    self._offline_timeout = True
                    should_stop = True
            if should_stop:
                self._stop_flag = True
                if ev is not None:
                    ev.set()
                if self.proc:
                    unregister_stream(self.proc)
                    if self._offline_timeout:
                        kill_process(self.proc)
                break

    def _finish(self) -> None:
        ev = getattr(self, "_stop_event", None)
        if ev is not None:
            ev.set()
        with self.cond:
            if self.done:
                return
            self.done = True
            self.cond.notify_all()

        if self.proc:
            unregister_stream(self.proc)
            kill_process(self.proc)

        with _relays_lock:
            if _active_relays.get(self.key) is self:
                del _active_relays[self.key]

        stats = stream_tracker.end_stream(self.sid)
        if stats:
            bytes_sent = stats.get("bytes_sent", 0)
            elapsed = stats.get("elapsed_s", 0)
            avg_kbps = stats.get("avg_kbps", 0.0)
            ttfb_ms = stats.get("ttfb_ms", 0)
            stalls = stats.get("stalls", 0)
            if self._saw_real_subscriber and bytes_sent > 0 and elapsed >= MIN_WATCH_SESSION_SEC:
                rem_watch = float(elapsed) - self._reported_watch_sec
                if rem_watch >= 1.0:
                    with self.lock:
                        active_devs = {d for d, c in self._device_subs.items() if c > 0}
                    target_devs = active_devs or self._seen_devices or {self.device_id}
                    self._record_watch_for(target_devs, rem_watch)
                    self._reported_watch_sec = float(elapsed)

            # Only let a REAL viewer's stream affect channel health. Background
            # previews (preview=1) share the phone and can fail from local CPU
            # contention; that must never mark a working channel offline/unstable.
            if not self._saw_real_subscriber:
                return

            if bytes_sent == 0 and not self._clean_stop:
                if self.err_lines:
                    print(f"[IPTV Stream Error] {self.url[:80]} -> {' | '.join(self.err_lines)}")
                if self.start_offset <= 0:
                    reason = "Canal nao respondeu em 10s (offline)" if self._offline_timeout else "Canal offline ou fora do ar"
                    stream_tracker.mark_offline(cid=stats.get("cid") or "", url=self.url, reason=reason)
                    health_registry.record_feedback(url=self.url, event="error", notify=False)
                    catalog_db.note_host_probe(self.url, ok=False)
            elif not self._stop_flag and (stalls >= 2 or ttfb_ms > 4500 or (elapsed >= 6.0 and avg_kbps < 450.0)):
                catalog_db.note_host_probe(self.url, ok=True)
                health_registry.record_feedback(
                    url=self.url,
                    event="stall",
                    kbps=avg_kbps,
                    ttfb_ms=ttfb_ms,
                    notify=False,
                )
            elif not self._stop_flag and elapsed >= 10.0 and stalls == 0 and avg_kbps >= 450.0:
                catalog_db.note_host_probe(self.url, ok=True)
                health_registry.record_feedback(
                    url=self.url,
                    event="ok",
                    kbps=avg_kbps,
                    ttfb_ms=ttfb_ms,
                )

    def set_meta(self, name: str = "", group: str = "", logo: str = "") -> None:
        with self.lock:
            if name and not self.name:
                self.name = name.strip()
            if group and not self.group:
                self.group = group.strip()
            if logo and not self.logo:
                self.logo = logo.strip()

    def subscribe(
        self,
        preview: bool = False,
        device_id: str = DEFAULT_DEVICE_ID,
        viewer_meta: Optional[Dict[str, str]] = None,
    ) -> int:
        with self.lock:
            self.subscribers += 1
            if not preview:
                self.real_subscribers += 1
                self._saw_real_subscriber = True
                self._upstream_alive_ts = time.time()
                dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
                self._device_subs[dev] = int(self._device_subs.get(dev) or 0) + 1
                self._seen_devices.add(dev)
                if viewer_meta:
                    raw_dev = viewer_meta.get("device_id") or dev
                    stream_tracker.touch_viewer(
                        raw_dev,
                        account_id=viewer_meta.get("account_id") or "",
                        account_name=viewer_meta.get("account_name") or "",
                        device_id=raw_dev,
                        client=viewer_meta.get("client") or "",
                        title=self.name or "IPTV",
                        kind="iptv",
                        group=self.group or "",
                        url=self.url,
                        state="streaming",
                    )
            self.empty_since = None
            if not self.chunks:
                return 0
            # Prefer a recent video keyframe boundary (PAT+PMT+IDR) inside the ring buffer
            # so connecting or reconnecting never starts mid-GOP with corrupt macroblocks.
            first_seq = self.chunks[0][0]
            gops = getattr(self, "_gop_points", None)
            if gops:
                valid_gops = [gseq for gseq, _ in gops if gseq >= first_seq]
                if valid_gops:
                    target_edge = max(first_seq, self.seq - 2)
                    behind_edge = [g for g in valid_gops if g <= target_edge]
                    if behind_edge:
                        return behind_edge[-1]
                    return valid_gops[-1]
            return max(first_seq, self.seq - 2)

    def unsubscribe(
        self,
        preview: bool = False,
        device_id: str = DEFAULT_DEVICE_ID,
        viewer_device_id: str = "",
    ) -> None:
        with self.lock:
            self.subscribers = max(0, self.subscribers - 1)
            if not preview:
                self.real_subscribers = max(0, self.real_subscribers - 1)
                dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
                cur = int(self._device_subs.get(dev) or 0) - 1
                if cur > 0:
                    self._device_subs[dev] = cur
                else:
                    self._device_subs.pop(dev, None)
                if viewer_device_id:
                    stream_tracker.clear_viewer(device_id=viewer_device_id)
            if self.subscribers == 0:
                self.empty_since = time.time()

    def force_stop(self) -> None:
        self._stop_flag = True
        ev = getattr(self, "_stop_event", None)
        if ev is not None:
            ev.set()
        self._clean_stop = True
        proc = self.proc
        if proc:
            unregister_stream(proc)
            kill_process(proc)

    def iter_chunks(
        self,
        start_seq: int,
        on_close=None,
        preview: bool = False,
        device_id: str = DEFAULT_DEVICE_ID,
        stop_on_wrap: bool = False,
    ):
        next_seq = start_seq
        sent_gop_hdr = False
        sent_any = False
        try:
            while True:
                batch = []
                init_hdr = None
                should_stop = False
                with self.cond:
                    while True:
                        if not sent_any and next_seq == 0 and not getattr(self, "_gop_points", None):
                            # Avoid emitting pre-keyframe audio-only startup chunks before the
                            # first H.264 IDR keyframe arrives (keeps audio from leading video).
                            if self.seq < 16 and not self.done:
                                self.cond.wait(timeout=0.5)
                                continue
                        if not sent_any and next_seq == 0:
                            gops0 = getattr(self, "_gop_points", None)
                            if gops0:
                                oldest0 = self.chunks[0][0] if self.chunks else 0
                                valid0 = [gseq for gseq, _ in gops0 if gseq >= oldest0]
                                if valid0:
                                    next_seq = valid0[0]
                        if self.chunks:
                            oldest_seq = self.chunks[0][0]
                            jumped = False
                            if next_seq < oldest_seq:
                                if stop_on_wrap and sent_any:
                                    should_stop = True
                                    break
                                jumped = True
                                next_seq = oldest_seq
                                gops = getattr(self, "_gop_points", None)
                                if gops:
                                    for gseq, _ in gops:
                                        if gseq >= oldest_seq:
                                            next_seq = gseq
                                            break
                            if not sent_gop_hdr or jumped:
                                sent_gop_hdr = True
                                hdrs = getattr(self, "_gop_headers", None)
                                if hdrs:
                                    init_hdr = hdrs.get(next_seq)
                            for cseq, cdata in self.chunks:
                                if cseq >= next_seq:
                                    batch.append((cseq, cdata))
                        if batch or self.done or should_stop:
                            break
                        self.cond.wait(timeout=1.0)
                    if should_stop or (not batch and self.done):
                        break
                if init_hdr:
                    sent_any = True
                    yield init_hdr
                for cseq, cdata in batch:
                    next_seq = cseq + 1
                    sent_any = True
                    yield cdata
        except GeneratorExit:
            pass
        finally:
            if on_close:
                on_close()
            else:
                self.unsubscribe(preview, device_id=device_id)


def active_viewer_count() -> int:
    """Number of clients actually watching a channel right now (not background previews)."""
    with _relays_lock:
        relays = list(_active_relays.values())
    total = 0
    for r in relays:
        with r.lock:
            total += r.real_subscribers
    return total


def stop_all_relays() -> None:
    """Stop all active IPTV relays immediately."""
    with _relays_lock:
        relays = list(_active_relays.values())
    for r in relays:
        r.force_stop()


def stop_idle_relays() -> int:
    """Stop only relays with zero active subscribers so concurrent LAN viewers are unaffected."""
    idle: List[StreamRelay] = []
    with _relays_lock:
        for url, relay in list(_active_relays.items()):
            with relay.lock:
                subs = relay.subscribers
            if subs <= 0:
                _active_relays.pop(url, None)
                idle.append(relay)
    for r in idle:
        r.force_stop()
    return len(idle)


def stop_preview_relays() -> int:
    """Stop relays serving only muted Home previews so real playback frees single-slot Xtream lines immediately."""
    preview_relays: List[StreamRelay] = []
    with _relays_lock:
        for url, relay in list(_active_relays.items()):
            with relay.lock:
                real_subs = int(getattr(relay, "real_subscribers", 0) or 0)
            if real_subs <= 0:
                _active_relays.pop(url, None)
                preview_relays.append(relay)
    for r in preview_relays:
        r.force_stop()
    return len(preview_relays)


def _get_or_create_relay(
    url: str,
    name: str = "",
    group: str = "",
    logo: str = "",
    start_offset: float = 0.0,
    device_id: str = DEFAULT_DEVICE_ID,
    night_mode: bool = False,
    preview: bool = False,
) -> StreamRelay:
    norm_dev = normalize_device_id(device_id, DEFAULT_DEVICE_ID)
    stale_relays: List[StreamRelay] = []
    with _relays_lock:
        key = url if start_offset <= 0 else f"{url}|seek:{int(start_offset)}"
        if night_mode:
            key += "|night:1"
        relay = _active_relays.get(key)
        if relay is not None and not relay.done:
            relay.set_meta(name, group, logo)
            return relay
        if preview and start_offset <= 0:
            for r_obj in _active_relays.values():
                if getattr(r_obj, "url", None) == url and not r_obj.done and getattr(r_obj, "start_offset", 0.0) <= 0:
                    r_obj.set_meta(name, group, logo)
                    return r_obj
        # Retire stale relays for the same URL owned exclusively by this device
        # when seeking VOD or switching night_mode (e.g., preview -> night playback)
        # so we do not open duplicate upstream provider connections.
        if not preview:
            for r_key, r_obj in list(_active_relays.items()):
                if r_key == key or getattr(r_obj, "url", None) != url:
                    continue
                with r_obj.lock:
                    dev_subs = getattr(r_obj, "_device_subs", {}) or {}
                    other_active = any(c > 0 and d != norm_dev for d, c in dev_subs.items())
                    only_this_dev = (getattr(r_obj, "device_id", norm_dev) == norm_dev) or not dev_subs
                    preview_only = int(getattr(r_obj, "real_subscribers", 0) or 0) == 0
                if not other_active and (
                    (start_offset > 0 and (only_this_dev or int(dev_subs.get(norm_dev, 0)) > 0))
                    or preview_only
                    or only_this_dev
                ):
                    _active_relays.pop(r_key, None)
                    stale_relays.append(r_obj)
        print(f"Splicing and proxying (shared relay): {url} seek={int(start_offset)}")
        relay = StreamRelay(
            url,
            name=name,
            group=group,
            logo=logo,
            start_offset=start_offset,
            device_id=device_id,
            night_mode=night_mode,
        )
        relay.key = key
        _active_relays[key] = relay
    for stale in stale_relays:
        stale.force_stop()
    return relay


@stream_bp.route('/api/iptv/duration', methods=['GET'])
def media_duration():
    """Return the real total duration of a VOD URL (sharing in-flight probe & retrying transient timeouts)."""
    try:
        url = base64.b64decode(request.args.get('b64') or '').decode('utf-8')
    except Exception:
        return jsonify({"duration": 0}), 200
    url = is_safe_remote_url(url, schemes=("http", "https", "rtsp"))
    if not url:
        return jsonify({"duration": 0}), 200
    probe_target = _get_cached_vod_final_url(url) or url
    now = time.time()
    wait_ev: Optional[threading.Event] = None
    own_ev: Optional[threading.Event] = None
    with _duration_lock:
        cached = _duration_cache.get(url)
        if cached and (now - cached[1]) < 6 * 3600:
            return jsonify({"duration": cached[0]}), 200
        wait_ev = _probe_inflight.get(url)
        if wait_ev is None:
            own_ev = threading.Event()
            _probe_inflight[url] = own_ev
    if wait_ev is not None:
        wait_ev.wait(timeout=10.5)
        now2 = time.time()
        with _duration_lock:
            cached2 = _duration_cache.get(url)
        if cached2 and (now2 - cached2[1]) < 6 * 3600:
            return jsonify({"duration": cached2[0]}), 200
        return jsonify({"duration": 0}), 200

    duration = 0.0
    try:
        for attempt in range(2):
            cur_input = probe_target if attempt == 0 else url
            try:
                out = subprocess.check_output(
                    [
                        "ffprobe", "-v", "error",
                        "-user_agent", _VOD_BROWSER_UA,
                        "-rw_timeout", "8000000",
                        "-probesize", "1200000",
                        "-analyzeduration", "1500000",
                        "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1",
                        cur_input,
                    ],
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                ).decode("utf-8", errors="ignore").strip()
                value = float((out.splitlines() or ["0"])[0])
                if 0 < value < 24 * 3600:
                    duration = round(value, 1)
                    break
            except Exception:
                if probe_target != url and attempt == 0:
                    _forget_vod_final_url(url, probe_target)
                duration = 0.0
            if attempt == 0:
                _sleep(0.8)
    finally:
        if own_ev is not None:
            with _duration_lock:
                if _probe_inflight.get(url) is own_ev:
                    _probe_inflight.pop(url, None)
            own_ev.set()
    if duration > 0:
        now_done = time.time()
        with _duration_lock:
            _duration_cache[url] = (duration, now_done)
            if len(_duration_cache) > 500:
                oldest = sorted(_duration_cache.items(), key=lambda kv: kv[1][1])[:100]
                for key, _ in oldest:
                    _duration_cache.pop(key, None)
    return jsonify({"duration": duration}), 200


_NIGHT_AUDIO_AF = (
    "highpass=f=85,"
    "acompressor=threshold=-24dB:ratio=5:attack=3:release=220,"
    "dynaudnorm=f=150:g=11:p=0.45:m=30:r=0.9,"
    "alimiter=limit=0.45:level=0"
)


def _build_direct_vod_fmp4_cmd(
    target_url: str,
    start_offset: float = 0.0,
    v_codec: str = "",
    a_codec: str = "",
    night_mode: bool = False,
    allow_hevc: bool = False,
    width: int = 0,
    height: int = 0,
) -> List[str]:
    """Single-stage direct VOD -> fragmented MP4 remux (no MPEG-TS or +genpts drift)."""
    cmd = [
        get_ffmpeg_binary(),
        '-hide_banner',
        '-loglevel', 'warning',
        '-reconnect', '1',
    ]
    if start_offset <= 0.5:
        cmd.append('-reconnect_streamed')
        cmd.append('1')
    cmd.extend([
        '-reconnect_delay_max', '3',
        '-reconnect_on_http_error', '5xx',
        '-timeout', '8000000',
        '-rw_timeout', '8000000',
    ])
    if start_offset > 0:
        cmd.extend(['-noaccurate_seek', '-ss', str(int(start_offset))])
    cmd.extend([
        '-probesize', '800000',
        '-analyzeduration', '1200000',
        '-user_agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        '-i', target_url,
        '-map', '0:v:0?',
        '-map', '0:a:0?',
    ])
    v_low = str(v_codec or "").strip().lower()
    ok_v = ('h264', 'vp8', 'vp9', 'av1', 'hevc', 'h265') if allow_hevc else ('h264', 'vp8', 'vp9', 'av1')
    if v_low and v_low not in ok_v:
        is_heavy = (v_low in ('hevc', 'h265') or int(width or 0) > 1920 or int(height or 0) > 1080)
        cmd.extend([
            '-vf', "scale='min(1280,iw)':-2",
            '-c:v', 'libx264',
            '-preset', 'ultrafast' if is_heavy else 'superfast',
            '-crf', '24',
            '-pix_fmt', 'yuv420p',
            '-threads', '2',
        ])
    else:
        cmd.extend(['-c:v', 'copy'])
        if v_low in ('hevc', 'h265'):
            # Ensure hvc1 box fourcc so Chrome/Edge/Tizen MSE & <video> accept remuxed HEVC.
            cmd.extend(['-tag:v', 'hvc1'])
    if (a_codec and a_codec not in ('aac', 'mp3', 'opus')) or night_mode:
        # Omit first_pts=0 and keep -noaccurate_seek: otherwise audio decoded after a keyframe
        # seek gets stretched/shifted ahead of copied video by up to a full GOP (~2-7s).
        af_str = f"{_NIGHT_AUDIO_AF},aresample=async=1" if night_mode else "aresample=async=1"
        cmd.extend(['-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2', '-af', af_str])
    else:
        cmd.extend(['-c:a', 'copy'])
    cmd.extend([
        '-avoid_negative_ts', 'make_zero',
        '-max_muxing_queue_size', '1024',
        '-f', 'mp4',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        'pipe:1',
    ])
    return cmd


def _current_viewer_meta() -> Dict[str, str]:
    """Capture account and physical device info from current Flask request context."""
    dev = resolve_device_id(request)
    acct_id = ""
    acct_name = ""
    try:
        from flask import g, has_request_context
        if has_request_context():
            tok = getattr(g, "access_token", None)
            if isinstance(tok, dict):
                acct_id = str(tok.get("id") or "").strip()
                acct_name = str(tok.get("name") or "").strip()
    except Exception:
        pass
    client = "tv" if dev.startswith("tv-") else ("web" if dev.startswith("web-") else "")
    return {
        "device_id": dev,
        "account_id": acct_id,
        "account_name": acct_name,
        "client": client,
    }


def _parse_byte_range_header(value: str):
    """Parse a single HTTP byte-range header into (kind, start, end/length) or None."""
    raw = (value or "").strip()
    if not raw or not raw.lower().startswith("bytes="):
        return None
    spec = raw[6:].strip()
    if not spec or "," in spec or "-" not in spec:
        return None
    left, right = spec.split("-", 1)
    left = left.strip()
    right = right.strip()
    try:
        if left == "":
            if not right:
                return None
            suffix_len = int(right)
            if suffix_len <= 0:
                return None
            return ("suffix", None, suffix_len)
        start = int(left)
        if start < 0:
            return None
        if right == "":
            return ("open", start, None)
        end = int(right)
        if end < start:
            return None
        return ("closed", start, end)
    except (TypeError, ValueError):
        return None


def _parse_content_range_header(value: str):
    """Parse 'bytes START-END/TOTAL' into (start, end, total_or_None) or None."""
    m = re.match(r"^\s*bytes\s+(\d+)-(\d+)/(\d+|\*)\s*$", value or "", re.I)
    if not m:
        return None
    start = int(m.group(1))
    end = int(m.group(2))
    total = None if m.group(3) == "*" else int(m.group(3))
    if end < start:
        return None
    if total is not None and total > 0 and end >= total:
        end = total - 1
    return start, end, total


_VOD_STITCH_WORKERS = 3
_VOD_STITCH_WINDOW = 4 * 1024 * 1024
_VOD_STITCH_PREFETCH = 20 * 1024 * 1024
_VOD_STITCH_CHUNK = 32768


def _vod_stitch_window_allowed(idx: int, next_read_pos: int, body_start: int, window_size: int, prefetch_bytes: int) -> bool:
    """Slow start for the parallel prefetch: only the first two windows fetch
    before the first window was delivered to the client.

    Launching all 4 workers right away splits a constrained uplink (weak Wi-Fi
    or Cloudflare tunnel) across 4 MiB while the browser is still waiting for
    the ~1.3 MiB moov atom, multiplying time-to-loadedmetadata/seek by 2-4x.
    """
    win_start = body_start + idx * window_size
    if win_start > next_read_pos + prefetch_bytes - 1:
        return False
    if idx >= 2 and next_read_pos < body_start + window_size:
        return False
    return True


def _stream_vod_passthrough(
    url: str,
    device_id: str,
    name: str,
    group: str,
    logo: str,
    preview: bool,
    viewer_meta: Optional[Dict[str, str]] = None,
) -> Optional[Response]:
    """Direct HTTP Range-capable MP4/WebM proxy with 429 retry, Range stitching
    and parallel read-ahead prefetch.

    Some CDN edges close long responses after ~1-2 MB even with Accept-Ranges.
    Forwarding that truncation to the browser forces a new HTTP request and a
    visible rebuffer every few seconds; this proxy stitches sequential upstream
    Range requests transparently and prefetches windows in parallel so playback
    keeps enough headroom above the real-time bitrate.
    """
    range_hdr = (request.headers.get('Range') or '').strip()
    client_range = _parse_byte_range_header(range_hdr) if range_hdr else None
    is_head = (request.method == 'HEAD')
    hdrs = {
        'User-Agent': _VOD_BROWSER_UA,
        'Accept-Encoding': 'identity',
        'Connection': 'keep-alive',
    }
    if is_head:
        if range_hdr:
            hdrs['Range'] = range_hdr
    else:
        hdrs['Range'] = range_hdr if range_hdr else 'bytes=0-'

    upstream_resp = None
    last_err = None
    retry_delays = (0.0, 0.55, 1.25, 2.0)
    method = 'HEAD' if is_head else 'GET'
    cached_final = _get_cached_vod_final_url(url)
    if cached_final:
        try:
            req = urllib.request.Request(cached_final, headers=hdrs, method=method)
            resp = urllib.request.urlopen(req, timeout=14, context=_SSL_CTX)
            resp_cl = str((resp.headers.get('Content-Length') if resp.headers else '') or '').strip()
            if resp.status in (200, 206) and not (resp_cl == '0' and resp.status == 200):
                upstream_resp = resp
                try:
                    final_now = resp.geturl() or cached_final
                    _remember_vod_final_url(url, final_now)
                except Exception:
                    pass
            else:
                resp.close()
                if resp_cl == '0':
                    _forget_vod_final_url(url, cached_final)
        except urllib.error.HTTPError as he:
            if he.code == 416:
                hdr_out = {'Accept-Ranges': 'bytes', 'Access-Control-Allow-Origin': '*'}
                cr = he.headers.get('Content-Range') if he.headers else None
                if cr:
                    hdr_out['Content-Range'] = cr
                he.close()
                return Response(b'', status=416, headers=hdr_out)
            last_err = he
            try:
                he.close()
            except Exception:
                pass
            _forget_vod_final_url(url, cached_final)
        except Exception as exc:
            last_err = exc
            _forget_vod_final_url(url, cached_final)

    if upstream_resp is None:
        for cand in _candidate_upstream_urls(url):
            for attempt_idx, delay_s in enumerate(retry_delays):
                if delay_s > 0:
                    _sleep(delay_s)
                try:
                    req = urllib.request.Request(cand, headers=hdrs, method=method)
                    resp = urllib.request.urlopen(req, timeout=14, context=_SSL_CTX)
                    resp_cl = str((resp.headers.get('Content-Length') if resp.headers else '') or '').strip()
                    if resp.status in (200, 206) and not (resp_cl == '0' and resp.status == 200):
                        upstream_resp = resp
                        try:
                            final_now = resp.geturl() or cand
                            _remember_vod_final_url(url, final_now)
                        except Exception:
                            pass
                        break
                    resp.close()
                    if resp_cl == '0' and resp.status == 200:
                        last_err = RuntimeError("empty VOD body (Content-Length: 0)")
                        if attempt_idx < len(retry_delays) - 1:
                            continue
                        break
                except urllib.error.HTTPError as he:
                    if he.code == 416:
                        hdr_out = {'Accept-Ranges': 'bytes', 'Access-Control-Allow-Origin': '*'}
                        cr = he.headers.get('Content-Range') if he.headers else None
                        if cr:
                            hdr_out['Content-Range'] = cr
                        he.close()
                        return Response(b'', status=416, headers=hdr_out)
                    last_err = he
                    try:
                        he.close()
                    except Exception:
                        pass
                    if he.code in (429, 503) and attempt_idx < len(retry_delays) - 1:
                        continue
                    break
                except Exception as exc:
                    last_err = exc
                    if attempt_idx < len(retry_delays) - 1:
                        continue
                    break
            if upstream_resp is not None:
                break

    if upstream_resp is None:
        if last_err:
            print(f"[IPTV Direct VOD] passthrough failed ({last_err}) for {url[:70]}")
        err_code = int(getattr(last_err, "code", 0) or 0) if isinstance(last_err, urllib.error.HTTPError) else 0
        if err_code in (404, 410):
            _record_vod_status(url, status_code=err_code, ok=False)
            catalog_db.note_host_probe(url, ok=False, status_code=err_code)
            health_registry.record_feedback(url=url, event="bad", notify=False)
            return Response(b"", status=err_code, headers={"Access-Control-Allow-Origin": "*"})
        if err_code in (401, 403):
            catalog_db.note_host_probe(url, ok=False, status_code=err_code)
            health_registry.record_feedback(url=url, event="bad", notify=False)
            return Response(b"", status=err_code, headers={"Access-Control-Allow-Origin": "*"})
        return None

    _record_vod_status(url, ok=True)
    status_code = int(getattr(upstream_resp, 'status', 200) or 200)
    up_ct = (upstream_resp.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
    path_low = urllib.parse.urlsplit(url).path.lower()
    if not up_ct or 'octet-stream' in up_ct or 'text/' in up_ct:
        ctype = 'video/webm' if path_low.endswith('.webm') else 'video/mp4'
    else:
        ctype = up_ct

    out_headers = {
        'Content-Type': ctype,
        'Cache-Control': 'no-cache, no-store, must-revalidate',
        'X-Accel-Buffering': 'no',
        'Access-Control-Allow-Origin': '*',
        'Content-Disposition': 'inline; filename="stream.mp4"',
    }

    stitch = None
    response_status = status_code
    response_cr = ''
    if (not is_head) and status_code == 206 and ((not range_hdr) or (client_range is not None)):
        up_cr = _parse_content_range_header(upstream_resp.headers.get('Content-Range') or '')
        if up_cr:
            up_start, up_end, total = up_cr
            if total and total > 0:
                if not range_hdr:
                    body_start = up_start
                    body_end = total - 1
                    response_status = 200
                else:
                    kind, req_start, req_end = client_range
                    if kind == 'suffix':
                        body_start = up_start
                        body_end = up_end
                    else:
                        body_start = req_start
                        body_end = (total - 1) if kind == 'open' else min(req_end, total - 1)
                    response_status = 206
                    response_cr = f"bytes {body_start}-{body_end}/{total}"
                if body_start == up_start and total > body_start and body_end >= body_start:
                    stitch = (body_start, body_end)

    if stitch is not None:
        body_start, body_end = stitch
        out_headers['Accept-Ranges'] = 'bytes'
        out_headers['Content-Length'] = str(body_end - body_start + 1)
        if response_status == 206:
            out_headers['Content-Range'] = response_cr
        else:
            out_headers.pop('Content-Range', None)
    else:
        if upstream_resp.headers.get('Accept-Ranges'):
            out_headers['Accept-Ranges'] = upstream_resp.headers.get('Accept-Ranges')
        elif status_code == 206 or upstream_resp.headers.get('Content-Length'):
            out_headers['Accept-Ranges'] = 'bytes'
        else:
            out_headers['Accept-Ranges'] = 'none'
        if upstream_resp.headers.get('Content-Length'):
            out_headers['Content-Length'] = upstream_resp.headers.get('Content-Length')
        if upstream_resp.headers.get('Content-Range'):
            out_headers['Content-Range'] = upstream_resp.headers.get('Content-Range')

    if is_head:
        try:
            upstream_resp.close()
        except Exception:
            pass
        head_resp = Response(b'', status=status_code, headers=out_headers, mimetype=ctype)
        # Werkzeug recomputes Content-Length=0 for an empty body; preserve the
        # upstream length for HEAD probes.
        if out_headers.get('Content-Length'):
            head_resp.headers['Content-Length'] = out_headers['Content-Length']
        return head_resp

    vod_host = _track_vod_host_enter(url)
    vod_released = [False]

    def release_vod_host():
        if not vod_released[0]:
            vod_released[0] = True
            _track_vod_host_exit(vod_host)

    start_wall = time.time()
    bytes_sent = [0]
    reported_watch_sec = [0.0]
    if (not preview) and viewer_meta and (name or group):
        v_key = viewer_meta.get("device_id") or device_id
        stream_tracker.touch_viewer(
            v_key,
            account_id=viewer_meta.get("account_id") or "",
            account_name=viewer_meta.get("account_name") or "",
            device_id=viewer_meta.get("device_id") or device_id,
            client=viewer_meta.get("client") or "",
            title=name or "VOD",
            kind="vod",
            group=group or "",
            url=url,
            state="playing",
        )

    def flush_watch(force_final: bool = False):
        if preview or bytes_sent[0] < 524288:
            return
        catalog_db.note_host_probe(url, ok=True)
        elapsed = time.time() - start_wall
        if elapsed < MIN_WATCH_SESSION_SEC:
            return
        delta = elapsed - reported_watch_sec[0]
        if (force_final and delta >= 1.0) or ((not force_final) and delta >= 15.0):
            first_tick = (reported_watch_sec[0] <= 0.0)
            reported_watch_sec[0] = elapsed
            try:
                record_iptv_watch(
                    url,
                    delta,
                    name=name,
                    group=group,
                    logo=logo,
                    new_session=(first_tick and (not range_hdr or range_hdr.startswith('bytes=0-'))),
                    device_id=device_id,
                )
            except Exception:
                pass

    if stitch is None:
        closed_flag = [False]
        read_q: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=96)

        def close_upstream():
            if closed_flag[0]:
                return
            closed_flag[0] = True
            try:
                upstream_resp.close()
            except Exception:
                pass
            # Unblock reader thread immediately so single-slot provider TCP sockets free cleanly.
            while not read_q.empty():
                try:
                    read_q.get_nowait()
                except Exception:
                    break
            try:
                read_q.put_nowait(None)
            except Exception:
                pass
            flush_watch(force_final=True)
            release_vod_host()

        def reader_loop():
            try:
                while not closed_flag[0]:
                    chunk = upstream_resp.read(131072)
                    if not chunk:
                        break
                    while not closed_flag[0]:
                        try:
                            read_q.put(chunk, timeout=0.5)
                            break
                        except queue.Full:
                            continue
            except Exception:
                pass
            finally:
                while not closed_flag[0]:
                    try:
                        read_q.put(None, timeout=0.5)
                        break
                    except queue.Full:
                        continue

        threading.Thread(target=reader_loop, daemon=True).start()

        def gen_direct():
            try:
                while not closed_flag[0]:
                    chunk = read_q.get()
                    if chunk is None:
                        break
                    bytes_sent[0] += len(chunk)
                    flush_watch(force_final=False)
                    yield chunk
            except (GeneratorExit, Exception):
                pass
            finally:
                close_upstream()

        resp_obj = Response(gen_direct(), status=status_code, headers=out_headers, mimetype=ctype)
        resp_obj.call_on_close(close_upstream)
        return resp_obj

    # Stitched Range mode: sequential bytes for the browser, parallel upstream windows.
    body_start, body_end = stitch
    total_len = body_end - body_start + 1
    window_size = _VOD_STITCH_WINDOW
    prefetch_bytes = _VOD_STITCH_PREFETCH
    num_windows = (total_len + window_size - 1) // window_size
    resolved_hint = _get_cached_vod_final_url(url)
    same_host = (not resolved_hint) or (_host_of(resolved_hint) == _host_of(url))
    max_workers = max(1, min(_VOD_STITCH_WORKERS, 2 if same_host else _VOD_STITCH_WORKERS))
    workers_count = min(max_workers, num_windows)
    candidates = _candidate_upstream_urls(url)

    cond = threading.Condition()
    closed_flag = [False]
    fatal_error = [False]
    buffered: Dict[int, bytes] = {}
    next_read = [body_start]
    next_window = [0]
    preopened = {0: upstream_resp}
    active_resps = {upstream_resp}
    active_workers = [workers_count]

    def _close_resp(resp_obj):
        if resp_obj is None:
            return
        with cond:
            active_resps.discard(resp_obj)
        try:
            resp_obj.close()
        except Exception:
            pass

    def _register_resp(resp_obj):
        with cond:
            if closed_flag[0] or fatal_error[0]:
                try:
                    resp_obj.close()
                except Exception:
                    pass
                return False
            active_resps.add(resp_obj)
            return True

    def _mark_fatal(reason: str = ""):
        with cond:
            if not fatal_error[0]:
                fatal_error[0] = True
                if reason:
                    print(f"[IPTV Direct VOD] upstream range stall ({reason}) for {url[:70]}")
            resps = list(active_resps)
            cond.notify_all()
        for r in resps:
            try:
                r.close()
            except Exception:
                pass

    def open_range_range(f: int, win_end: int):
        deadline = time.time() + 25.0
        max_attempts = 16
        attempt = 0
        delay = 0.15
        while attempt < max_attempts and time.time() < deadline:
            attempt += 1
            with cond:
                if closed_flag[0] or fatal_error[0]:
                    return None
            req_hdrs = {
                'User-Agent': _VOD_BROWSER_UA,
                'Accept-Encoding': 'identity',
                'Connection': 'keep-alive',
                'Range': f"bytes={f}-{win_end}",
            }
            stop_trying = False
            # Prefer the redirect-resolved final URL: redirect chains add 1-4s
            # per request and throttle hard when several ranges fetch in parallel.
            hint = _get_cached_vod_final_url(url)
            if hint:
                resp_obj = None
                try:
                    req = urllib.request.Request(hint, headers=req_hdrs, method='GET')
                    resp_obj = urllib.request.urlopen(req, timeout=10, context=_SSL_CTX)
                    st = int(getattr(resp_obj, 'status', 200) or 200)
                    resp_cl = str((resp_obj.headers.get('Content-Length') if getattr(resp_obj, 'headers', None) else '') or '').strip()
                    if st in (200, 206) and not (st == 200 and f > 0) and not (st == 200 and resp_cl == '0'):
                        try:
                            final_now = resp_obj.geturl() or hint
                            _remember_vod_final_url(url, final_now)
                        except Exception:
                            pass
                        if _register_resp(resp_obj):
                            return resp_obj
                        return None
                    _close_resp(resp_obj)
                    resp_obj = None
                    if st == 200 and resp_cl == '0':
                        _forget_vod_final_url(url, hint)
                    elif st in (401, 404, 410) or (st == 200 and f > 0):
                        _forget_vod_final_url(url, hint)
                    elif st in (200, 403) and attempt >= 2:
                        _forget_vod_final_url(url, hint)
                except urllib.error.HTTPError as he:
                    code = int(getattr(he, 'code', 0) or 0)
                    try:
                        he.close()
                    except Exception:
                        pass
                    if code == 416:
                        _forget_vod_final_url(url, hint)
                        stop_trying = True
                    elif code in (401, 404, 410) or (code == 403 and attempt >= 2) or attempt >= 3:
                        _forget_vod_final_url(url, hint)
                    elif code in (429, 503) and attempt <= 2:
                        sleep_s = min(delay, max(0.0, deadline - time.time()))
                        if sleep_s > 0:
                            _sleep(min(0.35, sleep_s))
                        delay = min(1.5, delay * 1.5)
                        continue
                except Exception:
                    if attempt >= 2:
                        _forget_vod_final_url(url, hint)
            if stop_trying:
                return None
            try:
                req = urllib.request.Request(candidates[0], headers=req_hdrs, method='GET')
                resp_obj = urllib.request.urlopen(req, timeout=10, context=_SSL_CTX)
                st = int(getattr(resp_obj, 'status', 200) or 200)
                resp_cl = str((resp_obj.headers.get('Content-Length') if getattr(resp_obj, 'headers', None) else '') or '').strip()
                if st in (200, 206):
                    if (st == 200 and f > 0) or (st == 200 and resp_cl == '0'):
                        _close_resp(resp_obj)
                    else:
                        try:
                            final_now = resp_obj.geturl() or candidates[0]
                            _remember_vod_final_url(url, final_now)
                        except Exception:
                            pass
                        if _register_resp(resp_obj):
                            return resp_obj
                        return None
                else:
                    _close_resp(resp_obj)
            except urllib.error.HTTPError as he:
                code = int(getattr(he, 'code', 0) or 0)
                try:
                    he.close()
                except Exception:
                    pass
                if code in (404, 410, 416):
                    stop_trying = True
                elif code in (429, 503):
                    # Back off so parallel Range workers don't trip Xtream rate limits.
                    delay = max(1.0, min(3.0, delay * 2.5))
            except Exception:
                pass
            if stop_trying:
                return None
            sleep_s = min(delay, max(0.0, deadline - time.time()))
            if sleep_s <= 0:
                break
            sleep_until = time.time() + sleep_s
            while time.time() < sleep_until:
                with cond:
                    if closed_flag[0] or fatal_error[0]:
                        return None
                _sleep(0.05)
            delay = min(1.5, delay * 1.5)
        return None

    def fetch_window(win_start: int, preopened_resp):
        win_end = min(win_start + window_size - 1, body_end)
        f = win_start
        resp_obj = preopened_resp
        last_progress = time.time()
        win_read_start = last_progress
        win_bytes = 0
        no_progress_reads = 0
        try:
            while f <= win_end:
                with cond:
                    stop_now = closed_flag[0] or fatal_error[0]
                if stop_now:
                    _close_resp(resp_obj)
                    return
                if resp_obj is None:
                    resp_obj = open_range_range(f, win_end)
                    if resp_obj is None:
                        with cond:
                            was_closed = closed_flag[0]
                        if not was_closed:
                            _mark_fatal(f"range {f}-{win_end} rejected")
                        return
                try:
                    n = min(_VOD_STITCH_CHUNK, win_end - f + 1)
                    chunk = resp_obj.read(n)
                except Exception:
                    _close_resp(resp_obj)
                    resp_obj = None
                    _forget_vod_final_url(url)
                    no_progress_reads += 1
                    _sleep(min(0.5, 0.05 * no_progress_reads))
                    continue
                if not chunk:
                    _close_resp(resp_obj)
                    resp_obj = None
                    no_progress_reads += 1
                    if no_progress_reads >= 2:
                        _forget_vod_final_url(url)
                    if (time.time() - last_progress) > 15.0:
                        _mark_fatal(f"no progress at {f}")
                        return
                    _sleep(min(0.5, 0.05 * no_progress_reads))
                    continue
                no_progress_reads = 0
                win_bytes += len(chunk)
                stop_after = False
                with cond:
                    if closed_flag[0]:
                        stop_after = True
                    else:
                        if f not in buffered:
                            buffered[f] = chunk
                        f += len(chunk)
                        last_progress = time.time()
                        cond.notify_all()
                        stop_after = fatal_error[0]
                if stop_after:
                    _close_resp(resp_obj)
                    return
        finally:
            dt_win = time.time() - win_read_start
            if win_bytes >= 65536 and dt_win > 4.0 and (win_bytes / dt_win) < 90000:
                _forget_vod_final_url(url)
            _close_resp(resp_obj)

    def worker_loop():
        try:
            while True:
                with cond:
                    while True:
                        if closed_flag[0] or fatal_error[0]:
                            return
                        if next_window[0] >= num_windows:
                            return
                        idx = next_window[0]
                        if not _vod_stitch_window_allowed(
                            idx, next_read[0], body_start, window_size, prefetch_bytes
                        ):
                            cond.wait(0.5)
                            continue
                        win_start = body_start + idx * window_size
                        next_window[0] += 1
                        pre = preopened.pop(idx, None)
                        break
                fetch_window(win_start, pre)
        finally:
            with cond:
                active_workers[0] -= 1
                cond.notify_all()

    def close_stitch():
        with cond:
            if closed_flag[0]:
                return
            closed_flag[0] = True
            resps = list(active_resps)
            active_resps.clear()
            buffered.clear()
            cond.notify_all()
        for r in resps:
            try:
                r.close()
            except Exception:
                pass
        flush_watch(force_final=True)
        release_vod_host()

    def gen_stitched():
        try:
            while True:
                with cond:
                    while True:
                        if closed_flag[0]:
                            return
                        chunk = buffered.pop(next_read[0], None)
                        if chunk is not None:
                            next_read[0] += len(chunk)
                            cond.notify_all()
                            break
                        if active_workers[0] <= 0 or fatal_error[0]:
                            return
                        cond.wait(0.5)
                bytes_sent[0] += len(chunk)
                flush_watch(force_final=False)
                yield chunk
        except (GeneratorExit, Exception):
            pass
        finally:
            close_stitch()

    for _ in range(workers_count):
        threading.Thread(target=worker_loop, daemon=True).start()

    resp_obj = Response(gen_stitched(), status=response_status, headers=out_headers, mimetype=ctype)
    resp_obj.call_on_close(close_stitch)
    return resp_obj

def _stream_vod_fmp4(
    url: str,
    device_id: str,
    name: str,
    group: str,
    logo: str,
    preview: bool,
    start_sec: float = 0.0,
    force_probe: bool = False,
    viewer_meta: Optional[Dict[str, str]] = None,
    night_mode: bool = False,
    allow_hevc: bool = False,
) -> Response:
    """Single-stage direct VOD -> fragmented MP4 remux (for seek/MKV/codec fallback)."""
    # Reuse cached CDN redirect target when available so ffprobe/ffmpeg don't
    # hammer rate-limited Xtream panels twice (avoiding HTTP 429).
    cached_cdn = _get_cached_vod_final_url(url)
    stream_input = cached_cdn or url
    v_codec, a_codec = _probe_vod_codecs(stream_input, timeout=10.0)
    v_w, v_h = _cached_vod_dims(stream_input)

    cmd = _build_direct_vod_fmp4_cmd(
        stream_input,
        start_offset=start_sec,
        v_codec=v_codec,
        a_codec=a_codec,
        night_mode=night_mode,
        allow_hevc=allow_hevc,
        width=v_w,
        height=v_h,
    )
    popen_kwargs = {'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE}
    if os.name != 'nt':
        popen_kwargs['start_new_session'] = True
    proc = subprocess.Popen(cmd, **popen_kwargs)
    register_stream(proc)
    dev_key = normalize_device_id(device_id) or DEFAULT_DEVICE_ID
    stale_proc: Optional[subprocess.Popen] = None
    if not preview:
        with _vod_fmp4_lock:
            prev_entry = _active_vod_fmp4.get(dev_key)
            if prev_entry and prev_entry[0] is not proc:
                stale_proc = prev_entry[0]
            _active_vod_fmp4[dev_key] = (proc, url)
    if stale_proc is not None:
        unregister_stream(stale_proc)
        kill_process(stale_proc)
    vod_host = _track_vod_host_enter(url)
    vod_released = [False]
    err_lines: deque = deque(maxlen=6)

    def drain_stderr():
        try:
            if proc.stderr:
                for raw in proc.stderr:
                    ln = raw.decode('utf-8', errors='ignore').strip()
                    if ln:
                        err_lines.append(ln)
        except Exception:
            pass

    threading.Thread(target=drain_stderr, daemon=True).start()

    start_wall = time.time()
    bytes_sent = [0]
    reported_watch_sec = [0.0]
    cleaned = [False]
    if (not preview) and viewer_meta and (name or group):
        v_key = viewer_meta.get("device_id") or device_id
        stream_tracker.touch_viewer(
            v_key,
            account_id=viewer_meta.get("account_id") or "",
            account_name=viewer_meta.get("account_name") or "",
            device_id=viewer_meta.get("device_id") or device_id,
            client=viewer_meta.get("client") or "",
            title=name or "VOD",
            kind="vod",
            group=group or "",
            url=url,
            state="playing",
        )

    def flush_fmp4_watch(force_final: bool = False):
        if preview or bytes_sent[0] < 524288:
            return
        catalog_db.note_host_probe(url, ok=True)
        elapsed = time.time() - start_wall
        if elapsed < MIN_WATCH_SESSION_SEC:
            return
        delta = elapsed - reported_watch_sec[0]
        if (force_final and delta >= 1.0) or ((not force_final) and delta >= 15.0):
            first_tick = (reported_watch_sec[0] <= 0.0)
            reported_watch_sec[0] = elapsed
            try:
                record_iptv_watch(
                    url,
                    delta,
                    name=name,
                    group=group,
                    logo=logo,
                    new_session=(first_tick and start_sec <= 0),
                    device_id=device_id,
                )
            except Exception:
                pass

    def cleanup_proc():
        if cleaned[0]:
            return
        cleaned[0] = True
        if not preview:
            with _vod_fmp4_lock:
                cur_entry = _active_vod_fmp4.get(dev_key)
                if cur_entry and cur_entry[0] is proc:
                    _active_vod_fmp4.pop(dev_key, None)
        unregister_stream(proc)
        kill_process(proc)
        if not vod_released[0]:
            vod_released[0] = True
            _track_vod_host_exit(vod_host)
        if bytes_sent[0] == 0:
            if cached_cdn:
                _forget_vod_final_url(url, cached_cdn)
            if err_lines:
                print(f"[IPTV Direct fMP4 Error] {url[:80]} -> {' | '.join(err_lines)}")
            catalog_db.note_host_probe(url, ok=False)
            if not preview:
                health_registry.record_feedback(url=url, event="error", notify=False)
        flush_fmp4_watch(force_final=True)

    def gen_fmp4():
        read_chunk = getattr(proc.stdout, 'read1', proc.stdout.read)
        try:
            while True:
                data = read_chunk(32768)
                if not data:
                    break
                bytes_sent[0] += len(data)
                flush_fmp4_watch(force_final=False)
                yield data
        except GeneratorExit:
            pass
        finally:
            cleanup_proc()

    response = Response(gen_fmp4(), mimetype='video/mp4')
    response.call_on_close(cleanup_proc)
    response.headers['Content-Disposition'] = 'inline; filename="stream.mp4"'
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    response.headers['X-Accel-Buffering'] = 'no'
    response.headers['Accept-Ranges'] = 'none'
    response.headers['Access-Control-Allow-Origin'] = '*'
    return response


@stream_bp.route('/stream.ts', methods=['GET', 'HEAD'])
@stream_bp.route('/stream.mp4', methods=['GET', 'HEAD'])
def stream():
    b64_url = request.args.get('b64')
    if not b64_url:
        return "Missing URL", 400

    try:
        url = base64.b64decode(b64_url).decode('utf-8')
    except Exception:
        return "Invalid Base64", 400

    # A playlist must never be able to make the relay read the TV, the LAN or
    # the proxy's own control endpoints. Only public playable URLs are allowed.
    url = is_safe_remote_url(url, schemes=("http", "https", "rtsp"))
    if not url:
        return "Unsafe stream URL", 403

    fmt = (request.args.get('fmt') or ('mp4' if request.path.endswith('.mp4') else 'ts')).strip().lower()
    preview = (request.args.get('preview') == '1')
    remux = (request.args.get('remux') == '1')
    night = (request.args.get('night') == '1')
    name = (request.args.get('name') or '').strip()
    group = (request.args.get('group') or '').strip()
    logo = (request.args.get('logo') or '').strip()
    try:
        start_sec = max(0.0, float(request.args.get('start') or 0))
    except (TypeError, ValueError):
        start_sec = 0.0
    device_id = device_from_request(request)
    viewer_meta = _current_viewer_meta()

    from core import xtream_series

    resolved_ep = xtream_series.resolve_playable_series_url(url, name=name)
    if resolved_ep:
        url = resolved_ep

    chosen_url, swap_reason = _select_upstream_url(
        url,
        name=name,
        start_sec=start_sec,
        is_head=(request.method == 'HEAD'),
        range_hdr=(request.headers.get('Range') or '').strip(),
    )
    if chosen_url is None:
        if not preview and not _is_vod_url(url):
            stream_tracker.mark_offline(url=url, reason="Servidor fora do ar (404)")
        return Response(b"", status=404, headers={"Access-Control-Allow-Origin": "*"})
    if chosen_url != url:
        req_host = _host_of(url)
        dst_host = _host_of(chosen_url)
        if swap_reason == "dead_host":
            print(f"[IPTV Mirror Swap] {req_host} -> {dst_host} ({name or url[:40]})")
        else:
            print(f"[IPTV Load Balancer] {req_host} -> {dst_host} ({name or url[:40]})")
        url = chosen_url

    if fmt == 'mp4' and _is_vod_url(url):
        cached_dead = _get_cached_dead_vod(url)
        if cached_dead:
            return Response(b'', status=cached_dead, headers={'Access-Control-Allow-Origin': '*'})
        is_tv_dev = device_id.startswith("tv-")
        allow_hevc = is_tv_dev or (request.args.get('hevc') == '1')
        if start_sec <= 0 and not remux and not night and _is_direct_browser_vod_url(url):
            if is_tv_dev or not _vod_needs_browser_transcode(url, allow_hevc=allow_hevc):
                direct_resp = _stream_vod_passthrough(
                    url,
                    device_id=device_id,
                    name=name,
                    group=group,
                    logo=logo,
                    preview=preview,
                    viewer_meta=viewer_meta,
                )
                if direct_resp is not None:
                    return direct_resp
        if request.method == 'HEAD':
            return Response(b'', status=200, headers={'Accept-Ranges': 'none', 'Access-Control-Allow-Origin': '*'}, mimetype='video/mp4')
        pre_err = _ensure_vod_fmp4_reachable(url)
        if pre_err:
            return Response(b'', status=pre_err, headers={'Access-Control-Allow-Origin': '*'})
        return _stream_vod_fmp4(
            url,
            device_id=device_id,
            name=name,
            group=group,
            logo=logo,
            preview=preview,
            start_sec=start_sec,
            force_probe=remux,
            viewer_meta=viewer_meta,
            night_mode=night,
            allow_hevc=allow_hevc,
        )

    relay = _get_or_create_relay(
        url,
        name=name,
        group=group,
        logo=logo,
        start_offset=start_sec,
        device_id=device_id,
        night_mode=night,
        preview=preview,
    )
    start_seq = relay.subscribe(preview, device_id=device_id, viewer_meta=viewer_meta)
    unsub_done = [False]
    v_dev_id = viewer_meta.get("device_id") or device_id

    def unsub_once():
        if not unsub_done[0]:
            unsub_done[0] = True
            relay.unsubscribe(preview, device_id=device_id, viewer_device_id=v_dev_id)

    if fmt == 'mp4':
        # Zero-CPU remux from shared MPEG-TS relay to fragmented MP4 for live TV / non-VOD web streams.
        # Omit +genpts here: FFmpeg #1 already writes MPEG-TS timestamps and +genpts on B-frame
        # MPEG-TS inputs can shift video PTS/DTS away from audio after stalls.
        cmd = [
            get_ffmpeg_binary(),
            '-hide_banner',
            '-loglevel', 'error',
            '-dts_delta_threshold', '3600',
            '-fflags', '+discardcorrupt',
            '-f', 'mpegts',
            '-i', 'pipe:0',
            '-c', 'copy',
            '-bsf:a', 'aac_adtstoasc',
            '-avoid_negative_ts', 'make_zero',
            '-f', 'mp4',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            'pipe:1',
        ]
        popen_kwargs = {'stdin': subprocess.PIPE, 'stdout': subprocess.PIPE, 'stderr': subprocess.DEVNULL}
        if os.name != 'nt':
            popen_kwargs['start_new_session'] = True
        mp4_proc = subprocess.Popen(cmd, **popen_kwargs)
        register_stream(mp4_proc)
        stop_feed = [False]
        av_aligner = _LeadingAudioTsAligner()

        def cleanup_mp4():
            stop_feed[0] = True
            unregister_stream(mp4_proc)
            kill_process(mp4_proc)
            unsub_once()

        def feed_ts():
            try:
                for chunk in relay.iter_chunks(
                    start_seq,
                    on_close=unsub_once,
                    preview=preview,
                    device_id=device_id,
                    stop_on_wrap=True,
                ):
                    if stop_feed[0] or not mp4_proc.stdin:
                        break
                    aligned = av_aligner.feed(chunk)
                    if aligned:
                        mp4_proc.stdin.write(aligned)
                        mp4_proc.stdin.flush()
            except Exception:
                pass
            finally:
                try:
                    if mp4_proc.stdin:
                        mp4_proc.stdin.close()
                except Exception:
                    pass

        threading.Thread(target=feed_ts, daemon=True).start()

        def gen_mp4():
            read_chunk = getattr(mp4_proc.stdout, 'read1', mp4_proc.stdout.read)
            try:
                while True:
                    data = read_chunk(32768)
                    if not data:
                        break
                    yield data
            except GeneratorExit:
                pass
            finally:
                cleanup_mp4()

        response = Response(gen_mp4(), mimetype='video/mp4')
        response.call_on_close(cleanup_mp4)
        response.headers['Content-Disposition'] = 'inline; filename="stream.mp4"'
    else:
        def _ts_aligned_stream():
            aligner = _LeadingAudioTsAligner(max_probe_bytes=131072)
            for chunk in relay.iter_chunks(start_seq, on_close=unsub_once, preview=preview, device_id=device_id):
                aligned = aligner.feed(chunk)
                if aligned:
                    yield aligned
            if getattr(aligner, "_pre_buf", None):
                yield bytes(aligner._pre_buf)
                aligner._pre_buf.clear()

        response = Response(_ts_aligned_stream(), mimetype='video/MP2T')
        response.call_on_close(unsub_once)
        response.headers['Content-Disposition'] = 'inline; filename="stream.ts"'

    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    response.headers['X-Accel-Buffering'] = 'no'
    response.headers['Accept-Ranges'] = 'none'
    response.headers['Access-Control-Allow-Origin'] = '*'

    return response
