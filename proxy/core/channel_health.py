"""Channel health qualification, auto-cleanup, IPTV event versioning, and live stream metrics."""
import base64
import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.sanitize import is_safe_remote_url, safe_urlopen

CACHE_ROOT = Path(os.environ.get("CACHE_DIR", "/app/cache"))
HEALTH_FILE = CACHE_ROOT / "channel_health.json"

_RES_RE = re.compile(r"\b(2160p|4k|uhd|1080p|1080i|720p|576p|576i|480p|404p|360p|240p|fhd|hd|sd)\b", re.I)
_CATEGORY_SPLIT_RE = re.compile(r"[;,/|]+")
_MULTI_SPACE_RE = re.compile(r"\s+")

_NET_CHECK = {"ts": 0.0, "ok": True}


def _local_network_ok() -> bool:
    """Check the PC/container internet before blaming IPTV providers.

    A missing IPv4 default route made every probe fail once and the cleanup
    marked the whole catalog offline. This guard aborts the pass instead.
    """
    now = time.time()
    if (now - float(_NET_CHECK["ts"])) < 30.0:
        return bool(_NET_CHECK["ok"])
    ok = False
    for host, port in (
        ("1.1.1.1", 53),
        ("8.8.8.8", 53),
        ("208.67.222.222", 53),
    ):
        try:
            with socket.create_connection((host, port), timeout=3.0):
                ok = True
                break
        except Exception:
            continue
    _NET_CHECK["ts"] = now
    _NET_CHECK["ok"] = ok
    return ok

CATEGORY_MAP = {
    "sports": "Esportes",
    "esportes": "Esportes",
    "outdoor": "Esportes",
    "movies": "Filmes",
    "filmes": "Filmes",
    "cinema": "Filmes",
    "series": "Series",
    "novelas": "Novelas",
    "news": "Noticias",
    "noticias": "Noticias",
    "kids": "Infantil",
    "infantil": "Infantil",
    "animation": "Infantil",
    "family": "Infantil",
    "entertainment": "Entretenimento",
    "entretenimento": "Entretenimento",
    "variedades": "Entretenimento",
    "comedy": "Entretenimento",
    "music": "Musica",
    "musica": "Musica",
    "religious": "Religioso",
    "religioso": "Religioso",
    "documentary": "Documentarios",
    "documentarios": "Documentarios",
    "education": "Educacao",
    "culture": "Educacao",
    "public": "Educacao",
    "legislative": "Educacao",
    "general": "Abertos/Geral",
    "geral": "Abertos/Geral",
    "classic": "Filmes",
    "lifestyle": "Entretenimento",
    "cooking": "Entretenimento",
    "travel": "Documentarios",
    "auto": "Documentarios",
    "shop": "Outros",
    "undefined": "Outros",
}


_HOST_LOCKS_GUARD = threading.Lock()
_HOST_LOCKS: Dict[str, threading.Lock] = {}


def viewers_active() -> bool:
    """True when a real viewer is streaming (previews never count)."""
    try:
        from routes.stream import active_viewer_count  # local import avoids cycles

        return int(active_viewer_count() or 0) > 0
    except Exception:
        return False


def get_host_lock(url: str) -> threading.Lock:
    """Return a shared lock per upstream host:port to respect 1-session IPTV panels."""
    netloc = urllib.parse.urlsplit(url).netloc.lower() or "default"
    with _HOST_LOCKS_GUARD:
        lk = _HOST_LOCKS.get(netloc)
        if lk is None:
            lk = threading.Lock()
            _HOST_LOCKS[netloc] = lk
        return lk


def channel_id_for_url(url: str) -> str:
    """Stable short identifier for a stream URL."""
    return hashlib.sha1((url or "").encode("utf-8", errors="ignore")).hexdigest()[:16]


def normalize_category(raw_group: str) -> str:
    """Map raw M3U group-title values while preserving film/series subgenres."""
    if not raw_group:
        return "Outros"
    clean_raw = "".join(ch for ch in str(raw_group) if ord(ch) <= 0x024F)
    clean_raw = _MULTI_SPACE_RE.sub(" ", clean_raw).strip(" -/|:*")
    if not clean_raw:
        return "Outros"
    has_semicolon = ";" in str(raw_group)
    parts = [p.strip().lower() for p in _CATEGORY_SPLIT_RE.split(clean_raw) if p.strip()]
    if has_semicolon or len(parts) <= 1:
        for token in parts:
            if token in CATEGORY_MAP:
                return CATEGORY_MAP[token]
        if has_semicolon:
            for token in parts:
                for key, label in CATEGORY_MAP.items():
                    if key in token:
                        return label
    # Preserve compound Portuguese/custom group titles (e.g. "FILMES / AÇÃO",
    # "Filmes | ADULTOS") after stripping unsupported emojis and prefixes.
    first = clean_raw.split(";")[0].strip()
    clean = re.sub(r"^canais\s*:\s*", "", first, flags=re.I)
    clean = _MULTI_SPACE_RE.sub(" ", clean).strip(" -/|:*")
    if not clean:
        return "Outros"
    if len(clean) > 32:
        clean = clean[:32].strip(" -/|:*")
    return clean or "Outros"


