"""Tests for the Stitch mobile remote UI (/remote), per-device heartbeat, command delivery, and music uploads."""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROXY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROXY_DIR not in sys.path:
    sys.path.insert(0, PROXY_DIR)

from flask import Flask  # noqa: E402

from core import access, catalog_db, device_scope, remote_control  # noqa: E402
from core.cast_manager import get_cast_manager, reset_cast_managers  # noqa: E402
from core.channel_health import stream_tracker  # noqa: E402
from routes.access import access_bp, install_access_guard  # noqa: E402
from routes.cast import cast_bp  # noqa: E402
from routes.devices import devices_bp  # noqa: E402
from routes.mobile_remote import mobile_remote_bp  # noqa: E402
from routes.remote import remote_bp  # noqa: E402

PUBLIC_BASE = "https://tv.agilsystem.com.br"
LAN_BASE = "http://192.168.100.73:7833"


def _make_remote_app():
    app = Flask(__name__)
    install_access_guard(app)
    for bp in (access_bp, devices_bp, cast_bp, remote_bp, mobile_remote_bp):
        app.register_blueprint(bp)
    return app


def _reset_runtime_state():
    access._last_touch.clear()
    device_scope._last_touch.clear()
    with remote_control._LOCK:
        remote_control._DEVICE_STATES.clear()
        remote_control._CMD_QUEUES.clear()
        remote_control._CMD_SEQ.clear()
        remote_control._OFFLOAD_WATCH_LAST.clear()
    with stream_tracker._lock:
        stream_tracker._viewers.clear()
    reset_cast_managers()
    catalog_db.invalidate_query_cache()


class MobileRemoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(prefix="meutv_remote_test_")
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
        self.addCleanup(self.tmp_dir.cleanup)
        self.addCleanup(_reset_runtime_state)
        _reset_runtime_state()
        self.app = _make_remote_app()
        # Avoid invoking yt-dlp/network from cast extraction workers during tests.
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

    def test_family_blocked_from_remote_but_can_send_heartbeat(self):
        fam = self._login_client(self.family_res, PUBLIC_BASE)

        self.assertEqual(fam.get("/remote", base_url=PUBLIC_BASE).status_code, 403)
        self.assertEqual(fam.get("/api/remote/state", base_url=PUBLIC_BASE).status_code, 403)
        self.assertEqual(
            fam.post("/api/remote/command", json={"cmd": "playpause"}, base_url=PUBLIC_BASE).status_code,
            403,
        )
        self.assertEqual(fam.get("/remote_media/sample.mp3", base_url=PUBLIC_BASE).status_code, 403)

        hb = fam.post(
            "/api/device/heartbeat",
            json={
                "device_id": "web-parente-1",
                "client": "web",
                "view": "player",
                "is_playing": True,
                "playing": {"title": "Rooster Fighter S01E02", "kind": "vod", "pos_sec": 45, "dur_sec": 1400},
            },
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(hb.status_code, 200)
        snap = remote_control.get_device_state("web-parente-1")
        self.assertIsNotNone(snap)
        self.assertEqual(snap["playing"]["title"], "Rooster Fighter S01E02")

    def test_admin_remote_ui_and_state_prefers_playing_tv(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)

        # Register an idle web player and a playing Samsung TV on the LAN (authenticated TV)
        tv_web = self._login_client(self.admin_res, PUBLIC_BASE)
        r_web = tv_web.post(
            "/api/device/heartbeat",
            json={"device_id": "web-note", "client": "web", "view": "browse", "is_playing": False},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(r_web.status_code, 200)

        tv_sala = self._login_client(self.admin_res, LAN_BASE)
        r_tv = tv_sala.post(
            "/api/device/heartbeat",
            json={
                "device_id": "tv-sala",
                "client": "tv",
                "view": "player",
                "is_playing": True,
                "playing": {
                    "title": "Rooster Fighter EP 04",
                    "group": "ANIMES",
                    "badge": "SÉRIE",
                    "kind": "vod",
                    "paused": False,
                    "pos_sec": 120,
                    "dur_sec": 1400,
                    "volume": 35,
                },
            },
            base_url=LAN_BASE,
        )
        self.assertEqual(r_tv.status_code, 200)

        page = adm.get("/remote", base_url=PUBLIC_BASE)
        self.assertEqual(page.status_code, 200)
        html_txt = page.get_data(as_text=True)
        self.assertIn("Controle pelo Celular", html_txt)
        self.assertIn("Enviar música do celular para a TV", html_txt)

        admin_page = adm.get("/admin", base_url=PUBLIC_BASE)
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn("/remote", admin_page.get_data(as_text=True))

        st = adm.get("/api/remote/state", base_url=PUBLIC_BASE)
        self.assertEqual(st.status_code, 200)
        data = st.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["active_target"], "tv-sala")
        self.assertEqual(data["now_playing"]["title"], "Rooster Fighter EP 04")
        self.assertEqual(data["now_playing"]["volume"], 35)

    def test_command_queue_delivery_and_ack_cycle(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        tv = self._login_client(self.admin_res, LAN_BASE)
        hb = tv.post(
            "/api/device/heartbeat",
            json={"device_id": "tv-quarto", "client": "tv", "view": "player", "is_playing": True, "playing": {"title": "HBO HD"}},
            base_url=LAN_BASE,
        )
        self.assertEqual(hb.status_code, 200)

        r1 = adm.post("/api/remote/command", json={"target": "tv-quarto", "cmd": "key", "key": "ok"}, base_url=PUBLIC_BASE)
        r2 = adm.post("/api/remote/command", json={"target": "tv-quarto", "cmd": "seek", "pos_sec": 320}, base_url=PUBLIC_BASE)
        r3 = adm.post("/api/remote/command", json={"target": "tv-quarto", "cmd": "playpause"}, base_url=PUBLIC_BASE)
        for r in (r1, r2, r3):
            self.assertEqual(r.status_code, 200)

        st_resp1 = tv.get("/status?device=tv-quarto", base_url=LAN_BASE)
        self.assertEqual(st_resp1.status_code, 200)
        st1 = st_resp1.get_json()
        cmds = st1.get("remote_commands") or []
        self.assertEqual([c["cmd"] for c in cmds], ["key", "seek", "playpause"])
        self.assertEqual(cmds[0]["key"], "ok")
        self.assertEqual(cmds[1]["pos_sec"], 320)
        self.assertEqual(st1["remote_cmd_seq"], cmds[-1]["seq"])

        # Ack first two commands -> only command #3 remains pending
        st2 = tv.get(f"/status?device=tv-quarto&cmd_ack={cmds[1]['seq']}", base_url=LAN_BASE).get_json()
        rem = st2.get("remote_commands") or []
        self.assertEqual(len(rem), 1)
        self.assertEqual(rem[0]["cmd"], "playpause")

        # Ack all -> queue empty
        st3 = tv.get(f"/status?device=tv-quarto&cmd_ack={cmds[-1]['seq']}", base_url=LAN_BASE).get_json()
        self.assertEqual(st3.get("remote_commands"), [])

    def test_play_iptv_resolves_dead_host_mirror(self):
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="NOTÍCIAS",Globo News HD',
            "http://dead.example.org/live/gnews.ts",
            '#EXTINF:-1 group-title="NOTÍCIAS",Globo News HD',
            "http://healthy.example.org/live/gnews.ts",
        ])
        db_file = self.tmp / "catalog.db"
        catalog_db.import_text(m3u, label="Teste", source_key="remote:t", source_url="http://healthy.example.org/list.m3u", path=db_file)
        with catalog_db._connect(db_file) as conn:
            dead_row = conn.execute("SELECT id FROM channels WHERE url LIKE '%dead.example.org%'").fetchone()
            self.assertIsNotNone(dead_row)
            dead_cid = str(dead_row["id"])
        catalog_db.mark_host_health("dead.example.org", port=80, status="bad", fail_count=5, path=db_file)
        catalog_db.invalidate_query_cache()

        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        tv = self._login_client(self.admin_res, LAN_BASE)
        hb = tv.post(
            "/api/device/heartbeat",
            json={"device_id": "tv-sala", "client": "tv", "view": "browse", "is_playing": False},
            base_url=LAN_BASE,
        )
        self.assertEqual(hb.status_code, 200)

        res = adm.post(
            "/api/remote/command",
            json={"target": "tv-sala", "cmd": "play_iptv", "id": dead_cid, "name": "Globo News HD"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(res.status_code, 200)
        st_resp = tv.get("/status?device=tv-sala", base_url=LAN_BASE)
        self.assertEqual(st_resp.status_code, 200)
        st = st_resp.get_json()
        cmds = st.get("remote_commands") or []
        self.assertEqual(len(cmds), 1)
        self.assertEqual(cmds[0]["cmd"], "play_iptv")
        self.assertEqual(cmds[0]["channel"]["url"], "http://healthy.example.org/live/gnews.ts")

    def test_upload_music_saves_sanitized_audio_and_serves_admin_only(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        fam = self._login_client(self.family_res, PUBLIC_BASE)

        bad = adm.post(
            "/api/remote/upload-music",
            data={"file": (io.BytesIO(b"MZ"), "malware.exe")},
            content_type="multipart/form-data",
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(bad.status_code, 400)

        payload_bytes = b"ID3\x04\x00test-mp3-frame-data"
        up = adm.post(
            "/api/remote/upload-music",
            data={"file": (io.BytesIO(payload_bytes), "../../Minha Música Top!.mp3"), "target": "tv-sala"},
            content_type="multipart/form-data",
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(up.status_code, 201)
        body = up.get_json()
        self.assertTrue(body["ok"])
        media_path = body["track"]["media_path"]
        self.assertTrue(media_path.startswith("/remote_media/"))
        self.assertNotIn("..", media_path)

        # Admin web and admin-authenticated LAN TV can fetch the uploaded file; family & unauth fail
        got_adm = adm.get(media_path, base_url=PUBLIC_BASE)
        self.assertEqual(got_adm.status_code, 200)
        self.assertEqual(got_adm.data, payload_bytes)
        got_adm.close()

        tv_lan = self._login_client(self.admin_res, LAN_BASE)
        got_lan = tv_lan.get(media_path, base_url=LAN_BASE)
        self.assertEqual(got_lan.status_code, 200)
        got_lan.close()

        self.assertEqual(fam.get(media_path, base_url=PUBLIC_BASE).status_code, 403)
        self.assertIn(self.app.test_client().get(media_path, base_url=LAN_BASE).status_code, (401, 403))

    def test_remote_state_and_commands_scoped_to_caller_account(self):
        other_admin = access.create_token("Outro Admin", role="admin")

        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        other_cli = self._login_client(other_admin, LAN_BASE)
        fam = self._login_client(self.family_res, PUBLIC_BASE)

        # Unbound stale/diag device + family device + second admin device + caller device
        device_scope.touch_device("diag-stale", client="web")
        r_fam = fam.post(
            "/api/device/heartbeat",
            json={"device_id": "web-parente", "client": "web", "view": "player", "is_playing": True, "playing": {"title": "Jogo"}},
            base_url=PUBLIC_BASE,
        )
        r_oth = other_cli.post(
            "/api/device/heartbeat",
            json={"device_id": "tv-outro-admin", "client": "tv", "view": "player", "is_playing": True, "playing": {"title": "Filme"}},
            base_url=LAN_BASE,
        )
        r_mine = adm.post(
            "/api/device/heartbeat",
            json={"device_id": "tv-minha-sala", "client": "tv", "view": "browse", "is_playing": False},
            base_url=PUBLIC_BASE,
        )
        for r in (r_fam, r_oth, r_mine):
            self.assertEqual(r.status_code, 200)

        # Default /api/remote/state only lists devices bound to caller's own code/account
        st_default = adm.get("/api/remote/state", base_url=PUBLIC_BASE).get_json()
        self.assertTrue(st_default["ok"])
        self.assertEqual(st_default["scope"], "account")
        self.assertEqual(st_default["account_name"], "Admin Teste")
        ids_default = [t["id"] for t in (st_default.get("targets") or [])]
        self.assertEqual(ids_default, ["tv-minha-sala"])
        self.assertEqual(st_default["active_target"], "tv-minha-sala")

        # Targeting another account's device or an unbound stale device is blocked by default
        blocked_fam = adm.post(
            "/api/remote/command",
            json={"target": "web-parente", "cmd": "playpause"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(blocked_fam.status_code, 403)
        self.assertEqual(remote_control.poll_commands("web-parente")[0], [])

        blocked_oth = adm.post(
            "/api/remote/command",
            json={"target": "tv-outro-admin", "cmd": "playpause"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(blocked_oth.status_code, 403)
        self.assertEqual(remote_control.poll_commands("tv-outro-admin")[0], [])

        # Access /api/access/me reports account metadata cleanly for Settings Conta tab
        me = fam.get("/api/access/me", base_url=PUBLIC_BASE).get_json()
        self.assertEqual(me["role"], "family")
        self.assertIn("expires_at", me)
        self.assertGreaterEqual(me["devices_count"], 1)

        # Explicit ?scope=all remains available for admin diagnostics when requested
        st_all = adm.get("/api/remote/state?scope=all", base_url=PUBLIC_BASE).get_json()
        self.assertEqual(st_all["scope"], "all")
        ids_all = {t["id"] for t in (st_all.get("targets") or [])}
        self.assertTrue({"tv-minha-sala", "web-parente", "tv-outro-admin", "diag-stale"}.issubset(ids_all))

    def test_remote_search_filters_by_media_type_audio_and_codec(self):
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="FILMES | Legendados",Matrix [L] (1999)',
            "http://s.example.org/movie/matrix_leg.mp4",
            '#EXTINF:-1 group-title="FILMES / AÇÃO",Matrix (1999)',
            "http://s.example.org/movie/matrix_dub.mp4",
            '#EXTINF:-1 group-title="SÉRIES / MAX",Matrix Série S01E01',
            "http://s.example.org/series/matrix_s1.mp4",
            '#EXTINF:-1 group-title="CANAIS",Canal Matrix HEVC H.265',
            "http://s.example.org/live/matrix_hevc.ts",
        ])
        db_file = self.tmp / "catalog.db"
        catalog_db.import_text(m3u, label="Search", source_key="remote:srch", source_url="http://s.example.org/l.m3u", path=db_file)
        catalog_db.invalidate_query_cache()

        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        r_mov = adm.get("/api/remote/search?mode=movie&audio=leg&q=matrix", base_url=PUBLIC_BASE).get_json()
        self.assertEqual([it["title"] for it in r_mov["items"]], ["Matrix [L] (1999)"])
        self.assertEqual(r_mov["items"][0]["mediaType"], "movie")
        self.assertIn("FILME", r_mov["items"][0]["badge"])

        r_live_noh = adm.get("/api/remote/search?mode=live&no_hevc=1&q=matrix", base_url=PUBLIC_BASE).get_json()
        self.assertEqual(r_live_noh["items"], [])

        # Series formatted display_title, genre/year filter, and rich_meta enrichment
        ser_m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- Hero S01E05 - O Confronto (2024)',
            "http://s.example.org/series/u/p/9001.mp4",
        ])
        catalog_db.import_text(ser_m3u, label="Ser", source_key="remote:serm", source_url="http://s.example.org/s.m3u", path=db_file)
        ep_id = catalog_db.list_channels(query="Hero S01E05", path=db_file)["channels"][0]["id"]
        catalog_db.upsert_rich_meta_batch([{
            "key": f"ep:{ep_id}",
            "kind": "episode",
            "title": "- Hero S01E05 - O Confronto",
            "plot": "Episódio épico.",
            "rating": 8.6,
            "duration_secs": 1440,
            "year": 2024,
        }], path=db_file)
        catalog_db.invalidate_query_cache()
        r_ser = adm.get("/api/remote/search?mode=series&genre=AnimesPLUS&year=2024&q=Hero", base_url=PUBLIC_BASE).get_json()
        self.assertEqual(len(r_ser["items"]), 1)
        self.assertEqual(r_ser["items"][0]["display_title"], "Hero")
        self.assertEqual(r_ser["items"][0]["duration"], "24m")
        self.assertEqual(r_ser["items"][0]["rating"], 8.6)
        self.assertIn("O Confronto", r_ser["items"][0]["badge"])


    def test_pair_code_binds_device_and_supports_rename_remove(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        fam = self._login_client(self.family_res, PUBLIC_BASE)
        admin_id = self.admin_res["record"]["id"]

        # Only admin accounts can generate pairing codes.
        r_forbidden = fam.post("/api/devices/pair-code", json={}, base_url=PUBLIC_BASE)
        self.assertEqual(r_forbidden.status_code, 403)

        r_pair = adm.post("/api/devices/pair-code", json={}, base_url=PUBLIC_BASE)
        self.assertEqual(r_pair.status_code, 201)
        pair = r_pair.get_json()
        self.assertTrue(pair["ok"])
        self.assertRegex(pair["code"], r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
        self.assertEqual(pair["account_id"], admin_id)
        self.assertTrue(pair["pair_url"].startswith(f"{PUBLIC_BASE}/parear/{pair['code']}"))

        # Behind the tunnel (HTTP locally + forwarded HTTPS host) the link must still be https.
        fwd_pair = adm.post(
            "/api/devices/pair-code",
            json={},
            headers={"X-Forwarded-Proto": "https"},
            base_url="http://tv.agilsystem.com.br",
        )
        self.assertEqual(fwd_pair.status_code, 201)
        self.assertTrue(fwd_pair.get_json()["pair_url"].startswith("https://tv.agilsystem.com.br/parear/"))

        # Public pairing page (no session) renders the code and sanitizes path input.
        anon = self.app.test_client()
        page = anon.get(f"/parear/{pair['code']}", base_url=PUBLIC_BASE)
        self.assertEqual(page.status_code, 200)
        self.assertIn(pair["code"], page.get_data(as_text=True))
        bad_page = anon.get("/parear/%3Cscript%3Ealert(1)%3Cscript%3E", base_url=PUBLIC_BASE)
        self.assertEqual(bad_page.status_code, 200)
        self.assertNotIn("alert(1)", bad_page.get_data(as_text=True))

        # Unauthenticated device redeems the one-time code and gets bound to admin's account.
        redeem = anon.post(
            "/api/device/pair",
            json={"code": pair["code"], "device_id": "web-sim-1", "name": "Simulador Teste", "client": "web"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(redeem.status_code, 200)
        rbody = redeem.get_json()
        self.assertTrue(rbody["ok"])
        self.assertEqual(rbody["device_id"], "web-sim-1")
        self.assertEqual(rbody["account_id"], admin_id)
        self.assertEqual(rbody["device"]["account_id"], admin_id)
        self.assertEqual(rbody["device"]["name"], "Simulador Teste")
        tok_rec = access.get_token(admin_id)
        self.assertIn("web-sim-1", tok_rec["devices_seen"])

        # Reuse, invalid and expired codes are rejected.
        reused = anon.post(
            "/api/device/pair",
            json={"code": pair["code"], "device_id": "web-sim-2"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(reused.status_code, 400)
        self.assertIn("utilizado", reused.get_json()["error"].lower())
        invalid = anon.post(
            "/api/device/pair",
            json={"code": "ZZZZ-ZZZZ", "device_id": "web-sim-2"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(invalid.status_code, 400)

        exp_pair = adm.post("/api/devices/pair-code", json={"ttl_sec": 60}, base_url=PUBLIC_BASE).get_json()
        with mock.patch("core.device_scope.time.time", return_value=exp_pair["expires_at"] + 5):
            expired = anon.post(
                "/api/device/pair",
                json={"code": exp_pair["code"], "device_id": "web-exp-1"},
                base_url=PUBLIC_BASE,
            )
        self.assertEqual(expired.status_code, 400)
        self.assertIn("expirado", expired.get_json()["error"].lower())

        # Device is listed under admin's account with online status.
        listed = adm.get("/api/devices", base_url=PUBLIC_BASE).get_json()
        rows = {d["id"]: d for d in listed["devices"]}
        self.assertIn("web-sim-1", rows)
        self.assertEqual(rows["web-sim-1"]["account_id"], admin_id)
        self.assertEqual(rows["web-sim-1"]["account_name"], "Admin Teste")

        # Rename via PATCH.
        renamed = adm.patch(
            "/api/devices/web-sim-1",
            json={"name": "TV do Quarto"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.get_json()["device"]["name"], "TV do Quarto")

        # Queue a cast item then remove the device: queue/state/token link are cleaned up.
        q = adm.post(
            "/queue",
            json={"url": "https://example.com/a.mp4", "title": "A", "play_now": False},
            headers={"X-Device-Id": "web-sim-1"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(q.status_code, 201)
        self.assertEqual(len(get_cast_manager("web-sim-1").queue), 1)
        rm = adm.delete("/api/devices/web-sim-1", base_url=PUBLIC_BASE)
        self.assertEqual(rm.status_code, 200)
        self.assertTrue(rm.get_json()["removed"])
        self.assertEqual(len(get_cast_manager("web-sim-1").queue), 0)
        self.assertIsNone(remote_control.get_device_state("web-sim-1"))
        self.assertNotIn("web-sim-1", access.get_token(admin_id)["devices_seen"])
        listed2 = adm.get("/api/devices", base_url=PUBLIC_BASE).get_json()
        self.assertNotIn("web-sim-1", {d["id"] for d in listed2["devices"]})

    def test_cast_queue_status_and_commands_scoped_per_physical_device(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        admin_id = self.admin_res["record"]["id"]
        for did, client in (("tv-a", "tv"), ("web-b", "web")):
            hb = adm.post(
                "/api/device/heartbeat",
                json={"device_id": did, "client": client, "view": "browse", "is_playing": False},
                base_url=PUBLIC_BASE,
            )
            self.assertEqual(hb.status_code, 200)

        qa = adm.post(
            "/queue",
            json={"url": "https://example.com/a.mp4", "title": "Item A", "play_now": False},
            headers={"X-Device-Id": "tv-a"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(qa.status_code, 201)
        self.assertEqual(qa.get_json()["device_id"], "tv-a")
        self.assertEqual(qa.get_json()["queue_count"], 1)

        qb = adm.post(
            "/queue",
            json={"url": "https://example.com/b.mp4", "title": "Item B", "play_now": False},
            headers={"X-Device-Id": "web-b"},
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(qb.status_code, 201)
        self.assertEqual(qb.get_json()["device_id"], "web-b")
        self.assertEqual(qb.get_json()["queue_count"], 1)

        # Each physical device owns its own queue and profile_id is separated from device_id.
        mgr_a = get_cast_manager("tv-a")
        mgr_b = get_cast_manager("web-b")
        self.assertEqual([it.title for it in mgr_a.queue], ["Item A"])
        self.assertEqual([it.title for it in mgr_b.queue], ["Item B"])
        self.assertEqual(mgr_a.queue[0].device_id, "tv-a")
        self.assertEqual(mgr_a.queue[0].profile_id, f"acct_{admin_id}")

        qa_get = adm.get("/queue?device=tv-a", base_url=PUBLIC_BASE).get_json()
        qb_get = adm.get("/queue?device=web-b", base_url=PUBLIC_BASE).get_json()
        self.assertEqual(qa_get["device_id"], "tv-a")
        self.assertEqual([it["title"] for it in qa_get["items"]], ["Item A"])
        self.assertEqual(qb_get["device_id"], "web-b")
        self.assertEqual([it["title"] for it in qb_get["items"]], ["Item B"])

        st_a = adm.get("/status?device=tv-a", base_url=PUBLIC_BASE).get_json()
        st_b = adm.get("/status?device=web-b", base_url=PUBLIC_BASE).get_json()
        self.assertEqual(st_a["device_id"], "tv-a")
        self.assertEqual(st_a["queue_count"], 1)
        self.assertEqual(st_b["device_id"], "web-b")
        self.assertEqual(st_b["queue_count"], 1)

        # Remote queue_add targets only the requested device.
        add_b = adm.post(
            "/api/remote/command",
            json={
                "target": "web-b",
                "cmd": "queue_add",
                "url": "https://example.com/c.mp3",
                "media_type": "music",
                "title": "Item C",
            },
            base_url=PUBLIC_BASE,
        )
        self.assertEqual(add_b.status_code, 200)
        self.assertEqual(add_b.get_json()["queue_count"], 2)
        self.assertEqual(len(mgr_a.queue), 1)
        self.assertEqual(len(mgr_b.queue), 2)

        # Remote state returns the queue of the selected target only.
        state_b = adm.get("/api/remote/state?target=web-b", base_url=PUBLIC_BASE).get_json()
        self.assertEqual(state_b["active_target"], "web-b")
        self.assertEqual(state_b["queue"]["device_id"], "web-b")
        self.assertEqual(len(state_b["queue"]["items"]), 2)

        # Removing an item from tv-a must not touch web-b's queue.
        item_a_id = qa_get["items"][0]["id"]
        del_a = adm.delete(f"/queue/{item_a_id}?device=tv-a", base_url=PUBLIC_BASE)
        self.assertEqual(del_a.status_code, 200)
        self.assertEqual(len(mgr_a.queue), 0)
        self.assertEqual(len(mgr_b.queue), 2)

        clear_b = adm.post("/queue/clear?device=web-b", json={"device_id": "web-b"}, base_url=PUBLIC_BASE)
        self.assertEqual(clear_b.status_code, 200)
        self.assertEqual(len(mgr_b.queue), 0)
        self.assertEqual(len(mgr_a.queue), 0)

    def test_remote_devices_ui_qr_asset_and_tv_simulator_device_param(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)

        remote = adm.get("/remote", base_url=PUBLIC_BASE)
        self.assertEqual(remote.status_code, 200)
        html_txt = remote.get_data(as_text=True)
        for token in ("pane-devices", "tab-devices", "/tv-app/vendor/qrcode.min.js",
                      "generatePairCode", "loadDevices", "renameDeviceUi", "removeDeviceUi"):
            self.assertIn(token, html_txt)

        qr_js = adm.get("/tv-app/vendor/qrcode.min.js", base_url=PUBLIC_BASE)
        self.assertEqual(qr_js.status_code, 200)
        self.assertIn("createSvgTag", qr_js.get_data(as_text=True))

        tv_page = adm.get("/tv?device=web-teste-1", base_url=PUBLIC_BASE)
        self.assertEqual(tv_page.status_code, 200)
        tv_html = tv_page.get_data(as_text=True)
        self.assertNotIn("tvDeviceBtn", tv_html)
        self.assertIn("simParams", tv_html)
        self.assertIn("buildTvFrameSrc", tv_html)

        app_js = adm.get("/tv-app/app.js", base_url=PUBLIC_BASE)
        self.assertEqual(app_js.status_code, 200)
        js_txt = app_js.get_data(as_text=True)
        self.assertIn("PREVIEW_DEVICE_ID", js_txt)
        self.assertIn("castStateMatches", js_txt)
        self.assertIn('/queue?device=', js_txt)
        self.assertIn('streamUrlWithStart', js_txt)  # still ES5 app entrypoint

        # TV simulator route works for family viewers too (not admin-only).
        fam = self._login_client(self.family_res, PUBLIC_BASE)
        self.assertEqual(fam.get("/tv?device=web-fam-1", base_url=PUBLIC_BASE).status_code, 200)

    def test_tv_player_ui_buffer_volume_autohide_and_wheel_hooks(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)

        index = adm.get("/tv-app/index.html", base_url=PUBLIC_BASE)
        self.assertEqual(index.status_code, 200)
        html = index.get_data(as_text=True)
        for token in (
            'id="osdBuffer"',
            'class="progress-buffer"',
            'id="osdProgress"',
            'id="osdMuteBtn"',
            'id="osdMuteIcon"',
            'id="osdVolumeSlider"',
            "Main.onVolumeSliderInput(this.value)",
            "Main.onVolumeSliderUp()",
            'id="i-volume"',
            'id="i-mute"',
        ):
            self.assertIn(token, html)

        css = adm.get("/tv-app/css/meutv.css", base_url=PUBLIC_BASE)
        self.assertEqual(css.status_code, 200)
        css_txt = css.get_data(as_text=True)
        for token in (
            ".mc-po-progress .progress-buffer",
            ".mc-po-progress .progress-buf-seg",
            ".mc-po-progress .progress-fill",
            ".mc-po-volslider",
            ".mc-po-icon.muted",
        ):
            self.assertIn(token, css_txt)

        app_js = adm.get("/tv-app/app.js", base_url=PUBLIC_BASE)
        self.assertEqual(app_js.status_code, 200)
        js_txt = app_js.get_data(as_text=True)
        for token in (
            "updateVodBufferDisplay: function",
            "progress-buf-seg",
            "setVolumePercent: function",
            "onVolumeSliderInput: function",
            "syncVolumeUI: function",
            "onPlayerWheel: function",
            "openSeriesEpisodesTray: function",
            "_progressDragging || Main._volumeDragging",
            'pv.addEventListener("wheel"',
            "isDirectStream",
        ):
            self.assertIn(token, js_txt)

        ui_js = adm.get("/tv-app/ui.js", base_url=PUBLIC_BASE)
        self.assertEqual(ui_js.status_code, 200)
        ui_txt = ui_js.get_data(as_text=True)
        for token in (
            'if (!o.kind) o.kind = "direct_ts"',
            'if (!o.source) o.source = "iptv"',
            'kind: "direct_ts",\n            source: "iptv"',
        ):
            self.assertIn(token, ui_txt)

        for token in (
            "canDirectOffloadStream: function",
            "_offloadProxyFallback",
            "offload: !!this._offloadActive",
        ):
            self.assertIn(token, js_txt)

    def test_tv_player_bugfix_hooks_vod_seek_error_pause_buffer_wheel_and_cast_recovery(self):
        adm = self._login_client(self.admin_res, PUBLIC_BASE)

        index = adm.get("/tv-app/index.html", base_url=PUBLIC_BASE)
        self.assertEqual(index.status_code, 200)
        html = index.get_data(as_text=True)
        for token in (
            'id="loadVodActions"',
            'id="btnVodRetry"',
            "Main.retryLoadPanelError()",
        ):
            self.assertIn(token, html)

        app_js = adm.get("/tv-app/app.js", base_url=PUBLIC_BASE)
        self.assertEqual(app_js.status_code, 200)
        js_txt = app_js.get_data(as_text=True)
        for token in (
            # Bug 1: wheel popup keeps full card rows except the sections row 0.
            'var visibleRows = (this.trayFocusArea === "sections" && this.trayRowOffset === 0)',
            "Math.min(maxVisibleRows, totalRows)",
            "onPlayerWheel: function",
            # Bug 2: native seek display + contiguous buffer chain from current position.
            "beginNativeSeekDisplay: function",
            "endNativeSeekDisplay: function",
            "checkSeek(4000)",
            "pendingNativeSeek",
            "var gapTol = 0.6;",
            "var segStart = Math.max(0, Math.min(dur, Math.max(cur, chainStart)));",
            # Bug 3: VOD never falls into the live offline prompt; shows retry panel.
            "handleVodPlaybackFailure: function",
            "showVodError: function",
            "retryVodError: function",
            'panel.className = "loading-panel vod-error"',
            'self.handleVodPlaybackFailure("ERRO NO STREAM (" + code + ")", code);',
            # Bug 4: paused VOD keeps filling buffer behind the canvas cover.
            "startPausedBufferFill: function",
            "stopPausedBufferFill: function",
            "ensurePauseBufferCanvas: function",
            "pauseBufferCanvas",
            "_pauseBufferMaxAhead: 180",
            "startVodPrebuffer: function",
            # YouTube cast recovery.
            "recoverCastStream: function",
            "restartCastPlayback: function",
            "checkCastPlaybackStall: function",
            'cast_recover reason=',
            "ended_early",
            "server_idle_after_reconnect",
            "errPlayPending || errRecastRecent",
            'self.lastCastServerStatus === "idle" || self.lastCastServerStatus === "error"',
        ):
            self.assertIn(token, js_txt)

        # The pause-buffer canvas sits above the <video> but below OSD/loading panels.
        self.assertIn('c.style.zIndex = "2";', js_txt)
        css = adm.get("/tv-app/css/meutv.css", base_url=PUBLIC_BASE)
        self.assertEqual(css.status_code, 200)
        self.assertIn(".loading-panel.vod-error", css.get_data(as_text=True))

    def test_offload_heartbeat_credits_account_watch_time_and_skips_when_proxied(self):
        from core import iptv_profile

        adm = self._login_client(self.admin_res, PUBLIC_BASE)
        acct_id = self.admin_res["record"]["id"]
        acct_scope = f"acct_{acct_id}"
        direct_url = "https://cdn.example.org/live/pluto.m3u8"
        proxied_url = "http://panel.example.org/live/1.ts"

        # Route smoke check for offload=True heartbeat payload
        r_http = adm.post(
            "/api/device/heartbeat",
            base_url=PUBLIC_BASE,
            json={
                "device_id": "web-offload-route",
                "client": "web",
                "view": "player",
                "is_playing": True,
                "playing": {"title": "Pluto Rota", "group": "Pluto TV", "url": direct_url, "paused": False, "offload": True},
            },
        )
        self.assertEqual(r_http.status_code, 200)
        snap = remote_control.get_device_state("web-offload-route")
        self.assertTrue(snap["playing"]["offload"])

        # Deterministic elapsed timestamps across consecutive offload heartbeats
        remote_control.update_heartbeat(
            "web-offload-1",
            {
                "client": "web",
                "view": "player",
                "is_playing": True,
                "playing": {"title": "Pluto Teste", "group": "Pluto TV", "url": direct_url, "paused": False, "offload": True},
            },
            account_id=acct_id,
            now=1000.0,
        )
        self.assertEqual(iptv_profile.get_watch_map(acct_scope), {})

        remote_control.update_heartbeat(
            "web-offload-1",
            {
                "client": "web",
                "view": "player",
                "is_playing": True,
                "playing": {"title": "Pluto Teste", "group": "Pluto TV", "url": direct_url, "paused": False, "offload": True},
            },
            account_id=acct_id,
            now=1012.0,
        )
        wm = iptv_profile.get_watch_map(acct_scope)
        cid = iptv_profile.channel_id_for_url(direct_url)
        self.assertIn(cid, wm)
        self.assertGreaterEqual(wm[cid]["watch_sec"], 11.0)

        # Proxied streams (offload=False) must NOT double-credit via heartbeat
        remote_control.update_heartbeat(
            "web-offload-2",
            {"client": "web", "view": "player", "is_playing": True, "playing": {"title": "HBO", "url": proxied_url, "paused": False, "offload": False}},
            account_id=acct_id,
            now=1020.0,
        )
        remote_control.update_heartbeat(
            "web-offload-2",
            {"client": "web", "view": "player", "is_playing": True, "playing": {"title": "HBO", "url": proxied_url, "paused": False, "offload": False}},
            account_id=acct_id,
            now=1032.0,
        )
        self.assertNotIn(iptv_profile.channel_id_for_url(proxied_url), iptv_profile.get_watch_map(acct_scope))


if __name__ == "__main__":
    unittest.main()
