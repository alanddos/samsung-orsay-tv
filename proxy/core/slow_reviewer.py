"""Dedicated background Slow-Connection Reviewer service for IPTV channels.

Runs safely outside the hot streaming path (typically in its own Docker
container `orsay-slow-reviewer`), automatically pauses whenever the TV is
actively streaming, measures real sustained throughput (TTFB + up to 256 KB
of media/HLS segment data), and rehabilitates previously slow/failed channels
when network speed improves (e.g. switching 2.4 GHz -> 5 GHz 100 Mbps).
"""
import concurrent.futures
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.channel_health import _local_network_ok, get_host_lock

CACHE_ROOT = Path(os.environ.get("CACHE_DIR", "/app/cache"))
STATUS_FILE = CACHE_ROOT / "slow_reviewer_status.json"
CMD_FILE = CACHE_ROOT / "slow_reviewer_cmd.json"

DEFAULT_INTERVAL_SEC = int(os.environ.get("REVIEW_INTERVAL_SEC", "600") or 600)
MAX_WORKERS = max(1, min(8, int(os.environ.get("REVIEW_WORKERS", "4") or 4)))
SAMPLE_BYTES = 262144  # 256 KB media sample
SAMPLE_MAX_SEC = 2.0
REQ_TIMEOUT = 5.0

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE


def _resolve_proxy_url() -> str:
    env_url = (os.environ.get("PROXY_API_URL") or "").strip().rstrip("/")
    candidates = [c for c in [env_url, "http://127.0.0.1:7833", "http://orsay-proxy:7833", "http://172.17.0.1:7833"] if c]
    for base in candidates:
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=2) as resp:
                if resp.status == 200:
                    return base
        except Exception:
            continue
    return env_url or "http://172.17.0.1:7833"


_AUTH_LOCK = threading.Lock()
_CACHED_ADMIN_SESSION = ""


def _internal_auth_token(force_refresh: bool = False) -> str:
    """Mint an ephemeral signed session from an active admin token in shared CACHE_DIR."""
    global _CACHED_ADMIN_SESSION
    with _AUTH_LOCK:
        if _CACHED_ADMIN_SESSION and not force_refresh:
            return _CACHED_ADMIN_SESSION
        try:
            from core import access

            for rec in access.list_tokens():
                if rec.get("role") == "admin" and rec.get("status") == "active":
                    tok, _ = access.make_session(rec)
                    if tok:
                        _CACHED_ADMIN_SESSION = tok
                        return tok
        except Exception:
            pass
        _CACHED_ADMIN_SESSION = ""
        return ""


def _http_json(url: str, method: str = "GET", payload: Optional[Dict[str, Any]] = None, timeout: float = 5.0) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    for attempt in range(2):
        headers = {"User-Agent": "SlowReviewer/1.0"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        tok = _internal_auth_token(force_refresh=(attempt == 1))
        if tok:
            headers["X-Access-Token"] = tok
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403) and attempt == 0:
                continue
            raise
    return {}


def _write_status(state: Dict[str, Any]) -> None:
    try:
        CACHE_ROOT.mkdir(parents=True, exist_ok=True)
        tmp = STATUS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(STATUS_FILE)
    except Exception:
        pass


def _extract_hls_target(playlist_text: str, base_url: str) -> Tuple[Optional[str], bool]:
    """Return (resolved_url, is_variant_playlist) from an M3U8 playlist."""
    lines = [ln.strip() for ln in playlist_text.splitlines() if ln.strip()]
    prev_was_variant = False
    for ln in lines:
        if ln.startswith("#EXT-X-STREAM-INF"):
            prev_was_variant = True
            continue
        if ln.startswith("#"):
            continue
        abs_url = urllib.parse.urljoin(base_url, ln)
        return abs_url, prev_was_variant
    return None, False


