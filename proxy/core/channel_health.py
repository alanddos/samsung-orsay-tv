"""Channel health qualification, auto-cleanup, IPTV event versioning, and live stream metrics."""
import base64
import hashlib
import json
import os
import re
import ssl
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CACHE_ROOT = Path(os.environ.get("CACHE_DIR", "/app/cache"))
HEALTH_FILE = CACHE_ROOT / "channel_health.json"

_RES_RE = re.compile(r"\b(2160p|1080p|1080i|720p|576p|576i|480p|404p|360p|240p|4k|fhd|hd|sd)\b", re.I)

CATEGORY_MAP = {
    "sports": "Esportes",
    "esportes": "Esportes",
    "outdoor": "Esportes",
    "movies": "Filmes",
    "filmes": "Filmes",
    "cinema": "Filmes",
    "series": "Series",
    "novelas": "Series",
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
    """Map raw M3U group-title values (EN/PT) to clean Portuguese categories."""
    if not raw_group:
        return "Outros"
    parts = [p.strip().lower() for p in re.split(r"[;,/|]+", raw_group) if p.strip()]
    for token in parts:
        if token in CATEGORY_MAP:
            return CATEGORY_MAP[token]
    for token in parts:
        for key, label in CATEGORY_MAP.items():
            if key in token:
                return label
    # Preserve user custom playlist group names if readable, stripping emojis unsupported by TV font
    first = raw_group.split(";")[0].strip()
    clean = "".join(ch for ch in first if ord(ch) <= 0x024F).strip()
    clean = re.sub(r"^canais\s*:\s*", "", clean, flags=re.I).strip()
    return clean[:24] if clean else "Outros"


def parse_quality_from_name(name: str, probed_height: int = 0) -> Tuple[str, int]:
    """Infer stream quality badge and numeric height from probed metadata or title."""
    if probed_height >= 1000:
        return "1080p", probed_height
    if probed_height >= 680:
        return "720p", probed_height
    if probed_height >= 450:
        return "480p", probed_height
    if probed_height > 0:
        return "SD", probed_height

    m = _RES_RE.search(name or "")
    if not m:
        return "Auto", 0
    tag = m.group(1).lower()
    if tag in ("2160p", "4k"):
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

    def begin_stream(self, title: str, kind: str, url: str = "") -> int:
        now = time.time()
        with self._lock:
            self._counter += 1
            sid = self._counter
            cid = channel_id_for_url(url) if url else ""
            if self._last_offline.get("cid") == cid:
                self._last_offline = {}
            self._streams[sid] = {
                "id": sid,
                "cid": cid,
                "title": title or kind.upper(),
                "kind": kind,
                "url": url,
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
        with self._lock:
            self._last_offline = {
                "cid": target_cid,
                "reason": (reason or "Canal sem sinal").strip()[:120],
                "ts": time.time(),
            }

    def get_active_stats(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            off_cid = ""
            off_reason = ""
            if self._last_offline and (now - float(self._last_offline.get("ts") or 0)) <= 15.0:
                off_cid = self._last_offline.get("cid") or ""
                off_reason = self._last_offline.get("reason") or ""

            st = self._streams.get(self._latest_id) if self._latest_id is not None else None
            if not st:
                return {
                    "active": False,
                    "state": "idle",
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
            return {
                "active": True,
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
                "offline_cid": off_cid,
                "offline_reason": off_reason,
            }


class ChannelHealthRegistry:
    """Persists channel qualification scores, IPTV update events, and runs auto-cleanup."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._event_cond = threading.Condition(self._lock)
        self._scheduler_started = False
        self._records: Dict[str, Dict[str, Any]] = {}
        self.iptv_version: int = 1
        self.iptv_event: str = ""
        self.cleanup_state: Dict[str, Any] = {
            "running": False,
            "checked": 0,
            "total": 0,
            "removed": 0,
            "unstable": 0,
            "last_summary": "",
        }
        self._load()

    def _load(self) -> None:
        try:
            CACHE_ROOT.mkdir(parents=True, exist_ok=True)
            if HEALTH_FILE.is_file():
                data = json.loads(HEALTH_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._records = data
        except Exception:
            self._records = {}

    def _save_locked(self) -> None:
        try:
            CACHE_ROOT.mkdir(parents=True, exist_ok=True)
            HEALTH_FILE.write_text(
                json.dumps(self._records, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def bump_iptv_version(self, reason: str = "") -> int:
        with self._lock:
            self.iptv_version += 1
            self.iptv_event = reason
            self._event_cond.notify_all()
            return self.iptv_version

    def wait_for_event(self, last_version: int, timeout: float = 15.0) -> Optional[Dict[str, Any]]:
        """Block up to timeout waiting for an IPTV version/event change for SSE push."""
        with self._lock:
            if self.iptv_version <= last_version:
                self._event_cond.wait(timeout=timeout)
            if self.iptv_version > last_version:
                return {
                    "iptv_version": self.iptv_version,
                    "iptv_event": self.iptv_event,
                    "cleanup": dict(self.cleanup_state),
                }
            return None

    def get_event_info(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "iptv_version": self.iptv_version,
                "iptv_event": self.iptv_event,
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
                rec["status"] = "bad"
                rec["reviewed_at"] = now
                changed_visible = prev_status != "bad"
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
                rec["errors"] = int(rec.get("errors", 0)) + (3 if evt == "mark_bad" else 1)
                if evt == "mark_bad" or rec["errors"] >= 2 or rec.get("ok_plays", 0) == 0:
                    rec["status"] = "bad"
                    if notify:
                        self.iptv_version += 1
                        self.iptv_event = f"{rec.get('name') or 'Canal'} marcado como indisponivel"
                        changed_visible = True

            rec["updated_at"] = now
            self._records[cid] = rec
            self._save_locked()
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
            self._save_locked()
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

    def start_background_cleanup(self, channels: List[Dict[str, str]], probe_resolution: bool = False) -> bool:
        """Launch non-blocking health/resolution check over channels list."""
        with self._lock:
            if self.cleanup_state["running"]:
                return False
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
        if stream_tracker.get_active_stats().get("active"):
            # Do not steal 1-connection IPTV slots while user is actively streaming on TV
            return ("skip", ch["name"], 0, 0)
        url = ch["url"]
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        t0 = time.time()
        with get_host_lock(url):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"})
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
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

        removed = 0
        unstable = 0
        checked = 0
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
                futures = {ex.submit(self._probe_one_channel, ch, probe_resolution): ch for ch in channels}
                for fut in concurrent.futures.as_completed(futures):
                    ch = futures[fut]
                    url = ch["url"]
                    try:
                        status, name, ttfb_ms, height = fut.result()
                    except Exception:
                        status, name, ttfb_ms, height = ("bad", ch.get("name", ""), 0, 0)

                    checked += 1
                    if status == "skip":
                        continue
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
                            rec["status"] = "bad"
                            rec["errors"] = max(1, int(rec.get("errors", 0)))
                            removed += 1
                        elif rec.get("status") == "unstable" and status == "ok" and ttfb_ms <= 1500 and int(rec.get("errors", 0)) == 0:
                            rec["status"] = "ok"
                            rec["stalls"] = 0
                        elif rec.get("status") not in ("bad", "unstable"):
                            rec["status"] = status
                            if status == "unstable":
                                unstable += 1
                        rec["updated_at"] = int(time.time())
                        self._records[cid] = rec
                        self.cleanup_state["checked"] = checked
                        self.cleanup_state["removed"] = removed
                        self.cleanup_state["unstable"] = unstable

            with self._lock:
                self._save_locked()
                summary = f"Limpeza concluida: {checked} testados, {removed} offline ocultados, {unstable} lentos."
                self.cleanup_state["running"] = False
                self.cleanup_state["last_summary"] = summary
                self.iptv_version += 1
                self.iptv_event = summary
                self._event_cond.notify_all()
        except Exception as exc:
            with self._lock:
                self.cleanup_state["running"] = False
                self.cleanup_state["last_summary"] = f"Erro na limpeza: {exc}"

    def start_auto_scheduler(self, collect_channels_fn: Any) -> None:
        """Start periodic automatic background cleanup & quality verification."""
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
                    if not self.cleanup_state["running"]:
                        all_channels, _ = collect_channels_fn()
                        now = int(time.time())
                        stale: List[Dict[str, str]] = []
                        with self._lock:
                            for ch in all_channels:
                                rec = self._records.get(ch.get("id") or "")
                                if not rec or (now - int(rec.get("updated_at") or 0)) > 1800:
                                    stale.append(ch)
                        if stale:
                            self.start_background_cleanup(stale[:120], probe_resolution=False)
                except Exception:
                    pass
                time.sleep(1800)

        t = threading.Thread(target=_loop, daemon=True)
        t.start()


stream_tracker = LiveStreamTracker()
health_registry = ChannelHealthRegistry()
