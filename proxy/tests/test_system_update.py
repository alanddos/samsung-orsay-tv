import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

_TEST_ROOT = tempfile.mkdtemp(prefix="meutv_sysupd_test_")
os.environ.setdefault("MEUTV_DISABLE_BACKGROUND", "1")
os.environ.setdefault("CACHE_DIR", os.path.join(_TEST_ROOT, "cache"))
os.environ.setdefault("PLAYLISTS_DIR", os.path.join(_TEST_ROOT, "playlists"))

from flask import Flask

PROXY_DIR = Path(__file__).resolve().parents[1]
if str(PROXY_DIR) not in sys.path:
    sys.path.insert(0, str(PROXY_DIR))

from routes import system as system_mod


def _write_tree(repo: Path, server_src: str, js_src: str) -> None:
    (repo / "proxy").mkdir(exist_ok=True)
    (repo / "app").mkdir(exist_ok=True)
    (repo / "proxy" / "server.py").write_text(server_src, encoding="utf-8")
    (repo / "app" / "app.js").write_text(js_src, encoding="utf-8")


class SystemUpdateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.local_repo = root / "clone"
        self.local_repo.mkdir(parents=True, exist_ok=True)
        self.cache_dir = root / "cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        self.v1 = "1111111111111111111111111111111111111111"
        self.v2 = "2222222222222222222222222222222222222222"
        self.v3 = "3333333333333333333333333333333333333333"
        self.snapshots = {
            self.v1: (
                "from flask import Flask\napp = Flask(__name__)\n",
                "var Main = { v: 1 };\n",
                "2026-12-30",
                "v1 stable",
            ),
            self.v2: (
                "from flask import Flask\napp = Flask(__name__)\n",
                "var Main = { v: 2 };\n",
                "2026-12-31",
                "v2 good",
            ),
            self.v3: (
                "def broken(:\n",
                "var Main = { v: 3 };\n",
                "2026-12-31",
                "v3 broken",
            ),
        }
        self.head = self.v1
        self.upstream = self.v1
        self.dirty = False
        _write_tree(self.local_repo, self.snapshots[self.v1][0], self.snapshots[self.v1][1])

    def tearDown(self):
        self._tmp.cleanup()

    def _app_client(self):
        app = Flask(__name__)
        app.register_blueprint(system_mod.system_bp)
        return app.test_client()

    def _fake_run_git(self, repo: Path, args, timeout=15):
        cmd = list(args)
        if cmd[:2] == ["status", "--porcelain"]:
            return (0, " M app/app.js" if self.dirty else "")
        if cmd[:2] == ["rev-parse", "--abbrev-ref"]:
            return (0, "main")
        if cmd[:2] == ["rev-parse", "HEAD"]:
            return (0, self.head)
        if cmd[:2] == ["log", "-1"]:
            _, _, dt, subj = self.snapshots[self.head]
            if "--format=%s" in cmd:
                return (0, subj)
            return (0, f"{self.head[:7]}|{dt}|{subj}")
        if cmd[:2] == ["pull", "--ff-only"]:
            self.head = self.upstream
            s_py, s_js, _, _ = self.snapshots[self.head]
            _write_tree(self.local_repo, s_py, s_js)
            return (0, f"Updating -> {self.head[:7]}")
        if cmd[:2] == ["reset", "--hard"] and len(cmd) >= 3:
            target = cmd[2]
            if target not in self.snapshots:
                return (1, "unknown commit")
            self.head = target
            s_py, s_js, _, _ = self.snapshots[self.head]
            _write_tree(self.local_repo, s_py, s_js)
            return (0, f"HEAD is now at {target[:7]}")
        if cmd[:2] == ["cat-file", "-e"]:
            target = cmd[2].split("^", 1)[0]
            return (0 if target in self.snapshots else 1, "")
        return (0, "")

    def test_update_dirty_guard_precheck_rollback_and_manual_rollback(self):
        orig_cache = system_mod.CACHE_ROOT
        system_mod.CACHE_ROOT = self.cache_dir
        try:
            with mock.patch.dict(os.environ, {"CACHE_DIR": str(self.cache_dir), "MEUTV_DISABLE_BACKGROUND": "1"}):
                with mock.patch.object(system_mod, "_find_repo_root", return_value=self.local_repo), \
                     mock.patch.object(system_mod, "_detect_env_mode", return_value="docker"), \
                     mock.patch.object(system_mod, "_run_git", side_effect=self._fake_run_git):
                    client = self._app_client()

                    # 1) Dirty tracked file blocks update BEFORE pulling
                    self.upstream = self.v2
                    self.dirty = True
                    r_dirty = client.post("/api/system/action", json={"action": "git_update_restart"})
                    self.assertEqual(r_dirty.status_code, 409)
                    self.assertFalse(r_dirty.get_json()["ok"])
                    self.assertEqual(self.head, self.v1)
                    self.dirty = False

                    # 2) Valid pull runs REAL _run_update_precheck (compileall + isolated Flask import + node --check)
                    r_upd = client.post("/api/system/action", json={"action": "git_update_restart"})
                    self.assertEqual(r_upd.status_code, 200)
                    d_upd = r_upd.get_json()
                    self.assertTrue(d_upd["ok"])
                    self.assertEqual(self.head, self.v2)

                    st = client.get("/api/system/status").get_json()
                    self.assertTrue(st["capabilities"]["can_rollback"])
                    self.assertEqual(st["update_state"]["prev_short"], self.v1[:7])

                    # 3) Up-to-date check skips precheck/restart
                    r_noop = client.post("/api/system/action", json={"action": "git_update_restart"})
                    self.assertEqual(r_noop.status_code, 200)
                    self.assertTrue(r_noop.get_json().get("up_to_date"))

                    # 4) Broken Python commit (v3) fails REAL compileall and auto-reverts to v2 BEFORE restart!
                    self.upstream = self.v3
                    r_bad = client.post("/api/system/action", json={"action": "git_update_restart"})
                    self.assertEqual(r_bad.status_code, 500)
                    d_bad = r_bad.get_json()
                    self.assertFalse(d_bad["ok"])
                    self.assertTrue(d_bad["rolled_back"])
                    self.assertEqual(self.head, self.v2)
                    self.assertNotIn("broken(:", (self.local_repo / "proxy" / "server.py").read_text(encoding="utf-8"))

                    st_bad = client.get("/api/system/status").get_json()
                    self.assertIn("Erro de sintaxe Python", st_bad["update_state"]["rollback_reason"])

                    # 5) Manual rollback from v2 -> v1 works and passes precheck
                    system_mod._write_update_state({"prev_commit": self.v1, "prev_subject": "v1 stable"})
                    r_rb = client.post("/api/system/action", json={"action": "git_rollback"})
                    self.assertEqual(r_rb.status_code, 200)
                    self.assertTrue(r_rb.get_json()["ok"])
                    self.assertEqual(self.head, self.v1)
                    self.assertIn("var Main = { v: 1 };", (self.local_repo / "app" / "app.js").read_text(encoding="utf-8"))
        finally:
            system_mod.CACHE_ROOT = orig_cache

    def test_termux_watchdog_script_syntax_valid(self):
        script = system_mod._build_termux_restart_script(
            Path("/data/data/com.termux/files/home/meutv-ctl.sh"),
            "1",
            "123 456",
            repo=self.local_repo,
            rollback_commit=self.v1,
            state_file=self.cache_dir / "update_state.json",
            port=7833,
        )
        self.assertIn("reset --hard", script)
        self.assertIn("/health", script)
        shell_bin = shutil.which("bash") or shutil.which("sh") or "/bin/sh"
        proc = subprocess.run([shell_bin, "-n", "-c", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_ota_bundle_endpoints_version_bump_and_auth_public_get(self):
        from core import access, app_bundle, channel_health
        from routes.access import access_bp, install_access_guard
        from routes.app_ota import app_ota_bp
        from routes.cast import cast_bp
        from routes.iptv import iptv_bp

        ota_app_dir = Path(self._tmp.name) / "ota_app"
        (ota_app_dir / "css").mkdir(parents=True)
        (ota_app_dir / "fonts").mkdir(parents=True)
        (ota_app_dir / "boot.js").write_text("var MEUTV_DEFAULT_PROXY='http://127.0.0.1:7833';\n", encoding="utf-8")
        (ota_app_dir / "app.js").write_text("var Main = { app: 1 };\n", encoding="utf-8")
        (ota_app_dir / "ui.js").write_text("var UI = { onLoad: function(){} };\n", encoding="utf-8")
        (ota_app_dir / "css" / "style.css").write_text("body{color:#fff}\n", encoding="utf-8")
        (ota_app_dir / "css" / "meutv.css").write_text(
            "@font-face{font-family:'Inter';src:url('../fonts/Inter.ttf') format('truetype');}\n",
            encoding="utf-8",
        )
        (ota_app_dir / "fonts" / "Inter.ttf").write_bytes(b"FAKEFONT")
        (ota_app_dir / "index.html").write_text(
            '<html><body><div id="appSpriteWrap"><!-- APP_SPRITE_START --><svg><defs><symbol id="i-tv"></symbol></defs></svg><!-- APP_SPRITE_END --></div>'
            '<div id="appRoot"><!-- APP_ROOT_START --><div id="homeView">HOME1</div><div id="playerView"></div><!-- APP_ROOT_END --></div></body></html>',
            encoding="utf-8",
        )

        app = Flask(__name__)
        install_access_guard(app)
        app.register_blueprint(access_bp)
        app.register_blueprint(app_ota_bp)
        app.register_blueprint(cast_bp)
        app.register_blueprint(iptv_bp, url_prefix="/api/iptv")

        with mock.patch.dict(
            os.environ,
            {
                "APP_DIR": str(ota_app_dir),
                "CACHE_DIR": str(self.cache_dir),
                "MEUTV_DISABLE_BACKGROUND": "1",
            },
        ):
            access.create_token("Admin", role="admin", code="ADM123")
            client = app.test_client()

            # Even with an active admin enforcing auth on LAN, OTA UI bundle GET endpoints stay readable by TV widget.
            rm = client.get("/api/app/manifest", base_url="http://192.168.100.73:7833")
            self.assertEqual(rm.status_code, 200)
            m1 = rm.get_json()
            self.assertTrue(m1["ok"])
            v1 = m1["version"]

            self.assertEqual(client.get(m1["body_path"], base_url="http://192.168.100.73:7833").get_data(as_text=True).strip(), '<div id="homeView">HOME1</div><div id="playerView"></div>')
            js_txt = client.get(m1["js_path"], base_url="http://192.168.100.73:7833").get_data(as_text=True)
            self.assertIn("var Main = { app: 1 };", js_txt)
            self.assertIn("onBundleExecuted", js_txt)
            css_txt = client.get(m1["css_path"], base_url="http://192.168.100.73:7833").get_data(as_text=True)
            self.assertIn("url('../fonts/Inter.ttf')", css_txt)
            self.assertEqual(client.get("/api/app/fonts/Inter.ttf", base_url="http://192.168.100.73:7833").data, b"FAKEFONT")
            # Path traversal / non-font files stay forbidden or 404.
            self.assertIn(client.get("/api/app/fonts/../app.js", base_url="http://192.168.100.73:7833").status_code, (403, 404))

            # Modifying app.js bumps deterministic manifest version and wakes wait_for_event as app_update!
            reg = channel_health.ChannelHealthRegistry()
            reg.app_version = v1
            reg._last_app_check = 0.0
            (ota_app_dir / "app.js").write_text("var Main = { app: 2, updated: true };\n", encoding="utf-8")
            m2 = app_bundle.get_manifest(ota_app_dir)
            self.assertNotEqual(m2["version"], v1)

            evt = reg.wait_for_event(reg.iptv_version, timeout=0.5, last_app_version=v1)
            self.assertIsNotNone(evt)
            self.assertEqual(evt["kind"], "app_update")
            self.assertEqual(evt["app_version"], m2["version"])

            # /status stays protected when unauthenticated on LAN with admin active, and exposes app_version when authenticated.
            self.assertEqual(
                client.get(
                    "/status",
                    base_url="http://192.168.100.73:7833",
                    headers={"Accept": "application/json"},
                ).status_code,
                401,
            )
            tok = client.post("/api/access/enter", base_url="http://192.168.100.73:7833", json={"code": "ADM123"}).get_json()["session_token"]
            st_ok = client.get("/status", base_url="http://192.168.100.73:7833", headers={"X-Access-Token": tok})
            self.assertEqual(st_ok.status_code, 200)
            self.assertEqual(st_ok.get_json()["app_version"], m2["version"])

            # /api/iptv/events SSE hello exposes app_version so the update socket immediately knows server version.
            with mock.patch("routes.iptv._catalog_enabled", return_value=False):
                # Read initial hello chunk cleanly from SSE generator without blocking forever.
                from core.channel_health import health_registry
                with mock.patch.object(health_registry, "wait_for_event", side_effect=[
                    {"iptv_version": health_registry.iptv_version, "iptv_event": "", "app_version": "next-v99", "app_event": "Nova versão", "kind": "app_update", "cleanup": {}},
                    GeneratorExit(),
                ]):
                    sse = client.get(
                        "/api/iptv/events",
                        base_url="http://192.168.100.73:7833",
                        headers={"X-Access-Token": tok},
                    )
                    self.assertEqual(sse.status_code, 200)
                    sse_body = sse.get_data(as_text=True)
                    self.assertIn("event: hello", sse_body)
                    self.assertIn("event: app_update", sse_body)
                    self.assertIn("next-v99", sse_body)

    def test_slow_reviewer_authenticates_against_active_admin_proxy(self):
        from core import access, slow_reviewer
        from routes.access import access_bp, install_access_guard
        from routes.cast import cast_bp

        app = Flask(__name__)
        install_access_guard(app)
        app.register_blueprint(access_bp)
        app.register_blueprint(cast_bp)

        with mock.patch.dict(os.environ, {"CACHE_DIR": str(self.cache_dir), "MEUTV_DISABLE_BACKGROUND": "1"}):
            access.create_token("Admin", role="admin", code="REV123")
            slow_reviewer._CACHED_ADMIN_SESSION = ""
            tok = slow_reviewer._internal_auth_token()
            self.assertTrue(tok)
            client = app.test_client()
            res = client.get("/status", base_url="http://127.0.0.1:7833", headers={"X-Access-Token": tok})
            self.assertEqual(res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
