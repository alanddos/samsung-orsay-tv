"""Per-device remote control state, command queue, and mobile audio upload helpers."""
from __future__ import annotations

from collections import deque
import hashlib
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple

from core import device_scope, iptv_profile
from core.channel_health import stream_tracker

_LOCK = threading.RLock()
_DEVICE_STATES: Dict[str, Dict[str, Any]] = {}
_CMD_SEQ: Dict[str, int] = {}
_CMD_QUEUES: Dict[str, Deque[Dict[str, Any]]] = {}
_OFFLOAD_WATCH_LAST: Dict[str, Tuple[str, float, bool]] = {}

_CMD_TTL_SEC = 25.0
_STATE_TTL_SEC = 90.0
_MAX_QUEUE_LEN = 30
_MAX_AUDIO_BYTES = 32 * 1024 * 1024
_ALLOWED_AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus"}
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _uploads_dir() -> Path:
    root = Path(os.environ.get("CACHE_DIR", "/app/cache"))
    return root / "remote_uploads"


def update_heartbeat(
    device_id: str,
    payload: Dict[str, Any],
    account_name: str = "",
    account_id: str = "",
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Store latest player/screen snapshot pushed by TV or Web client."""
    dev_id = device_scope.normalize_device_id(device_id, device_scope.DEFAULT_DEVICE_ID)
    now = float(now if now is not None else time.time())
    playing = payload.get("playing") if isinstance(payload.get("playing"), dict) else {}
    clean_playing: Dict[str, Any] = {}
    if payload.get("is_playing") or playing.get("title"):
        clean_playing = {
            "title": str(playing.get("title") or payload.get("title") or "")[:140],
            "subtitle": str(playing.get("subtitle") or payload.get("subtitle") or "")[:120],
            "group": str(playing.get("group") or "")[:80],
            "badge": str(playing.get("badge") or "")[:32],
            "kind": str(playing.get("kind") or "iptv")[:24],
            "url": str(playing.get("url") or "")[:1000],
            "cid": str(playing.get("cid") or "")[:40],
            "logo": str(playing.get("logo") or "")[:500],
            "quality": str(playing.get("quality") or "")[:16],
            "paused": bool(playing.get("paused", False)),
            "is_live": bool(playing.get("is_live", False)),
            "is_series": bool(playing.get("is_series", False)),
            "is_favorite": bool(playing.get("is_favorite", False)),
            "pos_sec": int(max(0, float(playing.get("pos_sec") or 0))),
            "dur_sec": int(max(0, float(playing.get("dur_sec") or 0))),
            "volume": int(max(0, min(100, int(playing.get("volume") if playing.get("volume") is not None else 100)))),
            "muted": bool(playing.get("muted", False)),
            "cast_mode": bool(playing.get("cast_mode", False)),
            "offload": bool(playing.get("offload", False)),
        }
    snap = {
        "device_id": dev_id,
        "account_id": str(account_id or "")[:60],
        "account_name": str(account_name or "")[:60],
        "client": str(payload.get("client") or ("tv" if dev_id.startswith("tv-") else "web"))[:20],
        "view": str(payload.get("view") or "browse")[:24],
        "screen": str(payload.get("screen") or "home")[:24],
        "is_playing": bool(clean_playing),
        "playing": clean_playing,
        "updated_at": now,
    }
    with _LOCK:
        _DEVICE_STATES[dev_id] = snap
    if clean_playing.get("title"):
        stream_tracker.touch_viewer(
            dev_id,
            account_id=account_id or "",
            account_name=account_name or "",
            device_id=dev_id,
            client=snap["client"],
            title=clean_playing["title"],
            kind=clean_playing.get("kind") or "iptv",
            group=clean_playing.get("group") or "",
            url=clean_playing.get("url") or "",
            cid=clean_playing.get("cid") or "",
            state="paused" if clean_playing.get("paused") else "playing",
            pos_sec=clean_playing.get("pos_sec") or 0,
            dur_sec=clean_playing.get("dur_sec") or 0,
        )
    elif payload.get("view") == "browse":
        stream_tracker.clear_viewer(device_id=dev_id)
    _credit_offload_watch(dev_id, account_id, clean_playing, now)
    return snap


def _credit_offload_watch(
    dev_id: str,
    account_id: str,
    playing: Dict[str, Any],
    now: Optional[float] = None,
) -> float:
    """Credit watch history from heartbeats when client streams directly without /stream.ts."""
    ts = float(now if now is not None else time.time())
    url = str(playing.get("url") or "").strip() if isinstance(playing, dict) else ""
    if (
        not playing
        or not playing.get("offload")
        or playing.get("paused")
        or playing.get("cast_mode")
        or not url
    ):
        with _LOCK:
            _OFFLOAD_WATCH_LAST.pop(dev_id, None)
        return 0.0
    delta = 0.0
    new_session = False
    with _LOCK:
        prev = _OFFLOAD_WATCH_LAST.get(dev_id)
        if prev and prev[0] == url and (ts - prev[1]) <= 45.0:
            elapsed = ts - prev[1]
            if elapsed >= 1.0:
                if prev[2]:
                    delta = elapsed
                    _OFFLOAD_WATCH_LAST[dev_id] = (url, ts, True)
                elif elapsed >= iptv_profile.MIN_WATCH_SESSION_SEC:
                    delta = elapsed
                    new_session = True
                    _OFFLOAD_WATCH_LAST[dev_id] = (url, ts, True)
        else:
            _OFFLOAD_WATCH_LAST[dev_id] = (url, ts, False)
    if delta >= 1.0:
        profile_id = f"acct_{account_id}" if account_id else dev_id
        try:
            iptv_profile.record_iptv_watch(
                url,
                delta,
                name=playing.get("title") or "",
                group=playing.get("group") or "",
                logo=playing.get("logo") or "",
                new_session=new_session,
                device_id=profile_id,
            )
        except Exception:
            return 0.0
    return delta


def get_device_state(device_id: str) -> Optional[Dict[str, Any]]:
    dev_id = device_scope.normalize_device_id(device_id, device_scope.DEFAULT_DEVICE_ID)
    now = time.time()
    with _LOCK:
        snap = _DEVICE_STATES.get(dev_id)
        if not snap or (now - float(snap.get("updated_at") or 0)) > _STATE_TTL_SEC:
            return None
        return dict(snap)


def enqueue_command(target_device_id: str, cmd: Dict[str, Any]) -> Dict[str, Any]:
    """Append a command to a device's pending delivery queue."""
    dev_id = device_scope.normalize_device_id(target_device_id, device_scope.DEFAULT_DEVICE_ID)
    now = time.time()
    with _LOCK:
        seq = _CMD_SEQ.get(dev_id, 0) + 1
        _CMD_SEQ[dev_id] = seq
        q = _CMD_QUEUES.setdefault(dev_id, deque(maxlen=_MAX_QUEUE_LEN))
        while q and (now - float(q[0].get("ts") or 0)) > _CMD_TTL_SEC:
            q.popleft()
        entry = {
            "seq": seq,
            "ts": now,
            **cmd,
        }
        q.append(entry)
        return dict(entry)


def poll_commands(device_id: str, ack_seq: int = 0) -> Tuple[List[Dict[str, Any]], int]:
    """Acknowledge delivered commands <= ack_seq and return pending commands for device."""
    dev_id = device_scope.normalize_device_id(device_id, device_scope.DEFAULT_DEVICE_ID)
    now = time.time()
    with _LOCK:
        q = _CMD_QUEUES.get(dev_id)
        if not q:
            return [], _CMD_SEQ.get(dev_id, 0)
        while q and (
            int(q[0].get("seq") or 0) <= int(ack_seq or 0)
            or (now - float(q[0].get("ts") or 0)) > _CMD_TTL_SEC
        ):
            q.popleft()
        return [dict(item) for item in q], _CMD_SEQ.get(dev_id, 0)


def resolve_targets(
    preferred_target: str = "",
    account_id: str = "",
    allowed_device_ids: Optional[Any] = None,
    include_all: bool = False,
) -> Tuple[List[Dict[str, Any]], str]:
    """Build target device list (TVs & active players first) scoped by account unless include_all=True."""
    now = time.time()
    acct_filter = "" if include_all else str(account_id or "").strip()
    allowed_ids = {str(x).strip() for x in (allowed_device_ids or []) if str(x).strip()}
    devices = {d["id"]: dict(d) for d in device_scope.list_devices() if d.get("id")}
    viewers_by_dev: Dict[str, Dict[str, Any]] = {}
    for v in stream_tracker.get_active_viewers():
        did = str(v.get("device_id") or "").strip()
        if did and did not in viewers_by_dev:
            viewers_by_dev[did] = v

    with _LOCK:
        snaps = {
            k: dict(v)
            for k, v in _DEVICE_STATES.items()
            if (now - float(v.get("updated_at") or 0)) <= _STATE_TTL_SEC
        }

    all_ids = set(devices.keys()) | set(viewers_by_dev.keys()) | set(snaps.keys())
    targets: List[Dict[str, Any]] = []
    for did in all_ids:
        if did == device_scope.DEFAULT_DEVICE_ID and len(all_ids) > 1:
            # Hide legacy default scope when real device IDs exist unless actively streaming
            if did not in viewers_by_dev and did not in snaps:
                continue
        d = devices.get(did) or {}
        snap = snaps.get(did) or {}
        vw = viewers_by_dev.get(did) or {}
        dev_acct_id = str(snap.get("account_id") or vw.get("account_id") or d.get("account_id") or "").strip()
        if acct_filter:
            if dev_acct_id:
                if dev_acct_id != acct_filter:
                    continue
            elif did not in allowed_ids:
                continue
        client = str(snap.get("client") or vw.get("client") or d.get("client") or ("tv" if did.startswith("tv-") else "web"))
        online = bool(d.get("online") or snap or vw)
        playing = dict(snap.get("playing") or {})
        if not playing and vw.get("title"):
            playing = {
                "title": vw.get("title") or "",
                "subtitle": vw.get("group") or "",
                "group": vw.get("group") or "",
                "badge": "AO VIVO" if (vw.get("kind") or "iptv") == "iptv" else str(vw.get("kind") or "").upper(),
                "kind": vw.get("kind") or "iptv",
                "cid": vw.get("cid") or "",
                "paused": vw.get("state") == "paused",
                "is_live": (vw.get("kind") or "iptv") == "iptv",
                "pos_sec": int(vw.get("pos_sec") or 0),
                "dur_sec": int(vw.get("dur_sec") or 0),
                "kbps": float(vw.get("kbps") or 0.0),
            }
        elif playing and vw.get("kbps"):
            playing["kbps"] = float(vw.get("kbps") or 0.0)
        is_playing = bool(playing.get("title"))
        last_seen = max(
            int(d.get("last_seen") or 0),
            int(snap.get("updated_at") or 0),
            int(vw.get("last_seen") or 0),
        )
        targets.append({
            "id": did,
            "name": str(d.get("name") or ("TV Samsung" if client == "tv" else did)),
            "client": client,
            "account_id": dev_acct_id,
            "account_name": str(snap.get("account_name") or vw.get("account_name") or d.get("account_name") or ""),
            "online": online,
            "view": str(snap.get("view") or ("player" if is_playing else "browse")),
            "screen": str(snap.get("screen") or "home"),
            "is_playing": is_playing,
            "playing": playing,
            "last_seen": last_seen,
        })

    def _sort_key(t: Dict[str, Any]) -> Tuple[int, int, int, int, str]:
        is_tv = 1 if (t.get("client") == "tv" or str(t.get("id") or "").startswith("tv-")) else 0
        return (
            0 if t.get("is_playing") else 1,
            0 if t.get("online") else 1,
            0 if is_tv else 1,
            -int(t.get("last_seen") or 0),
            str(t.get("id") or ""),
        )

    targets.sort(key=_sort_key)
    pref = str(preferred_target or "").strip()
    active_id = ""
    if pref and any(t["id"] == pref for t in targets):
        active_id = pref
    elif targets:
        active_id = targets[0]["id"]
    elif pref and not acct_filter:
        active_id = device_scope.normalize_device_id(pref, device_scope.DEFAULT_DEVICE_ID)
    return targets, active_id


def forget_device(device_id: str) -> bool:
    """Drop heartbeat snapshot and pending commands for a removed device."""
    dev_id = device_scope.normalize_device_id(device_id, device_scope.DEFAULT_DEVICE_ID)
    if dev_id == device_scope.DEFAULT_DEVICE_ID:
        return False
    removed = False
    with _LOCK:
        removed = _DEVICE_STATES.pop(dev_id, None) is not None
        removed = (_CMD_QUEUES.pop(dev_id, None) is not None) or removed
        _CMD_SEQ.pop(dev_id, None)
        _OFFLOAD_WATCH_LAST.pop(dev_id, None)
    try:
        stream_tracker.clear_viewer(device_id=dev_id)
    except Exception:
        pass
    return removed


def save_uploaded_audio(filename: str, data: bytes) -> Dict[str, Any]:
    """Validate and save an uploaded audio file for playback on the TV."""
    if not data:
        raise ValueError("Arquivo vazio.")
    if len(data) > _MAX_AUDIO_BYTES:
        raise ValueError("Arquivo excede o limite de 32 MB.")
    raw_name = Path(filename or "musica.mp3").name
    ext = Path(raw_name).suffix.lower()
    if ext not in _ALLOWED_AUDIO_EXTS:
        raise ValueError("Formato nao suportado. Use MP3, M4A, AAC, WAV, FLAC ou OGG.")
    stem = _SAFE_NAME_RE.sub("_", Path(raw_name).stem).strip("._") or "faixa"
    digest = hashlib.sha1(data[:65536] + str(len(data)).encode("ascii")).hexdigest()[:10]
    stored_name = f"{stem[:48]}_{digest}{ext}"
    up_dir = _uploads_dir()
    up_dir.mkdir(parents=True, exist_ok=True)
    target = (up_dir / stored_name).resolve()
    target.relative_to(up_dir.resolve())
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    display_title = Path(raw_name).stem.replace("_", " ").strip() or stem
    return {
        "filename": stored_name,
        "title": display_title[:120],
        "size": len(data),
        "media_path": f"/remote_media/{stored_name}",
    }


def resolve_uploaded_audio(filename: str) -> Optional[Path]:
    """Safely resolve an uploaded audio file inside remote_uploads."""
    clean = Path(filename or "").name
    if not clean or clean != filename:
        return None
    up_dir = _uploads_dir().resolve()
    target = (up_dir / clean).resolve()
    try:
        target.relative_to(up_dir)
    except ValueError:
        return None
    if not target.is_file():
        return None
    return target
