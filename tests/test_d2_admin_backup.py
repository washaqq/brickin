"""Comprehensive Phase D2-Lite automated tests for platform admin, guards, and SQLite backup/restore."""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
import urllib.parse
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import server
from backend.http_utils import MAX_BACKUP_BYTES

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"
TR_ACCENT_RE = re.compile(r"[çğışöüÇĞİÖŞÜ]")
_SQLITE_MAGIC = b"SQLite format 3\x00"


class _SessionClient:
    """Stateful HTTP client holding an independent per-user cookie jar."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies: dict[str, str] = {}

    def _update_cookies(self, set_cookie_headers: list[str]) -> None:
        for hdr in set_cookie_headers:
            jar = SimpleCookie()
            jar.load(hdr)
            for name, morsel in jar.items():
                max_age = morsel["max-age"]
                val = urllib.parse.unquote(morsel.value)
                if (max_age is not None and str(max_age).strip() == "0") or val == "":
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = morsel.value

    def raw(
        self,
        method: str,
        path: str,
        body: bytes | dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        headers: dict[str, str] = {"Connection": "close"}
        payload: bytes | None = None
        if isinstance(body, dict):
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif isinstance(body, bytes):
            payload = body
        if self.cookies and (not extra_headers or "Cookie" not in extra_headers):
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if extra_headers:
            headers.update(extra_headers)

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw_bytes = resp.read()
            self._update_cookies(resp.headers.get_all("Set-Cookie") or [])
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw_bytes
        finally:
            conn.close()

    def json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        status, _, raw_bytes = self.raw(method, path, body=body, extra_headers=extra_headers)
        if not raw_bytes:
            return status, {}
        return status, json.loads(raw_bytes.decode("utf-8"))

    def register(
        self,
        username: str,
        password: str,
        display_name: str = "",
        email: str = "",
        warehouse_name: str = "",
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {"username": username, "password": password}
        if display_name:
            payload["display_name"] = display_name
        if email:
            payload["email"] = email
        if warehouse_name:
            payload["warehouse_name"] = warehouse_name
        return self.json("POST", "/api/auth/register", payload)

    def login(self, username: str, password: str) -> tuple[int, dict[str, Any]]:
        return self.json("POST", "/api/auth/login", {"username": username, "password": password})


class _BaseD2ServerTestCase(unittest.TestCase):
    """Base TestCase spinning up an isolated TempDir SQLite DB + ThreadingHTTPServer."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "d2_test.db"
        self.cfg = server.AppConfig(
            db_path=self.db_path,
            public_dir=PUBLIC_DIR,
        )
        server.ensure_initialized(self.cfg)
        self._start_server()

    def _start_server(self) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _stop_server(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def _restart_server(self) -> None:
        self._stop_server()
        server.ensure_initialized(self.cfg)
        self._start_server()

    def tearDown(self) -> None:
        self._stop_server()
        self.tmp_dir.cleanup()

    def new_client(self) -> _SessionClient:
        return _SessionClient(self.port)


class D2LocalModeAdminAndBackupTest(_BaseD2ServerTestCase):
    """Local mode admin endpoints and online SQLite backup/restore roundtrip."""

    def test_local_mode_admin_endpoints_and_backup_roundtrip(self) -> None:
        client = self.new_client()
        st, setup = client.json("POST", "/api/auth/setup-local", {})
        self.assertEqual(st, 200)
        self.assertEqual(setup["auth_mode"], "local")

        # Set a custom brand name to verify sanitized brand slug in backup filename
        st, _ = client.json("PUT", "/api/branding", {"brand_name": "My Studio Vault!"})
        self.assertEqual(st, 200)

        for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/warehouses"):
            st, data = client.json("GET", path)
            self.assertEqual(st, 200, msg=f"Expected 200 for {path} in local mode")
            self.assertIsInstance(data, dict)

        # Seed inventory data before backup
        st, _ = client.json(
            "POST",
            "/api/sets",
            {"set_code": "LOC-SET-1", "set_name": "Local Backup Set"},
        )
        self.assertEqual(st, 201)
        st, _ = client.json(
            "POST",
            "/api/parts",
            {"part_id": "LOC-P-1", "part_name": "Local Backup Part", "quantity": 12},
        )
        self.assertEqual(st, 201)

        # Download online SQLite backup
        st_b, hdrs, backup_bytes = client.raw("GET", "/api/admin/backup")
        self.assertEqual(st_b, 200)
        self.assertTrue(backup_bytes.startswith(_SQLITE_MAGIC))
        self.assertEqual(hdrs.get("cache-control", "").lower(), "no-store")
        disp = hdrs.get("content-disposition", "").lower()
        self.assertIn("my_studio_vault-backup-", disp)
        self.assertIn(".db", disp)
        self.assertNotIn("brickcraft", disp)

        # Mutate/delete data after backup
        self.assertEqual(client.json("DELETE", "/api/parts/LOC-P-1")[0], 200)
        self.assertEqual(client.json("DELETE", "/api/sets/LOC-SET-1")[0], 200)
        self.assertEqual(client.json("GET", "/api/parts")[1]["items"], [])
        self.assertEqual(client.json("GET", "/api/sets")[1]["items"], [])

        # Restore backup in local mode
        b64 = base64.b64encode(backup_bytes).decode("ascii")
        st_r, overview = client.json("POST", "/api/admin/restore", {"data_base64": b64})
        self.assertEqual(st_r, 200)
        self.assertEqual(overview["parts_count"], 1)
        self.assertEqual(overview["sets_count"], 1)

        # Verify restored data survived
        parts = client.json("GET", "/api/parts")[1]["items"]
        sets = client.json("GET", "/api/sets")[1]["items"]
        self.assertEqual([p["part_id"] for p in parts], ["LOC-P-1"])
        self.assertEqual(parts[0]["quantity"], 12)
        self.assertEqual([s["set_code"] for s in sets], ["LOC-SET-1"])


class D2AuthModeAdminAccessAndCrudTest(_BaseD2ServerTestCase):
    """Auth mode RBAC, admin user CRUD, self/last-admin guards, and warehouse management."""

    def test_unauthenticated_and_non_admin_blocked(self) -> None:
        admin = self.new_client()
        st, reg = admin.register("rootadmin", "AdminPass1!")
        self.assertEqual(st, 201)
        self.assertTrue(reg["user"]["is_platform_admin"])

        # Default allow_public_registration is False
        st, auth_st = admin.json("GET", "/api/auth/status")
        self.assertEqual(st, 200)
        self.assertFalse(auth_st["allow_public_registration"])

        # Unauthenticated requests to /api/admin/* return 401
        anon = self.new_client()
        for method, path, body in (
            ("GET", "/api/admin/overview", None),
            ("GET", "/api/admin/users", None),
            ("POST", "/api/admin/users", {"username": "x", "password": "Password1!"}),
            ("GET", "/api/admin/warehouses", None),
            ("GET", "/api/admin/backup", None),
            ("POST", "/api/admin/restore", {"data_base64": ""}),
        ):
            st, _ = anon.json(method, path, body)
            self.assertEqual(st, 401, msg=f"Expected 401 for anon {method} {path}")

        # Public 2nd-user registration fails 403 while disabled
        regular = self.new_client()
        st, _ = regular.register("nonadmin", "UserPass1!")
        self.assertEqual(st, 403)

        # Admin creates non-admin user with their own Warehouse #2 bypassing allow_public_registration=False
        st, created_u = admin.json(
            "POST",
            "/api/admin/users",
            {
                "username": "nonadmin",
                "password": "UserPass1!",
                "display_name": "Regular Owner",
                "warehouse_name": "Regular WH2",
                "create_warehouse_for_user": True,
                "is_platform_admin": False,
            },
        )
        self.assertEqual(st, 201)
        self.assertFalse(created_u["is_platform_admin"])
        self.assertEqual(created_u["warehouses_count"], 1)

        st, r_login = regular.login("nonadmin", "UserPass1!")
        self.assertEqual(st, 200)
        self.assertEqual(r_login["role"], "owner")
        self.assertGreater(r_login["warehouse_id"], 1)

        # Non-admin (even owner of Warehouse #2) gets 403 on admin, global branding, and global settings
        for method, path, body in (
            ("GET", "/api/admin/overview", None),
            ("GET", "/api/admin/users", None),
            ("POST", "/api/admin/users", {"username": "evil", "password": "Password1!"}),
            ("GET", "/api/admin/warehouses", None),
            ("GET", "/api/admin/backup", None),
            ("POST", "/api/admin/restore", {"data_base64": "AAAA"}),
            ("PUT", "/api/branding", {"brand_name": "Hacked"}),
            ("POST", "/api/branding/reset", {}),
            ("PUT", "/api/settings", {"default_language": "en"}),
            ("PUT", "/api/settings", {"allow_public_registration": True}),
        ):
            st, _ = regular.json(method, path, body)
            self.assertEqual(st, 403, msg=f"Expected 403 for non-admin {method} {path}")

    def test_user_crud_session_invalidation_guards_and_reassignment(self) -> None:
        admin = self.new_client()
        st, reg = admin.register("mainadmin", "AdminPass1!")
        self.assertEqual(st, 201)
        admin_id = reg["user"]["id"]

        # Create non-admin user with own warehouse
        st, u1 = admin.json(
            "POST",
            "/api/admin/users",
            {
                "username": "member1",
                "password": "MemberPass1!",
                "display_name": "Member One",
                "warehouse_name": "Member1 WH",
                "create_warehouse_for_user": True,
            },
        )
        self.assertEqual(st, 201)
        u1_id = u1["id"]

        # member1 logs in
        m1 = self.new_client()
        st, m1_login = m1.login("member1", "MemberPass1!")
        self.assertEqual(st, 200)
        m1_wh_id = m1_login["warehouse_id"]
        self.assertEqual(m1.json("GET", "/api/auth/me")[0], 200)

        # Password reset invalidates old session and new password works
        st, _ = admin.json(
            "PUT",
            f"/api/admin/users/{u1_id}",
            {"new_password": "MemberPass2!"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(m1.json("GET", "/api/auth/me")[0], 401)
        self.assertEqual(m1.login("member1", "MemberPass1!")[0], 401)
        self.assertEqual(m1.login("member1", "MemberPass2!")[0], 200)

        # Deactivating user immediately invalidates active session
        st, deact = admin.json("PUT", f"/api/admin/users/{u1_id}", {"is_active": False})
        self.assertEqual(st, 200)
        self.assertFalse(deact["is_active"])
        self.assertEqual(m1.json("GET", "/api/auth/me")[0], 401)

        # Self guards: cannot deactivate, demote, or delete self (400)
        self.assertEqual(admin.json("PUT", f"/api/admin/users/{admin_id}", {"is_active": False})[0], 400)
        self.assertEqual(
            admin.json("PUT", f"/api/admin/users/{admin_id}", {"is_platform_admin": False})[0],
            400,
        )
        self.assertEqual(admin.json("DELETE", f"/api/admin/users/{admin_id}")[0], 400)

        # Last active admin guard (unit/DB level with single admin)
        fake_other_ctx = db.RequestContext(
            auth_mode="auth",
            needs_setup=False,
            authenticated=True,
            allow_public_registration=False,
            user={"id": 999999, "is_platform_admin": True},
            warehouse_id=1,
            warehouse=None,
            role="owner",
            permissions={},
            warehouses=[],
        )
        with db.connection_scope(self.db_path) as conn:
            with self.assertRaises(ValueError):
                db.admin_update_user(conn, fake_other_ctx, admin_id, is_platform_admin=False, lang="en")
            with self.assertRaises(ValueError):
                db.admin_update_user(conn, fake_other_ctx, admin_id, is_active=False, lang="en")
            with self.assertRaises(ValueError):
                db.admin_delete_user(conn, fake_other_ctx, admin_id, lang="en")

        # With 2 active admins: demoting second succeeds, then demoting/deactivating/deleting last fails
        st, a2 = admin.json(
            "POST",
            "/api/admin/users",
            {
                "username": "secondadmin",
                "password": "SecondAdmin1!",
                "is_platform_admin": True,
                "create_warehouse_for_user": False,
            },
        )
        self.assertEqual(st, 201)
        a2_id = a2["id"]
        self.assertTrue(a2["is_platform_admin"])
        self.assertEqual(a2["warehouses_count"], 0)

        # Demoting secondadmin succeeds
        st, a2_dem = admin.json("PUT", f"/api/admin/users/{a2_id}", {"is_platform_admin": False})
        self.assertEqual(st, 200)
        self.assertFalse(a2_dem["is_platform_admin"])

        # Now mainadmin is again the sole active admin
        with db.connection_scope(self.db_path) as conn:
            with self.assertRaises(ValueError):
                db.admin_update_user(conn, fake_other_ctx, admin_id, is_platform_admin=False, lang="en")
            with self.assertRaises(ValueError):
                db.admin_update_user(conn, fake_other_ctx, admin_id, is_active=False, lang="en")
            with self.assertRaises(ValueError):
                db.admin_delete_user(conn, fake_other_ctx, admin_id, lang="en")

        # Deleting member1 reassigns their owned warehouse to mainadmin with 'owner' membership
        st, del_res = admin.json("DELETE", f"/api/admin/users/{u1_id}")
        self.assertEqual(st, 200)
        self.assertEqual(del_res["deleted"], u1_id)
        self.assertEqual(del_res["reassigned_warehouses"], 1)

        with db.connection_scope(self.db_path) as conn:
            wh_row = conn.execute(
                "SELECT owner_user_id FROM warehouses WHERE id = ?", (m1_wh_id,)
            ).fetchone()
            self.assertEqual(int(wh_row["owner_user_id"]), admin_id)
            mem_row = conn.execute(
                "SELECT role FROM warehouse_members WHERE warehouse_id = ? AND user_id = ?",
                (m1_wh_id, admin_id),
            ).fetchone()
            self.assertIsNotNone(mem_row)
            self.assertEqual(str(mem_row["role"]), "owner")

    def test_admin_warehouse_management_and_last_delete_guard(self) -> None:
        admin = self.new_client()
        self.assertEqual(admin.register("whadmin", "AdminPass1!")[0], 201)

        # Seed WH1 counts
        self.assertEqual(admin.json("POST", "/api/sets", {"set_code": "S-1", "set_name": "Set One"})[0], 201)
        self.assertEqual(admin.json("POST", "/api/parts", {"part_id": "P-1", "part_name": "Part One"})[0], 201)
        self.assertEqual(admin.json("POST", "/api/missing", {"missing_id": "M-1", "part_name": "Miss One"})[0], 201)

        st, active_u = admin.json(
            "POST",
            "/api/admin/users",
            {"username": "active_target", "password": "UserPass1!", "create_warehouse_for_user": False},
        )
        self.assertEqual(st, 201)
        st, inactive_u = admin.json(
            "POST",
            "/api/admin/users",
            {"username": "inactive_target", "password": "UserPass1!", "create_warehouse_for_user": False},
        )
        self.assertEqual(st, 201)
        self.assertEqual(admin.json("PUT", f"/api/admin/users/{inactive_u['id']}", {"is_active": False})[0], 200)

        st, wh2 = admin.json("POST", "/api/warehouses", {"name": "Extra WH", "description": "Temp"})
        self.assertEqual(st, 201)
        wh2_id = wh2["id"]

        st, listed = admin.json("GET", "/api/admin/warehouses")
        self.assertEqual(st, 200)
        by_id = {w["id"]: w for w in listed["items"]}
        self.assertIn(1, by_id)
        self.assertIn(wh2_id, by_id)
        wh1 = by_id[1]
        self.assertEqual(wh1["owner_username"], "whadmin")
        self.assertIn("owner_display_name", wh1)
        self.assertEqual(wh1["members_count"], 1)
        self.assertEqual(wh1["parts_count"], 1)
        self.assertEqual(wh1["sets_count"], 1)
        self.assertEqual(wh1["missing_count"], 1)

        # Reject transfer to inactive user (400)
        st, _ = admin.json(
            "PUT",
            f"/api/admin/warehouses/{wh2_id}",
            {"owner_user_id": inactive_u["id"]},
        )
        self.assertEqual(st, 400)

        # Transfer ownership to active user (200)
        st, transferred = admin.json(
            "PUT",
            f"/api/admin/warehouses/{wh2_id}",
            {"owner_user_id": active_u["id"], "name": "Transferred WH"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(transferred["owner_user_id"], active_u["id"])
        self.assertEqual(transferred["owner_username"], "active_target")
        self.assertEqual(transferred["name"], "Transferred WH")

        # Delete WH2 cleanly
        st, del_wh2 = admin.json("DELETE", f"/api/admin/warehouses/{wh2_id}")
        self.assertEqual(st, 200)
        self.assertEqual(del_wh2["deleted"], wh2_id)

        # Block deleting the last remaining warehouse (400)
        st, _ = admin.json("DELETE", "/api/admin/warehouses/1")
        self.assertEqual(st, 400)


class D2BackupRestoreValidationAndI18nTest(_BaseD2ServerTestCase):
    """Online SQLite backup/restore persistence, data URI, negative validation, and i18n errors."""

    def test_backup_restore_roundtrip_survives_restart_and_data_uri(self) -> None:
        admin = self.new_client()
        self.assertEqual(admin.register("bkadmin", "AdminPass1!")[0], 201)

        self.assertEqual(
            admin.json("POST", "/api/sets", {"set_code": "BK-SET", "set_name": "Backup Castle"})[0],
            201,
        )
        self.assertEqual(
            admin.json("POST", "/api/parts", {"part_id": "BK-P1", "part_name": "Backup Brick", "quantity": 7})[0],
            201,
        )

        st_b, hdrs, backup_bytes = admin.raw("GET", "/api/admin/backup")
        self.assertEqual(st_b, 200)
        self.assertTrue(backup_bytes.startswith(_SQLITE_MAGIC))
        self.assertEqual(hdrs.get("cache-control", "").lower(), "no-store")

        # Mutate DB
        self.assertEqual(admin.json("DELETE", "/api/parts/BK-P1")[0], 200)
        self.assertEqual(admin.json("DELETE", "/api/sets/BK-SET")[0], 200)
        self.assertEqual(admin.json("GET", "/api/parts")[1]["items"], [])

        # Restore with data URI prefix
        b64 = base64.b64encode(backup_bytes).decode("ascii")
        data_uri = f"data:application/octet-stream;base64,{b64}"
        st_r, overview = admin.json("POST", "/api/admin/restore", {"data_base64": data_uri})
        self.assertEqual(st_r, 200)
        self.assertEqual(overview["parts_count"], 1)
        self.assertEqual(overview["sets_count"], 1)

        # Restart HTTP server & reopen DB connection to verify durable WAL restore
        self._restart_server()
        admin2 = self.new_client()
        self.assertEqual(admin2.login("bkadmin", "AdminPass1!")[0], 200)
        parts = admin2.json("GET", "/api/parts")[1]["items"]
        sets = admin2.json("GET", "/api/sets")[1]["items"]
        self.assertEqual([p["part_id"] for p in parts], ["BK-P1"])
        self.assertEqual(parts[0]["quantity"], 7)
        self.assertEqual([s["set_code"] for s in sets], ["BK-SET"])

    def test_restore_rejects_invalid_payloads(self) -> None:
        admin = self.new_client()
        self.assertEqual(admin.register("valadmin", "AdminPass1!")[0], 201)

        # Empty data_base64 -> 400
        self.assertEqual(admin.json("POST", "/api/admin/restore", {"data_base64": ""})[0], 400)
        self.assertEqual(admin.json("POST", "/api/admin/restore", {"data_base64": "   "})[0], 400)

        # Invalid base64 -> 400
        self.assertEqual(admin.json("POST", "/api/admin/restore", {"data_base64": "not!valid!base64"})[0], 400)

        # Non-SQLite magic bytes -> 400
        non_sqlite = base64.b64encode(b"NOT A SQLITE DATABASE" + b"\x00" * 64).decode("ascii")
        self.assertEqual(admin.json("POST", "/api/admin/restore", {"data_base64": non_sqlite})[0], 400)

        # Corrupt SQLite payload (valid magic header, garbage body) -> 400
        corrupt = base64.b64encode(_SQLITE_MAGIC + b"\xff" * 4096).decode("ascii")
        self.assertEqual(admin.json("POST", "/api/admin/restore", {"data_base64": corrupt})[0], 400)

        # Valid SQLite DB missing required tables -> 400
        with tempfile.TemporaryDirectory() as td:
            empty_db = Path(td) / "empty.db"
            c = sqlite3.connect(str(empty_db))
            c.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
            c.commit()
            c.close()
            missing_tbls_b64 = base64.b64encode(empty_db.read_bytes()).decode("ascii")
        self.assertEqual(admin.json("POST", "/api/admin/restore", {"data_base64": missing_tbls_b64})[0], 400)

        # Oversized payload exceeding MAX_BACKUP_BYTES -> 413
        oversized_raw = _SQLITE_MAGIC + b"\x00" * (MAX_BACKUP_BYTES + 16 - len(_SQLITE_MAGIC))
        oversized_b64 = base64.b64encode(oversized_raw).decode("ascii")
        self.assertEqual(admin.json("POST", "/api/admin/restore", {"data_base64": oversized_b64})[0], 413)

    def test_admin_errors_localized_tr_and_en(self) -> None:
        admin = self.new_client()
        st, reg = admin.register("i18nadmin", "AdminPass1!")
        self.assertEqual(st, 201)
        admin_id = reg["user"]["id"]

        # Create non-admin user to trigger errors.admin_required
        st, _ = admin.json(
            "POST",
            "/api/admin/users",
            {"username": "plainuser", "password": "UserPass1!", "create_warehouse_for_user": False},
        )
        self.assertEqual(st, 201)
        plain = self.new_client()
        self.assertEqual(plain.login("plainuser", "UserPass1!")[0], 200)

        st_tr, r_tr = plain.json("GET", "/api/admin/overview", extra_headers={"Accept-Language": "tr"})
        st_en, r_en = plain.json("GET", "/api/admin/overview", extra_headers={"Accept-Language": "en"})
        self.assertEqual((st_tr, st_en), (403, 403))
        self.assertNotEqual(r_tr["error"], r_en["error"])
        self.assertNotIn("errors.", r_tr["error"])
        self.assertNotIn("errors.", r_en["error"])
        self.assertIsNone(TR_ACCENT_RE.search(r_en["error"]), f"Turkish char in EN error: {r_en['error']}")

        # Admin self-delete error localized in TR vs EN
        st_tr2, e_tr = admin.json("DELETE", f"/api/admin/users/{admin_id}", extra_headers={"Accept-Language": "tr"})
        st_en2, e_en = admin.json("DELETE", f"/api/admin/users/{admin_id}", extra_headers={"Accept-Language": "en"})
        self.assertEqual((st_tr2, st_en2), (400, 400))
        self.assertNotEqual(e_tr["error"], e_en["error"])
        self.assertNotIn("errors.", e_tr["error"])
        self.assertNotIn("errors.", e_en["error"])
        self.assertIsNone(TR_ACCENT_RE.search(e_en["error"]), f"Turkish char in EN error: {e_en['error']}")


if __name__ == "__main__":
    unittest.main()
