import base64
from collections import deque
import os
import queue
import re
import ssl
import subprocess
import threading
import time
from typing import Dict, List, Optional, Tuple
import urllib.parse
import urllib.request
from flask import Blueprint, Response, jsonify, request

from core.channel_health import health_registry, stream_tracker
from core.iptv_profile import MIN_WATCH_SESSION_SEC, record_iptv_watch
from core.sanitize import is_safe_remote_url, safe_urlopen
from core.process import (
    get_ffmpeg_binary,
    kill_process,
    register_stream,
    unregister_stream,
)

stream_bp = Blueprint('stream', __name__)

_relays_lock = threading.Lock()
_active_relays: Dict[str, "StreamRelay"] = {}

# Total media duration per VOD URL. Cached because probing an MP4 can take a
# couple of seconds and the TV asks again on every seek/reconnect.
_duration_lock = threading.Lock()
_duration_cache: Dict[str, Tuple[float, float]] = {}


_XTREAM_TS_RE = re.compile(r"^(https?://[^/]+)/([^/]+)/([^/]+)/(\d+)\.ts(?:\?.*)?$", re.I)

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE


def _is_hls_url(url: str) -> bool:
    lower = (url or "").lower()
    return ".m3u8" in lower or "/hls/" in lower or "playlist.m3u" in lower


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


