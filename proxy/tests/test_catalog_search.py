"""Tests for fast, relevance-ranked IPTV catalog search and /tv web preview framing."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

PROXY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROXY_DIR not in sys.path:
    sys.path.insert(0, PROXY_DIR)

from core import catalog_db  # noqa: E402
from server import app  # noqa: E402


class CatalogSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "catalog.db"
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="SÉRIES / GLOBOPLAY",1995 No Tempo dos Bad Boys S01E01 1080p',
            "http://ex.test/movie/ep1.mp4",
            '#EXTINF:-1 group-title="SÉRIES / GLOBOPLAY",1995: No Tempo dos Bad Boys S01E01 1080p',
            "http://ex.test/movie/ep1b.mp4",
            '#EXTINF:-1 group-title="SÉRIES / GLOBOPLAY",1995 No Tempo dos Bad Boys S01E02 1080p',
            "http://ex.test/movie/ep2.mp4",
            '#EXTINF:-1 group-title="SÉRIES / GLOBOPLAY",1995 No Tempo dos Bad Boys S01E03 1080p',
            "http://ex.test/movie/ep3.mp4",
            '#EXTINF:-1 group-title="SÉRIES / GLOBOPLAY",1995 No Tempo dos Bad Boys S01E04 1080p',
            "http://ex.test/movie/ep4.mp4",
            '#EXTINF:-1 group-title="CANAIS ABERTOS",Globo SP 1080p',
            "http://ex.test/live/globo_sp.ts",
            '#EXTINF:-1 group-title="CANAIS ABERTOS",Globo',
            "http://ex.test/live/globo.ts",
            '#EXTINF:-1 group-title="NOTÍCIAS",TV Globo News HD',
            "http://ex.test/live/gnews.ts",
            '#EXTINF:-1 group-title="FILMES / AÇÃO",Homem-Aranha: Sem Volta para Casa 4K',
            "http://ex.test/movie/ha.mkv",
            '#EXTINF:-1 group-title="SÉRIES / AÇÃO",Cidade do Futuro 4K',
            "http://ex.test/cidade.mp4",
            '#EXTINF:-1 group-title="CANAIS ABERTOS",Globo Quebrada SD',
            "http://ex.test/live/gbad.ts",
        ])
        catalog_db.import_text(
            m3u,
            label="Teste",
            source_key="remote:test",
            source_url="http://ex.test/list.m3u",
            path=self.db_path,
        )
        with catalog_db._connect(self.db_path) as conn:
            bad_row = conn.execute(
                "SELECT id FROM channels WHERE name LIKE 'Globo Quebrada%'"
            ).fetchone()
            self.assertIsNotNone(bad_row)
            conn.execute(
                "INSERT INTO channel_health(channel_id, status, checked_at) VALUES (?, 'bad', 1000)",
                (str(bad_row["id"]),),
            )
            conn.commit()
        catalog_db.invalidate_query_cache()

    def tearDown(self):
        self.tmp.cleanup()

    def test_live_and_exact_name_beat_category_episodes_and_collapse_clones(self):
        res = catalog_db.list_channels(
            query="globo",
            hide_bad=True,
            limit=30,
            fast_order=True,
            skip_total=True,
            path=self.db_path,
        )
        names = [c["name"] for c in res["channels"]]
        # Bad channel must be filtered out
        self.assertNotIn("Globo Quebrada", names)
        # Actual Globo channels come before Globoplay category episodes
        self.assertEqual(names[0], "Globo")
        self.assertIn("Globo SP 1080p", " ".join(names[:3]))
        self.assertIn("TV Globo News HD", " ".join(names[:3]))
        # Punctuation clone for S01E01 collapsed to 1 entry
        ep1_matches = [n for n in names if "Bad Boys S01E01" in n]
        self.assertEqual(len(ep1_matches), 1)
        # Still returns later episodes too
        self.assertIn("1995 No Tempo dos Bad Boys S01E04 1080p", names)

    def test_multiword_and_accent_insensitive_search(self):
        r1 = catalog_db.list_channels(query="globo sp", limit=10, path=self.db_path)
        self.assertTrue(any(c["name"].startswith("Globo SP") for c in r1["channels"]))

        r2 = catalog_db.list_channels(query="homem aranha", limit=10, path=self.db_path)
        self.assertEqual([c["name"] for c in r2["channels"]], ["Homem-Aranha: Sem Volta para Casa 4K"])

        # Accent-free category/genre query "acao" finds both film and series Ação items cleanly
        r3 = catalog_db.list_channels(query="acao", limit=10, path=self.db_path)
        self.assertEqual(
            {c["name"] for c in r3["channels"]},
            {"Homem-Aranha: Sem Volta para Casa 4K", "Cidade do Futuro 4K"},
        )
        r3_series = catalog_db.list_channels(query="acao", media_type="series", limit=10, path=self.db_path)
        self.assertEqual([c["name"] for c in r3_series["channels"]], ["Cidade do Futuro 4K"])

    def test_tv_preview_uses_uniform_scaling_and_search_wheel(self):
        with tempfile.TemporaryDirectory() as auth_tmp:
            prev = os.environ.get("CACHE_DIR")
            os.environ["CACHE_DIR"] = auth_tmp
            try:
                client = app.test_client()
                resp = client.get("/tv", base_url="http://127.0.0.1:7833")
                self.assertEqual(resp.status_code, 200)
                html = resp.get_data(as_text=True)
                self.assertIn("Math.min(vw / FRAME_W, vh / FRAME_H)", html)
                self.assertNotIn("scale(' + sx + ',' + sy + ')", html)
                self.assertIn("UI.scrollSearchBy", html)
                self.assertIn("UI.categoryGridContentHeight", html)
                self.assertIn("gridSec.clientHeight", html)
                self.assertIn(".mc-card-info-btn", html)
                self.assertIn("doc.elementFromPoint", html)
            finally:
                if prev is None:
                    os.environ.pop("CACHE_DIR", None)
                else:
                    os.environ["CACHE_DIR"] = prev

    def test_cross_category_fallbacks_attach_different_host_mirrors(self):
        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="SÉRIES | DISNEY PLUS",Rooster Fighter S01E01',
                "http://mirror2.example.org/series/rf1.mp4",
            ]),
            label="Espelho",
            source_key="remote:mirror",
            source_url="http://mirror2.example.org/list.m3u",
            priority=2,
            path=self.db_path,
        )
        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="SÉRIES / DISNEY +",Rooster Fighter S01E01',
                "http://dead1.example.org/series/rf1.mp4",
            ]),
            label="Principal",
            source_key="remote:dead",
            source_url="http://dead1.example.org/list.m3u",
            priority=0,
            path=self.db_path,
        )
        res = catalog_db.list_channels(query="Rooster Fighter", limit=10, path=self.db_path)
        self.assertTrue(res["channels"])
        fbs = res["channels"][0].get("fallbacks") or []
        fb_urls = [f.get("url") for f in fbs]
        self.assertIn("http://mirror2.example.org/series/rf1.mp4", fb_urls)

    def test_dead_host_suppression_hides_404_host_keeps_working_and_ignores_429(self):
        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="CANAL VIVO",Pluto Canal 1',
                "http://alive.example.org/live/1.m3u8",
                '#EXTINF:-1 group-title="CANAL MORTO",Canal Morto 1',
                "http://deadhost.example.org/live/1.ts",
                '#EXTINF:-1 group-title="CANAL MORTO",Canal Morto 2',
                "http://deadhost.example.org/live/2.ts",
                '#EXTINF:-1 group-title="CANAL MORTO",Canal Morto 3',
                "http://deadhost.example.org/live/3.ts",
            ]),
            label="Hosts",
            source_key="remote:hosts",
            source_url="http://alive.example.org/list.m3u",
            path=self.db_path,
        )
        # 429 rate-limiting on a working host must never quarantine the host.
        for i in range(5):
            catalog_db.note_host_probe(
                f"http://alive.example.org/vod/{i}.mp4",
                ok=False,
                status_code=429,
                path=self.db_path,
            )
        self.assertNotIn("alive.example.org", catalog_db.get_dead_hosts(self.db_path))

        # 3 distinct channel 404 failures quarantine deadhost.example.org.
        for i in range(1, 4):
            catalog_db.note_host_probe(
                f"http://deadhost.example.org/live/{i}.ts",
                ok=False,
                status_code=404,
                path=self.db_path,
            )
        self.assertIn("deadhost.example.org", catalog_db.get_dead_hosts(self.db_path))

        vis = catalog_db.list_channels(query="Canal", hide_bad=True, limit=30, path=self.db_path)
        vis_hosts = {c["url"] for c in vis["channels"]}
        self.assertIn("http://alive.example.org/live/1.m3u8", vis_hosts)
        self.assertNotIn("http://deadhost.example.org/live/1.ts", vis_hosts)

        # Resetting health restores quarantined hosts cleanly.
        catalog_db.clear_health(self.db_path)
        self.assertEqual(catalog_db.get_dead_hosts(self.db_path), [])

    def test_partial_host_404_with_alive_samples_is_not_quarantined(self):
        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="FILMES",Filme Morto 1',
                "http://partial.example.org/movie/1.mp4",
                '#EXTINF:-1 group-title="FILMES",Filme Morto 2',
                "http://partial.example.org/movie/2.mp4",
                '#EXTINF:-1 group-title="FILMES",Filme Morto 3',
                "http://partial.example.org/movie/3.mp4",
                '#EXTINF:-1 group-title="FILMES",Filme Vivo 4',
                "http://partial.example.org/movie/4.mp4",
                '#EXTINF:-1 group-title="FILMES",Filme Vivo 5',
                "http://partial.example.org/movie/5.mp4",
            ]),
            label="Partial",
            source_key="remote:partial",
            source_url="http://partial.example.org/list.m3u",
            path=self.db_path,
        )
        orig_probe = catalog_db._probe_single_url
        catalog_db._probe_single_url = lambda url, timeout=4.5: (
            (True, 206) if url.endswith(("4.mp4", "5.mp4")) else (False, 404)
        )
        try:
            for i in range(1, 4):
                catalog_db.note_host_probe(
                    f"http://partial.example.org/movie/{i}.mp4",
                    ok=False,
                    status_code=404,
                    path=self.db_path,
                )
        finally:
            catalog_db._probe_single_url = orig_probe
        self.assertNotIn("partial.example.org", catalog_db.get_dead_hosts(self.db_path))

    def test_find_mirrors_by_names_returns_healthy_mirror_and_skips_dead_host(self):
        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="SERIES A",Meu Anime S01E03',
                "http://dead.example.org/series/ep3.mp4",
                '#EXTINF:-1 group-title="SERIES B",Meu Anime S01E03',
                "http://alive.example.org/series/ep3.mp4",
            ]),
            label="Mirrors",
            source_key="remote:mirrors",
            source_url="http://alive.example.org/list.m3u",
            path=self.db_path,
        )
        catalog_db.mark_host_health("dead.example.org", port=80, status="bad", fail_count=3, path=self.db_path)
        found = catalog_db.find_mirrors_by_names(["Meu Anime S01E03"], path=self.db_path)
        key = catalog_db.norm_text("Meu Anime S01E03")
        self.assertIn(key, found)
        self.assertEqual(found[key]["url"], "http://alive.example.org/series/ep3.mp4")

    def test_auto_scheduler_probes_and_recovers_hosts_when_idle(self):
        import os
        from unittest import mock
        from core import channel_health

        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="SERIES",Meu Anime S01E01',
                "http://recover.example.org/series/ep1.mp4",
                '#EXTINF:-1 group-title="CANAIS",Canal Alive',
                "http://alive.example.org/live/1.m3u8",
            ]),
            label="Recovery",
            source_key="remote:recovery",
            source_url="http://alive.example.org/list.m3u",
            path=self.db_path,
        )
        # Seed a quarantined host whose TTL has expired so it becomes visible
        # again, then confirm the 30-min maintenance tick re-probes it cleanly.
        catalog_db.mark_host_health(
            "recover.example.org", port=80, status="bad", fail_count=3, ttl_sec=60, path=self.db_path
        )
        self.assertIn("recover.example.org", catalog_db.get_dead_hosts(self.db_path))

        reg = channel_health.ChannelHealthRegistry.__new__(channel_health.ChannelHealthRegistry)
        reg._lock = catalog_db.threading.RLock()
        reg._event_cond = catalog_db.threading.Condition(reg._lock)
        reg._records = {}
        reg._scheduler_started = False
        reg._queued_cleanup = None
        reg._dirty = False
        reg._dirty_cids = set()
        reg._last_auto_run = 0.0
        reg.iptv_version = 1
        reg.iptv_event = ""
        reg.cleanup_state = {
            "running": False, "checked": 0, "total": 0, "removed": 0, "unstable": 0, "last_summary": ""
        }

        prev_env = os.environ.get("CATALOG_DB")
        os.environ["CATALOG_DB"] = str(self.db_path)
        catalog_db._HOST_CACHE.clear()
        orig_probe = catalog_db._probe_single_url
        try:
            # Active viewer blocks maintenance tick cleanly.
            with mock.patch.object(channel_health, "viewers_active", return_value=True):
                res_busy = reg.run_auto_maintenance_tick(lambda: ([], []))
                self.assertTrue(res_busy.get("skipped"))

            # When idle and host recovers online, periodic tick clears quarantine
            # and bumps iptv_version because bad host set shrank.
            catalog_db._probe_single_url = lambda url, timeout=4.5: (True, 200)
            with mock.patch.object(channel_health, "viewers_active", return_value=False), \
                 mock.patch.object(reg, "start_background_cleanup", return_value=False):
                # Force stale last_check timestamp in SQLite
                with catalog_db._connect(self.db_path) as conn:
                    conn.execute("UPDATE host_health SET last_check=0")
                    conn.commit()
                res_idle = reg.run_auto_maintenance_tick(lambda: ([], []), min_interval=1800)
                self.assertIsNotNone(res_idle.get("host_scan"))
                self.assertEqual(res_idle["host_scan"]["hosts_bad"], 0)
                self.assertEqual(catalog_db.get_dead_hosts(self.db_path), [])
                self.assertEqual(reg.iptv_version, 2)
        finally:
            catalog_db._probe_single_url = orig_probe
            catalog_db._HOST_CACHE.clear()
            if prev_env is None:
                os.environ.pop("CATALOG_DB", None)
            else:
                os.environ["CATALOG_DB"] = prev_env

    def test_favorites_category_swaps_dead_host_mirrors_and_hides_unplayable(self):
        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="SERIES A",Rooster Fighter S01E01',
                "http://dead.example.org/series/ep1.mp4",
                '#EXTINF:-1 group-title="SERIES B",Rooster Fighter S01E01',
                "http://alive.example.org/series/ep1.mp4",
                '#EXTINF:-1 group-title="HBO",HBO 2',
                "http://dead.example.org/live/hbo2.ts",
            ]),
            label="Favs",
            source_key="remote:favs",
            source_url="http://alive.example.org/list.m3u",
            path=self.db_path,
        )
        dead_rooster = catalog_db.channel_id_for_url("http://dead.example.org/series/ep1.mp4")
        dead_hbo = catalog_db.channel_id_for_url("http://dead.example.org/live/hbo2.ts")
        catalog_db.mark_host_health("dead.example.org", port=80, status="bad", fail_count=3, path=self.db_path)

        res = catalog_db.list_channels(
            category="Favoritos",
            favorite_cids=[dead_rooster, dead_hbo],
            hide_bad=True,
            limit=20,
            path=self.db_path,
        )
        urls = [c["url"] for c in res["channels"]]
        self.assertEqual(urls, ["http://alive.example.org/series/ep1.mp4"])

    def test_categories_keep_zero_count_categories_after_active_ones(self):
        import os
        from unittest import mock

        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="CANAIS ATIVOS",Globo HD',
                "http://alive.example.org/live/globo.ts",
                '#EXTINF:-1 group-title="Canais HBO",HBO HD',
                "http://alive.example.org/live/hbo.ts",
                '#EXTINF:-1 group-title="Séries | HBO Max",The Last of Us S01E01',
                "http://alive.example.org/series/tlou.mp4",
                '#EXTINF:-1 group-title="Z - CANAIS: ADULTOS",Playboy FHD',
                "http://dead.example.org/live/pb.ts",
            ]),
            label="Cats",
            source_key="remote:cats",
            source_url="http://alive.example.org/list.m3u",
            path=self.db_path,
        )
        catalog_db.mark_host_health("dead.example.org", port=80, status="bad", fail_count=3, path=self.db_path)
        prev_cat = os.environ.get("CATALOG_DB")
        prev_cache = os.environ.get("CACHE_DIR")
        os.environ["CATALOG_DB"] = str(self.db_path)
        os.environ["CACHE_DIR"] = str(self.tmp.name)
        catalog_db.invalidate_query_cache()
        try:
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False):
                r_cat = client.get("/api/iptv/categories", base_url="http://192.168.100.73:7833")
                self.assertEqual(r_cat.status_code, 200)
                cats = (r_cat.get_json() or {}).get("categories") or []
                names = [c["name"] for c in cats]
                self.assertIn("CANAIS ATIVOS", names)
                self.assertIn("Canais HBO", names)
                self.assertIn("Séries | HBO Max", names)
                self.assertIn("Z - CANAIS: ADULTOS", names)
                # Live "Canais ..." groups (including HBO) must rank ahead of VOD series groups
                self.assertLess(names.index("Canais HBO"), names.index("Séries | HBO Max"))
                self.assertLess(names.index("CANAIS ATIVOS"), names.index("Z - CANAIS: ADULTOS"))
                z_entry = next(c for c in cats if c["name"] == "Z - CANAIS: ADULTOS")
                self.assertEqual(z_entry["count"], 0)
                after_zero = [c for c in cats[names.index("Z - CANAIS: ADULTOS"):] if c["count"] > 0]
                self.assertEqual(after_zero, [])

                r_boot = client.get("/api/iptv/channels?limit=1", base_url="http://192.168.100.73:7833")
                self.assertEqual(r_boot.status_code, 200)
                boot_cats = (r_boot.get_json() or {}).get("categories") or []
                self.assertIn("Z - CANAIS: ADULTOS", [c["name"] for c in boot_cats])
        finally:
            catalog_db.invalidate_query_cache()
            if prev_cat is None:
                os.environ.pop("CATALOG_DB", None)
            else:
                os.environ["CATALOG_DB"] = prev_cat
            if prev_cache is None:
                os.environ.pop("CACHE_DIR", None)
            else:
                os.environ["CACHE_DIR"] = prev_cache

    def test_probe_all_hosts_checks_live_and_vod_so_live_keeps_host_alive(self):
        lines = ["#EXTM3U"]
        # Give mixed.example.org 30 broken VODs and 1 working live channel positioned in the middle,
        # and give doren.example.org working Live + working Movie + failing Series (403).
        for idx in range(15):
            lines.append(f'#EXTINF:-1 group-title="Filmes",Filme A{idx}')
            lines.append(f"http://mixed.example.org/movie/a{idx}.mp4")
        lines.append('#EXTINF:-1 group-title="Adultos",Playboy Live')
        lines.append("http://mixed.example.org/live/pb.ts")
        for idx in range(15, 30):
            lines.append(f'#EXTINF:-1 group-title="Filmes",Filme B{idx}')
            lines.append(f"http://mixed.example.org/movie/b{idx}.mp4")
        lines.append('#EXTINF:-1 group-title="Canais Novelas",Novela Viva')
        lines.append("http://doren.example.org/live/nov1.ts")
        lines.append('#EXTINF:-1 group-title="Filmes | Ação",Filme Doren')
        lines.append("http://doren.example.org/movie/ok1.mp4")
        lines.append('#EXTINF:-1 group-title="Séries | AnimesPLUS",Anime Ep 1')
        lines.append("http://doren.example.org/series/an1.mp4")
        lines.append('#EXTINF:-1 group-title="CANAIS",Outro Vivo')
        lines.append("http://other.example.org/live/ok.ts")

        catalog_db.import_text(
            "\n".join(lines),
            label="Mixed",
            source_key="remote:mixed",
            source_url="http://mixed.example.org/list.m3u",
            path=self.db_path,
        )
        orig_probe = catalog_db._probe_single_url
        in_flight = {}
        max_concurrent = {}
        probed_urls = []
        import threading
        probe_lock = threading.Lock()
        try:
            def _fake_probe(url, timeout=4.5):
                from urllib.parse import urlsplit
                host = urlsplit(url).netloc
                with probe_lock:
                    cur = in_flight.get(host, 0) + 1
                    in_flight[host] = cur
                    if cur > max_concurrent.get(host, 0):
                        max_concurrent[host] = cur
                    probed_urls.append(url)
                try:
                    if "/live/" in url:
                        return True, 200
                    if "doren.example.org/movie/" in url:
                        return True, 206
                    if "doren.example.org/series/" in url:
                        return False, 403
                    return False, 404
                finally:
                    with probe_lock:
                        in_flight[host] = max(0, in_flight.get(host, 1) - 1)

            catalog_db._probe_single_url = _fake_probe
            res = catalog_db.probe_all_hosts(path=self.db_path)
            self.assertEqual(res["hosts_bad"], 0)
            self.assertEqual(catalog_db.get_dead_hosts(self.db_path), [])
            # Each host is probed sequentially (max 1 concurrent probe): live keeps host_health OK,
            # while broken VOD scopes are quarantined in vod_host_health independently (movie vs series).
            self.assertEqual(max_concurrent.get("mixed.example.org"), 1)
            self.assertEqual(max_concurrent.get("doren.example.org"), 1)
            mixed_calls = [u for u in probed_urls if "mixed.example.org" in u]
            self.assertEqual(mixed_calls[0], "http://mixed.example.org/live/pb.ts")
            self.assertIn("mixed.example.org", catalog_db.get_dead_vod_hosts(self.db_path))
            self.assertEqual(catalog_db.list_channels(category="Adultos", path=self.db_path, hide_bad=True)["total"], 1)
            self.assertEqual(catalog_db.list_channels(category="Filmes", path=self.db_path, hide_bad=True)["total"], 0)

            # doren.example.org has live=OK, movie=OK, series=403 -> keep live & movies, hide broken series!
            self.assertNotIn("doren.example.org", catalog_db.get_dead_vod_hosts(self.db_path, scope="movie"))
            self.assertIn("doren.example.org", catalog_db.get_dead_vod_hosts(self.db_path, scope="series"))
            self.assertEqual(catalog_db.list_channels(category="Canais Novelas", path=self.db_path, hide_bad=True)["total"], 1)
            self.assertEqual(catalog_db.list_channels(category="Filmes | Ação", path=self.db_path, hide_bad=True)["total"], 1)
            self.assertEqual(catalog_db.list_channels(category="Séries | AnimesPLUS", path=self.db_path, hide_bad=True)["total"], 0)
            self.assertEqual(catalog_db.list_series(category="Séries | AnimesPLUS", path=self.db_path, hide_bad=True)["total"], 0)
            facets_cats = catalog_db.facets(hide_bad=True, path=self.db_path).get("categories") or {}
            self.assertEqual(facets_cats.get("Séries | AnimesPLUS", 0), 0)
            self.assertEqual(facets_cats.get("Filmes | Ação", 0), 1)

            # Once VOD recovers, reprobe_dead_hosts restores both movie & series visibility promptly.
            with catalog_db._connect(self.db_path) as conn:
                conn.execute("UPDATE vod_host_health SET last_check = 1")
                conn.commit()
            catalog_db._probe_single_url = lambda url, timeout=4.5: (True, 200)
            rec_res = catalog_db.reprobe_dead_hosts(min_recheck_sec=60, path=self.db_path)
            self.assertGreaterEqual(rec_res["recovered"], 2)
            self.assertEqual(catalog_db.get_dead_vod_hosts(self.db_path), [])
            self.assertGreater(catalog_db.list_channels(category="Filmes", path=self.db_path, hide_bad=True)["total"], 0)
            self.assertGreater(catalog_db.list_channels(category="Séries | AnimesPLUS", path=self.db_path, hide_bad=True)["total"], 0)
        finally:
            catalog_db._probe_single_url = orig_probe

        # Even if a series host enters dead_hosts, hide_bad=False keeps all shows visible
        # and does not poison series_cache_v1 with empty results.
        ser_db = self.db_path.parent / "series_quarantine.db"
        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="SÉRIES | ANIME",The Hidden Dungeon Only I Can Enter S01E01',
                "http://serbad.example.org/series/u/p/101.mp4",
                '#EXTINF:-1 group-title="SÉRIES | ANIME",The Hidden Dungeon Only I Can Enter S01E02',
                "http://serbad.example.org/series/u/p/102.mp4",
                '#EXTINF:-1 group-title="CANAIS",Live OK',
                "http://serok.example.org/live/u/p/1.ts",
            ]),
            label="Ser",
            source_key="remote:ser",
            source_url="http://serbad.example.org/list.m3u",
            path=ser_db,
        )
        catalog_db.note_host_probe("http://serbad.example.org/series/u/p/101.mp4", ok=False, path=ser_db)
        catalog_db.note_host_probe("http://serbad.example.org/series/u/p/102.mp4", ok=False, path=ser_db)
        with catalog_db._connect(ser_db) as conn:
            conn.execute(
                "INSERT INTO host_health(host, port, status, fail_count, last_ok, last_check, next_check) "
                "VALUES('serbad.example.org', 80, 'bad', 3, 0, ?, ?) "
                "ON CONFLICT(host, port) DO UPDATE SET status='bad', next_check=excluded.next_check",
                (1, 9999999999),
            )
            conn.commit()
        catalog_db._HOST_CACHE.clear()
        catalog_db._SERIES_CACHE.clear()

        hidden_res = catalog_db.list_series("SÉRIES | ANIME", path=ser_db, hide_bad=True)
        self.assertEqual(hidden_res["shows"], [])
        shown_res = catalog_db.list_series("SÉRIES | ANIME", path=ser_db, hide_bad=False)
        self.assertEqual(len(shown_res["shows"]), 1)
        self.assertEqual(shown_res["shows"][0]["title"], "The Hidden Dungeon Only I Can Enter")
        self.assertEqual(shown_res["shows"][0]["count"], 2)

    def test_categories_inherit_watch_usage_suppress_redundant_dead_and_demote_collections(self):
        import os
        from unittest import mock
        from core import iptv_profile

        catalog_db.import_text(
            "\n".join([
                "#EXTM3U",
                '#EXTINF:-1 group-title="HBO",HBO Antiga',
                "http://dead.example.org/live/hbo_old.ts",
                '#EXTINF:-1 group-title="Canais  HBO",HBO 2 FHD',
                "http://alive.example.org/live/hbo2.ts",
                '#EXTINF:-1 group-title="Coletâneas  Matrix",Matrix 1',
                "http://alive.example.org/movie/m1.mp4",
                '#EXTINF:-1 group-title="Canais | Mexico",Canal MX',
                "http://alive.example.org/live/mx.ts",
                '#EXTINF:-1 group-title="Canais  Abertos",Globo Live',
                "http://alive.example.org/live/gl.ts",
            ]),
            label="Rank",
            source_key="remote:rank",
            source_url="http://alive.example.org/list.m3u",
            path=self.db_path,
        )
        catalog_db.mark_host_health("dead.example.org", port=80, status="bad", fail_count=3, path=self.db_path)
        prev_cat = os.environ.get("CATALOG_DB")
        prev_cache = os.environ.get("CACHE_DIR")
        os.environ["CATALOG_DB"] = str(self.db_path)
        os.environ["CACHE_DIR"] = str(self.tmp.name)
        catalog_db.invalidate_query_cache()
        try:
            # User history was recorded on the old "HBO" category name
            iptv_profile.record_iptv_watch(
                "http://dead.example.org/live/hbo_old.ts",
                delta_sec=3600.0,
                name="HBO Antiga",
                group="HBO",
                device_id="rank-dev",
            )
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False):
                r = client.get("/api/iptv/categories", headers={"X-Device-Id": "rank-dev"}, base_url="http://192.168.100.73:7833")
                self.assertEqual(r.status_code, 200)
                cats = (r.get_json() or {}).get("categories") or []
                names = [c["name"] for c in cats]
                # Old empty "HBO (0)" is suppressed because active "Canais HBO" covers topic "hbo"
                self.assertNotIn("HBO", names)
                self.assertIn("Canais HBO", names)
                # "Canais HBO" inherits the "hbo" watch history and ranks ahead of unwatched live/collections
                self.assertLess(names.index("Canais HBO"), names.index("Canais Abertos"))
                # Live BR channels rank ahead of foreign channels and VOD collections
                self.assertLess(names.index("Canais Abertos"), names.index("Canais | Mexico"))
                self.assertLess(names.index("Canais | Mexico"), names.index("Coletâneas Matrix"))
        finally:
            catalog_db.invalidate_query_cache()
            if prev_cat is None:
                os.environ.pop("CATALOG_DB", None)
            else:
                os.environ["CATALOG_DB"] = prev_cat
            if prev_cache is None:
                os.environ.pop("CACHE_DIR", None)
            else:
                os.environ["CACHE_DIR"] = prev_cache

    def test_structured_metadata_filters_subgenres_and_legacy_backfill(self):
        import os
        import sqlite3
        from unittest import mock

        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="FILMES / AÇÃO ❌",Tropa de Elite (2007)',
            "http://meta.test/movie/tropa.mp4",
            '#EXTINF:-1 group-title="FILMES | Legendados",Oppenheimer [L] (2023)',
            "http://meta.test/movie/opp.mp4",
            '#EXTINF:-1 group-title="Filmes | ADULTOS ❌❤️",Adult Movie XXX',
            "http://meta.test/movie/xxx.mp4",
            '#EXTINF:-1 group-title="FILMES / 4K ⭐",Duna 2 (2024)',
            "http://meta.test/movie/duna.mp4",
            '#EXTINF:-1 group-title="SÉRIES / NETFLIX ⚡",Stranger Things S04E01 [D]',
            "http://meta.test/series/st1.mp4",
            '#EXTINF:-1 group-title="NOVELAS ❤️",Avenida Brasil S01E01',
            "http://meta.test/series/avb1.mp4",
            '#EXTINF:-1 group-title="CANAIS: ESPORTES ⚽" tvg-id="sportv.br",SporTV FHD H.265',
            "http://meta.test/live/sportv_hevc.ts",
            '#EXTINF:-1 group-title="CANAIS: ESPORTES ⚽" tvg-id="sportv.br",SporTV FHD',
            "http://meta.test/live/sportv_h264.ts",
        ])
        meta_db = Path(self.tmp.name) / "meta.db"
        catalog_db.import_text(
            m3u,
            label="Meta",
            source_key="remote:meta",
            source_url="http://meta.test/list.m3u",
            path=meta_db,
        )

        f = catalog_db.facets(path=meta_db)
        cats = f["categories"]
        # Subgenres and Adultos are preserved instead of collapsing into "Filmes"/"Series"
        self.assertIn("FILMES / AÇÃO", cats)
        self.assertIn("Filmes | ADULTOS", cats)
        self.assertIn("FILMES | Legendados", cats)
        self.assertIn("Novelas", cats)
        self.assertNotIn("Filmes", cats)
        # 4K tag from raw_group ("FILMES / 4K") is recognized
        self.assertEqual(f["qualities"].get("4K"), 1)

        # Filter by media_type
        movies = catalog_db.list_channels(media_type="movie", limit=20, path=meta_db)["channels"]
        self.assertEqual(len(movies), 4)
        self.assertTrue(all(c["mediaType"] == "movie" for c in movies))
        series = catalog_db.list_channels(media_type="series", limit=20, path=meta_db)["channels"]
        self.assertEqual(len(series), 2)

        # Filter by audio ("leg" vs "dub" excludes [L])
        leg_rows = catalog_db.list_channels(audio="leg", media_type="movie", limit=20, path=meta_db)["channels"]
        self.assertEqual([c["name"] for c in leg_rows], ["Oppenheimer [L] (2023)"])
        dub_movies = catalog_db.list_channels(audio="dub", media_type="movie", limit=20, path=meta_db)["channels"]
        self.assertNotIn("Oppenheimer [L] (2023)", [c["name"] for c in dub_movies])

        # Filter by codec ("no_hevc" hides H.265 stream)
        no_hevc = catalog_db.list_channels(codec="no_hevc", media_type="live", limit=20, path=meta_db)["channels"]
        self.assertEqual([c["name"] for c in no_hevc], ["SporTV FHD"])

        # Filter by year, genre, and has_epg
        y2023 = catalog_db.list_channels(year="2023+", limit=20, path=meta_db)["channels"]
        self.assertEqual({c["name"] for c in y2023}, {"Oppenheimer [L] (2023)", "Duna 2 (2024)"})
        epg_only = catalog_db.list_channels(has_epg=True, limit=20, path=meta_db)["channels"]
        self.assertTrue(all(c["tvgId"] == "sportv.br" for c in epg_only))

        # HTTP routes /api/iptv/filters & /api/iptv/categories?type=movie
        prev_cat = os.environ.get("CATALOG_DB")
        prev_cache = os.environ.get("CACHE_DIR")
        os.environ["CATALOG_DB"] = str(meta_db)
        os.environ["CACHE_DIR"] = str(self.tmp.name)
        catalog_db.invalidate_query_cache()
        try:
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False):
                rf = client.get("/api/iptv/filters", base_url="http://192.168.100.73:7833")
                self.assertEqual(rf.status_code, 200)
                fd = rf.get_json()
                self.assertEqual(fd["media_types"]["movie"], 4)
                self.assertEqual(fd["codecs"]["hevc"], 1)

                rc = client.get("/api/iptv/categories?type=movie", base_url="http://192.168.100.73:7833")
                cnames = [c["name"] for c in rc.get_json()["categories"]]
                self.assertIn("FILMES / AÇÃO", cnames)
                self.assertNotIn("SÉRIES / NETFLIX", cnames)

                # Filtered category endpoints only return matching non-empty categories
                rc_4k = client.get("/api/iptv/categories?qual=4k", base_url="http://192.168.100.73:7833")
                self.assertEqual(rc_4k.status_code, 200)
                c4k = rc_4k.get_json()["categories"]
                self.assertEqual([c["name"] for c in c4k], ["FILMES / 4K"])
                self.assertEqual(c4k[0]["count"], 1)

                rc_leg = client.get("/api/iptv/categories?audio=leg", base_url="http://192.168.100.73:7833")
                self.assertEqual(rc_leg.status_code, 200)
                cleg = rc_leg.get_json()["categories"]
                self.assertEqual([c["name"] for c in cleg], ["FILMES | Legendados"])
                self.assertEqual(cleg[0]["count"], 1)

                rc_no_hevc = client.get("/api/iptv/categories?no_hevc=1", base_url="http://192.168.100.73:7833")
                self.assertEqual(rc_no_hevc.status_code, 200)
                cnh = {c["name"]: c["count"] for c in rc_no_hevc.get_json()["categories"]}
                self.assertEqual(cnh.get("ESPORTES"), 1)
                self.assertEqual(cnh.get("FILMES / AÇÃO"), 1)

                rc_dub = client.get("/api/iptv/categories?audio=dub", base_url="http://192.168.100.73:7833")
                self.assertEqual(rc_dub.status_code, 200)
                cdub = {c["name"]: c["count"] for c in rc_dub.get_json()["categories"]}
                self.assertNotIn("FILMES | Legendados", cdub)
                self.assertEqual(cdub.get("SÉRIES / NETFLIX"), 1)
                self.assertEqual(cdub.get("ESPORTES"), 2)
        finally:
            catalog_db.invalidate_query_cache()
            if prev_cat is None:
                os.environ.pop("CATALOG_DB", None)
            else:
                os.environ["CATALOG_DB"] = prev_cat
            if prev_cache is None:
                os.environ.pop("CACHE_DIR", None)
            else:
                os.environ["CACHE_DIR"] = prev_cache

        # Simulate legacy DB (before metadata_version v2) -> ensure_schema backfills seamlessly
        with sqlite3.connect(str(meta_db)) as raw_conn:
            raw_conn.execute("UPDATE channels SET group_name='Filmes', media_type='live', audio='', codec='', year=0, genre=''")
            raw_conn.execute("DELETE FROM meta WHERE key='metadata_version'")
            raw_conn.commit()
        catalog_db._SCHEMA_READY.discard(str(meta_db))
        catalog_db.invalidate_query_cache()
        re_movies = catalog_db.list_channels(media_type="movie", limit=20, path=meta_db)["channels"]
        self.assertEqual(len(re_movies), 4)
        self.assertIn("FILMES / AÇÃO", {c["group"] for c in re_movies})

    def test_category_listing_deduplicates_cdn_clones_and_keeps_fallbacks(self):
        dedupe_db = Path(self.tmp.name) / "dedupe.db"
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="DISCOVERY",DISCOVERY CHANNEL FHD',
            "http://cdn1.example.org/live/disc_fhd.ts",
            '#EXTINF:-1 group-title="DISCOVERY",DISCOVERY CHANNEL FHD',
            "http://cdn2.example.org/live/disc_fhd.ts",
            '#EXTINF:-1 group-title="DISCOVERY",DISCOVERY CHANNEL FHD',
            "http://cdn3.example.org/live/disc_fhd.ts",
            '#EXTINF:-1 group-title="DISCOVERY",DISCOVERY CHANNEL HD',
            "http://cdn1.example.org/live/disc_hd.ts",
            '#EXTINF:-1 group-title="DISCOVERY",DISCOVERY KIDS',
            "http://cdn2.example.org/live/kids.ts",
        ])
        catalog_db.import_text(m3u, label="Dedupe", source_key="test:dedupe", path=dedupe_db)
        cid_cdn1 = catalog_db.channel_id_for_url("http://cdn1.example.org/live/disc_fhd.ts")
        cid_cdn2 = catalog_db.channel_id_for_url("http://cdn2.example.org/live/disc_fhd.ts")
        with catalog_db._connect(dedupe_db) as conn:
            conn.execute(
                "INSERT INTO channel_health(channel_id, status, checked_at) VALUES (?, 'unstable', 1000)",
                (cid_cdn1,),
            )
            conn.execute(
                "INSERT INTO channel_health(channel_id, status, checked_at) VALUES (?, 'ok', 1000)",
                (cid_cdn2,),
            )
            conn.commit()
        res = catalog_db.list_channels(category="DISCOVERY", limit=60, path=dedupe_db)
        self.assertEqual(res["total"], 3)
        names = [c["name"] for c in res["channels"]]
        self.assertEqual(len(names), 3)
        fhd = next(c for c in res["channels"] if c["name"] == "DISCOVERY CHANNEL FHD")
        # Healthy cdn2 wins primary slot; remaining CDNs become automatic fallbacks
        self.assertIn("cdn2.example.org", fhd["url"])
        fb_urls = [fb["url"] for fb in fhd["fallbacks"]]
        self.assertTrue(any("cdn1.example.org" in u for u in fb_urls))
        self.assertTrue(any("cdn3.example.org" in u for u in fb_urls))

        raw_res = catalog_db.list_channels(category="DISCOVERY", limit=60, dedupe=False, path=dedupe_db)
        self.assertEqual(raw_res["total"], 5)

        # Even legacy rows with differing group_key hashes inside the same category collapse cleanly
        with catalog_db._connect(dedupe_db) as conn:
            conn.execute(
                "UPDATE channels SET group_key='legacy-other-gk' WHERE id=?",
                (cid_cdn1,),
            )
            conn.commit()
        res_legacy = catalog_db.list_channels(category="DISCOVERY", limit=60, path=dedupe_db)
        self.assertEqual(res_legacy["total"], 3)
        self.assertEqual(len(res_legacy["channels"]), 3)

        # Schema fast-path recognizes idx_channels_priority_name_nocase without running DDL write lock
        from unittest import mock
        catalog_db._SCHEMA_READY.discard(str(dedupe_db))
        with mock.patch("core.catalog_db._backfill_metadata_if_needed") as mock_bf:
            catalog_db.ensure_schema(dedupe_db)
            mock_bf.assert_not_called()
        with catalog_db._connect(dedupe_db) as conn:
            plan = [
                str(r[3])
                for r in conn.execute(
                    "EXPLAIN QUERY PLAN SELECT c.id FROM channels c "
                    "WHERE c.active=1 ORDER BY c.priority ASC, c.name COLLATE NOCASE ASC LIMIT 1"
                ).fetchall()
            ]
        self.assertTrue(any("idx_channels_priority_name_nocase" in p for p in plan), plan)

    def test_find_item_mirrors_strips_hdr_dv_tags_and_avoids_limit_300_starvation(self):
        mirror_db = Path(self.tmp.name) / "mirror_starvation.db"
        lines = ["#EXTM3U"]
        # Over 320 alphabetically earlier "A Noiva <word>" titles (space < '!' in ASCII)
        for i in range(340):
            lines.append(f'#EXTINF:-1 group-title="FILMES / DRAMA",A Noiva Extra {i:03d}')
            lines.append(f"http://cdn1.example.org/movie/extra_{i}.mp4")
        lines.extend([
            '#EXTINF:-1 group-title="FILMES / 4K",A Noiva! 4K [DV][HDR]',
            "http://encontreaquix.example.org/movie/noiva_4k.mp4",
            '#EXTINF:-1 group-title="FILMES / 4K",A Noiva! 4K [DV][HDR]',
            "http://feliznatalxp.example.org/movie/noiva_4k.mp4",
            '#EXTINF:-1 group-title="FILMES | 4K UHD",A Noiva! 4K [HDR]',
            "http://dbonline.example.org/movie/noiva_hdr.mp4",
            '#EXTINF:-1 group-title="Filmes | CinemaPLUS",+ A Noiva! (2026)',
            "http://dorencdn.example.org/movie/noiva_cine.mp4",
            '#EXTINF:-1 group-title="Filmes | UHD 4KPLUS",- A Noiva! (2026)',
            "http://dorencdn.example.org/movie/noiva_uhd.mp4",
        ])
        catalog_db.import_text(
            "\n".join(lines),
            label="Starve",
            source_key="test:starve",
            path=mirror_db,
        )
        mirrors = catalog_db.find_item_mirrors(
            "A Noiva! 4K [DV][HDR]",
            url="http://encontreaquix.example.org/movie/noiva_4k.mp4",
            kind="vod",
            path=mirror_db,
        )
        urls = {m["url"] for m in mirrors}
        self.assertIn("http://encontreaquix.example.org/movie/noiva_4k.mp4", urls)
        self.assertIn("http://feliznatalxp.example.org/movie/noiva_4k.mp4", urls)
        self.assertIn("http://dbonline.example.org/movie/noiva_hdr.mp4", urls)
        self.assertIn("http://dorencdn.example.org/movie/noiva_cine.mp4", urls)
        self.assertIn("http://dorencdn.example.org/movie/noiva_uhd.mp4", urls)

        # Prefix '+'/'-' titles matching exact core beat unrelated word suffixes in search
        sres = catalog_db.list_channels(query="a noiva", media_type="movie", limit=15, path=mirror_db)
        top_names = [c["name"] for c in sres["channels"]]
        self.assertIn("+ A Noiva! (2026)", top_names[:8])
        self.assertIn("A Noiva! 4K [DV][HDR]", top_names[:8])

    def test_tv_preview_guards_history_and_spa_has_no_dead_tray_or_row_bugs(self):
        with tempfile.TemporaryDirectory() as auth_tmp:
            prev = os.environ.get("CACHE_DIR")
            os.environ["CACHE_DIR"] = auth_tmp
            try:
                client = app.test_client()
                resp = client.get("/tv", base_url="http://127.0.0.1:7833")
                self.assertEqual(resp.status_code, 200)
                html = resp.get_data(as_text=True)
                self.assertIn("armHistoryTrap", html)
                self.assertIn("popstate", html)
                self.assertIn("onBrowserMouseBack", html)
                self.assertIn("if (code === 8 && !isEditableTarget(ev.target))", html)
            finally:
                if prev is None:
                    os.environ.pop("CACHE_DIR", None)
                else:
                    os.environ["CACHE_DIR"] = prev

        from routes.remote import APP_DIR
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")
        ui_js = (APP_DIR / "ui.js").read_text(encoding="utf-8")
        self.assertNotIn("updateTrayFocus", app_js)
        self.assertIn("loadMoreSearchIptv", ui_js)
        self.assertIn("hoverSearchCard", ui_js)
        for fn in ("activateAppGridCard", "activateCategoryCard"):
            start = ui_js.index(f"{fn}:")
            block = ui_js[start : start + 550]
            self.assertNotIn("row.kind", block)
            self.assertNotIn("row.items", block)

    def test_sports_genre_normalization_and_v2_to_v3_fast_upgrade(self):
        sports_db = Path(self.tmp.name) / "sports_v3.db"
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="ESPN",ESPN Brasil HD',
            "http://s1.example.net/live/u/p/101.ts",
            '#EXTINF:-1 group-title="SPORTV",SporTV HD',
            "http://s1.example.net/live/u/p/102.ts",
            '#EXTINF:-1 group-title="PREMIERE",Premiere Clubes',
            "http://s1.example.net/live/u/p/103.ts",
            '#EXTINF:-1 group-title="NBA / PPV",NBA League Pass 1',
            "http://s1.example.net/live/u/p/104.ts",
            '#EXTINF:-1 group-title="UFC FIGHT",UFC Fight Pass',
            "http://s1.example.net/live/u/p/105.ts",
            '#EXTINF:-1 group-title="JOGOS DE HOJE",Jogo Ao Vivo 1',
            "http://s1.example.net/live/u/p/106.ts",
            '#EXTINF:-1 group-title="Esportes;Sports",Canal Sport Intl',
            "http://s1.example.net/live/u/p/107.ts",
            '#EXTINF:-1 group-title="Esportes;Outdoor",Outdoor TV',
            "http://s1.example.net/live/u/p/108.ts",
        ])
        catalog_db.import_text(m3u, label="Sports", source_key="test:sports", path=sports_db)
        # Simulate an already-indexed v2 DB whose genres were still fragmented.
        conn = sqlite3.connect(str(sports_db))
        try:
            conn.execute("UPDATE channels SET genre='Espn' WHERE group_name='ESPN'")
            conn.execute("UPDATE channels SET genre='Sportv' WHERE group_name='SPORTV'")
            conn.execute("UPDATE channels SET genre='Premiere' WHERE group_name='PREMIERE'")
            conn.execute("UPDATE channels SET genre='Nba Ppv' WHERE group_name='NBA / PPV'")
            conn.execute("UPDATE channels SET genre='Sports' WHERE name='Canal Sport Intl'")
            conn.execute("UPDATE channels SET genre='Outdoor' WHERE name='Outdoor TV'")
            conn.execute(
                "INSERT INTO meta(key,value) VALUES('metadata_version','v2') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
            )
            conn.execute(
                "INSERT INTO meta(key,value) VALUES('base_facets_v5','{\"stale\":1}') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
            )
            conn.commit()
        finally:
            conn.close()
        catalog_db._SCHEMA_READY.discard(str(sports_db))
        catalog_db.ensure_schema(sports_db)
        conn2 = sqlite3.connect(str(sports_db))
        try:
            ver = conn2.execute("SELECT value FROM meta WHERE key='metadata_version'").fetchone()
            self.assertEqual(ver[0], "v3")
            stale = conn2.execute("SELECT value FROM meta WHERE key='base_facets_v5'").fetchone()
            self.assertIsNone(stale)
        finally:
            conn2.close()
        res = catalog_db.list_channels(genre="Esportes", media_type="live", limit=50, path=sports_db)
        self.assertEqual(res["total"], 8)
        cats = catalog_db.filtered_category_counts(
            media_type="live", genre="Esportes", path=sports_db
        )
        cat_names = {k for k, v in cats.items() if v > 0}
        self.assertEqual(
            cat_names,
            {"ESPN", "SPORTV", "PREMIERE", "NBA / PPV", "UFC FIGHT", "JOGOS DE HOJE", "Esportes"},
        )

    def test_find_item_mirrors_separates_homonymous_movies_by_year_bang_and_poster(self):
        homonym_db = Path(self.tmp.name) / "homonym_noiva.db"
        poster_2000 = "https://image.tmdb.org/t/p/w600_and_h900_bestv2/fVz0Uc1x0kixfpPo0pHZSGPXD6a.jpg"
        poster_2026_a = "https://image.tmdb.org/t/p/w400/vcdnSEcm0f0shJohkJnrOBcCq1m.jpg"
        poster_2026_b = "https://image.tmdb.org/t/p/w600_and_h900_bestv2/vZyvkXrfGJddE3ZoVPC2lhvb91W.jpg"
        lines = [
            "#EXTM3U",
            f'#EXTINF:-1 group-title="Filmes | MistérioPLUS" tvg-logo="{poster_2000}",- A Noiva (2000)',
            "http://dorencdn.example.org/movie/u/p/1001.mp4",
            f'#EXTINF:-1 group-title="FILMES / TERROR" tvg-logo="{poster_2000}",A Noiva',
            "http://feliz.example.org/movie/u/p/2001.mp4",
            f'#EXTINF:-1 group-title="FILMES / TERROR" tvg-logo="{poster_2000}",A Noiva',
            "http://encontre.example.org/movie/u/p/3001.mp4",
            f'#EXTINF:-1 group-title="Filmes | CinemaPLUS" tvg-logo="{poster_2026_a}",+ A Noiva! (2026)',
            "http://dorencdn.example.org/movie/u/p/1002.mp4",
            f'#EXTINF:-1 group-title="FILMES / TERROR" tvg-logo="{poster_2026_b}",A Noiva!',
            "http://feliz.example.org/movie/u/p/2002.mp4",
            f'#EXTINF:-1 group-title="FILMES / 4K" tvg-logo="{poster_2026_a}",A Noiva! 4K [DV][HDR]',
            "http://feliz.example.org/movie/u/p/2003.mp4",
            f'#EXTINF:-1 group-title="FILMES / LANÇAMENTOS" tvg-logo="{poster_2026_b}",A Noiva! [Lançamento]',
            "http://encontre.example.org/movie/u/p/3002.mp4",
        ]
        catalog_db.import_text("\n".join(lines), label="Noivas", source_key="test:noivas", path=homonym_db)

        m_2026 = catalog_db.find_item_mirrors(
            "+ A Noiva! (2026)",
            url="http://dorencdn.example.org/movie/u/p/1002.mp4",
            kind="vod",
            path=homonym_db,
        )
        urls_2026 = {m["url"] for m in m_2026}
        self.assertIn("http://feliz.example.org/movie/u/p/2002.mp4", urls_2026)
        self.assertIn("http://feliz.example.org/movie/u/p/2003.mp4", urls_2026)
        self.assertIn("http://encontre.example.org/movie/u/p/3002.mp4", urls_2026)
        self.assertNotIn("http://dorencdn.example.org/movie/u/p/1001.mp4", urls_2026)
        self.assertNotIn("http://feliz.example.org/movie/u/p/2001.mp4", urls_2026)

        m_2000 = catalog_db.find_item_mirrors(
            "- A Noiva (2000)",
            url="http://dorencdn.example.org/movie/u/p/1001.mp4",
            kind="vod",
            path=homonym_db,
        )
        urls_2000 = {m["url"] for m in m_2000}
        self.assertEqual(
            urls_2000,
            {
                "http://dorencdn.example.org/movie/u/p/1001.mp4",
                "http://feliz.example.org/movie/u/p/2001.mp4",
                "http://encontre.example.org/movie/u/p/3001.mp4",
            },
        )

        # Yearless seed from Xtream provider still separates A Noiva vs A Noiva!
        m_feliz_bang = catalog_db.find_item_mirrors(
            "A Noiva!",
            url="http://feliz.example.org/movie/u/p/2002.mp4",
            kind="vod",
            path=homonym_db,
        )
        self.assertNotIn("http://feliz.example.org/movie/u/p/2001.mp4", {m["url"] for m in m_feliz_bang})
        self.assertIn("http://dorencdn.example.org/movie/u/p/1002.mp4", {m["url"] for m in m_feliz_bang})

    def test_search_group_series_collapses_episodes_and_ui_opens_show(self):
        import shutil
        import subprocess
        from unittest import mock

        anime_db = Path(self.tmp.name) / "anime_search.db"
        lines = ["#EXTM3U"]
        for ep in range(1, 7):
            lines.append(f'#EXTINF:-1 group-title="ANIMES",Dungeon Meshi S01E{ep:02d}')
            lines.append(f"http://cdn.example/series/u/p/dm_{ep}.mp4")
        for ep in range(1, 5):
            lines.append(f'#EXTINF:-1 group-title="ANIMES",Dungeon ni Deai S01E{ep:02d}')
            lines.append(f"http://cdn.example/series/u/p/dd_{ep}.mp4")
        lines.append('#EXTINF:-1 group-title="FILMES / AVENTURA",Dungeon Siege (2007)')
        lines.append("http://cdn.example/movie/u/p/ds2007.mp4")

        catalog_db.import_text("\n".join(lines), label="Animes", source_key="test:animes", path=anime_db)
        catalog_db.invalidate_query_cache()

        # Default (group_series=False) retains individual episodes for backwards compat.
        flat = catalog_db.list_channels(query="dungeon", limit=60, group_series=False, path=anime_db)
        self.assertGreaterEqual(len(flat["channels"]), 10)

        # Grouped search collapses episodes into Show entries while keeping the movie card separate.
        grouped = catalog_db.list_channels(query="dungeon", limit=60, group_series=True, path=anime_db)
        ch_list = grouped["channels"]
        shows = [c for c in ch_list if c.get("isShow")]
        movies = [c for c in ch_list if not c.get("isShow")]
        self.assertEqual({s["showKey"] for s in shows}, {"Dungeon Meshi", "Dungeon ni Deai"})
        by_show = {s["showKey"]: s for s in shows}
        self.assertEqual(by_show["Dungeon Meshi"]["count"], 6)
        self.assertEqual(by_show["Dungeon ni Deai"]["count"], 4)
        self.assertEqual([m["name"] for m in movies], ["Dungeon Siege (2007)"])

        # Explicit episode query bypasses collapsing so direct episode lookup still works.
        ep_res = catalog_db.list_channels(query="dungeon meshi s01e03", limit=20, group_series=True, path=anime_db)
        self.assertTrue(any((not c.get("isShow")) and "S01E03" in c["name"] for c in ep_res["channels"]))

        # HTTP endpoint respects ?group_series=1.
        prev_db = os.environ.get("CATALOG_DB")
        prev_cache = os.environ.get("CACHE_DIR")
        os.environ["CATALOG_DB"] = str(anime_db)
        os.environ["CACHE_DIR"] = str(self.tmp.name)
        catalog_db.invalidate_query_cache()
        try:
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False):
                resp = client.get(
                    "/api/iptv/channels?compact=1&limit=60&group_series=1&q=dungeon",
                    base_url="http://192.168.100.73:7833",
                )
                self.assertEqual(resp.status_code, 200)
                payload = resp.get_json() or {}
                self.assertEqual(len(payload.get("channels") or []), 3)
        finally:
            if prev_db is None:
                os.environ.pop("CATALOG_DB", None)
            else:
                os.environ["CATALOG_DB"] = prev_db
            if prev_cache is None:
                os.environ.pop("CACHE_DIR", None)
            else:
                os.environ["CACHE_DIR"] = prev_cache
            catalog_db.invalidate_query_cache()

        # UI JS test: Search URL includes group_series=1, parses Show card, opens episodes, returns to search.
        node_bin = shutil.which("node") or "/home/alan/Sophia/venv/lib/python3.12/site-packages/playwright/driver/node"
        if Path(node_bin).is_file():
            app_root = next(
                (
                    cand
                    for cand in (
                        Path(os.environ.get("APP_DIR") or ""),
                        Path(__file__).resolve().parents[1] / "app",
                        Path(__file__).resolve().parents[2] / "app",
                    )
                    if cand.is_dir() and (cand / "app.js").is_file()
                ),
                None,
            )
            self.assertIsNotNone(app_root, "app directory not found")
            js_ui_test = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const appRoot = process.argv[1];
const dom = {};
const mkEl = (id) => ({ id, value: "", innerHTML: "", className: "", style: {}, addEventListener: () => {}, focus: () => {} });
const sandbox = {
    console, setTimeout, clearTimeout, setInterval, clearInterval,
    JSON, Math, Date, Number, String, Boolean, Array, Object, RegExp, Error,
    encodeURIComponent, decodeURIComponent, isFinite, parseInt, parseFloat,
    IS_WEB_PREVIEW: true, IS_TIZEN: false, IS_CLIENT_PROCESSING: false,
    PROXY_URL: "http://127.0.0.1:7833",
    tvKey: null,
    logToPC: () => {},
    appendDeviceParam: (u) => u,
    getDeviceId: () => "web-test",
    readPrefKey: () => "",
    writePrefKey: () => {},
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    location: { protocol: "http:", host: "127.0.0.1:7833", hostname: "127.0.0.1", href: "http://127.0.0.1:7833/tv" },
    navigator: { userAgent: "Chrome/159" },
    document: { getElementById: (id) => (dom[id] = dom[id] || mkEl(id)), querySelectorAll: () => [], addEventListener: () => {} },
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(appRoot, "app.js"), "utf8"), sandbox);
vm.runInContext(fs.readFileSync(path.join(appRoot, "ui.js"), "utf8"), sandbox);

const Main = sandbox.Main;
const UI = sandbox.UI;
Main.saveYtSearchTerm = () => {};
UI.showView = (v) => { UI.screen = v; };
UI.stopViewerPoll = () => {};
UI.stopHomeLive = () => {};
UI.bindSearchInput = () => {};
UI.renderSearchResults = () => {};
UI.updateSearchScroll = () => {};
UI.renderApp = () => {};
UI.loadShowEpisodes = () => {};
UI.fetchShowStripMeta = () => {};
UI.refreshFocus = () => {};

const qUrl = UI.searchIptvQueryUrl("dungeon", 0);
assert.ok(qUrl.indexOf("group_series=1") !== -1, "Search query URL must request group_series=1");

const parsed = UI.parseSearchIptvPayload(JSON.stringify({
    channels: [{
        id: "dm-1",
        name: "Dungeon Meshi",
        showKey: "Dungeon Meshi",
        isShow: true,
        count: 6,
        mediaType: "series",
        group: "ANIMES",
        quality: "1080p",
        streamPath: "/stream.ts?b64=YQ=="
    }],
    total: 1,
    has_more: false
}));
assert.strictEqual(parsed.list.length, 1);
assert.strictEqual(parsed.list[0].item.isShow, true);
assert.ok(parsed.list[0].sub.indexOf("6 epis") !== -1);

UI.screen = "search";
UI.search.query = "dungeon";
UI.search.results = parsed.list;
UI.playSearchResult(0);
assert.strictEqual(UI.screen, "app");
assert.strictEqual(UI.app.catSubView, "episodes");
assert.strictEqual(UI.app.catShowTitle, "Dungeon Meshi");
assert.strictEqual(UI._searchReturnAfterShow, true);

UI.closeSeriesShow();
assert.strictEqual(UI.screen, "search", "Back from episode list opened from Search must return to Search");

// Adaptive card orientation & real natural image aspect detection.
UI.onCardImgLoad({ naturalWidth: 600, naturalHeight: 900, getAttribute: (k) => k === "data-src" ? "http://t/p1.jpg" : "horiz", parentNode: null });
UI.onCardImgLoad({ naturalWidth: 600, naturalHeight: 900, getAttribute: (k) => k === "data-src" ? "http://t/p2.jpg" : "horiz", parentNode: null });
UI.onCardImgLoad({ naturalWidth: 320, naturalHeight: 180, getAttribute: (k) => k === "data-src" ? "http://t/ep1.jpg" : "portrait", parentNode: null });

UI.screen = "app";
UI.app.tab = 1;
UI.app.iptvView = "cat";
UI.app.catName = "ANIMES";
UI.app.catIsSeries = true;
UI.app.catSubView = "";
UI.app.catShows = [
    { id: "a1", title: "Anime 1", thumb: "http://t/p1.jpg" },
    { id: "a2", title: "Anime 2", thumb: "http://t/p2.jpg" }
];
assert.strictEqual(UI.isCategoryPortraitMode(), true, "Mostly vertical posters use 6-col portrait");
assert.strictEqual(UI.categoryGridCols(), 6);

// Crunchyroll with 1 cover + mostly 16:9 episode images must stay 4-col horizontal!
UI.app.catName = "Crunchyroll";
UI.app.catShows = [
    { id: "c1", title: "Show 1", thumb: "http://t/p1.jpg" },
    { id: "c2", title: "Show 2", thumb: "http://t/ep1.jpg" },
    { id: "c3", title: "Show 3", thumb: "http://t/ep1.jpg" }
];
assert.strictEqual(UI.isCategoryPortraitMode(), false, "Mostly 16:9 anime category must stay 4-col horizontal");
assert.strictEqual(UI.categoryGridCols(), 4);

const adaptVertInHoriz = UI.cardAdaptiveInfo({ isShow: true, mediaType: "series", source: "iptv", thumb: "http://t/p1.jpg" }, false);
assert.ok(adaptVertInHoriz.extraCls.indexOf("mc-fit-ambient-contain") !== -1, "Vertical poster inside horiz slot uses full-card ambient contain");

const fakeCard = { className: "mc-card", getAttribute: () => "1" };
UI.onCardImgLoad({ naturalWidth: 420, naturalHeight: 140, getAttribute: (k) => k === "data-src" ? "http://t/wide.png" : "horiz", parentNode: fakeCard });
assert.ok(fakeCard.className.indexOf("mc-fit-logo") !== -1, "Wide channel logo must receive mc-fit-logo");

// Series & channel category loads must forward genre, year, min_rating, sort (while episode list skips them).
const fetchedUrls = [];
Main.xhrGet = (u) => { fetchedUrls.push(u); };
Main.iptvGenre = "Ação";
Main.iptvMinRating = "8";
Main.iptvYear = "2024";
Main.iptvSort = "rating";
UI.app.catName = "Séries | AnimesPLUS";
UI.app.catIsSeries = true;
UI.app.catSubView = "";
UI.renderCategoryGrid = () => {};
UI.loadSeriesShows();
assert.ok(fetchedUrls.length === 1 && fetchedUrls[0].indexOf("/api/iptv/series?") !== -1);
assert.ok(fetchedUrls[0].indexOf("genre=A") !== -1 && fetchedUrls[0].indexOf("min_rating=8") !== -1 && fetchedUrls[0].indexOf("year=2024") !== -1 && fetchedUrls[0].indexOf("sort=rating") !== -1, "loadSeriesShows must preserve metadata filters: " + fetchedUrls[0]);

UI.app.catIsSeries = false;
UI.app.catLoading = false;
UI.loadMoreCategory(true);
assert.ok(fetchedUrls.length === 2 && fetchedUrls[1].indexOf("min_rating=8") !== -1 && fetchedUrls[1].indexOf("genre=A") !== -1, "loadMoreCategory must preserve metadata filters");
"""
            res = subprocess.run([node_bin, "-e", js_ui_test, str(app_root)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, res.stderr or res.stdout)

    def test_find_similar_items_and_http_endpoint(self):
        from unittest import mock

        sim_db = Path(self.tmp.name) / "similar_test.db"
        lines = ["#EXTM3U"]
        for title, ep in [
            ("- How Not to Summon a Demon Lord", "S01E01"),
            ("- TSUKIMICHI -Moonlit Fantasy", "S01E01"),
            ("Dungeon Meshi", "S01E01"),
            ("Romance Escolar", "S01E01"),
        ]:
            lines.append(f'#EXTINF:-1 group-title="Séries | AnimesPLUS",{title} {ep}')
            lines.append(f"http://good.example/series/u/p/{abs(hash(title)) % 99999}.mp4")
        lines.append('#EXTINF:-1 group-title="Séries | AnimesPLUS",Dead Isekai S01E01')
        lines.append("http://deadhost.example/series/u/p/9991.mp4")
        lines.append('#EXTINF:-1 group-title="Filmes | FamiliaPLUS",- A Forja (2024)')
        lines.append("http://good.example/movie/u/p/7001.mp4")
        lines.append('#EXTINF:-1 group-title="Filmes | FamiliaPLUS",- Cartas para Deus (2026)')
        lines.append("http://good.example/movie/u/p/7002.mp4")
        lines.append('#EXTINF:-1 group-title="FILMES / ADULTOS",Proibido XXX (2024)')
        lines.append("http://good.example/movie/u/p/7003.mp4")
        lines.append('#EXTINF:-1 group-title="Canais | Esportes",ESPN HD')
        lines.append("http://good.example/live/u/p/8001.ts")
        lines.append('#EXTINF:-1 group-title="Canais | Abertos",Globo HD')
        lines.append("http://good.example/live/u/p/8002.ts")

        catalog_db.import_text("\n".join(lines), label="SimTest", source_key="test:sim", path=sim_db)
        catalog_db.mark_host_health("deadhost.example", port=80, status="bad", fail_count=3, path=sim_db)
        catalog_db.upsert_rich_meta_batch(
            [
                {
                    "key": catalog_db.rich_meta_show_key("- How Not to Summon a Demon Lord"),
                    "kind": "series",
                    "title": "- How Not to Summon a Demon Lord",
                    "genre": "Ação / Comédia / Fantasia / Isekai / Magia / RPG",
                    "plot": "Invocado para outro mundo de MMORPG como lorde demônio.",
                    "rating": 7.4,
                    "year": 2018,
                    "episodes_count": 12,
                },
                {
                    "key": catalog_db.rich_meta_show_key("- TSUKIMICHI -Moonlit Fantasy"),
                    "kind": "series",
                    "title": "- TSUKIMICHI -Moonlit Fantasy",
                    "genre": "Ação / Aventura / Comédia / Fantasia / Isekai / Magia",
                    "plot": "Transportado para outro mundo com habilidades de magia.",
                    "rating": 8.1,
                    "year": 2021,
                    "episodes_count": 24,
                },
                {
                    "key": catalog_db.rich_meta_show_key("Dungeon Meshi"),
                    "kind": "series",
                    "title": "Dungeon Meshi",
                    "genre": "Aventura / Comédia / Fantasia / RPG / Games",
                    "plot": "Grupo explora dungeon e masmorras.",
                    "rating": 8.5,
                    "year": 2024,
                    "episodes_count": 24,
                },
                {
                    "key": catalog_db.rich_meta_show_key("Romance Escolar"),
                    "kind": "series",
                    "title": "Romance Escolar",
                    "genre": "Romance / Slice of Life",
                    "plot": "Vida escolar cotidiana.",
                    "rating": 7.0,
                    "year": 2022,
                    "episodes_count": 12,
                },
                {
                    "key": catalog_db.rich_meta_show_key("Dead Isekai"),
                    "kind": "series",
                    "title": "Dead Isekai",
                    "genre": "Isekai / Magia / RPG",
                    "plot": "Outro mundo e magia.",
                    "rating": 8.9,
                    "year": 2023,
                    "episodes_count": 12,
                },
            ],
            path=sim_db,
        )

        # Series similarity excludes seed itself, Romance, and dead-host shows
        ser_sim = catalog_db.find_similar_items(
            show_title="- How Not to Summon a Demon Lord",
            category="Séries | AnimesPLUS",
            kind="series",
            limit=6,
            path=sim_db,
        )
        ser_keys = [s.get("showKey") for s in ser_sim]
        self.assertIn("- TSUKIMICHI -Moonlit Fantasy", ser_keys)
        self.assertIn("Dungeon Meshi", ser_keys)
        self.assertNotIn("- How Not to Summon a Demon Lord", ser_keys)
        self.assertNotIn("Romance Escolar", ser_keys)
        self.assertNotIn("Dead Isekai", ser_keys)
        self.assertTrue(all(s.get("isShow") and s.get("title") and s.get("sharedTags") for s in ser_sim))

        # Movie similarity falls back to channel genre/category and never returns seed or adults
        forja_rows = catalog_db.list_channels(query="forja", limit=5, path=sim_db)["channels"]
        self.assertTrue(forja_rows)
        forja_id = forja_rows[0]["id"]
        mov_sim = catalog_db.find_similar_items(
            item_id=forja_id,
            category="Filmes | FamiliaPLUS",
            kind="movie",
            limit=6,
            path=sim_db,
        )
        mov_names = [m.get("name") for m in mov_sim]
        self.assertIn("- Cartas para Deus (2026)", mov_names)
        self.assertNotIn("- A Forja (2024)", mov_names)
        self.assertNotIn("Proibido XXX (2024)", mov_names)

        # HTTP endpoint tests (?show=... and ?mode=home)
        prev_db = os.environ.get("CATALOG_DB")
        prev_cache = os.environ.get("CACHE_DIR")
        os.environ["CATALOG_DB"] = str(sim_db)
        os.environ["CACHE_DIR"] = str(self.tmp.name)
        catalog_db.invalidate_query_cache()
        try:
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False), \
                 mock.patch("routes.iptv.get_watch_map", return_value={"ep:1": {"name": "- How Not to Summon a Demon Lord S01E01", "group": "Séries | AnimesPLUS", "watch_sec": 900, "last_watched": 1000}}), \
                 mock.patch("routes.iptv.get_completed", return_value={}):
                r1 = client.get(
                    "/api/iptv/similar?show=-+How+Not+to+Summon+a+Demon+Lord&kind=series&limit=6",
                    base_url="http://192.168.100.73:7833",
                )
                self.assertEqual(r1.status_code, 200)
                p1 = r1.get_json() or {}
                self.assertTrue(p1.get("ok"))
                self.assertGreaterEqual(len(p1.get("items") or []), 2)

                r2 = client.get(
                    "/api/iptv/similar?mode=home&limit=8",
                    base_url="http://192.168.100.73:7833",
                )
                self.assertEqual(r2.status_code, 200)
                p2 = r2.get_json() or {}
                self.assertTrue(p2.get("ok"))
                home_titles = [it.get("showKey") or it.get("title") for it in (p2.get("items") or [])]
                self.assertIn("- TSUKIMICHI -Moonlit Fantasy", home_titles)

            live_rows = catalog_db.list_channels(query="ESPN", limit=5, path=sim_db)["channels"]
            live_id = live_rows[0]["id"]
            # Live-only watch history produces empty Home recommendations (so the shelf hides automatically)
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False), \
                 mock.patch("routes.iptv.get_watch_map", return_value={live_id: {"name": "ESPN HD", "group": "Canais | Esportes", "watch_sec": 7200, "last_watched": 2000}}), \
                 mock.patch("routes.iptv.get_completed", return_value={}):
                r_live = client.get("/api/iptv/similar?mode=home&limit=8", base_url="http://192.168.100.73:7833")
                self.assertEqual(r_live.status_code, 200)
                p_live = r_live.get_json() or {}
                self.assertEqual(p_live.get("items"), [])
                self.assertEqual(p_live.get("seeds"), [])

            # Heavy live TV hours + movie without rich_meta still recommends similar movies on Home
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False), \
                 mock.patch(
                     "routes.iptv.get_watch_map",
                     return_value={
                         live_id: {"name": "ESPN HD", "group": "Canais | Esportes", "watch_sec": 14400, "last_watched": 3000},
                         forja_id: {"name": "- A Forja (2024)", "group": "Filmes | FamiliaPLUS", "watch_sec": 5400, "last_watched": 2000},
                     },
                 ), \
                 mock.patch("routes.iptv.get_completed", return_value={}):
                r_mov = client.get("/api/iptv/similar?mode=home&limit=8", base_url="http://192.168.100.73:7833")
                self.assertEqual(r_mov.status_code, 200)
                p_mov = r_mov.get_json() or {}
                mov_home_titles = [it.get("title") or it.get("name") for it in (p_mov.get("items") or [])]
                self.assertIn("- Cartas para Deus (2026)", mov_home_titles)
                self.assertNotIn("ESPN HD", mov_home_titles)
                self.assertNotIn("- A Forja (2024)", mov_home_titles)

            # Mixed series + movie history blends both series and movies on Home
            with app.test_client() as client, \
                 mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False), \
                 mock.patch(
                     "routes.iptv.get_watch_map",
                     return_value={
                         "ep:1": {"name": "- How Not to Summon a Demon Lord S01E01", "group": "Séries | AnimesPLUS", "watch_sec": 3600, "last_watched": 3000},
                         forja_id: {"name": "- A Forja (2024)", "group": "Filmes | FamiliaPLUS", "watch_sec": 3500, "last_watched": 2500},
                     },
                 ), \
                 mock.patch("routes.iptv.get_completed", return_value={}):
                r_mix = client.get("/api/iptv/similar?mode=home&limit=8", base_url="http://192.168.100.73:7833")
                self.assertEqual(r_mix.status_code, 200)
                p_mix = r_mix.get_json() or {}
                mix_titles = [it.get("showKey") or it.get("title") for it in (p_mix.get("items") or [])]
                self.assertIn("- TSUKIMICHI -Moonlit Fantasy", mix_titles)
                self.assertIn("- Cartas para Deus (2026)", mix_titles)
        finally:
            if prev_db is None:
                os.environ.pop("CATALOG_DB", None)
            else:
                os.environ["CATALOG_DB"] = prev_db
            if prev_cache is None:
                os.environ.pop("CACHE_DIR", None)
            else:
                os.environ["CACHE_DIR"] = prev_cache
            catalog_db.invalidate_query_cache()

    def test_ui_similar_modal_and_home_recommendations(self):
        import shutil
        import subprocess

        node_bin = shutil.which("node") or "/home/alan/Sophia/venv/lib/python3.12/site-packages/playwright/driver/node"
        if not Path(node_bin).is_file():
            self.skipTest("node not available")
        app_root = next(
            (
                cand
                for cand in (
                    Path(os.environ.get("APP_DIR") or ""),
                    Path(__file__).resolve().parents[1] / "app",
                    Path(__file__).resolve().parents[2] / "app",
                )
                if cand.is_dir() and (cand / "ui.js").is_file()
            ),
            None,
        )
        self.assertIsNotNone(app_root, "app directory not found")

        js_test = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const els = {};
