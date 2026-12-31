"""Mobile Remote Control UI (/remote) and per-device remote API (/api/remote/*)."""
from __future__ import annotations

import concurrent.futures
import mimetypes
import os
import re
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Set, Tuple

from flask import Blueprint, Response, g, has_request_context, jsonify, request, send_file

from core import catalog_db, device_scope, iptv_profile, remote_control
from core.cast_manager import get_cast_manager
from core.channel_health import health_registry
from core.sanitize import is_safe_remote_url

mobile_remote_bp = Blueprint("mobile_remote", __name__)
_QUICK_FAVS_LOCK = threading.Lock()
_QUICK_FAVS_CACHE: Dict[Any, Tuple[float, List[Dict[str, Any]]]] = {}
_QUICK_FAVS_TTL = 20.0


def _caller_account_scope() -> Tuple[str, Set[str]]:
    """Return authenticated account ID and known device IDs for target filtering."""
    try:
        if has_request_context():
            tok = getattr(g, "access_token", None)
            if isinstance(tok, dict):
                acct_id = str(tok.get("id") or "").strip()
                seen = {str(x).strip() for x in (tok.get("devices_seen") or []) if str(x).strip()}
                return acct_id, seen
    except Exception:
        pass
    return "", set()


def _resolve_command_target(requested: str = "", include_all: bool = False) -> Tuple[str, Optional[str]]:
    """Pick target device inside the caller's code/account; reject foreign bound devices."""
    acct_id, allowed_ids = _caller_account_scope()
    req = str(requested or "").strip()
    norm_req = device_scope.normalize_device_id(req, "") if req else ""
    targets, active_id = remote_control.resolve_targets(
        norm_req,
        account_id=acct_id,
        allowed_device_ids=allowed_ids,
        include_all=include_all,
    )
    if norm_req and acct_id and not include_all and not any(t["id"] == norm_req for t in targets):
        all_targets, _ = remote_control.resolve_targets(norm_req, include_all=True)
        if any(t["id"] == norm_req for t in all_targets):
            return "", "Dispositivo pertence a outro código de acesso"
    if active_id:
        return active_id, None
    if norm_req:
        return norm_req, None
    return device_scope.DEFAULT_DEVICE_ID, None


def _default_target(requested: str = "") -> str:
    target_id, _ = _resolve_command_target(requested)
    return target_id or device_scope.DEFAULT_DEVICE_ID


def _profile_for_target(target_id: str) -> str:
    """Return the profile credited for watch history on a target device/account."""
    tid = str(target_id or "").strip() or device_scope.DEFAULT_DEVICE_ID
    dev = device_scope.get_device(tid)
    acct = str((dev or {}).get("account_id") or "").strip()
    if acct:
        return f"acct_{acct}"
    return tid


def _enrich_now_playing(target: Dict[str, Any]) -> Dict[str, Any]:
    """Merge device heartbeat with active per-device CastManager metadata when cast is running."""
    target_id = str(target.get("id") or "").strip() or device_scope.DEFAULT_DEVICE_ID
    np_data = dict(target.get("playing") or {})
    cast_st = get_cast_manager(target_id).get_status()
    cast_active = cast_st.get("status") in ("extracting", "ready", "playing", "paused")
    if cast_active and (np_data.get("cast_mode") or not np_data.get("title") or cast_st.get("title")):
        np_data.update({
            "title": cast_st.get("title") or np_data.get("title") or "Cast",
            "subtitle": cast_st.get("artist") or np_data.get("subtitle") or "",
            "badge": "MÚSICA" if cast_st.get("media_type") == "music" else "YOUTUBE",
            "kind": "music" if cast_st.get("media_type") == "music" else "youtube",
            "logo": cast_st.get("thumbnail") or np_data.get("logo") or "",
            "paused": cast_st.get("playback_state") == "paused",
            "dur_sec": int(cast_st.get("duration") or np_data.get("dur_sec") or 0),
            "lyrics": cast_st.get("lyrics") or "",
            "cast_status": cast_st.get("status") or "",
            "has_next": bool(cast_st.get("has_next")),
            "has_prev": bool(cast_st.get("has_prev")),
            "queue_count": int(cast_st.get("queue_count") or 0),
            "queue_index": int(cast_st.get("queue_index") if cast_st.get("queue_index") is not None else -1),
            "cast_mode": True,
        })
    return np_data