class StreamRelay:
    """Single-upstream FFmpeg relay shared across dual TV WebKit/native-player connections."""

    def __init__(self, url: str, name: str = "", group: str = "", logo: str = "", start_offset: float = 0.0) -> None:
        self.url = url
        self.key = url
        self.start_offset = max(0.0, float(start_offset or 0.0))
        self.name = (name or "").strip()
        self.group = (group or "").strip()
        self.logo = (logo or "").strip()
        self.candidate_urls = _candidate_upstream_urls(url)
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.chunks: deque = deque(maxlen=512)  # ~16MB sliding buffer avoids dropping frames on TV Wi-Fi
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
        self._clean_stop = False
        self._offline_timeout = False
        self._start_wall = time.time()
        self._reported_watch_sec: float = 0.0
        self._watch_session_counted: bool = False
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
        ]
        if self.start_offset > 0:
            ffmpeg_cmd.extend(['-ss', str(int(self.start_offset))])
        if stdin_pipe:
            ffmpeg_cmd.extend([
                '-readrate', '1.0',
                '-readrate_initial_burst', '8',
                '-fflags', '+discardcorrupt',
                '-f', 'mpegts',
                '-i', 'pipe:0',
            ])
        else:
            ffmpeg_cmd.extend([
                '-readrate', '1.0',
                '-readrate_initial_burst', '8',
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
            ffmpeg_cmd.extend([
                '-probesize', '800000',
                '-analyzeduration', '1200000',
                '-user_agent', user_agent,
                '-i', target_url,
            ])
        ffmpeg_cmd.extend([
            '-map', '0:v:0?',
            '-map', '0:a:0?',
            '-c:v', 'copy',
            '-c:a', 'aac',
            '-b:a', '192k',
            '-ar', '44100',
            '-ac', '2',
            '-avoid_negative_ts', 'make_zero',
            '-max_muxing_queue_size', '1024',
            '-f', 'mpegts',
            '-flush_packets', '1',
            '-max_delay', '500000',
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
        """Progressively fetch HLS segments chunk-by-chunk (low TTFB) and feed FFmpeg via bounded queue."""
        seen_order: deque = deque(maxlen=150)
        seen_set = set()
        variant_url: Optional[str] = None
        first_poll = True
        err_streak = 0
        cur_base, cur_text = init_base, init_text
        chunk_q: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=512)

        def _stdin_writer() -> None:
            try:
                while not self._stop_flag and proc.poll() is None:
                    try:
                        chunk_data = chunk_q.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    if chunk_data is None:
                        break
                    if proc.stdin:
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

                if first_poll and len(segments) > 4:
                    # Keep 4 ready segments (~24-32s margin) so heavy/jittery HLS streams do not stall
                    segments = segments[-4:]
                    segments = segments[-3:]
                first_poll = False

                fetched_any = False
                for seg_key, seg_url in segments:
                    if self._stop_flag or proc.poll() is not None:
                        break
                    if seg_key in seen_set:
                        continue
                    try:
                        safe_seg = is_safe_remote_url(seg_url)
                        if not safe_seg:
                            continue
                        req = urllib.request.Request(safe_seg, headers={"User-Agent": "VLC/3.0.18 LibVLC/3.0.18"})
                        with safe_urlopen(req, timeout=8.0, context=_SSL_CTX) as sresp:
                            if sresp.status != 200:
                                continue
                            got_data = False
                            while not self._stop_flag and proc.poll() is None:
                                chunk = sresp.read(32768)
                                if not chunk:
                                    break
                                got_data = True
                                while not self._stop_flag and proc.poll() is None:
                                    try:
                                        chunk_q.put(chunk, timeout=0.5)
                                        break
                                    except queue.Full:
                                        continue
                        if not got_data:
                            continue
                        if len(seen_order) == seen_order.maxlen:
                            old_k = seen_order[0]
                            seen_set.discard(old_k)
                        seen_order.append(seg_key)
                        seen_set.add(seg_key)
                        fetched_any = True
                    except Exception:
                        continue

                if ended:
                    break
                wait_s = max(1.0, min(3.0, target_dur * 0.3)) if fetched_any else 1.5
                self._sleep_interruptible(wait_s)
        finally:
            try:
                chunk_q.put(None, timeout=0.2)
            except Exception:
                pass
            writer_thread.join(timeout=1.5)

    def _sleep_interruptible(self, seconds: float) -> None:
        end_t = time.monotonic() + seconds
        while not self._stop_flag and time.monotonic() < end_t:
            time.sleep(min(0.25, max(0.0, end_t - time.monotonic())))

    def _start_process(self) -> None:
        rec = health_registry.get_record(self.url)
        ch_title = (rec.get("name") or "IPTV") if isinstance(rec, dict) else "IPTV"
        self.sid = stream_tracker.begin_stream(title=ch_title, kind="iptv", url=self.url)
        threading.Thread(target=self._read_loop, daemon=True).start()
        threading.Thread(target=self._reap_loop, daemon=True).start()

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
            for idx, target_url in enumerate(self.candidate_urls):
                if self._stop_flag:
                    break
                proc = None
                if _is_hls_url(target_url):
                    try:
                        init_base, init_text = _fetch_text_follow_redirect(target_url, timeout=4.0)
                        use_native, _, sub_variant, _, segs = _parse_media_playlist(init_text, init_base)
                        if not use_native and (sub_variant or segs):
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
                    proc = self._launch_ffmpeg(target_url, stdin_pipe=False)

                if not proc or not proc.stdout:
                    continue
                read_chunk = getattr(proc.stdout, 'read1', proc.stdout.read)
                bytes_from_target = 0
                first_byte_ts: Optional[float] = None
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
                                try:
                                    record_iptv_watch(
                                        self.url,
                                        delta,
                                        name=self.name,
                                        group=self.group,
                                        logo=self.logo,
                                        new_session=not self._watch_session_counted,
                                    )
                                    self._watch_session_counted = True
                                except Exception:
                                    pass
                        stream_tracker.record_chunk(self.sid, len(data))
                        with self.cond:
                            self.chunks.append((self.seq, data))
                            self.seq += 1
                            self.cond.notify_all()
                except Exception:
                    pass
                # Stop/cleanup this attempt before finishing or falling back to next candidate URL
                unregister_stream(proc)
                kill_process(proc)
                if self.proc is proc:
                    self.proc = None
                if bytes_from_target > 0 or self._stop_flag or idx >= len(self.candidate_urls) - 1:
                    break
                print(f"[IPTV Relay] Fallback after 0B on primary URL -> trying raw fallback for {self.url[:60]}")
        finally:
            self._finish()

    def _reap_loop(self) -> None:
        while not self.done and not self._stop_flag:
            time.sleep(0.5)
            should_stop = False
            with self.lock:
                if self.subscribers <= 0 and self.empty_since is not None:
                    if (time.time() - self.empty_since) >= 2.5:
                        should_stop = True
                elif self.seq == 0 and (time.time() - self._start_wall) >= 10.0:
                    # Hard 10s first-byte watchdog so dead IPTV servers fail fast cleanly
                    self._offline_timeout = True
                    should_stop = True
            if should_stop:
                self._stop_flag = True
                if self.proc:
                    unregister_stream(self.proc)
                    if self._offline_timeout:
                        kill_process(self.proc)
                break

    def _finish(self) -> None:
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
                    try:
                        record_iptv_watch(
                            self.url,
                            rem_watch,
                            name=self.name,
                            group=self.group,
                            logo=self.logo,
                            new_session=not self._watch_session_counted,
                        )
                        self._watch_session_counted = True
                        self._reported_watch_sec = float(elapsed)
                    except Exception:
                        pass

            # Only let a REAL viewer's stream affect channel health. Background
            # previews (preview=1) share the phone and can fail from local CPU
            # contention; that must never mark a working channel offline/unstable.
            if not self._saw_real_subscriber:
                return

            if bytes_sent == 0 and not self._clean_stop:
                if self.err_lines:
                    print(f"[IPTV Stream Error] {self.url[:80]} -> {' | '.join(self.err_lines)}")
                reason = "Canal nao respondeu em 10s (offline)" if self._offline_timeout else "Canal offline ou fora do ar"
                stream_tracker.mark_offline(cid=stats.get("cid") or "", url=self.url, reason=reason)
                health_registry.record_feedback(url=self.url, event="error")
            elif not self._stop_flag and (stalls >= 2 or ttfb_ms > 4500 or (elapsed >= 6.0 and avg_kbps < 450.0)):
                health_registry.record_feedback(
                    url=self.url,
                    event="stall",
                    kbps=avg_kbps,
                    ttfb_ms=ttfb_ms,
                )
            elif not self._stop_flag and elapsed >= 10.0 and stalls == 0 and avg_kbps >= 450.0:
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

    def subscribe(self, preview: bool = False) -> int:
        with self.lock:
            self.subscribers += 1
            if not preview:
                self.real_subscribers += 1
                self._saw_real_subscriber = True
            self.empty_since = None
            if not self.chunks:
                return 0
            # Join just behind the live edge; replaying a fresh relay from seq 0
            # made the TV show 6-10s of old video before jumping back.
            first_seq = self.chunks[0][0]
            return max(first_seq, self.seq - 2)

    def unsubscribe(self, preview: bool = False) -> None:
        with self.lock:
            self.subscribers = max(0, self.subscribers - 1)
            if not preview:
                self.real_subscribers = max(0, self.real_subscribers - 1)
            if self.subscribers == 0:
                self.empty_since = time.time()

    def force_stop(self) -> None:
        self._stop_flag = True
        self._clean_stop = True
        if self.proc:
            unregister_stream(self.proc)

    def iter_chunks(self, start_seq: int, on_close=None, preview: bool = False):
        next_seq = start_seq
        try:
            while True:
                batch = []
                with self.cond:
                    while True:
                        if self.chunks:
                            oldest_seq = self.chunks[0][0]
                            if next_seq < oldest_seq:
                                next_seq = oldest_seq
                            for cseq, cdata in self.chunks:
                                if cseq >= next_seq:
                                    batch.append((cseq, cdata))
                        if batch or self.done:
                            break
                        self.cond.wait(timeout=1.0)
                    if not batch and self.done:
                        break
                for cseq, cdata in batch:
                    next_seq = cseq + 1
                    yield cdata
        except GeneratorExit:
            pass
        finally:
            if on_close:
                on_close()
            else:
                self.unsubscribe(preview)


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


def _get_or_create_relay(
    url: str, name: str = "", group: str = "", logo: str = "", start_offset: float = 0.0
) -> StreamRelay:
    with _relays_lock:
        key = url if start_offset <= 0 else f"{url}|seek:{int(start_offset)}"
        relay = _active_relays.get(key)
        if relay is not None and not relay.done:
            relay.set_meta(name, group, logo)
            return relay
        print(f"Splicing and proxying (shared relay): {url} seek={int(start_offset)}")
        relay = StreamRelay(url, name=name, group=group, logo=logo, start_offset=start_offset)
        relay.key = key
        _active_relays[key] = relay
        return relay


@stream_bp.route('/api/iptv/duration', methods=['GET'])
def media_duration():
    """Return the real total duration of a VOD URL (for resume/end detection)."""
    try:
        url = base64.b64decode(request.args.get('b64') or '').decode('utf-8')
    except Exception:
        return jsonify({"duration": 0}), 200
    url = is_safe_remote_url(url, schemes=("http", "https", "rtsp"))
    if not url:
        return jsonify({"duration": 0}), 200
    now = time.time()
    with _duration_lock:
        cached = _duration_cache.get(url)
    if cached and (now - cached[1]) < 6 * 3600:
        return jsonify({"duration": cached[0]}), 200
    duration = 0.0
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error",
                "-user_agent", "VLC/3.0.18 LibVLC/3.0.18",
                "-rw_timeout", "6000000",
                "-show_entries", "format=duration",
                "-of", "default=nw=1:nk=1",
                url,
            ],
            stderr=subprocess.DEVNULL,
            timeout=8,
        ).decode("utf-8", errors="ignore").strip()
        value = float((out.splitlines() or ["0"])[0])
        if 0 < value < 24 * 3600:
            duration = round(value, 1)
    except Exception:
        duration = 0.0
    if duration > 0:
        with _duration_lock:
            _duration_cache[url] = (duration, now)
            if len(_duration_cache) > 500:
                oldest = sorted(_duration_cache.items(), key=lambda kv: kv[1][1])[:100]
                for key, _ in oldest:
                    _duration_cache.pop(key, None)
    return jsonify({"duration": duration}), 200


@stream_bp.route('/stream.ts')
@stream_bp.route('/stream.mp4')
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
    name = (request.args.get('name') or '').strip()
    group = (request.args.get('group') or '').strip()
    logo = (request.args.get('logo') or '').strip()
    try:
        start_sec = max(0.0, float(request.args.get('start') or 0))
    except (TypeError, ValueError):
        start_sec = 0.0
    relay = _get_or_create_relay(url, name=name, group=group, logo=logo, start_offset=start_sec)
    start_seq = relay.subscribe(preview)
    unsub_done = [False]

    def unsub_once():
        if not unsub_done[0]:
            unsub_done[0] = True
            relay.unsubscribe(preview)

    if fmt == 'mp4':
        # Zero-CPU remux from shared MPEG-TS relay to fragmented MP4 for desktop Chrome /tv simulator
        cmd = [
            get_ffmpeg_binary(),
            '-hide_banner',
            '-loglevel', 'error',
            '-fflags', '+genpts',
            '-f', 'mpegts',
            '-i', 'pipe:0',
            '-c', 'copy',
            '-bsf:a', 'aac_adtstoasc',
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

        def cleanup_mp4():
            stop_feed[0] = True
            unregister_stream(mp4_proc)
            unsub_once()

        def feed_ts():
            try:
                for chunk in relay.iter_chunks(start_seq, on_close=unsub_once, preview=preview):
                    if stop_feed[0] or not mp4_proc.stdin:
                        break
                    mp4_proc.stdin.write(chunk)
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
        response = Response(relay.iter_chunks(start_seq, on_close=unsub_once, preview=preview), mimetype='video/MP2T')
        response.call_on_close(unsub_once)
        response.headers['Content-Disposition'] = 'inline; filename="stream.ts"'

    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    response.headers['X-Accel-Buffering'] = 'no'
    response.headers['Accept-Ranges'] = 'none'
    response.headers['Access-Control-Allow-Origin'] = '*'

    return response
