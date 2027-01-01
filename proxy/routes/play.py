"""Controlled IPTV direct offload resolve/lease APIs and the public /play page."""
from __future__ import annotations

import base64
import ipaddress
import os
import queue
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urljoin, urlsplit

from flask import Blueprint, Response, g, jsonify, request

from core import access, device_scope, iptv_offload, remote_control
from core.sanitize import clean_text, is_safe_remote_url, safe_urlopen

play_bp = Blueprint("play", __name__)

_BROWSER_VOD_RE = re.compile(r"\.(?:mp4|m4v|webm|mov)(?:\?.*)?$", re.I)
_UNSUPPORTED_VOD_RE = re.compile(r"\.(?:mkv|avi|flv|wmv|ts)(?:\?.*)?$", re.I)
_WORKERS_TS_RE = re.compile(r"/t/(\d{9,11})\.")
_M3U8_URI_ATTR_RE = re.compile(r'URI="([^"]+)"')
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 OPR/142.0.0.0"
)
_HLS_UA = "VLC/3.0.18 LibVLC/3.0.18"
_RELAY_SSL_CTX = ssl.create_default_context()
_RELAY_SSL_CTX.check_hostname = False
_RELAY_SSL_CTX.verify_mode = ssl.CERT_NONE
_https_vod_lock = threading.Lock()
_https_vod_cache: Dict[str, Tuple[str, float]] = {}


def _resolve_https_direct_vod_url(url: str) -> str:
    """Resolve HTTP VOD URLs (e.g. Cloudflare Workers redirects) into verified HTTPS URLs.

    Returns an ``https://...`` URL when available so HTTPS browsers can play
    directly inside the MeuTV SPA with full navigation and zero /play redirect.
    """
    cleaned = str(url or "").strip()
    if not cleaned.lower().startswith("http://"):
        return cleaned if cleaned.lower().startswith("https://") else ""
    now = time.time()
    with _https_vod_lock:
        cached = _https_vod_cache.get(cleaned)
        if cached and cached[1] > now:
            return cached[0]
    https_target = ""
    try:
        req = urllib.request.Request(
            cleaned,
            headers={
                "User-Agent": _BROWSER_UA,
                "Range": "bytes=0-0",
            },
        )
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            final_url = str(resp.geturl() or "").strip()
        if final_url.lower().startswith("https://"):
            https_target = final_url
        elif final_url.lower().startswith("http://"):
            host = (urlsplit(final_url).hostname or "").lower()
            if host.endswith(".workers.dev"):
                cand = "https://" + final_url[len("http://"):]
                ctx = ssl.create_default_context()
                probe_len = 131072
                req2 = urllib.request.Request(
                    cand,
                    headers={
                        "User-Agent": _BROWSER_UA,
                        "Origin": "https://tv.agilsystem.com.br",
                        "Range": f"bytes=0-{probe_len - 1}",
                    },
                )
                t_start = time.time()
                with urllib.request.urlopen(req2, timeout=2.2, context=ctx) as r2:
                    if r2.status in (200, 206):
                        sample = r2.read(probe_len)
                        elapsed = max(0.05, time.time() - t_start)
                        # Throttled single-connection Workers (~1.6 Mbps) stutter in native
                        # direct <video>; fall back cleanly to 3-worker proxy passthrough.
                        if len(sample) >= 32768 and (len(sample) / elapsed) < 240000:
                            https_target = ""
                        else:
                            https_target = cand
    except Exception:
        return ""
    if not https_target:
        return ""
    ttl = 120.0
    m = _WORKERS_TS_RE.search(https_target)
    if m:
        try:
            exp_ts = float(int(m.group(1)))
            if exp_ts > now + 30:
                ttl = min(300.0, max(30.0, exp_ts - now - 30.0))
        except Exception:
            pass
    with _https_vod_lock:
        if len(_https_vod_cache) > 200:
            expired = [k for k, v in _https_vod_cache.items() if v[1] <= now]
            for k in expired:
                _https_vod_cache.pop(k, None)
            if len(_https_vod_cache) > 200:
                _https_vod_cache.clear()
        _https_vod_cache[cleaned] = (https_target, now + ttl)
    return https_target


def _app_dir() -> Path:
    return Path(os.environ.get("APP_DIR") or (Path(__file__).resolve().parents[2] / "app")).resolve()


