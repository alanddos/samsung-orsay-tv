import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

PROXY_DIR = Path(__file__).resolve().parents[1]
if str(PROXY_DIR) not in sys.path:
    sys.path.insert(0, str(PROXY_DIR))

from core import catalog_db, xtream_series


def _fake_json_resp(payload):
    body = json.dumps(payload).encode("utf-8")

    class _Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    return _Resp(body)


class XtreamSeriesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "catalog.db"
        with xtream_series._PROBE_INFO_CACHE_LOCK:
            xtream_series._PROBE_INFO_CACHE.clear()
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Canais HBO",HBO Live',
            "http://xplus.example.org/live/u/p/100.ts",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS" tvg-logo="https://img.test/100.jpg",- 100 Namoradas Que Te Amam',
            "http://xplus.example.org/series/u/p/5438546.mp4",
            '#EXTINF:-1 group-title="Séries | Morta" tvg-logo="https://img.test/dead.jpg",Serie Morta',
            "http://xdead.example.org/series/u/p/99999.mp4",
            '#EXTINF:-1 group-title="Canais Abertos",Canal Vivo 2',
            "http://ok2.example.org/live/ok.ts",
        ])
        catalog_db.import_text(m3u, label="Test", source_key="test:xtream", path=self.db_path)

    def tearDown(self):
        catalog_db.invalidate_query_cache()
        self._tmp.cleanup()

    def test_stub_detection_and_probe_rescuing_dorencdn_series(self):
        self.assertTrue(
            xtream_series.is_xtream_series_stub(
                "- 100 Namoradas Que Te Amam",
                "http://xplus.example.org/series/u/p/5438546.mp4",
            )
        )
        self.assertFalse(
            xtream_series.is_xtream_series_stub(
                "- 100 Namoradas Que Te Amam S01E01",
                "http://xplus.example.org/series/u/p/5439314.mp4",
            )
        )
        series_res = catalog_db.list_series(
            category="Séries | AnimesPLUS", hide_bad=True, path=self.db_path
        )
        self.assertEqual(series_res["total"], 1)
        self.assertTrue(series_res["shows"][0].get("stub"))

        series_info = {
            "episodes": {
                "1": [
                    {
                        "id": "5439314",
                        "season": 1,
                        "episode_num": 1,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S01E01",
                    },
                    {
                        "id": "5439315",
                        "season": 1,
                        "episode_num": 2,
                        "container_extension": "mp4",
                        "title": "100 Namoradas - S01E02 - Encontro",
                    },
                ],
                "2": [
                    {
                        "id": "5439400",
                        "season": 2,
                        "episode_num": 1,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S02E01",
                    }
                ],
            }
        }

        def _fake_urlopen(req, timeout=4.5):
            full_u = req.full_url if hasattr(req, "full_url") else str(req)
            if "xplus.example.org/player_api.php" in full_u and "series_id=5438546" in full_u:
                return _fake_json_resp(series_info)
            raise OSError("404")

        def _fake_probe(url, timeout=4.5):
            if "ok2.example.org" in url or "xplus.example.org/live/" in url:
                return True, 200
            if "xplus.example.org/series/u/p/5439314.mp4" in url:
                return True, 206
            if "xplus.example.org/series/u/p/5438546.mp4" in url:
                return False, 403
            return False, 404

        orig_probe = catalog_db._probe_single_url
        catalog_db._probe_single_url = _fake_probe
        try:
            with mock.patch("core.xtream_series.safe_urlopen", side_effect=_fake_urlopen):
                probe_res = catalog_db.probe_all_hosts(path=self.db_path)
            self.assertGreaterEqual(probe_res["hosts_ok"], 2)
            self.assertNotIn("xplus.example.org", catalog_db.get_dead_vod_hosts(self.db_path, scope="series"))
            self.assertIn("xdead.example.org", catalog_db.get_dead_vod_hosts(self.db_path, scope="series"))
        finally:
            catalog_db._probe_single_url = orig_probe

    def test_lazy_expansion_on_show_open_and_resolve_stub_url(self):
        api_calls = []
        series_info = {
            "episodes": {
                "1": [
                    {
                        "id": "5439314",
                        "season": 1,
                        "episode_num": 1,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S01E01",
                    },
                    {
                        "id": "5439315",
                        "season": 1,
                        "episode_num": 2,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S01E02 - Primeiro Beijo",
                    },
                ],
                "2": [
                    {
                        "id": "5439400",
                        "season": 2,
                        "episode_num": 1,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S02E01",
                    }
                ],
            }
        }

        def _fake_urlopen(req, timeout=8.0):
            full_u = req.full_url if hasattr(req, "full_url") else str(req)
            api_calls.append(full_u)
            if "xplus.example.org/player_api.php" in full_u and "series_id=5438546" in full_u:
                return _fake_json_resp(series_info)
            raise OSError("404")

        initial = catalog_db.list_channels(
            category="Séries | AnimesPLUS",
            query="- 100 Namoradas Que Te Amam",
            path=self.db_path,
        )
        self.assertEqual(initial["total"], 1)

        with mock.patch("core.xtream_series.safe_urlopen", side_effect=_fake_urlopen):
            n_exp = xtream_series.expand_matching_stubs(
                initial["channels"],
                query="- 100 Namoradas Que Te Amam",
                path=self.db_path,
            )
            self.assertEqual(n_exp, 1)
            self.assertEqual(len(api_calls), 1)

            after = catalog_db.list_channels(
                category="Séries | AnimesPLUS",
                query="- 100 Namoradas Que Te Amam",
                path=self.db_path,
            )
            self.assertEqual(after["total"], 3)
            ep_names = [c["name"] for c in after["channels"]]
            ep_urls = [c["url"] for c in after["channels"]]
            self.assertEqual(
                ep_names,
                [
                    "- 100 Namoradas Que Te Amam S01E01",
                    "- 100 Namoradas Que Te Amam S01E02 - Primeiro Beijo",
                    "- 100 Namoradas Que Te Amam S02E01",
                ],
            )
            # Broken series_id stub is deactivated while every real episode retains exact show_key.
            self.assertNotIn("http://xplus.example.org/series/u/p/5438546.mp4", ep_urls)
            for nm in ep_names:
                self.assertEqual(catalog_db.series_show_key(nm), "- 100 Namoradas Que Te Amam")

            # list_series reflects real episode count without the stub flag.
            sr = catalog_db.list_series(category="Séries | AnimesPLUS", path=self.db_path)
            self.assertEqual(sr["shows"][0]["count"], 3)
            self.assertNotIn("stub", sr["shows"][0])

            # Repeated resolution / expansion reuses SQLite cache without network HTTP calls.
            resolved_ep1 = xtream_series.resolve_playable_series_url(
                "http://xplus.example.org/series/u/p/5438546.mp4",
                name="- 100 Namoradas Que Te Amam",
                path=self.db_path,
            )
            self.assertEqual(resolved_ep1, "http://xplus.example.org/series/u/p/5439314.mp4")
            self.assertEqual(len(api_calls), 1)

    def test_expand_matching_stubs_includes_fallbacks(self):
        series_info = {
            "episodes": {
                "1": [
                    {
                        "id": "5439314",
                        "season": 1,
                        "episode_num": 1,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S01E01",
                    }
                ]
            }
        }
        fake_channels = [
            {
                "name": "- 100 Namoradas Que Te Amam",
                "url": "http://other.example.org/series/u/p/11111.mp4",
                "fallbacks": [
                    {"url": "http://xplus.example.org/series/u/p/5438546.mp4", "quality": "Auto"}
                ],
            }
        ]

        def _fake_urlopen(req, timeout=8.0):
            full_u = req.full_url if hasattr(req, "full_url") else str(req)
            if "series_id=5438546" in full_u:
                return _fake_json_resp(series_info)
            raise OSError("404")

        with mock.patch("core.xtream_series.safe_urlopen", side_effect=_fake_urlopen):
            n_exp = xtream_series.expand_matching_stubs(
                fake_channels, query="- 100 Namoradas Que Te Amam", path=self.db_path
            )
        self.assertEqual(n_exp, 1)
        after = catalog_db.list_channels(
            category="Séries | AnimesPLUS",
            query="- 100 Namoradas Que Te Amam",
            path=self.db_path,
        )
        self.assertEqual(
            [c["url"] for c in after["channels"]],
            ["http://xplus.example.org/series/u/p/5439314.mp4"],
        )

    def test_find_mirrors_by_names_matches_prefixed_and_clean(self):
        m3u_prefixed = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries | Plus",- The Hidden Dungeon Only I Can Enter S01E04',
            "http://plus.example.org/series/u/p/5466704.mp4",
        ])
        catalog_db.import_text(m3u_prefixed, label="Plus", source_key="test:plus", priority=0, path=self.db_path)

        found_prefixed = catalog_db.find_mirrors_by_names(
            ["The Hidden Dungeon Only I Can Enter S01E04"], path=self.db_path
        )
        mir = found_prefixed.get("the hidden dungeon only i can enter s01e04")
        self.assertIsNotNone(mir)
        self.assertEqual(mir["url"], "http://plus.example.org/series/u/p/5466704.mp4")

        # When a clean unprefixed mirror exists with same health rank, prefer it and keep +/- in fallbacks.
        m3u_clean = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries | Clean",The Hidden Dungeon Only I Can Enter S01E04',
            "http://clean.example.org/series/u/p/1907548.mp4",
        ])
        catalog_db.import_text(m3u_clean, label="Clean", source_key="test:clean", priority=2, path=self.db_path)

        found_both = catalog_db.find_mirrors_by_names(
            ["The Hidden Dungeon Only I Can Enter S01E04"], path=self.db_path
        )
        best = found_both.get("the hidden dungeon only i can enter s01e04")
        self.assertIsNotNone(best)
        self.assertEqual(best["url"], "http://clean.example.org/series/u/p/1907548.mp4")
        fb_urls = [fb["url"] for fb in best.get("fallbacks", [])]
        self.assertIn("http://plus.example.org/series/u/p/5466704.mp4", fb_urls)

    def test_dead_host_vod_episode_rescues_by_expanding_stub_mirror(self):
        from routes import stream as stream_mod

        import time as _time

        now = int(_time.time())
        with catalog_db._connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO vod_host_health(host, port, scope, status, fail_count, last_ok, last_check, next_check)
                VALUES('xdead.example.org', 80, 'series', 'bad', 3, 0, ?, ?)
                ON CONFLICT(host, port, scope) DO UPDATE SET status='bad', fail_count=3, next_check=excluded.next_check
                """,
                (now, now + 3600),
            )
            conn.commit()
        catalog_db.invalidate_query_cache()

        series_info = {
            "episodes": {
                "1": [
                    {
                        "id": "5439314",
                        "season": 1,
                        "episode_num": 1,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S01E01",
                    },
                    {
                        "id": "5439319",
                        "season": 1,
                        "episode_num": 4,
                        "container_extension": "mp4",
                        "title": "100 Namoradas S01E04",
                    },
                ]
            }
        }

        def _fake_urlopen(req, timeout=8.0):
            full_u = req.full_url if hasattr(req, "full_url") else str(req)
            if "xplus.example.org/player_api.php" in full_u and "series_id=5438546" in full_u:
                return _fake_json_resp(series_info)
            raise OSError("404")

        with mock.patch.dict(os.environ, {"CATALOG_DB": str(self.db_path)}):
            with mock.patch("routes.stream.is_safe_remote_url", side_effect=lambda u, **kw: u):
                with mock.patch("core.xtream_series.safe_urlopen", side_effect=_fake_urlopen):
                    with mock.patch.object(stream_mod, "_active_host_loads", return_value={}):
                        chosen, reason = stream_mod._select_upstream_url(
                            "http://xdead.example.org/series/u/p/888888.mp4",
                            name="100 Namoradas Que Te Amam S01E04",
                            start_sec=1146.0,
                        )
        self.assertEqual(chosen, "http://xplus.example.org/series/u/p/5439319.mp4")
        self.assertEqual(reason, "dead_host")


if __name__ == "__main__":
    unittest.main()