function mkEl(id) {
  return {
    id,
    innerHTML: "",
    className: "",
    style: {},
    offsetHeight: 120,
    scrollHeight: 120,
    focus() {},
    getAttribute() { return ""; },
  };
}
[
  "detailsModal", "detailsBackdrop", "detailsCover", "detailsTypeBadge",
  "detailsBadges", "detailsTitle", "detailsSub", "detailsMeta",
  "detailsPlot", "detailsCrew", "detailsSimilarWrap", "detailsActions",
  "detailsVideo", "catShowBanner", "catFixedHead", "catFocusDock",
  "appGridSec", "appGrid", "iptvMetaBar",
  "homeRows", "homeScroll", "homeRowSec-0", "homeRowSec-1",
  "homeRowRail-1", "homeRowMeta-1", "homeRowLeft-1", "homeRowRight-1",
].forEach(id => { els[id] = mkEl(id); });

const xhrUrls = [];
const sandbox = {
  console,
  PROXY_URL: "http://127.0.0.1:7833",
  encodeURIComponent,
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  document: {
    getElementById: (id) => els[id] || null,
  },
  Main: {
    view: "ui",
    withSessionUrl: (u) => u,
    cleanDisplayTitle: (t) => String(t || "").replace(/^[-+]\s+/, ""),
    isSeriesEpisode: () => false,
    seriesShowKey: (t) => String(t || "").replace(/^[-+]\s+/, ""),
    providerLabel: () => "animesplus",
    xhrGet: (url, cb) => {
      xhrUrls.push(url);
      if (url.indexOf("/api/iptv/similar?mode=home") !== -1) {
        cb(200, JSON.stringify({
          ok: true,
          items: [
            {
              isShow: true,
              showKey: "- TSUKIMICHI -Moonlit Fantasy",
              name: "- TSUKIMICHI -Moonlit Fantasy",
              group: "Séries | AnimesPLUS",
              logo: "/logo?id=1",
              rating: 8.1,
              year: 2021,
              episodesCount: 24,
              sharedTags: ["Isekai", "Magia"],
            },
          ],
        }));
      } else if (url.indexOf("/api/iptv/similar?") !== -1) {
        cb(200, JSON.stringify({
          ok: true,
          items: [
            {
              isShow: true,
              showKey: "- TSUKIMICHI -Moonlit Fantasy",
              name: "- TSUKIMICHI -Moonlit Fantasy",
              group: "Séries | AnimesPLUS",
              logo: "/logo?id=1",
              rating: 8.1,
              year: 2021,
              episodesCount: 24,
              sharedTags: ["Magia", "Outro Mundo"],
            },
            {
              isShow: true,
              showKey: "Overgeared",
              name: "Overgeared",
              group: "SÉRIES / CRUNCHOROLL",
              logo: "/logo?id=2",
              rating: 8.0,
              year: 2020,
              episodesCount: 12,
              sharedTags: ["VRMMO"],
            },
          ],
        }));
      } else if (url.indexOf("/api/iptv/details") !== -1 || url.indexOf("/api/iptv/mirrors") !== -1) {
        cb(200, "{}");
      }
    },
  },
};
vm.createContext(sandbox);
sandbox.window = sandbox;
vm.runInContext(fs.readFileSync(path.join(process.env.APP_ROOT, "ui.js"), "utf8"), sandbox);
const UI = sandbox.UI;
UI.proxyReady = true;
UI.refreshFocus = () => {};
UI.startHomeLive = () => {};
UI.stopHomeLive = () => {};
UI.stopDetailsTrailer = () => {};
UI.startDetailsTrailer = () => {};
UI.cardDisplay = (it) => ({ title: it.title || "", sub: it.group || "" });
UI.updateHomeScroll = () => {};

