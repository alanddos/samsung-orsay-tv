"""Tests for per-device YouTube profiles, history and feed cache (stage 1.3)."""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

_TEST_ROOT = tempfile.mkdtemp(prefix="meutv_yt_profile_")
os.environ.setdefault("MEUTV_DISABLE_BACKGROUND", "1")
os.environ["MEUTV_DISABLE_BACKGROUND"] = "1"
os.environ["CACHE_DIR"] = _TEST_ROOT
os.environ["PLAYLISTS_DIR"] = os.path.join(_TEST_ROOT, "playlists")

from core import device_scope, yt_profile  # noqa: E402


class YtProfileDeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="case_", dir=_TEST_ROOT))
        os.environ["CACHE_DIR"] = str(self.tmp)
        os.environ["PLAYLISTS_DIR"] = str(self.tmp / "playlists")
        with device_scope._lock:
            device_scope._last_touch.clear()
        with yt_profile._lock:
            yt_profile._refreshing_devices.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_watch_profile_and_clear_are_isolated(self):
        yt_profile.record_watch(
            video_id="vidAAAA0001",
            title="Video A",
            channel="Canal A",
            channel_id="",
            device_id="web-a",
        )
        yt_profile.record_watch(
            video_id="vidBBBB0002",
            title="Video B",
            channel="Canal B",
            channel_id="",
            device_id="web-b",
        )

        prof_a = yt_profile.get_profile_summary("web-a")
        prof_b = yt_profile.get_profile_summary("web-b")
        prof_default = yt_profile.get_profile_summary("default")
        self.assertEqual(prof_a["watched_count"], 1)
        self.assertEqual([c["name"] for c in prof_a["channels"]], ["Canal A"])
        self.assertEqual(prof_b["watched_count"], 1)
        self.assertEqual([c["name"] for c in prof_b["channels"]], ["Canal B"])
        self.assertEqual(prof_default["channels"], [])
        self.assertEqual(prof_default["watched_count"], 0)

        self.assertEqual(yt_profile.get_watched_id_set("web-a"), {"vidAAAA0001"})
        self.assertEqual(yt_profile.get_watched_id_set("web-b"), {"vidBBBB0002"})
        self.assertEqual(yt_profile.get_watched_id_set("default"), set())

        self.assertTrue((self.tmp / "devices" / "web-a" / "yt_profile.json").is_file())
        self.assertTrue((self.tmp / "devices" / "web-b" / "yt_profile.json").is_file())
        self.assertFalse((self.tmp / "yt_profile.json").exists())

        yt_profile.record_watch(video_id="vidDEF00003", channel="Canal Default")
        self.assertTrue((self.tmp / "yt_profile.json").is_file())
        self.assertEqual(yt_profile.get_watched_id_set("default"), {"vidDEF00003"})

        cleared = yt_profile.clear_profile("web-a")
        self.assertEqual(cleared["channels"], [])
        self.assertEqual(cleared["watched_count"], 0)
        self.assertEqual(yt_profile.get_profile_summary("web-b")["watched_count"], 1)
        self.assertEqual(yt_profile.get_watched_id_set("default"), {"vidDEF00003"})

    def test_feed_refresh_and_cache_are_isolated(self):
        calls = {"n": 0}

        def fake_search(query, limit):
            calls["n"] += 1
            vid = f"v{calls['n']:010d}"
            return [{
                "videoId": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": "Teste Brasil",
                "channel": "Canal Teste",
                "duration": "1:00",
                "published": "",
                "thumbnail": "",
            }]

        def fake_related(vid, limit):
            return []

        payload_a = yt_profile.refresh_feed_sync(fake_search, fake_related, limit=6, device_id="web-a")
        payload_b = yt_profile.refresh_feed_sync(fake_search, fake_related, limit=6, device_id="web-b")
        self.assertEqual(len(payload_a["items"]), 1)
        self.assertEqual(len(payload_b["items"]), 1)
        self.assertNotEqual(payload_a["items"][0]["videoId"], payload_b["items"][0]["videoId"])

        cache_a = yt_profile._read_feed_cache("web-a")
        cache_b = yt_profile._read_feed_cache("web-b")
        self.assertEqual(cache_a["items"][0]["videoId"], payload_a["items"][0]["videoId"])
        self.assertEqual(cache_b["items"][0]["videoId"], payload_b["items"][0]["videoId"])
        self.assertIsNone(yt_profile._read_feed_cache("default"))
        self.assertTrue((self.tmp / "devices" / "web-a" / "yt_feed_cache.json").is_file())
        self.assertTrue((self.tmp / "devices" / "web-b" / "yt_feed_cache.json").is_file())

        prepared_a = yt_profile.get_prepared_feed(limit=6, device_id="web-a")
        prepared_b = yt_profile.get_prepared_feed(limit=6, device_id="web-b")
        self.assertEqual(prepared_a["items"][0]["videoId"], payload_a["items"][0]["videoId"])
        self.assertEqual(prepared_b["items"][0]["videoId"], payload_b["items"][0]["videoId"])

        yt_profile.clear_profile("web-a")
        self.assertIsNone(yt_profile._read_feed_cache("web-a"))
        self.assertIsNotNone(yt_profile._read_feed_cache("web-b"))

    def test_legacy_profile_claim_migrates_yt_data_once(self):
        (self.tmp / "yt_profile.json").write_text(
            '{"channels": {"Canal Legado": {"name": "Canal Legado", "plays": 3}}, '
            '"watched_vids": ["vidOLD00001"], "updated_at": 123}',
            encoding="utf-8",
        )
        (self.tmp / "yt_history.json").write_text('["termo antigo"]', encoding="utf-8")

        first = device_scope.register_device("web-first", name="Primeiro", client="web", claim_legacy=True)
        self.assertTrue(first["claimed_legacy"])
        second = device_scope.register_device("web-second", name="Segundo", client="web", claim_legacy=True)
        self.assertFalse(second["claimed_legacy"])

        self.assertEqual(yt_profile.get_watched_id_set("web-first"), {"vidOLD00001"})
        self.assertEqual(yt_profile.get_profile_summary("web-second")["watched_count"], 0)
        self.assertEqual(yt_profile._load_search_history("web-first"), ["termo antigo"])
        self.assertEqual(yt_profile._load_search_history("web-second"), [])

    def test_history_profile_and_feed_routes_per_device(self):
        try:
            from flask import Flask
            from routes.youtube import youtube_bp
        except Exception as exc:
            self.skipTest(f"flask/rotas indisponiveis: {exc}")

        app = Flask(__name__)
        app.register_blueprint(youtube_bp)
        client = app.test_client()

        # Search history isolated by X-Device-Id and by ?device=.
        r = client.post("/api/youtube/history", headers={"X-Device-Id": "web-a"}, json={"query": "futebol"})
        self.assertEqual(r.status_code, 200)
        r = client.post("/api/youtube/history?device=web-b", json={"query": "receita"})
        self.assertEqual(r.status_code, 200)

        hist_a = client.get("/api/youtube/history", headers={"X-Device-Id": "web-a"}).get_json()["history"]
        hist_b = client.get("/api/youtube/history", headers={"X-Device-Id": "web-b"}).get_json()["history"]
        hist_default = client.get("/api/youtube/history").get_json()["history"]
        self.assertEqual(hist_a, ["futebol"])
        self.assertEqual(hist_b, ["receita"])
        self.assertEqual(hist_default, [])

        r = client.delete("/api/youtube/history", headers={"X-Device-Id": "web-a"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(client.get("/api/youtube/history", headers={"X-Device-Id": "web-a"}).get_json()["history"], [])
        self.assertEqual(client.get("/api/youtube/history", headers={"X-Device-Id": "web-b"}).get_json()["history"], ["receita"])

        # Profile channel add/remove isolated per device.
        r = client.post(
            "/api/youtube/profile/channel",
            headers={"X-Device-Id": "web-a"},
            json={"name": "Canal A"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual([c["name"] for c in r.get_json()["channels"]], ["Canal A"])
        prof_b = client.get("/api/youtube/profile", headers={"X-Device-Id": "web-b"}).get_json()
        self.assertEqual(prof_b["channels"], [])
        self.assertEqual(prof_b["watched_count"], 0)

        r = client.delete(
            "/api/youtube/profile/channel",
            headers={"X-Device-Id": "web-a"},
            json={"key": "canal a"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["channels"], [])
        self.assertEqual(
            client.get("/api/youtube/profile", headers={"X-Device-Id": "web-a"}).get_json()["channels"],
            [],
        )

        # Feed cache is served per device from its own prewarmed file.
        now = int(time.time())
        yt_profile._write_feed_cache(
            {
                "mode": "personalized",
                "favorite_channels": [],
                "items": [{"videoId": "vidFEED0001", "title": "Feed A", "watched": False}],
                "updated_at": now,
            },
            device_id="web-feed-a",
        )
        yt_profile._write_feed_cache(
            {
                "mode": "personalized",
                "favorite_channels": [],
                "items": [{"videoId": "vidFEED0002", "title": "Feed B", "watched": False}],
                "updated_at": now,
            },
            device_id="web-feed-b",
        )
        feed_a = client.get("/api/youtube/feed?limit=6", headers={"X-Device-Id": "web-feed-a"}).get_json()
        feed_b = client.get("/api/youtube/feed?limit=6", headers={"X-Device-Id": "web-feed-b"}).get_json()
        self.assertEqual(feed_a["items"][0]["videoId"], "vidFEED0001")
        self.assertEqual(feed_b["items"][0]["videoId"], "vidFEED0002")

        r = client.delete("/api/youtube/profile", headers={"X-Device-Id": "web-feed-a"})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(yt_profile._read_feed_cache("web-feed-a"))
        self.assertIsNotNone(yt_profile._read_feed_cache("web-feed-b"))


if __name__ == "__main__":
    unittest.main()
