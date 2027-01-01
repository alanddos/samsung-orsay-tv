"""Tests for per-device watch attribution in shared stream relays (stage 1.4)."""
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

_TEST_ROOT = tempfile.mkdtemp(prefix="meutv_stream_device_")
os.environ.setdefault("MEUTV_DISABLE_BACKGROUND", "1")
os.environ["MEUTV_DISABLE_BACKGROUND"] = "1"
os.environ["CACHE_DIR"] = _TEST_ROOT
os.environ["PLAYLISTS_DIR"] = os.path.join(_TEST_ROOT, "playlists")

from core import device_scope, iptv_profile  # noqa: E402
from routes import stream as stream_mod  # noqa: E402
from routes.stream import StreamRelay  # noqa: E402

URL = "https://example.com/live/stream-device.ts"


class StreamDeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="case_", dir=_TEST_ROOT))
        os.environ["CACHE_DIR"] = str(self.tmp)
        os.environ["PLAYLISTS_DIR"] = str(self.tmp / "playlists")
        with device_scope._lock:
            device_scope._last_touch.clear()
        with stream_mod._relays_lock:
            stream_mod._active_relays.clear()
        with stream_mod._resolved_vod_lock:
            stream_mod._resolved_vod_cache.clear()

    def tearDown(self):
        with stream_mod._relays_lock:
            stream_mod._active_relays.clear()
        with stream_mod._resolved_vod_lock:
            stream_mod._resolved_vod_cache.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _bare_relay(self):
        relay = object.__new__(StreamRelay)
        relay.url = URL
        relay.name = "Canal"
        relay.group = "Esportes"
        relay.logo = ""
        relay._watch_session_devices = set()
        return relay

    def test_record_watch_for_each_active_device(self):
        relay = self._bare_relay()
        relay._record_watch_for({"web-a", "web-b"}, 12.0)

        cid = iptv_profile.channel_id_for_url(URL)
        map_a = iptv_profile.get_watch_map("web-a")
        map_b = iptv_profile.get_watch_map("web-b")
        self.assertEqual(map_a[cid]["watch_sec"], 12)
        self.assertEqual(map_a[cid]["sessions"], 1)
        self.assertEqual(map_b[cid]["watch_sec"], 12)
        self.assertEqual(map_b[cid]["sessions"], 1)
        self.assertEqual(iptv_profile.get_watch_map("default"), {})

        relay._record_watch_for({"web-a"}, 8.0)
        self.assertEqual(iptv_profile.get_watch_map("web-a")[cid]["watch_sec"], 20)
        self.assertEqual(iptv_profile.get_watch_map("web-a")[cid]["sessions"], 1)
        self.assertEqual(iptv_profile.get_watch_map("web-b")[cid]["watch_sec"], 12)

        relay._record_watch_for({"web-b"}, 5.0)
        self.assertEqual(iptv_profile.get_watch_map("web-b")[cid]["watch_sec"], 17)
        self.assertEqual(iptv_profile.get_watch_map("web-b")[cid]["sessions"], 1)

        relay._record_watch_for({"web-c"}, 6.0)
        self.assertEqual(iptv_profile.get_watch_map("web-c")[cid]["watch_sec"], 6)
        self.assertEqual(iptv_profile.get_watch_map("web-c")[cid]["sessions"], 1)

    def test_subscribe_tracks_real_subscribers_by_device(self):
        relay = object.__new__(StreamRelay)
        relay.lock = threading.Lock()
        relay.cond = threading.Condition(relay.lock)
        relay.chunks = []
        relay.seq = 0
        relay.subscribers = 0
        relay.real_subscribers = 0
        relay._saw_real_subscriber = False
        relay._device_subs = {}
        relay._seen_devices = set()
        relay.empty_since = None
        relay.done = False

        relay.subscribe(preview=False, device_id="web-a")
        relay.subscribe(preview=False, device_id="web-a")
        relay.subscribe(preview=True, device_id="web-b")
        self.assertEqual(relay.subscribers, 3)
        self.assertEqual(relay.real_subscribers, 2)
        self.assertEqual(relay._device_subs, {"web-a": 2})
        self.assertEqual(relay._seen_devices, {"web-a"})

        relay.unsubscribe(preview=False, device_id="web-a")
        self.assertEqual(relay._device_subs, {"web-a": 1})
        relay.unsubscribe(preview=False, device_id="web-a")
        self.assertEqual(relay._device_subs, {})
        relay.unsubscribe(preview=True, device_id="web-b")
        self.assertEqual(relay.subscribers, 0)
        self.assertEqual(relay.real_subscribers, 0)
        self.assertIsNotNone(relay.empty_since)

    def test_get_or_create_relay_receives_device_id(self):
        with mock.patch.object(stream_mod, "StreamRelay") as cls:
            fake = mock.MagicMock()
            fake.done = False
            cls.return_value = fake
            got = stream_mod._get_or_create_relay(URL, name="Canal", device_id="web-a")
            self.assertIs(got, fake)
            _, kwargs = cls.call_args
            self.assertEqual(kwargs["device_id"], "web-a")

            # Existing live relay is reused, but its original device_id is kept;
            # per-device attribution happens through subscribe().
            got2 = stream_mod._get_or_create_relay(URL, name="Canal", device_id="web-b")
            self.assertIs(got2, fake)
            self.assertEqual(cls.call_count, 1)

    def test_force_stop_unregisters_and_kills_process(self):
        relay = self._bare_relay()
        proc = mock.MagicMock()
        relay.proc = proc
        with mock.patch.object(stream_mod, "unregister_stream") as unreg, \
             mock.patch.object(stream_mod, "kill_process") as kill:
            relay.force_stop()
        self.assertTrue(relay._stop_flag)
        self.assertTrue(relay._clean_stop)
        unreg.assert_called_once_with(proc)
        kill.assert_called_once_with(proc)

    def test_seek_stops_stale_relay_for_same_device_only(self):
        stale_same = self._bare_relay()
        stale_same.lock = threading.Lock()
        stale_same.device_id = "web-a"
        stale_same._device_subs = {"web-a": 1}
        stale_same.force_stop = mock.MagicMock()

        other_dev = self._bare_relay()
        other_dev.lock = threading.Lock()
        other_dev.device_id = "web-b"
        other_dev._device_subs = {"web-b": 1}
        other_dev.force_stop = mock.MagicMock()

        with stream_mod._relays_lock:
            stream_mod._active_relays[f"{URL}|seek:100"] = stale_same
            stream_mod._active_relays[f"{URL}|seek:200"] = other_dev

        with mock.patch.object(stream_mod, "StreamRelay") as cls:
            new_relay = mock.MagicMock()
            new_relay.done = False
            cls.return_value = new_relay
            got = stream_mod._get_or_create_relay(
                URL, name="Serie EP1", start_offset=300, device_id="web-a"
            )

        self.assertIs(got, new_relay)
        stale_same.force_stop.assert_called_once()
        other_dev.force_stop.assert_not_called()
        with stream_mod._relays_lock:
            self.assertNotIn(f"{URL}|seek:100", stream_mod._active_relays)
            self.assertIn(f"{URL}|seek:200", stream_mod._active_relays)
            self.assertIs(stream_mod._active_relays[f"{URL}|seek:300"], new_relay)

    @staticmethod
    def _ts_pkt(pid: int, payload: bytes, pusi: bool = False, af: bytes = b"") -> bytes:
        afc = (0x20 if af else 0x00) | 0x10
        hdr = bytes([
            0x47,
            ((0x40 if pusi else 0x00) | ((pid >> 8) & 0x1F)),
            (pid & 0xFF),
            afc,
        ])
        body = hdr + af + payload
        if len(body) < 188:
            body += b"\xff" * (188 - len(body))
        return body[:188]

    def test_ts_chunker_aligns_and_indexes_keyframes(self):
        pat_sec = bytes([
            0x00, 0x00, 0xB0, 0x0D, 0x00, 0x01, 0xC1, 0x00, 0x00,
            0x00, 0x01, 0xF0, 0x00, 0x00, 0x00, 0x00, 0x00,
        ])
        pmt_sec = bytes([
            0x00, 0x02, 0xB0, 0x12, 0x00, 0x01, 0xC1, 0x00, 0x00,
            0xE1, 0x00, 0xF0, 0x00, 0x1B, 0xE1, 0x00, 0xF0, 0x00,
            0x00, 0x00, 0x00, 0x00,
        ])
        pat_pkt = self._ts_pkt(0x0000, pat_sec, pusi=True)
        pmt_pkt = self._ts_pkt(0x1000, pmt_sec, pusi=True)
        rai_pkt = self._ts_pkt(0x0100, b"\x00\x00\x01\xe0" + b"\xaa" * 160, pusi=True, af=bytes([7, 0x40, 0, 0, 0, 0, 0, 0]))
        pframe_pkt = self._ts_pkt(0x0100, b"\xbb" * 184)

        raw = b"\x00" * 57 + pat_pkt + pmt_pkt + pframe_pkt * 3 + rai_pkt + pframe_pkt * 4 + rai_pkt + pframe_pkt * 2
        chunker = stream_mod._TsKeyframeChunker()
        chunks = []
        for off in range(0, len(raw), 500):  # unaligned arbitrary reads
            chunks.extend(chunker.feed(raw[off:off + 500]))

        self.assertGreaterEqual(len(chunks), 3)
        for piece, hdr in chunks:
            self.assertEqual(len(piece) % 188, 0)
            self.assertEqual(piece[0], 0x47)
            if hdr is not None:
                self.assertEqual(hdr, pat_pkt + pmt_pkt)

        # Feed chunks into bare StreamRelay and verify subscribe lands on a GOP keyframe
        from collections import deque
        relay = self._bare_relay()
        relay.lock = threading.Lock()
        relay.cond = threading.Condition(relay.lock)
        relay.chunks = deque(maxlen=64)
        relay._gop_points = deque(maxlen=16)
        relay._gop_headers = {}
        relay.seq = 0
        relay.subscribers = 0
        relay.real_subscribers = 0
        relay._saw_real_subscriber = False
        relay._device_subs = {}
        relay._seen_devices = set()
        relay.empty_since = None
        relay.done = True
        for piece, hdr in chunks:
            relay.chunks.append((relay.seq, piece))
            if hdr is not None:
                relay._gop_points.append((relay.seq, hdr))
                relay._gop_headers[relay.seq] = hdr
            relay.seq += 1

        start_seq = relay.subscribe(preview=False, device_id="web-a")
        self.assertIn(start_seq, relay._gop_headers)
        emitted = b"".join(relay.iter_chunks(start_seq, preview=False, device_id="web-a"))
        self.assertTrue(emitted.startswith(pat_pkt + pmt_pkt + rai_pkt))

    def test_feed_hls_loop_never_replays_older_segment_after_advancing(self):
        from collections import deque

        relay = self._bare_relay()
        relay.lock = threading.Lock()
        relay.cond = threading.Condition(relay.lock)
        relay._stop_flag = False
        relay._sleep_interruptible = lambda _s: None

        ts_seg = lambda tag: (self._ts_pkt(0x0100, tag * 184) * 2)
        playlists = [
            (
                "http://cdn.test/live.m3u8",
                "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXT-X-MEDIA-SEQUENCE:100\n"
                "/seg_100.ts\n/seg_101.ts\n/seg_102.ts\n",
            ),
            # Poll 2: seq 101 is still on playlist (now returning 200), followed by 103
            (
                "http://cdn.test/live.m3u8",
                "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXT-X-MEDIA-SEQUENCE:101\n"
                "/seg_101.ts\n/seg_102.ts\n/seg_103.ts\n",
            ),
        ]
        poll_idx = [0]
        downloaded_urls = []

        def fake_fetch(_url, timeout=6.0):
            if poll_idx[0] >= len(playlists):
                return "http://cdn.test/live.m3u8", "#EXTM3U\n#EXT-X-ENDLIST\n"
            res = playlists[poll_idx[0]]
            poll_idx[0] += 1
            return res

        class FakeResp:
            def __init__(self, status, data):
                self.status = status
                self._buf = data

            def read(self, _n):
                out = self._buf
                self._buf = b""
                return out

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        seg_101_calls = [0]

        def fake_urlopen(req, timeout=8.0, context=None):
            u = req.full_url
            downloaded_urls.append(u)
            if u.endswith("seg_101.ts"):
                seg_101_calls[0] += 1
                if seg_101_calls[0] <= 2:  # fail initial + short retry
                    return FakeResp(502, b"")
                return FakeResp(200, ts_seg(b"B"))
            return FakeResp(200, ts_seg(b"A"))

        class FakeProc:
            def __init__(self):
                import io
                self.stdin = io.BytesIO()
                # Prevent _stdin_writer close() from discarding buffer before assertion
                self.stdin.close = lambda: None

            def poll(self):
                return None

        proc = FakeProc()
        init_base, init_txt = fake_fetch("http://cdn.test/live.m3u8")
        with mock.patch.object(stream_mod, "_fetch_text_follow_redirect", side_effect=fake_fetch), \
             mock.patch.object(stream_mod, "safe_urlopen", side_effect=fake_urlopen), \
             mock.patch.object(stream_mod, "is_safe_remote_url", side_effect=lambda u: u):
            relay._feed_hls_loop("http://cdn.test/live.m3u8", proc, init_base, init_txt)

        # seg_101 failed before advancing to seg_102, so poll 2 MUST NOT re-download seg_101 after seg_102!
        saw_102 = False
        replayed_101_after_102 = []
        for u in downloaded_urls:
            if u.endswith("seg_102.ts"):
                saw_102 = True
            elif saw_102 and u.endswith("seg_101.ts"):
                replayed_101_after_102.append(u)
        self.assertEqual(replayed_101_after_102, [], f"Re-fetched older seg_101 after seg_102: {downloaded_urls}")
        self.assertTrue(any(u.endswith("seg_103.ts") for u in downloaded_urls))
        stdin_bytes = proc.stdin.getvalue()
        self.assertEqual(len(stdin_bytes) % 188, 0)
        self.assertEqual(stdin_bytes.count(ts_seg(b"A")), 3)  # seg 100, 102, 103
        self.assertEqual(stdin_bytes.count(ts_seg(b"B")), 0)  # failed 101 never injected later

    def test_build_ffmpeg_cmd_uses_fast_probe_for_hls_pipe(self):
        relay = self._bare_relay()
        relay.start_offset = 0.0
        cmd = relay._build_ffmpeg_cmd("https://example.com/live/ch.m3u8", stdin_pipe=True)
        self.assertIn("-probesize", cmd)
        self.assertEqual(cmd[cmd.index("-probesize") + 1], "250000")
        self.assertIn("-analyzeduration", cmd)
        self.assertEqual(cmd[cmd.index("-analyzeduration") + 1], "600000")
        self.assertNotIn("-readrate", cmd)

    def test_read_loop_retries_once_after_transient_zero_byte_failure(self):
        import io
        from collections import deque

        relay = self._bare_relay()
        relay.key = URL
        relay.device_id = "web-a"
        relay.start_offset = 0.0
        relay.candidate_urls = [URL]
        relay.lock = threading.Lock()
        relay.cond = threading.Condition(relay.lock)
        relay.chunks = deque(maxlen=64)
        relay._gop_points = deque(maxlen=16)
        relay._gop_headers = {}
        relay.seq = 0
        relay.subscribers = 1
        relay.real_subscribers = 1
        relay._saw_real_subscriber = True
        relay._device_subs = {"web-a": 1}
        relay._seen_devices = {"web-a"}
        relay.empty_since = None
        relay.done = False
        relay.proc = None
        relay.sid = 1
        relay.err_lines = deque(maxlen=6)
        relay._stop_flag = False
        relay._clean_stop = False
        relay._offline_timeout = False
        relay._start_wall = time.time()
        relay._upstream_alive_ts = relay._start_wall
        relay._reported_watch_sec = 0.0
        relay._sleep_interruptible = mock.MagicMock()

        pkt = self._ts_pkt(0x0100, b"\xaa" * 184)
        proc1 = mock.MagicMock(stdout=io.BytesIO(b""))
        proc2 = mock.MagicMock(stdout=io.BytesIO(pkt * 2))

        with mock.patch.object(relay, "_launch_ffmpeg", side_effect=[proc1, proc2]) as launch, \
             mock.patch.object(stream_mod, "unregister_stream"), \
             mock.patch.object(stream_mod, "kill_process"), \
             mock.patch.object(stream_mod.stream_tracker, "record_chunk"), \
             mock.patch.object(stream_mod.stream_tracker, "end_stream", return_value={"bytes_sent": 376, "elapsed_s": 2.0, "avg_kbps": 1500.0, "ttfb_ms": 500, "stalls": 0}), \
             mock.patch.object(stream_mod.stream_tracker, "mark_offline") as mark_off:
            relay._read_loop()

        self.assertEqual(launch.call_count, 2)
        relay._sleep_interruptible.assert_called_once_with(1.5)
        mark_off.assert_not_called()
        self.assertGreater(relay.seq, 0)

    def test_vod_url_classification_and_direct_fmp4_cmd_has_no_genpts_or_mpegts(self):
        self.assertTrue(stream_mod._is_vod_url("https://cdn.example.com/series/ep02.mp4"))
        self.assertTrue(stream_mod._is_vod_url("https://cdn.example.com/movie/film.mkv"))
        self.assertTrue(stream_mod._is_direct_browser_vod_url("https://cdn.example.com/series/ep02.mp4"))
        self.assertFalse(stream_mod._is_direct_browser_vod_url("https://cdn.example.com/series/ep02.mkv"))
        self.assertFalse(stream_mod._is_vod_url("https://cdn.example.com/live/ch.ts"))
        self.assertFalse(stream_mod._is_vod_url("https://cdn.example.com/live/ch.m3u8"))

        cmd = stream_mod._build_direct_vod_fmp4_cmd(
            "https://cdn.example.com/series/ep02.mp4",
            start_offset=600,
            v_codec="h264",
            a_codec="aac",
        )
        self.assertIn("-noaccurate_seek", cmd)
        self.assertIn("-ss", cmd)
        self.assertLess(cmd.index("-noaccurate_seek"), cmd.index("-ss"))
        self.assertEqual(cmd[cmd.index("-ss") + 1], "600")
        self.assertNotIn("mpegts", cmd)
        self.assertNotIn("+genpts", " ".join(cmd))
        self.assertNotIn("-readrate", cmd)
        self.assertEqual(cmd[cmd.index("-f") + 1], "mp4")

    def test_stream_vod_mp4_uses_range_passthrough_at_start_zero(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep02.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")

        class _FakeHeaders:
            def __init__(self):
                self._d = {
                    "Content-Type": "video/mp4",
                    "Content-Length": "10",
                    "Content-Range": "bytes 0-9/100",
                    "Accept-Ranges": "bytes",
                }

            def get(self, k, default=None):
                return self._d.get(k, default)

        class _FakeUpstream:
            status = 206
            headers = _FakeHeaders()

            def __init__(self):
                self._chunks = [b"0123456789", b""]

            def read(self, _n=65536):
                return self._chunks.pop(0) if self._chunks else b""

            def close(self):
                pass

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._get_or_create_relay") as mk_relay, \
             mock.patch("routes.stream.urllib.request.urlopen", return_value=_FakeUpstream()):
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=0-9"},
            )
            body = resp.get_data()

        mk_relay.assert_not_called()
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(body, b"0123456789")
        self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")
        self.assertEqual(resp.headers.get("Content-Range"), "bytes 0-9/100")

    def test_stream_vod_mp4_retries_after_transient_429(self):
        import base64
        import urllib.error
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep04.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")

        class _FakeHeaders:
            def __init__(self):
                self._d = {
                    "Content-Type": "video/mp4",
                    "Content-Length": "4",
                    "Content-Range": "bytes 0-3/100",
                    "Accept-Ranges": "bytes",
                }

            def get(self, k, default=None):
                return self._d.get(k, default)

        class _FakeUpstream:
            status = 206
            headers = _FakeHeaders()

            def __init__(self):
                self._chunks = [b"data", b""]

            def read(self, _n=65536):
                return self._chunks.pop(0) if self._chunks else b""

            def close(self):
                pass

        err_429 = urllib.error.HTTPError(vod_url, 429, "Too Many Requests", {}, None)
        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._sleep") as slp, \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=[err_429, _FakeUpstream()]) as uop:
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=0-3"},
            )
            body = resp.get_data()

        self.assertEqual(resp.status_code, 206)
        self.assertEqual(body, b"data")
        self.assertEqual(uop.call_count, 2)
        slp.assert_called_once()

    def _truncating_vod_factory(self, payload, cap=37, final_url=None):
        """Fake upstream that honours Range but closes every connection after `cap` bytes."""
        state = {"ranges": [], "urls": []}
        import re as _re

        class _Hdrs:
            def __init__(self, d):
                self._d = d

            def get(self, k, default=None):
                return self._d.get(k, default)

        class _Resp:
            def __init__(self, start, end, resp_url):
                self.status = 206
                self.headers = _Hdrs({
                    "Content-Type": "video/mp4",
                    "Content-Length": str(end - start + 1),
                    "Content-Range": "bytes %d-%d/%d" % (start, end, len(payload)),
                    "Accept-Ranges": "bytes",
                })
                self._pos = start
                self._end = end
                self._budget = cap
                self._url = resp_url

            def geturl(self):
                return self._url

            def read(self, n=65536):
                if self._budget <= 0 or self._pos > self._end:
                    return b""
                take = min(int(n), self._end - self._pos + 1, self._budget)
                if take <= 0:
                    return b""
                chunk = payload[self._pos:self._pos + take]
                self._pos += take
                self._budget -= take
                return chunk

            def close(self):
                pass

        def _open(req, timeout=None, context=None):
            req_url = getattr(req, "full_url", "")
            state["urls"].append(req_url)
            rng = req.get_header("Range") or "bytes=0-"
            m = _re.match(r"bytes=(\d+)-(\d*)", rng)
            if m:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else len(payload) - 1
            else:
                ms = _re.match(r"bytes=-(\d+)$", rng)
                start = max(0, len(payload) - int(ms.group(1))) if ms else 0
                end = len(payload) - 1
            end = min(end, len(payload) - 1)
            state["ranges"].append((start, end))
            return _Resp(start, end, final_url or req_url)

        return _open, state

    def test_stream_vod_mp4_stitches_truncated_upstream_ranges(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep05.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        payload = bytes((i * 7 + 13) % 251 for i in range(500))
        opener, upstream_state = self._truncating_vod_factory(payload)

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._VOD_STITCH_WINDOW", 64), \
             mock.patch("routes.stream._VOD_STITCH_PREFETCH", 256), \
             mock.patch("routes.stream._VOD_STITCH_CHUNK", 32), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=opener):
            resp = client.get(f"/stream.ts?b64={b64}&fmt=mp4")
            body = resp.get_data()

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(body, payload)
        self.assertEqual(resp.headers.get("Content-Length"), "500")
        self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")
        self.assertNotIn("Content-Range", resp.headers)
        ranges = upstream_state["ranges"]
        self.assertGreater(len(ranges), 5)
        self.assertEqual(ranges[0][0], 0)
        # Every upstream retry continues exactly from the previous truncated point.
        covered = 0
        for start, end in sorted(ranges):
            self.assertLessEqual(start, covered)
            covered = max(covered, end + 1)
        self.assertGreaterEqual(covered, len(payload))

    def test_stream_vod_mp4_stitches_explicit_range_with_content_range(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep06.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        payload = bytes((i * 11 + 3) % 253 for i in range(500))
        opener, upstream_state = self._truncating_vod_factory(payload, cap=29)

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._VOD_STITCH_WINDOW", 64), \
             mock.patch("routes.stream._VOD_STITCH_PREFETCH", 192), \
             mock.patch("routes.stream._VOD_STITCH_CHUNK", 24), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=opener):
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=100-299"},
            )
            body = resp.get_data()

        self.assertEqual(resp.status_code, 206)
        self.assertEqual(body, payload[100:300])
        self.assertEqual(resp.headers.get("Content-Length"), "200")
        self.assertEqual(resp.headers.get("Content-Range"), "bytes 100-299/500")
        self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")
        ranges = upstream_state["ranges"]
        self.assertGreater(len(ranges), 3)
        self.assertTrue(all(100 <= start <= end <= 299 for start, end in ranges))
        self.assertEqual(ranges[0][0], 100)

    def test_stream_vod_mp4_stitches_full_body_without_client_range(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep07.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        payload = bytes((i * 5 + 7) % 249 for i in range(500))
        opener, upstream_state = self._truncating_vod_factory(payload, cap=33)

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._VOD_STITCH_WINDOW", 64), \
             mock.patch("routes.stream._VOD_STITCH_PREFETCH", 128), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=opener):
            resp = client.get(f"/stream.ts?b64={b64}&fmt=mp4")
            body = resp.get_data()

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(body, payload)
        self.assertEqual(resp.headers.get("Content-Length"), "500")
        self.assertNotIn("Content-Range", resp.headers)
        self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")
        self.assertGreater(len(upstream_state["ranges"]), 3)

    def test_stream_vod_mp4_stitches_suffix_range(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep08.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        payload = bytes((i * 13 + 1) % 251 for i in range(500))
        opener, upstream_state = self._truncating_vod_factory(payload, cap=19)

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._VOD_STITCH_WINDOW", 48), \
             mock.patch("routes.stream._VOD_STITCH_PREFETCH", 96), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=opener):
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=-100"},
            )
            body = resp.get_data()

        self.assertEqual(resp.status_code, 206)
        self.assertEqual(body, payload[-100:])
        self.assertEqual(resp.headers.get("Content-Length"), "100")
        self.assertEqual(resp.headers.get("Content-Range"), "bytes 400-499/500")
        self.assertEqual(upstream_state["ranges"][0][0], 400)

    def test_stream_vod_mp4_prefers_resolved_redirect_url_for_ranges(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/redir/anime_ep09.mp4"
        final_url = "https://edge.example.net/final/anime_ep09.mp4?sig=abc"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        payload = bytes((i * 17 + 5) % 247 for i in range(400))
        opener, upstream_state = self._truncating_vod_factory(payload, cap=31, final_url=final_url)

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._VOD_STITCH_WINDOW", 64), \
             mock.patch("routes.stream._VOD_STITCH_PREFETCH", 128), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=opener):
            resp = client.get(f"/stream.ts?b64={b64}&fmt=mp4")
            body = resp.get_data()

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(body, payload)
        urls = upstream_state["urls"]
        self.assertGreater(len(urls), 3)
        self.assertEqual(urls[0], vod_url)
        self.assertTrue(all(u == final_url for u in urls[1:]), urls)

    def test_vod_stitch_slow_start_prefetches_only_two_windows_until_first_delivered(self):
        fn = stream_mod._vod_stitch_window_allowed
        start, window, prefetch = 0, 100, 800
        self.assertTrue(fn(0, start, start, window, prefetch))
        self.assertTrue(fn(1, start, start, window, prefetch))
        self.assertFalse(fn(2, start, start, window, prefetch))
        self.assertFalse(fn(2, start + window - 1, start, window, prefetch))
        self.assertTrue(fn(2, start + window, start, window, prefetch))
        self.assertTrue(fn(3, start + window, start, window, prefetch))
        self.assertFalse(fn(20, start + window, start, window, prefetch))
        # Relative to an explicit seek/range start.
        base = 4096
        self.assertTrue(fn(1, base, base, window, prefetch))
        self.assertFalse(fn(2, base, base, window, prefetch))
        self.assertTrue(fn(2, base + window, base, window, prefetch))

    def test_stream_vod_mp4_returns_416_from_upstream(self):
        import base64
        import urllib.error
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep10.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        err_416 = urllib.error.HTTPError(
            vod_url, 416, "Range Not Satisfiable", {"Content-Range": "bytes */500"}, None
        )

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=err_416):
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=900-1000"},
            )

        self.assertEqual(resp.status_code, 416)
        self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")
        self.assertEqual(resp.headers.get("Content-Range"), "bytes */500")
        self.assertEqual(resp.get_data(), b"")

    def test_stream_vod_mp4_falls_back_to_single_shot_without_range_support(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep11.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        payload = bytes((i * 3 + 9) % 239 for i in range(300))
        calls = {"n": 0}

        class _Hdrs:
            def get(self, k, default=None):
                return {
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(payload)),
                    "Accept-Ranges": "none",
                }.get(k, default)

        class _Resp:
            status = 200
            headers = _Hdrs()

            def __init__(self):
                self._chunks = [payload[:120], payload[120:], b""]

            def geturl(self):
                return vod_url

            def read(self, _n=65536):
                return self._chunks.pop(0) if self._chunks else b""

            def close(self):
                pass

        def _open(req, timeout=None, context=None):
            calls["n"] += 1
            return _Resp()

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=_open):
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=0-"},
            )
            body = resp.get_data()

        self.assertEqual(calls["n"], 1)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(body, payload)
        self.assertEqual(resp.headers.get("Content-Length"), str(len(payload)))
        self.assertEqual(resp.headers.get("Accept-Ranges"), "none")

    def test_stream_vod_mp4_rejects_empty_content_length_zero_and_never_marks_offline(self):
        import base64
        from server import app

        vod_url = "https://feliz.example.net/series/ep09_empty.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        state = {"calls": 0, "closed": 0}

        class _Hdrs:
            def get(self, k, default=None):
                return {"Content-Type": "video/mp4", "Content-Length": "0"}.get(k, default)

        class _EmptyResp:
            status = 200
            headers = _Hdrs()

            def geturl(self):
                return vod_url

            def read(self, _n=65536):
                return b""

            def close(self):
                state["closed"] += 1

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()
                return False

        def _open(req, timeout=None, context=None):
            state["calls"] += 1
            return _EmptyResp()

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=_open), \
             mock.patch("routes.stream.stream_tracker.mark_offline") as mark_off, \
             mock.patch("routes.stream.catalog_db.note_host_probe") as note_probe:
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=0-"},
            )
            body = resp.get_data()

        self.assertEqual(resp.status_code, 502)
        self.assertEqual(body, b"")
        self.assertGreaterEqual(state["calls"], 2)
        self.assertGreater(state["closed"], 0)
        mark_off.assert_not_called()
        note_probe.assert_any_call(vod_url, ok=False, status_code=502)

    def test_stream_vod_mp4_forgets_stale_redirect_on_empty_200(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/redir_ep13.mp4"
        stale_final = "https://edge.example.net/final/redir_ep13.mp4?sig=old"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        payload = b"0123456789"
        seen = []
        stream_mod._remember_vod_final_url(vod_url, stale_final)

        class _Hdrs:
            def __init__(self, cl):
                self._d = {
                    "Content-Type": "video/mp4",
                    "Content-Length": str(cl),
                    "Content-Range": "bytes 0-9/10",
                    "Accept-Ranges": "bytes",
                }

            def get(self, k, default=None):
                return self._d.get(k, default)

        class _EmptyResp:
            status = 200
            headers = _Hdrs(0)

            def geturl(self):
                return stale_final

            def read(self, _n=65536):
                return b""

            def close(self):
                pass

        class _RangeResp:
            status = 206
            headers = _Hdrs(len(payload))

            def __init__(self):
                self._chunks = [payload, b""]

            def geturl(self):
                return vod_url

            def read(self, _n=65536):
                return self._chunks.pop(0) if self._chunks else b""

            def close(self):
                pass

        def _open(req, timeout=None, context=None):
            u = getattr(req, "full_url", "")
            seen.append(u)
            return _EmptyResp() if u == stale_final else _RangeResp()

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=_open):
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=0-9"},
            )
            body = resp.get_data()

        self.assertEqual(resp.status_code, 206)
        self.assertEqual(body, payload)
        self.assertEqual(seen[0], stale_final)
        self.assertIn(vod_url, seen)
        self.assertEqual(stream_mod._get_cached_vod_final_url(vod_url), "")

    def test_stream_vod_mp4_404_does_not_mark_channel_offline(self):
        import base64
        import urllib.error
        from server import app

        vod_url = "https://cdn.example.com/series/missing_ep14.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        err_404 = urllib.error.HTTPError(vod_url, 404, "Not Found", {}, None)

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._sleep", return_value=None), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=err_404), \
             mock.patch("routes.stream.stream_tracker.mark_offline") as mark_off:
            resp = client.get(
                f"/stream.ts?b64={b64}&fmt=mp4",
                headers={"Range": "bytes=0-"},
            )

        self.assertEqual(resp.status_code, 404)
        mark_off.assert_not_called()

    def test_stream_vod_mp4_head_returns_upstream_headers_without_streaming(self):
        import base64
        from server import app

        vod_url = "https://cdn.example.com/series/anime_ep12.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        state = {"closed": False, "calls": 0}

        class _Hdrs:
            def get(self, k, default=None):
                return {
                    "Content-Type": "video/mp4",
                    "Content-Length": "500",
                    "Accept-Ranges": "bytes",
                }.get(k, default)

        class _Resp:
            status = 200
            headers = _Hdrs()

            def geturl(self):
                return vod_url

            def read(self, _n=65536):
                raise AssertionError("HEAD must not stream body")

            def close(self):
                state["closed"] = True

        def _open(req, timeout=None, context=None):
            state["calls"] += 1
            return _Resp()

        client = app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream.urllib.request.urlopen", side_effect=_open):
            resp = client.head(f"/stream.ts?b64={b64}&fmt=mp4")

        self.assertEqual(state["calls"], 1)
        self.assertTrue(state["closed"])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("Content-Length"), "500")
        self.assertEqual(resp.headers.get("Accept-Ranges"), "bytes")

    def test_encrypted_hls_variant_uses_native_ffmpeg(self):
        master = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nvariant.m3u8\n"
        variant = "#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"k.key\"\n#EXTINF:5,\nseg1.ts\n"
        relay = stream_mod.StreamRelay("https://pluto.test/master.m3u8")

        class _FakeStdout:
            def __init__(self):
                self._chunks = [b"\x47" * 188, b""]

            def read(self, _n=32768):
                return self._chunks.pop(0) if self._chunks else b""

        class _FakeProc:
            def __init__(self):
                self.stdout = _FakeStdout()
                self.stderr = None

            def poll(self):
                return None

        called_stdin_pipes = []

        def fake_launch(_target_url, stdin_pipe=False):
            called_stdin_pipes.append(stdin_pipe)
            return _FakeProc()

        def fake_fetch(u, timeout=4.0):
            if "variant.m3u8" in u:
                return u, variant
            return u, master

        relay._finish = lambda: None
        try:
            with mock.patch("routes.stream._fetch_text_follow_redirect", side_effect=fake_fetch), \
                 mock.patch.object(relay, "_launch_ffmpeg", side_effect=fake_launch), \
                 mock.patch("routes.stream.unregister_stream"), \
                 mock.patch("routes.stream.kill_process"), \
                 mock.patch("routes.stream.stream_tracker"):
                relay._read_loop()
        finally:
            relay.force_stop()

        self.assertEqual(called_stdin_pipes, [False])

    def test_stream_tracker_scopes_active_stats_and_offline_by_device_and_cid(self):
        from core.channel_health import LiveStreamTracker

        tracker = LiveStreamTracker()
        sid_a = tracker.begin_stream("Canal A", "iptv", url="https://ex.com/a.ts", device_id="dev-a")
        tracker.record_chunk(sid_a, 131072)
        sid_b = tracker.begin_stream("Canal B", "iptv", url="https://ex.com/b.ts", device_id="dev-b")

        stats_a = tracker.get_active_stats(device_id="dev-a")
        stats_b = tracker.get_active_stats(device_id="dev-b")
        self.assertTrue(stats_a["active"])
        self.assertEqual(stats_a["title"], "Canal A")
        self.assertEqual(stats_a["bytes_sent"], 131072)
        self.assertTrue(stats_b["active"])
        self.assertEqual(stats_b["title"], "Canal B")
        self.assertEqual(stats_b["bytes_sent"], 0)

        tracker.mark_offline(url="https://ex.com/b.ts", reason="404")
        stats_b2 = tracker.get_active_stats(device_id="dev-b")
        self.assertEqual(stats_b2["offline_reason"], "404")

        # Restarting Canal B immediately clears its offline marker
        tracker.end_stream(sid_b)
        sid_b2 = tracker.begin_stream("Canal B", "iptv", url="https://ex.com/b.ts", device_id="dev-b")
        stats_b3 = tracker.get_active_stats(device_id="dev-b")
        self.assertEqual(stats_b3["offline_cid"], "")
        tracker.end_stream(sid_b2)
        tracker.end_stream(sid_a)

    def test_active_viewers_dedupe_anonymous_shared_relay_against_tracked_viewer(self):
        from core.channel_health import LiveStreamTracker

        tracker = LiveStreamTracker()
        channel_url = "https://ex.com/live/hbo.ts"
        tracker.begin_stream("HBO XTREME HD", "iptv", url=channel_url)
        tracker.touch_viewer(
            "web-alan",
            account_id="tk-alan",
            account_name="Alan",
            device_id="web-alan",
            client="web",
            title="HBO XTREME HD",
            kind="iptv",
            url=channel_url,
            state="playing",
        )
        viewers = tracker.get_active_viewers()
        self.assertEqual(len(viewers), 1)
        self.assertEqual(viewers[0]["account_name"], "Alan")
        self.assertEqual(viewers[0]["device_id"], "web-alan")

        # Two real viewers on the same shared relay must remain two rows, no anonymous row.
        tracker.touch_viewer(
            "web-sala",
            account_id="tk-alan",
            account_name="Alan",
            device_id="web-sala",
            client="web",
            title="HBO XTREME HD",
            kind="iptv",
            url=channel_url,
            state="playing",
        )
        viewers2 = tracker.get_active_viewers()
        self.assertEqual(len(viewers2), 2)
        self.assertEqual({v["device_id"] for v in viewers2}, {"web-alan", "web-sala"})

        # A stream with no tracked viewer still appears (e.g. legacy TV without heartbeat).
        tracker.begin_stream("Canal TV", "iptv", url="https://ex.com/live/tv.ts")
        viewers3 = tracker.get_active_viewers()
        self.assertEqual(len(viewers3), 3)
        self.assertTrue(any(v["title"] == "Canal TV" and not v["device_id"] for v in viewers3))

    def test_reap_loop_empty_subscribers_marks_clean_stop_without_offline(self):
        from collections import deque

        relay = object.__new__(StreamRelay)
        relay.url = URL
        relay.key = URL
        relay.device_id = "dev-a"
        relay.start_offset = 0.0
        relay.lock = threading.Lock()
        relay.cond = threading.Condition(relay.lock)
        relay.chunks = deque(maxlen=16)
        relay._gop_points = deque(maxlen=8)
        relay._gop_headers = {}
        relay.seq = 0
        relay.subscribers = 0
        relay.real_subscribers = 0
        relay._saw_real_subscriber = True
        relay._device_subs = {}
        relay._seen_devices = {"dev-a"}
        relay.empty_since = time.time() - 5.0
        relay.done = False
        relay.proc = None
        relay.sid = 99
        relay.err_lines = deque(maxlen=6)
        relay._stop_flag = False
        relay._clean_stop = False
        relay._offline_timeout = False
        relay._start_wall = time.time() - 5.0
        relay._upstream_alive_ts = relay._start_wall
        relay._reported_watch_sec = 0.0

        with mock.patch("routes.stream._sleep", return_value=None):
            relay._reap_loop()

        self.assertTrue(relay._stop_flag)
        self.assertTrue(relay._clean_stop)
        self.assertFalse(relay._offline_timeout)

        with mock.patch("routes.stream.stream_tracker.end_stream", return_value={"cid": "c1", "bytes_sent": 0, "elapsed_s": 1.0, "avg_kbps": 0.0, "ttfb_ms": 0, "stalls": 0}), \
             mock.patch("routes.stream.stream_tracker.mark_offline") as mark_off:
            relay._finish()
        mark_off.assert_not_called()

    def test_select_upstream_url_load_balances_least_loaded_mirror_and_preserves_shared_relay(self):
        fake_relay = mock.MagicMock(url="https://host-a.example/live/1.ts", done=False)
        row_b = {
            "url": "https://host-a.example/live/2.ts",
            "quality": "1080p",
            "health": "ok",
            "fallbacks": [
                {"url": "https://host-sd.example/live/2.ts", "quality": "SD", "health": "ok"},
                {"url": "https://host-b.example/live/2.ts", "quality": "1080p", "health": "ok"},
            ],
        }
        vod_row = {
            "url": "https://host-a.example/movie/9.mp4",
            "quality": "1080p",
            "health": "ok",
            "fallbacks": [
                {"url": "https://host-b.example/movie/9.mp4", "quality": "1080p", "health": "ok"},
            ],
        }

        with mock.patch.dict(stream_mod._active_relays, {"https://host-a.example/live/1.ts": fake_relay}, clear=True), \
             mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream.catalog_db.db_exists", return_value=True), \
             mock.patch("routes.stream.catalog_db.get_dead_hosts", return_value=[]), \
             mock.patch("routes.stream.catalog_db.find_mirrors_by_names", return_value={}):
            # Same channel URL reuses active shared relay without swapping host.
            same_u, same_reason = stream_mod._select_upstream_url("https://host-a.example/live/1.ts", name="Canal A")
            self.assertEqual(same_u, "https://host-a.example/live/1.ts")
            self.assertEqual(same_reason, "")

            # Different channel on busy host-a balances to idle host-b with matching 1080p quality (skips SD).
            with mock.patch("routes.stream.catalog_db.get_channels_by_urls", return_value=[row_b]):
                bal_u, bal_reason = stream_mod._select_upstream_url("https://host-a.example/live/2.ts", name="Canal B")
            self.assertEqual(bal_u, "https://host-b.example/live/2.ts")
            self.assertEqual(bal_reason, "balanced")

            # Lower-quality mirror only stays untouched when host-a is alive.
            sd_only = {**row_b, "fallbacks": [{"url": "https://host-sd.example/live/2.ts", "quality": "SD", "health": "ok"}]}
            with mock.patch("routes.stream.catalog_db.get_channels_by_urls", return_value=[sd_only]):
                keep_u, keep_reason = stream_mod._select_upstream_url("https://host-a.example/live/2.ts", name="Canal B")
            self.assertEqual(keep_u, "https://host-a.example/live/2.ts")
            self.assertEqual(keep_reason, "")

            # VOD balancing pins the selected mirror so subsequent mid-file Range requests stay on the same file.
            with stream_mod._balanced_vod_lock:
                stream_mod._balanced_vod_cache.clear()
            with mock.patch("routes.stream.catalog_db.get_channels_by_urls", return_value=[vod_row]):
                v1, v1_reason = stream_mod._select_upstream_url("https://host-a.example/movie/9.mp4", name="Filme 9", range_hdr="bytes=0-")
                self.assertEqual(v1, "https://host-b.example/movie/9.mp4")
                self.assertEqual(v1_reason, "balanced")
                # Even if host-b becomes busy later, Range bytes=500000- sticks to host-b.
                with stream_mod._active_vod_lock:
                    stream_mod._active_vod_hosts["host-b.example"] = 3
                try:
                    v2, _ = stream_mod._select_upstream_url("https://host-a.example/movie/9.mp4", name="Filme 9", range_hdr="bytes=500000-")
                    self.assertEqual(v2, "https://host-b.example/movie/9.mp4")
                finally:
                    with stream_mod._active_vod_lock:
                        stream_mod._active_vod_hosts.clear()
                    with stream_mod._balanced_vod_lock:
                        stream_mod._balanced_vod_cache.clear()

        # Dead host quarantine swaps when an alive mirror exists, and falls back to the
        # direct upstream URL instead of blind-returning None when no mirror is alive.
        with mock.patch.dict(stream_mod._active_relays, {}, clear=True), \
             mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream.catalog_db.db_exists", return_value=True), \
             mock.patch("routes.stream.catalog_db.get_dead_hosts", return_value=["dead-a.example"]), \
             mock.patch("routes.stream.catalog_db.find_mirrors_by_names", return_value={}), \
             mock.patch("routes.stream.catalog_db.get_channels_by_urls", return_value=[{
                 "url": "https://dead-a.example/live/3.ts",
                 "quality": "720p",
                 "health": "ok",
                 "fallbacks": [{"url": "https://alive-c.example/live/3.ts", "quality": "SD", "health": "unknown"}],
             }]):
            rescued, r_reason = stream_mod._select_upstream_url("https://dead-a.example/live/3.ts", name="Canal C")
            self.assertEqual(rescued, "https://alive-c.example/live/3.ts")
            self.assertEqual(r_reason, "dead_host")

        with mock.patch.dict(stream_mod._active_relays, {}, clear=True), \
             mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream.catalog_db.db_exists", return_value=True), \
             mock.patch("routes.stream.catalog_db.get_dead_hosts", return_value=["dead-a.example"]), \
             mock.patch("routes.stream.catalog_db.find_mirrors_by_names", return_value={}), \
             mock.patch("routes.stream.catalog_db.get_channels_by_urls", return_value=[]):
            fallback_u, fb_reason = stream_mod._select_upstream_url("https://dead-a.example/series/1.mp4", name="Serie X")
            self.assertEqual(fallback_u, "https://dead-a.example/series/1.mp4")
            self.assertEqual(fb_reason, "")

    def test_iptv_profile_normalizes_duplicated_logo_origin(self):
        dirty = "http://192.168.100.73:7833http://192.168.100.73:7833/logo?b64=aHR0cDovL3gveS5wbmc="
        self.assertEqual(iptv_profile._clean_logo(dirty), "/logo?b64=aHR0cDovL3gveS5wbmc=")
        iptv_profile.record_iptv_watch(
            "http://example.com/series/1.mp4",
            delta_sec=10,
            name="Ep 1",
            group="Anime",
            logo=dirty,
            device_id="tv-logo-fix",
        )
        iptv_profile.update_channel_meta(
            "http://example.com/series/1.mp4",
            logo="http://192.168.100.73:7833/logo?b64=aHR0cDovL3gveS5wbmc=",
            device_id="tv-logo-fix",
        )
        prof = iptv_profile._load_profile_locked("tv-logo-fix")
        ch = next(iter(prof["channels"].values()))
        self.assertEqual(ch["logo"], "/logo?b64=aHR0cDovL3gveS5wbmc=")
        favs = iptv_profile.get_favorites_summary(device_id="tv-logo-fix")
        self.assertEqual(len(favs), 1)
        self.assertEqual(favs[0]["logo"], "/logo?b64=aHR0cDovL3gveS5wbmc=")

    def test_vod_403_marks_channel_bad_quietly_without_spawning_fmp4_or_sse_toast(self):
        import base64
        import urllib.error
        from flask import Flask
        from core.channel_health import health_registry

        vod_url = "http://cdn.example.net/series/u/p/5460731.mp4"
        with health_registry._lock:
            saved_event = health_registry.iptv_event
        health_registry.iptv_event = ""
        try:
            test_app = Flask("vod403test")
            test_app.register_blueprint(stream_mod.stream_bp)
            b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
            err403 = urllib.error.HTTPError(vod_url, 403, "Forbidden", {}, None)
            with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
                 mock.patch("routes.stream.catalog_db.get_dead_hosts", return_value=[]), \
                 mock.patch("routes.stream.catalog_db.get_dead_vod_hosts", return_value=[]), \
                 mock.patch("routes.stream.catalog_db.note_host_probe"), \
                 mock.patch("routes.stream.urllib.request.urlopen", side_effect=err403), \
                 mock.patch("routes.stream._stream_vod_fmp4") as mock_fmp4:
                with test_app.test_client() as client:
                    resp = client.get(f"/stream.ts?b64={b64}&fmt=mp4&preview=0")
                self.assertEqual(resp.status_code, 403)
                mock_fmp4.assert_not_called()

            rec = health_registry.get_record(vod_url)
            self.assertEqual(rec.get("status"), "bad")
            self.assertNotIn("indisponivel", health_registry.iptv_event)
        finally:
            with health_registry._lock:
                health_registry.iptv_event = saved_event

    def test_night_mode_adds_dynamic_compression_filters_with_video_copy(self):
        cmd_vod = stream_mod._build_direct_vod_fmp4_cmd(
            "https://cdn.example.com/movie/film.mp4",
            start_offset=485,
            v_codec="h264",
            a_codec="aac",
            night_mode=True,
        )
        self.assertIn("-noaccurate_seek", cmd_vod)
        self.assertLess(cmd_vod.index("-noaccurate_seek"), cmd_vod.index("-ss"))
        self.assertEqual(cmd_vod[cmd_vod.index("-c:v") + 1], "copy")
        self.assertEqual(cmd_vod[cmd_vod.index("-c:a") + 1], "aac")
        af_vod = cmd_vod[cmd_vod.index("-af") + 1]
        self.assertIn("acompressor=", af_vod)
        self.assertIn("dynaudnorm=", af_vod)
        self.assertIn("alimiter=", af_vod)
        self.assertIn("aresample=async=1", af_vod)
        self.assertNotIn("first_pts=0", af_vod)

        relay = object.__new__(stream_mod.StreamRelay)
        relay.start_offset = 0.0
        relay.night_mode = True
        cmd_live = relay._build_ffmpeg_cmd("https://cdn.example.com/live/ch.ts")
        self.assertEqual(cmd_live[cmd_live.index("-c:v") + 1], "copy")
        self.assertEqual(cmd_live[cmd_live.index("-c:a") + 1], "aac")
        af_live = cmd_live[cmd_live.index("-af") + 1]
        self.assertIn("acompressor=", af_live)
        self.assertIn("aresample=async=1000", af_live)

        relay.night_mode = False
        cmd_normal = relay._build_ffmpeg_cmd("https://cdn.example.com/live/ch.ts")
        self.assertEqual(cmd_normal[cmd_normal.index("-af") + 1], "aresample=async=1000")

    def test_stream_vod_mp4_night_mode_routes_to_fmp4_compressor(self):
        import base64
        from flask import Flask, Response

        vod_url = "https://cdn.example.com/movie/late_night_film.mp4"
        test_app = Flask("nightvodtest")
        test_app.register_blueprint(stream_mod.stream_bp)
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")

        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream.catalog_db.get_dead_hosts", return_value=[]), \
             mock.patch("routes.stream.catalog_db.get_dead_vod_hosts", return_value=[]), \
             mock.patch("routes.stream._ensure_vod_fmp4_reachable", return_value=None), \
             mock.patch("routes.stream._stream_vod_passthrough") as mock_pass, \
             mock.patch("routes.stream._stream_vod_fmp4", return_value=Response(b"NIGHT_FMP4", status=200)) as mock_fmp4:
            with test_app.test_client() as client:
                resp = client.get(f"/stream.ts?b64={b64}&fmt=mp4&night=1")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_data(), b"NIGHT_FMP4")
        mock_pass.assert_not_called()
        self.assertTrue(mock_fmp4.call_args.kwargs.get("night_mode"))

    def test_media_duration_retries_transient_failure_and_uses_cache(self):
        import base64
        import subprocess
        from flask import Flask

        vod_url = "https://cdn.example.com/series/retry_dur_ep03.mp4"
        b64 = base64.b64encode(vod_url.encode("utf-8")).decode("ascii")
        with stream_mod._duration_lock:
            stream_mod._duration_cache.pop(vod_url, None)

        test_app = Flask("durtest")
        test_app.register_blueprint(stream_mod.stream_bp)

        calls = [0]

        def _fake_check_output(cmd, **kw):
            calls[0] += 1
            if calls[0] == 1:
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=10)
            return b"1430.21\n"

        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream.subprocess.check_output", side_effect=_fake_check_output), \
             mock.patch("routes.stream._sleep"):
            with test_app.test_client() as client:
                r1 = client.get(f"/api/iptv/duration?b64={b64}")
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.get_json()["duration"], 1430.2)
                r2 = client.get(f"/api/iptv/duration?b64={b64}")
                self.assertEqual(r2.get_json()["duration"], 1430.2)
        self.assertEqual(calls[0], 2)

    @staticmethod
    def _encode_pes_ts_field(marker_hi: int, val: int) -> bytes:
        val &= (1 << 33) - 1
        return bytes([
            ((marker_hi << 4) | (((val >> 30) & 0x07) << 1) | 1),
            (val >> 22) & 0xFF,
            (((val >> 15) & 0x7F) << 1) | 1,
            (val >> 7) & 0xFF,
            ((val & 0x7F) << 1) | 1,
        ])

    def _pes_pkt(self, pid: int, stream_id: int, pts: int, dts: int = None, tag: bytes = b"P") -> bytes:
        if dts is None:
            pes = b"\x00\x00\x01" + bytes([stream_id, 0x00, 0x20, 0x80, 0x80, 5]) + self._encode_pes_ts_field(0x2, pts)
        else:
            pes = (
                b"\x00\x00\x01"
                + bytes([stream_id, 0x00, 0x20, 0x80, 0xC0, 10])
                + self._encode_pes_ts_field(0x3, pts)
                + self._encode_pes_ts_field(0x1, dts)
            )
        return self._ts_pkt(pid, pes + tag * 8, pusi=True)

    def _pat_pmt_pkts(self):
        pat_sec = bytes([
            0x00, 0x00, 0xB0, 0x0D, 0x00, 0x01, 0xC1, 0x00, 0x00,
            0x00, 0x01, 0xF0, 0x00, 0x00, 0x00, 0x00, 0x00,
        ])
        pmt_sec = bytes([
            0x00, 0x02, 0xB0, 0x12, 0x00, 0x01, 0xC1, 0x00, 0x00,
            0xE1, 0x00, 0xF0, 0x00, 0x1B, 0xE1, 0x00, 0xF0, 0x00,
            0x00, 0x00, 0x00, 0x00,
        ])
        return self._ts_pkt(0x0000, pat_sec, pusi=True), self._ts_pkt(0x1000, pmt_sec, pusi=True)

    def test_live_ffmpeg_cmd_preserves_av_sync_across_drops_and_splits_audio_pes(self):
        relay = self._bare_relay()
        relay.start_offset = 0.0
        relay.night_mode = False
        cmd = relay._build_ffmpeg_cmd("https://example.com/live/ch.ts")
        self.assertEqual(cmd[cmd.index("-dts_delta_threshold") + 1], "3600")
        self.assertEqual(cmd[cmd.index("-pes_payload_size") + 1], "0")
        self.assertEqual(cmd[cmd.index("-max_delay") + 1], "100000")

    def test_leading_audio_ts_aligner_trims_early_audio_and_handles_bframes_and_wrap(self):
        pat_pkt, pmt_pkt = self._pat_pmt_pkts()
        # Video IDR has dts=90000, pts=96000 (B-frame reorder): aligner keeps audio >= 90000 - 900 = 89100
        v0 = self._pes_pkt(0x0100, 0xE0, pts=96000, dts=90000, tag=b"V0")
        a_early = self._pes_pkt(0x0101, 0xC0, pts=81000, tag=b"AE")  # -100ms early audio -> dropped
        a_early_cont = self._ts_pkt(0x0101, b"AC" * 20, pusi=False)   # continuation of dropped audio -> dropped
        a_good = self._pes_pkt(0x0101, 0xC0, pts=90000, tag=b"AG")   # aligned with dts -> kept
        a_later = self._pes_pkt(0x0101, 0xC0, pts=92160, tag=b"AL")  # later -> kept via passthrough

        aligner = stream_mod._LeadingAudioTsAligner()
        out1 = aligner.feed(pat_pkt + pmt_pkt + v0 + a_early + a_early_cont + a_good)
        self.assertIn(b"V0", out1)
        self.assertNotIn(b"AE", out1)
        self.assertNotIn(b"AC", out1)
        self.assertIn(b"AG", out1)
        self.assertTrue(aligner._finished)
        self.assertEqual(aligner.feed(a_later), a_later)

        # 33-bit rollover test: V0 at 4500 ticks after wrap, audio 4500 ticks before wrap (-100ms) -> dropped
        wrap_aligner = stream_mod._LeadingAudioTsAligner()
        v_wrap = self._pes_pkt(0x0100, 0xE0, pts=4500, tag=b"VW")
        a_pre_wrap = self._pes_pkt(0x0101, 0xC0, pts=(1 << 33) - 4500, tag=b"AW")
        a_post_wrap = self._pes_pkt(0x0101, 0xC0, pts=4500, tag=b"AK")
        out_w = wrap_aligner.feed(pat_pkt + pmt_pkt + v_wrap + a_pre_wrap + a_post_wrap)
        self.assertNotIn(b"AW", out_w)
        self.assertIn(b"AK", out_w)

        # Audio-only fallback flushes without dropping audio when no video PES appears
        audio_only = stream_mod._LeadingAudioTsAligner(max_probe_bytes=376)
        pkt_a1 = self._pes_pkt(0x0101, 0xC0, pts=1000, tag=b"R1")
        pkt_a2 = self._pes_pkt(0x0101, 0xC0, pts=3000, tag=b"R2")
        self.assertEqual(audio_only.feed(pkt_a1 + pkt_a2), pkt_a1 + pkt_a2)
        self.assertTrue(audio_only._finished)

    def test_iter_chunks_skips_pre_keyframe_startup_and_stops_cleanly_on_mp4_ring_wrap(self):
        from collections import deque

        pat_pkt, pmt_pkt = self._pat_pmt_pkts()
        hdr = pat_pkt + pmt_pkt
        c_pre0 = self._ts_pkt(0x0101, b"PRE0" * 10, pusi=True)
        c_pre1 = self._ts_pkt(0x0101, b"PRE1" * 10, pusi=True)
        c_gop0 = self._pes_pkt(0x0100, 0xE0, pts=90000, tag=b"G0")
        c_gop1 = self._pes_pkt(0x0100, 0xE0, pts=180000, tag=b"G1")

        # 1) Start at start_seq=0 skips pre-keyframe audio-only chunks when GOP exists
        relay = self._bare_relay()
        relay.lock = threading.Lock()
        relay.cond = threading.Condition(relay.lock)
        relay.chunks = deque([(0, c_pre0), (1, c_pre1), (2, c_gop0), (3, c_gop1)], maxlen=16)
        relay._gop_points = deque([(2, hdr)], maxlen=8)
        relay._gop_headers = {2: hdr}
        relay.seq = 4
        relay.done = True
        emitted = b"".join(relay.iter_chunks(0, on_close=lambda: None, stop_on_wrap=True))
        self.assertTrue(emitted.startswith(hdr + c_gop0))
        self.assertNotIn(b"PRE0", emitted)

        # 2) Long-pause wrap simulation (stop_on_wrap=True): after yielding chunk 2, ring buffer
        #    overwrites past next_seq -> iter_chunks stops cleanly so client reconnects in sync.
        relay2 = self._bare_relay()
        relay2.lock = threading.Lock()
        relay2.cond = threading.Condition(relay2.lock)
        relay2.chunks = deque([(2, c_gop0)], maxlen=4)
        relay2._gop_points = deque([(2, hdr)], maxlen=8)
        relay2._gop_headers = {2: hdr}
        relay2.seq = 3
        relay2.done = False

        gen = relay2.iter_chunks(2, on_close=lambda: None, stop_on_wrap=True)
        first = next(gen)
        self.assertEqual(first, hdr)
        second = next(gen)
        self.assertEqual(second, c_gop0)

        with relay2.cond:
            relay2.chunks = deque([(50, c_gop1)], maxlen=4)
            relay2._gop_points = deque([(50, hdr)], maxlen=8)
            relay2._gop_headers = {50: hdr}
            relay2.seq = 51
            relay2.cond.notify_all()
        self.assertEqual(list(gen), [])

        # 3) TS mode (stop_on_wrap=False): jumps forward and re-sends PAT+PMT at new GOP
        relay3 = self._bare_relay()
        relay3.lock = threading.Lock()
        relay3.cond = threading.Condition(relay3.lock)
        relay3.chunks = deque([(2, c_gop0)], maxlen=4)
        relay3._gop_points = deque([(2, hdr)], maxlen=8)
        relay3._gop_headers = {2: hdr}
        relay3.seq = 3
        relay3.done = False

        gen3 = relay3.iter_chunks(2, on_close=lambda: None, stop_on_wrap=False)
        self.assertEqual(next(gen3), hdr)
        self.assertEqual(next(gen3), c_gop0)
        with relay3.cond:
            relay3.chunks = deque([(50, c_gop1)], maxlen=4)
            relay3._gop_points = deque([(50, hdr)], maxlen=8)
            relay3._gop_headers = {50: hdr}
            relay3.seq = 51
            relay3.done = True
            relay3.cond.notify_all()
        tail3 = b"".join(gen3)
        self.assertEqual(tail3, hdr + c_gop1)

    def test_get_or_create_relay_preview_reuses_active_night_relay_without_killing_it(self):
        with stream_mod._relays_lock:
            orig_relays = dict(stream_mod._active_relays)
            stream_mod._active_relays.clear()
        try:
            night_relay = self._bare_relay()
            night_relay.url = "http://ch.test/live.ts"
            night_relay.start_offset = 0.0
            night_relay.done = False
            night_relay.real_subscribers = 1
            night_relay.device_id = "web-1"
            night_relay._device_subs = {"web-1": 1}
            night_relay.lock = threading.Lock()
            night_relay.set_meta = mock.MagicMock()
            night_relay.force_stop = mock.MagicMock()
            with stream_mod._relays_lock:
                stream_mod._active_relays["http://ch.test/live.ts|night:1"] = night_relay

            got = stream_mod._get_or_create_relay(
                "http://ch.test/live.ts",
                device_id="web-1",
                night_mode=False,
                preview=True,
            )
            self.assertIs(got, night_relay)
            night_relay.force_stop.assert_not_called()
        finally:
            with stream_mod._relays_lock:
                stream_mod._active_relays.clear()
                stream_mod._active_relays.update(orig_relays)

    def test_hevc_fmp4_uses_copy_with_hvc1_when_allowed_and_downscales_otherwise(self):
        cmd_copy = stream_mod._build_direct_vod_fmp4_cmd(
            "https://cdn.example.com/movie/4k.mp4",
            start_offset=0,
            v_codec="hevc",
            a_codec="aac",
            night_mode=True,
            allow_hevc=True,
            width=3840,
            height=2160,
        )
        self.assertEqual(cmd_copy[cmd_copy.index("-c:v") + 1], "copy")
        self.assertEqual(cmd_copy[cmd_copy.index("-tag:v") + 1], "hvc1")
        self.assertNotIn("libx264", cmd_copy)
        self.assertEqual(cmd_copy[cmd_copy.index("-c:a") + 1], "aac")

        cmd_transcode = stream_mod._build_direct_vod_fmp4_cmd(
            "https://cdn.example.com/movie/4k.mp4",
            start_offset=120,
            v_codec="hevc",
            a_codec="aac",
            night_mode=False,
            allow_hevc=False,
            width=3840,
            height=2160,
        )
        self.assertEqual(cmd_transcode[cmd_transcode.index("-c:v") + 1], "libx264")
        self.assertEqual(cmd_transcode[cmd_transcode.index("-vf") + 1], "scale='min(1280,iw)':-2")
        self.assertEqual(cmd_transcode[cmd_transcode.index("-preset") + 1], "ultrafast")
        self.assertEqual(cmd_transcode[cmd_transcode.index("-threads") + 1], "2")

    def test_vod_relay_uses_large_burst_and_copies_cached_aac_audio_when_not_night(self):
        vod_url = "https://cdn.example.com/movie/CachedAudio.mkv"
        live_url = "https://cdn.example.com/live/ch99.ts"
        with stream_mod._duration_lock:
            stream_mod._codec_cache[vod_url] = ("h264", "aac", time.time(), 1920, 1080)
        try:
            relay_copy = stream_mod.StreamRelay(vod_url, night_mode=False)
            cmd_copy = relay_copy._build_ffmpeg_cmd(vod_url)
            self.assertEqual(cmd_copy[cmd_copy.index("-readrate_initial_burst") + 1], "24")
            self.assertEqual(cmd_copy[cmd_copy.index("-c:a") + 1], "copy")
            self.assertNotIn("-af", cmd_copy)

            relay_night = stream_mod.StreamRelay(vod_url, night_mode=True)
            cmd_night = relay_night._build_ffmpeg_cmd(vod_url)
            self.assertEqual(cmd_night[cmd_night.index("-readrate_initial_burst") + 1], "24")
            self.assertEqual(cmd_night[cmd_night.index("-c:a") + 1], "aac")
            self.assertIn("-af", cmd_night)

            relay_live = stream_mod.StreamRelay(live_url, night_mode=False)
            cmd_live = relay_live._build_ffmpeg_cmd(live_url)
            self.assertNotIn("-readrate_initial_burst", cmd_live)
            self.assertEqual(cmd_live[cmd_live.index("-c:a") + 1], "aac")
        finally:
            with stream_mod._duration_lock:
                stream_mod._codec_cache.pop(vod_url, None)

    def test_feed_hls_loop_paces_long_segments_without_starving_and_stops_cleanly(self):
        import io

        relay = self._bare_relay()
        relay.lock = threading.Lock()
        relay.cond = threading.Condition(relay.lock)
        relay._stop_flag = False
        sleep_calls = []
        relay._sleep_interruptible = lambda s: sleep_calls.append(float(s))

        # 240 TS packets (~45 KB) per segment with TARGETDURATION=10
        big_seg0 = self._ts_pkt(0x0100, b"0" * 184) * 240
        big_seg1 = self._ts_pkt(0x0100, b"1" * 184) * 240
        init_txt = (
            "#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXT-X-MEDIA-SEQUENCE:50\n"
            "#EXT-X-ENDLIST\n"
        )
        # First verify ended playlist does NOT pace even with target_dur=10, then live playlist DOES pace seg 1+.
        live_txt = (
            "#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXT-X-MEDIA-SEQUENCE:50\n"
            "/seg_50.ts\n/seg_51.ts\n"
        )
        polls = [
            ("http://cdn.test/live.m3u8", live_txt),
            ("http://cdn.test/live.m3u8", "#EXTM3U\n#EXT-X-ENDLIST\n"),
        ]

        class FakeResp:
            def __init__(self, data):
                self.status = 200
                self.headers = {"Content-Length": str(len(data))}
                self._buf = data

            def read(self, n):
                out = self._buf[:n]
                self._buf = self._buf[n:]
                return out

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeProc:
            def __init__(self):
                self.stdin = io.BytesIO()
                self.stdin.close = lambda: None

            def poll(self):
                return None

        proc = FakeProc()
        with mock.patch.object(stream_mod, "_fetch_text_follow_redirect", side_effect=polls), \
             mock.patch.object(stream_mod, "safe_urlopen", side_effect=lambda req, **kw: FakeResp(big_seg0 if "seg_50" in req.full_url else big_seg1)), \
             mock.patch.object(stream_mod, "is_safe_remote_url", side_effect=lambda u: u):
            init_base, init_body = "http://cdn.test/live.m3u8", live_txt
            # Consume poll 0 via init_body, poll 1 ends loop
            polls.pop(0)
            relay._feed_hls_loop("http://cdn.test/live.m3u8", proc, init_base, init_body)

        written = proc.stdin.getvalue()
        self.assertEqual(len(written), len(big_seg0) + len(big_seg1))
        self.assertEqual(written[:len(big_seg0)], big_seg0)
        self.assertEqual(written[len(big_seg0):], big_seg1)
        # seg_51 (seg_idx >= 1 on TARGETDURATION=10 live stream) triggered bounded sub-second pacing sleeps.
        self.assertTrue(any(0.01 < s <= 0.45 for s in sleep_calls), f"Expected pacing sleeps, got {sleep_calls}")


if __name__ == "__main__":
    unittest.main()