def _quick_favorites_for_target(target_id: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Return playable quick-switch channels/VODs from account favorites."""
    scope_id = target_id or device_scope.DEFAULT_DEVICE_ID
    try:
        from core import access
        from flask import g, has_request_context
        if has_request_context() and isinstance(getattr(g, "access_token", None), dict):
            scope_id = f"acct_{g.access_token['id']}"
    except Exception:
        pass
    favs = iptv_profile.get_favorites_summary(limit=limit, device_id=scope_id)
    if not favs or not catalog_db.catalog_ready():
        return []
    dead_hosts = set(catalog_db.get_dead_hosts())
    now_ts = time.time()
    cache_key = (
        os.environ.get("CACHE_DIR", ""),
        scope_id,
        limit,
        tuple((f.get("cid") or "", f.get("resume_title") or "") for f in favs),
        tuple(sorted(dead_hosts)),
    )
    with _QUICK_FAVS_LOCK:
        hit = _QUICK_FAVS_CACHE.get(cache_key)
        if hit and (now_ts - hit[0]) < _QUICK_FAVS_TTL:
            return [dict(item) for item in hit[1]]
    cids = [f["cid"] for f in favs if f.get("cid")]
    by_cid = {c["id"]: c for c in catalog_db.get_channels_by_cids(cids)}
    need_names = []
    for f in favs:
        ch = by_cid.get(f.get("cid") or "")
        h = (urllib.parse.urlsplit((ch or {}).get("url") or f.get("url") or "").hostname or "").lower()
        rt = (f.get("resume_title") or "").strip()
        if rt or not ch or (h and h in dead_hosts):
            need_names.append(rt or (ch or {}).get("name") or f.get("name") or "")
    mirrors = catalog_db.find_mirrors_by_names(need_names) if need_names else {}
    out: List[Dict[str, Any]] = []
    seen = set()
    for f in favs:
        rt = (f.get("resume_title") or "").strip()
        ch = by_cid.get(f.get("cid") or "")
        h = (urllib.parse.urlsplit((ch or {}).get("url") or f.get("url") or "").hostname or "").lower()
        if h and h in dead_hosts:
            ch = None
            if by_cid.get(f.get("cid") or ""):
                for fb in (by_cid[f["cid"]].get("fallbacks") or []):
                    fh = (urllib.parse.urlsplit(fb.get("url") or "").hostname or "").lower()
                    if fh and fh not in dead_hosts:
                        ch = fb
                        break
        if rt or not ch:
            mir = mirrors.get(catalog_db.norm_text(rt or f.get("name") or ""))
            if mir:
                ch = mir
        if not ch or not ch.get("url"):
            continue
        cid = str(ch.get("id") or "")
        if cid in seen:
            continue
        seen.add(cid)
        kind = ch.get("kind") or "live"
        out.append({
            "source": "iptv",
            "id": cid,
            "name": ch.get("name") or f.get("name") or "Canal",
            "group": ch.get("group") or f.get("group") or "IPTV",
            "kind": kind,
            "quality": ch.get("quality") or "Auto",
            "logo": ch.get("logo") or (f"/api/iptv/thumb/{cid}" if cid else ""),
            "url": ch.get("url") or "",
            "streamPath": ch.get("streamPath") or "",
            "fallbacks": ch.get("fallbacks") or [],
            "badge": "FILME/SÉRIE" if kind == "vod" else "AO VIVO",
        })
    with _QUICK_FAVS_LOCK:
        if len(_QUICK_FAVS_CACHE) > 32:
            _QUICK_FAVS_CACHE.clear()
        _QUICK_FAVS_CACHE[cache_key] = (time.time(), [dict(item) for item in out])
    return out


@mobile_remote_bp.route("/api/remote/state", methods=["GET"])
def api_remote_state():
    """Return active TV/web targets, current playback info, quick favorites, and queue."""
    req_target = (request.args.get("target") or "").strip()
    include_all = str(request.args.get("scope") or "").strip().lower() == "all"
    acct_id, allowed_ids = _caller_account_scope()
    targets, active_id = remote_control.resolve_targets(
        req_target,
        account_id=acct_id,
        allowed_device_ids=allowed_ids,
        include_all=include_all,
    )
    active_obj = next((t for t in targets if t["id"] == active_id), None)
    effective_id = active_id or device_scope.DEFAULT_DEVICE_ID
    now_playing = _enrich_now_playing(active_obj or {"id": effective_id})
    if not active_obj and now_playing.get("title"):
        active_obj = {
            "id": effective_id,
            "name": "TV Conectada",
            "client": "tv",
            "online": True,
            "is_playing": True,
            "playing": now_playing,
        }
    tok = getattr(g, "access_token", None) if has_request_context() else None
    acct_name = str(tok.get("name") or "") if isinstance(tok, dict) else ""
    return jsonify({
        "ok": True,
        "scope": "all" if (include_all or not acct_id) else "account",
        "account_name": acct_name,
        "active_target": active_id,
        "target": active_obj,
        "targets": targets,
        "now_playing": now_playing,
        "queue": get_cast_manager(effective_id).get_queue_info(),
        "quick_favorites": _quick_favorites_for_target(active_id, limit=8),
        "host_health": catalog_db.get_host_health_summary() if catalog_db.catalog_ready() else {"ok": 0, "bad": 0},
        "health_summary": health_registry.get_summary(),
    }), 200


@mobile_remote_bp.route("/api/remote/command", methods=["POST"])
def api_remote_command():
    """Dispatch transport, D-pad, media playback, or favorite commands to a target TV/player."""
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    cmd = str(payload.get("cmd") or "").strip().lower()
    if not cmd:
        return jsonify({"ok": False, "error": "Informe 'cmd'"}), 400

    include_all = str(payload.get("scope") or request.args.get("scope") or "").strip().lower() == "all"
    target_id, target_err = _resolve_command_target(str(payload.get("target") or ""), include_all=include_all)
    if target_err:
        return jsonify({"ok": False, "error": target_err}), 403
    snap = remote_control.get_device_state(target_id) or {}
    mgr = get_cast_manager(target_id)
    in_cast = bool((snap.get("playing") or {}).get("cast_mode")) or mgr.status in ("extracting", "ready", "playing", "paused")

    if cmd == "key":
        key_name = str(payload.get("key") or "").strip().lower()
        allowed_keys = {
            "up", "down", "left", "right", "ok", "back", "home",
            "vol_up", "vol_down", "mute", "ch_up", "ch_down",
            "red", "green", "yellow", "blue",
        }
        if key_name not in allowed_keys:
            return jsonify({"ok": False, "error": "Tecla invalida"}), 400
        queued = remote_control.enqueue_command(target_id, {"cmd": "key", "key": key_name})
        return jsonify({"ok": True, "target": target_id, "queued": queued}), 200

    if cmd in ("playpause", "play", "pause", "stop", "next", "previous", "seek", "volume", "mute", "favorite", "reload"):
        if in_cast and cmd in ("playpause", "play", "pause", "next", "previous", "stop"):
            if cmd == "playpause":
                mgr.toggle_play_pause()
            elif cmd == "play":
                mgr.play()
            elif cmd == "pause":
                mgr.pause()
            elif cmd == "next":
                mgr.next_track()
            elif cmd == "previous":
                mgr.previous_track()
            elif cmd == "stop":
                mgr.stop_cast()
        cmd_body: Dict[str, Any] = {"cmd": cmd}
        if cmd == "volume":
            if payload.get("delta") is not None:
                cmd_body["delta"] = int(payload.get("delta") or 0)
        elif cmd == "seek":
            if payload.get("pos_sec") is not None:
                cmd_body["pos_sec"] = max(0, int(float(payload.get("pos_sec") or 0)))
            if payload.get("delta_sec") is not None:
                cmd_body["delta_sec"] = int(float(payload.get("delta_sec") or 0))
        queued = remote_control.enqueue_command(target_id, cmd_body)
        return jsonify({"ok": True, "target": target_id, "queued": queued}), 200

    if cmd == "play_iptv":
        cid = str(payload.get("id") or "").strip()
        raw_url = str(payload.get("url") or "").strip()
        name = str(payload.get("name") or payload.get("title") or "").strip()
        ch: Dict[str, Any] = {}
        if cid and catalog_db.catalog_ready():
            found = catalog_db.get_channels_by_cids([cid])
            if found:
                ch = found[0]
        if not ch and raw_url and catalog_db.catalog_ready():
            found_u = catalog_db.get_channels_by_urls([raw_url])
            if found_u:
                ch = found_u[0]
        dead_hosts = set(catalog_db.get_dead_hosts()) if catalog_db.catalog_ready() else set()
        if ch:
            ch_host = (urllib.parse.urlsplit(ch.get("url") or "").hostname or "").lower()
            if ch_host in dead_hosts:
                alt = None
                for fb in (ch.get("fallbacks") or []):
                    fh = (urllib.parse.urlsplit(fb.get("url") or "").hostname or "").lower()
                    if fh and fh not in dead_hosts:
                        alt = fb
                        break
                if alt:
                    ch = {**ch, **alt}
                elif name:
                    mir = catalog_db.find_mirrors_by_names([name]).get(catalog_db.norm_text(name))
                    if mir:
                        ch = mir
        if not ch:
            safe_u = is_safe_remote_url(raw_url, schemes=("http", "https", "rtsp")) if raw_url else ""
            if not safe_u:
                return jsonify({"ok": False, "error": "Canal ou URL invalida"}), 400
            b64 = urllib.parse.quote(
                __import__("base64").b64encode(safe_u.encode("utf-8")).decode("ascii"),
                safe="",
            )
            ch = {
                "id": cid or catalog_db.channel_id_for_url(safe_u),
                "name": name or "Stream",
                "group": str(payload.get("group") or "IPTV"),
                "kind": str(payload.get("kind") or "live"),
                "quality": str(payload.get("quality") or "Auto"),
                "logo": str(payload.get("logo") or ""),
                "url": safe_u,
                "streamPath": (
                    f"/stream.ts?b64={b64}&name={urllib.parse.quote(name or 'Stream', safe='')}"
                    f"&group={urllib.parse.quote(str(payload.get('group') or 'IPTV'), safe='')}"
                ),
                "fallbacks": [],
            }
        # Ensure channel also pauses any active YouTube cast on this target before starting IPTV.
        if mgr.status in ("extracting", "ready", "playing", "paused"):
            mgr.stop_cast()
        queued = remote_control.enqueue_command(target_id, {"cmd": "play_iptv", "channel": ch})
        return jsonify({"ok": True, "target": target_id, "queued": queued, "channel": ch.get("name")}), 200

    if cmd in ("play_youtube", "play_music", "queue_add"):
        url = str(payload.get("url") or "").strip()
        vid = str(payload.get("videoId") or "").strip()
        if not url and vid:
            url = f"https://www.youtube.com/watch?v={vid}"
        if not url:
            return jsonify({"ok": False, "error": "Informe url ou videoId"}), 400
        media_type = "music" if cmd == "play_music" or payload.get("media_type") == "music" else "video"
        play_now = (cmd != "queue_add") and bool(payload.get("play_now", True))
        # Ensure target TV exits IPTV mode cleanly when mobile casts YouTube/Music
        if play_now and snap.get("is_playing") and not (snap.get("playing") or {}).get("cast_mode"):
            remote_control.enqueue_command(target_id, {"cmd": "stop"})
        item = mgr.add_to_queue(
            url,
            play_now=play_now,
            title=str(payload.get("title") or "")[:140] or None,
            media_type=media_type,
            replace_queue=False,
            device_id=target_id,
            profile_id=_profile_for_target(target_id),
        )
        return jsonify({
            "ok": True,
            "target": target_id,
            "item": item.to_dict(),
            "queue_count": len(mgr.queue),
        }), 200

    return jsonify({"ok": False, "error": f"Comando desconhecido: {cmd}"}), 400


@mobile_remote_bp.route("/api/remote/search", methods=["GET"])
def api_remote_search():
    """Unified fast search across IPTV (channels/movies/series), YouTube, and YouTube Music."""
    q = (request.args.get("q") or "").strip()
    mode = (request.args.get("mode") or "all").strip().lower()
    req_type = (request.args.get("type") or "").strip().lower()
    if not req_type and mode in ("live", "movie", "series", "radio"):
        req_type = mode
    audio = (request.args.get("audio") or "").strip().lower()
    qual = (request.args.get("qual") or "").strip().lower()
    codec = "no_hevc" if request.args.get("no_hevc") == "1" else (request.args.get("codec") or "").strip().lower()
    genre = (request.args.get("genre") or "").strip()
    year = (request.args.get("year") or "").strip()
    has_epg = request.args.get("epg") == "1"
    if not q:
        return jsonify({"ok": True, "items": []}), 200

    iptv_items: List[Dict[str, Any]] = []
    yt_items: List[Dict[str, Any]] = []
    music_items: List[Dict[str, Any]] = []

    def _search_iptv(kind_filter: str = "") -> List[Dict[str, Any]]:
        if not catalog_db.catalog_ready():
            return []
        res = catalog_db.list_channels(
            query=q,
            category="RÁDIOS FM" if kind_filter == "radio" else "",
            quality=qual,
            media_type="radio" if kind_filter == "radio" else req_type,
            audio=audio,
            codec=codec,
            genre=genre,
            year=year,
            has_epg=has_epg,
            hide_bad=True,
            limit=12,
            fast_order=True,
            skip_total=True,
        )
        out = []
        for ch in (res.get("channels") or [])[:10]:
            k = ch.get("kind") or "live"
            mt = ch.get("mediaType") or k
            if kind_filter == "radio" and k != "radio":
                continue
            if mt == "movie":
                lbl = "FILME"
            elif mt == "series":
                lbl = "SÉRIE"
            elif mt == "radio" or k == "radio":
                lbl = "RÁDIO"
            else:
                lbl = "AO VIVO"
            parts = [ch.get("group") or "IPTV", lbl]
            if ch.get("quality") and ch.get("quality") != "Auto":
                parts.append(str(ch.get("quality")))
            if ch.get("audio") == "leg":
                parts.append("LEG")
            elif ch.get("audio") == "dual":
                parts.append("DUAL")
            elif ch.get("audio") == "dub":
                parts.append("DUB")
            if ch.get("year"):
                parts.append(str(ch.get("year")))
            if ch.get("duration"):
                parts.append(str(ch.get("duration")))
            if ch.get("rating"):
                parts.append(f"★ {ch.get('rating')}")
            raw_nm = str(ch.get("name") or "Canal")
            clean_nm = re.sub(r"^[+\-•]+\s+", "", raw_nm).strip() or raw_nm
            ep_m = re.search(r"\b([ST]\d{1,2}\s*E\d{1,4}|\d{1,2}\s*x\s*\d{1,4}|(?:ep\.?|epis[oó]dio)\s*\d+)\b", clean_nm, re.I)
            disp_title = clean_nm
            if mt == "series" and ep_m:
                show_part = re.sub(r"[\s\-–—:|•(\[]+$", "", clean_nm[:ep_m.start()]).strip()
                ep_part = ep_m.group(0).upper().replace(" ", "")
                sub_part = re.sub(r"^[\s\-–—:|•\])]+", "", clean_nm[ep_m.end():]).strip()
                disp_title = show_part or clean_nm
                badge_lbl = f"SÉRIE • {ep_part}" + (f" • {sub_part}" if sub_part else "")
                meta_lbl = badge_lbl + " • " + " • ".join(p for p in parts[2:] if p)
                meta_lbl = meta_lbl.rstrip(" •")
            else:
                badge_lbl = " • ".join(parts[1:5])
                meta_lbl = " • ".join(parts)
            out.append({
                "source": "iptv",
                "id": ch.get("id") or "",
                "title": raw_nm,
                "display_title": disp_title,
                "meta": meta_lbl,
                "badge": badge_lbl,
                "badge_tone": "purple" if mt in ("movie", "series") else "green",
                "thumbnail": ch.get("logo") or (f"/api/iptv/thumb/{ch.get('id')}" if ch.get("id") else ""),
                "url": ch.get("url") or "",
                "group": ch.get("group") or "IPTV",
                "kind": k,
                "mediaType": mt,
                "quality": ch.get("quality") or "Auto",
                "year": ch.get("year") or 0,
                "rating": ch.get("rating") or 0,
                "duration": ch.get("duration") or "",
                "genre": ch.get("genre") or "",
                "tmdbGenre": ch.get("tmdbGenre") or "",
                "plot": ch.get("plot") or "",
                "trailerId": ch.get("trailerId") or "",
            })
        return out

    def _search_youtube() -> List[Dict[str, Any]]:
        from routes.youtube import _extract_search_from_html
        rows = _extract_search_from_html(q, limit=8)
        out = []
        for v in rows[:8]:
            dur = v.get("duration") or ""
            ch_name = v.get("channel") or "YouTube"
            out.append({
                "source": "youtube",
                "videoId": v.get("videoId") or "",
                "url": v.get("url") or "",
                "title": v.get("title") or "YouTube",
                "meta": f"{ch_name}{(' • ' + dur) if dur else ''}",
                "badge": f"YOUTUBE{(' • ' + dur) if dur else ''}",
                "badge_tone": "blue",
                "thumbnail": v.get("thumbnail") or "",
                "media_type": "video",
            })
        return out

    def _search_music() -> List[Dict[str, Any]]:
        from routes.music import get_ytmusic
        ytm = get_ytmusic()
        raw = ytm.search(q, filter="songs") or []
        out = []
        for item in raw[:10]:
            vid = item.get("videoId")
            if not vid:
                continue
            artists = item.get("artists") or []
            artist = (artists[0].get("name") or "") if artists and isinstance(artists, list) else (item.get("artist") or "")
            thumbs = item.get("thumbnails") or []
            thumb = thumbs[-1].get("url", "") if isinstance(thumbs, list) and thumbs else ""
            out.append({
                "source": "music",
                "videoId": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": item.get("title") or "Música",
                "meta": artist or "YouTube Music",
                "badge": "MÚSICA",
                "badge_tone": "blue",
                "thumbnail": thumb,
                "media_type": "music",
            })
        return out

    if mode == "music":
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            f_m = ex.submit(_search_music)
            f_r = ex.submit(_search_iptv, "radio")
            try:
                music_items = f_m.result(timeout=8)
            except Exception:
                music_items = []
            try:
                iptv_items = f_r.result(timeout=4)
            except Exception:
                iptv_items = []
        return jsonify({"ok": True, "items": music_items + iptv_items}), 200

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        f_ip = ex.submit(_search_iptv) if mode in ("all", "iptv", "live", "movie", "series") else None
        f_yt = ex.submit(_search_youtube) if mode in ("all", "youtube") else None
        if f_ip:
            try:
                iptv_items = f_ip.result(timeout=5)
            except Exception:
                iptv_items = []
        if f_yt:
            try:
                yt_items = f_yt.result(timeout=8)
            except Exception:
                yt_items = []

    # Interleave live IPTV and YouTube cleanly so both appear right at the top
    merged: List[Dict[str, Any]] = []
    max_len = max(len(iptv_items), len(yt_items))
    for i in range(max_len):
        if i < len(iptv_items):
            merged.append(iptv_items[i])
        if i < len(yt_items):
            merged.append(yt_items[i])
    return jsonify({"ok": True, "items": merged[:14]}), 200


@mobile_remote_bp.route("/api/remote/upload-music", methods=["POST"])
def api_remote_upload_music():
    """Receive an audio file from the phone and optionally start playing it on TV."""
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "Selecione um arquivo de áudio."}), 400
    data = f.read()
    try:
        saved = remote_control.save_uploaded_audio(f.filename, data)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    include_all = str(request.form.get("scope") or request.args.get("scope") or "").strip().lower() == "all"
    target_id, target_err = _resolve_command_target(str(request.form.get("target") or ""), include_all=include_all)
    if target_err:
        return jsonify({"ok": False, "error": target_err}), 403
    host_root = request.host_url.rstrip("/")
    media_url = host_root + saved["media_path"]
    ch_payload = {
        "id": "upload_" + saved["filename"],
        "name": saved["title"],
        "group": "Música do Celular",
        "kind": "vod",
        "quality": "Audio",
        "logo": "",
        "url": media_url,
        "streamPath": saved["media_path"],
        "fallbacks": [],
    }
    upload_mgr = get_cast_manager(target_id)
    if upload_mgr.status in ("extracting", "ready", "playing", "paused"):
        upload_mgr.stop_cast()
    remote_control.enqueue_command(target_id, {"cmd": "play_iptv", "channel": ch_payload})
    return jsonify({"ok": True, "target": target_id, "track": saved}), 201


@mobile_remote_bp.route("/remote_media/<path:filename>", methods=["GET"])
def serve_remote_uploaded_media(filename: str):
    """Serve phone-uploaded audio to TV/Web player with HTTP Range support."""
    path = remote_control.resolve_uploaded_audio(filename)
    if not path:
        return Response("Not found", status=404)
    mime, _ = mimetypes.guess_type(str(path))
    return send_file(path, mimetype=mime or "audio/mpeg", conditional=True)


MOBILE_REMOTE_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>MeuTV — Controle pelo Celular</title>
<style>
  @font-face { font-family: 'Plus Jakarta Sans'; src: url('/tv-app/fonts/PlusJakartaSans-Bold.ttf') format('truetype'); font-weight: 700; font-display: swap; }
  @font-face { font-family: 'Inter'; src: url('/tv-app/fonts/Inter-Regular.ttf') format('truetype'); font-weight: 400; font-display: swap; }
  @font-face { font-family: 'Inter'; src: url('/tv-app/fonts/Inter-SemiBold.ttf') format('truetype'); font-weight: 600; font-display: swap; }
  @font-face { font-family: 'JetBrains Mono'; src: url('/tv-app/fonts/JetBrainsMono-Medium.ttf') format('truetype'); font-weight: 500; font-display: swap; }
  :root {
    --primary: #3B82F6;
    --surface: #0B0E14;
    --surface-dim: #07090D;
    --surface-low: #11151E;
    --container: #161B26;
    --container-high: #1E2534;
    --surface-bright: #262D3D;
    --on-surface: #F8FAFC;
    --on-variant: #94A3B8;
    --outline-var: #232B3B;
    --success: #22C55E;
    --error: #EF4444;
    --yellow: #EAB308;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body {
    margin: 0; padding: 0; min-height: 100dvh;
    background: linear-gradient(180deg, var(--surface-low) 0%, var(--surface) 45%, var(--surface-dim) 100%);
    color: var(--on-surface);
    font-family: 'Inter', system-ui, -apple-system, Segoe UI, sans-serif;
    touch-action: manipulation;
  }
  .shell {
    max-width: 480px; min-height: 100dvh; margin: 0 auto;
    padding: 16px 14px 86px; display: flex; flex-direction: column; gap: 12px;
  }
  .header { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .brand h1 {
    margin: 0; font-family: 'Plus Jakarta Sans', 'Inter', sans-serif;
    font-size: 24px; line-height: 30px; letter-spacing: -0.25px; font-weight: 700;
  }
  .status-line {
    display: flex; align-items: center; gap: 6px; margin-top: 3px;
    font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--success);
  }
  .status-line.off { color: var(--on-variant); }
  .dot { width: 8px; height: 8px; border-radius: 999px; background: var(--success); flex-shrink: 0; }
  .status-line.off .dot { background: var(--error); }
  .target-sel {
    background: transparent; border: 0; color: inherit; font: inherit;
    padding: 0; margin: 0; max-width: 240px; cursor: pointer; outline: none;
  }
  .target-sel option { background: #11151E; color: #F8FAFC; }
  .hdr-actions { display: flex; align-items: center; gap: 8px; }
  .icon-btn {
    width: 40px; height: 40px; border-radius: 999px; border: 1px solid var(--outline-var);
    background: var(--container); color: var(--on-surface); display: inline-flex;
    align-items: center; justify-content: center; cursor: pointer; text-decoration: none;
    transition: transform 90ms ease-out, background 120ms;
  }
  .icon-btn:active { transform: scale(0.93); background: var(--surface-bright); }
  .icon-btn.danger { color: var(--error); }
  .card {
    background: var(--container); border: 1px solid var(--outline-var);
    border-radius: 12px; padding: 13px; display: flex; flex-direction: column; gap: 10px;
  }
  .now-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .now-left { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
  .now-thumb {
    width: 62px; height: 46px; border-radius: 6px; object-fit: cover;
    background: var(--surface-dim); border: 1px solid var(--outline-var); flex-shrink: 0;
  }
  .now-thumb.sq { width: 54px; height: 54px; }
  .now-info { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 2px; }
  .mono-badge {
    font-family: 'JetBrains Mono', monospace; font-size: 11px; letter-spacing: 0.3px;
    color: var(--success); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .mono-badge.blue { color: var(--primary); }
  .mono-badge.warn { color: var(--yellow); }
  .mono-badge.muted { color: var(--on-variant); }
  .now-title {
    font-size: 15px; font-weight: 600; color: var(--on-surface);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .now-meta {
    font-size: 12.5px; color: var(--on-variant);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .play-fab {
    width: 44px; height: 44px; border-radius: 999px; border: 0;
    background: var(--on-surface); color: var(--surface); display: inline-flex;
    align-items: center; justify-content: center; cursor: pointer; flex-shrink: 0;
    transition: transform 90ms ease-out;
  }
  .play-fab:active { transform: scale(0.92); }
  .prog-wrap { display: none; flex-direction: column; gap: 5px; }
  .prog-wrap.show { display: flex; }
  .prog-track {
    width: 100%; height: 6px; border-radius: 999px; background: var(--surface-dim);
    overflow: hidden; cursor: pointer; border: 1px solid var(--outline-var);
  }
  .prog-fill { height: 100%; background: var(--primary); width: 0%; transition: width 0.25s; }
  .prog-times {
    display: flex; justify-content: space-between;
    font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--on-variant);
  }
  .mini-transport { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
  .mini-btn {
    border: 1px solid var(--outline-var); background: var(--surface-dim); color: var(--on-surface);
    border-radius: 8px; padding: 7px 6px; font-family: 'JetBrains Mono', monospace; font-size: 11px;
    display: inline-flex; align-items: center; justify-content: center; gap: 4px; cursor: pointer;
  }
  .mini-btn:active { background: var(--container-high); }
  .search-bar { display: flex; align-items: center; gap: 6px; }
  .search-inp {
    flex: 1; min-width: 0; height: 38px; border-radius: 8px;
    border: 1px solid var(--outline-var); background: var(--surface-dim);
    color: var(--on-surface); padding: 0 11px; font-size: 13.5px; outline: none;
  }
  .search-inp:focus { border-color: var(--primary); }
  .mic-btn {
    width: 38px; height: 38px; border-radius: 8px; border: 1px solid var(--outline-var);
    background: var(--container-high); color: var(--primary); display: inline-flex;
    align-items: center; justify-content: center; cursor: pointer; flex-shrink: 0;
  }
  .mic-btn.listening { background: var(--error); color: #fff; border-color: var(--error); }
  .search-go {
    height: 38px; padding: 0 14px; border-radius: 8px; border: 0;
    background: var(--on-surface); color: var(--surface); font-size: 13px; font-weight: 600;
    cursor: pointer; flex-shrink: 0;
  }
  .filter-chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .fchip {
    padding: 4px 10px; border-radius: 999px; border: 1px solid var(--outline-var);
    background: var(--surface-dim); color: var(--on-variant); font-size: 11.5px; font-weight: 600; cursor: pointer;
  }
  .fchip.active { background: var(--primary); color: #fff; border-color: var(--primary); }
  .fsel { max-width: 140px; padding-right: 6px; appearance: auto; }
  .res-info { font-size: 11.5px; color: var(--on-variant); padding: 6px 8px 4px 8px; line-height: 1.4; border-top: 1px solid rgba(255,255,255,0.06); margin-top: 5px; }
  .res-list { display: flex; flex-direction: column; gap: 6px; max-height: 230px; overflow-y: auto; }
  .res-row {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    background: var(--surface-dim); border: 1px solid var(--outline-var);
    border-radius: 8px; padding: 6px 8px;
  }
  .res-left { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }
  .res-thumb { width: 46px; height: 34px; border-radius: 5px; object-fit: cover; background: var(--container); flex-shrink: 0; }
  .res-title { font-size: 13px; color: var(--on-surface); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .res-acts { display: flex; gap: 5px; flex-shrink: 0; }
  .btn-play-sm {
    border: 0; border-radius: 999px; background: var(--on-surface); color: var(--surface);
    padding: 5px 10px; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 600;
    display: inline-flex; align-items: center; gap: 3px; cursor: pointer;
  }
  .btn-q-sm {
    border: 1px solid var(--outline-var); border-radius: 999px; background: var(--container-high);
    color: var(--on-surface); padding: 5px 8px; font-family: 'JetBrains Mono', monospace; font-size: 11px; cursor: pointer;
  }
  .quick-favs { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 2px; }
  .fav-pill {
    flex-shrink: 0; max-width: 170px; padding: 6px 10px; border-radius: 999px;
    background: var(--surface-dim); border: 1px solid var(--outline-var); color: var(--on-surface);
    font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer;
  }
  .fav-pill:active { background: var(--primary); border-color: var(--primary); }
  .dpad-sec { display: flex; flex-direction: column; align-items: center; gap: 12px; padding: 2px 0; }
  .dpad-ring {
    width: 196px; height: 196px; border-radius: 999px;
    background: var(--container); border: 1px solid var(--outline-var); padding: 10px;
    display: grid; grid-template-columns: repeat(3, 1fr); grid-template-rows: repeat(3, 1fr);
    gap: 6px; align-items: center; justify-items: center;
  }
  .dpad-btn {
    width: 48px; height: 48px; border-radius: 999px; border: 0;
    background: var(--container-high); color: var(--on-surface);
    display: inline-flex; align-items: center; justify-content: center; cursor: pointer;
    transition: transform 80ms, background 100ms;
  }
  .dpad-btn:active { transform: scale(0.91); background: var(--surface-bright); }
  .dpad-ok {
    width: 58px; height: 58px; border-radius: 999px; border: 0;
    background: var(--on-surface); color: var(--surface);
    font-family: 'Plus Jakarta Sans', sans-serif; font-size: 17px; font-weight: 700; cursor: pointer;
    transition: transform 80ms;
  }
  .dpad-ok:active { transform: scale(0.92); }
  .nav-grid { width: 100%; display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
  .nav-btn {
    border: 1px solid var(--outline-var); background: var(--container); color: var(--on-surface);
    border-radius: 10px; padding: 8px 4px; display: flex; flex-direction: column;
    align-items: center; gap: 4px; cursor: pointer;
    font-family: 'JetBrains Mono', monospace; font-size: 11px;
  }
  .nav-btn:active { background: var(--container-high); }
  .upload-btn {
    width: 100%; padding: 11px; border-radius: 10px; border: 1px solid var(--outline-var);
    background: var(--container); color: var(--on-surface); font-size: 13.5px; font-weight: 600;
    display: flex; align-items: center; justify-content: center; gap: 8px; cursor: pointer;
  }
  .upload-btn:active { background: var(--container-high); }
  .srv-kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
  .srv-kpi {
    background: var(--surface-dim); border: 1px solid var(--outline-var);
    border-radius: 8px; padding: 9px; display: flex; flex-direction: column; gap: 2px;
  }
  .srv-kpi b { font-size: 15px; font-weight: 600; }
  .svc-row {
    display: flex; align-items: center; justify-content: space-between;
    padding: 7px 0; border-bottom: 1px solid var(--outline-var); font-size: 13px;
  }
  .svc-row:last-child { border-bottom: 0; }
  .btn-full-light {
    width: 100%; padding: 11px; border-radius: 999px; border: 0;
    background: var(--on-surface); color: var(--surface); font-size: 13.5px; font-weight: 600;
    display: flex; align-items: center; justify-content: center; gap: 7px; cursor: pointer;
  }
  .btn-2col { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .btn-card {
    padding: 10px; border-radius: 10px; border: 1px solid var(--outline-var);
    background: var(--container); color: var(--on-surface); font-size: 13px; font-weight: 600;
    display: flex; align-items: center; justify-content: center; gap: 6px; cursor: pointer;
  }
  .logs-box {
    background: var(--surface-dim); border: 1px solid var(--outline-var);
    border-radius: 10px; padding: 9px; font-family: 'JetBrains Mono', monospace;
    font-size: 11px; line-height: 1.5; color: var(--on-variant);
    max-height: 170px; overflow-y: auto; white-space: pre-wrap; word-break: break-word;
  }
  .bottom-nav {
    position: fixed; bottom: 0; left: 50%; transform: translateX(-50%);
    width: 100%; max-width: 480px; background: rgba(11, 14, 20, 0.94);
    backdrop-filter: blur(10px); border-top: 1px solid var(--outline-var);
    padding: 10px 14px calc(10px + env(safe-area-inset-bottom, 0px));
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; z-index: 20;
  }
  .tab-pill {
    padding: 9px 6px; border-radius: 999px; border: 0;
    background: var(--container); color: var(--on-variant); font-size: 13px; font-weight: 600;
    display: flex; align-items: center; justify-content: center; gap: 6px; cursor: pointer;
  }
  .tab-pill.active { background: var(--on-surface); color: var(--surface); }
  .toast {
    position: fixed; top: 14px; left: 50%; transform: translateX(-50%);
    background: #1E2534; border: 1px solid #3B82F6; color: #F8FAFC;
    padding: 8px 14px; border-radius: 999px; font-size: 12.5px; font-weight: 600;
    z-index: 50; display: none; box-shadow: 0 8px 24px rgba(0,0,0,0.5);
  }
  .lyrics-box {
    background: var(--surface-dim); border: 1px solid var(--outline-var); border-radius: 8px;
    padding: 9px; font-size: 12px; color: var(--on-variant); max-height: 120px; overflow-y: auto;
    white-space: pre-wrap; display: none;
  }
  .dev-row {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    background: var(--surface-dim); border: 1px solid var(--outline-var);
    border-radius: 10px; padding: 8px 10px; margin-bottom: 6px;
  }
  .dev-row.sel { border-color: var(--primary); }
  .dev-row:last-child { margin-bottom: 0; }
  .dev-info { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 2px; }
  .dev-name { font-size: 13.5px; font-weight: 600; color: var(--on-surface); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .dev-meta { font-size: 11px; color: var(--on-variant); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .dev-acts { display: flex; gap: 4px; flex-shrink: 0; flex-wrap: wrap; justify-content: flex-end; }
  .dev-pill { font-family: 'JetBrains Mono', monospace; font-size: 10px; padding: 2px 6px; border-radius: 999px; border: 1px solid var(--outline-var); }
  .dev-pill.on { color: var(--success); border-color: rgba(34,197,94,0.45); background: rgba(34,197,94,0.12); }
  .dev-pill.off { color: var(--on-variant); }
  .pair-box {
    display: none; flex-direction: column; align-items: center; gap: 8px;
    background: var(--surface-dim); border: 1px solid var(--outline-var);
    border-radius: 10px; padding: 12px;
  }
  .pair-code { font-family: 'JetBrains Mono', monospace; font-size: 28px; font-weight: 700; letter-spacing: 0.12em; color: var(--on-surface); }
  .pair-qr { width: 170px; height: 170px; background: #fff; border-radius: 8px; padding: 6px; }
  .pair-qr svg { width: 100%; height: 100%; display: block; }
  .pair-link { font-family: 'JetBrains Mono', monospace; font-size: 10.5px; color: var(--on-variant); word-break: break-all; text-align: center; }
  svg.ic { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; flex-shrink: 0; }
  svg.ic.fill { fill: currentColor; stroke: none; }
</style>
</head>
<body>
<div id="toast" class="toast"></div>
<div class="shell">
  <header class="header">
    <div class="brand">
      <h1>MeuTV Remote</h1>
      <div id="targetStatusLine" class="status-line off">
        <span class="dot"></span>
        <select id="targetSelect" class="target-sel" onchange="onTargetChanged()"></select>
      </div>
    </div>
    <div class="hdr-actions">
      <a href="/admin" class="icon-btn" title="Gerenciador Completo (/admin)" aria-label="Gerenciador Completo">
        <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
      </a>
      <button type="button" class="icon-btn danger" onclick="sendCmd('stop')" title="Parar TV" aria-label="Parar reprodução na TV">
        <svg class="ic" viewBox="0 0 24 24"><path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/></svg>
      </button>
    </div>
  </header>

  <!-- ABA 1: CONTROLE -->
  <main id="pane-control" style="display:flex;flex-direction:column;gap:12px;">
    <section class="card" aria-label="Tocando na TV">
      <div class="now-row">
        <div class="now-left">
          <img id="tvNowImg" class="now-thumb" src="" alt="" style="display:none;" />
          <div class="now-info">
            <span id="tvNowBadge" class="mono-badge muted">EM ESPERA</span>
            <span id="tvNowTitle" class="now-title">Nenhuma mídia tocando</span>
            <span id="tvNowMeta" class="now-meta">Escolha um canal, série ou vídeo abaixo</span>
          </div>
        </div>
        <button id="btnPlayPause" type="button" class="play-fab" onclick="sendCmd('playpause')" aria-label="Play ou Pausar">
          <svg id="iconPlayPause" class="ic fill" viewBox="0 0 24 24"><polygon points="6,4 20,12 6,20"/></svg>
        </button>
      </div>
      <div id="vodProgWrap" class="prog-wrap">
        <div class="prog-track" onclick="seekBarClick(event)"><div id="vodProgFill" class="prog-fill"></div></div>
        <div class="prog-times"><span id="vodPosTxt">00:00</span><span id="vodDurTxt">00:00</span></div>
      </div>
      <div class="mini-transport">
        <button type="button" class="mini-btn" onclick="sendCmd('previous')">◀ Ant.</button>
        <button type="button" class="mini-btn" onclick="sendCmd('seek',{delta_sec:-15})">-15s</button>
        <button type="button" class="mini-btn" onclick="sendCmd('seek',{delta_sec:30})">+30s</button>
        <button type="button" class="mini-btn" onclick="sendCmd('next')">Próx. ▶</button>
      </div>
    </section>

    <section class="card" aria-label="Buscar vídeo ou canal">
      <div class="search-bar">
        <input id="remSearchInp" class="search-inp" type="text" placeholder="Buscar canal, série, filme ou YouTube..." onkeydown="if(event.key==='Enter') runSearch('control');" />
        <button id="btnVoiceControl" type="button" class="mic-btn" onclick="startVoice('remSearchInp','control')" aria-label="Busca por voz">
          <svg class="ic" viewBox="0 0 24 24"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>
        </button>
        <button type="button" class="search-go" onclick="runSearch('control')">Buscar</button>
      </div>
      <div class="filter-chips">
        <button id="fchip-all" class="fchip active" onclick="setSearchMode('all')">Tudo</button>
        <button id="fchip-live" class="fchip" onclick="setSearchMode('live')">Ao Vivo</button>
        <button id="fchip-movie" class="fchip" onclick="setSearchMode('movie')">Filmes</button>
        <button id="fchip-series" class="fchip" onclick="setSearchMode('series')">Séries</button>
        <button id="fchip-youtube" class="fchip" onclick="setSearchMode('youtube')">YouTube</button>
      </div>
      <div class="filter-chips" style="margin-top:6px;">
        <button id="mchip-audio" class="fchip" onclick="toggleMetaFilter('audio')">Áudio: Todos</button>
        <button id="mchip-qual" class="fchip" onclick="toggleMetaFilter('qual')">Qual: Todas</button>
        <button id="mchip-hevc" class="fchip" onclick="toggleMetaFilter('nohevc')">Sem H.265</button>
        <button id="mchip-epg" class="fchip" onclick="toggleMetaFilter('epg')">Com EPG</button>
        <select id="mchip-genre" class="fchip fsel" onchange="onMetaSelectChanged('genre',this.value)"><option value="">Gênero: Todos</option></select>
        <select id="mchip-year" class="fchip fsel" onchange="onMetaSelectChanged('year',this.value)"><option value="">Ano: Todos</option></select>
      </div>
      <div id="quickFavsBox" class="quick-favs"></div>
      <div id="remSearchResults" class="res-list" style="display:none;"></div>
    </section>

    <section class="dpad-sec" aria-label="Controle direcional">
      <div class="dpad-ring">
        <div></div>
        <button type="button" class="dpad-btn" onclick="sendKey('up')" aria-label="Cima"><svg class="ic" viewBox="0 0 24 24"><polyline points="18 15 12 9 6 15"/></svg></button>
        <div></div>
        <button type="button" class="dpad-btn" onclick="sendKey('left')" aria-label="Esquerda"><svg class="ic" viewBox="0 0 24 24"><polyline points="15 18 9 12 15 6"/></svg></button>
        <button type="button" class="dpad-ok" onclick="sendKey('ok')">OK</button>
        <button type="button" class="dpad-btn" onclick="sendKey('right')" aria-label="Direita"><svg class="ic" viewBox="0 0 24 24"><polyline points="9 18 15 12 9 6"/></svg></button>
        <div></div>
        <button type="button" class="dpad-btn" onclick="sendKey('down')" aria-label="Baixo"><svg class="ic" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></svg></button>
        <div></div>
      </div>

      <div class="nav-grid">
        <button type="button" class="nav-btn" onclick="sendKey('back')"><svg class="ic" viewBox="0 0 24 24"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>Voltar</button>
        <button type="button" class="nav-btn" onclick="sendKey('home')"><svg class="ic" viewBox="0 0 24 24"><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>Início</button>
        <button type="button" class="nav-btn" onclick="sendKey('vol_down')"><svg class="ic" viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>Vol -</button>
        <button type="button" class="nav-btn" onclick="sendKey('vol_up')"><svg class="ic" viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>Vol +</button>
      </div>
      <div class="mini-transport" style="width:100%;">
        <button type="button" class="mini-btn" onclick="sendKey('ch_down')">CH -</button>
        <button type="button" class="mini-btn" onclick="sendKey('ch_up')">CH +</button>
        <button type="button" class="mini-btn" onclick="sendCmd('favorite')">★ Favorito</button>
        <button type="button" class="mini-btn" onclick="sendCmd('mute')">Mudo</button>
      </div>
    </section>
  </main>

  <!-- ABA 2: MÚSICAS -->
  <main id="pane-music" style="display:none;flex-direction:column;gap:12px;">
    <section class="card">
      <div class="now-row">
        <div class="now-left">
          <img id="musNowImg" class="now-thumb sq" src="" alt="" style="display:none;" />
          <div class="now-info">
            <span id="musNowBadge" class="mono-badge blue">MÚSICA • TV</span>
            <span id="musNowTitle" class="now-title">Nenhuma faixa tocando</span>
            <span id="musNowMeta" class="now-meta">Busque uma música ou envie um áudio do celular</span>
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
          <button type="button" class="icon-btn" style="width:36px;height:36px;" onclick="sendCmd('previous')" aria-label="Faixa anterior"><svg class="ic" viewBox="0 0 24 24"><polygon points="19 20 9 12 19 4 19 20"/><line x1="5" y1="19" x2="5" y2="5"/></svg></button>
          <button type="button" class="play-fab" style="width:40px;height:40px;" onclick="sendCmd('playpause')" aria-label="Pausar ou tocar">
            <svg id="iconMusPlay" class="ic fill" viewBox="0 0 24 24"><polygon points="6,4 20,12 6,20"/></svg>
          </button>
          <button type="button" class="icon-btn" style="width:36px;height:36px;" onclick="sendCmd('next')" aria-label="Próxima faixa"><svg class="ic" viewBox="0 0 24 24"><polygon points="5 4 15 12 5 20 5 4"/><line x1="19" y1="5" x2="19" y2="19"/></svg></button>
        </div>
      </div>
      <div id="lyricsBox" class="lyrics-box"></div>
    </section>

    <section class="card">
      <div class="search-bar">
        <input id="musSearchInp" class="search-inp" type="text" placeholder="Buscar música, artista ou rádio..." onkeydown="if(event.key==='Enter') runSearch('music');" />
        <button id="btnVoiceMusic" type="button" class="mic-btn" onclick="startVoice('musSearchInp','music')" aria-label="Busca por voz">
          <svg class="ic" viewBox="0 0 24 24"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>
        </button>
        <button type="button" class="search-go" onclick="runSearch('music')">Buscar</button>
      </div>
      <div id="musResults" class="res-list" style="display:none;"></div>
    </section>

    <section id="queueCard" class="card" style="display:none;">
      <div class="now-row">
        <span class="mono-badge" style="color:var(--on-surface);font-size:12px;">FILA NA TV (<span id="queueCnt">0</span>)</span>
        <button type="button" class="btn-q-sm" onclick="clearCastQueue()">Limpar fila</button>
      </div>
      <div id="queueList" class="res-list" style="max-height:170px;"></div>
    </section>

    <input id="musFileInp" type="file" accept="audio/*,.mp3,.m4a,.aac,.wav,.flac,.ogg" style="display:none;" onchange="uploadPhoneMusic(this)" />
    <button type="button" class="upload-btn" onclick="document.getElementById('musFileInp').click()">
      <svg class="ic" style="color:var(--primary);" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
      <span>Enviar música do celular para a TV</span>
    </button>
  </main>

  <!-- ABA 3: DISPOSITIVOS -->
  <main id="pane-devices" style="display:none;flex-direction:column;gap:12px;">
    <section class="card">
      <div class="now-row">
        <div>
          <div class="now-title">Dispositivos</div>
          <div class="now-meta">Online/offline, renomear, remover e escolher quem controlar</div>
        </div>
        <button id="devScopeBtn" type="button" class="btn-q-sm" onclick="toggleDeviceScope()">Escopo: Minha conta</button>
      </div>
      <div id="devList" class="res-list" style="max-height:300px;">
        <div class="now-meta">Carregando dispositivos...</div>
      </div>
      <button type="button" class="btn-q-sm" style="width:100%;padding:8px;" onclick="loadDevices()">Atualizar lista</button>
    </section>

    <section class="card">
      <div>
        <div class="now-title">Parear por código / QR</div>
        <div class="now-meta">Gere um código temporário e use no dispositivo (link /parear) ou no simulador /tv para vincular à sua conta.</div>
      </div>
      <button id="pairGenBtn" type="button" class="btn-full-light" onclick="generatePairCode()">Gerar código de pareamento</button>
      <div id="pairBox" class="pair-box">
        <div id="pairCodeTxt" class="pair-code">----</div>
        <div id="pairQr" class="pair-qr"></div>
        <div id="pairLinkTxt" class="pair-link"></div>
        <div id="pairExpTxt" class="mono-badge muted"></div>
        <div class="btn-2col" style="width:100%;">
          <button type="button" class="btn-card" onclick="copyPairLink()">Copiar link</button>
          <button type="button" class="btn-card" onclick="copyPairCode()">Copiar código</button>
        </div>
      </div>
    </section>
  </main>

  <!-- ABA 4: SERVIDOR -->
  <main id="pane-server" style="display:none;flex-direction:column;gap:12px;">
    <section class="card">
      <div class="now-row">
        <div>
          <div id="srvTitle" class="now-title">Servidor MeuTV</div>
          <div id="srvSub" class="mono-badge muted" style="margin-top:2px;">--</div>
        </div>
        <span id="srvBadge" class="fchip active" style="background:rgba(34,197,94,0.2);color:var(--success);border-color:transparent;">ONLINE</span>
      </div>
      <div class="srv-kpis">
        <div class="srv-kpi"><span class="mono-badge muted">ENV</span><b id="srvEnv">--</b></div>
        <div class="srv-kpi"><span class="mono-badge muted">RAM</span><b id="srvRam">--</b></div>
        <div class="srv-kpi"><span class="mono-badge muted">UPTIME</span><b id="srvUp">--</b></div>
      </div>
    </section>

    <section class="card" style="gap:2px;">
      <div class="svc-row"><span>Proxy MeuTV (:7833)</span><span id="svcProxy" class="mono-badge">ATIVO</span></div>
      <div class="svc-row"><span>Servidores IPTV</span><span id="svcHosts" class="mono-badge">--</span></div>
      <div class="svc-row"><span>Slow Reviewer</span><span id="svcRev" class="mono-badge muted">--</span></div>
      <div class="svc-row"><span>Versão Git</span><span id="svcGit" class="mono-badge muted">--</span></div>
    </section>

    <section style="display:flex;flex-direction:column;gap:8px;">
      <button id="mobSyncBtn" type="button" class="btn-full-light" onclick="mobServerCleanup()">
        <svg class="ic" viewBox="0 0 24 24"><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>
        <span id="mobSyncLbl">Verificar Servidores &amp; Offline</span>
      </button>
      <div class="btn-2col">
        <button type="button" class="btn-card" onclick="mobServerSync()">Sincronizar Listas</button>
        <button type="button" class="btn-card" onclick="sendCmd('reload')">Recarregar App TV</button>
      </div>
      <div id="mobGitRow" class="btn-2col" style="display:none;">
        <button id="mobGitUpdBtn" type="button" class="btn-card" onclick="mobGitUpdate()">Atualizar Servidor</button>
        <button id="mobGitRbBtn" type="button" class="btn-card" style="display:none;color:#fca5a5;" onclick="mobGitRollback()">Voltar Versão</button>
      </div>
    </section>

    <section id="srvLogsBox" class="logs-box">Carregando logs...</section>
  </main>
</div>

<footer class="bottom-nav">
  <button id="tab-control" type="button" class="tab-pill active" onclick="switchPane('control')">
    <svg class="ic" viewBox="0 0 24 24"><rect x="6" y="2" width="12" height="20" rx="3"/><line x1="12" y1="7" x2="12" y2="7.01"/><circle cx="12" cy="14" r="3"/></svg>
    <span>Controle</span>
  </button>
  <button id="tab-music" type="button" class="tab-pill" onclick="switchPane('music')">
    <svg class="ic" viewBox="0 0 24 24"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>
    <span>Músicas</span>
  </button>
  <button id="tab-devices" type="button" class="tab-pill" onclick="switchPane('devices')">
    <svg class="ic" viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="13" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>
    <span>Dispositivos</span>
  </button>
  <button id="tab-server" type="button" class="tab-pill" onclick="switchPane('server')">
    <svg class="ic" viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="7" rx="2"/><rect x="2" y="14" width="20" height="7" rx="2"/><line x1="6" y1="6.5" x2="6.01" y2="6.5"/><line x1="6" y1="17.5" x2="6.01" y2="17.5"/></svg>
    <span>Servidor</span>
  </button>
</footer>

<script src="/tv-app/vendor/qrcode.min.js"></script>
<script>
var _pane = 'control';
var _targetId = '';
var _scopeAll = (window.location.search.indexOf('scope=all') !== -1);
var _searchMode = 'all';
var _searchAudio = '';
var _searchQual = '';
var _searchNoHevc = false;
var _searchEpg = false;
var _searchGenre = '';
var _searchYear = '';
var _searchResults = [];
var _musResults = [];
var _nowState = {};
var _toastTimer = null;
var _devicesList = [];
var _callerAcctId = '';
var _pairData = null;

function esc(s) {
  return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function fmtClock(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  var h = Math.floor(sec / 3600);
  var m = Math.floor((sec % 3600) / 60);
  var s = sec % 60;
  var p = (m < 10 && h > 0 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
  return h > 0 ? (h + ':' + p) : p;
}
function toast(msg) {
  var el = document.getElementById('toast');
  if (!el || !msg) return;
  el.textContent = msg;
  el.style.display = 'block';
  if (_toastTimer) clearTimeout(_toastTimer);
  _toastTimer = setTimeout(function(){ el.style.display = 'none'; }, 2400);
}
function switchPane(name) {
  _pane = name;
  ['control','music','devices','server'].forEach(function(p){
    var m = document.getElementById('pane-' + p);
    var b = document.getElementById('tab-' + p);
    if (m) m.style.display = (p === name) ? 'flex' : 'none';
    if (b) b.className = 'tab-pill' + (p === name ? ' active' : '');
  });
  if (name === 'server') loadServerPane();
  if (name === 'devices') loadDevices();
  refreshRemoteState();
}
function setSearchMode(mode) {
  _searchMode = mode;
  ['all','live','movie','series','youtube'].forEach(function(m){
    var el = document.getElementById('fchip-' + m);
    if (el) el.className = 'fchip' + (m === mode ? ' active' : '');
  });
  if (document.getElementById('remSearchInp').value.trim()) runSearch('control');
}
function toggleMetaFilter(which) {
  if (which === 'audio') {
    var ao = ['', 'dub', 'leg'];
    _searchAudio = ao[(ao.indexOf(_searchAudio) + 1) % ao.length];
    var aEl = document.getElementById('mchip-audio');
    if (aEl) {
      aEl.textContent = 'Áudio: ' + (_searchAudio === 'dub' ? 'Dublado' : (_searchAudio === 'leg' ? 'Legendado' : 'Todos'));
      aEl.className = 'fchip' + (_searchAudio ? ' active' : '');
    }
  } else if (which === 'qual') {
    var qo = ['', '4K', '1080p', '720p', 'hd'];
    _searchQual = qo[(qo.indexOf(_searchQual) + 1) % qo.length];
    var qEl = document.getElementById('mchip-qual');
    if (qEl) {
      qEl.textContent = 'Qual: ' + (_searchQual || 'Todas');
      qEl.className = 'fchip' + (_searchQual ? ' active' : '');
    }
  } else if (which === 'nohevc') {
    _searchNoHevc = !_searchNoHevc;
    var hEl = document.getElementById('mchip-hevc');
    if (hEl) {
      hEl.textContent = _searchNoHevc ? 'Sem H.265 ✓' : 'Sem H.265';
      hEl.className = 'fchip' + (_searchNoHevc ? ' active' : '');
    }
  } else if (which === 'epg') {
    _searchEpg = !_searchEpg;
    var eEl = document.getElementById('mchip-epg');
    if (eEl) {
      eEl.textContent = _searchEpg ? 'Com EPG ✓' : 'Com EPG';
      eEl.className = 'fchip' + (_searchEpg ? ' active' : '');
    }
  }
  if (document.getElementById('remSearchInp').value.trim()) runSearch('control');
}
function onMetaSelectChanged(which, val) {
  if (which === 'genre') {
    _searchGenre = val || '';
    var gEl = document.getElementById('mchip-genre');
    if (gEl) gEl.className = 'fchip fsel' + (_searchGenre ? ' active' : '');
    loadMobileFilterFacets();
  } else if (which === 'year') {
    _searchYear = val || '';
    var yEl = document.getElementById('mchip-year');
    if (yEl) yEl.className = 'fchip fsel' + (_searchYear ? ' active' : '');
  }
  if (document.getElementById('remSearchInp').value.trim()) runSearch('control');
}
function loadMobileFilterFacets() {
  var fqs = [];
  if (_searchMode === 'live' || _searchMode === 'movie' || _searchMode === 'series') fqs.push('type=' + encodeURIComponent(_searchMode));
  if (_searchGenre) fqs.push('genre=' + encodeURIComponent(_searchGenre));
  if (_searchAudio) fqs.push('audio=' + encodeURIComponent(_searchAudio));
  if (_searchQual) fqs.push('qual=' + encodeURIComponent(_searchQual));
  if (_searchNoHevc) fqs.push('no_hevc=1');
  fetch('/api/iptv/filters' + (fqs.length ? ('?' + fqs.join('&')) : '')).then(function(r){ return r.json(); }).then(function(f){
    if (!f) return;
    var gSel = document.getElementById('mchip-genre');
    if (gSel && f.genres) {
      var gk = Object.keys(f.genres).sort(function(a,b){ return (f.genres[b]||0) - (f.genres[a]||0); }).slice(0, 35);
      gSel.innerHTML = '<option value="">Gênero: Todos</option>' + gk.map(function(k){
        return '<option value="' + esc(k) + '"' + (k === _searchGenre ? ' selected' : '') + '>' + esc(k) + '</option>';
      }).join('');
    }
    var ySel = document.getElementById('mchip-year');
    if (ySel && f.years) {
      var yk = Object.keys(f.years).sort(function(a,b){ return Number(b) - Number(a); }).slice(0, 25);
      var hasRec = yk.some(function(y){ return Number(y) >= 2023; });
      var hasCls = yk.some(function(y){ return Number(y) > 0 && Number(y) < 2000; });
      var yOpts = '<option value="">Ano: Todos</option>';
      if (hasRec) yOpts += '<option value="2023+"' + (_searchYear === '2023+' ? ' selected' : '') + '>Recentes (2023+)</option>';
      if (hasCls) yOpts += '<option value="<2000"' + (_searchYear === '<2000' ? ' selected' : '') + '>Clássicos (&lt;2000)</option>';
      yOpts += yk.map(function(y){
        return '<option value="' + esc(y) + '"' + (String(y) === _searchYear ? ' selected' : '') + '>' + esc(y) + '</option>';
      }).join('');
      ySel.innerHTML = yOpts;
    }
  }).catch(function(){});
}
function onTargetChanged() {
  var sel = document.getElementById('targetSelect');
  if (sel) _targetId = sel.value || '';
  refreshRemoteState();
}
function renderTargetSelect(targets, activeId) {
  var sel = document.getElementById('targetSelect');
  var line = document.getElementById('targetStatusLine');
  if (!sel) return;
  if (!targets || !targets.length) {
    _targetId = '';
    sel.innerHTML = '<option value="">' + (_scopeAll ? 'Nenhuma TV conectada' : 'Nenhuma TV neste código') + '</option>';
    if (line) line.className = 'status-line off';
    return;
  }
  _targetId = activeId || targets[0].id;
  sel.innerHTML = targets.map(function(t){
    var tag = t.is_playing ? ' [Tocando]' : (t.online ? ' [Online]' : ' [Off]');
    var owner = (_scopeAll && t.account_name) ? (' • ' + t.account_name) : '';
    return '<option value="' + esc(t.id) + '"' + (t.id === _targetId ? ' selected' : '') + '>' + esc((t.name || t.id) + owner + tag) + '</option>';
  }).join('');
  var cur = targets.find(function(t){ return t.id === _targetId; }) || targets[0];
  if (line) line.className = 'status-line' + (cur && cur.online ? '' : ' off');
}
function setPlayIcon(elId, paused) {
  var el = document.getElementById(elId);
  if (!el) return;
  el.innerHTML = paused
    ? '<polygon points="6,4 20,12 6,20"/>'
    : '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>';
}
function renderNowPlaying(np, targetObj, queue) {
  _nowState = np || {};
  var hasTitle = !!(np && np.title);
  var badge = document.getElementById('tvNowBadge');
  var title = document.getElementById('tvNowTitle');
  var meta = document.getElementById('tvNowMeta');
  var img = document.getElementById('tvNowImg');
  var prog = document.getElementById('vodProgWrap');
  var devLabel = targetObj ? (targetObj.name || targetObj.id) : 'TV';
  if (!hasTitle) {
    if (badge) { badge.className = 'mono-badge muted'; badge.textContent = 'EM ESPERA • ' + devLabel.toUpperCase(); }
    if (title) title.textContent = 'Nenhuma mídia tocando';
    if (meta) meta.textContent = 'Busque ou toque em um favorito abaixo';
    if (img) img.style.display = 'none';
    if (prog) prog.className = 'prog-wrap';
    setPlayIcon('iconPlayPause', true);
  } else {
    var btxt = (np.badge || (np.is_live ? 'AO VIVO' : 'VOD')) + ' • ' + devLabel.toUpperCase();
    if (badge) {
      badge.className = 'mono-badge' + (np.kind === 'youtube' || np.kind === 'music' ? ' blue' : '');
      badge.textContent = btxt;
    }
    if (title) title.textContent = np.title;
    var subParts = [];
    if (np.subtitle) subParts.push(np.subtitle);
    else if (np.group) subParts.push(np.group);
    if (np.quality && np.quality !== 'Auto') subParts.push(np.quality);
    if (np.kbps > 0) subParts.push(np.kbps >= 1000 ? ((np.kbps/1000).toFixed(1) + ' Mbps') : (Math.round(np.kbps) + ' kbps'));
    if (meta) meta.textContent = subParts.join(' • ') || 'Reproduzindo na TV';
    if (img) {
      if (np.logo) { img.src = np.logo; img.style.display = 'block'; }
      else { img.style.display = 'none'; }
    }
    setPlayIcon('iconPlayPause', !!np.paused);
    if (prog) {
      var dur = Number(np.dur_sec || 0);
      var pos = Number(np.pos_sec || 0);
      if (dur > 0 && !np.is_live) {
        prog.className = 'prog-wrap show';
        document.getElementById('vodProgFill').style.width = Math.min(100, Math.round((pos / dur) * 100)) + '%';
        document.getElementById('vodPosTxt').textContent = fmtClock(pos);
        document.getElementById('vodDurTxt').textContent = fmtClock(dur);
      } else {
        prog.className = 'prog-wrap';
      }
    }
  }
  var mTitle = document.getElementById('musNowTitle');
  var mMeta = document.getElementById('musNowMeta');
  var mImg = document.getElementById('musNowImg');
  var lyr = document.getElementById('lyricsBox');
  if (hasTitle && (np.kind === 'music' || np.badge === 'MÚSICA' || np.kind === 'youtube')) {
    if (mTitle) mTitle.textContent = np.title;
    if (mMeta) mMeta.textContent = np.subtitle || np.group || 'Tocando na TV';
    if (mImg) {
      if (np.logo) { mImg.src = np.logo; mImg.style.display = 'block'; }
      else mImg.style.display = 'none';
    }
    setPlayIcon('iconMusPlay', !!np.paused);
    if (lyr) {
      if (np.lyrics) { lyr.style.display = 'block'; lyr.textContent = np.lyrics; }
      else lyr.style.display = 'none';
    }
  } else {
    if (mTitle) mTitle.textContent = 'Nenhuma música tocando';
    if (mMeta) mMeta.textContent = 'Busque uma música ou envie um áudio do celular';
    if (mImg) mImg.style.display = 'none';
    if (lyr) lyr.style.display = 'none';
    setPlayIcon('iconMusPlay', true);
  }
  renderQueue((queue && queue.items) || [], queue ? queue.current_index : -1);
}
function renderQuickFavs(list) {
  var box = document.getElementById('quickFavsBox');
  if (!box) return;
  window._quickFavs = list || [];
  if (!list || !list.length) { box.style.display = 'none'; return; }
  box.style.display = 'flex';
  box.innerHTML = list.map(function(f, idx){
    return '<button type="button" class="fav-pill" onclick="playQuickFav(' + idx + ')">★ ' + esc(f.name) + '</button>';
  }).join('');
}
function renderQueue(items, curIdx) {
  var card = document.getElementById('queueCard');
  var cnt = document.getElementById('queueCnt');
  var list = document.getElementById('queueList');
  if (!card || !list) return;
  if (!items || !items.length) { card.style.display = 'none'; return; }
  card.style.display = 'flex';
  if (cnt) cnt.textContent = String(items.length);
  list.innerHTML = items.map(function(it, idx){
    var isCur = (idx === curIdx);
    return '<div class="res-row" style="' + (isCur ? 'border-color:var(--primary);' : '') + '">' +
      '<div class="res-left" onclick="playQueueIdx(' + idx + ')" style="cursor:pointer;">' +
        '<div style="min-width:0;"><div class="res-title">' + (isCur ? '▶ ' : '') + esc(it.title || it.url) + '</div>' +
        '<div class="mono-badge muted">' + esc((it.artist || it.media_type || '').toUpperCase()) + '</div></div>' +
      '</div>' +
      '<button type="button" class="btn-q-sm" onclick="removeQueueId(' + Number(it.id) + ')">&times;</button>' +
    '</div>';
  }).join('');
}
function refreshRemoteState() {
  var qs = [];
  if (_targetId) qs.push('target=' + encodeURIComponent(_targetId));
  if (_scopeAll) qs.push('scope=all');
  var url = '/api/remote/state' + (qs.length ? ('?' + qs.join('&')) : '');
  fetch(url).then(function(r){ return r.json(); }).then(function(d){
    if (!d || !d.ok) return;
    renderTargetSelect(d.targets || [], d.active_target || '');
    renderNowPlaying(d.now_playing || {}, d.target || null, d.queue || null);
    renderQuickFavs(d.quick_favorites || []);
  }).catch(function(){});
}
function postCommand(body, okMsg) {
  body.target = body.target || _targetId;
  if (_scopeAll) body.scope = 'all';
  return fetch('/api/remote/command', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body)
  }).then(function(r){ return r.json(); }).then(function(res){
    if (!res || !res.ok) toast((res && res.error) || 'Erro ao enviar comando');
    else if (okMsg) toast(okMsg);
    setTimeout(refreshRemoteState, 260);
    return res;
  }).catch(function(){ toast('Falha de rede'); });
}
function sendCmd(cmd, extra) {
  var body = { cmd: cmd };
  if (extra) { for (var k in extra) body[k] = extra[k]; }
  return postCommand(body);
}
function sendKey(keyName) {
  return postCommand({ cmd: 'key', key: keyName });
}
function seekBarClick(ev) {
  var dur = Number(_nowState && _nowState.dur_sec || 0);
  if (!(dur > 0)) return;
  var rect = ev.currentTarget.getBoundingClientRect();
  var pct = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
  sendCmd('seek', { pos_sec: Math.round(pct * dur) });
}
function playQuickFav(idx) {
  var f = (window._quickFavs || [])[idx];
  if (!f) return;
  postCommand({ cmd: 'play_iptv', id: f.id, url: f.url, name: f.name, group: f.group, kind: f.kind, quality: f.quality, logo: f.logo }, 'Abrindo ' + f.name + ' na TV...');
}
function runSearch(which) {
  var isMus = (which === 'music');
  var inp = document.getElementById(isMus ? 'musSearchInp' : 'remSearchInp');
  var box = document.getElementById(isMus ? 'musResults' : 'remSearchResults');
  var q = inp ? inp.value.trim() : '';
  if (!q || !box) return;
  box.style.display = 'flex';
  box.innerHTML = '<div class="now-meta">Buscando...</div>';
  var mode = isMus ? 'music' : _searchMode;
  var sqs = 'mode=' + encodeURIComponent(mode) + '&q=' + encodeURIComponent(q);
  if (!isMus) {
    if (_searchAudio) sqs += '&audio=' + encodeURIComponent(_searchAudio);
    if (_searchQual) sqs += '&qual=' + encodeURIComponent(_searchQual);
    if (_searchNoHevc) sqs += '&no_hevc=1';
    if (_searchEpg) sqs += '&epg=1';
    if (_searchGenre) sqs += '&genre=' + encodeURIComponent(_searchGenre);
    if (_searchYear) sqs += '&year=' + encodeURIComponent(_searchYear);
  }
  fetch('/api/remote/search?' + sqs)
    .then(function(r){ return r.json(); })
    .then(function(d){
      var items = (d && d.items) || [];
      if (isMus) _musResults = items; else _searchResults = items;
      if (!items.length) {
        box.innerHTML = '<div class="now-meta">Nada encontrado para "' + esc(q) + '".</div>';
        return;
      }
      box.innerHTML = items.map(function(it, idx){
        var tone = it.badge_tone || 'muted';
        var imgTag = it.thumbnail ? ('<img class="res-thumb" src="' + esc(it.thumbnail) + '" alt="" />') : '';
        var qBtn = (it.source !== 'iptv') ? ('<button type="button" class="btn-q-sm" onclick="queueSearchItem(\'' + which + '\',' + idx + ')">+Fila</button>') : '';
        var infoBtn = (it.source === 'iptv' && !isMus && (it.mediaType === 'series' || it.mediaType === 'movie')) ? ('<button type="button" class="btn-q-sm" onclick="toggleMobileDetails(' + idx + ')">Info</button>') : '';
        return '<div class="res-row" style="flex-direction:column;align-items:stretch;">' +
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
            '<div class="res-left">' + imgTag +
              '<div style="min-width:0;"><div class="res-title">' + esc(it.display_title || it.title) + '</div>' +
              '<div class="mono-badge ' + tone + '">' + esc(it.badge || it.meta || '') + '</div></div>' +
            '</div>' +
            '<div class="res-acts">' + infoBtn + qBtn +
              '<button type="button" class="btn-play-sm" onclick="playSearchItem(\'' + which + '\',' + idx + ')">▶ Tocar</button>' +
            '</div>' +
          '</div>' +
          '<div id="mobResInfo-' + idx + '" class="res-info" style="display:none;"></div>' +
        '</div>';
      }).join('');
    }).catch(function(){ box.innerHTML = '<div class="now-meta">Erro ao buscar.</div>'; });
}
function toggleMobileDetails(idx) {
  var it = _searchResults[idx];
  var box = document.getElementById('mobResInfo-' + idx);
  if (!it || !box) return;
  if (box.style.display === 'block') { box.style.display = 'none'; return; }
  box.style.display = 'block';
  function renderD(det) {
    var meta = [];
    if (det.rating > 0) meta.push('★ ' + det.rating);
    if (det.year > 0) meta.push(String(det.year));
    if (det.duration) meta.push(det.duration);
    if (det.tmdbGenre || det.genre) meta.push(det.tmdbGenre || det.genre);
    var trBtn = det.trailerId ? (' <button type="button" class="btn-q-sm" style="margin-top:4px;" onclick="playMobileTrailer(\'' + esc(det.trailerId) + '\',\'' + esc((det.showTitle || det.title || 'Trailer').replace(/\'/g,'')) + '\')">▶ Ver Trailer na TV</button>') : '';
    box.innerHTML = (meta.length ? ('<div style="color:var(--primary);font-weight:600;margin-bottom:3px;">' + esc(meta.join(' • ')) + '</div>') : '') +
      '<div>' + esc(det.plot || det.showPlot || 'Sem sinopse disponível.') + '</div>' + trBtn;
  }
  if (it.plot || it.trailerId) { renderD(it); return; }
  box.innerHTML = 'Carregando detalhes...';
  fetch('/api/iptv/details?id=' + encodeURIComponent(it.id || '') + '&kind=' + encodeURIComponent(it.mediaType || ''))
    .then(function(r){ return r.json(); })
    .then(function(d){ if (d && d.found) { it.plot = d.plot || d.showPlot || ''; it.trailerId = d.trailerId || ''; it.rating = d.rating || it.rating; it.duration = d.duration || it.duration; it.tmdbGenre = d.tmdbGenre || ''; renderD(d); } else renderD(it); })
    .catch(function(){ box.innerHTML = 'Não foi possível carregar os detalhes.'; });
}
function playMobileTrailer(vid, title) {
  postCommand({ cmd: 'play_youtube', videoId: vid, url: 'https://www.youtube.com/watch?v=' + vid, title: 'Trailer • ' + title, media_type: 'video', play_now: true }, 'Abrindo trailer na TV!');
}
function playSearchItem(which, idx) {
  var it = ((which === 'music') ? _musResults : _searchResults)[idx];
  if (!it) return;
  if (it.source === 'iptv') {
    postCommand({ cmd: 'play_iptv', id: it.id, url: it.url, name: it.title, group: it.group, kind: it.kind, quality: it.quality, logo: it.thumbnail }, 'Enviando "' + it.title + '" para a TV!');
  } else {
    postCommand({ cmd: (it.media_type === 'music' ? 'play_music' : 'play_youtube'), url: it.url, videoId: it.videoId, title: it.title, media_type: it.media_type || 'video', play_now: true }, 'Tocando "' + it.title + '" na TV!');
  }
}
function queueSearchItem(which, idx) {
  var it = ((which === 'music') ? _musResults : _searchResults)[idx];
  if (!it || it.source === 'iptv') return;
  postCommand({ cmd: 'queue_add', url: it.url, videoId: it.videoId, title: it.title, media_type: it.media_type || 'video', play_now: false }, 'Adicionado à fila da TV!');
}
function queueDeviceQuery() {
  var q = [];
  if (_targetId) q.push('device=' + encodeURIComponent(_targetId));
  return q.length ? ('?' + q.join('&')) : '';
}
function playQueueIdx(idx) {
  fetch('/queue/play' + queueDeviceQuery(), { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({index:idx, device_id:_targetId}) })
    .then(function(r){ return r.json(); }).then(function(d){
      if (d && d.error) toast(d.error);
      setTimeout(refreshRemoteState, 250);
    }).catch(function(){ toast('Falha ao tocar item da fila'); });
}
function removeQueueId(id) {
  fetch('/queue/' + encodeURIComponent(id) + queueDeviceQuery(), { method:'DELETE' })
    .then(function(){ setTimeout(refreshRemoteState, 250); });
}
function clearCastQueue() {
  fetch('/queue/clear' + queueDeviceQuery(), { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({device_id:_targetId}) })
    .then(function(){ setTimeout(refreshRemoteState, 250); });
}
function loadDevices() {
  fetch('/api/devices').then(function(r){ return r.json(); }).then(function(d){
    if (!d || !Array.isArray(d.devices)) return;
    _devicesList = d.devices;
    _callerAcctId = d.caller_account_id || _callerAcctId || '';
    renderDevices();
  }).catch(function(){});
}
function renderDevices() {
  var box = document.getElementById('devList');
  var scopeBtn = document.getElementById('devScopeBtn');
  if (scopeBtn) scopeBtn.textContent = 'Escopo: ' + (_scopeAll ? 'Todos' : 'Minha conta');
  if (!box) return;
  var list = _devicesList || [];
  if (!list.length) {
    box.innerHTML = '<div class="now-meta">Nenhum dispositivo registrado ainda.</div>';
    return;
  }
  list.sort(function(a, b){
    var ao = a.online ? 0 : 1, bo = b.online ? 0 : 1;
    if (ao !== bo) return ao - bo;
    return Number(b.last_seen || 0) - Number(a.last_seen || 0);
  });
  box.innerHTML = list.map(function(dv){
    var id = String(dv.id || '');
    var name = String(dv.name || id);
    var isSel = (id === _targetId);
    var clientTxt = dv.client === 'tv' ? 'TV' : (dv.client === 'web' ? 'Web' : 'Disp');
    var owner = dv.account_name || (dv.account_id ? dv.account_id : 'Sem conta');
    var onlinePill = dv.online ? '<span class="dev-pill on">ONLINE</span>' : '<span class="dev-pill off">OFFLINE</span>';
    var lastTxt = dv.last_seen ? (' • visto ' + new Date(Number(dv.last_seen) * 1000).toLocaleTimeString('pt-BR', {hour:'2-digit', minute:'2-digit'})) : '';
    var bindBtn = (dv.account_id !== _callerAcctId)
      ? '<button type="button" class="btn-q-sm" data-id="' + esc(id) + '" onclick="bindDeviceToMe(this.getAttribute(\'data-id\'))">Vincular</button>'
      : '';
    return '<div class="dev-row' + (isSel ? ' sel' : '') + '">' +
      '<div class="dev-info">' +
        '<div class="dev-name">' + (isSel ? '▶ ' : '') + esc(name) + ' ' + onlinePill + '</div>' +
        '<div class="dev-meta">' + esc(clientTxt) + ' • ' + esc(id) + ' • ' + esc(owner) + esc(lastTxt) + '</div>' +
      '</div>' +
      '<div class="dev-acts">' +
        (isSel ? '' : '<button type="button" class="btn-q-sm" data-id="' + esc(id) + '" onclick="selectDevice(this.getAttribute(\'data-id\'))">Controlar</button>') +
        bindBtn +
        '<button type="button" class="btn-q-sm" data-id="' + esc(id) + '" data-name="' + esc(name) + '" onclick="renameDeviceUi(this.getAttribute(\'data-id\'),this.getAttribute(\'data-name\'))" title="Renomear">✎</button>' +
        '<button type="button" class="btn-q-sm" style="color:var(--error);" data-id="' + esc(id) + '" data-name="' + esc(name) + '" onclick="removeDeviceUi(this.getAttribute(\'data-id\'),this.getAttribute(\'data-name\'))" title="Remover">&times;</button>' +
      '</div>' +
    '</div>';
  }).join('');
}
function selectDevice(id) {
  if (!id) return;
  _targetId = id;
  switchPane('control');
  setTimeout(refreshRemoteState, 60);
  toast('Controlando dispositivo selecionado');
}
function renameDeviceUi(id, oldName) {
  var next = prompt('Novo nome do dispositivo:', oldName || '');
  if (!next || !next.trim()) return;
  fetch('/api/devices/' + encodeURIComponent(id), {
    method: 'PATCH', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name: next.trim()})
  }).then(function(r){ return r.json(); }).then(function(d){
    if (d && d.ok) { toast('Dispositivo renomeado'); loadDevices(); refreshRemoteState(); }
    else toast((d && d.error) || 'Erro ao renomear');
  }).catch(function(){ toast('Falha de rede'); });
}
function removeDeviceUi(id, name) {
  if (!confirm('Remover dispositivo "' + (name || id) + '"? Ele deixará de aparecer na lista.')) return;
  fetch('/api/devices/' + encodeURIComponent(id), { method: 'DELETE' })
    .then(function(r){ return r.json(); }).then(function(d){
      if (d && d.ok) {
        toast('Dispositivo removido');
        if (_targetId === id) _targetId = '';
        loadDevices(); refreshRemoteState();
      } else toast((d && d.error) || 'Erro ao remover');
    }).catch(function(){ toast('Falha de rede'); });
}
function bindDeviceToMe(id) {
  fetch('/api/devices/' + encodeURIComponent(id) + '/bind', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'
  }).then(function(r){ return r.json(); }).then(function(d){
    if (d && d.ok) { toast('Dispositivo vinculado à sua conta'); _targetId = id; loadDevices(); refreshRemoteState(); }
    else toast((d && d.error) || 'Erro ao vincular');
  }).catch(function(){ toast('Falha de rede'); });
}
function toggleDeviceScope() {
  _scopeAll = !_scopeAll;
  refreshRemoteState();
  loadDevices();
}
function generatePairCode() {
  var btn = document.getElementById('pairGenBtn');
  if (btn) btn.disabled = true;
  fetch('/api/devices/pair-code', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'
  }).then(function(r){ return r.json(); }).then(function(d){
    if (btn) btn.disabled = false;
    if (!d || !d.ok) { toast((d && d.error) || 'Erro ao gerar código'); return; }
    _pairData = d;
    var box = document.getElementById('pairBox');
    document.getElementById('pairCodeTxt').textContent = d.code || '';
    document.getElementById('pairLinkTxt').textContent = d.pair_url || '';
    var expMin = Math.max(1, Math.round(Number(d.ttl_sec || 600) / 60));
    document.getElementById('pairExpTxt').textContent = 'Válido por ' + expMin + ' min • uso único';
    var qrBox = document.getElementById('pairQr');
    try {
      if (typeof qrcode === 'function' && qrBox) {
        var qr = qrcode(0, 'M');
        qr.addData(String(d.pair_url || ''));
        qr.make();
        qrBox.innerHTML = qr.createSvgTag({cellSize: 4, margin: 1, scalable: true});
      } else if (qrBox) {
        qrBox.style.display = 'none';
      }
    } catch (eqr) { if (qrBox) qrBox.style.display = 'none'; }
    if (box) box.style.display = 'flex';
    toast('Código de pareamento gerado');
  }).catch(function(){ if (btn) btn.disabled = false; toast('Falha de rede'); });
}
function copyPairCode() {
  if (!_pairData || !_pairData.code) return;
  copySimple(_pairData.code, 'Código copiado');
}
function copyPairLink() {
  if (!_pairData || !_pairData.pair_url) return;
  copySimple(_pairData.pair_url, 'Link copiado');
}
function copySimple(text, okMsg) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function(){ toast(okMsg); }, function(){ prompt('Copie:', text); });
      return;
    }
  } catch (e) {}
  prompt('Copie:', text);
}
function startVoice(inpId, which) {
  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { toast('Busca por voz indisponível neste navegador'); return; }
  var btnId = (which === 'music') ? 'btnVoiceMusic' : 'btnVoiceControl';
  var btn = document.getElementById(btnId);
  var rec = new SR();
  rec.lang = 'pt-BR';
  rec.interimResults = false;
  if (btn) btn.className = 'mic-btn listening';
  rec.onresult = function(ev) {
    var txt = (ev.results && ev.results[0] && ev.results[0][0]) ? ev.results[0][0].transcript : '';
    var inp = document.getElementById(inpId);
    if (inp && txt) { inp.value = txt; runSearch(which); }
  };
  rec.onerror = function() { toast('Não foi possível captar a voz'); };
  rec.onend = function() { if (btn) btn.className = 'mic-btn'; };
  try { rec.start(); } catch (e) { if (btn) btn.className = 'mic-btn'; }
}
function uploadPhoneMusic(inp) {
  var f = inp && inp.files && inp.files[0];
  if (!f) return;
  var fd = new FormData();
  fd.append('file', f);
  fd.append('target', _targetId);
  if (_scopeAll) fd.append('scope', 'all');
  toast('Enviando "' + f.name + '" para a TV...');
  fetch('/api/remote/upload-music', { method: 'POST', body: fd })
    .then(function(r){ return r.json(); })
    .then(function(res){
      if (res && res.ok) toast('Tocando "' + res.track.title + '" na TV!');
      else toast((res && res.error) || 'Falha ao enviar áudio');
      inp.value = '';
      setTimeout(refreshRemoteState, 400);
    }).catch(function(){ toast('Erro no envio do áudio'); inp.value = ''; });
}
function loadServerPane() {
  fetch('/api/system/status').then(function(r){ return r.json(); }).then(function(s){
    if (!s) return;
    document.getElementById('srvTitle').textContent = 'Servidor MeuTV (' + (s.env_mode || 'proxy').toUpperCase() + ')';
    document.getElementById('srvSub').textContent = (s.lan_ip || '--') + ':7833 • Python ' + (s.python_version || '');
    document.getElementById('srvEnv').textContent = (s.env_mode || '--').toUpperCase();
    var mem = s.memory || {};
    document.getElementById('srvRam').textContent = mem.used_mb ? (mem.used_mb + ' MB') : '--';
    document.getElementById('srvUp').textContent = fmtClock(s.uptime_s || s.uptime_sec || 0);
    var g = s.git || {};
    var caps = s.capabilities || {};
    var upd = s.update_state || {};
    var gEl = document.getElementById('svcGit');
    if (gEl) gEl.textContent = g.available ? ((g.branch || 'main') + ' @ ' + (g.commit || '?')) : 'Docker';
    var gRow = document.getElementById('mobGitRow');
    if (gRow) gRow.style.display = caps.can_git ? 'grid' : 'none';
    var rbB = document.getElementById('mobGitRbBtn');
    if (rbB) {
      rbB.style.display = caps.can_rollback ? 'block' : 'none';
      if (upd.prev_short) rbB.textContent = 'Voltar ' + upd.prev_short;
    }
  }).catch(function(){});
  fetch('/api/iptv/cleanup').then(function(r){ return r.json(); }).then(function(c){
    var hh = (c && c.host_health) || {};
    var hEl = document.getElementById('svcHosts');
    if (hEl) hEl.textContent = (hh.ok || 0) + ' OK / ' + (hh.bad || 0) + ' OFF';
  }).catch(function(){});
  fetch('/api/iptv/review-slow').then(function(r){ return r.json(); }).then(function(r){
    var rv = (r && r.reviewer) || {};
    var el = document.getElementById('svcRev');
    if (el) {
      el.className = 'mono-badge' + (rv.service_online ? '' : ' muted');
      el.textContent = rv.service_online ? 'ONLINE' : 'STANDBY';
    }
  }).catch(function(){});
  fetch('/api/system/logs?kind=proxy&lines=15').then(function(r){ return r.json(); }).then(function(d){
    var box = document.getElementById('srvLogsBox');
    if (box) box.textContent = (d && d.lines && d.lines.length) ? d.lines.slice(-12).join('\n') : 'Sem logs recentes no arquivo.';
  }).catch(function(){});
}
function mobServerCleanup() {
  var lbl = document.getElementById('mobSyncLbl');
  if (lbl) lbl.textContent = 'Verificando servidores...';
  fetch('/api/iptv/cleanup', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({mode:'scan'}) })
    .then(function(){ toast('Varredura de servidores iniciada!'); setTimeout(function(){ if (lbl) lbl.textContent = 'Verificar Servidores & Offline'; loadServerPane(); }, 2500); })
    .catch(function(){ if (lbl) lbl.textContent = 'Verificar Servidores & Offline'; });
}
function mobServerSync() {
  fetch('/api/iptv/sync', { method:'POST', headers:{'Content-Type':'application/json'}, body:'{}' })
    .then(function(){ toast('Sincronização de listas iniciada!'); setTimeout(loadServerPane, 2000); })
    .catch(function(){ toast('Erro ao sincronizar'); });
}
function mobGitUpdate() {
  var btn = document.getElementById('mobGitUpdBtn');
  if (btn) btn.disabled = true;
  toast('Baixando atualização e validando...');
  fetch('/api/system/action', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({action:'git_update_restart'}) })
    .then(function(r){ return r.json().then(function(d){ return {ok: r.ok, d: d}; }); })
    .then(function(res){
      if (btn) btn.disabled = false;
      var d = res.d || {};
      if (!res.ok || d.ok === false) { toast(d.error || 'Falha na atualização'); return; }
      toast(d.restarting ? 'Atualizado! Reiniciando proxy...' : (d.up_to_date ? 'Já atualizado!' : 'Atualizado (reinicie o container)!'));
      setTimeout(loadServerPane, d.restarting ? 3000 : 800);
    }).catch(function(){ if (btn) btn.disabled = false; toast('Erro ao atualizar'); });
}
function mobGitRollback() {
  if (!confirm('Reverter para a versão anterior e reiniciar?')) return;
  fetch('/api/system/action', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({action:'git_rollback'}) })
    .then(function(r){ return r.json().then(function(d){ return {ok: r.ok, d: d}; }); })
    .then(function(res){
      var d = res.d || {};
      if (!res.ok || d.ok === false) { toast(d.error || 'Falha no rollback'); return; }
      toast('Rollback concluído!' + (d.restarting ? ' Reiniciando...' : ''));
      setTimeout(loadServerPane, d.restarting ? 3000 : 800);
    }).catch(function(){ toast('Erro no rollback'); });
}

refreshRemoteState();
loadDevices();
loadMobileFilterFacets();
setInterval(function(){
  refreshRemoteState();
  if (_pane === 'server') loadServerPane();
  if (_pane === 'devices') loadDevices();
}, 2500);
</script>
</body>
</html>
"""
