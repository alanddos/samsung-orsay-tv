"""Tests for per-device IPTV profiles (stage 1.2)."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

_TEST_ROOT = tempfile.mkdtemp(prefix="meutv_iptv_profile_")
os.environ.setdefault("MEUTV_DISABLE_BACKGROUND", "1")
os.environ["MEUTV_DISABLE_BACKGROUND"] = "1"
os.environ["CACHE_DIR"] = _TEST_ROOT
os.environ["PLAYLISTS_DIR"] = os.path.join(_TEST_ROOT, "playlists")

from core import device_scope, iptv_profile  # noqa: E402

URL_A = "https://example.com/live/canal-a.ts"
URL_B = "https://example.com/live/canal-b.ts"
URL_DEFAULT = "https://example.com/live/canal-default.ts"


class IptvProfileDeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="case_", dir=_TEST_ROOT))
        os.environ["CACHE_DIR"] = str(self.tmp)
        os.environ["PLAYLISTS_DIR"] = str(self.tmp / "playlists")
        with device_scope._lock:
            device_scope._last_touch.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_watch_favorites_and_categories_are_isolated(self):
        cid_a = iptv_profile.channel_id_for_url(URL_A)
        iptv_profile.record_iptv_watch(
            URL_A, 120.0, name="Canal A", group="Esportes", new_session=True, device_id="web-a"
        )
        iptv_profile.add_favorite_channel(
            url=URL_B, cid="fav-b", name="Canal B", group="Filmes", device_id="web-b"
        )
        iptv_profile.record_category_access("Filmes", 2.0, device_id="web-a")
        iptv_profile.add_favorite_channel(
            url=URL_DEFAULT, cid="fav-default", name="Canal Default", device_id="default"
        )

        watch_a = iptv_profile.get_watch_map("web-a")
        self.assertIn(cid_a, watch_a)
        self.assertEqual(watch_a[cid_a]["watch_sec"], 120)
        self.assertEqual(watch_a[cid_a]["sessions"], 1)
        self.assertEqual(watch_a[cid_a]["watch_label"], "2m")
        self.assertEqual(set(iptv_profile.get_watch_map("web-b").keys()), {"fav-b"})
        self.assertEqual(set(iptv_profile.get_watch_map("default").keys()), {"fav-default"})
        self.assertNotIn(cid_a, iptv_profile.get_watch_map("web-b"))
        self.assertNotIn(cid_a, iptv_profile.get_watch_map("default"))

        self.assertTrue(iptv_profile.is_favorite_channel(cid=cid_a, device_id="web-a"))
        self.assertFalse(iptv_profile.is_favorite_channel(cid=cid_a, device_id="web-b"))
        self.assertFalse(iptv_profile.is_favorite_channel(cid=cid_a, device_id="default"))
        self.assertTrue(iptv_profile.is_favorite_channel(cid="fav-b", device_id="web-b"))
        self.assertFalse(iptv_profile.is_favorite_channel(cid="fav-b", device_id="web-a"))

        self.assertEqual(iptv_profile.get_category_scores("web-a"), {"esportes": 10.0, "filmes": 2.0})
        self.assertEqual(iptv_profile.get_category_scores("web-b"), {})
        self.assertEqual(iptv_profile.get_category_scores("default"), {})

        favs_a = {f["cid"] for f in iptv_profile.get_favorites_summary(device_id="web-a")}
        favs_b = {f["cid"] for f in iptv_profile.get_favorites_summary(device_id="web-b")}
        favs_default = {f["cid"] for f in iptv_profile.get_favorites_summary(device_id="default")}
        self.assertEqual(favs_a, {cid_a})
        self.assertEqual(favs_b, {"fav-b"})
        self.assertEqual(favs_default, {"fav-default"})

        self.assertTrue(iptv_profile.remove_favorite_channel("fav-b", device_id="web-b"))
        self.assertEqual(iptv_profile.get_favorites_summary(device_id="web-b"), [])
        self.assertIn(cid_a, {f["cid"] for f in iptv_profile.get_favorites_summary(device_id="web-a")})

        iptv_profile.clear_favorites(device_id="web-a")
        self.assertEqual(iptv_profile.get_favorites_summary(device_id="web-a"), [])
        self.assertEqual(
            {f["cid"] for f in iptv_profile.get_favorites_summary(device_id="default")},
            {"fav-default"},
        )
        self.assertEqual(iptv_profile.get_favorites_summary(device_id="web-b"), [])

    def test_default_profile_stays_in_legacy_cache_root(self):
        cid_default = iptv_profile.channel_id_for_url(URL_DEFAULT)
        cid_a = iptv_profile.channel_id_for_url(URL_A)
        iptv_profile.record_iptv_watch(URL_DEFAULT, 60.0, name="Default", device_id="default")
        self.assertTrue((self.tmp / "iptv_profile.json").is_file())
        self.assertFalse((self.tmp / "devices" / "default" / "iptv_profile.json").exists())

        iptv_profile.record_iptv_watch(URL_A, 60.0, name="Canal A", device_id="web-a")
        self.assertTrue((self.tmp / "devices" / "web-a" / "iptv_profile.json").is_file())
        self.assertEqual(set(iptv_profile.get_watch_map("default").keys()), {cid_default})
        self.assertEqual(set(iptv_profile.get_watch_map("web-a").keys()), {cid_a})

    def test_update_meta_and_backfill_are_per_device(self):
        cid_a = iptv_profile.channel_id_for_url(URL_A)
        iptv_profile.add_favorite_channel(cid="cid-backfill", name="Sem URL", device_id="web-a")
        iptv_profile.add_favorite_channel(cid="cid-backfill", name="Sem URL", device_id="web-b")

        iptv_profile.update_channel_meta(URL_A, name="Canal A", group="Noticias", device_id="web-a")
        # Not tracked yet in web-a; no entry should be created for URL_A.
        self.assertNotIn(cid_a, iptv_profile.get_watch_map("web-a"))

        iptv_profile.record_iptv_watch(URL_A, 30.0, name="Canal A", group="Esportes", device_id="web-a")
        iptv_profile.update_channel_meta(URL_A, name="Canal A2", group="Noticias", device_id="web-a")
        self.assertEqual(iptv_profile.get_watch_map("web-a")[cid_a]["name"], "Canal A2")
        self.assertEqual(iptv_profile.get_watch_map("web-a")[cid_a]["group"], "Noticias")
        self.assertNotIn(cid_a, iptv_profile.get_watch_map("web-b"))
        self.assertEqual(iptv_profile.get_watch_map("web-b")["cid-backfill"]["name"], "Sem URL")

        iptv_profile.backfill_favorite_urls({"cid-backfill": URL_B}, device_id="web-a")
        favs_a = {f["cid"]: f for f in iptv_profile.get_favorites_summary(device_id="web-a")}
        favs_b = {f["cid"]: f for f in iptv_profile.get_favorites_summary(device_id="web-b")}
        self.assertEqual(favs_a["cid-backfill"]["url"], URL_B)
        self.assertEqual(favs_b["cid-backfill"]["url"], "")

    def test_favorites_route_isolates_header_and_query_devices(self):
        try:
            from flask import Flask
            from routes.iptv import iptv_bp
        except Exception as exc:
            self.skipTest(f"flask/rotas indisponiveis: {exc}")

        app = Flask(__name__)
        app.register_blueprint(iptv_bp)
        client = app.test_client()

        r = client.post(
            "/api/iptv/favorites",
            headers={"X-Device-Id": "web-a"},
            json={"cid": "cid-a", "name": "Canal A", "url": URL_A, "action": "add"},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["is_favorite"])

        r = client.post(
            "/api/iptv/favorites?device=web-b",
            json={"cid": "cid-b", "name": "Canal B", "url": URL_B, "action": "add"},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

        favs_a = client.get("/api/iptv/favorites", headers={"X-Device-Id": "web-a"}).get_json()
        favs_b = client.get("/api/iptv/favorites", headers={"X-Device-Id": "web-b"}).get_json()
        favs_default = client.get("/api/iptv/favorites").get_json()
        self.assertEqual({f["cid"] for f in favs_a["favorites"]}, {"cid-a"})
        self.assertEqual({f["cid"] for f in favs_b["favorites"]}, {"cid-b"})
        self.assertEqual(favs_default["favorites"], [])

        r = client.delete("/api/iptv/favorites?clear=1", headers={"X-Device-Id": "web-a"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(iptv_profile.get_favorites_summary(device_id="web-a"), [])
        self.assertEqual(
            {f["cid"] for f in iptv_profile.get_favorites_summary(device_id="web-b")},
            {"cid-b"},
        )

        epg = client.get(
            "/api/iptv/epg?cid=cid-b&device=web-b",
        ).get_json()
        self.assertTrue(epg["is_favorite"])
        epg_a = client.get(
            "/api/iptv/epg?cid=cid-b",
            headers={"X-Device-Id": "web-a"},
        ).get_json()
        self.assertFalse(epg_a["is_favorite"])

    def test_family_account_profile_isolation_and_server_resume(self):
        try:
            from flask import Flask
            from core import access
            from routes.access import access_bp, install_access_guard
            from routes.iptv import _sanitize_sources_for_client, iptv_bp
        except Exception as exc:
            self.skipTest(f"flask/rotas indisponiveis: {exc}")

        app = Flask(__name__)
        install_access_guard(app)
        app.register_blueprint(access_bp)
        app.register_blueprint(iptv_bp)

        mae_cred = access.create_token("Mãe", days=30, role="family")
        pai_cred = access.create_token("Pai", days=30, role="family")
        pub = "https://tv.agilsystem.com.br"

        mae_dev1 = app.test_client()
        mae_dev1.post("/entrar", base_url=pub, data={"code": mae_cred["code"]})

        # Mãe favorites canal A and saves resume on dev1, even attempting ?device=spoof
        r_fav = mae_dev1.post(
            "/api/iptv/favorites?device=web-outro-roubado",
            base_url=pub,
            headers={"X-Device-Id": "cel-mae"},
            json={"cid": "cid-mae", "name": "Canal Mãe", "url": URL_A, "action": "add"},
        )
        self.assertEqual(r_fav.status_code, 200)
        r_res = mae_dev1.post(
            "/api/iptv/resume?device=web-outro-roubado",
            base_url=pub,
            headers={"X-Device-Id": "cel-mae"},
            json={"keys": ["vod:rooster fighter s01e01", "url:" + URL_A], "pos": 846, "duration": 1420.4, "title": "Ep1"},
        )
        self.assertEqual(r_res.status_code, 200)

        # Spoofed device did NOT touch "web-outro-roubado"; it scoped to Mãe's account!
        self.assertEqual(iptv_profile.get_favorites_summary(device_id="web-outro-roubado"), [])
        self.assertEqual(iptv_profile.get_resumes(device_id="web-outro-roubado"), {})

        # Mãe uses the SAME code on a second device ("tv-mae") -> sees same favorites + resume!
        mae_dev2 = app.test_client()
        mae_dev2.post("/entrar", base_url=pub, data={"code": mae_cred["code"]})
        favs_mae2 = mae_dev2.get("/api/iptv/favorites", base_url=pub, headers={"X-Device-Id": "tv-mae"}).get_json()
        res_mae2 = mae_dev2.get("/api/iptv/resume", base_url=pub, headers={"X-Device-Id": "tv-mae"}).get_json()
        self.assertEqual({f["cid"] for f in favs_mae2["favorites"]}, {"cid-mae"})
        self.assertEqual(res_mae2["resumes"]["vod:rooster fighter s01e01"]["p"], 846)

        # Two distinct devices were recorded on Mãe's token for future visibility.
        mae_tok = access.get_token(mae_cred["record"]["id"])
        self.assertEqual(mae_tok["devices_count"], 2)

        # Pai uses a DIFFERENT code -> completely empty favorites & resume (no cross-account leak).
        pai_client = app.test_client()
        pai_client.post("/entrar", base_url=pub, data={"code": pai_cred["code"]})
        favs_pai = pai_client.get("/api/iptv/favorites", base_url=pub, headers={"X-Device-Id": "cel-pai"}).get_json()
        res_pai = pai_client.get("/api/iptv/resume", base_url=pub, headers={"X-Device-Id": "cel-pai"}).get_json()
        self.assertEqual(favs_pai["favorites"], [])
        self.assertEqual(res_pai["resumes"], {})

        # Sources URL containing IPTV provider credentials is stripped for family sessions.
        with app.test_request_context("/api/iptv/channels", base_url=pub):
            from flask import g
            g.access_role = "family"
            sanitized = _sanitize_sources_for_client([{"name": "Minha Lista", "url": "http://secret:pass@host/list.m3u"}])
            self.assertEqual(sanitized, [{"name": "Minha Lista"}])

        # Family feedback "mark_bad" hides locally for Mãe without polluting global health!
        r_fb = mae_dev1.post(
            "/api/iptv/feedback",
            base_url=pub,
            json={"id": "cid-live-ok", "name": "Canal Bom", "event": "mark_bad"},
        )
        self.assertEqual(r_fb.status_code, 200)
        self.assertTrue(r_fb.get_json().get("local_only"))
        acct_id = f"acct_{mae_cred['record']['id']}"
        self.assertIn("cid-live-ok", iptv_profile.get_hidden_cids(acct_id))
        self.assertEqual(iptv_profile.get_hidden_cids("default"), set())

        # Clear resume from Mãe -> clears for dev2 too, then full clear leaves Pai intact.
        mae_dev1.post("/api/iptv/resume", base_url=pub, json={"action": "delete", "keys": ["vod:rooster fighter s01e01"]})
        res_after_del = mae_dev2.get("/api/iptv/resume", base_url=pub).get_json()
        self.assertNotIn("vod:rooster fighter s01e01", res_after_del["resumes"])
        pai_client.post("/api/iptv/resume", base_url=pub, headers={"X-Device-Id": "cel-pai"}, json={"keys": ["vod:pai ep"], "pos": 100, "duration": 600, "title": "Pai"})
        r_clr = mae_dev1.delete("/api/iptv/resume?clear=1", base_url=pub)
        self.assertEqual(r_clr.status_code, 200)
        self.assertEqual(mae_dev2.get("/api/iptv/resume", base_url=pub).get_json()["resumes"], {})
        self.assertIn("vod:pai ep", pai_client.get("/api/iptv/resume", base_url=pub).get_json()["resumes"])

    def test_favorites_summary_collapses_series_to_latest_episode(self):
        ep1_url = "http://cdn.test/series/rf1.mp4"
        ep2_url = "http://cdn.test/series/rf2.mp4"
        iptv_profile.record_iptv_watch(
            ep1_url, 3600.0, name="Rooster Fighter S01E01", group="Séries", device_id="web-s"
        )
        iptv_profile.record_iptv_watch(
            ep2_url, 120.0, name="Rooster Fighter S01E02", group="Séries", device_id="web-s"
        )
        # Newer resume on S01E04 even before Ep 4 watch_sec exceeds Ep 1
        iptv_profile.save_resume(
            ["vod:rooster fighter s01e04"],
            pos=420,
            duration=1450,
            title="Rooster Fighter S01E04",
            device_id="web-s",
        )
        favs = iptv_profile.get_favorites_summary(device_id="web-s")
        self.assertEqual(len(favs), 1)
        self.assertEqual(favs[0].get("resume_title"), "Rooster Fighter S01E04")
        self.assertGreaterEqual(favs[0]["watch_sec"], 3720)

    def test_continue_watching_deduplicates_and_survives_episode_completion(self):
        dev = "web-cw"
        # Live TV and radio never enter Continue Watching even with long watch times
        iptv_profile.record_iptv_watch(
            "http://cdn.test/live/hbo2.ts", 7200.0, name="HBO 2 FHD", group="CANAIS HBO", device_id=dev
        )
        iptv_profile.record_iptv_watch(
            "http://cdn.test/live/radio.ts", 600.0, name="Jovem Pan FM", group="Rádios", device_id=dev
        )
        self.assertEqual(iptv_profile.get_continue_watching(device_id=dev), [])

        # Watching Ep 01, Ep 02, Ep 03 collapses into ONE show entry at Ep 03
        iptv_profile.record_iptv_watch(
            "http://cdn.test/series/dungeon_01.mp4", 1200.0,
            name="Dungeon Meshi S01E01", group="SÉRIES / CRUNCHOROLL", device_id=dev
        )
        iptv_profile.record_iptv_watch(
            "http://cdn.test/series/dungeon_02.mp4", 1200.0,
            name="Dungeon Meshi S01E02", group="SÉRIES / CRUNCHOROLL", device_id=dev
        )
        iptv_profile.save_resume(
            ["ep:ep3", "vod:dungeon meshi s01e03"],
            pos=720,
            duration=1440,
            title="Dungeon Meshi S01E03",
            url="http://cdn.test/series/dungeon_03.mp4",
            group="SÉRIES / CRUNCHOROLL",
            media_type="series",
            device_id=dev,
        )
        cw = iptv_profile.get_continue_watching(device_id=dev)
        self.assertEqual(len(cw), 1)
        self.assertEqual(cw[0]["media_type"], "series")
        self.assertEqual(cw[0]["show_title"], "Dungeon Meshi")
        self.assertEqual(cw[0]["ep_title"], "Dungeon Meshi S01E03")
        self.assertEqual(cw[0]["pct"], 50)
        self.assertFalse(cw[0]["finished"])

        # Finishing Ep 03 clears second-level resume marker, but KEEPS the anime in Continue Watching
        iptv_profile.delete_resume(["ep:ep3", "vod:dungeon meshi s01e03"], device_id=dev)
        iptv_profile.mark_continue_watching(
            title="Dungeon Meshi S01E03",
            url="http://cdn.test/series/dungeon_03.mp4",
            group="SÉRIES / CRUNCHOROLL",
            duration=1440,
            finished=True,
            media_type="series",
            device_id=dev,
        )
        self.assertEqual(iptv_profile.get_resumes(dev), {})
        cw_after = iptv_profile.get_continue_watching(device_id=dev)
        self.assertEqual(len(cw_after), 1)
        self.assertTrue(cw_after[0]["finished"])
        self.assertEqual(cw_after[0]["show_title"], "Dungeon Meshi")
        self.assertEqual(cw_after[0]["ep_num"], 3)

        # Unfinished movie appears, and disappears from active list once finished
        iptv_profile.save_resume(
            ["vod:o menino e a garca (2023)"],
            pos=1800,
            duration=7200,
            title="O Menino e a Garça (2023)",
            url="http://cdn.test/movie/garca.mp4",
            group="Filmes | Animação",
            media_type="movie",
            device_id=dev,
        )
        cw_mov = iptv_profile.get_continue_watching(device_id=dev)
        self.assertEqual({x["media_type"] for x in cw_mov}, {"series", "movie"})
        iptv_profile.mark_continue_watching(
            title="O Menino e a Garça (2023)",
            url="http://cdn.test/movie/garca.mp4",
            group="Filmes | Animação",
            duration=7200,
            finished=True,
            media_type="movie",
            device_id=dev,
        )
        cw_done = iptv_profile.get_continue_watching(device_id=dev)
        self.assertEqual([x["show_title"] for x in cw_done], ["Dungeon Meshi"])

        # Delete dismisses show cleanly
        self.assertTrue(iptv_profile.delete_continue_watching(cw_done[0]["key"], device_id=dev))
        self.assertEqual(iptv_profile.get_continue_watching(device_id=dev), [])

    def test_continue_watching_routes_touch_finish_and_delete(self):
        try:
            from flask import Flask
            from routes.iptv import iptv_bp
        except Exception as exc:
            self.skipTest(f"flask/rotas indisponiveis: {exc}")

        app = Flask(__name__)
        app.register_blueprint(iptv_bp)
        client = app.test_client()
        hdr = {"X-Device-Id": "tv-cw-1"}

        # Start episode ("touch") immediately registers the show even before saving seek position
        r1 = client.post(
            "/api/iptv/resume",
            headers=hdr,
            json={
                "action": "touch",
                "title": "Frieren S01E05",
                "url": "http://cdn.test/series/frieren_5.mp4",
                "group": "ANIMES",
                "media_type": "series",
                "duration": 1440,
            },
        )
        self.assertEqual(r1.status_code, 200)
        rc1 = client.get("/api/iptv/continue", headers=hdr).get_json()
        self.assertEqual(len(rc1["items"]), 1)
        self.assertEqual(rc1["items"][0]["showTitle"], "Frieren")
        self.assertFalse(rc1["items"][0]["finished"])

        # Natural finish keeps Frieren in /api/iptv/continue with finished=True
        r2 = client.post(
            "/api/iptv/resume",
            headers=hdr,
            json={
                "action": "finish",
                "keys": ["vod:frieren s01e05"],
                "title": "Frieren S01E05",
                "url": "http://cdn.test/series/frieren_5.mp4",
                "group": "ANIMES",
                "media_type": "series",
                "duration": 1440,
            },
        )
        self.assertEqual(r2.status_code, 200)
        rc2 = client.get("/api/iptv/continue", headers=hdr).get_json()
        self.assertEqual(len(rc2["items"]), 1)
        self.assertTrue(rc2["items"][0]["finished"])

        # Device isolation on /api/iptv/continue
        rc_other = client.get("/api/iptv/continue", headers={"X-Device-Id": "web-other"}).get_json()
        self.assertEqual(rc_other["items"], [])

        # DELETE removes it
        r_del = client.delete(f"/api/iptv/continue?key={rc2['items'][0]['key']}", headers=hdr)
        self.assertEqual(r_del.status_code, 200)
        self.assertTrue(r_del.get_json()["removed"])
        self.assertEqual(client.get("/api/iptv/continue", headers=hdr).get_json()["items"], [])

    def test_continue_watching_merges_mirrors_and_preserves_pos(self):
        dev = "web-mirror-cw"
        url_feliz = "http://feliznatalxp.live:80/series/u/p/3395263.mp4"
        url_doren = "http://dorencdn.online:80/series/u/p/5450185.mp4"

        # Earlier watch on feliznatalxp stopped at 253s
        iptv_profile.save_resume(
            [f"id:{iptv_profile.channel_id_for_url(url_feliz)}", "vod:my hero academia vigilantes s01e07", "ep:my hero academia vigilantes|s1e7"],
            pos=253,
            duration=1420,
            title="My Hero Academia Vigilantes S01E07",
            url=url_feliz,
            group="SÉRIES / CRUNCHOROLL",
            media_type="series",
            device_id=dev,
        )
        # Later watch on dorencdn (different punctuation + episode subtitle) advanced to 573s
        iptv_profile.save_resume(
            [f"id:{iptv_profile.channel_id_for_url(url_doren)}", "vod:my hero academia vigilantes s01e07 verdade", "ep:my hero academia vigilantes|s1e7"],
            pos=573,
            duration=1440,
            title="- My Hero Academia: Vigilantes S01E07 - Verdade",
            url=url_doren,
            group="Séries | AnimesPLUS",
            media_type="series",
            device_id=dev,
        )
        # Switching back to feliznatalxp sends record_iptv_watch heartbeats (without pos) -> must NOT wipe 573s or split show!
        iptv_profile.record_iptv_watch(
            url_feliz,
            20.0,
            name="My Hero Academia Vigilantes S01E07",
            group="SÉRIES / CRUNCHOROLL",
            device_id=dev,
        )
        cw = iptv_profile.get_continue_watching(device_id=dev)
        self.assertEqual(len(cw), 1)
        self.assertEqual(cw[0]["key"], "series:my hero academia vigilantes")
        self.assertEqual(cw[0]["pos"], 573)
        self.assertEqual(cw[0]["ep_num"], 7)

        # Completing S01E07 clears per-mirror resumes for S01E07 across all providers
        iptv_profile.mark_continue_watching(
            title="My Hero Academia Vigilantes S01E07",
            url=url_feliz,
            group="SÉRIES / CRUNCHOROLL",
            duration=1420,
            finished=True,
            media_type="series",
            device_id=dev,
        )
        self.assertEqual(iptv_profile.get_resumes(dev), {})


if __name__ == "__main__":
    unittest.main()
