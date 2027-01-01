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

    def test_rich_metadata_extraction_details_and_filters(self):
        from core import catalog_db, xtream_series
        from server import app

        stub_ep_url = "http://xplus.example.org/series/u/p/7701.mp4"
        vod_url = "http://xplus.example.org/movie/u/p/8801.mp4"
        rich_m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS" tvg-logo="https://img.example/cover.jpg",- Dungeon Hero',
            stub_ep_url,
            '#EXTINF:-1 group-title="FILMES / AÇÃO" tvg-logo="https://img.example/movie.jpg",+ Filme Teste (2025)',
            vod_url,
        ])
        catalog_db.import_text(
            rich_m3u,
            label="Rich",
            source_key="remote:rich",
            source_url="http://xplus.example.org/list.m3u",
            path=self.db_path,
        )

        series_payload = {
            "seasons": [{"season_number": 1}],
            "info": {
                "name": "- Dungeon Hero",
                "plot": "Sinopse completa da série Dungeon Hero.",
                "genre": "Animação / Fantasia",
                "releaseDate": "2024-04-02",
                "rating": "8.4",
                "cast": "Ator A, Atriz B",
                "youtube_trailer": "https://www.youtube.com/watch?v=AbCdEfGhIjK",
                "backdrop_path": ["https://image.tmdb.org/t/p/w780/bg.jpg"],
                "cover": "https://image.tmdb.org/t/p/w400/cv.jpg",
            },
            "episodes": {
                "1": [
                    {
                        "id": "7702",
                        "season": 1,
                        "episode_num": 1,
                        "container_extension": "mp4",
                        "title": "Dungeon Hero - S01E01 - Primeiro Passo",
                        "info": {
                            "plot": "Sinopse do episódio 1.",
                            "duration_secs": 1440,
                            "duration": "00:24:00",
                            "rating": 8.0,
                            "releaseDate": "2024-04-02",
                            "movie_image": "https://image.tmdb.org/t/p/w400/ep1.jpg",
                        },
                    }
                ]
            },
        }
        vod_payload = {
            "info": {
                "name": "+ Filme Teste (2025)",
                "plot": "Sinopse do filme em português.",
                "genre": "Ação / Ficção",
                "releasedate": "2025-07-10",
                "rating": "7.6",
                "duration_secs": 6120,
                "duration": "01:42:00",
                "cast": "Ator X, Atriz Y",
                "director": "Diretor Z",
                "youtube_trailer": "ZxYxWvUtSrQ",
                "backdrop": "https://image.tmdb.org/t/p/w780/movbg.jpg",
            },
            "movie_data": {"added": "1700000000"},
        }

        calls = []

        def _fake_urlopen(req, timeout=8.0):
            full_u = req.full_url if hasattr(req, "full_url") else str(req)
            calls.append(full_u)
            if "get_series_info" in full_u and "series_id=7701" in full_u:
                return _fake_json_resp(series_payload)
            if "get_vod_info" in full_u and "vod_id=8801" in full_u:
                return _fake_json_resp(vod_payload)
            raise OSError("unexpected")

        with mock.patch("core.xtream_series.safe_urlopen", side_effect=_fake_urlopen):
            res_exp = xtream_series.expand_stub_url(stub_ep_url, path=self.db_path)
            self.assertTrue(res_exp and res_exp["expanded"])

        # Series list & episode list carry enriched TMDB/Xtream metadata.
        shows = catalog_db.list_series(
            category="Séries | AnimesPLUS", year="2024", path=self.db_path
        )
        self.assertEqual(shows["total"], 1)
        self.assertEqual(shows["shows"][0].get("year"), 2024)
        self.assertEqual(shows["shows"][0].get("rating"), 8.4)
        self.assertEqual(shows["shows"][0].get("trailerId"), "AbCdEfGhIjK")

        eps = catalog_db.list_channels(
            category="Séries | AnimesPLUS", query="Dungeon Hero", path=self.db_path
        )["channels"]
        self.assertEqual(len(eps), 1)
        self.assertEqual(eps[0].get("duration"), "24m")
        self.assertEqual(eps[0].get("year"), 2024)
        self.assertEqual(eps[0].get("plot"), "Sinopse do episódio 1.")
        self.assertEqual(eps[0].get("tmdbGenre"), "Animação / Fantasia")

        # HTTP /api/iptv/details for VOD fetches get_vod_info once and caches it.
        vod_id = catalog_db.list_channels(category="FILMES / AÇÃO", path=self.db_path)["channels"][0]["id"]
        with mock.patch.dict(os.environ, {"CATALOG_DB": str(self.db_path), "CACHE_DIR": self._tmp.name}):
            with mock.patch("routes.iptv._catalog_enabled", return_value=True), \
                 mock.patch("core.access.has_active_admin", return_value=False), \
                 mock.patch("core.xtream_series.safe_urlopen", side_effect=_fake_urlopen):
                with app.test_client() as client:
                    rd1 = client.get(
                        f"/api/iptv/details?id={vod_id}&kind=movie",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(rd1.status_code, 200)
                    jd1 = rd1.get_json()
                    self.assertTrue(jd1["found"])
                    self.assertEqual(jd1["duration"], "1h42m")
                    self.assertEqual(jd1["trailerId"], "ZxYxWvUtSrQ")
                    self.assertEqual(jd1["tmdbGenre"], "Ação / Ficção")
                    self.assertEqual(jd1["director"], "Diretor Z")

                    # Repeat request hits SQLite rich_meta cache (no second get_vod_info call).
                    vod_calls_before = sum(1 for c in calls if "get_vod_info" in c)
                    rd2 = client.get(
                        f"/api/iptv/details?id={vod_id}&kind=movie",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(rd2.status_code, 200)
                    vod_calls_after = sum(1 for c in calls if "get_vod_info" in c)
                    self.assertEqual(vod_calls_before, vod_calls_after)

                    rs = client.get(
                        "/api/iptv/series?cat=Séries%20|%20AnimesPLUS&genre=AnimesPLUS&year=2024",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(rs.status_code, 200)
                    self.assertEqual(rs.get_json()["total"], 1)

                    rf_animes = client.get(
                        "/api/iptv/filters?genre=AnimesPLUS&facet=year",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(rf_animes.status_code, 200)
                    self.assertEqual(rf_animes.get_json()["years"], {"2024": 1})

                    rf_acao = client.get(
                        "/api/iptv/filters?genre=Ação&facet=year",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(rf_acao.status_code, 200)
                    self.assertEqual(rf_acao.get_json()["years"], {"2025": 1})

    def test_youtube_trailer_preview_cache_and_endpoint(self):
        import importlib
        cm_mod = importlib.import_module("core.cast_manager")
        from server import app

        cm_mod._YT_PREVIEW_CACHE.clear()
        self.assertIsNone(cm_mod.get_youtube_preview_streams("invalid!"))

        extract_calls = []

        class _FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, url, download=False):
                extract_calls.append(url)
                return {
                    "id": "vUPwttNOiZQ",
                    "title": "Hidden Dungeon Trailer",
                    "duration": 95,
                    "thumbnail": "https://img.example/t.jpg",
                    "uploader": "AnimeChannel",
                    "requested_formats": [
                        {"url": "https://cdn.example/v.mp4", "vcodec": "avc1.4d401f"},
                        {"url": "https://cdn.example/a.m4a", "acodec": "mp4a.40.2"},
                    ],
                }

        fake_ytdlp = mock.MagicMock()
        fake_ytdlp.YoutubeDL.side_effect = lambda opts: _FakeYDL(opts)

        with mock.patch.dict(sys.modules, {"yt_dlp": fake_ytdlp}):
            r1 = cm_mod.get_youtube_preview_streams("vUPwttNOiZQ")
            r2 = cm_mod.extract_youtube_media("https://www.youtube.com/watch?v=vUPwttNOiZQ", "video")
        self.assertIsNotNone(r1)
        self.assertEqual(r1["inputs"], ["https://cdn.example/v.mp4", "https://cdn.example/a.m4a"])
        self.assertEqual(r2["direct_v_url"], "https://cdn.example/v.mp4")
        # Second call hits _YT_PREVIEW_CACHE cleanly.
        self.assertEqual(len(extract_calls), 1)

        fake_proc = mock.MagicMock()
        fake_proc.stdout = io.BytesIO(b"\x00\x00\x00\x18ftypmp42")
        fake_proc.poll.return_value = None

        with mock.patch.dict(os.environ, {"CATALOG_DB": str(self.db_path), "CACHE_DIR": self._tmp.name}):
            with mock.patch("core.access.has_active_admin", return_value=False), \
                 mock.patch("subprocess.Popen", return_value=fake_proc):
                with app.test_client() as client:
                    bad_req = client.get("/api/youtube/preview.mp4?v=bad", base_url="http://192.168.100.73:7833")
                    self.assertEqual(bad_req.status_code, 400)

                    ok_req = client.get("/api/youtube/preview.mp4?v=vUPwttNOiZQ", base_url="http://192.168.100.73:7833")
                    self.assertEqual(ok_req.status_code, 200)
                    self.assertEqual(ok_req.mimetype, "video/mp4")
                    self.assertEqual(ok_req.data, b"\x00\x00\x00\x18ftypmp42")
        # Preview route must leave CastManager idle (zero queue/playback side effects).
        self.assertEqual(cm_mod.cast_manager.status, "idle")

    def test_category_scoped_facets_and_filters(self):
        from server import app

        scoped_db = Path(self._tmp.name) / "scoped.db"
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Filmes | Ação",Filme Novo [L] (2025) 4K',
            "http://ok2.example.org/movie/u/p/101.mp4",
            '#EXTINF:-1 group-title="Filmes | Ação",Filme Classico (2021) HEVC',
            "http://ok2.example.org/movie/u/p/102.mp4",
            '#EXTINF:-1 group-title="Filmes | Comédia",Comedia Antiga (2019) 1080p',
            "http://ok2.example.org/movie/u/p/201.mp4",
            '#EXTINF:-1 group-title="Séries | Netflix",Show Leg (2024) [L] S01E01',
            "http://ok2.example.org/series/u/p/301.mp4",
            '#EXTINF:-1 group-title="Séries | Netflix",Show Dub (2022) S01E01',
            "http://ok2.example.org/series/u/p/302.mp4",
        ])
        catalog_db.import_text(m3u, label="Scoped", source_key="test:scoped", path=scoped_db)

        with mock.patch.dict(os.environ, {"CATALOG_DB": str(scoped_db), "CACHE_DIR": self._tmp.name}):
            with mock.patch("core.access.has_active_admin", return_value=False):
                with app.test_client() as client:
                    f_acao = client.get(
                        "/api/iptv/filters?cat=Filmes%20%7C%20A%C3%A7%C3%A3o",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(f_acao.status_code, 200)
                    d_acao = f_acao.get_json()
                    self.assertEqual(d_acao["years"], {"2025": 1, "2021": 1})
                    self.assertNotIn("2019", d_acao["years"])
                    self.assertEqual(d_acao["media_types"], {"movie": 2})
                    self.assertEqual(d_acao["audio"], {"leg": 1})
                    self.assertEqual(d_acao["codecs"], {"hevc": 1})
                    self.assertEqual(d_acao["qualities"].get("4K"), 1)

                    f_leg_yr = client.get(
                        "/api/iptv/filters?cat=Filmes%20%7C%20A%C3%A7%C3%A3o&audio=leg&facet=year",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(f_leg_yr.status_code, 200)
                    self.assertEqual(f_leg_yr.get_json()["years"], {"2025": 1})

                    ch_2025 = client.get(
                        "/api/iptv/channels?cat=Filmes%20%7C%20A%C3%A7%C3%A3o&year=2025",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(ch_2025.status_code, 200)
                    self.assertEqual(len(ch_2025.get_json()["channels"]), 1)

                    sr_leg = client.get(
                        "/api/iptv/series?cat=S%C3%A9ries%20%7C%20Netflix&audio=leg",
                        base_url="http://192.168.100.73:7833",
                    )
                    self.assertEqual(sr_leg.status_code, 200)
                    shows = sr_leg.get_json()["shows"]
                    self.assertEqual([s["title"] for s in shows], ["Show Leg [L]"])
        self.assertEqual(
            catalog_db.classify_kind("Drama", "Filme Sem Ext", "http://ex.test/movie/u/p/123."),
            "vod",
        )
        self.assertEqual(
            catalog_db.classify_kind("Canais", "Globo HD", "http://ex.test/live/u/p/123.ts"),
            "live",
        )

    def test_infer_category_from_name_for_ungrouped_m3u_entries(self):
        m3u = (
            "#EXTM3U\n"
            '#EXTINF:-1 tvg-logo="http://img.test/hbo.png",HBO 2 FHD\n'
            "http://live.example.com/hbo2.ts\n"
            '#EXTINF:-1,DISCOVERY CHANNEL HD\n'
            "http://live.example.com/disc.ts\n"
            '#EXTINF:-1,Animes 24hrs\n'
            "http://live.example.com/animes.ts\n"
            '#EXTINF:-1,E! HD\n'
            "http://live.example.com/e.ts\n"
            '#EXTINF:-1,Canal Independente Local\n'
            "http://live.example.com/local.ts\n"
            '#EXTINF:-1 group-title="Meu Grupo",HBO Explícito\n'
            "http://live.example.com/hbo_exp.ts\n"
        )
        entries = list(
            catalog_db.iter_m3u_entries(
                [line.encode("utf-8") + b"\n" for line in m3u.splitlines()],
                source_name="Brabus Fonte",
            )
        )
        by_name = {e["name"]: e["group"] for e in entries}
        self.assertEqual(by_name["HBO 2 FHD"], "HBO")
        self.assertEqual(by_name["DISCOVERY CHANNEL HD"], "DISCOVERY")
        self.assertEqual(by_name["Animes 24hrs"], "Canais Desenhos 24h")
        self.assertEqual(by_name["E! HD"], "Entretenimento")
        self.assertEqual(by_name["Canal Independente Local"], "Brabus Fonte")
        self.assertEqual(by_name["HBO Explícito"], "Meu Grupo")

    def test_anime_meta_enrichment_subgenre_rating_filter_sort_and_preview_no_iptv_load(self):
        from pathlib import Path
        from core import anime_meta
        from server import app

        anime_db = Path(self._tmp.name) / "anime_filters.db"
        m3u = (
            "#EXTM3U\n"
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Dungeon Meshi S01E01\n'
            "http://iptv.example.com/series/u/p/101.mp4\n"
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Dungeon Meshi S01E02\n'
            "http://iptv.example.com/series/u/p/102.mp4\n"
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Horimiya S01E01\n'
            "http://iptv.example.com/series/u/p/201.mp4\n"
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Low Rated Show S01E01\n'
            "http://iptv.example.com/series/u/p/301.mp4\n"
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- GOBLIN SLAYER\n'
            "http://iptv.example.com/series/u/p/555.mp4\n"
        )
        catalog_db.import_text(m3u, label="AnimeTest", source_key="test:anime", path=anime_db)
        # Existing PT-BR synopsis must not be overwritten when AniList adds episodes_count.
        catalog_db.upsert_rich_meta_batch(
            [{
                "key": catalog_db.rich_meta_show_key("Dungeon Meshi"),
                "kind": "series_info",
                "title": "Dungeon Meshi",
                "plot": "Sinopse PT original preservada.",
                "genre": "",
                "year": 0,
                "rating": 0,
            }],
            path=anime_db,
        )

        fake_media = {
            "Dungeon Meshi": {
                "id": 153518,
                "title": {"english": "Delicious in Dungeon", "romaji": "Dungeon Meshi"},
                "averageScore": 85,
                "seasonYear": 2024,
                "episodes": 24,
                "genres": ["Adventure", "Comedy", "Fantasy"],
                "tags": [{"name": "Dungeon", "rank": 92}],
                "description": "Adventurers cook monsters inside a dungeon.",
                "trailer": {"id": "RtpYObV4c1Y", "site": "youtube"},
                "bannerImage": "https://img.anilist.test/dm.jpg",
                "coverImage": {"large": "https://img.anilist.test/dm_c.jpg"},
            },
            "Horimiya": {
                "id": 124080,
                "title": {"english": "Horimiya", "romaji": "Horimiya"},
                "averageScore": 82,
                "seasonYear": 2021,
                "episodes": 13,
                "genres": ["Comedy", "Drama", "Romance"],
                "tags": [{"name": "School", "rank": 88}],
                "description": "Secret personalities at high school.",
                "trailer": {"id": "abc12345678", "site": "youtube"},
                "bannerImage": "",
                "coverImage": {"large": "https://img.anilist.test/h.jpg"},
            },
            "Low Rated Show": {
                "id": 999,
                "title": {"english": "Low Rated Show", "romaji": "Low Rated Show"},
                "averageScore": 52,
                "seasonYear": 2019,
                "episodes": 12,
                "genres": ["Action", "Adventure"],
                "tags": [{"name": "Dungeon", "rank": 70}],
                "description": "Generic low score dungeon crawler.",
                "trailer": None,
                "bannerImage": "",
                "coverImage": {"large": "https://img.anilist.test/low.jpg"},
            },
            "GOBLIN SLAYER": {
                "id": 101165,
                "title": {"english": "GOBLIN SLAYER", "romaji": "Goblin Slayer"},
                "averageScore": 71,
                "seasonYear": 2018,
                "episodes": 12,
                "genres": ["Action", "Adventure", "Fantasy"],
                "tags": [{"name": "Dark Fantasy", "rank": 80}],
                "description": "Slaying goblins in caves.",
                "trailer": None,
                "bannerImage": "",
                "coverImage": {"large": "https://img.anilist.test/gs.jpg"},
            },
        }

        def _fake_anilist_page(queries, timeout=8.0):
            return [fake_media.get(q) for q in queries]

        with mock.patch.dict(os.environ, {"CATALOG_DB": str(anime_db), "CACHE_DIR": self._tmp.name}):
            with mock.patch("core.access.has_active_admin", return_value=False):
                with mock.patch("core.anime_meta._query_anilist_page_batch", side_effect=_fake_anilist_page), \
                     mock.patch("core.anime_meta._translate_batch", side_effect=lambda txts, **kw: [f"PT:{t}" for t in txts]):
                    written = anime_meta._persist_batch(
                        ["Dungeon Meshi", "Horimiya", "Low Rated Show"],
                        path=anime_db,
                    )
                    self.assertEqual(written, 3)

                    # Existing PT-BR synopsis preserved while missing fields were enriched.
                    dm_meta = catalog_db.get_rich_meta_map(
                        [catalog_db.rich_meta_show_key("Dungeon Meshi")], path=anime_db
                    )[catalog_db.rich_meta_show_key("Dungeon Meshi")]
                    self.assertEqual(dm_meta["plot"], "Sinopse PT original preservada.")
                    self.assertEqual(dm_meta["rating"], 8.5)
                    self.assertEqual(dm_meta["episodesCount"], 24)
                    self.assertIn("Dungeon", dm_meta["tmdbGenre"])
                    self.assertIn("Aventura", dm_meta["tmdbGenre"])

                    with app.test_client() as client:
                        # Sub-genres & ratings buckets surfaced cleanly for category picker
                        rf = client.get(
                            "/api/iptv/filters?cat=S%C3%89RIES%20/%20CRUNCHOROLL",
                            base_url="http://192.168.100.73:7833",
                        ).get_json()
                        self.assertIn("Dungeon", rf["genres"])
                        self.assertIn("Aventura", rf["genres"])
                        self.assertEqual(rf["ratings"].get("8+"), 2)

                        # Filter by Dungeon + rating >= 7.0 sorts highest stars first
                        rs = client.get(
                            "/api/iptv/series?cat=S%C3%89RIES%20/%20CRUNCHOROLL&genre=Dungeon&min_rating=7&sort=rating",
                            base_url="http://192.168.100.73:7833",
                        ).get_json()
                        self.assertEqual([s["title"] for s in rs["shows"]], ["Dungeon Meshi"])
                        self.assertEqual(rs["shows"][0]["episodesCount"], 24)

                        # Sort by rating across all shows in category
                        rs_all = client.get(
                            "/api/iptv/series?cat=S%C3%89RIES%20/%20CRUNCHOROLL&sort=rating",
                            base_url="http://192.168.100.73:7833",
                        ).get_json()
                        self.assertEqual(
                            [s["title"] for s in rs_all["shows"]],
                            ["Dungeon Meshi", "Horimiya", "Low Rated Show"],
                        )

                        # preview=1 on stubbed AnimesPLUS fills via AniList with ZERO IPTV calls
                        with mock.patch("core.xtream_series.safe_urlopen", side_effect=AssertionError("Must not hit IPTV on preview=1")):
                            rd = client.get(
                                "/api/iptv/details?kind=series&show=-%20GOBLIN%20SLAYER&cat=S%C3%A9ries%20|%20AnimesPLUS&preview=1",
                                base_url="http://192.168.100.73:7833",
                            ).get_json()
                        self.assertTrue(rd["found"])
                        self.assertEqual(rd["rating"], 7.1)
                        self.assertEqual(rd["episodesCount"], 12)
                        self.assertTrue(rd["plot"].startswith("PT:"))

    def test_find_next_series_episode_skips_dead_hosts(self):
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Solo Leveling S01E01',
            "http://alive.example.org/series/u/p/1.mp4",
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Solo Leveling S01E02',
            "http://dead.example.org/series/u/p/2.mp4",
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Solo Leveling S01E02',
            "http://alive.example.org/series/u/p/20.mp4",
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",Solo Leveling S01E03',
            "http://alive.example.org/series/u/p/3.mp4",
        ])
        catalog_db.import_text(m3u, label="Test", source_key="test:next", path=self.db_path)
        catalog_db.mark_vod_host_health(
            "dead.example.org", status="bad", fail_count=5, scope="series", path=self.db_path
        )

        nxt = catalog_db.find_next_series_episode(
            "Solo Leveling", "Solo Leveling S01E01", path=self.db_path
        )
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt["name"], "Solo Leveling S01E02")
        self.assertIn("alive.example.org", nxt["url"])

        nxt3 = catalog_db.find_next_series_episode(
            "Solo Leveling", "Solo Leveling S01E02", path=self.db_path
        )
        self.assertIsNotNone(nxt3)
        self.assertEqual(nxt3["name"], "Solo Leveling S01E03")

    def test_find_next_series_episode_prefers_current_provider_and_matches_punctuation(self):
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- My Hero Academia: Vigilantes S01E07 - Verdade',
            "http://dorencdn.online:80/series/u/p/5450185.mp4",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- My Hero Academia: Vigilantes S01E08 - Major',
            "http://dorencdn.online:80/series/u/p/5450186.mp4",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",My Hero Academia Vigilantes S01E08',
            "http://dbonline.tech-cdn.top:80/series/u/p/39280.mp4",
            '#EXTINF:-1 group-title="SÉRIES / CRUNCHOROLL",My Hero Academia Vigilantes S01E08',
            "http://feliznatalxp.live:80/series/u/p/3395264.mp4",
        ])
        catalog_db.import_text(m3u, label="MirrorsNext", source_key="test:mirrors_next", path=self.db_path)

        # Staying on dorencdn returns dorencdn S01E08
        nxt_d = catalog_db.find_next_series_episode(
            "- My Hero Academia: Vigilantes",
            "- My Hero Academia: Vigilantes S01E07 - Verdade",
            path=self.db_path,
            preferred_group="Séries | AnimesPLUS",
            preferred_url="http://dorencdn.online:80/series/u/p/5450185.mp4",
        )
        self.assertIsNotNone(nxt_d)
        self.assertIn("dorencdn.online", nxt_d["url"])

        # Staying on feliznatalxp returns feliznatalxp S01E08 (not jumping back to dbonline/dorencdn!)
        nxt_f = catalog_db.find_next_series_episode(
            "My Hero Academia Vigilantes",
            "My Hero Academia Vigilantes S01E07",
            path=self.db_path,
            preferred_group="SÉRIES / CRUNCHOROLL",
            preferred_url="http://feliznatalxp.live:80/series/u/p/3395263.mp4",
        )
        self.assertIsNotNone(nxt_f)
        self.assertIn("feliznatalxp.live", nxt_f["url"])

    def test_find_item_mirrors_and_api_endpoint(self):
        import base64
        from flask import Flask
        from routes.iptv import iptv_bp

        self.assertEqual(catalog_db.provider_label("http://dorencdn.online:80/series/u/p/1.mp4"), "dorencdn")
        self.assertEqual(catalog_db.provider_label("http://dbonline.tech-cdn.top:80/series/u/p/2.mp4"), "dbonline")
        self.assertEqual(catalog_db.provider_label("https://cdn.jmvstream.com/live/ch.m3u8"), "jmvstream")
        self.assertEqual(catalog_db.provider_label("http://live.lixe.net/live/u/p/3.ts"), "lixe")
        self.assertEqual(catalog_db.provider_label("http://186.219.52.187/live.m3u8"), "186.219.52.187")

        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- My Hero Academia: Vigilantes S01E02 - Take off',
            "http://dorencdn.online:80/series/u/p/5464753.mp4",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- My Hero Academia: Vigilantes S01E02 - Take off',
            "http://dorencdn.online:80/series/u/p/5464999.mp4",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",My Hero Academia Vigilantes S01E02',
            "http://dbonline.tech-cdn.top:80/series/u/p/39272.mp4",
            '#EXTINF:-1 group-title="SÉRIES / LEGENDADAS",My Hero Academia: Vigilantes [L] S01E02',
            "http://encontreaquix.org:80/series/u/p/2886621.mp4",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",My Hero Academia Vigilantes S01E01',
            "http://dbonline.tech-cdn.top:80/series/u/p/39271.mp4",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",My Hero Academia S01E02',
            "http://dbonline.tech-cdn.top:80/series/u/p/10002.mp4",
            '#EXTINF:-1 group-title="SÉRIES | MORTA",My Hero Academia Vigilantes S01E02',
            "http://dead.example.org/series/u/p/999.mp4",
            '#EXTINF:-1 group-title="Canais HBO",HBO HD',
            "http://dorencdn.online:80/live/u/p/10.ts",
            '#EXTINF:-1 group-title="Canais Filmes",HBO FHD',
            "http://live.lixe.net/live/u/p/20.ts",
            '#EXTINF:-1 group-title="Canais Filmes",HBO 2 FHD',
            "http://live.lixe.net/live/u/p/21.ts",
        ])
        mirror_db = Path(self._tmp.name) / "mirrors.db"
        catalog_db.import_text(m3u, label="Mirrors", source_key="test:mirrors", path=mirror_db)
        catalog_db.mark_vod_host_health(
            "dead.example.org", status="bad", fail_count=5, scope="series", path=mirror_db
        )

        cur_url = "http://dorencdn.online:80/series/u/p/5464753.mp4"
        mirrors = catalog_db.find_item_mirrors(
            "- My Hero Academia: Vigilantes S01E02 - Take off",
            url=cur_url,
            kind="vod",
            path=mirror_db,
        )
        provs = [m["provider"] for m in mirrors]
        self.assertEqual(provs, ["dorencdn", "dbonline", "encontreaquix"])
        self.assertTrue(mirrors[0]["isCurrent"])
        self.assertEqual(mirrors[0]["url"], cur_url)
        self.assertEqual(mirrors[1]["group"], "SÉRIES | CRUNCHYROLL")
        self.assertFalse(any("39271" in m["url"] or "10002" in m["url"] for m in mirrors))

        live_mirrors = catalog_db.find_item_mirrors(
            "HBO HD",
            url="http://dorencdn.online:80/live/u/p/10.ts",
            kind="live",
            path=mirror_db,
        )
        self.assertEqual([m["provider"] for m in live_mirrors], ["dorencdn", "lixe"])
        self.assertFalse(any("HBO 2" in m["name"] for m in live_mirrors))

        app = Flask(__name__)
        app.register_blueprint(iptv_bp, url_prefix="/api/iptv")
        b64 = base64.b64encode(cur_url.encode("utf-8")).decode("ascii")
        with mock.patch.dict(os.environ, {"CATALOG_DB": str(mirror_db), "CACHE_DIR": self._tmp.name}):
            with app.test_client() as client:
                res = client.get(
                    f"/api/iptv/mirrors?title=-%20My%20Hero%20Academia:%20Vigilantes%20S01E02%20-%20Take%20off&b64={b64}&kind=vod",
                    base_url="http://192.168.100.73:7833",
                ).get_json()
        self.assertEqual(res["total"], 3)
        self.assertEqual(res["currentProvider"], "dorencdn")
        self.assertEqual([m["provider"] for m in res["mirrors"]], ["dorencdn", "dbonline", "encontreaquix"])

    def test_find_item_mirrors_matches_movies_with_year_and_prefix(self):
        movie_db = Path(self._tmp.name) / "movie_mirrors.db"
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Coletâneas Matrix",- Animatrix (2003)',
            "http://dorencdn.online:80/movie/u/p/5555632.mp4",
            '#EXTINF:-1 group-title="FILMES / ANIMAÇÃO",Animatrix',
            "http://encontreaquix.org:80/movie/u/p/2773974.mp4",
            '#EXTINF:-1 group-title="FILMES | Animação",Animatrix',
            "http://dbonline.tech-cdn.top:80/movie/u/p/8649.mp4",
            '#EXTINF:-1 group-title="FILMES / ANIMAÇÃO",Animatrix',
            "http://feliznatalxp.live:80/movie/u/p/2773974.mp4",
        ])
        catalog_db.import_text(m3u, label="Movies", source_key="test:movies", path=movie_db)

        m_from_plain = catalog_db.find_item_mirrors(
            "Animatrix",
            url="http://feliznatalxp.live:80/movie/u/p/2773974.mp4",
            kind="vod",
            path=movie_db,
        )
        self.assertEqual(len(m_from_plain), 4)

        # Switching TO the year-tagged mirror must still return all 4 servers!
        m_from_year = catalog_db.find_item_mirrors(
            "- Animatrix (2003)",
            url="http://dorencdn.online:80/movie/u/p/5555632.mp4",
            kind="vod",
            path=movie_db,
        )
        self.assertEqual(len(m_from_year), 4)
        self.assertEqual({m["provider"] for m in m_from_year}, {"dorencdn", "encontreaquix", "dbonline", "feliznatalxp"})

    def test_search_channels_fuzzy_tolerates_minor_typos(self):
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",My Hero Academia S01E01',
            "http://ok.example.org/series/u/p/1.mp4",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- My Hero Academia: Vigilantes S01E01',
            "http://ok.example.org/series/u/p/2.mp4",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",Boku no Hero Academia S01E01',
            "http://ok.example.org/series/u/p/3.mp4",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",Dungeon Meshi S01E01',
            "http://ok.example.org/series/u/p/4.mp4",
            '#EXTINF:-1 group-title="Infantil",My Little Pony S01E01',
            "http://ok.example.org/series/u/p/5.mp4",
            '#EXTINF:-1 group-title="Filmes | Ação",The Last Action Hero',
            "http://ok.example.org/movie/u/p/6.mp4",
        ])
        fuzzy_db = Path(self._tmp.name) / "fuzzy.db"
        catalog_db.import_text(m3u, label="Fuzzy", source_key="test:fuzzy", path=fuzzy_db)

        r1 = catalog_db.list_channels(query="my hero academy", limit=20, path=fuzzy_db)
        names1 = [c["name"] for c in r1["channels"]]
        self.assertIn("My Hero Academia S01E01", names1)
        self.assertIn("- My Hero Academia: Vigilantes S01E01", names1)
        self.assertNotIn("My Little Pony S01E01", names1)
        self.assertNotIn("The Last Action Hero", names1)

        r2 = catalog_db.list_channels(query="hero academy", limit=20, path=fuzzy_db)
        names2 = [c["name"] for c in r2["channels"]]
        self.assertIn("My Hero Academia S01E01", names2)
        self.assertIn("Boku no Hero Academia S01E01", names2)

        r3 = catalog_db.list_channels(query="dunfeon", limit=20, path=fuzzy_db)
        self.assertEqual([c["name"] for c in r3["channels"]], ["Dungeon Meshi S01E01"])

    def test_fresh_install_creates_catalog_from_zero_via_playlist_and_sync(self):
        from flask import Flask
        from routes import iptv as iptv_route
        from core import playlist_sync

        fresh_root = Path(self._tmp.name) / "fresh_zenfone"
        playlists_dir = fresh_root / "playlists"
        cache_dir = fresh_root / "cache"
        fresh_db = cache_dir / "catalog.db"
        playlists_dir.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)

        # Fresh environment has NO catalog.db at all yet!
        self.assertFalse(fresh_db.exists())

        m3u_srv1 = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries | AnimesPLUS",- DanDaDan S01E02 - Isso é um Alien',
            "http://alpha.vod.test/series/u/p/2.mp4",
        ])
        m3u_srv2 = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="SÉRIES | CRUNCHYROLL",DanDaDan S01E02',
            "http://beta.vod.test/series/u/p/200.mp4",
        ])

        app = Flask(__name__)
        app.register_blueprint(iptv_route.iptv_bp, url_prefix="/api/iptv")

        orig_pdir = iptv_route.PLAYLISTS_DIR
        orig_cdir = iptv_route.CACHE_DIR
        orig_sfile = iptv_route.SOURCES_FILE
        try:
            iptv_route.PLAYLISTS_DIR = playlists_dir
            iptv_route.CACHE_DIR = playlists_dir / "_cache"
            iptv_route.SOURCES_FILE = playlists_dir / "sources.json"

            with mock.patch.dict(
                os.environ,
                {
                    "CATALOG_DB": str(fresh_db),
                    "CACHE_DIR": str(cache_dir),
                    "PLAYLISTS_DIR": str(playlists_dir),
                    "IPTV_CATALOG_DB": "1",
                    "DISABLE_BG_TASKS": "1",
                },
            ):
                # 1) Adding first remote M3U when catalog.db doesn't exist yet MUST create catalog.db!
                def _fake_import_url(url, *args, **kwargs):
                    txt = m3u_srv1 if "srv1" in url else m3u_srv2
                    return catalog_db.import_text(
                        txt,
                        label="Test",
                        source_key=catalog_db.source_key_for_url(url),
                        source_url=url,
                        path=fresh_db,
                    )

                with mock.patch.object(catalog_db, "import_url", side_effect=_fake_import_url):
                    with app.test_client() as client:
                        res1 = client.post(
                            "/api/iptv/playlist",
                            json={"name": "Lista 1", "url": "http://list1.example.com/srv1.m3u"},
                            base_url="http://192.168.100.73:7833",
                        ).get_json()
                        self.assertTrue(res1["ok"])
                        self.assertEqual(res1["channels_found"], 1)
                        self.assertTrue(catalog_db.catalog_ready(fresh_db))

                        # 2) Syncing GitHub list into an empty/second source also streams into catalog.db from zero!
                        (cache_dir / "playlist_sync.json").write_text(
                            json.dumps({"iptv_org_enabled": False, "auto_sync_enabled": False, "entries": {}}),
                            encoding="utf-8",
                        )
                        iptv_route.SOURCES_FILE.write_text(
                            json.dumps([{"name": "GH", "url": "https://raw.githubusercontent.com/u/r/main/srv2.m3u"}]),
                            encoding="utf-8",
                        )
                        sync_calls = []

                        def _sync_import(url, *a, **kw):
                            sync_calls.append(url)
                            return catalog_db.import_text(
                                m3u_srv2,
                                label="GH",
                                source_key=catalog_db.source_key_for_url(url),
                                source_url=url,
                                path=fresh_db,
                            )

                        orig_cache_cfg = playlist_sync.CACHE_DIR
                        playlist_sync.CACHE_DIR = cache_dir
                        try:
                            with mock.patch.object(catalog_db, "import_url", side_effect=_sync_import), \
                                 mock.patch.object(playlist_sync, "_fetch_latest_commit", return_value=("ok", {"sha": "abc123", "date": "", "message": ""}, "etag1")), \
                                 mock.patch.object(playlist_sync, "_fetch_raw_etag", return_value="retag1"):
                                st1 = playlist_sync.sync_playlists_now(force_download=False)
                                self.assertEqual(len(sync_calls), 1)
                                self.assertFalse(any(e["last_status"] == "error" for e in st1["entries"]))

                            # Subsequent 304 unchanged sync MUST NOT re-download just because _cache/*.m3u is absent!
                            sync_calls.clear()
                            with mock.patch.object(catalog_db, "import_url", side_effect=_sync_import), \
                                 mock.patch.object(playlist_sync, "_fetch_latest_commit", return_value=("unchanged", None, "etag1")):
                                playlist_sync.sync_playlists_now(force_download=False)
                                self.assertEqual(sync_calls, [])
                        finally:
                            playlist_sync.CACHE_DIR = orig_cache_cfg

                        # 3) _bootstrap_catalog_if_empty also seeds local .m3u files from scratch!
                        local_db = fresh_root / "boot" / "catalog.db"
                        boot_pdir = fresh_root / "boot_playlists"
                        boot_pdir.mkdir(parents=True, exist_ok=True)
                        (boot_pdir / "br_gratis.m3u").write_text(m3u_srv1, encoding="utf-8")
                        iptv_route.PLAYLISTS_DIR = boot_pdir
                        iptv_route.SOURCES_FILE = boot_pdir / "sources.json"
                        with mock.patch.dict(os.environ, {"CATALOG_DB": str(local_db), "DISABLE_BG_TASKS": "1"}):
                            with mock.patch.object(iptv_route, "start_sync_background") as mock_sync_bg:
                                iptv_route._bootstrap_catalog_if_empty()
                                self.assertTrue(catalog_db.catalog_ready(local_db))
                                mock_sync_bg.assert_not_called()

                        # 4) Mirrors work across both newly added lists!
                        rm = client.get(
                            "/api/iptv/mirrors?title=-%20DanDaDan%20S01E02%20-%20Isso%20%C3%A9%20um%20Alien&kind=vod",
                            base_url="http://192.168.100.73:7833",
                        ).get_json()
                        self.assertEqual([m["provider"] for m in rm["mirrors"]], ["alpha", "beta"])

                        # /api/iptv/summary serves total & sources cleanly without scanning all channel rows
                        r_sum = client.get("/api/iptv/summary", base_url="http://192.168.100.73:7833")
                        self.assertEqual(r_sum.status_code, 200)
                        sdata = r_sum.get_json()
                        self.assertGreaterEqual(int(sdata.get("total") or 0), 2)
                        self.assertTrue(isinstance(sdata.get("sources"), list) and len(sdata["sources"]) >= 2)
        finally:
            iptv_route.PLAYLISTS_DIR = orig_pdir
            iptv_route.CACHE_DIR = orig_cdir
            iptv_route.SOURCES_FILE = orig_sfile

    def test_expand_stub_url_tolerates_database_locked_without_crashing(self):
        import sqlite3
        from core import catalog_db, xtream_series

        tmp_db = Path(tempfile.mkdtemp()) / "locked.db"
        m3u = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="Séries",Solo Leveling S01E01',
            "http://xt.lock.test/series/u1/p1/555.mp4",
        ])
        catalog_db.import_text(m3u, label="LockTest", source_key="test:lock", path=tmp_db)
        fake_eps = [{"season": 1, "episode": 1, "title": "S01E01", "url": "http://xt.lock.test/series/u1/p1/9001.mp4"}]
        with mock.patch("core.xtream_series.fetch_series_episodes", return_value=fake_eps), \
             mock.patch("core.catalog_db._batch_upsert", side_effect=sqlite3.OperationalError("database is locked")):
            res = xtream_series.expand_stub_url("http://xt.lock.test/series/u1/p1/555.mp4", path=tmp_db)
            self.assertIsNone(res)

    def test_duplicate_source_with_zero_owned_channels_not_reimported_and_sync_defers_while_viewing(self):
        from core import catalog_db, playlist_sync

        root = Path(self._tmp.name) / "dup_sync"
        pdir = root / "playlists"
        cdir = root / "cache"
        db_path = cdir / "catalog.db"
        pdir.mkdir(parents=True, exist_ok=True)
        cdir.mkdir(parents=True, exist_ok=True)

        m3u_dup = "\n".join([
            "#EXTM3U",
            '#EXTINF:-1 group-title="ESPORTES",ESPN HD',
            "http://dup.live.test/u/p/598913.ts",
        ])
        u1 = "https://raw.githubusercontent.com/Ramys/Iptv-Brasil-2026/master/CanaisBR01.m3u8"
        u2 = "https://raw.githubusercontent.com/Ramys/Iptv-Brasil-2026/master/Canais.m3u8"
        catalog_db.import_text(m3u_dup, label="RAMIC BR1", source_key=catalog_db.source_key_for_url(u1), source_url=u1, path=db_path)
        catalog_db.import_text(m3u_dup, label="RAMIC", source_key=catalog_db.source_key_for_url(u2), source_url=u2, path=db_path)

        # Second list owns 0 channels in `channels`, yet is cleanly synced in `sources`.
        self.assertFalse(catalog_db.source_has_active_channels(catalog_db.source_key_for_url(u2), path=db_path))
        self.assertTrue(catalog_db.source_is_synced(catalog_db.source_key_for_url(u2), path=db_path))

        (pdir / "sources.json").write_text(
            json.dumps([{"name": "RAMIC BR1", "url": u1}, {"name": "RAMIC", "url": u2}]),
            encoding="utf-8",
        )
        (cdir / "playlist_sync.json").write_text(
            json.dumps({
                "iptv_org_enabled": False,
                "auto_sync_enabled": True,
                "entries": {
                    f"source:{catalog_db.source_key_for_url(u1).split(':', 1)[1]}": {"sha": "s1", "etag": "e1", "raw_etag": "r1"},
                    f"source:{catalog_db.source_key_for_url(u2).split(':', 1)[1]}": {"sha": "s2", "etag": "e2", "raw_etag": "r2"},
                },
            }),
            encoding="utf-8",
        )

        orig_cache_cfg = playlist_sync.CACHE_DIR
        playlist_sync.CACHE_DIR = cdir
        try:
            with mock.patch.dict(os.environ, {"CATALOG_DB": str(db_path), "CACHE_DIR": str(cdir), "PLAYLISTS_DIR": str(pdir), "IPTV_CATALOG_DB": "1"}), \
                 mock.patch.object(catalog_db, "import_url") as mock_imp, \
                 mock.patch.object(playlist_sync, "_fetch_latest_commit", return_value=("unchanged", None, "e")) as mock_gh:
                # 1) Defer while viewer is active: never touches GitHub or imports.
                with mock.patch.object(playlist_sync, "_active_viewers_streaming", return_value=True):
                    playlist_sync.sync_playlists_now(force_download=False, defer_if_busy=True)
                mock_gh.assert_not_called()
                mock_imp.assert_not_called()

                # 2) Idle 304 unchanged check on shadowed duplicate source: MUST NOT re-import!
                with mock.patch.object(playlist_sync, "_active_viewers_streaming", return_value=False):
                    st = playlist_sync.sync_playlists_now(force_download=False, defer_if_busy=True)
                self.assertEqual(mock_gh.call_count, 2)
                mock_imp.assert_not_called()
                self.assertEqual(len(st["entries"]), 2)
        finally:
            playlist_sync.CACHE_DIR = orig_cache_cfg


if __name__ == "__main__":
    unittest.main()