// 1) formatSeriesShowCard falls back to s.name
const card0 = UI.formatSeriesShowCard({ name: "- TSUKIMICHI -Moonlit Fantasy", count: 12 }, "Séries | AnimesPLUS");
assert.strictEqual(card0.title, "- TSUKIMICHI -Moonlit Fantasy");
assert.strictEqual(card0.showKey, "- TSUKIMICHI -Moonlit Fantasy");

// 2) Home "Recomendados para você" loads /api/iptv/similar?mode=home and clicking show calls openShowByTitle
UI.home.continueItems = [{ id: "ep1", title: "How Not to Summon a Demon Lord S01E01", source: "iptv" }];
UI.buildHomeRows();
const recIdx = UI.home.rows.findIndex(r => r.id === "rec_similar");
assert.ok(recIdx >= 1, "rec_similar row present on Home");
UI.ensureHomeRow(recIdx);
assert.strictEqual(UI.home.rows[recIdx].items.length, 1);
let openedShow = null;
UI.openShowByTitle = (showTitle, grp) => { openedShow = { showTitle, grp }; };
UI.activateHomeRowCard(recIdx, 0);
assert.deepStrictEqual(openedShow, { showTitle: "- TSUKIMICHI -Moonlit Fantasy", grp: "Séries | AnimesPLUS" });

