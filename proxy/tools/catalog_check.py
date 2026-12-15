"""Incremental, resumable health checker for the SQLite IPTV catalog.

The DB itself is the checkpoint: every batch picks the least-recently checked
live channels, probes them and writes ``checked_at`` back. Killing/restarting
this process simply continues from the oldest rows.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROXY_DIR = Path(__file__).resolve().parent.parent
if str(PROXY_DIR) not in sys.path:
    sys.path.insert(0, str(PROXY_DIR))

from core import catalog_db  # noqa: E402
from core.channel_health import get_host_lock  # noqa: E402
from core.sanitize import is_safe_remote_url, safe_urlopen  # noqa: E402


_pause_event = threading.Event()
_last_viewer_state = False
_idle_since = 0.0


def _viewers_active(status_url: str) -> bool:
    """Return the last known viewer state; a restarting proxy does not resume checks."""
    global _last_viewer_state
    if not status_url:
        return False
    try:
        with urllib.request.urlopen(status_url, timeout=3) as resp:
            data = json.load(resp)
        if int(data.get("real_viewers") or 0) > 0:
            _last_viewer_state = True
            return True
        stats = data.get("stream_stats") or {}
        _last_viewer_state = bool(stats.get("active"))
    except Exception:
        pass
    return _last_viewer_state


def _pause_watcher(status_url: str) -> None:
    """Poll /status while a batch runs so playback pauses checks immediately."""
    global _idle_since
    while True:
        active = _viewers_active(status_url)
        now = time.time()
        if active:
            _idle_since = 0.0
            _pause_event.set()
        elif _pause_event.is_set():
            if not _idle_since:
                _idle_since = now
            if (now - _idle_since) >= 5.0:
                _pause_event.clear()
                _idle_since = 0.0
        time.sleep(1.0)


def _interruptible_wait(seconds: float) -> None:
    if _pause_event.wait(max(0.0, seconds)):
        print("[check] viewers ativos; checagem pausada", file=sys.stderr, flush=True)
        while _pause_event.is_set():
            time.sleep(1.0)


def _probe_host(host: str, port: int) -> bool:
    if not host:
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=3.0):
            return True
    except Exception:
        return False


_NET_CHECK_CACHE = {"ts": 0.0, "ok": True}


def _local_network_ok() -> bool:
    """Distinguish a dead provider from this PC/container having no internet.

    Without this guard a Wi-Fi/DHCP/VPN failure made the checker mark every
    live channel as bad and the UI silently hid them.
    """
    now = time.time()
    if (now - float(_NET_CHECK_CACHE["ts"])) < 30.0:
        return bool(_NET_CHECK_CACHE["ok"])
    ok = False
    for control_host, control_port in (
        ("1.1.1.1", 53),
        ("8.8.8.8", 53),
        ("208.67.222.222", 53),
    ):
        if _probe_host(control_host, control_port):
            ok = True
            break
    _NET_CHECK_CACHE["ts"] = now
    _NET_CHECK_CACHE["ok"] = ok
    return ok


def _probe_channel(
    url: str, name: str, probe_resolution: bool = False
) -> Tuple[str, int, int]:
    # A single HTTP hiccup used to hide the channel from the whole category.
    # Confirm a failure once before reporting it as bad.
    if not is_safe_remote_url(url, schemes=("http", "https", "rtsp")):
        return ("bad", 0, 0)
    result = _probe_channel_once(url, probe_resolution)
    if result[0] != "bad":
        return result
    time.sleep(0.4)
    return _probe_channel_once(url, probe_resolution)


def _probe_channel_once(
    url: str, probe_resolution: bool = False
) -> Tuple[str, int, int]:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    t0 = time.time()
    with get_host_lock(url):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"}
            )
            with safe_urlopen(req, timeout=4, context=ctx) as resp:
                if resp.status != 200:
                    return ("bad", 0, 0)
                chunk = resp.read(1024)
                if not chunk:
                    return ("bad", 0, 0)
                ttfb_ms = int((time.time() - t0) * 1000)
                height = 0
                if probe_resolution:
                    try:
                        out = subprocess.check_output(
                            [
                                "ffprobe", "-v", "error", "-rw_timeout", "4000000",
                                "-select_streams", "v:0", "-show_entries",
                                "stream=height", "-of", "csv=p=0", url,
                            ],
                            stderr=subprocess.DEVNULL,
                            timeout=6,
                        ).decode("utf-8", errors="ignore").strip()
                        if out.isdigit():
                            height = int(out)
                    except Exception:
                        pass
                return ("unstable" if ttfb_ms > 3800 else "ok", ttfb_ms, height)
        except Exception:
            return ("bad", 0, 0)
        finally:
            time.sleep(0.15)


def check_batch(
    rows: List[Dict[str, Any]],
    fail_threshold: int,
    host_workers: int,
    probe_resolution: bool,
    db: Optional[Path],
    should_stop: Optional[Any] = None,
) -> Dict[str, int]:
    groups: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    for row in rows:
        host = (row.get("host") or "").lower()
        try:
            port = int(row.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        if not host:
            parsed = urllib.parse.urlsplit(row.get("url") or "")
            host = (parsed.hostname or "").lower()
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        groups.setdefault((host, int(port)), []).append(row)

    results: List[Dict[str, Any]] = []
    stats = {"ok": 0, "unstable": 0, "bad": 0, "host_dead": 0, "unknown": 0}

    def scan_host(key: Tuple[str, int], group: List[Dict[str, Any]]) -> None:
        if should_stop and should_stop():
            return
        host, port = key
        host_ok = _probe_host(host, port)
        if should_stop and should_stop():
            return
        if not host_ok and not _local_network_ok():
            # Our own internet is down; do not blame the provider. Leaving
            # the rows untouched keeps every channel visible until the next
            # successful pass.
            print(
                f"[check] sem internet local; {host}:{port} nao sera marcado offline",
                file=sys.stderr,
                flush=True,
            )
            return
        host_info = catalog_db.record_host_result(
            host, port, host_ok, fail_threshold=fail_threshold, path=db
        )
        if not host_ok:
            stats["host_dead"] += 1
            if int(host_info.get("fail_count") or 0) >= fail_threshold and not (should_stop and should_stop()):
                changed = catalog_db.mark_host_bad(host, port, path=db)
                print(
                    f"[check] host morto {host}:{port} -> {changed} canais ocultados",
                    file=sys.stderr,
                    flush=True,
                )
                return
            # Not confirmed dead yet: mark this batch as unknown so it does not
            # spin on the same host every loop; a later pass retries it.
            now = int(time.time())
            for row in group:
                results.append(
                    {
                        "id": row["id"],
                        "url": row.get("url") or "",
                        "name": row.get("name") or "",
                        "status": "unknown",
                        "ttfb_ms": 0,
                        "height": 0,
                        "checked_at": now,
                    }
                )
            stats["unknown"] += len(group)
            return

        for row in group:
            if should_stop and should_stop():
                break
            status, ttfb_ms, height = _probe_channel(
                row.get("url") or "", row.get("name") or "", probe_resolution
            )
            results.append(
                {
                    "id": row["id"],
                    "url": row.get("url") or "",
                    "name": row.get("name") or "",
                    "status": status,
                    "ttfb_ms": ttfb_ms,
                    "height": height,
                }
            )
            stats[status] = stats.get(status, 0) + 1

    workers = max(1, min(host_workers, len(groups)))
    if workers == 1:
        for key, group in groups.items():
            scan_host(key, group)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(lambda kv: scan_host(kv[0], kv[1]), groups.items()))

    catalog_db.mark_channels_checked(results, path=db)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Checa saude dos canais em lotes resumiveis.")
    parser.add_argument("--db", default=os.environ.get("CATALOG_DB", ""))
    parser.add_argument("--batch", type=int, default=60)
    parser.add_argument("--sleep", type=float, default=1.0, help="Pausa entre lotes")
    parser.add_argument("--recheck-hours", type=float, default=6.0)
    parser.add_argument("--kinds", default="live", help="live,vod,radio")
    parser.add_argument("--host-workers", type=int, default=8)
    parser.add_argument("--fail-threshold", type=int, default=3)
    parser.add_argument("--probe-resolution", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--max-batches", type=int, default=0)
    parser.add_argument("--pause-url", default="http://127.0.0.1:7833/status")
    parser.add_argument("--idle-sleep", type=float, default=60.0)
    args = parser.parse_args()

    db = Path(args.db) if args.db else catalog_db.db_path()
    if not catalog_db.catalog_ready(db):
        print(f"[check] catalogo vazio/inexistente: {db}", file=sys.stderr)
        return 1

    kinds = [k.strip() for k in (args.kinds or "live").split(",") if k.strip()]
    recheck = int(max(0.0, args.recheck_hours) * 3600)
    batch_size = max(1, args.batch)
    batches = 0
    checked_total = 0
    started = time.time()

    print(
        f"[check] db={db} kinds={kinds} batch={batch_size} recheck={args.recheck_hours}h",
        file=sys.stderr,
    )
    if args.pause_url:
        threading.Thread(
            target=_pause_watcher, args=(args.pause_url,), daemon=True
        ).start()
    while True:
        if _pause_event.is_set() or _viewers_active(args.pause_url):
            print("[check] viewers ativos; pausando 30s", file=sys.stderr, flush=True)
            _interruptible_wait(30)
            continue

        rows = catalog_db.select_for_check(
            limit=batch_size, kinds=kinds, recheck_after=recheck, path=db
        )
        if not rows:
            pending = catalog_db.count_pending_check(
                kinds=kinds, recheck_after=0, path=db
            )
            print(
                f"[check] sem canais pendentes (total {pending}); dormindo {args.idle_sleep:.0f}s",
                file=sys.stderr,
                flush=True,
            )
            if args.once:
                break
            _interruptible_wait(max(5.0, args.idle_sleep))
            continue

        stats = check_batch(
            rows,
            fail_threshold=args.fail_threshold,
            host_workers=args.host_workers,
            probe_resolution=args.probe_resolution,
            db=db,
            should_stop=(lambda: _pause_event.is_set()) if args.pause_url else None,
        )
        checked_total += len(rows)
        batches += 1
        summary = catalog_db.health_summary(db)
        print(
            f"[check] lote {batches}: +{len(rows)} ({stats['ok']} ok, "
            f"{stats['unstable']} lentos, {stats['bad']} ruins, "
            f"{stats['unknown']} indef.) | total ok={summary.get('ok', 0)} "
            f"bad={summary.get('bad', 0)} | {time.time()-started:.0f}s",
            file=sys.stderr,
            flush=True,
        )
        if args.once:
            break
        if args.max_batches and batches >= args.max_batches:
            break
        _interruptible_wait(max(0.0, args.sleep))

    print(
        f"[check] encerrado: {checked_total} canais em {batches} lotes "
        f"({time.time()-started:.0f}s)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
