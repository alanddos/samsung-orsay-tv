"""Tests for per-device identity/path helpers (stage 1.1)."""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

# Must be set before importing proxy modules that snapshot CACHE_DIR at import.
_TEST_ROOT = tempfile.mkdtemp(prefix="meutv_device_scope_")
os.environ["CACHE_DIR"] = _TEST_ROOT
os.environ["PLAYLISTS_DIR"] = os.path.join(_TEST_ROOT, "playlists")
os.environ["MEUTV_DISABLE_BACKGROUND"] = "1"

from core import device_scope  # noqa: E402


class DeviceScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="case_", dir=_TEST_ROOT))
        os.environ["CACHE_DIR"] = str(self.tmp)
        with device_scope._lock:
            device_scope._last_touch.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_id_validation(self):
        self.assertTrue(device_scope.is_valid_device_id("default"))
        self.assertTrue(device_scope.is_valid_device_id("web-abc_123"))
        self.assertFalse(device_scope.is_valid_device_id(""))
        self.assertFalse(device_scope.is_valid_device_id("../evil"))
        self.assertFalse(device_scope.is_valid_device_id("a/b"))
        self.assertFalse(device_scope.is_valid_device_id("-leading"))
        self.assertFalse(device_scope.is_valid_device_id("x" * 65))
        self.assertEqual(device_scope.normalize_device_id("../evil"), "default")
        self.assertEqual(device_scope.normalize_device_id("web-1"), "web-1")

    def test_resolve_from_header_query_and_payload(self):
        from flask import Flask, request  # local import so core-only host runs still work

        app = Flask(__name__)

        with app.test_request_context(headers={"X-Device-Id": "web-aaa"}):
            self.assertEqual(device_scope.resolve_device_id(request), "web-aaa")
        with app.test_request_context("/?device=web-bbb"):
            self.assertEqual(device_scope.resolve_device_id(request), "web-bbb")
        with app.test_request_context("/?device=../bad"):
            self.assertEqual(device_scope.resolve_device_id(request), "default")
        with app.test_request_context("/", json={"device_id": "tv-ccc"}):
            self.assertEqual(device_scope.resolve_device_id(request), "tv-ccc")
        with app.test_request_context("/"):
            self.assertEqual(device_scope.resolve_device_id(request, {"device": "web-ddd"}), "web-ddd")

    def test_paths_stay_inside_cache(self):
        self.assertEqual(device_scope.device_cache_dir("default"), self.tmp)
        self.assertEqual(device_scope.device_file("default", "iptv_profile.json"), self.tmp / "iptv_profile.json")
        self.assertEqual(
            device_scope.device_file("web-1", "yt_profile.json"),
            self.tmp / "devices" / "web-1" / "yt_profile.json",
        )
        with self.assertRaises(ValueError):
            device_scope.device_file("web-1", "../escape.json")
        with self.assertRaises(ValueError):
            device_scope.device_file("web-1", "a/b.json")

    def test_first_device_claims_legacy_profile_once(self):
        (self.tmp / "iptv_profile.json").write_text('{"channels": {"a": 1}}', encoding="utf-8")
        (self.tmp / "yt_profile.json").write_text('{"channels": {}, "watched_vids": ["v1"]}', encoding="utf-8")

        first = device_scope.register_device("web-first", name="Sala", client="web", claim_legacy=True)
        self.assertTrue(first["claimed_legacy"])
        self.assertEqual(first["device"]["name"], "Sala")
        first_dir = self.tmp / "devices" / "web-first"
        self.assertEqual((first_dir / "iptv_profile.json").read_text(encoding="utf-8"), '{"channels": {"a": 1}}')
        self.assertTrue((first_dir / "yt_profile.json").is_file())

        # Legacy content changes after claim must not leak into the next device.
        (self.tmp / "iptv_profile.json").write_text('{"channels": {"changed": 1}}', encoding="utf-8")
        second = device_scope.register_device("web-second", name="Quarto", client="web", claim_legacy=True)
        self.assertFalse(second["claimed_legacy"])
        self.assertFalse((self.tmp / "devices" / "web-second" / "iptv_profile.json").exists())
        self.assertEqual(device_scope.legacy_claimed_by(), "web-first")

    def test_register_update_touch_and_list(self):
        r = device_scope.register_device("tv-1", name="TV Sala", client="tv")
        self.assertFalse(r["claimed_legacy"])
        self.assertEqual(r["device"]["name"], "TV Sala")
        self.assertTrue(device_scope.device_cache_dir("tv-1").is_dir())

        device_scope.register_device("web-1", name="Navegador", client="web")
        # Force an old timestamp to verify online/offline calculation.
        reg_path = self.tmp / "devices.json"
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
        reg["devices"]["tv-1"]["last_seen"] = int(time.time()) - 600
        reg_path.write_text(json.dumps(reg), encoding="utf-8")

        devices = {d["id"]: d for d in device_scope.list_devices()}
        self.assertIn("tv-1", devices)
        self.assertIn("web-1", devices)
        self.assertFalse(devices["tv-1"]["online"])
        self.assertTrue(devices["web-1"]["online"])

        device_scope.touch_device("web-2")
        ids = {d["id"] for d in device_scope.list_devices()}
        self.assertIn("web-2", ids)

    def test_register_invalid_id_raises(self):
        with self.assertRaises(ValueError):
            device_scope.register_device("../bad")

    def test_register_upgrades_auto_touch_placeholder_name(self):
        device_scope.touch_device("tv-late")
        auto = device_scope.get_device("tv-late")
        self.assertEqual(auto["name"], "Dispositivo")

        res = device_scope.register_device("tv-late", client="tv")
        self.assertEqual(res["device"]["name"], "TV")

        device_scope.register_device("tv-late", name="TV Sala", client="tv")
        res = device_scope.register_device("tv-late", client="tv")
        self.assertEqual(res["device"]["name"], "TV Sala")

    def test_device_routes(self):
        try:
            from flask import Flask
            from routes.devices import devices_bp
        except Exception as exc:  # host without flask
            self.skipTest(f"flask indisponivel: {exc}")

        app = Flask(__name__)
        app.register_blueprint(devices_bp)
        client = app.test_client()

        bad = client.post("/api/device/register", json={"device_id": "../evil"})
        self.assertEqual(bad.status_code, 400)

        (self.tmp / "iptv_profile.json").write_text('{"channels": {}}', encoding="utf-8")
        r = client.post(
            "/api/device/register",
            json={"device_id": "web-first", "name": "Notebook", "client": "web", "claim_legacy": True},
        )
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data["claimed_legacy"])
        self.assertEqual(data["device"]["name"], "Notebook")

        cur = client.get("/api/device", headers={"X-Device-Id": "web-first"}).get_json()
        self.assertEqual(cur["device_id"], "web-first")
        self.assertTrue(cur["registered"])

        listing = client.get("/api/devices").get_json()
        self.assertEqual(listing["legacy_claimed_by"], "web-first")
        self.assertEqual([d["id"] for d in listing["devices"]], ["web-first"])

        # Auto-touch via HTTP request infers client from web-/tv- prefix instead of leaving "Dispositivo".
        auto_web = client.get("/api/device", headers={"X-Device-Id": "web-auto-1"}).get_json()
        self.assertEqual(auto_web["device"]["client"], "web")
        self.assertEqual(auto_web["device"]["name"], "Navegador")

        # default_name upgrades generic names but never overwrites an explicit custom name.
        r_def = client.post(
            "/api/device/register",
            json={"device_id": "web-auto-1", "client": "web", "default_name": "Opera (Windows • Web)"},
        )
        self.assertEqual(r_def.get_json()["device"]["name"], "Opera (Windows • Web)")
        client.post(
            "/api/device/register",
            json={"device_id": "web-auto-1", "name": "Notebook Sala", "client": "web"},
        )
        r_keep = client.post(
            "/api/device/register",
            json={"device_id": "web-auto-1", "client": "web", "default_name": "Opera (Windows • Web)"},
        )
        self.assertEqual(r_keep.get_json()["device"]["name"], "Notebook Sala")

    def test_account_and_device_proc_mode_override_hierarchy_and_sync(self):
        from core import access
        from server import app

        adm = access.create_token("Alan", role="admin", proc_mode="client")
        fam = access.create_token("Irmao", role="family", proc_mode="server")
        device_scope.register_device("web-pc-1", client="web", account_id=adm["record"]["id"])
        device_scope.register_device("tv-sala-1", client="tv", account_id=adm["record"]["id"])

        # Web device inherits account proc_mode='client'
        self.assertEqual(
            device_scope.resolve_effective_proc_mode(adm["record"]["id"], "web-pc-1"),
            ("client", "account"),
        )
        # Explicit device override wins over account setting
        device_scope.set_device_meta("tv-sala-1", proc_mode="server")
        self.assertEqual(
            device_scope.resolve_effective_proc_mode(adm["record"]["id"], "tv-sala-1"),
            ("server", "device"),
        )
        # Clearing device override reverts to account inheritance
        device_scope.set_device_meta("tv-sala-1", proc_mode="")
        self.assertEqual(
            device_scope.resolve_effective_proc_mode(adm["record"]["id"], "tv-sala-1"),
            ("client", "account"),
        )

        # Admin endpoints update account & device proc_mode cleanly and /status reports it
        adm_sess, _ = access.make_session(adm["record"])
        with app.test_client() as client:
            client.set_cookie(access.COOKIE_NAME, adm_sess, domain="127.0.0.1")
            r_tok = client.patch(
                f"/api/access/tokens/{fam['record']['id']}",
                base_url="http://127.0.0.1:7833",
                json={"proc_mode": "client"},
            )
            self.assertEqual(r_tok.status_code, 200)
            self.assertEqual(r_tok.get_json()["record"]["proc_mode"], "client")

            r_dev = client.patch(
                "/api/devices/tv-sala-1",
                base_url="http://127.0.0.1:7833",
                json={"proc_mode": "server"},
            )
            self.assertEqual(r_dev.status_code, 200)
            self.assertEqual(r_dev.get_json()["device"]["proc_mode"], "server")

            r_st = client.get("/status?device=tv-sala-1", base_url="http://127.0.0.1:7833")
            self.assertEqual(r_st.status_code, 200)
            self.assertEqual(r_st.get_json().get("proc_mode"), "server")
            self.assertEqual(r_st.get_json().get("proc_mode_source"), "device")

            r_acc = client.get("/api/access/accounts", base_url="http://127.0.0.1:7833")
            self.assertEqual(r_acc.status_code, 200)
            by_id = {a["id"]: a for a in r_acc.get_json()["accounts"]}
            self.assertEqual(by_id[fam["record"]["id"]]["proc_mode"], "client")
            tv_dev = next(d for d in by_id[adm["record"]["id"]]["devices"] if d["id"] == "tv-sala-1")
            self.assertEqual(tv_dev["proc_mode"], "server")
            self.assertEqual(tv_dev["effective_proc_mode"], "server")

            # Patching a device seen on an account before it is written to devices.json
            # must auto-create the record cleanly instead of returning 404.
            r_unseen = client.patch(
                "/api/devices/web-unseen-99",
                base_url="http://127.0.0.1:7833",
                json={"proc_mode": "client"},
            )
            self.assertEqual(r_unseen.status_code, 200)
            self.assertEqual(r_unseen.get_json()["device"]["proc_mode"], "client")
            r_st2 = client.get("/status?device=web-unseen-99", base_url="http://127.0.0.1:7833")
            self.assertEqual(r_st2.status_code, 200)
            self.assertEqual(r_st2.get_json().get("proc_mode"), "client")
            self.assertEqual(r_st2.get_json().get("proc_mode_source"), "device")


if __name__ == "__main__":
    unittest.main()