def _is_https(req) -> bool:
    proto = (req.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    return bool(req.is_secure or proto == "https")


def _public_host(req) -> str:
    fwd_host = (req.headers.get("X-Forwarded-Host") or "").split(",")[0].strip()
    host = fwd_host or (req.headers.get("Host") or req.host or "").strip()
    if not host or not re.match(r"^[A-Za-z0-9.\-:\[\]]+$", host):
        try:
            host = urlsplit(access.public_url()).netloc
        except Exception:
            host = ""
    return host


def _parse_float(raw: Any, default: float = 0.0, lo: float = 0.0, hi: float = 86400.0) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return default
    if val != val or val in (float("inf"), float("-inf")):
        return default
    return max(lo, min(hi, val))


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _is_lan_request(req) -> bool:
    """Return True when the caller connects directly over local LAN HTTP."""
    if _is_https(req):
        return False
    host = _public_host(req)
    hostname = host.split(":", 1)[0].strip("[]").lower()
    if not hostname or hostname == "localhost" or hostname.endswith((".local", ".lan")):
        return True
    try:
        ip = ipaddress.ip_address(hostname)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def _offload_enabled_for_request(req, proc_mode: str = "auto") -> Tuple[bool, str]:
    mode = (os.environ.get("MEUTV_IPTV_OFFLOAD") or "").strip().lower()
    if mode in ("0", "false", "no", "off", "disabled"):
        return False, "offload_disabled"
    pm = str(proc_mode or "auto").strip().lower()
    if pm == "server":
        return False, "server_mode"
    if mode in ("all", "force") or pm == "client":
        return True, ""
    if _is_lan_request(req):
        return False, "lan_proxy"
    return True, ""


def _classify_sources(
    url: str,
    name: str,
    start_sec: float,
    is_vod_hint: bool = False,
    is_tv: bool = False,
    allow_hevc: bool = False,
) -> Tuple[Optional[str], List[Dict[str, str]], bool, bool, str]:
    """Choose upstream URL and classify browser-playable direct sources.

    Returns (chosen_url, sources, is_vod, proxy_native_vod, swap_reason).
    ``sources`` is ordered best-first; each entry carries its own player mode
    (native / hls / mpegts) so the client can try Xtream HLS before raw TS.
    """
    from routes import stream as stream_mod

    chosen, swap_reason = stream_mod._select_upstream_url(
        url,
        name=name,
        start_sec=start_sec,
        is_head=False,
        range_hdr="",
    )
    if not chosen:
        return None, [], False, False, swap_reason or "upstream_unavailable"
    is_vod = bool(stream_mod._is_vod_url(chosen) or stream_mod._is_vod_url(url) or is_vod_hint)
    needs_transcode = bool(
        is_vod
        and (not is_tv)
        and stream_mod._is_direct_browser_vod_url(chosen)
        and not stream_mod._is_hls_url(chosen)
        and stream_mod._vod_needs_browser_transcode(chosen, allow_hevc=bool(is_tv or allow_hevc))
    )
    candidates = stream_mod._candidate_upstream_urls(chosen)
    if chosen not in candidates:
        candidates = [chosen] + list(candidates)

    def _mode_for(u: str) -> str:
        if stream_mod._is_hls_url(u):
            return "hls"
        low = (u or "").lower()
        if _BROWSER_VOD_RE.search(low):
            return "" if needs_transcode else "native"
        if is_vod:
            # MKV/AVI/MPEG-TS movies need the proxy remux path.
            if _UNSUPPORTED_VOD_RE.search(low):
                return ""
            return ""
        # Live/unknown .ts or extensionless streams are MPEG-TS.
        return "mpegts"

    sources: List[Dict[str, str]] = []
    seen = set()
    for cand in candidates:
        u = str(cand or "").strip()
        if not u or u in seen:
            continue
        mode = _mode_for(u)
        if not mode:
            continue
        seen.add(u)
        sources.append({"url": u, "mode": mode})
        if len(sources) >= 4:
            break
    proxy_native_vod = bool(
        is_vod
        and (not needs_transcode)
        and stream_mod._is_direct_browser_vod_url(chosen)
        and not stream_mod._is_hls_url(chosen)
    )
    return chosen, sources, is_vod, proxy_native_vod, swap_reason or ""


def _make_signed_relay_path(endpoint: str, token: str, target_url: str) -> str:
    """Build a lease-bound, HMAC-signed relay path safe for HTTPS browser pages."""
    b64 = base64.urlsafe_b64encode(str(target_url).encode("utf-8")).decode("ascii").rstrip("=")
    sig = iptv_offload.sign_relay_url(token, target_url)
    return (
        f"{endpoint}?lt={quote(token, safe='')}"
        f"&u={quote(b64, safe='')}&sig={quote(sig, safe='')}"
    )


def _make_browser_sources(
    sources: List[Dict[str, str]],
    token: str,
    *,
    https_page: bool,
) -> List[Dict[str, str]]:
    """Transform direct sources into CORS/HTTPS-safe client sources when needed."""
    out: List[Dict[str, str]] = []
    seen = set()

    def _add(url_val: str, mode_val: str) -> None:
        key = (mode_val, url_val)
        if not url_val or key in seen:
            return
        seen.add(key)
        out.append({"url": url_val, "mode": mode_val})

    for src in sources or []:
        u = str(src.get("url") or "").strip()
        mode = str(src.get("mode") or "").strip().lower()
        if not u or not mode:
            continue
        is_http = u.lower().startswith("http://")
        if mode == "hls":
            if https_page and is_http:
                _add(_make_signed_relay_path("/api/iptv/hls", token, u), "hls")
            else:
                _add(u, "hls")
                _add(_make_signed_relay_path("/api/iptv/hls", token, u), "hls")
        elif mode == "mpegts":
            if https_page and is_http:
                _add(_make_signed_relay_path("/api/iptv/ts_relay", token, u), "mpegts")
            else:
                _add(u, "mpegts")
        else:
            _add(u, mode)
    return out


def _rewrite_m3u8_manifest(text: str, base_url: str, token: str) -> str:
    """Rewrite M3U8 URIs (playlists, segments, keys, maps) to signed proxy relays."""
    out: List[str] = []
    next_is_playlist = False

    def _signed_target(raw_uri: str, force_hls: bool = False) -> str:
        abs_u = urljoin(base_url, str(raw_uri or "").strip())
        safe_u = is_safe_remote_url(abs_u, schemes=("http", "https"))
        if not safe_u:
            return ""
        is_pl = force_hls or urlsplit(safe_u).path.lower().endswith((".m3u8", ".m3u"))
        ep = "/api/iptv/hls" if is_pl else "/api/iptv/hls_seg"
        return _make_signed_relay_path(ep, token, safe_u)

    for ln in (text or "").splitlines():
        s = ln.strip()
        if not s:
            out.append(ln)
            continue
        if s.startswith("#"):
            up = s.upper()
            if up.startswith("#EXT-X-STREAM-INF"):
                next_is_playlist = True
                out.append(ln)
                continue
            if up.startswith(("#EXT-X-MEDIA", "#EXT-X-I-FRAME-STREAM-INF", "#EXT-X-KEY", "#EXT-X-SESSION-KEY", "#EXT-X-MAP")):
                force_hls = up.startswith(("#EXT-X-MEDIA", "#EXT-X-I-FRAME-STREAM-INF"))
                def _repl(m):
                    rewritten = _signed_target(m.group(1), force_hls=force_hls)
                    return f'URI="{rewritten}"' if rewritten else m.group(0)
                out.append(_M3U8_URI_ATTR_RE.sub(_repl, ln))
                continue
            out.append(ln)
            continue
        rewritten = _signed_target(s, force_hls=next_is_playlist)
        next_is_playlist = False
        if rewritten:
            out.append(rewritten)
    return "\n".join(out)


def _normalize_logo(raw: object) -> str:
    txt = str(raw or "").strip()[:500]
    if not txt:
        return ""
    idx = txt.rfind("/logo?b64=")
    if idx > 0 and txt[:idx].lower().startswith(("http://", "https://")):
        return txt[idx:]
    return txt


def _build_proxy_url(
    url: str,
    *,
    name: str = "",
    group: str = "",
    logo: str = "",
    device_id: str = "",
    is_vod: bool = False,
    proxy_native_vod: bool = False,
    allow_hevc: bool = False,
    start_sec: float = 0.0,
    lease_token: str = "",
) -> str:
    b64 = base64.b64encode(str(url or "").encode("utf-8")).decode("ascii")
    logo = _normalize_logo(logo)
    params = [
        "b64=" + quote(b64, safe=""),
        "fmt=mp4",
    ]
    if name:
        params.append("name=" + quote(str(name), safe=""))
    if group:
        params.append("group=" + quote(str(group), safe=""))
    if logo:
        params.append("logo=" + quote(str(logo), safe=""))
    if device_id:
        params.append("device=" + quote(str(device_id), safe=""))
    if is_vod and allow_hevc:
        params.append("hevc=1")
    if is_vod and not proxy_native_vod:
        params.append("remux=1")
    if is_vod and not proxy_native_vod and start_sec > 0.5:
        params.append("start=" + str(max(0, int(round(start_sec)))))
    if lease_token:
        params.append("lt=" + quote(str(lease_token), safe=""))
    return "/stream.ts?" + "&".join(params)


def _lease_payload(rec: Dict[str, Any]) -> Dict[str, Any]:
    token = str(rec.get("lease_token") or "")
    proxy_url = _build_proxy_url(
        str(rec.get("url") or ""),
        name=str(rec.get("name") or rec.get("title") or ""),
        group=str(rec.get("group") or ""),
        logo=str(rec.get("logo") or ""),
        device_id=str(rec.get("device_id") or ""),
        is_vod=bool(rec.get("is_vod")),
        proxy_native_vod=bool(rec.get("proxy_native_vod")),
        allow_hevc=bool(rec.get("allow_hevc")),
        start_sec=float(rec.get("start_sec") or 0.0),
        lease_token=token,
    )
    return {
        "ok": True,
        "lease_id": rec.get("id") or "",
        "lease_token": token,
        "ttl_sec": rec.get("ttl_sec") or iptv_offload.lease_ttl_sec(),
        "heartbeat_interval": rec.get("heartbeat_interval") or iptv_offload.DEFAULT_HEARTBEAT_INTERVAL_SEC,
        "sources": rec.get("sources") or [],
        "mode": rec.get("mode") or "proxy",
        "proxy_url": proxy_url,
        "is_vod": bool(rec.get("is_vod")),
        "is_live": bool(rec.get("is_live")),
        "proxy_native_vod": bool(rec.get("proxy_native_vod")),
        "start_sec": float(rec.get("start_sec") or 0.0),
        "title": rec.get("title") or rec.get("name") or "MeuTV",
        "name": rec.get("name") or rec.get("title") or "",
        "group": rec.get("group") or "",
        "quality": rec.get("quality") or "",
        "badge": rec.get("badge") or "",
        "kind": rec.get("kind") or "",
        "device_id": rec.get("device_id") or "",
        "expires_in": max(0.0, float(rec.get("expires_at") or 0.0) - time.time()),
    }


def _device_from_payload(payload: Dict[str, Any]) -> str:
    raw = (
        payload.get("device_id")
        or payload.get("deviceId")
        or request.headers.get(device_scope.DEVICE_ID_HEADER)
        or request.args.get("device")
        or ""
    )
    if device_scope.is_valid_device_id(raw):
        return device_scope.normalize_device_id(raw)
    return device_scope.resolve_device_id(request)


def _caller_account() -> Tuple[str, str]:
    tok = getattr(g, "access_token", None)
    if isinstance(tok, dict):
        return str(tok.get("id") or "").strip(), str(tok.get("name") or "").strip()
    return "", ""


@play_bp.route("/api/iptv/resolve", methods=["POST"])
def resolve_iptv():
    """Resolve an IPTV stream into browser-playable direct sources + a lease."""
    payload = request.get_json(silent=True) or {}
    raw_url = str(payload.get("url") or "").strip()
    url = is_safe_remote_url(raw_url, schemes=("http", "https"))
    if not url:
        return jsonify({"ok": False, "error": "invalid_url"}), 400

    device_id = _device_from_payload(payload)
    acct_id, acct_name = _caller_account()
    title = clean_text(payload.get("title") or payload.get("name") or "", 140, "IPTV")
    name = clean_text(payload.get("name") or title, 140, title)

    from core import xtream_series
    from routes import stream as stream_mod

    # Free any muted Home hover preview relays immediately before starting real
    # playback resolution so single-connection IPTV lines are not blocked.
    try:
        stream_mod.stop_preview_relays()
    except Exception:
        pass

    resolved_ep = xtream_series.resolve_playable_series_url(url, name=name)
    if resolved_ep:
        url = resolved_ep
    group = clean_text(payload.get("group") or "", 80)
    logo = _normalize_logo(payload.get("logo") or "")
    quality = clean_text(payload.get("quality") or "", 16)
    badge = clean_text(payload.get("badge") or "", 32)
    cid = str(payload.get("cid") or "").strip()[:40]
    kind = clean_text(payload.get("kind") or "", 24)
    client = clean_text(payload.get("client") or ("tv" if device_id.startswith("tv-") else "web"), 20, "web")
    is_series = _parse_bool(payload.get("is_series"))
    start_sec = _parse_float(payload.get("start_sec"), 0.0, 0.0, 86400.0)

    payload_is_vod = _parse_bool(payload.get("is_vod"))
    in_iframe = _parse_bool(payload.get("in_iframe"))
    play_https_upgraded = _parse_bool(payload.get("play_https_upgraded"))
    hint_pm = clean_text(payload.get("proc_mode") or "auto", 16, "auto").lower()
    if hint_pm not in ("auto", "client", "server"):
        hint_pm = "auto"
    proc_mode, _ = device_scope.resolve_effective_proc_mode(
        account_id=acct_id,
        device_id=device_id,
        client_hint=hint_pm,
    )
    is_tv = bool(device_id.startswith("tv-") or client == "tv")
    allow_hevc = bool(is_tv or _parse_bool(payload.get("hevc")))
    if proc_mode == "server" and client not in ("tizen",) and not device_id.startswith("tv-"):
        allow_hevc = False
    chosen, sources, is_vod, proxy_native_vod, swap_reason = _classify_sources(
        url, name, start_sec, is_vod_hint=payload_is_vod, is_tv=is_tv, allow_hevc=allow_hevc
    )
    if payload_is_vod:
        is_vod = True
    if not is_vod:
        start_sec = 0.0
    offload_ok, offload_reason = _offload_enabled_for_request(request, proc_mode=proc_mode)
    page_https_raw = payload.get("page_https")
    if isinstance(page_https_raw, bool):
        https_page = page_https_raw
    elif page_https_raw is not None:
        https_page = _parse_bool(page_https_raw)
    else:
        https_page = _is_https(request)
    if offload_ok and https_page and is_vod and sources:
        has_https_src = any(str(s.get("url") or "").lower().startswith("https://") for s in sources)
        if not has_https_src:
            for src in sources:
                if src.get("mode") == "native" and str(src.get("url") or "").lower().startswith("http://"):
                    upgraded = _resolve_https_direct_vod_url(src["url"])
                    if upgraded:
                        sources = [{"url": upgraded, "mode": "native"}]
                        break
    has_http_source = any(str(s.get("url") or "").lower().startswith("http://") for s in (sources or []))
    if offload_ok and https_page and has_http_source and is_vod:
        if play_https_upgraded:
            # Browser already auto-upgrades http://.../play -> https://.../play, which falls
            # right back to proxy while losing SPA navigation; stay inside MeuTV instead.
            offload_ok = False
            offload_reason = "play_https_upgraded"
        elif in_iframe:
            # Keep /tv iframe users inside the SPA (no navigation loss to /play);
            # compatible MP4 uses Python Range passthrough with zero FFmpeg.
            offload_ok = False
            offload_reason = "iframe_vod_proxy"
    if (not offload_ok) or (not chosen) or (not sources):
        reason = offload_reason or ("upstream_unavailable" if not chosen else "unsupported")
        return jsonify({
            "ok": True,
            "offload": False,
            "mode": "proxy",
            "reason": reason,
            "proc_mode": proc_mode,
            "sources": [],
            "proxy_url": _build_proxy_url(
                url,
                name=name,
                group=group,
                logo=logo,
                device_id=device_id,
                is_vod=is_vod,
                proxy_native_vod=proxy_native_vod,
                allow_hevc=allow_hevc,
                start_sec=start_sec,
            ),
            "is_vod": is_vod,
            "is_live": not is_vod,
            "proxy_native_vod": proxy_native_vod,
            "start_sec": start_sec,
            "mixed_content": False,
            "play_url": "",
            "device_id": device_id,
            "swapped": swap_reason,
        }), 200

    lease, err = iptv_offload.create_lease(
        url=url,
        upstream_url=chosen,
        sources=sources,
        mode=sources[0]["mode"],
        device_id=device_id,
        account_id=acct_id,
        account_name=acct_name,
        title=title,
        name=name,
        group=group,
        logo=logo,
        badge=badge or ("AO VIVO" if not is_vod else "VOD"),
        kind=kind or ("vod" if is_vod else "iptv"),
        quality=quality,
        cid=cid,
        client=client,
        is_vod=is_vod,
        is_live=not is_vod,
        is_series=is_series,
        start_sec=start_sec,
        proxy_native_vod=proxy_native_vod,
        allow_hevc=allow_hevc,
    )
    if not lease:
        reason = "line_budget" if err == "line_budget" else (err or "lease_error")
        return jsonify({
            "ok": True,
            "offload": False,
            "mode": "proxy",
            "reason": reason,
            "sources": [],
            "proxy_url": _build_proxy_url(
                url,
                name=name,
                group=group,
                logo=logo,
                device_id=device_id,
                is_vod=is_vod,
                proxy_native_vod=proxy_native_vod,
                allow_hevc=allow_hevc,
                start_sec=start_sec,
            ),
            "is_vod": is_vod,
            "is_live": not is_vod,
            "proxy_native_vod": proxy_native_vod,
            "start_sec": start_sec,
            "mixed_content": False,
            "play_url": "",
            "device_id": device_id,
            "swapped": swap_reason,
        }), 200

    token = str(lease.get("lease_token") or "")
    page_https_raw = payload.get("page_https")
    if isinstance(page_https_raw, bool):
        https_page = page_https_raw
    elif page_https_raw is not None:
        https_page = _parse_bool(page_https_raw)
    else:
        https_page = _is_https(request)
    client_sources = _make_browser_sources(sources, token, https_page=https_page)
    has_http_source = any(str(s.get("url") or "").lower().startswith("http://") for s in client_sources)
    needs_play_page = bool(https_page and has_http_source)
    play_url = ""
    if needs_play_page:
        host = _public_host(request)
        if host:
            play_url = f"http://{host}/play#{token}"

    data = _lease_payload(lease)
    data.update({
        "sources": client_sources,
        "mode": (client_sources[0]["mode"] if client_sources else data.get("mode") or "proxy"),
        "offload": True,
        "reason": "",
        "mixed_content": needs_play_page,
        "play_url": play_url,
        "device_id": device_id,
        "swapped": swap_reason,
    })
    return jsonify(data), 200


def _lease_account_active(rec: Dict[str, Any]) -> bool:
    acct_id = str(rec.get("account_id") or "").strip()
    if not acct_id:
        return True
    try:
        tok = access.get_token(acct_id)
    except Exception:
        tok = None
    if not tok:
        return False
    if str(tok.get("status") or "active") != "active":
        return False
    return not tok.get("revoked_at")


@play_bp.route("/api/iptv/lease/open", methods=["POST"])
def open_iptv_lease():
    payload = request.get_json(silent=True) or {}
    token = str(payload.get("lease_token") or request.args.get("lt") or "").strip()
    rec = iptv_offload.open_lease(token)
    if not rec:
        return jsonify({"ok": False, "error": "lease_expired"}), 404
    if not _lease_account_active(rec):
        iptv_offload.release_lease(token)
        return jsonify({"ok": False, "error": "access_revoked"}), 403
    return jsonify(_lease_payload(rec)), 200


def _record_lease_heartbeat(rec: Dict[str, Any], payload: Dict[str, Any]) -> None:
    dev_id = str(rec.get("device_id") or "").strip()
    if not dev_id or not device_scope.is_valid_device_id(dev_id):
        return
    acct_id = str(rec.get("account_id") or "").strip()
    acct_name = str(rec.get("account_name") or "").strip()
    client = str(rec.get("client") or ("tv" if dev_id.startswith("tv-") else "web"))
    p_in = payload.get("playing") if isinstance(payload.get("playing"), dict) else payload
    paused = bool(p_in.get("paused"))
    offload = bool(p_in.get("offload", True))
    pos_sec = int(_parse_float(p_in.get("pos_sec"), 0.0, 0.0, 86400.0))
    dur_sec = int(_parse_float(p_in.get("dur_sec"), 0.0, 0.0, 86400.0))
    try:
        volume = int(max(0, min(100, int(p_in.get("volume") if p_in.get("volume") is not None else 100))))
    except (TypeError, ValueError):
        volume = 100
    muted = bool(p_in.get("muted"))
    try:
        if dev_id != device_scope.DEFAULT_DEVICE_ID:
            device_scope.touch_device(
                dev_id,
                client=client,
                account_id=acct_id,
                account_name=acct_name,
            )
        if acct_id:
            access.touch_token(acct_id, dev_id)
    except Exception:
        pass
    hb_payload = {
        "device_id": dev_id,
        "client": client,
        "view": "player",
        "screen": "player",
        "is_playing": True,
        "playing": {
            "title": rec.get("title") or rec.get("name") or "IPTV",
            "subtitle": rec.get("group") or "",
            "group": rec.get("group") or "",
            "badge": rec.get("badge") or ("VOD" if rec.get("is_vod") else "AO VIVO"),
            "kind": rec.get("kind") or ("vod" if rec.get("is_vod") else "iptv"),
            "url": rec.get("url") or "",
            "cid": rec.get("cid") or "",
            "logo": rec.get("logo") or "",
            "quality": rec.get("quality") or "",
            "paused": paused,
            "is_live": bool(rec.get("is_live")),
            "is_series": bool(rec.get("is_series")),
            "is_favorite": False,
            "pos_sec": pos_sec,
            "dur_sec": dur_sec,
            "volume": volume,
            "muted": muted,
            "cast_mode": False,
            "offload": offload,
        },
    }
    try:
        remote_control.update_heartbeat(
            dev_id,
            hb_payload,
            account_name=acct_name,
            account_id=acct_id,
        )
    except Exception:
        pass


@play_bp.route("/api/iptv/lease/heartbeat", methods=["POST"])
def heartbeat_iptv_lease():
    payload = request.get_json(silent=True) or {}
    token = str(payload.get("lease_token") or request.args.get("lt") or "").strip()
    rec = iptv_offload.heartbeat_lease(token, payload)
    if not rec:
        return jsonify({"ok": False, "error": "lease_expired"}), 404
    if not _lease_account_active(rec):
        iptv_offload.release_lease(token)
        return jsonify({"ok": False, "error": "access_revoked"}), 403
    _record_lease_heartbeat(rec, payload)
    return jsonify({
        "ok": True,
        "lease_id": rec.get("id") or "",
        "ttl_sec": rec.get("ttl_sec") or iptv_offload.lease_ttl_sec(),
        "expires_in": max(0.0, float(rec.get("expires_at") or 0.0) - time.time()),
    }), 200


@play_bp.route("/api/iptv/lease/release", methods=["POST"])
def release_iptv_lease():
    payload = request.get_json(silent=True) or {}
    token = str(payload.get("lease_token") or request.args.get("lt") or "").strip()
    if not token:
        data = request.get_data(as_text=True) or ""
        if data:
            try:
                import json as _json

                parsed = _json.loads(data)
                if isinstance(parsed, dict):
                    token = str(parsed.get("lease_token") or "").strip()
            except Exception:
                pass
    released = iptv_offload.release_lease(token)
    return jsonify({"ok": True, "released": bool(released)}), 200


PLAY_PAGE_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="referrer" content="no-referrer">
<title>MeuTV</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: #000; color: #e2e8f0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; }
  #pVideo { position: fixed; inset: 0; width: 100%; height: 100%; background: #000; object-fit: contain; cursor: pointer; }
  #pTop { position: fixed; left: 0; right: 0; top: 0; padding: 14px 18px; display: flex; align-items: center; gap: 12px; background: linear-gradient(180deg, rgba(0,0,0,.78), rgba(0,0,0,0)); pointer-events: none; opacity: 1; transition: opacity .25s; z-index: 4; }
  #pTop.hidden { opacity: 0; pointer-events: none; }
  #pBackBtn { pointer-events: auto; border: 1px solid rgba(226,232,240,.28); background: rgba(15,23,42,.75); color: #f8fafc; border-radius: 999px; padding: 6px 13px; font-size: 13px; font-weight: 600; cursor: pointer; flex-shrink: 0; }
  #pBackBtn:hover { background: #2563eb; border-color: #60a5fa; }
  #pHeadText { min-width: 0; flex: 1; }
  #pTitle { font-size: 18px; font-weight: 700; text-shadow: 0 2px 8px rgba(0,0,0,.8); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  #pSub { margin-top: 3px; font-size: 12px; color: #cbd5e1; text-shadow: 0 1px 4px rgba(0,0,0,.8); }
  #pMsg { position: fixed; left: 50%; top: 50%; transform: translate(-50%, -50%); max-width: 86%; padding: 16px 20px; border-radius: 12px; background: rgba(8,12,20,.88); border: 1px solid rgba(96,165,250,.35); font-size: 15px; line-height: 1.45; text-align: center; z-index: 5; display: none; white-space: pre-line; }
  #pMsg.show { display: block; }
  #pMsg button { margin-top: 12px; padding: 9px 16px; border: 0; border-radius: 9px; background: #2563eb; color: #fff; font-size: 14px; font-weight: 700; cursor: pointer; }
  #pMsg button:hover { background: #1d4ed8; }
  #pBadge { position: fixed; right: 14px; bottom: 12px; font-size: 11px; color: rgba(226,232,240,.55); z-index: 4; pointer-events: none; }
</style>
</head>
<body>
  <video id="pVideo" playsinline webkit-playsinline preload="auto" controls autoplay></video>
  <div id="pTop"><button id="pBackBtn" type="button">← MeuTV</button><div id="pHeadText"><div id="pTitle">MeuTV</div><div id="pSub">Conectando...</div></div></div>
  <div id="pMsg"></div>
  <div id="pBadge">MeuTV</div>
  <script type="text/javascript" src="/play/vendor/hls.min.js"></script>
  <script type="text/javascript" src="/play/vendor/mpegts.min.js"></script>
  <script type="text/javascript" src="/play/player.js"></script>
</body>
</html>
"""


def _serve_app_file(rel_path: str, mimetype: str) -> Response:
    root = _app_dir()
    candidate = (root / rel_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return Response("Forbidden", status=403)
    if not candidate.is_file():
        return Response("Not found", status=404)
    data = candidate.read_bytes()
    resp = Response(data, mimetype=mimetype)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


@play_bp.route("/play", methods=["GET"])
def play_page():
    resp = Response(PLAY_PAGE_HTML, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


@play_bp.route("/play/player.js", methods=["GET"])
def play_player_js():
    return _serve_app_file("player.js", "application/javascript; charset=utf-8")


@play_bp.route("/play/vendor/<path:asset>", methods=["GET"])
def play_vendor_asset(asset: str):
    if asset not in ("hls.min.js", "mpegts.min.js"):
        return Response("Not found", status=404)
    return _serve_app_file("vendor/" + asset, "application/javascript; charset=utf-8")


def _cors_error(msg: str, status: int) -> Response:
    resp = Response(msg, status=status, mimetype="text/plain; charset=utf-8")
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _authorize_relay_request() -> Tuple[Optional[Dict[str, Any]], str, str, Optional[Response]]:
    """Validate lt/u/sig parameters, account state, and SSRF target safety."""
    lt = str(request.args.get("lt") or "").strip()
    u = str(request.args.get("u") or "").strip()
    sig = str(request.args.get("sig") or "").strip()
    rec, target = iptv_offload.verify_relay_url(lt, u, sig)
    if not rec or not target:
        return None, "", "", _cors_error("lease_expired", 404)
    if not _lease_account_active(rec):
        iptv_offload.release_lease(lt)
        return None, "", "", _cors_error("access_revoked", 403)
    safe_u = is_safe_remote_url(target, schemes=("http", "https"))
    if not safe_u:
        return None, "", "", _cors_error("unsafe_url", 403)
    return rec, lt, safe_u, None


def _open_relay_upstream(safe_u: str, hdrs: Dict[str, str], timeout: float = 10.0):
    """Open upstream relay URL with one fast retry on transient 429/5xx/network hiccups."""
    last_he = None
    last_exc = None
    for attempt in range(2):
        if attempt > 0:
            time.sleep(0.35)
        req = urllib.request.Request(safe_u, headers=hdrs)
        try:
            return safe_urlopen(req, timeout=timeout, context=_RELAY_SSL_CTX)
        except urllib.error.HTTPError as he:
            code = int(getattr(he, "code", 502) or 502)
            last_he = he
            if code in (429, 500, 502, 503, 504) and attempt == 0:
                try:
                    he.close()
                except Exception:
                    pass
                continue
            raise
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                continue
            raise
    if last_he is not None:
        raise last_he
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("upstream_error")


def _stream_relay_response(
    safe_u: str,
    default_mime: str,
    *,
    forward_range: bool = False,
    buffered_stream: bool = False,
) -> Response:
    """Stream raw upstream bytes over HTTPS with CORS headers and zero FFmpeg."""
    hdrs = {"User-Agent": _HLS_UA}
    if forward_range:
        rng = (request.headers.get("Range") or "").strip()
        if rng:
            hdrs["Range"] = rng
    try:
        upstream = _open_relay_upstream(safe_u, hdrs, timeout=10.0)
    except urllib.error.HTTPError as he:
        code = int(getattr(he, "code", 502) or 502)
        try:
            he.close()
        except Exception:
            pass
        return _cors_error(f"upstream_{code}", code if code in (403, 404, 410, 416) else 502)
    except Exception:
        return _cors_error("upstream_error", 502)

    status_code = int(getattr(upstream, "status", 200) or 200)
    up_ct = (upstream.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    if up_ct and up_ct not in ("text/plain", "text/html", "application/octet-stream"):
        mimetype = up_ct
    else:
        mimetype = default_mime

    closed_flag = [False]
    read_q: Optional["queue.Queue[Optional[bytes]]"] = queue.Queue(maxsize=48) if buffered_stream else None

    def _close_upstream():
        if closed_flag[0]:
            return
        closed_flag[0] = True
        try:
            upstream.close()
        except Exception:
            pass
        if read_q is not None:
            while not read_q.empty():
                try:
                    read_q.get_nowait()
                except Exception:
                    break
            try:
                read_q.put_nowait(None)
            except Exception:
                pass

    if read_q is not None:
        def _reader_worker():
            try:
                while not closed_flag[0]:
                    chunk = upstream.read(32768)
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

        threading.Thread(target=_reader_worker, daemon=True).start()

    def _gen():
        try:
            if read_q is not None:
                while not closed_flag[0]:
                    chunk = read_q.get()
                    if chunk is None:
                        break
                    yield chunk
            else:
                while not closed_flag[0]:
                    chunk = upstream.read(32768)
                    if not chunk:
                        break
                    yield chunk
        except GeneratorExit:
            pass
        finally:
            _close_upstream()

    resp = Response(_gen(), status=status_code, mimetype=mimetype)
    resp.call_on_close(_close_upstream)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Accel-Buffering"] = "no"
    for hdr_name in ("Content-Length", "Content-Range", "Accept-Ranges"):
        val = upstream.headers.get(hdr_name)
        if val:
            resp.headers[hdr_name] = val
    return resp


@play_bp.route("/api/iptv/hls", methods=["GET"])
def relay_hls_playlist():
    """Fetch an upstream M3U8 playlist and rewrite entries to signed HTTPS relays."""
    _, lt, safe_u, err_resp = _authorize_relay_request()
    if err_resp is not None:
        return err_resp
    try:
        with _open_relay_upstream(safe_u, {"User-Agent": _HLS_UA}, timeout=9.0) as upstream:
            final_u = str(upstream.geturl() or safe_u).strip()
            if not is_safe_remote_url(final_u, schemes=("http", "https")):
                return _cors_error("unsafe_redirect", 403)
            raw_bytes = upstream.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as he:
        code = int(getattr(he, "code", 502) or 502)
        try:
            he.close()
        except Exception:
            pass
        return _cors_error(f"upstream_{code}", code if code in (403, 404, 410) else 502)
    except Exception:
        return _cors_error("upstream_error", 502)

    txt = raw_bytes.decode("utf-8", errors="ignore")
    if "#EXTM3U" not in txt[:512]:
        return _cors_error("invalid_m3u8", 502)
    rewritten = _rewrite_m3u8_manifest(txt, final_u, lt)
    resp = Response(rewritten.encode("utf-8"), status=200, mimetype="application/vnd.apple.mpegurl")
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@play_bp.route("/api/iptv/hls_seg", methods=["GET"])
def relay_hls_segment():
    """Zero-FFmpeg HLS segment/key passthrough over HTTPS with CORS headers."""
    _, _, safe_u, err_resp = _authorize_relay_request()
    if err_resp is not None:
        return err_resp
    return _stream_relay_response(safe_u, "video/mp2t", forward_range=True)


@play_bp.route("/api/iptv/ts_relay", methods=["GET"])
def relay_mpegts_stream():
    """Zero-FFmpeg raw MPEG-TS byte passthrough for mpegts.js inside HTTPS SPA."""
    _, _, safe_u, err_resp = _authorize_relay_request()
    if err_resp is not None:
        return err_resp
    return _stream_relay_response(safe_u, "video/mp2t", forward_range=False, buffered_stream=True)