def _read_media_sample(url: str, max_bytes: int = SAMPLE_BYTES, max_sec: float = SAMPLE_MAX_SEC) -> Tuple[int, float, str, int]:
    """Download up to max_bytes or max_sec and return (ttfb_ms, kbps, head_text, media_bytes)."""
    req = urllib.request.Request(url, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=REQ_TIMEOUT, context=_SSL_CTX) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        first = resp.read(8192)
        if not first:
            raise RuntimeError("empty response")
        t_first = time.monotonic()
        ttfb_ms = int((t_first - t0) * 1000)

        head_text = first.decode("utf-8", errors="ignore")
        if "#EXTM3U" in head_text[:256]:
            rest = resp.read(65536).decode("utf-8", errors="ignore")
            return ttfb_ms, 0.0, head_text + rest, len(first) + len(rest)

        total = len(first)
        t_data_start = t_first
        while total < max_bytes and (time.monotonic() - t_data_start) < max_sec:
            chunk = resp.read(32768)
            if not chunk:
                break
            total += len(chunk)

        data_elapsed = max(0.05, time.monotonic() - t_data_start)
        # If first chunk already fulfilled a fast server, total / total_elapsed stays conservative
        total_elapsed = max(0.08, time.monotonic() - t0)
        eff_elapsed = max(data_elapsed, total_elapsed * 0.65)
        kbps = round((total * 8.0) / eff_elapsed / 1000.0, 1)
        return ttfb_ms, kbps, "", total


def measure_channel_speed(url: str) -> Tuple[str, int, float, int]:
    """Test TTFB and real sustained throughput for raw or HLS IPTV stream.

    Returns (verdict, ttfb_ms, kbps, measured_bytes) where verdict is:
    'review_ok' | 'review_slow' | 'review_bad'.
    """
    host_lock = get_host_lock(url)
    with host_lock:
        try:
            ttfb_ms, kbps, playlist_text, media_bytes = _read_media_sample(url)
            # Follow HLS master -> variant -> first .ts/.m4s segment to measure true bitrate
            if playlist_text:
                target_url, is_variant = _extract_hls_target(playlist_text, url)
                if target_url and is_variant:
                    _, _, sub_text, _ = _read_media_sample(target_url)
                    if sub_text:
                        seg_url, _ = _extract_hls_target(sub_text, target_url)
                        if seg_url:
                            target_url = seg_url
                if target_url:
                    seg_ttfb, seg_kbps, _, seg_bytes = _read_media_sample(target_url)
                    ttfb_ms = max(ttfb_ms, seg_ttfb)
                    kbps = seg_kbps
                    media_bytes = seg_bytes

            if ttfb_ms > 3200:
                return "review_slow", ttfb_ms, kbps, media_bytes
            if media_bytes >= 16384 and 0.0 < kbps < 850.0:
                return "review_slow", ttfb_ms, kbps, media_bytes
            if media_bytes <= 0:
                return "review_bad", ttfb_ms, 0.0, 0
            if media_bytes < 16384 and ttfb_ms > 2400:
                return "review_slow", ttfb_ms, kbps, media_bytes
            return "review_ok", ttfb_ms, kbps, media_bytes
        except Exception:
            return "review_bad", 0, 0.0, 0
        finally:
            time.sleep(0.2)


