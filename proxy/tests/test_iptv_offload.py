"""Tests for controlled IPTV direct offload, leases, guard and public /play page."""
import base64
import json
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PROXY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROXY_DIR not in sys.path:
    sys.path.insert(0, PROXY_DIR)

_TEST_ROOT = tempfile.mkdtemp(prefix="meutv_iptv_offload_")
os.environ["CACHE_DIR"] = _TEST_ROOT
os.environ["PLAYLISTS_DIR"] = os.path.join(_TEST_ROOT, "playlists")
os.environ["MEUTV_DISABLE_BACKGROUND"] = "1"

from flask import Flask, g, jsonify  # noqa: E402

from core import access, device_scope, iptv_offload, remote_control  # noqa: E402
from core.cast_manager import reset_cast_managers  # noqa: E402
from core.channel_health import stream_tracker  # noqa: E402
from routes import stream as stream_mod  # noqa: E402
from routes.access import access_bp, install_access_guard  # noqa: E402
from routes.cast import cast_bp  # noqa: E402
from routes.devices import devices_bp  # noqa: E402
from routes.play import play_bp  # noqa: E402

PUBLIC_BASE = "https://tv.agilsystem.com.br"
LAN_BASE = "http://192.168.100.73:7833"
TS_URL = "http://line.example/usuario/senha/12345.ts"
MP4_URL = "http://cdn.example.org/media/Filme.mp4"
MKV_URL = "http://cdn.example.org/media/Filme.mkv"
HLS_URL = "https://cdn.example.org/live/canal.m3u8"


def _make_app():
    app = Flask(__name__)
    install_access_guard(app)
    for bp in (access_bp, devices_bp, cast_bp, play_bp):
        app.register_blueprint(bp)

    @app.route("/stream.ts", methods=["GET", "HEAD"])
    def stream():
        tok = getattr(g, "access_token", None)
        return jsonify({
            "ok": True,
            "acct_id": (tok or {}).get("id", ""),
            "acct_name": (tok or {}).get("name", ""),
        })

    return app


def _reset_runtime_state():
    iptv_offload.reset()
    access._last_touch.clear()
    device_scope._last_touch.clear()
    with remote_control._LOCK:
        remote_control._DEVICE_STATES.clear()
        remote_control._CMD_QUEUES.clear()
        remote_control._CMD_SEQ.clear()
        remote_control._OFFLOAD_WATCH_LAST.clear()
    with stream_tracker._lock:
        stream_tracker._viewers.clear()
    from routes import play as play_mod
    with play_mod._https_vod_lock:
        play_mod._https_vod_cache.clear()
    reset_cast_managers()


class IptvOffloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(prefix="meutv_offload_case_")
        self.tmp = Path(self.tmp_dir.name)
        env_patch = mock.patch.dict(
            os.environ,
            {
                "CACHE_DIR": str(self.tmp),
                "PLAYLISTS_DIR": str(self.tmp / "playlists"),
                "MEUTV_DISABLE_BACKGROUND": "1",
            },
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        os.environ.pop("MEUTV_IPTV_MAX_CONNECTIONS", None)
        os.environ.pop("MEUTV_IPTV_LEASE_TTL_SEC", None)
        self.addCleanup(self.tmp_dir.cleanup)
        self.addCleanup(_reset_runtime_state)
        _reset_runtime_state()

        self.proxy_urls = []
        self._real_active_upstream = stream_mod.active_upstream_connections
        self.active_upstream_patch = mock.patch.object(
            stream_mod,
            "active_upstream_connections",
            side_effect=lambda: list(self.proxy_urls),
        )
        self.active_upstream_patch.start()
        self.addCleanup(self.active_upstream_patch.stop)

        def _fake_safe_url(raw, schemes=("http", "https")):
            s = str(raw or "").strip()
            return s if s.startswith(("http://", "https://")) else ""

        safe_patch = mock.patch("routes.play.is_safe_remote_url", side_effect=_fake_safe_url)
        safe_patch.start()
        self.addCleanup(safe_patch.stop)

        self.app = _make_app()
        extract_patch = mock.patch("core.cast_manager.CastManager._extract_worker", lambda *a, **k: None)
        extract_patch.start()
        self.addCleanup(extract_patch.stop)

        self.admin_res = access.create_token("Admin Teste", role="admin")
        self.family_res = access.create_token("Familia Teste", role="family", plan="familia")

    def _login_client(self, token_res, base_url=PUBLIC_BASE):
        client = self.app.test_client()
        r = client.get(f"/entrar/{token_res['token']}", base_url=base_url)
        self.assertEqual(r.status_code, 302)
        return client

    def _create_lease(self, *, device_id="web-test-1", url=TS_URL, options=None, **kwargs):
        opts = {
            "url": url,
            "upstream_url": url,
            "mode": "hls",
            "sources": [
                {"url": "http://line.example/live/usuario/senha/12345.m3u8", "mode": "hls"},
                {"url": url, "mode": "mpegts"},
            ],
            "account_id": self.family_res["record"]["id"],
            "account_name": "Familia Teste",
            "title": "Canal Teste",
            "name": "Canal Teste",
            "group": "Testes",
            "is_vod": False,
            "is_live": True,
            "device_id": device_id,
        }
        opts.update(kwargs)
        lease, err = iptv_offload.create_lease(**opts)
        self.assertIsNotNone(lease, err)
        return lease

    # ------------------------------------------------------------------ leases
    def test_line_key_groups_xtream_credentials_without_storing_secrets(self):
        a_ts = "http://Line.Example:8080/live/usuario/senha/12345.ts"
        a_hls = "http://line.example:8080/live/usuario/senha/12345.m3u8"
        a_movie = "http://line.example:8080/movie/usuario/senha/999.mp4"
        b_creds = "http://line.example:8080/live/outro/segredo/12345.ts"
        b_host = "http://other.example:8080/live/usuario/senha/12345.ts"

        key_a = iptv_offload.line_key_for_url(a_ts)
        self.assertEqual(key_a, iptv_offload.line_key_for_url(a_hls))
        self.assertEqual(key_a, iptv_offload.line_key_for_url(a_movie))
        self.assertTrue(key_a.startswith("xtream:line.example:8080:"))
        self.assertNotIn("usuario", key_a)
        self.assertNotIn("senha", key_a)
        self.assertNotEqual(key_a, iptv_offload.line_key_for_url(b_creds))
        self.assertNotEqual(key_a, iptv_offload.line_key_for_url(b_host))

        # Xtream fallback style without /live prefix.
        self.assertTrue(
            iptv_offload.line_key_for_url("http://host.example/usuario/senha/77.ts").startswith("xtream:host.example:")
        )
        # Non-Xtream hosts fall back to the hostname.
        self.assertEqual(iptv_offload.line_key_for_url("http://cdn.example.org/vod/filme.mp4"), "host:cdn.example.org")
        self.assertEqual(iptv_offload.line_key_for_url(""), "host:unknown")

    def test_lease_budget_replaces_per_device_and_counts_proxy_connections(self):
        lk = iptv_offload.line_key_for_url(TS_URL)
        self.assertEqual(iptv_offload.max_connections_per_line(), 0)

        with mock.patch.dict(os.environ, {"MEUTV_IPTV_MAX_CONNECTIONS": "2"}):
            lease_a = self._create_lease(device_id="web-a", now=1000.0, ttl_sec=30.0)
            lease_b = self._create_lease(
                device_id="web-b",
                url="http://line.example/live/usuario/senha/555.ts",
                now=1000.0,
                ttl_sec=30.0,
            )
            self.assertEqual(iptv_offload.line_usage(lk, now=1000.0), 2)

            # Third device on the same line is over budget -> proxy fallback.
            lease_c, err_c = iptv_offload.create_lease(
                url="http://line.example/live/usuario/senha/777.ts",
                upstream_url="http://line.example/live/usuario/senha/777.ts",
                sources=[{"url": "http://line.example/live/usuario/senha/777.ts", "mode": "mpegts"}],
                mode="mpegts",
                device_id="web-c",
                now=1000.0,
                ttl_sec=30.0,
            )
            self.assertIsNone(lease_c)
            self.assertEqual(err_c, "line_budget")

            # Switching channel on the same device replaces its own lease.
            lease_a2 = self._create_lease(
                device_id="web-a",
                url="http://line.example/live/usuario/senha/444.ts",
                now=1001.0,
                ttl_sec=30.0,
            )
            self.assertNotEqual(lease_a["id"], lease_a2["id"])
            self.assertIsNone(iptv_offload.get_lease(lease_a["lease_token"], now=1001.0))
            self.assertIsNotNone(iptv_offload.get_lease(lease_a2["lease_token"], now=1001.0))
            self.assertIsNotNone(iptv_offload.get_lease(lease_b["lease_token"], now=1001.0))
            self.assertEqual(iptv_offload.line_usage(lk, now=1001.0), 2)
            self.assertEqual(iptv_offload.line_usage(lk, exclude_device="web-a", now=1001.0), 1)

            # Different credentials/host are a different line.
            lease_other = self._create_lease(
                device_id="web-other",
                url="http://line.example/live/outro/segredo/1.ts",
                now=1001.0,
                ttl_sec=30.0,
            )
            self.assertTrue(lease_other["line_key"].startswith("xtream:line.example:"))
            self.assertNotEqual(lease_other["line_key"], lk)

            # An active proxy connection consumes a slot on its line too.
            proxy_line_url = "http://proxyline.example/live/u/p/999.ts"
            self.proxy_urls = []
            with mock.patch.dict(os.environ, {"MEUTV_IPTV_MAX_CONNECTIONS": "1"}):
                direct_ok = self._create_lease(
                    device_id="web-e",
                    url=proxy_line_url,
                    now=1001.0,
                    ttl_sec=30.0,
                )
                self.assertTrue(iptv_offload.release_lease(direct_ok["lease_token"]))
                self.proxy_urls = [proxy_line_url]
                blocked, err = iptv_offload.create_lease(
                    url=proxy_line_url,
                    upstream_url=proxy_line_url,
                    sources=[{"url": proxy_line_url, "mode": "mpegts"}],
                    mode="mpegts",
                    device_id="web-f",
                    now=1001.0,
                    ttl_sec=30.0,
                )
            self.assertIsNone(blocked)
            self.assertEqual(err, "line_budget")

        # Unlimited (default 0) allows multiple devices/connections on the line.
        unlimited_url = "http://unlimited.example/live/u/p/1.ts"
        unlimited_lk = iptv_offload.line_key_for_url(unlimited_url)
        for idx in range(3):
            self._create_lease(
                device_id=f"web-unlimited-{idx}",
                url=unlimited_url,
                now=1002.0,
                ttl_sec=30.0,
            )
        self.assertEqual(iptv_offload.line_usage(unlimited_lk, now=1002.0), 3)

    def test_lease_heartbeat_ttl_release_and_device_cleanup(self):
        lease = self._create_lease(device_id="web-ttl", now=1000.0, ttl_sec=30.0)
        token = lease["lease_token"]
        lk = lease["line_key"]
        self.assertTrue(token.startswith("ls-"))
        self.assertIsNotNone(iptv_offload.get_lease(token, now=1029.0))
        self.assertIsNone(iptv_offload.get_lease("ls-invalid.bad", now=1000.0))

        # Heartbeat renews the sliding TTL and offload=false releases the direct slot.
        hb = iptv_offload.heartbeat_lease(token, {"playing": {"offload": False}}, now=1029.0)
        self.assertIsNotNone(hb)
        self.assertFalse(hb["direct_active"])
        self.assertEqual(iptv_offload.line_usage(lk, now=1030.0), 0)
        self.assertIsNotNone(iptv_offload.get_lease(token, now=1058.0))

        hb2 = iptv_offload.heartbeat_lease(token, {"playing": {"offload": True}}, now=1058.0)
        self.assertIsNotNone(hb2)
        self.assertTrue(hb2["direct_active"])
        self.assertEqual(iptv_offload.line_usage(lk, now=1059.0), 1)

        self.assertTrue(iptv_offload.release_lease(token, now=1060.0))
        self.assertFalse(iptv_offload.release_lease(token, now=1060.0))
        self.assertIsNone(iptv_offload.heartbeat_lease(token, {}, now=1060.0))

        # Expiry sliding window without heartbeats.
        expiring = self._create_lease(device_id="web-exp", now=1000.0, ttl_sec=30.0)
        self.assertIsNotNone(iptv_offload.get_lease(expiring["lease_token"], now=1029.0))
        self.assertIsNone(iptv_offload.get_lease(expiring["lease_token"], now=1031.0))

        lease2 = self._create_lease(device_id="web-del", now=1100.0, ttl_sec=30.0)
        lease3 = self._create_lease(device_id="web-keep", now=1100.0, ttl_sec=30.0)
        self.assertEqual(iptv_offload.release_device_leases("web-del"), 1)
        self.assertIsNone(iptv_offload.get_lease(lease2["lease_token"], now=1101.0))
        self.assertIsNotNone(iptv_offload.get_lease(lease3["lease_token"], now=1101.0))

    def test_authorize_proxy_stream_request_binds_exact_url_and_expiry(self):
        lease = self._create_lease(device_id="web-auth", url=TS_URL, now=1000.0, ttl_sec=30.0)
        token = lease["lease_token"]
        good_b64 = base64.b64encode(TS_URL.encode("utf-8")).decode("ascii")
        other_b64 = base64.b64encode(b"http://evil.example/other.ts").decode("ascii")

        rec = iptv_offload.authorize_proxy_stream_request(token, good_b64, now=1001.0)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["url"], TS_URL)
        self.assertIsNone(iptv_offload.authorize_proxy_stream_request(token, other_b64, now=1001.0))
        self.assertIsNone(iptv_offload.authorize_proxy_stream_request("ls-bad.sig", good_b64, now=1001.0))
        self.assertIsNone(iptv_offload.authorize_proxy_stream_request(token, "not-base64!!", now=1001.0))
        self.assertIsNone(iptv_offload.authorize_proxy_stream_request(token, good_b64, now=1031.0))
        iptv_offload.release_lease(token)
        self.assertIsNone(iptv_offload.authorize_proxy_stream_request(token, good_b64, now=1001.0))

    # ------------------------------------------------------------- resolve API
    def test_resolve_classifies_sources_and_mixed_content_play_page_url(self):
        fam = self._login_client(self.family_res, PUBLIC_BASE)
        r = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={
                "url": TS_URL,
                "title": "Canal Teste",
                "group": "Testes",
                "device_id": "web-resolve-1",
                "page_https": True,
                "kind": "direct_ts",
                "start_sec": 55,
            },
        )
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["offload"])
        self.assertEqual(data["mode"], "hls")
        self.assertFalse(data["is_vod"])
        self.assertTrue(data["is_live"])
        self.assertEqual(data["start_sec"], 0.0)
        self.assertEqual([s["mode"] for s in data["sources"]], ["hls", "mpegts"])
        self.assertTrue(data["sources"][0]["url"].startswith("/api/iptv/hls?lt="))
        self.assertTrue(data["sources"][1]["url"].startswith("/api/iptv/ts_relay?lt="))
        self.assertEqual(data["device_id"], "web-resolve-1")
        self.assertTrue(data["lease_token"].startswith("ls-"))
        self.assertIn("lt=", data["proxy_url"])
        self.assertIn("fmt=mp4", data["proxy_url"])
        self.assertFalse(data["mixed_content"])
        self.assertEqual(data["play_url"], "")

        # Top-level (non-iframe) HTTPS page with non-HTTPS MP4 VOD returns /play redirect.
        r_top_vod = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": MP4_URL, "title": "Filme HTTP", "device_id": "web-resolve-topvod", "page_https": True, "is_vod": True},
        )
        d_top_vod = r_top_vod.get_json()
        self.assertTrue(d_top_vod["mixed_content"])
        self.assertEqual(d_top_vod["play_url"], f"http://tv.agilsystem.com.br/play#{d_top_vod['lease_token']}")

        # HTTP SPA playing an HTTP source tries direct first and includes signed CORS-relay fallback.
        r_http = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": TS_URL, "title": "Canal", "device_id": "web-resolve-2", "page_https": False},
        )
        self.assertEqual(r_http.status_code, 200)
        d_http = r_http.get_json()
        self.assertTrue(d_http["offload"])
        self.assertEqual([s["mode"] for s in d_http["sources"]], ["hls", "hls", "mpegts"])
        self.assertEqual(d_http["sources"][0]["url"], "http://line.example/live/usuario/senha/12345.m3u8")
        self.assertTrue(d_http["sources"][1]["url"].startswith("/api/iptv/hls?lt="))
        self.assertEqual(d_http["sources"][2]["url"], TS_URL)
        self.assertFalse(d_http["mixed_content"])
        self.assertEqual(d_http["play_url"], "")

        # HTTPS source on HTTPS page tries direct first and adds CORS-relay fallback.
        r_https = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": HLS_URL, "title": "HLS", "device_id": "web-resolve-3", "page_https": True},
        )
        self.assertEqual(r_https.status_code, 200)
        d_https = r_https.get_json()
        self.assertTrue(d_https["offload"])
        self.assertEqual(d_https["mode"], "hls")
        self.assertEqual([s["mode"] for s in d_https["sources"]], ["hls", "hls"])
        self.assertEqual(d_https["sources"][0]["url"], HLS_URL)
        self.assertTrue(d_https["sources"][1]["url"].startswith("/api/iptv/hls?lt="))
        self.assertFalse(d_https["mixed_content"])
        self.assertEqual(d_https["play_url"], "")

        # Resolve requires authentication on the public domain.
        anon = self.app.test_client()
        self.assertIn(
            anon.post("/api/iptv/resolve", base_url=PUBLIC_BASE, json={"url": TS_URL}).status_code,
            (401, 403),
        )
        self.assertEqual(fam.post("/api/iptv/resolve", base_url=PUBLIC_BASE, json={"url": "file:///etc/passwd"}).status_code, 400)

    def test_resolve_vod_native_remux_and_unsupported(self):
        fam = self._login_client(self.family_res, PUBLIC_BASE)

        native = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": MP4_URL, "title": "Filme", "is_vod": True, "start_sec": 120, "device_id": "web-vod-1"},
        ).get_json()
        self.assertTrue(native["offload"])
        self.assertTrue(native["is_vod"])
        self.assertFalse(native["is_live"])
        self.assertTrue(native["proxy_native_vod"])
        self.assertEqual(native["start_sec"], 120.0)
        self.assertEqual([s["mode"] for s in native["sources"]], ["native"])
        self.assertEqual(native["sources"][0]["url"], MP4_URL)
        self.assertNotIn("start=", native["proxy_url"])
        self.assertIn("lt=", native["proxy_url"])

        mkv = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": MKV_URL, "title": "Filme MKV", "is_vod": True, "start_sec": 120, "device_id": "web-vod-2"},
        ).get_json()
        self.assertTrue(mkv["ok"])
        self.assertFalse(mkv["offload"])
        self.assertEqual(mkv["mode"], "proxy")
        self.assertEqual(mkv["reason"], "unsupported")
        self.assertEqual(mkv["sources"], [])
        self.assertFalse(mkv["proxy_native_vod"])
        self.assertIn("start=120", mkv["proxy_url"])
        self.assertNotIn("lt=", mkv["proxy_url"])

        series = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={
                "url": "http://cdn.example.org/series/serie1/ep1.mp4",
                "title": "Ep 1",
                "is_vod": True,
                "is_series": True,
                "device_id": "web-vod-3",
            },
        ).get_json()
        self.assertTrue(series["offload"])
        self.assertTrue(series["is_vod"])

    def test_resolve_line_budget_fallback_has_no_lease(self):
        fam = self._login_client(self.family_res, PUBLIC_BASE)
        with mock.patch.dict(os.environ, {"MEUTV_IPTV_MAX_CONNECTIONS": "1"}):
            first = fam.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={"url": TS_URL, "title": "Canal 1", "device_id": "web-budget-1"},
            ).get_json()
            self.assertTrue(first["offload"])
            self.assertIn("lt=", first["proxy_url"])

            second = fam.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={
                    "url": "http://line.example/live/usuario/senha/999.ts",
                    "title": "Canal 2",
                    "device_id": "web-budget-2",
                },
            ).get_json()
            self.assertTrue(second["ok"])
            self.assertFalse(second["offload"])
            self.assertEqual(second["mode"], "proxy")
            self.assertEqual(second["reason"], "line_budget")
            self.assertEqual(second["sources"], [])
            self.assertNotIn("lt=", second["proxy_url"])
            self.assertFalse(second["mixed_content"])
            self.assertEqual(second["play_url"], "")

            # Another line (different credentials) is still allowed.
            third = fam.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={
                    "url": "http://line.example/live/outro/segredo/999.ts",
                    "title": "Outra linha",
                    "device_id": "web-budget-3",
                },
            ).get_json()
            self.assertTrue(third["offload"])

    # -------------------------------------------------------- lease endpoints
    def test_lease_open_heartbeat_release_and_revocation_flow(self):
        fam = self._login_client(self.family_res, PUBLIC_BASE)
        resolved = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={
                "url": MP4_URL,
                "title": "Filme Teste",
                "group": "Filmes",
                "is_vod": True,
                "start_sec": 90,
                "device_id": "web-play-1",
            },
        ).get_json()
        token = resolved["lease_token"]
        anon = self.app.test_client()

        opened = anon.post("/api/iptv/lease/open", base_url=PUBLIC_BASE, json={"lease_token": token})
        self.assertEqual(opened.status_code, 200)
        od = opened.get_json()
        self.assertTrue(od["ok"])
        self.assertEqual(od["lease_id"], resolved["lease_id"])
        self.assertEqual(od["title"], "Filme Teste")
        self.assertEqual(od["group"], "Filmes")
        self.assertEqual(od["start_sec"], 90.0)
        self.assertTrue(od["is_vod"])
        self.assertTrue(od["proxy_native_vod"])
        self.assertEqual([s["mode"] for s in od["sources"]], ["native"])
        self.assertIn("lt=", od["proxy_url"])
        self.assertIn("heartbeat_interval", od)
        lk = iptv_offload.get_lease(token)["line_key"]

        hb = anon.post(
            "/api/iptv/lease/heartbeat",
            base_url=PUBLIC_BASE,
            json={
                "lease_token": token,
                "device_id": "web-play-1",
                "offload": True,
                "paused": False,
                "pos_sec": 42,
                "dur_sec": 3600,
                "volume": 75,
                "muted": False,
            },
        )
        self.assertEqual(hb.status_code, 200)
        self.assertTrue(hb.get_json()["ok"])
        snap = remote_control.get_device_state("web-play-1")
        self.assertIsNotNone(snap)
        self.assertEqual(snap["playing"]["title"], "Filme Teste")
        self.assertEqual(snap["playing"]["group"], "Filmes")
        self.assertEqual(snap["playing"]["kind"], "vod")
        self.assertEqual(snap["playing"]["pos_sec"], 42)
        self.assertEqual(snap["playing"]["volume"], 75)
        self.assertTrue(snap["playing"]["offload"])
        self.assertEqual(iptv_offload.line_usage(lk), 1)

        # Proxy fallback heartbeat frees the direct slot but keeps the lease.
        hb_proxy = anon.post(
            "/api/iptv/lease/heartbeat",
            base_url=PUBLIC_BASE,
            json={"lease_token": token, "device_id": "web-play-1", "offload": False, "paused": False},
        )
        self.assertEqual(hb_proxy.status_code, 200)
        snap = remote_control.get_device_state("web-play-1")
        self.assertFalse(snap["playing"]["offload"])
        self.assertEqual(iptv_offload.line_usage(lk), 0)

        # Device unload sends release via JSON or sendBeacon (also JSON body).
        rel = anon.post(
            "/api/iptv/lease/release",
            base_url=PUBLIC_BASE,
            data=json.dumps({"lease_token": token}),
            content_type="application/json",
        )
        self.assertEqual(rel.status_code, 200)
        self.assertTrue(rel.get_json()["released"])
        rel2 = anon.post("/api/iptv/lease/release", base_url=PUBLIC_BASE, json={"lease_token": token})
        self.assertFalse(rel2.get_json()["released"])
        self.assertEqual(
            anon.post("/api/iptv/lease/open", base_url=PUBLIC_BASE, json={"lease_token": token}).status_code,
            404,
        )
        self.assertEqual(
            anon.post("/api/iptv/lease/heartbeat", base_url=PUBLIC_BASE, json={"lease_token": token}).status_code,
            404,
        )

        # Revoking the account makes open/heartbeat fail and drops the lease.
        resolved2 = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": TS_URL, "title": "Canal Revogado", "device_id": "web-play-2"},
        ).get_json()
        token2 = resolved2["lease_token"]
        access.revoke_token(self.family_res["record"]["id"])
        revoked_open = anon.post("/api/iptv/lease/open", base_url=PUBLIC_BASE, json={"lease_token": token2})
        self.assertEqual(revoked_open.status_code, 403)
        self.assertEqual(revoked_open.get_json()["error"], "access_revoked")
        self.assertIsNone(iptv_offload.get_lease(token2))

    def test_offload_watch_credit_shared_between_device_and_lease_heartbeats(self):
        from core import iptv_profile

        fam = self._login_client(self.family_res, PUBLIC_BASE)
        resolved = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={
                "url": TS_URL,
                "title": "Canal Credito",
                "group": "Ao Vivo",
                "device_id": "web-credit-1",
                "page_https": False,
            },
        ).get_json()
        token = resolved["lease_token"]
        lk = iptv_offload.get_lease(token)["line_key"]
        acct_scope = f"acct_{self.family_res['record']['id']}"
        payload = {
            "device_id": "web-credit-1",
            "client": "web",
            "view": "player",
            "is_playing": True,
            "lease_token": token,
            "playing": {
                "title": "Canal Credito",
                "group": "Ao Vivo",
                "url": TS_URL,
                "paused": False,
                "offload": True,
            },
        }
        cid = iptv_profile.channel_id_for_url(TS_URL)

        with mock.patch.object(remote_control.time, "time", return_value=2000.0):
            self.assertEqual(fam.post("/api/device/heartbeat", base_url=PUBLIC_BASE, json=payload).status_code, 200)
        self.assertEqual(iptv_profile.get_watch_map(acct_scope), {})

        with mock.patch.object(remote_control.time, "time", return_value=2012.0):
            r_dev = fam.post("/api/device/heartbeat", base_url=PUBLIC_BASE, json=payload)
        self.assertEqual(r_dev.status_code, 200)
        wm = iptv_profile.get_watch_map(acct_scope)
        self.assertIn(cid, wm)
        self.assertGreaterEqual(wm[cid]["watch_sec"], 11.0)
        after_dev = wm[cid]["watch_sec"]

        # The public /play lease heartbeat at the same timestamp uses the same
        # _OFFLOAD_WATCH_LAST entry, so it must not credit the same elapsed window twice.
        lease_hb_payload = {
            "lease_token": token,
            "device_id": "web-credit-1",
            "offload": True,
            "paused": False,
            "pos_sec": 12,
        }
        with mock.patch.object(remote_control.time, "time", return_value=2012.0):
            r_lease = fam.post("/api/iptv/lease/heartbeat", base_url=PUBLIC_BASE, json=lease_hb_payload)
        self.assertEqual(r_lease.status_code, 200)
        after_lease = iptv_profile.get_watch_map(acct_scope)[cid]["watch_sec"]
        self.assertEqual(after_lease, after_dev)

        # Proxy fallback (offload=false) clears the direct-credit baseline and
        # must not credit watch time via heartbeat.
        proxy_payload = dict(payload)
        proxy_payload["playing"] = dict(payload["playing"], offload=False)
        with mock.patch.object(remote_control.time, "time", return_value=2030.0):
            fam.post("/api/device/heartbeat", base_url=PUBLIC_BASE, json=proxy_payload)
            proxy_lease = dict(lease_hb_payload, offload=False)
            fam.post("/api/iptv/lease/heartbeat", base_url=PUBLIC_BASE, json=proxy_lease)
        self.assertEqual(iptv_profile.get_watch_map(acct_scope)[cid]["watch_sec"], after_dev)
        self.assertEqual(iptv_offload.line_usage(lk), 0)

    def test_heartbeat_endpoint_renews_lease_and_device_removal(self):
        fam = self._login_client(self.family_res, PUBLIC_BASE)
        resolved = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={
                "url": TS_URL,
                "title": "Canal Direto",
                "group": "Ao Vivo",
                "device_id": "web-hb-1",
                "page_https": False,
            },
        ).get_json()
        token = resolved["lease_token"]
        lk = iptv_offload.get_lease(token)["line_key"]

        hb = fam.post(
            "/api/device/heartbeat",
            base_url=PUBLIC_BASE,
            json={
                "device_id": "web-hb-1",
                "client": "web",
                "view": "player",
                "is_playing": True,
                "lease_token": token,
                "playing": {
                    "title": "Canal Direto",
                    "url": TS_URL,
                    "paused": False,
                    "offload": True,
                    "pos_sec": 10,
                },
            },
        )
        self.assertEqual(hb.status_code, 200)
        self.assertTrue(hb.get_json().get("lease_ok"))
        self.assertIsNotNone(iptv_offload.get_lease(token))
        self.assertEqual(iptv_offload.line_usage(lk), 1)
        snap = remote_control.get_device_state("web-hb-1")
        self.assertTrue(snap["playing"]["offload"])

        hb_proxy = fam.post(
            "/api/device/heartbeat",
            base_url=PUBLIC_BASE,
            json={
                "device_id": "web-hb-1",
                "client": "web",
                "view": "player",
                "is_playing": True,
                "lease_token": token,
                "playing": {
                    "title": "Canal Direto",
                    "url": TS_URL,
                    "paused": False,
                    "offload": False,
                    "pos_sec": 15,
                },
            },
        )
        self.assertEqual(hb_proxy.status_code, 200)
        self.assertTrue(hb_proxy.get_json().get("lease_ok"))
        self.assertEqual(iptv_offload.line_usage(lk), 0)
        self.assertFalse(remote_control.get_device_state("web-hb-1")["playing"]["offload"])

        hb_bad = fam.post(
            "/api/device/heartbeat",
            base_url=PUBLIC_BASE,
            json={"device_id": "web-hb-1", "lease_token": "ls-bad.sig", "view": "player"},
        )
        self.assertEqual(hb_bad.status_code, 200)
        self.assertFalse(hb_bad.get_json().get("lease_ok"))

        # Deleting the device also releases its lease.
        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        dele = adm.delete("/api/devices/web-hb-1", base_url=PUBLIC_BASE)
        self.assertEqual(dele.status_code, 200)
        self.assertTrue(dele.get_json()["ok"])
        self.assertIsNone(iptv_offload.get_lease(token))

    # -------------------------------------------------------- guard and /play
    def test_public_play_page_assets_and_stream_lease_guard(self):
        anon = self.app.test_client()
        page = anon.get("/play", base_url=PUBLIC_BASE)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertEqual(page.headers.get("Referrer-Policy"), "no-referrer")
        for token in (
            'id="pVideo"',
            "controls",
            'name="referrer" content="no-referrer"',
            "/play/vendor/hls.min.js",
            "/play/vendor/mpegts.min.js",
            "/play/player.js",
        ):
            self.assertIn(token, html)

        player = anon.get("/play/player.js", base_url=PUBLIC_BASE)
        self.assertEqual(player.status_code, 200)
        pjs = player.get_data(as_text=True)
        for token in (
            "/api/iptv/lease/open",
            "/api/iptv/lease/heartbeat",
            "/api/iptv/lease/release",
            "window.location.hash",
            "offload: !st.usingProxy",
            "proxy_native_vod",
            "window.Hls",
            "window.mpegts",
            "navigator.sendBeacon",
            "heartbeat_interval",
        ):
            self.assertIn(token, pjs)
        # New player must stay ES5-compatible (WebKit/Orsay class devices).
        self.assertIsNone(re.search(r"\b(?:const|let)\s+|=>|`", pjs))

        self.assertEqual(anon.get("/play/vendor/hls.min.js", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(anon.get("/play/vendor/mpegts.min.js", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(anon.get("/play/vendor/evil.js", base_url=PUBLIC_BASE).status_code, 404)

        # POST /play is still the admin cast control.
        anon_play = anon.post("/play", base_url=PUBLIC_BASE, json={})
        self.assertIn(anon_play.status_code, (401, 403))
        fam = self._login_client(self.family_res, PUBLIC_BASE)
        self.assertEqual(fam.post("/play", base_url=PUBLIC_BASE, json={}).status_code, 403)
        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        adm_play = adm.post("/play?device=web-cast-1", base_url=PUBLIC_BASE, json={})
        self.assertEqual(adm_play.status_code, 200)
        self.assertEqual(adm_play.get_json()["playback_state"], "playing")

        # Resolve a family lease and authorize an anonymous /stream.ts?lt=...
        resolved = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": TS_URL, "title": "Canal Proxy", "device_id": "web-proxy-1"},
        ).get_json()
        token = resolved["lease_token"]
        proxy_url = resolved["proxy_url"]
        self.assertIn("lt=", proxy_url)
        self.assertIn("b64=", proxy_url)

        streamed = anon.get(proxy_url, base_url=PUBLIC_BASE)
        self.assertEqual(streamed.status_code, 200)
        sd = streamed.get_json()
        self.assertEqual(sd["acct_id"], self.family_res["record"]["id"])
        self.assertEqual(sd["acct_name"], "Familia Teste")
        self.assertEqual(anon.head(proxy_url, base_url=PUBLIC_BASE).status_code, 200)

        # Same lease also works on LAN/anonymous when LAN allows it.
        lan_stream = anon.get(proxy_url, base_url=LAN_BASE)
        self.assertEqual(lan_stream.status_code, 200)

        # Lease token can only proxy the exact URL bound to it.
        wrong_b64 = base64.b64encode(b"http://evil.example/other.ts").decode("ascii")
        tampered = proxy_url.replace(
            proxy_url.split("b64=")[1].split("&")[0],
            wrong_b64,
        )
        self.assertNotEqual(anon.get(tampered, base_url=PUBLIC_BASE).status_code, 200)
        self.assertNotEqual(
            anon.get(proxy_url.replace("lt=", "lt=bad", 1), base_url=PUBLIC_BASE).status_code,
            200,
        )
        self.assertNotEqual(
            anon.get(proxy_url.split("&lt=")[0], base_url=PUBLIC_BASE).status_code,
            200,
        )

        # Revoking the account invalidates the lease-authorized proxy stream.
        access.revoke_token(self.family_res["record"]["id"])
        self.assertNotEqual(anon.get(proxy_url, base_url=PUBLIC_BASE).status_code, 200)

    # ------------------------------------------------------ UI / stream hooks
    def test_spa_offload_hooks_and_active_upstream_tracking(self):
        app_root = None
        for cand in (
            Path(os.environ.get("APP_DIR") or ""),
            Path(__file__).resolve().parents[1] / "app",
            Path(__file__).resolve().parents[2] / "app",
        ):
            if cand.is_dir() and (cand / "app.js").is_file():
                app_root = cand
                break
        self.assertIsNotNone(app_root, "app.js directory not found")
        app_js = (app_root / "app.js").read_text(encoding="utf-8")
        for token in (
            "shouldResolveOffload: function",
            "_startOffloadResolve: function",
            '"/api/iptv/resolve"',
            "_beginOffloadPlayback: function",
            "_playOffloadSource: function",
            "_handleOffloadDirectError: function",
            "_fallbackOffloadToProxy: function",
            "_releaseOffloadLease: function",
            "_loadVendorScript: function",
            "hls.min.js",
            "mpegts.min.js",
            "res.mixed_content && res.play_url",
            "res.mixed_content && !res.play_url",
            "keepOffloadLease",
            "body.lease_token",
            "navigator.sendBeacon",
            "offload: !!this._offloadActive",
            "canDirectOffloadStream: function",
            "_offloadProxyFallback",
            "findBufferedSeekRange: function",
            "_loadFmp4MseStream: function",
            "_teardownMseSession: function",
            "_extractFmp4Mime: function",
            "_findMoovEndOffset: function",
            "_kickMsePump: function",
            "_shouldFallbackChronicLiveStall: function",
            "_getVideoBufferedAhead: function",
            "stepLivePrebuf",
            "remux=1",
        ):
            self.assertIn(token, app_js)
        self.assertNotIn("hide_bad=0", app_js)

        ui_js = (app_root / "ui.js").read_text(encoding="utf-8")
        self.assertNotIn("hide_bad=0", ui_js)

        player_js = (app_root / "player.js").read_text(encoding="utf-8")
        for token in ("stepLivePrebuf", "maxBufferLength: 35", "fragLoadingMaxRetry: 5"):
            self.assertIn(token, player_js)

        from routes.play import _normalize_logo
        self.assertEqual(
            _normalize_logo("http://192.168.100.73:7833http://192.168.100.73:7833/logo?b64=abc=="),
            "/logo?b64=abc==",
        )

        # Active proxy upstream tracking used by the line budget.
        saved_relays = dict(stream_mod._active_relays)
        saved_hosts = dict(stream_mod._active_vod_hosts)
        saved_urls = dict(stream_mod._active_vod_urls)
        try:
            with stream_mod._relays_lock:
                stream_mod._active_relays.clear()
                stream_mod._active_relays["relay-1"] = types.SimpleNamespace(url=TS_URL, done=False)
                stream_mod._active_relays["relay-2"] = types.SimpleNamespace(
                    url="http://dead.example/live/a/b/2.ts", done=True
                )
            with stream_mod._active_vod_lock:
                stream_mod._active_vod_hosts.clear()
                stream_mod._active_vod_urls.clear()

            handle1 = stream_mod._track_vod_host_enter(MP4_URL)
            handle2 = stream_mod._track_vod_host_enter(MP4_URL)
            self.assertEqual(handle1, ("cdn.example.org", MP4_URL))
            urls = self._real_active_upstream()
            self.assertEqual(urls.count(TS_URL), 1)
            self.assertEqual(urls.count(MP4_URL), 2)
            self.assertNotIn("http://dead.example/live/a/b/2.ts", urls)
            self.assertEqual(stream_mod._active_vod_hosts, {"cdn.example.org": 2})
            self.assertEqual(stream_mod._active_vod_urls, {MP4_URL: 2})

            stream_mod._track_vod_host_exit(handle1)
            self.assertEqual(stream_mod._active_vod_hosts, {"cdn.example.org": 1})
            self.assertEqual(stream_mod._active_vod_urls, {MP4_URL: 1})
            # Legacy string handle release still decrements the host counter.
            stream_mod._track_vod_host_exit("cdn.example.org")
            self.assertEqual(stream_mod._active_vod_hosts, {})
            self.assertEqual(self._real_active_upstream().count(MP4_URL), 1)
            stream_mod._track_vod_host_exit(handle2)
            self.assertEqual(stream_mod._active_vod_urls, {})
        finally:
            with stream_mod._relays_lock:
                stream_mod._active_relays.clear()
                stream_mod._active_relays.update(saved_relays)
            with stream_mod._active_vod_lock:
                stream_mod._active_vod_hosts.clear()
                stream_mod._active_vod_hosts.update(saved_hosts)
                stream_mod._active_vod_urls.clear()
                stream_mod._active_vod_urls.update(saved_urls)

    def test_xtream_live_path_candidates_and_no_live_readrate(self):
        # Classic /user/pass/id.ts panels offer /live/user/pass/id.m3u8 first.
        cands_classic = stream_mod._candidate_upstream_urls("http://line.example/usuario/senha/12345.ts")
        self.assertEqual(
            cands_classic,
            [
                "http://line.example/live/usuario/senha/12345.m3u8",
                "http://line.example/usuario/senha/12345.ts",
            ],
        )
        # Panels already using /live/user/pass/id.ts stay on continuous TS (slow/403 HLS segments).
        self.assertEqual(
            stream_mod._candidate_upstream_urls("http://dorencdn.online:80/live/43663121/43491296/2176537.ts"),
            ["http://dorencdn.online:80/live/43663121/43491296/2176537.ts"],
        )
        relay = stream_mod.StreamRelay.__new__(stream_mod.StreamRelay)
        relay.start_offset = 0.0
        live_cmd = relay._build_ffmpeg_cmd("http://dorencdn.online:80/live/43663121/43491296/2176537.ts", stdin_pipe=False)
        self.assertNotIn("-readrate", live_cmd)

    def test_lan_proxy_default_and_eac3_mp4_forces_transcode_proxy(self):
        # LAN HTTP skips client offload and routes reliably through local proxy.
        fam_lan = self._login_client(self.family_res, LAN_BASE)
        r_lan = fam_lan.post(
            "/api/iptv/resolve",
            base_url=LAN_BASE,
            json={"url": MP4_URL, "title": "Anime AAC", "is_vod": True, "device_id": "web-lan-1"},
        ).get_json()
        self.assertFalse(r_lan["offload"])
        self.assertEqual(r_lan["mode"], "proxy")
        self.assertEqual(r_lan["reason"], "lan_proxy")
        self.assertTrue(r_lan["proxy_native_vod"])
        self.assertNotIn("remux=1", r_lan["proxy_url"])

        # EAC3/AC3 audio inside .mp4 must never offload or raw-passthrough on browsers (silent audio).
        fam_pub = self._login_client(self.family_res, PUBLIC_BASE)
        with mock.patch("routes.stream._probe_vod_codecs", return_value=("h264", "eac3")):
            r_eac3 = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={"url": MP4_URL, "title": "Anime EAC3", "is_vod": True, "start_sec": 95, "device_id": "web-pub-1"},
            ).get_json()
            self.assertFalse(r_eac3["offload"])
            self.assertFalse(r_eac3["proxy_native_vod"])
            self.assertIn("remux=1", r_eac3["proxy_url"])
            self.assertIn("start=95", r_eac3["proxy_url"])

            # Samsung TV hardware supports EAC3 natively so passthrough remains allowed for tv-* clients.
            r_tv = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={"url": MP4_URL, "title": "Anime EAC3 TV", "is_vod": True, "device_id": "tv-orsay-1"},
            ).get_json()
            self.assertTrue(r_tv["proxy_native_vod"])

        # Explicit MEUTV_IPTV_OFFLOAD=0 disables offload cleanly even on public WAN.
        with mock.patch.dict(os.environ, {"MEUTV_IPTV_OFFLOAD": "0"}):
            r_off = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={"url": TS_URL, "title": "Canal Offload Desligado", "device_id": "web-off-1"},
            ).get_json()
            self.assertFalse(r_off["offload"])
            self.assertEqual(r_off["reason"], "offload_disabled")

    def test_stream_route_transcodes_eac3_mp4_for_web_not_tv(self):
        from flask import Response as FlaskResponse

        stream_app = Flask(__name__)
        stream_app.register_blueprint(stream_mod.stream_bp)

        b64 = base64.b64encode(MP4_URL.encode("utf-8")).decode("ascii")
        client = stream_app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._select_upstream_url", return_value=(MP4_URL, "")), \
             mock.patch("routes.stream._get_cached_dead_vod", return_value=None), \
             mock.patch("routes.stream._ensure_vod_fmp4_reachable", return_value=None), \
             mock.patch("routes.stream._probe_vod_codecs", return_value=("h264", "eac3")), \
             mock.patch("routes.stream._stream_vod_passthrough", return_value=FlaskResponse(b"PASSTHROUGH", status=200)) as pt, \
             mock.patch("routes.stream._stream_vod_fmp4", return_value=FlaskResponse(b"FMP4_AAC", status=200)) as fm:
            r_web = client.get(f"/stream.ts?b64={b64}&fmt=mp4&device=web-test-1", base_url=LAN_BASE)
            self.assertEqual(r_web.get_data(), b"FMP4_AAC")
            fm.assert_called_once()
            pt.assert_not_called()

            fm.reset_mock()
            pt.reset_mock()
            r_tv = client.get(f"/stream.ts?b64={b64}&fmt=mp4&device=tv-orsay-1", base_url=LAN_BASE)
            self.assertEqual(r_tv.get_data(), b"PASSTHROUGH")
            pt.assert_called_once()
            fm.assert_not_called()

    def test_hevc_vod_offloads_when_browser_supports_hevc_and_copies_video_in_night_mode(self):
        from flask import Response as FlaskResponse

        fam_pub = self._login_client(self.family_res, PUBLIC_BASE)
        with mock.patch("routes.stream._probe_vod_codecs", return_value=("hevc", "aac")):
            # Browser without HEVC support falls back to proxy (no hevc=1)
            r_no_hevc = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={"url": MP4_URL, "title": "Odisseia 4K", "is_vod": True, "hevc": False, "device_id": "web-nohevc-1"},
            ).get_json()
            self.assertFalse(r_no_hevc["offload"])
            self.assertFalse(r_no_hevc["proxy_native_vod"])
            self.assertNotIn("hevc=1", r_no_hevc["proxy_url"])

            # Browser confirming HEVC support offloads 4K HEVC directly (0% proxy CPU)
            r_hevc = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={"url": MP4_URL, "title": "Odisseia 4K", "is_vod": True, "hevc": True, "device_id": "web-hevc-1"},
            ).get_json()
            self.assertTrue(r_hevc["offload"])
            self.assertEqual(r_hevc["mode"], "native")
            self.assertTrue(r_hevc["proxy_native_vod"])
            self.assertIn("hevc=1", r_hevc["proxy_url"])

        # /stream.ts with hevc=1 allows passthrough without software transcode
        stream_app = Flask(__name__)
        stream_app.register_blueprint(stream_mod.stream_bp)
        b64 = base64.b64encode(MP4_URL.encode("utf-8")).decode("ascii")
        client = stream_app.test_client()
        with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u), \
             mock.patch("routes.stream._select_upstream_url", return_value=(MP4_URL, "")), \
             mock.patch("routes.stream._get_cached_dead_vod", return_value=None), \
             mock.patch("routes.stream._ensure_vod_fmp4_reachable", return_value=None), \
             mock.patch("routes.stream._probe_vod_codecs", return_value=("hevc", "aac")), \
             mock.patch("routes.stream._stream_vod_passthrough", return_value=FlaskResponse(b"HEVC_PASS", status=200)) as pt, \
             mock.patch("routes.stream._stream_vod_fmp4", return_value=FlaskResponse(b"HEVC_NIGHT", status=200)) as fm:
            r_pass = client.get(f"/stream.ts?b64={b64}&fmt=mp4&hevc=1&device=web-hevc-1", base_url=LAN_BASE)
            self.assertEqual(r_pass.get_data(), b"HEVC_PASS")
            pt.assert_called_once()
            fm.assert_not_called()

            pt.reset_mock()
            r_night = client.get(f"/stream.ts?b64={b64}&fmt=mp4&hevc=1&night=1&device=web-hevc-1", base_url=LAN_BASE)
            self.assertEqual(r_night.get_data(), b"HEVC_NIGHT")
            self.assertTrue(fm.call_args.kwargs.get("allow_hevc"))
            self.assertTrue(fm.call_args.kwargs.get("night_mode"))
            pt.assert_not_called()

    def test_proc_mode_client_unlocks_lan_offload_and_server_forces_proxy(self):
        adm_lan = self._login_client(self.admin_res, LAN_BASE)
        with mock.patch("routes.stream._probe_vod_codecs", return_value=("hevc", "aac")):
            # Explicit proc_mode=client overrides LAN proxy rule so fast local PCs decode directly
            r_lan_client = adm_lan.post(
                "/api/iptv/resolve",
                base_url=LAN_BASE,
                json={
                    "url": MP4_URL,
                    "title": "Odisseia 4K",
                    "is_vod": True,
                    "hevc": True,
                    "proc_mode": "client",
                    "device_id": "web-lan-client-1",
                },
            ).get_json()
            self.assertTrue(r_lan_client["offload"])
            self.assertEqual(r_lan_client["mode"], "native")

        # Explicit proc_mode=server forces server proxy even on public WAN
        fam_pub = self._login_client(self.family_res, PUBLIC_BASE)
        r_pub_server = fam_pub.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={
                "url": MP4_URL,
                "title": "Anime Server",
                "is_vod": True,
                "hevc": False,
                "proc_mode": "server",
                "device_id": "web-pub-server-1",
            },
        ).get_json()
        self.assertFalse(r_pub_server["offload"])
        self.assertEqual(r_pub_server["mode"], "proxy")
        self.assertEqual(r_pub_server["reason"], "server_mode")

    def test_in_iframe_https_live_uses_relay_and_vod_http_stays_in_spa(self):
        fam_pub = self._login_client(self.family_res, PUBLIC_BASE)
        with mock.patch.object(stream_mod, "stop_preview_relays", return_value=1) as stop_prev:
            r_live = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={
                    "url": TS_URL,
                    "title": "HBO",
                    "device_id": "web-iframe-1",
                    "page_https": True,
                    "in_iframe": True,
                    "is_vod": False,
                },
            ).get_json()
            self.assertTrue(stop_prev.called)
            self.assertTrue(r_live["offload"])
            self.assertEqual([s["mode"] for s in r_live["sources"]], ["hls", "mpegts"])
            self.assertTrue(r_live["sources"][0]["url"].startswith("/api/iptv/hls?lt="))
            self.assertTrue(r_live["sources"][1]["url"].startswith("/api/iptv/ts_relay?lt="))
            self.assertFalse(r_live["mixed_content"])
            self.assertEqual(r_live["play_url"], "")

            # HTTP VOD without HTTPS upgrade inside /tv iframe stays in SPA using native passthrough (no /play exit).
            r_vod = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={
                    "url": MP4_URL,
                    "title": "Filme dorencdn",
                    "device_id": "web-iframe-1",
                    "page_https": True,
                    "in_iframe": True,
                    "is_vod": True,
                    "hevc": True,
                    "proc_mode": "client",
                },
            ).get_json()
            self.assertFalse(r_vod["offload"])
            self.assertEqual(r_vod["mode"], "proxy")
            self.assertEqual(r_vod["reason"], "iframe_vod_proxy")
            self.assertTrue(r_vod["proxy_native_vod"])
            self.assertNotIn("remux=1", r_vod["proxy_url"])
            self.assertEqual(r_vod["play_url"], "")

    def test_signed_hls_and_ts_relays_rewrite_and_enforce_auth_and_ssrf(self):
        from routes import play as play_mod

        fam = self._login_client(self.family_res, PUBLIC_BASE)
        resolved = fam.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={"url": TS_URL, "title": "Canal Relay", "device_id": "web-relay-1", "page_https": True, "in_iframe": True},
        ).get_json()
        hls_rel = resolved["sources"][0]["url"]
        ts_rel = resolved["sources"][1]["url"]
        anon = self.app.test_client()

        master_m3u8 = (
            "#EXTM3U\n"
            '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a1",NAME="PT",URI="/audio/pt.m3u8"\n'
            '#EXT-X-KEY:METHOD=AES-128,URI="https://cdn.example.org/key.bin"\n'
            '#EXT-X-MAP:URI="init.mp4"\n'
            "#EXT-X-STREAM-INF:BANDWIDTH=1200000\n"
            "sub/playlist.m3u8\n"
            "#EXTINF:4.0,\n"
            "/seg/001.ts\n"
            "#EXTINF:4.0,\n"
            "http://127.0.0.1/private.ts\n"
        ).encode("utf-8")

        class _FakeResp:
            def __init__(self, body: bytes, final_url: str, status: int = 200, ctype: str = "application/vnd.apple.mpegurl"):
                self._body = body
                self._pos = 0
                self._url = final_url
                self.status = status
                self.headers = {"Content-Type": ctype, "Content-Length": str(len(body))}
                self.closed = False

            def geturl(self):
                return self._url

            def read(self, n=-1):
                if n is None or n < 0:
                    out = self._body[self._pos:]
                    self._pos = len(self._body)
                    return out
                out = self._body[self._pos:self._pos + n]
                self._pos += len(out)
                return out

            def close(self):
                self.closed = True

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        def _fake_safe_url(raw, schemes=("http", "https")):
            s = str(raw or "").strip()
            if "127.0.0.1" in s or "localhost" in s:
                return ""
            return s if s.startswith(("http://", "https://")) else ""

        seen_reqs = []

        def _fake_urlopen(req, timeout=6.0, context=None):
            u = req.full_url if hasattr(req, "full_url") else str(req)
            seen_reqs.append((u, dict(req.headers)))
            if u.endswith("12345.m3u8"):
                return _FakeResp(master_m3u8, "http://edge.example.org/hls/12345.m3u8")
            if u.endswith("key.bin"):
                return _FakeResp(b"K" * 16, u, ctype="application/octet-stream")
            if u.endswith("001.ts"):
                return _FakeResp(b"\x47" * 188, u, ctype="video/mp2t")
            return _FakeResp(b"\x47" * 376, u, ctype="video/mp2t")

        with mock.patch("routes.play.is_safe_remote_url", side_effect=_fake_safe_url), \
             mock.patch("routes.play.safe_urlopen", side_effect=_fake_urlopen):
            r_hls = anon.get(hls_rel, base_url=PUBLIC_BASE)
            self.assertEqual(r_hls.status_code, 200)
            self.assertEqual(r_hls.headers.get("Access-Control-Allow-Origin"), "*")
            body = r_hls.get_data(as_text=True)
            self.assertNotIn("127.0.0.1", body)
            self.assertIn("/api/iptv/hls?", body)
            self.assertIn("/api/iptv/hls_seg?", body)

            # Extract signed segment/key URLs produced by playlist rewrite and fetch them via lt-auth.
            seg_urls = re.findall(r"(/api/iptv/hls_seg\?[^\s\"']+)", body)
            self.assertGreaterEqual(len(seg_urls), 3)
            r_key = anon.get(seg_urls[0], base_url=PUBLIC_BASE)
            self.assertEqual(r_key.status_code, 200)
            self.assertEqual(r_key.get_data(), b"K" * 16)

            r_seg = anon.get(seg_urls[-1], base_url=PUBLIC_BASE, headers={"Range": "bytes=0-187"})
            self.assertEqual(r_seg.status_code, 200)
            self.assertEqual(r_seg.get_data(), b"\x47" * 188)
            self.assertEqual(r_seg.headers.get("Access-Control-Allow-Origin"), "*")
            self.assertEqual(seen_reqs[-1][1].get("Range"), "bytes=0-187")

            # Raw TS relay streams bytes with CORS header.
            r_ts = anon.get(ts_rel, base_url=PUBLIC_BASE)
            self.assertEqual(r_ts.status_code, 200)
            self.assertEqual(r_ts.get_data(), b"\x47" * 376)
            self.assertEqual(r_ts.headers.get("Access-Control-Allow-Origin"), "*")

            # Tampered sig / tampered URL / missing lease rejected.
            self.assertIn(anon.get(hls_rel[:-4] + "0000", base_url=PUBLIC_BASE).status_code, (401, 403, 404))
            bad_u = base64.urlsafe_b64encode(b"https://evil.example/a.ts").decode("ascii").rstrip("=")
            tampered_u = re.sub(r"u=[^&]+", "u=" + bad_u, hls_rel)
            self.assertIn(anon.get(tampered_u, base_url=PUBLIC_BASE).status_code, (401, 403, 404))
            self.assertIn(anon.get("/api/iptv/hls", base_url=PUBLIC_BASE).status_code, (401, 403, 404))

            # Revoking the caller account invalidates signed relay access.
            access.revoke_token(self.family_res["record"]["id"])
            self.assertIn(anon.get(hls_rel, base_url=PUBLIC_BASE).status_code, (401, 403))

    def test_lease_persists_across_memory_reset(self):
        lease = self._create_lease(device_id="web-persist-1", url=MP4_URL, now=None, ttl_sec=60.0)
        token = lease["lease_token"]
        iptv_offload.clear_memory_only()
        reloaded = iptv_offload.open_lease(token)
        self.assertIsNotNone(reloaded)
        self.assertEqual(reloaded["device_id"], "web-persist-1")
        self.assertEqual(reloaded["url"], MP4_URL)

    def test_https_vod_redirect_avoids_play_page_and_keeps_spa(self):
        fam_pub = self._login_client(self.family_res, PUBLIC_BASE)
        from routes import play as play_mod

        with mock.patch.object(
            play_mod,
            "_resolve_https_direct_vod_url",
            return_value="https://misty-cliff.workers.dev/t/1798770000.sig/u/ep.mp4",
        ):
            r = fam_pub.post(
                "/api/iptv/resolve",
                base_url=PUBLIC_BASE,
                json={
                    "url": "http://feliznatalxp.live:80/series/u/p/3395270.mp4",
                    "title": "My Hero Academia S02E01",
                    "device_id": "web-vod-https-1",
                    "page_https": True,
                    "in_iframe": True,
                    "is_vod": True,
                    "proc_mode": "client",
                },
            ).get_json()
            self.assertTrue(r["ok"])
            self.assertTrue(r["offload"])
            self.assertEqual(r["mode"], "native")
            self.assertFalse(r["mixed_content"])
            self.assertEqual(r["play_url"], "")
            self.assertEqual(
                r["sources"],
                [{"url": "https://misty-cliff.workers.dev/t/1798770000.sig/u/ep.mp4", "mode": "native"}],
            )

    def test_play_https_upgraded_stays_in_spa(self):
        fam_pub = self._login_client(self.family_res, PUBLIC_BASE)
        r = fam_pub.post(
            "/api/iptv/resolve",
            base_url=PUBLIC_BASE,
            json={
                "url": MP4_URL,
                "title": "Filme HTTP",
                "device_id": "web-upg-1",
                "page_https": True,
                "in_iframe": True,
                "play_https_upgraded": True,
                "is_vod": True,
                "proc_mode": "client",
            },
        ).get_json()
        self.assertTrue(r["ok"])
        self.assertFalse(r["offload"])
        self.assertEqual(r["mode"], "proxy")
        self.assertEqual(r["reason"], "play_https_upgraded")
        self.assertEqual(r["play_url"], "")


if __name__ == "__main__":
    unittest.main()