// 3) Details modal Similares button + API call + D-pad navigation into similar card + opening nested details
UI.openItemDetails({
  isShow: true,
  title: "How Not to Summon a Demon Lord",
  group: "Séries | AnimesPLUS",
  source: "iptv",
  mediaType: "series",
});
const simBtnIdx = UI.detailsActions.findIndex(a => a.id === "similar");
assert.ok(simBtnIdx >= 1, "Similares action button rendered");
UI.activateDetailsAction(simBtnIdx);
assert.strictEqual(UI.detailsData.showSimilar, true);
assert.strictEqual(UI.detailsData.similarItems.length, 2);
assert.ok(els.detailsSimilarWrap.innerHTML.indexOf("TSUKIMICHI") !== -1);
assert.strictEqual(els.detailsPlot.style.display, "none");

// Up focuses card 0, Right moves to card 1 (Overgeared), Enter opens Overgeared details
UI.handleDetailsKey(false, false, true, false, false, false, false);
assert.strictEqual(UI.detailsData.similarFocusIdx, 0);
UI.handleDetailsKey(false, true, false, false, false, false, false);
assert.strictEqual(UI.detailsData.similarFocusIdx, 1);
UI.handleDetailsKey(false, false, false, false, true, false, false);
assert.strictEqual(UI.detailsData.title, "Overgeared");
assert.strictEqual(UI.detailsData.showSimilar, false);
// 4) Show details -> Ver Episodios matches "- "-prefixed episodes via cleanShowCompareKey and renders header synopsis banner
assert.strictEqual(UI.cleanShowCompareKey("- TSUKIMICHI -Moonlit Fantasy"), "tsukimichi -moonlit fantasy");
UI.app.tab = 1;
UI.app.iptvView = "cat";
UI.app.catSubView = "episodes";
UI.app.catName = "Séries | AnimesPLUS";
UI.app.catShowTitle = "- TSUKIMICHI -Moonlit Fantasy";
UI.app.catShowInfo = { title: "- TSUKIMICHI -Moonlit Fantasy", plot: "Sinopse no topo.", rating: 8.1, year: 2021, tmdbGenre: "Isekai" };
UI.app.catEpisodes = [{ id: "ep1", title: "- TSUKIMICHI -Moonlit Fantasy S01E01", thumb: "http://t/1.jpg" }];
UI.renderShowBanner();
assert.ok(els.catShowBanner.innerHTML.indexOf("Sinopse no topo.") !== -1);
assert.strictEqual(UI.hasCategoryDock(), false, "Bottom dock hidden when show header banner is active");
assert.strictEqual(UI.categoryGridViewHeight(), 348);