def parse_quality_from_name(name: str, probed_height: int = 0, raw_group: str = "") -> Tuple[str, int]:
    """Infer stream quality badge and numeric height from probed metadata, title, or group."""
    if probed_height >= 1000:
        return "1080p", probed_height
    if probed_height >= 680:
        return "720p", probed_height
    if probed_height >= 450:
        return "480p", probed_height
    if probed_height > 0:
        return "SD", probed_height

    m = _RES_RE.search(name or "")
    if not m and raw_group:
        m = _RES_RE.search(raw_group)
    if not m:
        return "Auto", 0
    tag = m.group(1).lower()
    if tag in ("2160p", "4k", "uhd"):
        return "4K", 2160
    if tag in ("1080p", "1080i", "fhd"):
        return "1080p", 1080
    if tag in ("720p", "hd"):
        return "720p", 720
    if tag in ("576p", "576i", "480p"):
        return "480p", 480
    return "SD", 360


class LiveStreamTracker:
    """Thread-safe tracker measuring proxy->TV bitrate, TTFB, and preroll buffer."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counter = 0
        self._streams: Dict[int, Dict[str, Any]] = {}
        self._latest_id: Optional[int] = None
        self._last_offline: Dict[str, Any] = {}
        self._last_offline_by_cid: Dict[str, Dict[str, Any]] = {}
        self._viewers: Dict[str, Dict[str, Any]] = {}

    def begin_stream(
        self,
        title: str,
        kind: str,
        url: str = "",
        account_id: str = "",
        account_name: str = "",
        device_id: str = "",
        client: str = "",
        group: str = "",
    ) -> int:
        now = time.time()
        with self._lock:
            self._counter += 1
            sid = self._counter
            cid = channel_id_for_url(url) if url else ""
            if cid:
                self._last_offline_by_cid.pop(cid, None)
            if self._last_offline.get("cid") == cid:
                self._last_offline = {}
            self._streams[sid] = {
                "id": sid,
                "cid": cid,
                "title": title or kind.upper(),
                "kind": kind,
                "url": url,
                "group": group or "",
                "account_id": account_id or "",
                "account_name": account_name or "",
                "device_id": device_id or "",
                "client": client or "",
                "state": "connecting",
                "start_ts": now,
                "first_byte_ts": None,
                "last_ts": now,
                "ttfb_ms": 0,
                "bytes_sent": 0,
                "stalls": 0,
                "samples": [],  # list of (ts, bytes)
                "kbps": 0.0,
            }
            self._latest_id = sid
            return sid

    def touch_viewer(
        self,
        viewer_key: str,
        *,
        account_id: str = "",
        account_name: str = "",
        device_id: str = "",
        client: str = "",
        title: str = "",
        kind: str = "iptv",
        group: str = "",
        url: str = "",
        cid: str = "",
        state: str = "playing",
        pos_sec: int = 0,
        dur_sec: int = 0,
    ) -> None:
        key = str(viewer_key or device_id or account_id or "").strip()[:96]
        if not key or not title:
            return
        now = time.time()
        with self._lock:
            prev = self._viewers.get(key)
            started_at = prev.get("started_at", now) if (isinstance(prev, dict) and prev.get("title") == title) else now
            self._viewers[key] = {
                "key": key,
                "account_id": account_id or "",
                "account_name": account_name or "",
                "device_id": device_id or "",
                "client": client or "",
                "title": str(title)[:120],
                "kind": kind or "iptv",
                "group": str(group or "")[:60],
                "cid": cid or (channel_id_for_url(url) if url else ""),
                "state": state or "playing",
                "pos_sec": int(max(0, pos_sec)),
                "dur_sec": int(max(0, dur_sec)),
                "started_at": started_at,
                "last_seen": now,
            }

    def clear_viewer(self, device_id: str = "", account_id: str = "") -> None:
        dev = str(device_id or "").strip()
        acct = str(account_id or "").strip()
        with self._lock:
            for k in list(self._viewers.keys()):
                v = self._viewers[k]
                if (dev and v.get("device_id") == dev) or (dev and k == dev) or (acct and v.get("account_id") == acct and not dev):
                    del self._viewers[k]

    def get_active_viewers(self, ttl_sec: float = 75.0) -> List[Dict[str, Any]]:
        now = time.time()
        out: List[Dict[str, Any]] = []
        seen_keys = set()
        with self._lock:
            for k in list(self._viewers.keys()):
                if (now - float(self._viewers[k].get("last_seen") or 0)) > ttl_sec:
                    del self._viewers[k]
            # Shared relays are registered anonymously at the stream level while
            # each real client also reports a viewer/heartbeat entry. Avoid showing
            # the same playback twice (an anonymous "Dispositivo" row next to the
            # account row) when a tracked viewer already covers that channel.
            tracked_cids = set()
            tracked_titles = set()
            for vw in self._viewers.values():
                v_cid = str(vw.get("cid") or "").strip()
                if v_cid:
                    tracked_cids.add(v_cid)
                v_title = str(vw.get("title") or "").strip().casefold()
                if v_title:
                    tracked_titles.add(v_title)
            for st in self._streams.values():
                if (now - float(st.get("last_ts") or 0)) > 20.0:
                    continue
                acct = st.get("account_id") or ""
                dev = st.get("device_id") or ""
                st_cid = str(st.get("cid") or "").strip()
                st_title = str(st.get("title") or "").strip().casefold()
                key = dev or acct or f"stream:{st['id']}"
                if acct or dev:
                    seen_keys.add((acct, dev))
                elif (st_cid and st_cid in tracked_cids) or (st_title and st_title in tracked_titles):
                    continue
                out.append({
                    "key": key,
                    "account_id": acct,
                    "account_name": st.get("account_name") or "",
                    "device_id": dev,
                    "client": st.get("client") or "",
                    "title": st.get("title") or "",
                    "kind": st.get("kind") or "iptv",
                    "group": st.get("group") or "",
                    "cid": st.get("cid") or "",
                    "state": st.get("state") or "streaming",
                    "kbps": round(float(st.get("kbps") or 0.0), 1),
                    "elapsed_s": int(max(0.0, now - float(st.get("start_ts") or now))),
                    "last_seen": int(st.get("last_ts") or now),
                    "live_stream": True,
                })
            for v in self._viewers.values():
                pair = (v.get("account_id") or "", v.get("device_id") or "")
                if pair in seen_keys and pair != ("", ""):
                    continue
                out.append({
                    "key": v.get("key") or "",
                    "account_id": v.get("account_id") or "",
                    "account_name": v.get("account_name") or "",
                    "device_id": v.get("device_id") or "",
                    "client": v.get("client") or "",
                    "title": v.get("title") or "",
                    "kind": v.get("kind") or "vod",
                    "group": v.get("group") or "",
                    "cid": v.get("cid") or "",
                    "state": v.get("state") or "playing",
                    "pos_sec": int(v.get("pos_sec") or 0),
                    "dur_sec": int(v.get("dur_sec") or 0),
                    "elapsed_s": int(max(0.0, now - float(v.get("started_at") or now))),
                    "last_seen": int(v.get("last_seen") or now),
                    "live_stream": False,
                })
        out.sort(key=lambda item: int(item.get("last_seen") or 0), reverse=True)
        return out

    def record_chunk(self, sid: int, nbytes: int) -> None:
        if nbytes <= 0:
            return
        now = time.time()
        with self._lock:
            st = self._streams.get(sid)
            if not st:
                return
            if st["first_byte_ts"] is None:
                st["first_byte_ts"] = now
                st["ttfb_ms"] = int((now - st["start_ts"]) * 1000)
            elif (now - st["last_ts"]) > 2.5:
                st["stalls"] += 1
            st["state"] = "streaming"
            st["bytes_sent"] += nbytes
            st["last_ts"] = now
            samples = st["samples"]
            samples.append((now, nbytes))
            cutoff = now - 2.5
            while samples and samples[0][0] < cutoff:
                samples.pop(0)
            if len(samples) >= 2:
                span = max(0.25, samples[-1][0] - samples[0][0])
                total_b = sum(b for _, b in samples[1:])
                st["kbps"] = round((total_b * 8.0) / span / 1000.0, 1)
            else:
                span = max(0.25, now - st["start_ts"])
                st["kbps"] = round((st["bytes_sent"] * 8.0) / span / 1000.0, 1)

    def end_stream(self, sid: int) -> Dict[str, Any]:
        with self._lock:
            st = self._streams.pop(sid, None)
            if self._latest_id == sid:
                self._latest_id = max(self._streams.keys()) if self._streams else None
            if not st:
                return {}
            elapsed = max(0.1, time.time() - st["start_ts"])
            avg_kbps = round((st["bytes_sent"] * 8.0) / elapsed / 1000.0, 1) if st["bytes_sent"] > 0 else 0.0
            return {
                "cid": st.get("cid") or "",
                "url": st["url"],
                "kind": st["kind"],
                "bytes_sent": st["bytes_sent"],
                "ttfb_ms": st["ttfb_ms"],
                "stalls": st.get("stalls", 0),
                "elapsed_s": round(elapsed, 1),
                "avg_kbps": avg_kbps,
            }

    def mark_offline(self, cid: str = "", url: str = "", reason: str = "") -> None:
        """Record latest failed/offline channel so TV loading panel can fail fast cleanly."""
        target_cid = (cid or (channel_id_for_url(url) if url else "")).strip()
        if not target_cid:
            return
        now = time.time()
        entry = {
            "cid": target_cid,
            "reason": (reason or "Canal sem sinal").strip()[:120],
            "ts": now,
        }
        with self._lock:
            self._last_offline = entry
            self._last_offline_by_cid[target_cid] = entry
            stale = [k for k, v in self._last_offline_by_cid.items() if (now - float(v.get("ts") or 0)) > 15.0]
            for k in stale:
                del self._last_offline_by_cid[k]

    def get_active_stats(self, device_id: str = "") -> Dict[str, Any]:
        now = time.time()
        req_dev = str(device_id or "").strip()
        with self._lock:
            off_cid = ""
            off_reason = ""
            stale = [k for k, v in self._last_offline_by_cid.items() if (now - float(v.get("ts") or 0)) > 8.0]
            for k in stale:
                del self._last_offline_by_cid[k]
            if self._last_offline and (now - float(self._last_offline.get("ts") or 0)) <= 8.0:
                latest_off_cid = self._last_offline.get("cid") or ""
                if latest_off_cid in self._last_offline_by_cid:
                    off_cid = latest_off_cid
                    off_reason = self._last_offline.get("reason") or ""

            st = None
            if req_dev:
                best_sid = -1
                for sid, cand in self._streams.items():
                    if cand.get("device_id") == req_dev and sid > best_sid:
                        best_sid = sid
                        st = cand
                if st is None:
                    viewer = self._viewers.get(req_dev)
                    vcid = (viewer.get("cid") or "") if isinstance(viewer, dict) else ""
                    if vcid:
                        best_sid = -1
                        for sid, cand in self._streams.items():
                            if cand.get("cid") == vcid and sid > best_sid:
                                best_sid = sid
                                st = cand
            elif self._latest_id is not None:
                st = self._streams.get(self._latest_id)
            if not st:
                return {
                    "active": False,
                    "state": "idle",
                    "cid": "",
                    "kbps": 0.0,
                    "mbps": 0.0,
                    "bytes_sent": 0,
                    "kb_sent": 0,
                    "ttfb_ms": 0,
                    "elapsed_s": 0.0,
                    "buffer_pct": 0,
                    "offline_cid": off_cid,
                    "offline_reason": off_reason,
                }
            elapsed = max(0.0, now - st["start_ts"])
            # If no chunk arrived in last 2s during active stream, mark as stalled upstream
            state = st["state"]
            if state == "streaming" and (now - st["last_ts"]) > 2.2:
                state = "stalled"
            # Decay instant kbps if stalled
            kbps = st["kbps"]
            if state == "stalled":
                kbps = 0.0
            bytes_sent = st["bytes_sent"]
            if bytes_sent == 0:
                buf_pct = min(25, int(elapsed * 5))
            else:
                # 384 KB preroll gives TV hardware decoder comfortable GOP+audio start
                buf_pct = min(100, max(25, int((bytes_sent / 393216.0) * 100)))
            st_cid = st.get("cid") or ""
            st_off_entry = self._last_offline_by_cid.get(st_cid) if st_cid else None
            if st_off_entry and (now - float(st_off_entry.get("ts") or 0)) <= 8.0:
                stream_off_cid = st_off_entry.get("cid") or ""
                stream_off_reason = st_off_entry.get("reason") or ""
            else:
                stream_off_cid = ""
                stream_off_reason = ""
            return {
                "active": True,
                "cid": st_cid,
                "title": st["title"],
                "kind": st["kind"],
                "state": state,
                "kbps": kbps,
                "mbps": round(kbps / 1000.0, 2),
                "bytes_sent": bytes_sent,
                "kb_sent": int(bytes_sent / 1024),
                "ttfb_ms": st["ttfb_ms"],
                "stalls": st.get("stalls", 0),
                "elapsed_s": round(elapsed, 1),
                "buffer_pct": buf_pct,
                "offline_cid": stream_off_cid,
                "offline_reason": stream_off_reason,
            }


class ChannelHealthRegistry:
    """Persists channel qualification scores, IPTV update events, and runs auto-cleanup."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._event_cond = threading.Condition(self._lock)
        self._scheduler_started = False
        self._records: Dict[str, Dict[str, Any]] = {}
        self._queued_cleanup: Optional[Tuple[List[Dict[str, str]], bool]] = None
        self._last_save = 0.0
        self._dirty = False
        self._dirty_cids: set = set()
        self._last_auto_run: float = 0.0
        self.iptv_version: int = max(2, int(time.time()))
        self.iptv_event: str = ""
        self.app_version: str = ""
        self.app_event: str = ""
        self._last_app_check: float = 0.0
        self.cleanup_state: Dict[str, Any] = {
            "running": False,
            "checked": 0,
            "total": 0,
            "removed": 0,
            "unstable": 0,
            "last_summary": "",
        }
        self._load()
        # Debounced persistence: playback events can arrive every few seconds,
        # and rewriting a 10k-record JSON file on each one would hurt the TV
        # proxy. Cleanup/reset still force an immediate write.
        threading.Thread(target=self._flush_loop, daemon=True).start()

    def _flush_loop(self) -> None:
        while True:
            time.sleep(15)
            with self._lock:
                if self._dirty:
                    self._save_locked()

    def _load(self) -> None:
        try:
            CACHE_ROOT.mkdir(parents=True, exist_ok=True)
            if HEALTH_FILE.is_file():
                data = json.loads(HEALTH_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._records = data
        except Exception:
            self._records = {}
        # When the SQLite catalog exists it is the source of truth for health.
        # Merge it over the legacy JSON so a migrated catalog keeps its statuses.
        try:
            from core import catalog_db  # local import avoids a circular import

            if catalog_db.catalog_ready():
                db_records = catalog_db.load_health_records()
                for cid, rec in db_records.items():
                    prev = self._records.get(cid) or {}
                    if int(rec.get("reviewed_at") or 0) >= int(prev.get("reviewed_at") or 0):
                        self._records[cid] = rec
        except Exception:
            pass

    def _catalog_ready(self) -> bool:
        try:
            from core import catalog_db  # local import avoids a circular import

            return catalog_db.catalog_ready()
        except Exception:
            return False

    def _save_locked(self) -> None:
        try:
            if self._catalog_ready():
                from core import catalog_db  # local import avoids a circular import

                if self._dirty_cids:
                    records = [
                        self._records[cid]
                        for cid in self._dirty_cids
                        if cid in self._records
                    ]
                    catalog_db.upsert_health_records(records)
                    self._dirty_cids.clear()
            else:
                CACHE_ROOT.mkdir(parents=True, exist_ok=True)
                HEALTH_FILE.write_text(
                    json.dumps(self._records, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
            self._last_save = time.time()
            self._dirty = False
        except Exception:
            pass

    def _mark_dirty_locked(self) -> None:
        """Persist at most once every 10s; the flusher catches the rest."""
        self._dirty = True
        if (time.time() - self._last_save) >= 10.0:
            self._save_locked()

    def _refresh_app_version_locked(self, force: bool = False) -> bool:
        """Check current TV UI bundle version at most every 2s and emit update events on change."""
        now = time.time()
        if not force and self.app_version and (now - self._last_app_check) < 2.0:
            return False
        self._last_app_check = now
        try:
            from core import app_bundle

            ver = app_bundle.current_version()
        except Exception:
            ver = ""
        if not ver:
            return False
        if not self.app_version:
            self.app_version = ver
            return False
        if ver != self.app_version:
            self.app_version = ver
            self.app_event = "Nova versão do app disponível"
            self._event_cond.notify_all()
            return True
        return False

    def bump_app_version(self, version: str = "", reason: str = "Nova versão do app disponível") -> str:
        with self._lock:
            ver = version
            if not ver:
                try:
                    from core import app_bundle

                    ver = app_bundle.current_version()
                except Exception:
                    ver = ""
            if ver:
                self.app_version = ver
            self.app_event = reason
            self._event_cond.notify_all()
            return self.app_version

    def bump_iptv_version(self, reason: str = "") -> int:
        with self._lock:
            self.iptv_version += 1
            self.iptv_event = reason
            self._event_cond.notify_all()
            return self.iptv_version

    def wait_for_event(
        self,
        last_version: int,
        timeout: float = 15.0,
        last_app_version: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Block up to timeout waiting for an IPTV or TV App bundle update for SSE push."""
        deadline = time.time() + max(0.2, float(timeout))
        with self._lock:
            while True:
                self._refresh_app_version_locked()
                iptv_changed = self.iptv_version > last_version
                app_changed = bool(
                    last_app_version is not None
                    and self.app_version
                    and self.app_version != last_app_version
                )
                if iptv_changed or app_changed:
                    return {
                        "iptv_version": self.iptv_version,
                        "iptv_event": self.iptv_event,
                        "app_version": self.app_version,
                        "app_event": self.app_event,
                        "kind": "app_update" if (app_changed and not iptv_changed) else "iptv_update",
                        "cleanup": dict(self.cleanup_state),
                    }
                rem = deadline - time.time()
                if rem <= 0:
                    return None
                self._event_cond.wait(timeout=min(rem, 2.0))

    def get_event_info(self) -> Dict[str, Any]:
        with self._lock:
            self._refresh_app_version_locked()
            return {
                "iptv_version": self.iptv_version,
                "iptv_event": self.iptv_event,
                "app_version": self.app_version,
                "app_event": self.app_event,
            }

    def get_record(self, url: str) -> Dict[str, Any]:
        cid = channel_id_for_url(url)
        with self._lock:
            return dict(self._records.get(cid) or {})

    def record_feedback(
        self,
        url: str = "",
        cid: str = "",
        name: str = "",
        event: str = "ok",
        kbps: float = 0.0,
        ttfb_ms: int = 0,
        height: int = 0,
        notify: bool = True,
    ) -> Dict[str, Any]:
        """Update channel qualification based on live TV playback or slow-reviewer probes."""
        if not cid and url:
            cid = channel_id_for_url(url)
        if not cid:
            return {}

        now = int(time.time())
        with self._lock:
            rec = self._records.get(cid) or {
                "id": cid,
                "url": url,
                "name": name,
                "status": "unknown",
                "ok_plays": 0,
                "stalls": 0,
                "errors": 0,
                "avg_kbps": 0.0,
                "ttfb_ms": 0,
                "height": 0,
                "updated_at": now,
            }
            prev_status = rec.get("status") or "unknown"
            if url:
                rec["url"] = url
            if name:
                rec["name"] = name
            if height > 0:
                rec["height"] = height
            if ttfb_ms > 0:
                prev_t = rec.get("ttfb_ms") or ttfb_ms
                rec["ttfb_ms"] = int((prev_t * 0.6) + (ttfb_ms * 0.4))
            if kbps > 0:
                prev_k = rec.get("avg_kbps") or kbps
                rec["avg_kbps"] = round((prev_k * 0.5) + (kbps * 0.5), 1)

            evt = (event or "").lower()
            changed_visible = False
            if evt == "review_ok":
                # Probed with healthy sustained throughput -> rehabilitate unstable/bad channels
                rec["status"] = "ok"
                rec["stalls"] = 0
                rec["errors"] = 0
                rec["reviewed_at"] = now
                if prev_status in ("unstable", "bad"):
                    rec["recovered_at"] = now
                    changed_visible = True
            elif evt == "review_slow":
                rec["status"] = "unstable"
                rec["reviewed_at"] = now
                changed_visible = prev_status != "unstable"
            elif evt == "review_bad":
                rec["errors"] = int(rec.get("errors", 0)) + 1
                # One bad sample is not enough to hide a channel: providers
                # drop connections randomly. Require two consecutive verdicts.
                if int(rec.get("errors", 0)) >= 2:
                    rec["status"] = "bad"
                rec["reviewed_at"] = now
                changed_visible = prev_status != rec.get("status")
            elif evt == "ok":
                rec["ok_plays"] = int(rec.get("ok_plays", 0)) + 1
                if kbps >= 1200 and (ttfb_ms <= 2800 or ttfb_ms == 0):
                    rec["stalls"] = 0
                    rec["errors"] = 0
                    rec["status"] = "ok"
                elif rec.get("errors", 0) <= rec["ok_plays"]:
                    rec["status"] = "unstable" if rec.get("stalls", 0) > rec["ok_plays"] + 1 else "ok"
                changed_visible = rec.get("status") != prev_status
            elif evt == "stall":
                rec["stalls"] = int(rec.get("stalls", 0)) + 1
                if rec["stalls"] >= 2 and rec["status"] != "bad":
                    rec["status"] = "unstable"
                    if notify:
                        self.iptv_version += 1
                        self.iptv_event = f"{rec.get('name') or 'Canal'} qualificado como lento"
                        changed_visible = True
            elif evt in ("error", "bad", "mark_bad"):
                rec["errors"] = int(rec.get("errors", 0)) + (3 if evt in ("bad", "mark_bad") else 1)
                if evt in ("bad", "mark_bad") or rec["errors"] >= 2:
                    rec["status"] = "bad"
                    if notify:
                        self.iptv_version += 1
                        self.iptv_event = f"{rec.get('name') or 'Canal'} marcado como indisponivel"
                        changed_visible = True

            rec["updated_at"] = now
            self._records[cid] = rec
            self._dirty_cids.add(cid)
            self._mark_dirty_locked()
            if changed_visible or notify:
                self._event_cond.notify_all()
            return dict(rec)

    def notify_iptv_summary(self, summary: str, bump_version: bool = True) -> int:
        with self._lock:
            if bump_version:
                self.iptv_version += 1
            self.iptv_event = summary
            self._event_cond.notify_all()
            return self.iptv_version

    def reset_qualifications(self) -> None:
        with self._lock:
            self._records.clear()
            self._dirty_cids.clear()
            self._save_locked()
            if self._catalog_ready():
                try:
                    from core import catalog_db  # local import avoids a circular import

                    catalog_db.clear_health()
                except Exception:
                    pass
            self.iptv_version += 1
            self.iptv_event = "Qualificacoes resetadas"
            self._event_cond.notify_all()

    def get_summary(self) -> Dict[str, Any]:
        with self._lock:
            ok_c = sum(1 for r in self._records.values() if r.get("status") == "ok")
            uns_c = sum(1 for r in self._records.values() if r.get("status") == "unstable")
            bad_c = sum(1 for r in self._records.values() if r.get("status") == "bad")
            return {
                "ok": ok_c,
                "unstable": uns_c,
                "bad": bad_c,
                "cleanup": dict(self.cleanup_state),
                "iptv_version": self.iptv_version,
            }

    def start_background_cleanup(
        self,
        channels: List[Dict[str, str]],
        probe_resolution: bool = False,
        queue_if_busy: bool = False,
    ) -> bool:
        """Launch non-blocking health/resolution check over channels list."""
        with self._lock:
            if self.cleanup_state["running"]:
                if not queue_if_busy:
                    return False
                # A full-catalog cleanup requested while the automatic pass is
                # running must not be silently dropped. Keep it queued and run
                # it as soon as the current pass ends.
                self._queued_cleanup = (channels, probe_resolution)
                self.cleanup_state["last_summary"] = (
                    "Limpeza atual em andamento; limpeza completa na fila."
                )
                return True
            self.cleanup_state = {
                "running": True,
                "checked": 0,
                "total": len(channels),
                "removed": 0,
                "unstable": 0,
                "last_summary": "Verificando canais em segundo plano...",
            }

        thread = threading.Thread(
            target=self._run_cleanup_worker,
            args=(channels, probe_resolution),
            daemon=True,
        )
        thread.start()
        return True

    def _probe_one_channel(self, ch: Dict[str, str], probe_resolution: bool) -> Tuple[str, str, int, int]:
        """Check HTTP reachability and optional FFprobe video height for one channel."""
        if viewers_active():
            # Do not steal 1-connection IPTV slots while user is actively streaming on TV
            return ("skip", ch["name"], 0, 0)
        url = ch["url"]
        if not is_safe_remote_url(url, schemes=("http", "https", "rtsp")):
            return ("bad", ch["name"], 0, 0)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        t0 = time.time()
        with get_host_lock(url):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"})
                with safe_urlopen(req, timeout=4, context=ctx) as resp:
                    if resp.status != 200:
                        return ("bad", ch["name"], 0, 0)
                    chunk = resp.read(1024)
                    if not chunk:
                        return ("bad", ch["name"], 0, 0)
                    ttfb_ms = int((time.time() - t0) * 1000)
                    height = 0
                    if probe_resolution:
                        try:
                            out = subprocess.check_output(
                                [
                                    "ffprobe", "-v", "error", "-rw_timeout", "4000000",
                                    "-select_streams", "v:0", "-show_entries", "stream=height",
                                    "-of", "csv=p=0", url,
                                ],
                                stderr=subprocess.DEVNULL,
                                timeout=6,
                            ).decode("utf-8", errors="ignore").strip()
                            if out.isdigit():
                                height = int(out)
                        except Exception:
                            pass
                    status = "unstable" if ttfb_ms > 3800 else "ok"
                    return (status, ch["name"], ttfb_ms, height)
            except Exception:
                return ("bad", ch["name"], 0, 0)
            finally:
                time.sleep(0.15)

    def _run_cleanup_worker(self, channels: List[Dict[str, str]], probe_resolution: bool) -> None:
        import concurrent.futures

        def host_key(url: str) -> Tuple[str, int]:
            try:
                p = urllib.parse.urlsplit(url or "")
                scheme = (p.scheme or "http").lower()
                port = p.port or (443 if scheme == "https" else 554 if scheme == "rtsp" else 80)
                return ((p.hostname or "").lower(), int(port))
            except Exception:
                return ("", 0)

        def probe_host(host: str, port: int) -> bool:
            if not host:
                return False
            try:
                with socket.create_connection((host, port), timeout=3.0):
                    return True
            except Exception:
                return False

        def apply_probe(
            ch: Dict[str, str],
            status: str,
            ttfb_ms: int = 0,
            height: int = 0,
            force_bad: bool = False,
        ) -> None:
            url = ch["url"]
            name = ch.get("name", "")
            cid = channel_id_for_url(url)
            with self._lock:
                rec = self._records.get(cid) or {
                    "id": cid,
                    "url": url,
                    "name": name,
                    "ok_plays": 0,
                    "stalls": 0,
                    "errors": 0,
                    "avg_kbps": 0.0,
                    "ttfb_ms": ttfb_ms,
                    "height": 0,
                }
                rec["url"] = url
                rec["name"] = name
                if height > 0:
                    rec["height"] = height
                if ttfb_ms > 0:
                    rec["ttfb_ms"] = ttfb_ms
                # Allow fast healthy cleanup probes to recover unstable channels without errors
                if status == "bad":
                    prev_bad = rec.get("status") == "bad"
                    streak = int(rec.get("fail_streak") or 0) + 1
                    rec["fail_streak"] = streak
                    # A single failed HTTP probe is common on overloaded
                    # panels. Hide only after a second failure so a channel
                    # never disappears because of one random timeout.
                    if force_bad or prev_bad or streak >= 2:
                        rec["status"] = "bad"
                        rec["errors"] = max(1, int(rec.get("errors", 0)))
                        if not prev_bad:
                            self.cleanup_state["removed"] += 1
                    else:
                        rec["status"] = "unknown"
                elif status == "ok":
                    rec["fail_streak"] = 0
                    # A confirmed working stream must clear a previous bad
                    # verdict; otherwise a single outage hides the channel
                    # forever even after the provider recovers.
                    if rec.get("status") in ("bad", "unstable") and (ttfb_ms <= 2500 or ttfb_ms == 0):
                        rec["status"] = "ok"
                        rec["stalls"] = 0
                        rec["errors"] = 0
                    elif rec.get("status") not in ("bad", "unstable"):
                        rec["status"] = "ok"
                elif status == "unstable":
                    rec["fail_streak"] = 0
                    if rec.get("status") not in ("bad", "unstable"):
                        rec["status"] = "unstable"
                        self.cleanup_state["unstable"] += 1
                rec["updated_at"] = int(time.time())
                self._records[cid] = rec
                self._dirty_cids.add(cid)
                self.cleanup_state["checked"] += 1

        def scan_group(group: List[Dict[str, str]]) -> None:
            """Probe one provider sequentially, so 1-connection panels are safe.

            Different providers run in parallel. If a live provider returns a
            long run of dead streams and not a single success, stop spending
            hours on it and hide the remainder: that panel is effectively dead.
            """
            host_ok = 0
            bad_streak = 0
            for idx, ch in enumerate(group):
                if viewers_active():
                    break
                try:
                    status, _name, ttfb_ms, height = self._probe_one_channel(ch, probe_resolution)
                except Exception:
                    status, ttfb_ms, height = ("bad", 0, 0)

                if status == "skip":
                    with self._lock:
                        self.cleanup_state["checked"] += 1
                    continue

                apply_probe(ch, status, ttfb_ms, height)
                if status in ("ok", "unstable"):
                    host_ok += 1
                    bad_streak = 0
                elif status == "bad":
                    bad_streak += 1

                if host_ok == 0 and bad_streak >= 80 and not viewers_active():
                    if not _local_network_ok():
                        # Internet dropped mid-pass; do not condemn the rest
                        # of the provider based on our own network failure.
                        break
                    for rest in group[idx + 1:]:
                        apply_probe(rest, "bad", force_bad=True)
                    break

        try:
            if not _local_network_ok():
                with self._lock:
                    self.cleanup_state["running"] = False
                    self.cleanup_state["last_summary"] = (
                        "Sem internet local; limpeza cancelada sem ocultar canais."
                    )
                    self.iptv_version += 1
                    self.iptv_event = self.cleanup_state["last_summary"]
                    self._event_cond.notify_all()
                return

            # First reject dead providers as a whole. A single unreachable host
            # can own thousands of channels, and probing each one sequentially
            # is what made the old cleanup stop after ~400 entries.
            groups: Dict[Tuple[str, int], List[Dict[str, str]]] = {}
            for ch in channels:
                groups.setdefault(host_key(ch.get("url") or ""), []).append(ch)

            dead_hosts = set()
            host_keys = [k for k in groups.keys() if k[0]]
            if host_keys:
                with concurrent.futures.ThreadPoolExecutor(max_workers=12) as host_ex:
                    host_futs = {host_ex.submit(probe_host, h, p): (h, p) for (h, p) in host_keys}
                    for fut in concurrent.futures.as_completed(host_futs):
                        key = host_futs[fut]
                        try:
                            if not fut.result():
                                dead_hosts.add(key)
                        except Exception:
                            dead_hosts.add(key)

            can_mark_dead = _local_network_ok()
            live_groups: List[List[Dict[str, str]]] = []
            for key, group in groups.items():
                if not key[0]:
                    if not viewers_active():
                        for ch in group:
                            apply_probe(ch, "bad", force_bad=True)
                elif key in dead_hosts:
                    if can_mark_dead and not viewers_active():
                        for ch in group:
                            apply_probe(ch, "bad", force_bad=True)
                else:
                    live_groups.append(group)

            if live_groups:
                with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
                    list(ex.map(scan_group, live_groups))

            with self._lock:
                self._save_locked()
                state = self.cleanup_state
                summary = (
                    f"Limpeza concluida: {state['checked']} testados, "
                    f"{state['removed']} offline ocultados, {state['unstable']} lentos."
                )
                self.cleanup_state["running"] = False
                self.cleanup_state["last_summary"] = summary
                self.iptv_version += 1
                self.iptv_event = summary
                self._event_cond.notify_all()
                queued = self._queued_cleanup
                self._queued_cleanup = None
            if queued:
                self.start_background_cleanup(queued[0], queued[1])
        except Exception as exc:
            with self._lock:
                self.cleanup_state["running"] = False
                self.cleanup_state["last_summary"] = f"Erro na limpeza: {exc}"
                queued = self._queued_cleanup
                self._queued_cleanup = None
            if queued:
                self.start_background_cleanup(queued[0], queued[1])

    def run_auto_maintenance_tick(
        self, collect_channels_fn: Any, min_interval: int = 1800
    ) -> Dict[str, Any]:
        """Run one periodic idle host-recovery + channel-check maintenance pass."""
        if self.cleanup_state["running"] or viewers_active():
            return {"skipped": True}
        out: Dict[str, Any] = {"host_scan": None, "channel_cleanup_started": False}
        if self._catalog_ready():
            from core import catalog_db  # local import avoids a circular import

            last_host_at = catalog_db.latest_host_probe_at()
            if (time.time() - last_host_at) >= min_interval:
                prev_bad = set(catalog_db.get_dead_hosts())
                hres = catalog_db.probe_all_hosts()
                out["host_scan"] = hres
                if not hres.get("aborted"):
                    next_bad = set(hres.get("bad_host_list") or [])
                    summary = (
                        f"Servidores verificados ({hres.get('hosts_checked', 0)}): "
                        f"{hres.get('hosts_ok', 0)} online, "
                        f"{hres.get('hosts_bad', 0)} fora do ar."
                    )
                    with self._lock:
                        self.cleanup_state["last_summary"] = summary
                        if next_bad != prev_bad:
                            self.iptv_version += 1
                            self.iptv_event = summary
                            self._event_cond.notify_all()
            else:
                rres = catalog_db.reprobe_dead_hosts()
                out["dead_host_reprobe"] = rres
                if rres.get("recovered", 0) > 0:
                    with self._lock:
                        self.iptv_version += 1
                        self.iptv_event = ""
                        self._event_cond.notify_all()
        if (time.time() - self._last_auto_run) >= min_interval and not viewers_active():
            stale: List[Dict[str, str]] = []
            if self._catalog_ready():
                from core import catalog_db  # local import

                rows = catalog_db.select_for_check(
                    limit=180,
                    kinds=("live",),
                    recheck_after=min_interval,
                )
                stale = [
                    {
                        "id": row["id"],
                        "url": row.get("url") or "",
                        "name": row.get("name") or "",
                    }
                    for row in rows
                ]
            else:
                all_channels, _ = collect_channels_fn()
                now = int(time.time())
                with self._lock:
                    for ch in all_channels:
                        rec = self._records.get(ch.get("id") or "")
                        if not rec or (now - int(rec.get("updated_at") or 0)) > min_interval:
                            stale.append(ch)
                stale = stale[:120]
            if stale:
                out["channel_cleanup_started"] = self.start_background_cleanup(
                    stale, probe_resolution=False
                )
                self._last_auto_run = time.time()
        return out

    def start_auto_scheduler(self, collect_channels_fn: Any) -> None:
        """Start periodic automatic background host + channel verification."""
        if os.environ.get("AUTO_CLEANUP_ENABLED", "1") == "0":
            return
        with self._lock:
            if self._scheduler_started:
                return
            self._scheduler_started = True

        def _loop() -> None:
            # Delay initial run briefly so server boot & TV requests stay snappy
            time.sleep(20)
            while True:
                try:
                    self.run_auto_maintenance_tick(collect_channels_fn)
                except Exception:
                    pass
                time.sleep(30)

        t = threading.Thread(target=_loop, daemon=True)
        t.start()


stream_tracker = LiveStreamTracker()
health_registry = ChannelHealthRegistry()
