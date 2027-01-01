"""Tests for token-based access (invite links, signed cookie, middleware)."""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

# Must be set before importing proxy modules that snapshot CACHE_DIR at import.
_TEST_ROOT = tempfile.mkdtemp(prefix="meutv_access_tokens_")
os.environ["CACHE_DIR"] = _TEST_ROOT
os.environ["PLAYLISTS_DIR"] = os.path.join(_TEST_ROOT, "playlists")
os.environ["MEUTV_DISABLE_BACKGROUND"] = "1"

from flask import Flask, Response, redirect  # noqa: E402

from core import access, device_scope, iptv_profile  # noqa: E402
from routes.access import access_bp, install_access_guard  # noqa: E402
from routes.devices import devices_bp  # noqa: E402

PUBLIC_BASE = "https://tv.agilsystem.com.br"
LAN_BASE = "http://192.168.100.73:7833"


def make_app():
    app = Flask(__name__)
    install_access_guard(app)
    app.register_blueprint(access_bp)
    app.register_blueprint(devices_bp)

    @app.route("/tv")
    def tv():
        return Response("<html>tv</html>", mimetype="text/html")

    @app.route("/health")
    def health():
        return {"status": "ok"}

    @app.route("/api/ping")
    def api_ping():
        return {"ok": True}

    @app.route("/api/iptv/favorites")
    def favorites():
        return {"ok": True}

    @app.route("/api/iptv/epg/refresh", methods=["POST"])
    def epg_refresh():
        return {"ok": True}

    @app.route("/api/system/status")
    def system_status():
        return {"ok": True}

    @app.route("/api/system/action", methods=["POST"])
    def system_action():
        return {"ok": True}

    @app.route("/api/devices")
    def devices():
        return {"devices": []}

    @app.route("/admin")
    def admin():
        return Response("<html>admin</html>", mimetype="text/html")

    @app.route("/remote")
    def remote():
        return Response("<html>remote</html>", mimetype="text/html")

    @app.route("/")
    def root():
        return redirect("/tv", code=302)

    @app.route("/api/local/list")
    def local_list():
        return {"files": []}

    @app.route("/local_stream.ts")
    def local_stream():
        return Response(b"local", mimetype="video/mp2t")

    @app.route("/stream.ts")
    def stream():
        return Response(b"ts", mimetype="video/mp2t")

    @app.route("/cast_stream.ts")
    def cast_stream():
        return Response(b"ts", mimetype="video/mp2t")

    @app.route("/queue", methods=["GET", "POST", "DELETE"])
    def queue():
        return {"ok": True}

    @app.route("/queue/play", methods=["POST"])
    def queue_play():
        return {"ok": True}

    @app.route("/cast", methods=["POST"])
    def cast():
        return {"ok": True}

    return app


class AccessTokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="case_", dir=_TEST_ROOT))
        os.environ["CACHE_DIR"] = str(self.tmp)
        access._last_touch.clear()
        device_scope._last_touch.clear()
        self.app = make_app()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _client(self, base_url=PUBLIC_BASE):
        return self.app.test_client()

    def _login(self, client, token, base_url=PUBLIC_BASE, headers=None):
        return client.get(f"/entrar/{token}", base_url=base_url, headers=headers or {})

    # ------------------------------------------------------------------ core

    def test_create_token_stores_only_hash_and_validates(self):
        res = access.create_token("Mãe", days=30, role="family", plan="familia")
        secret = res["token"]
        code = res["code"]
        rec = res["record"]
        self.assertTrue(secret.startswith("mtv_"))
        self.assertRegex(code, r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
        self.assertEqual(rec["name"], "Mãe")
        self.assertEqual(rec["role"], "family")
        self.assertEqual(rec["plan"], "familia")
        self.assertEqual(rec["status"], "active")
        self.assertTrue(rec["has_code"])
        self.assertGreater(rec["expires_at"], int(time.time()))

        raw = (self.tmp / "access" / "tokens.json").read_text(encoding="utf-8")
        self.assertNotIn(secret, raw)
        self.assertNotIn(access.normalize_access_code(code), raw)
        self.assertIn(access.hash_secret(secret), raw)
        self.assertIn(access.hash_secret(access.normalize_access_code(code)), raw)
        access.make_session(rec)
        self.assertTrue((self.tmp / "access" / "secret.key").is_file())

        got, reason = access.validate_token(secret)
        self.assertEqual(reason, "ok")
        self.assertEqual(got["id"], rec["id"])

        # Short code validates case-insensitively without dash.
        got_c, reason_c = access.validate_code(code.lower().replace("-", " "))
        self.assertEqual(reason_c, "ok")
        self.assertEqual(got_c["id"], rec["id"])
        self.assertEqual(access.validate_code("ZZZZ-9999")[1], "invalid")

        with self.assertRaises(ValueError):
            access.create_token("Duplicado", code=code)

        _, bad_reason = access.validate_token("mtv_" + "x" * 32)
        self.assertEqual(bad_reason, "invalid")
        self.assertEqual(access.invite_url(secret, "https://tv.example.com/"),
                         f"https://tv.example.com/entrar/{secret}")
        self.assertEqual(len(access.list_tokens()), 1)

    def test_expiry_revoke_rotate_and_extend(self):
        res = access.create_token("Pai", days=1)
        rec = res["record"]
        cookie_val, _ = access.make_session(rec)
        self.assertEqual(access.parse_session(cookie_val)[1], "ok")

        # Force expiry on the record.
        store_path = self.tmp / "access" / "tokens.json"
        import json
        data = json.loads(store_path.read_text(encoding="utf-8"))
        data["tokens"][rec["id"]]["expires_at"] = int(time.time()) - 5
        store_path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(access.validate_token(res["token"])[1], "expired")
        self.assertEqual(access.validate_code(res["code"])[1], "expired")
        self.assertEqual(access.parse_session(cookie_val)[1], "expired")

        # Revoke kills sessions immediately.
        res2 = access.create_token("Tio", days=10)
        cookie2, _ = access.make_session(res2["record"])
        self.assertEqual(access.parse_session(cookie2)[1], "ok")
        self.assertTrue(access.revoke_token(res2["record"]["id"]))
        self.assertEqual(access.validate_token(res2["token"])[1], "revoked")
        self.assertEqual(access.validate_code(res2["code"])[1], "revoked")
        self.assertEqual(access.parse_session(cookie2)[1], "revoked")

        # Rotate invalidates old link, old code and old sessions, keeps id/name.
        res3 = access.create_token("Avó", days=10, plan="teste")
        cookie3, _ = access.make_session(res3["record"])
        rotated = access.rotate_token(res3["record"]["id"], days=45)
        self.assertIsNotNone(rotated)
        self.assertNotEqual(rotated["token"], res3["token"])
        self.assertNotEqual(rotated["code"], res3["code"])
        self.assertEqual(rotated["record"]["id"], res3["record"]["id"])
        self.assertGreater(rotated["record"]["expires_at"], res3["record"]["expires_at"])
        self.assertEqual(access.validate_token(res3["token"])[1], "invalid")
        self.assertEqual(access.validate_code(res3["code"])[1], "invalid")
        self.assertEqual(access.parse_session(cookie3)[1], "invalid")
        self.assertEqual(access.validate_token(rotated["token"])[1], "ok")
        self.assertEqual(access.validate_code(rotated["code"])[1], "ok")

        # Extend adds days to current expiry and rejects zero.
        before = rotated["record"]["expires_at"]
        ext = access.extend_token(res3["record"]["id"], 10)
        self.assertEqual(ext["expires_at"], before + 10 * 86400)
        with self.assertRaises(ValueError):
            access.extend_token(res3["record"]["id"], 0)

    def test_touch_token_records_last_device(self):
        res = access.create_token("Sala", days=5)
        client = self._client()
        resp = self._login(client, res["token"], headers={"X-Device-Id": "web-sala-1"})
        self.assertEqual(resp.status_code, 302)
        rec = access.get_token(res["record"]["id"])
        self.assertEqual(rec["last_device"], "web-sala-1")
        self.assertEqual(rec["devices_seen"], ["web-sala-1"])
        self.assertEqual(rec["devices_count"], 1)
        self.assertGreater(rec["last_seen"], 0)

    # ------------------------------------------------------------------ routes / guard

    def test_enter_route_sets_cookie_and_redirects(self):
        family = access.create_token("Mãe", days=30)
        client = self._client()
        resp = self._login(client, family["token"])
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/tv")
        cookies = resp.headers.getlist("Set-Cookie")
        joined = "\n".join(cookies)
        self.assertIn("meutv_session=", joined)
        self.assertIn("HttpOnly", joined)
        self.assertIn("Secure", joined)
        self.assertIn("SameSite=Lax", joined)
        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
        self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")

        # Short access code login via POST /entrar
        code_client = self._client()
        r_code = code_client.post(
            "/entrar",
            base_url=PUBLIC_BASE,
            data={"code": family["code"].lower().replace("-", "")},
        )
        self.assertEqual(r_code.status_code, 302)
        self.assertEqual(r_code.headers["Location"], "/tv")
        self.assertEqual(code_client.get("/tv", base_url=PUBLIC_BASE).status_code, 200)

        admin = access.create_token("Alan", days=30, role="admin")
        resp_admin = self._login(self._client(), admin["token"])
        self.assertEqual(resp_admin.status_code, 302)
        self.assertEqual(resp_admin.headers["Location"], "/admin")

        resp_bad = self._login(self._client(), "mtv_" + "a" * 40)
        self.assertEqual(resp_bad.status_code, 403)
        self.assertNotIn("meutv_session=", "\n".join(resp_bad.headers.getlist("Set-Cookie")))
        self.assertIn("inválido", resp_bad.get_data(as_text=True))

        # LAN http link: cookie works without Secure flag.
        lan_client = self._client()
        resp_lan = self._login(lan_client, family["token"], base_url=LAN_BASE)
        self.assertEqual(resp_lan.status_code, 302)
        self.assertNotIn("Secure", "\n".join(resp_lan.headers.getlist("Set-Cookie")))

    def test_family_session_scope_and_admin_restrictions(self):
        token = access.create_token("Mãe", days=30)["token"]
        client = self._client()

        # Anonymous public access is blocked, health stays open.
        r = client.get("/tv", base_url=PUBLIC_BASE)
        self.assertEqual(r.status_code, 403)
        self.assertIn("código de acesso", r.get_data(as_text=True))
        r = client.get("/api/ping", base_url=PUBLIC_BASE)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["error"], "auth_required")
        self.assertEqual(client.get("/health", base_url=PUBLIC_BASE).status_code, 200)

        self._login(client, token)

        # Family can use TV app, profile APIs and streams.
        self.assertEqual(client.get("/tv", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/api/ping", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/api/iptv/favorites", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/stream.ts", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/cast_stream.ts", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/queue", base_url=PUBLIC_BASE).status_code, 200)

        # Root redirects family to /tv; admin & local PC files are blocked.
        root = client.get("/", base_url=PUBLIC_BASE)
        self.assertEqual(root.status_code, 302)
        self.assertEqual(root.headers["Location"], "/tv")
        for blocked_page in ("/admin", "/remote"):
            rp = client.get(blocked_page, base_url=PUBLIC_BASE)
            self.assertEqual(rp.status_code, 403)
            self.assertIn("Acesso restrito", rp.get_data(as_text=True))
            self.assertIn("Voltar para a MeuTV", rp.get_data(as_text=True))
        for method, path in (
            ("get", "/api/system/status"),
            ("get", "/api/devices"),
            ("get", "/api/access/tokens"),
            ("post", "/api/system/action"),
            ("post", "/cast"),
            ("delete", "/queue"),
            ("post", "/queue/play"),
            ("post", "/api/iptv/epg/refresh"),
            ("get", "/api/local/list"),
            ("get", "/local_stream.ts"),
        ):
            resp = getattr(client, method)(path, base_url=PUBLIC_BASE)
            self.assertEqual(resp.status_code, 403, msg=f"{method} {path}")
            if path.startswith("/api/"):
                self.assertEqual(resp.get_json()["error"], "admin_required")

        # Logout clears the cookie.
        out = client.get("/sair", base_url=PUBLIC_BASE)
        self.assertEqual(out.status_code, 200)
        self.assertEqual(client.get("/tv", base_url=PUBLIC_BASE).status_code, 403)

    def test_admin_session_can_use_remote_and_system(self):
        token = access.create_token("Alan", days=30, role="admin")["token"]
        client = self._client()
        self._login(client, token)
        # Root redirects even admins to /tv so management never sits at /.
        root = client.get("/", base_url=PUBLIC_BASE)
        self.assertEqual(root.status_code, 302)
        self.assertEqual(root.headers["Location"], "/tv")

        self.assertEqual(client.get("/admin", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/remote", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/tv", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/api/system/status", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/api/devices", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/api/local/list", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.get("/api/access/tokens", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.post("/api/system/action", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.post("/cast", base_url=PUBLIC_BASE).status_code, 200)
        self.assertEqual(client.delete("/queue", base_url=PUBLIC_BASE).status_code, 200)

        # Admin web API creates & revokes a family code.
        created = client.post(
            "/api/access/tokens",
            base_url=PUBLIC_BASE,
            json={"name": "Tia Ana", "days": 15, "role": "family"},
        )
        self.assertEqual(created.status_code, 201)
        cdata = created.get_json()
        self.assertTrue(cdata["ok"])
        self.assertRegex(cdata["code"], r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
        tid = cdata["record"]["id"]
        self.assertEqual(client.post(f"/api/access/tokens/{tid}/revoke", base_url=PUBLIC_BASE).status_code, 200)

    def test_invalid_or_revoked_cookie_is_rejected_and_cleared(self):
        client = self._client()
        client.set_cookie(access.COOKIE_NAME, "abc.def", domain="tv.agilsystem.com.br")
        r = client.get("/tv", base_url=PUBLIC_BASE)
        self.assertEqual(r.status_code, 403)
        self.assertIn("Código inválido", r.get_data(as_text=True))
        self.assertIn("meutv_session=;", "\n".join(r.headers.getlist("Set-Cookie")))

        client.set_cookie(access.COOKIE_NAME, "abc.def", domain="tv.agilsystem.com.br")
        r = client.get("/api/ping", base_url=PUBLIC_BASE)
        self.assertEqual(r.status_code, 401)
        self.assertIn("meutv_session=;", "\n".join(r.headers.getlist("Set-Cookie")))
        r2 = client.get("/tv", base_url=PUBLIC_BASE)
        self.assertEqual(r2.status_code, 403)
        self.assertIn("Entrar na MeuTV", r2.get_data(as_text=True))

        # Revoked token invalidates a previously valid session.
        res = access.create_token("Tio", days=10)
        client2 = self._client()
        self._login(client2, res["token"])
        self.assertEqual(client2.get("/tv", base_url=PUBLIC_BASE).status_code, 200)
        access.revoke_token(res["record"]["id"])
        r = client2.get("/api/ping", base_url=PUBLIC_BASE)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["reason"], "revoked")
        r = client2.get("/tv", base_url=PUBLIC_BASE)
        self.assertEqual(r.status_code, 403)

    def test_lan_tv_open_until_admin_exists_then_requires_code(self):
        lan = self._client()
        # Before any admin exists on LAN, player stays open so initial setup works.
        self.assertEqual(lan.get("/tv", base_url=LAN_BASE).status_code, 200)
        self.assertEqual(lan.get("/api/iptv/favorites", base_url=LAN_BASE).status_code, 200)
        self.assertEqual(lan.get("/", base_url=LAN_BASE).status_code, 302)
        self.assertEqual(lan.get("/", base_url=LAN_BASE).headers["Location"], "/tv")

        # When no admin exists yet on LAN, /admin shows first-time setup and setup-admin works once.
        setup_page = lan.get("/admin", base_url=LAN_BASE)
        self.assertEqual(setup_page.status_code, 200)
        self.assertIn("Configurar Administrador", setup_page.get_data(as_text=True))

        # API system routes stay blocked even before admin exists.
        self.assertEqual(lan.get("/api/system/status", base_url=LAN_BASE).status_code, 401)
        self.assertEqual(lan.post("/api/system/action", base_url=LAN_BASE).status_code, 401)

        setup_res = lan.post("/api/access/setup-admin", base_url=LAN_BASE, json={"name": "Alan", "code": "ADMIN99"})
        self.assertEqual(setup_res.status_code, 201)
        setup_data = setup_res.get_json()
        self.assertTrue(setup_data.get("session_token"))
        self.assertEqual(lan.get("/admin", base_url=LAN_BASE).status_code, 200)
        self.assertEqual(lan.get("/api/system/status", base_url=LAN_BASE).status_code, 200)

        # Once an admin exists, unauthenticated LAN clients CANNOT slip in without a code!
        anon_lan = self._client()
        self.assertEqual(anon_lan.get("/tv", base_url=LAN_BASE).status_code, 403)
        self.assertEqual(anon_lan.get("/api/iptv/favorites", base_url=LAN_BASE).status_code, 401)
        self.assertEqual(anon_lan.get("/api/ping", base_url=LAN_BASE).get_json()["error"], "auth_required")
        r_adm = anon_lan.get("/admin", base_url=LAN_BASE)
        self.assertEqual(r_adm.status_code, 302)
        self.assertIn("/entrar?next=/admin", r_adm.headers["Location"])
        self.assertEqual(anon_lan.get("/api/system/status", base_url=LAN_BASE).status_code, 401)
        self.assertEqual(anon_lan.post("/api/access/setup-admin", base_url=LAN_BASE, json={"name": "Hack"}).status_code, 403)

        # Authenticated LAN family session still keeps admin isolation.
        fam = access.create_token("TesteLAN", days=5, role="family")
        fam_lan = self._client()
        fam_lan.post("/entrar", base_url=LAN_BASE, data={"code": fam["code"]})
        self.assertEqual(fam_lan.get("/tv", base_url=LAN_BASE).status_code, 200)
        self.assertEqual(fam_lan.get("/admin", base_url=LAN_BASE).status_code, 403)
        self.assertEqual(fam_lan.get("/api/local/list", base_url=LAN_BASE).status_code, 403)

        # Explicit opt-in MEUTV_AUTH_OPEN_LAN=1 opens LAN TV routes (unless Cloudflare or MEUTV_AUTH_REQUIRED=1).
        with mock.patch.dict(os.environ, {"MEUTV_AUTH_OPEN_LAN": "1"}):
            local = self._client()
            self.assertEqual(local.get("/tv", base_url="http://localhost:7833").status_code, 200)
            self.assertEqual(
                local.get("/tv", base_url="http://localhost:7833", headers={"CF-Connecting-IP": "1.2.3.4"}).status_code,
                403,
            )
            with mock.patch.dict(os.environ, {"MEUTV_AUTH_REQUIRED": "1"}):
                self.assertEqual(self._client().get("/tv", base_url=LAN_BASE).status_code, 403)
                self.assertEqual(self._client().get("/api/system/status", base_url=LAN_BASE).status_code, 401)

    def test_bearer_query_session_and_account_management_apis(self):
        adm = access.create_token("Alan", days=30, role="admin", code="ALAN99")
        fam = access.create_token("Mãe", days=30, role="family", code="MAE123")

        # Smart TV / cross-origin client signs in via JSON /api/access/enter (no cookie jar needed later).
        tv_client = self._client()
        login = tv_client.post(
            "/api/access/enter",
            base_url=LAN_BASE,
            json={"code": "alan99", "device_id": "tv-sala-1", "client": "tv"},
        )
        self.assertEqual(login.status_code, 200)
        ldata = login.get_json()
        self.assertTrue(ldata["ok"])
        self.assertEqual(ldata["role"], "admin")
        self.assertEqual(ldata["account_profile"], f"acct_{adm['record']['id']}")
        st = ldata["session_token"]
        self.assertTrue(st)

        # Fresh client without cookies authenticates via Bearer header, X-Access-Token, or ?st=
        bare = self._client()
        self.assertEqual(bare.get("/api/ping", base_url=LAN_BASE).status_code, 401)
        me_b = bare.get("/api/access/me", base_url=LAN_BASE, headers={"Authorization": f"Bearer {st}"}).get_json()
        self.assertTrue(me_b["authenticated"])
        self.assertEqual(me_b["account_profile"], f"acct_{adm['record']['id']}")
        self.assertEqual(bare.get("/api/ping", base_url=LAN_BASE, headers={"X-Access-Token": st}).status_code, 200)
        self.assertEqual(bare.get(f"/stream.ts?st={st}", base_url=LAN_BASE).status_code, 200)

        # Seed a legacy/unassigned device profile and migrate it into Alan's account scope.
        iptv_profile.record_iptv_watch(
            "http://cdn.test/ch1.ts", 180.0, name="Discovery", group="Doc", device_id="web-old-1"
        )
        iptv_profile.save_resume(["vod:anime ep4"], pos=300, duration=1400, title="Anime Ep4", device_id="web-old-1")

        mig = bare.post(
            f"/api/access/tokens/{adm['record']['id']}/migrate",
            base_url=LAN_BASE,
            headers={"Authorization": f"Bearer {st}"},
            json={"source_scope": "web-old-1"},
        )
        self.assertEqual(mig.status_code, 200)
        self.assertEqual(mig.get_json()["iptv"]["channels"], 1)

        # Accounts dashboard returns rich per-account summary (devices, resumes, favorites).
        accs = bare.get("/api/access/accounts", base_url=LAN_BASE, headers={"Authorization": f"Bearer {st}"})
        self.assertEqual(accs.status_code, 200)
        adata = accs.get_json()
        alan_acc = next(a for a in adata["accounts"] if a["id"] == adm["record"]["id"])
        self.assertEqual(alan_acc["iptv"]["favorites_count"], 1)
        self.assertEqual(alan_acc["iptv"]["resumes_count"], 1)
        self.assertTrue(any(d["id"] == "tv-sala-1" for d in alan_acc["devices"]))

        # Rename & unlink device, rename account.
        self.assertEqual(
            bare.patch(
                "/api/devices/tv-sala-1",
                base_url=LAN_BASE,
                headers={"Authorization": f"Bearer {st}"},
                json={"name": "TV Sala"},
            ).status_code,
            200,
        )
        self.assertEqual(
            bare.patch(
                f"/api/access/tokens/{fam['record']['id']}",
                base_url=LAN_BASE,
                headers={"Authorization": f"Bearer {st}"},
                json={"name": "Tia Maria"},
            ).get_json()["record"]["name"],
            "Tia Maria",
        )
        self.assertEqual(
            bare.post(
                f"/api/access/tokens/{adm['record']['id']}/unlink-device",
                base_url=LAN_BASE,
                headers={"Authorization": f"Bearer {st}"},
                json={"device_id": "tv-sala-1"},
            ).status_code,
            200,
        )

        # Family cannot hit account admin APIs.
        fam_login = self._client().post(
            "/api/access/enter",
            base_url=LAN_BASE,
            json={"code": "MAE123", "device_id": "cel-mae"},
        ).get_json()
        self.assertEqual(
            self._client().get(
                "/api/access/accounts",
                base_url=LAN_BASE,
                headers={"Authorization": f"Bearer {fam_login['session_token']}"},
            ).status_code,
            403,
        )

        # Delete requires revoke first.
        self.assertEqual(
            bare.delete(
                f"/api/access/tokens/{fam['record']['id']}",
                base_url=LAN_BASE,
                headers={"Authorization": f"Bearer {st}"},
            ).status_code,
            400,
        )
        bare.post(
            f"/api/access/tokens/{fam['record']['id']}/revoke",
            base_url=LAN_BASE,
            headers={"Authorization": f"Bearer {st}"},
            json={},
        )
        self.assertEqual(
            bare.delete(
                f"/api/access/tokens/{fam['record']['id']}",
                base_url=LAN_BASE,
                headers={"Authorization": f"Bearer {st}"},
            ).status_code,
            200,
        )

    def test_switching_account_detaches_device_from_previous_token(self):
        adm = access.create_token("Alan", days=30, role="admin", code="ALAN11")
        fam = access.create_token("Acer Nitro", days=30, role="family", code="ACER22")

        browser = self._client()
        r1 = browser.post(
            "/api/access/enter",
            base_url=PUBLIC_BASE,
            json={"code": "ACER22", "device_id": "web-shared-1", "client": "web"},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertIn("web-shared-1", access.get_token(fam["record"]["id"])["devices_seen"])

        # Same physical browser logs in with admin code: must detach from Acer Nitro.
        r2 = browser.post(
            "/api/access/enter",
            base_url=PUBLIC_BASE,
            json={"code": "ALAN11", "device_id": "web-shared-1", "client": "web"},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertNotIn("web-shared-1", access.get_token(fam["record"]["id"])["devices_seen"])
        self.assertIn("web-shared-1", access.get_token(adm["record"]["id"])["devices_seen"])

        accs = browser.get("/api/access/accounts", base_url=PUBLIC_BASE).get_json()
        fam_acc = next(a for a in accs["accounts"] if a["id"] == fam["record"]["id"])
        adm_acc = next(a for a in accs["accounts"] if a["id"] == adm["record"]["id"])
        self.assertEqual([d["id"] for d in fam_acc["devices"]], [])
        self.assertEqual([d["id"] for d in adm_acc["devices"]], ["web-shared-1"])

    def test_public_url_env_used_for_invite(self):
        res = access.create_token("Mãe", days=1)
        with mock.patch.dict(os.environ, {"MEUTV_PUBLIC_URL": "https://meutv.example.org/"}):
            self.assertEqual(
                access.invite_url(res["token"]),
                f"https://meutv.example.org/entrar/{res['token']}",
            )

    def test_stream_token_recovery_for_cookie_authenticated_media_player(self):
        access.create_token("Admin", days=30, role="admin", code="ADM123")
        fam = access.create_token("TV Sala", days=30, role="family", code="SAL123")

        # Anonymous caller cannot mint a stream token.
        anon = self._client()
        self.assertEqual(anon.post("/api/access/stream-token", base_url=LAN_BASE).status_code, 401)

        # Client holding only an HttpOnly session cookie (e.g. WebKit localStorage cleared)
        # can exchange it for a signed ?st= query token for the native TV <video> player.
        cookie_client = self._client()
        ent = cookie_client.post(
            "/api/access/enter",
            base_url=LAN_BASE,
            json={"code": fam["code"], "device_id": "tv-cookie-1", "client": "tv"},
        )
        self.assertEqual(ent.status_code, 200)
        exch = cookie_client.post("/api/access/stream-token", base_url=LAN_BASE)
        self.assertEqual(exch.status_code, 200)
        edata = exch.get_json()
        self.assertTrue(edata["ok"])
        st = edata["session_token"]
        self.assertTrue(st)

        # Bare cookie-less media player succeeds on /stream.ts using that ?st= token.
        self.assertEqual(anon.get(f"/stream.ts?st={st}", base_url=LAN_BASE).status_code, 200)


if __name__ == "__main__":
    unittest.main()