// loadShowEpisodes keeps episodes when title has no leading dash but channels have "- "
sandbox.Main.mapIptvArray = (arr) => arr.map(c => ({ id: c.id, title: c.name, group: c.group, source: "iptv" }));
sandbox.Main.seriesShowKey = (t) => String(t || "").replace(/\s+S\d+E\d+.*$/, "");
let lastChUrl = "";
sandbox.Main.xhrGet = (url, cb) => {
  lastChUrl = url;
  cb(200, JSON.stringify({
    channels: [{ id: "e1", name: "- TSUKIMICHI -Moonlit Fantasy S01E01", group: "Séries | AnimesPLUS" }],
    total: 1
  }));
};
UI.renderCategoryGrid = () => {};
UI.updateCategoryScroll = () => {};
UI.app.catToken = 7;
UI.app.catShowTitle = "TSUKIMICHI -Moonlit Fantasy";
UI.loadShowEpisodes("TSUKIMICHI -Moonlit Fantasy", 0);
assert.strictEqual(UI.app.catEpisodes.length, 1, "cleanShowCompareKey retains prefixed episodes");
assert.ok(lastChUrl.indexOf("/api/iptv/channels") !== -1);
console.log("UI_SIMILAR_VM_OK");
"""
        env = dict(os.environ, APP_ROOT=str(app_root))
        res = subprocess.run([node_bin, "-e", js_test], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr or res.stdout)


if __name__ == "__main__":
    unittest.main()