class SlowConnectionReviewer:
    """Periodic and on-demand worker auditing slow/bad channels."""

    def __init__(self, proxy_url: Optional[str] = None) -> None:
        self.proxy_url = (proxy_url or _resolve_proxy_url()).rstrip("/")
        self.state: Dict[str, Any] = {
            "service": "orsay-slow-reviewer",
            "alive": True,
            "running": False,
            "paused_for_playback": False,
            "scope": "slow_and_bad",
            "checked": 0,
            "total": 0,
            "recovered": 0,
            "still_slow": 0,
            "dead": 0,
            "avg_kbps": 0.0,
            "last_run_ts": 0,
            "last_heartbeat": int(time.time()),
            "last_summary": "Aguardando primeira revisao...",
        }
        _write_status(self.state)

    def _is_tv_playing(self) -> bool:
        try:
            st = _http_json(f"{self.proxy_url}/status", timeout=2.0)
            if st.get("status") in ("playing", "loading"):
                return True
            if (st.get("stream_stats") or {}).get("active"):
                return True
        except Exception:
            pass
        return False

    def _fetch_candidates(self, scope: str) -> List[Dict[str, Any]]:
        if scope == "all":
            d_all = _http_json(f"{self.proxy_url}/api/iptv/channels?hide_bad=0&limit=500", timeout=8.0)
            d_slow = _http_json(f"{self.proxy_url}/api/iptv/channels?hide_bad=0&health=unstable,bad&limit=500", timeout=8.0)
            seen = set()
            out: List[Dict[str, Any]] = []
            for ch in (d_slow.get("channels") or []) + (d_all.get("channels") or []):
                u = ch.get("url")
                if u and u not in seen:
                    seen.add(u)
                    out.append(ch)
            return out

        # Priority 1 & 2: all channels currently flagged unstable ("lentos") or bad ("offline")
        d_slow = _http_json(f"{self.proxy_url}/api/iptv/channels?hide_bad=0&health=unstable,bad&limit=500", timeout=8.0)
        slow_and_bad = d_slow.get("channels") or []

        # Priority 3: a batch of ok/unknown channels without measured throughput yet (cap at 50)
        d_ok = _http_json(f"{self.proxy_url}/api/iptv/channels?health=ok,unknown&limit=200", timeout=8.0)
        unmeasured = [
            c for c in (d_ok.get("channels") or [])
            if float(c.get("avgKbps") or 0) <= 0.0
        ][:50]

        seen = set()
        out = []
        for ch in slow_and_bad + unmeasured:
            u = ch.get("url")
            if u and u not in seen:
                seen.add(u)
                out.append(ch)
        return out

    def run_pass(self, scope: str = "slow_and_bad", ignore_playback_pause: bool = False) -> Dict[str, Any]:
        self.proxy_url = _resolve_proxy_url()
        if not _local_network_ok():
            self.state["running"] = False
            self.state["last_heartbeat"] = int(time.time())
            self.state["last_summary"] = "Sem internet local; revisao cancelada sem ocultar canais."
            _write_status(self.state)
            return dict(self.state)
        if not ignore_playback_pause and self._is_tv_playing():
            self.state["paused_for_playback"] = True
            self.state["last_heartbeat"] = int(time.time())
            self.state["last_summary"] = "Pausado durante reproducao na TV."
            _write_status(self.state)
            return dict(self.state)

        try:
            candidates = self._fetch_candidates(scope)
        except Exception as exc:
            self.state["running"] = False
            self.state["last_heartbeat"] = int(time.time())
            self.state["last_summary"] = f"Falha ao listar canais: {exc}"
            _write_status(self.state)
            return dict(self.state)

        self.state.update({
            "running": True,
            "paused_for_playback": False,
            "_network_abort": False,
            "scope": scope,
            "checked": 0,
            "total": len(candidates),
            "recovered": 0,
            "still_slow": 0,
            "dead": 0,
            "avg_kbps": 0.0,
            "last_heartbeat": int(time.time()),
            "last_summary": f"Revisando {len(candidates)} conexoes...",
        })
        _write_status(self.state)

        if not candidates:
            self.state["running"] = False
            self.state["last_run_ts"] = int(time.time())
            self.state["last_summary"] = "Nenhuma conexao lenta ou pendente para revisar."
            _write_status(self.state)
            return dict(self.state)

        recovered = 0
        still_slow = 0
        dead = 0
        checked = 0
        speed_sum = 0.0
        speed_cnt = 0

        # Process in small chunks so we can yield cleanly if user starts watching TV
        chunk_size = MAX_WORKERS * 3
        for idx in range(0, len(candidates), chunk_size):
            if not _local_network_ok():
                self.state["running"] = False
                self.state["_network_abort"] = True
                self.state["last_summary"] = (
                    f"Internet caiu; revisao interrompida ({checked}/{len(candidates)})."
                )
                _write_status(self.state)
                break
            if not ignore_playback_pause and self._is_tv_playing():
                self.state["paused_for_playback"] = True
                self.state["running"] = False
                self.state["last_summary"] = (
                    f"Pausado p/ TV ({checked}/{len(candidates)}): {recovered} recuperados."
                )
                _write_status(self.state)
                break

            batch = candidates[idx:idx + chunk_size]
            with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
                fut_map = {ex.submit(measure_channel_speed, ch["url"]): ch for ch in batch}
                for fut in concurrent.futures.as_completed(fut_map):
                    ch = fut_map[fut]
                    prev_health = ch.get("health") or "unknown"
                    try:
                        verdict, ttfb_ms, kbps, _ = fut.result()
                    except Exception:
                        verdict, ttfb_ms, kbps = ("review_bad", 0, 0.0)

                    checked += 1
                    if kbps > 0:
                        speed_sum += kbps
                        speed_cnt += 1

                    if verdict == "review_ok" and prev_health in ("unstable", "bad"):
                        recovered += 1
                    elif verdict == "review_slow":
                        still_slow += 1
                    elif verdict == "review_bad":
                        dead += 1

                    try:
                        _http_json(
                            f"{self.proxy_url}/api/iptv/feedback",
                            method="POST",
                            payload={
                                "id": ch.get("id") or "",
                                "url": ch["url"],
                                "name": ch.get("name") or "",
                                "event": verdict,
                                "kbps": kbps,
                                "ttfb_ms": ttfb_ms,
                                "notify": False,
                            },
                            timeout=3.0,
                        )
                    except Exception:
                        pass

                    avg_k = round(speed_sum / speed_cnt, 1) if speed_cnt else 0.0
                    self.state.update({
                        "checked": checked,
                        "recovered": recovered,
                        "still_slow": still_slow,
                        "dead": dead,
                        "avg_kbps": avg_k,
                        "last_heartbeat": int(time.time()),
                    })
                    _write_status(self.state)

        if not self.state.get("paused_for_playback") and not self.state.get("_network_abort"):
            avg_k = round(speed_sum / speed_cnt, 1) if speed_cnt else 0.0
            speed_str = f"{round(avg_k / 1000.0, 2)} Mbps" if avg_k >= 1000 else f"{int(avg_k)} kbps"
            summary = (
                f"Revisao concluida ({checked}): {recovered} recuperados, "
                f"{still_slow} lentos, {dead} offline | Media {speed_str}."
            )
            self.state.update({
                "running": False,
                "last_run_ts": int(time.time()),
                "last_heartbeat": int(time.time()),
                "last_summary": summary,
            })
            _write_status(self.state)
            try:
                _http_json(
                    f"{self.proxy_url}/api/iptv/review-slow",
                    method="POST",
                    payload={"action": "notify", "summary": summary, "recovered": recovered},
                    timeout=3.0,
                )
            except Exception:
                pass
        return dict(self.state)

    def serve_forever(self) -> None:
        print(f"[slow-reviewer] starting against {self.proxy_url} (interval={DEFAULT_INTERVAL_SEC}s)")
        # Wait briefly on boot until proxy responds healthy
        for _ in range(20):
            self.proxy_url = _resolve_proxy_url()
            try:
                _http_json(f"{self.proxy_url}/health", timeout=2.0)
                break
            except Exception:
                time.sleep(1.5)

        # Trigger initial review shortly after startup so improved connectivity recovers channels promptly
        next_due = time.time() + 5.0
        while True:
            now = time.time()
            self.state["last_heartbeat"] = int(now)
            _write_status(self.state)

            manual_scope: Optional[str] = None
            if CMD_FILE.is_file():
                try:
                    cmd = json.loads(CMD_FILE.read_text(encoding="utf-8"))
                    CMD_FILE.unlink(missing_ok=True)
                    manual_scope = (cmd.get("scope") or "slow_and_bad").strip()
                except Exception:
                    CMD_FILE.unlink(missing_ok=True)

            if manual_scope:
                print(f"[slow-reviewer] manual pass requested: scope={manual_scope}")
                res = self.run_pass(scope=manual_scope, ignore_playback_pause=True)
                print(f"[slow-reviewer] {res.get('last_summary')}")
                next_due = time.time() + DEFAULT_INTERVAL_SEC
            elif now >= next_due:
                print("[slow-reviewer] scheduled slow/bad pass starting...")
                res = self.run_pass(scope="slow_and_bad", ignore_playback_pause=False)
                print(f"[slow-reviewer] {res.get('last_summary')}")
                next_due = time.time() + (90.0 if res.get("paused_for_playback") else DEFAULT_INTERVAL_SEC)

            time.sleep(2.0)


if __name__ == "__main__":
    SlowConnectionReviewer().serve_forever()
