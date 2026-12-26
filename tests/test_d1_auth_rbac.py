"""Comprehensive Phase D1 automated tests for authentication, multi-warehouse isolation, and RBAC."""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.parse
import xml.sax.saxutils as saxutils
import zipfile
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import server

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"

_TINY_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
_TINY_PNG_B64 = base64.b64encode(_TINY_PNG_BYTES).decode("ascii")
_TINY_JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32
_TINY_JPEG_B64 = base64.b64encode(_TINY_JPEG_BYTES).decode("ascii")
_MINIMAL_PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
_MINIMAL_PDF_B64 = base64.b64encode(_MINIMAL_PDF_BYTES).decode("ascii")

_SSR_SCRIPT_RE = re.compile(
    r'<script\s+id="ssr-initial-data"\s+type="application/json">(.*?)</script>',
    re.DOTALL,
)


def _col_letter(idx: int) -> str:
    """Convert 0-based column index to Excel column letters (A, B, ..., AA)."""
    letters: list[str] = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(ord("A") + rem))
    return "".join(reversed(letters))


def _build_minimal_xlsx(sheets: dict[str, list[list[str | int | None]]]) -> bytes:
    """Build a valid minimal .xlsx archive in memory using zipfile + XML."""
    buf = io.BytesIO()
    sheet_names = list(sheets.keys())
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        wb_sheets: list[str] = []
        rels: list[str] = []
        for idx, name in enumerate(sheet_names, start=1):
            rid = f"rId{idx}"
            esc_name = saxutils.escape(name, {'"': "&quot;"})
            wb_sheets.append(f'<sheet name="{esc_name}" sheetId="{idx}" r:id="{rid}"/>')
            rels.append(
                f'<Relationship Id="{rid}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )

            rows_xml: list[str] = []
            for r_idx, row in enumerate(sheets[name], start=1):
                cells_xml: list[str] = []
                for c_idx, val in enumerate(row):
                    if val is None or val == "":
                        continue
                    ref = f"{_col_letter(c_idx)}{r_idx}"
                    esc_val = saxutils.escape(str(val))
                    cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{esc_val}</t></is></c>')
                if cells_xml:
                    rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')
            sheet_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<sheetData>{"".join(rows_xml)}</sheetData>'
                "</worksheet>"
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", sheet_xml.encode("utf-8"))

        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets>{"".join(wb_sheets)}</sheets>'
            "</workbook>"
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{"".join(rels)}'
            "</Relationships>"
        )
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml.encode("utf-8"))
    return buf.getvalue()


def _extract_ssr_initial_data(html_text: str) -> dict[str, Any]:
    """Parse the #ssr-initial-data JSON blob from hydrated index.html."""
    match = _SSR_SCRIPT_RE.search(html_text)
    if not match:
        raise AssertionError("Missing #ssr-initial-data script tag in HTML response")
    return json.loads(match.group(1))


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

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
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

    def logout(self) -> tuple[int, dict[str, Any]]:
        return self.json("POST", "/api/auth/logout", {})


class _BaseD1ServerTestCase(unittest.TestCase):
    """Base TestCase spinning up an isolated TempDir SQLite DB + ThreadingHTTPServer."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "d1_test.db"
        self.cfg = server.AppConfig(
            db_path=self.db_path,
            public_dir=PUBLIC_DIR,
        )
        server.ensure_initialized(self.cfg)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.tmp_dir.cleanup()

    def new_client(self) -> _SessionClient:
        return _SessionClient(self.port)


class D1OnboardingAndMigrationTest(_BaseD1ServerTestCase):
    """Tests for fresh DB onboarding, local mode setup, and legacy data migration."""

    def test_fresh_db_setup_local_and_upgrade_to_auth(self) -> None:
        client = self.new_client()

        st, status = client.json("GET", "/api/auth/status")
        self.assertEqual(st, 200)
        self.assertTrue(status["needs_setup"])
        self.assertEqual(status["auth_mode"], "")
        self.assertFalse(status["authenticated"])
        self.assertIsNone(status["user"])
        self.assertFalse(status["allow_public_registration"])
        with db.connection_scope(self.db_path) as conn:
            self.assertEqual(db.get_auth_status_row(conn)["users_count"], 0)

        st, me = client.json("GET", "/api/auth/me")
        self.assertEqual(st, 200)
        self.assertEqual(me["role"], "owner")
        self.assertEqual(me["warehouse_id"], 1)
        self.assertTrue(all(me["permissions"].values()))

        # Transition to single-user local mode
        st, local_ctx = client.json("POST", "/api/auth/setup-local", {})
        self.assertEqual(st, 200)
        self.assertEqual(local_ctx["auth_mode"], "local")
        self.assertFalse(local_ctx["needs_setup"])
        self.assertEqual(local_ctx["role"], "owner")

        st, status_local = client.json("GET", "/api/auth/status")
        self.assertEqual(st, 200)
        self.assertEqual(status_local["auth_mode"], "local")
        self.assertFalse(status_local["needs_setup"])

        # Local owner operations work cleanly
        st, created_set = client.json(
            "POST",
            "/api/sets",
            {"set_code": "LOCAL-01", "set_name": "Local Castle", "purchase_price": 800.0},
        )
        self.assertEqual(st, 201)
        self.assertEqual(created_set["set_code"], "LOCAL-01")

        st, created_part = client.json(
            "POST",
            "/api/parts",
            {
                "part_id": "P-010",
                "part_name": "Local Brick 2x4",
                "quantity": 5,
                "set_connection": "Belongs to Set",
                "linked_set_code": "LOCAL-01",
                "purchase_price": 42.5,
                "currency": "EUR",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(created_part["part_id"], "P-010")

        st, created_missing = client.json(
            "POST",
            "/api/missing",
            {"missing_id": "E-010", "part_name": "Local Missing Plate", "missing_quantity": 2},
        )
        self.assertEqual(st, 201)
        self.assertEqual(created_missing["missing_id"], "E-010")

        st, settings = client.json("PUT", "/api/settings", {"rebrickable_enabled": True})
        self.assertEqual(st, 200)
        self.assertTrue(settings["rebrickable_enabled"])

        # Upgrade local mode to multi-user auth via first owner registration
        st, reg = client.register(
            "AdminOwner",
            "OwnerPass123!",
            display_name="Main Owner",
            email="owner@example.com",
            warehouse_name="Upgraded Main Warehouse",
        )
        self.assertEqual(st, 201)
        self.assertEqual(reg["auth_mode"], "auth")
        self.assertFalse(reg["needs_setup"])
        self.assertTrue(reg["authenticated"])
        self.assertEqual(reg["warehouse_id"], 1)
        self.assertEqual(reg["role"], "owner")
        self.assertEqual(reg["user"]["username"], "adminowner")
        self.assertEqual(reg["user"]["display_name"], "Main Owner")
        self.assertEqual(reg["user"]["email"], "owner@example.com")
        self.assertTrue(reg["user"]["is_platform_admin"])
        self.assertEqual(reg["warehouse"]["name"], "Upgraded Main Warehouse")
        self.assertIn(db.SESSION_COOKIE_NAME, client.cookies)
        self.assertEqual(client.cookies.get(db.WAREHOUSE_COOKIE_NAME), "1")

        # Local-mode data preserved under Warehouse #1
        st, parts = client.json("GET", "/api/parts")
        self.assertEqual(st, 200)
        self.assertEqual([p["part_id"] for p in parts["items"]], ["P-010"])
        self.assertEqual(parts["items"][0]["purchase_price"], 42.5)
        st, sets = client.json("GET", "/api/sets")
        self.assertEqual(st, 200)
        self.assertEqual([s["set_code"] for s in sets["items"]], ["LOCAL-01"])
        st, missing = client.json("GET", "/api/missing")
        self.assertEqual(st, 200)
        self.assertEqual([m["missing_id"] for m in missing["items"]], ["E-010"])
        st, pub_settings = client.json("GET", "/api/settings")
        self.assertEqual(st, 200)
        self.assertTrue(pub_settings["rebrickable_enabled"])

        # Cannot call setup-local once users exist
        st, err = client.json("POST", "/api/auth/setup-local", {})
        self.assertEqual(st, 400)
        self.assertIn("error", err)

    def test_legacy_preexisting_warehouse1_migrated_to_first_owner(self) -> None:
        anon = self.new_client()

        # Seed legacy data directly before any user registration
        st, photo = anon.json("POST", "/api/photos", {"data": _TINY_PNG_B64, "width": 16, "height": 16})
        self.assertEqual(st, 201)
        photo_id = photo["photo_id"]

        st, manual = anon.json(
            "POST", "/api/manuals", {"data": _MINIMAL_PDF_B64, "filename": "legacy.pdf"}
        )
        self.assertEqual(st, 201)
        manual_id = manual["manual_pdf_id"]

        st, _ = anon.json(
            "POST",
            "/api/sets",
            {
                "set_code": "LEG-100",
                "set_name": "Legacy Galaxy Explorer",
                "photo_id": photo_id,
                "manual_pdf_id": manual_id,
                "purchase_price": 999.0,
            },
        )
        self.assertEqual(st, 201)

        st, _ = anon.json(
            "POST",
            "/api/parts",
            {
                "part_id": "P-001",
                "part_name": "Legacy Wing Brick",
                "quantity": 8,
                "set_connection": "Belongs to Set",
                "linked_set_code": "LEG-100",
                "photo_id": photo_id,
                "purchase_price": 120.0,
            },
        )
        self.assertEqual(st, 201)

        st, _ = anon.json(
            "POST",
            "/api/missing",
            {
                "missing_id": "E-001",
                "related_set_code": "LEG-100",
                "part_name": "Legacy Canopy",
                "missing_quantity": 1,
            },
        )
        self.assertEqual(st, 201)

        st, _ = anon.json(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-001", "quantity": 2, "recipient_or_location": "Legacy Friend"},
        )
        self.assertEqual(st, 201)

        st, _ = anon.json(
            "POST",
            "/api/parts/P-001/remove",
            {"quantity": 1, "reason": "Sold", "sale_price": 45.0, "currency": "TRY"},
        )
        self.assertEqual(st, 200)

        st, _ = anon.json("POST", "/api/lookups", {"category": "Brands", "value": "LegacyCustomBrand"})
        self.assertEqual(st, 201)

        st, _ = anon.json(
            "PUT",
            "/api/settings",
            {"brickset_enabled": True, "brickset_api_key": "legacy-brickset-key"},
        )
        self.assertEqual(st, 200)

        # Register first user -> owns Warehouse #1 and preserves all legacy records
        owner = self.new_client()
        st, reg = owner.register("firstowner", "FirstPass1!", display_name="First Owner")
        self.assertEqual(st, 201)
        self.assertEqual(reg["warehouse_id"], 1)
        self.assertEqual(reg["role"], "owner")
        self.assertTrue(reg["user"]["is_platform_admin"])
        owner_id = reg["user"]["id"]

        st, whs = owner.json("GET", "/api/warehouses")
        self.assertEqual(st, 200)
        self.assertEqual(len(whs["items"]), 1)
        self.assertEqual(whs["items"][0]["id"], 1)
        self.assertEqual(whs["items"][0]["owner_user_id"], owner_id)
        self.assertEqual(whs["items"][0]["role"], "owner")

        st, members = owner.json("GET", "/api/warehouses/1/members")
        self.assertEqual(st, 200)
        self.assertEqual(members["items"][0]["user_id"], owner_id)
        self.assertEqual(members["items"][0]["role"], "owner")
        self.assertTrue(members["items"][0]["is_owner"])

        # Verify all legacy records survived
        st, parts = owner.json("GET", "/api/parts")
        self.assertEqual(st, 200)
        self.assertEqual(len(parts["items"]), 1)
        self.assertEqual(parts["items"][0]["quantity"], 7)
        self.assertEqual(parts["items"][0]["loaned_quantity"], 2)

        st, sets = owner.json("GET", "/api/sets")
        self.assertEqual(st, 200)
        self.assertEqual([s["set_code"] for s in sets["items"]], ["LEG-100"])

        st, missing = owner.json("GET", "/api/missing")
        self.assertEqual(st, 200)
        self.assertEqual([m["missing_id"] for m in missing["items"]], ["E-001"])

        st, loans = owner.json("GET", "/api/loans")
        self.assertEqual(st, 200)
        self.assertEqual(len(loans["items"]), 1)

        st, removals = owner.json("GET", "/api/removals")
        self.assertEqual(st, 200)
        self.assertEqual(len(removals["items"]), 1)
        self.assertEqual(removals["items"][0]["sale_price"], 45.0)

        st, lookups = owner.json("GET", "/api/lookups")
        self.assertEqual(st, 200)
        self.assertIn("LegacyCustomBrand", [item["value"] for item in lookups["Brands"]])

        st, settings = owner.json("GET", "/api/settings")
        self.assertEqual(st, 200)
        self.assertTrue(settings["brickset_enabled"])
        self.assertTrue(settings["has_brickset_key"])

        st_ph, _, raw_ph = owner.raw("GET", f"/api/photos/{photo_id}")
        self.assertEqual(st_ph, 200)
        self.assertEqual(raw_ph, _TINY_PNG_BYTES)

        st_mn, _, raw_mn = owner.raw("GET", f"/api/manuals/{manual_id}")
        self.assertEqual(st_mn, 200)
        self.assertEqual(raw_mn, _MINIMAL_PDF_BYTES)

        # Unauthenticated client is now locked out and setup-local fails
        st, _ = anon.json("GET", "/api/parts")
        self.assertEqual(st, 401)
        st, _ = owner.json("POST", "/api/auth/setup-local", {})
        self.assertEqual(st, 400)


class D1AuthSecurityAndSsrZeroLeakTest(_BaseD1ServerTestCase):
    """Tests for scrypt password hashing, 401 enforcement, SSR zero-leak, logout, and profile updates."""

    def test_scrypt_hashing_and_db_storage(self) -> None:
        h1 = db.hash_password("MyPass#2026")
        h2 = db.hash_password("MyPass#2026")
        self.assertRegex(h1, r"^scrypt\$16384\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{64}$")
        self.assertRegex(h2, r"^scrypt\$16384\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{64}$")
        self.assertNotEqual(h1, h2)
        self.assertTrue(db.verify_password("MyPass#2026", h1))
        self.assertTrue(db.verify_password("MyPass#2026", h2))
        self.assertFalse(db.verify_password("WrongPass!", h1))
        for bad_hash in ("", "plaintext", "scrypt$1$8$1$aa$bb", "scrypt$bad$8$1$aa$bb", "scrypt$16384$0$1$aa$bb"):
            self.assertFalse(db.verify_password("MyPass#2026", bad_hash))

        owner = self.new_client()
        st, _ = owner.register("scryptuser", "SecretPass#99")
        self.assertEqual(st, 201)

        with db.connection_scope(self.db_path) as conn:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE username = 'scryptuser'"
            ).fetchone()
        self.assertIsNotNone(row)
        stored_hash = str(row[0])
        self.assertTrue(stored_hash.startswith("scrypt$16384$8$1$"))
        self.assertNotIn("SecretPass#99", stored_hash)
        self.assertTrue(db.verify_password("SecretPass#99", stored_hash))

    def test_auth_401_public_200_and_ssr_zero_leak(self) -> None:
        owner = self.new_client()
        st, _ = owner.register("secowner", "OwnerPass1!")
        self.assertEqual(st, 201)

        # Seed canary secrets and brand logo
        st, logo_res = owner.json("POST", "/api/photos", {"data": _TINY_PNG_B64, "width": 8, "height": 8})
        self.assertEqual(st, 201)
        logo_id = logo_res["photo_id"]

        st, part_ph = owner.json("POST", "/api/photos", {"data": _TINY_JPEG_B64, "width": 8, "height": 8})
        self.assertEqual(st, 201)
        part_photo_id = part_ph["photo_id"]

        st, man_res = owner.json("POST", "/api/manuals", {"data": _MINIMAL_PDF_B64, "filename": "secret_manual.pdf"})
        self.assertEqual(st, 201)
        manual_id = man_res["manual_pdf_id"]

        st, _ = owner.json(
            "PUT",
            "/api/branding",
            {"brand_name": "PublicSafeBrand", "logo_photo_id": logo_id},
        )
        self.assertEqual(st, 200)

        st, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "SEC-SET",
                "set_name": "TOPSECRET_SET_ALPHA_881",
                "notes": "SECRET_SET_NOTE_881",
                "purchase_price": 777.0,
                "photo_id": part_photo_id,
                "manual_pdf_id": manual_id,
            },
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/parts",
            {
                "part_id": "P-881",
                "part_name": "TOPSECRET_PART_BETA_882",
                "storage_location": "SECRET_BIN_882",
                "quantity": 5,
                "purchase_price": 123.45,
                "photo_id": part_photo_id,
            },
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/missing",
            {
                "missing_id": "E-881",
                "part_name": "TOPSECRET_MISSING_GAMMA_883",
                "notes": "SECRET_MISS_NOTE_883",
                "missing_quantity": 1,
            },
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/loans",
            {
                "item_type": "part",
                "item_id": "P-881",
                "quantity": 1,
                "recipient_or_location": "TOPSECRET_BORROWER_DELTA_884",
                "contact": "secret_phone_884",
            },
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/parts/P-881/remove",
            {
                "quantity": 1,
                "reason": "Sold",
                "related_person_place": "TOPSECRET_BUYER_EPSILON_885",
                "sale_price": 55.0,
            },
        )
        self.assertEqual(st, 200)

        st, _ = owner.json("POST", "/api/lookups", {"category": "Brands", "value": "TOPSECRET_BRAND_ZETA_886"})
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "PUT",
            "/api/settings",
            {"rebrickable_enabled": True, "rebrickable_api_key": "TOPSECRET_API_KEY_887"},
        )
        self.assertEqual(st, 200)

        # Wrong password and unknown username return 401
        anon = self.new_client()
        st, _ = anon.login("secowner", "WrongPassword!")
        self.assertEqual(st, 401)
        self.assertNotIn(db.SESSION_COOKIE_NAME, anon.cookies)

        st, _ = anon.login("nonexistent", "OwnerPass1!")
        self.assertEqual(st, 401)

        # Unauthenticated requests to protected endpoints return 401
        for method, path in (
            ("GET", "/api/auth/me"),
            ("GET", "/api/parts"),
            ("GET", "/api/parts/P-881"),
            ("GET", "/api/sets"),
            ("GET", "/api/sets/SEC-SET"),
            ("GET", "/api/missing"),
            ("GET", "/api/summary"),
            ("GET", "/api/loans"),
            ("GET", "/api/removals"),
            ("GET", "/api/lookups"),
            ("GET", "/api/settings"),
            ("GET", "/api/warehouses"),
            ("GET", "/api/rss-feeds"),
            ("GET", "/api/search-providers"),
            ("GET", "/api/label-templates"),
            ("GET", f"/api/photos/{part_photo_id}"),
            ("GET", f"/api/manuals/{manual_id}"),
            ("POST", "/api/parts"),
            ("POST", "/api/warehouses"),
        ):
            st, _ = anon.json(method, path, {} if method == "POST" else None)
            self.assertEqual(st, 401, msg=f"Expected 401 for {method} {path}")

        # Public endpoints remain 200
        st, health = anon.json("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertEqual(health, {"status": "ok", "database": "ok"})

        st, auth_st = anon.json("GET", "/api/auth/status")
        self.assertEqual(st, 200)
        self.assertEqual(auth_st["auth_mode"], "auth")
        self.assertFalse(auth_st["needs_setup"])
        self.assertFalse(auth_st["authenticated"])

        st, brand = anon.json("GET", "/api/branding")
        self.assertEqual(st, 200)
        self.assertEqual(brand["brand_name"], "PublicSafeBrand")

        st_logo, _, logo_bytes = anon.raw("GET", f"/api/photos/{logo_id}")
        self.assertEqual(st_logo, 200)
        self.assertEqual(logo_bytes, _TINY_PNG_BYTES)

        st_man, _, _ = anon.raw("GET", "/manifest.webmanifest")
        self.assertEqual(st_man, 200)

        # SSR GET / when logged out returns 200 with empty private arrays and zero leaks
        st_html, _, raw_html = anon.raw("GET", "/")
        self.assertEqual(st_html, 200)
        html_text = raw_html.decode("utf-8")
        self.assertIn("auth-gate-active", html_text)

        boot = _extract_ssr_initial_data(html_text)
        self.assertEqual(boot["auth"]["auth_mode"], "auth")
        self.assertFalse(boot["auth"]["authenticated"])
        self.assertIsNone(boot["auth"]["user"])
        self.assertEqual(boot["auth"]["warehouses"], [])
        self.assertEqual(boot["parts"], [])
        self.assertEqual(boot["sets"], [])
        self.assertEqual(boot["missing"], [])
        self.assertEqual(boot["loans"], [])
        self.assertEqual(boot["removals"], [])
        self.assertEqual(boot["lookups"], {})
        self.assertEqual(boot["summary"]["kpis"], {})
        self.assertEqual(boot["summary"]["brand_breakdown"], [])

        for canary in (
            "TOPSECRET_SET_ALPHA_881",
            "SECRET_SET_NOTE_881",
            "TOPSECRET_PART_BETA_882",
            "SECRET_BIN_882",
            "TOPSECRET_MISSING_GAMMA_883",
            "SECRET_MISS_NOTE_883",
            "TOPSECRET_BORROWER_DELTA_884",
            "secret_phone_884",
            "TOPSECRET_BUYER_EPSILON_885",
            "TOPSECRET_BRAND_ZETA_886",
            "TOPSECRET_API_KEY_887",
            part_photo_id,
            manual_id,
            "secret_manual.pdf",
        ):
            self.assertNotIn(canary, html_text, msg=f"SSR HTML leaked private canary: {canary}")

    def test_logout_invalidates_session_and_profile_updates(self) -> None:
        owner = self.new_client()
        st, _ = owner.register("profowner", "OwnerPass1!", display_name="Old Name", email="old@example.com")
        self.assertEqual(st, 201)
        saved_session_token = owner.cookies[db.SESSION_COOKIE_NAME]

        # Update display_name & email
        st, prof = owner.json(
            "PUT",
            "/api/auth/profile",
            {"display_name": "New Display Name", "email": "new@example.com"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(prof["user"]["display_name"], "New Display Name")
        self.assertEqual(prof["user"]["email"], "new@example.com")

        # Reject wrong current_password on password change -> 400
        st, err = owner.json(
            "PUT",
            "/api/auth/profile",
            {"current_password": "WrongOldPassword!", "new_password": "NewOwnerPass2!"},
        )
        self.assertEqual(st, 400)
        self.assertIn("error", err)

        # Update password with correct current_password -> 200
        st, _ = owner.json(
            "PUT",
            "/api/auth/profile",
            {"current_password": "OwnerPass1!", "new_password": "NewOwnerPass2!"},
        )
        self.assertEqual(st, 200)

        # Verify login fails with old password and succeeds with new password
        relogin = self.new_client()
        st, _ = relogin.login("profowner", "OwnerPass1!")
        self.assertEqual(st, 401)
        st, login_ok = relogin.login("profowner", "NewOwnerPass2!")
        self.assertEqual(st, 200)
        self.assertTrue(login_ok["authenticated"])
        self.assertEqual(login_ok["user"]["display_name"], "New Display Name")
        self.assertEqual(login_ok["user"]["email"], "new@example.com")

        # Logout clears cookies and invalidates the session token in DB
        st, out = owner.logout()
        self.assertEqual(st, 200)
        self.assertFalse(out["authenticated"])
        self.assertNotIn(db.SESSION_COOKIE_NAME, owner.cookies)
        self.assertNotIn(db.WAREHOUSE_COOKIE_NAME, owner.cookies)

        st, _ = owner.json("GET", "/api/auth/me")
        self.assertEqual(st, 401)

        # Replaying old raw session cookie manually still fails with 401
        replay_headers = {"Cookie": f"{db.SESSION_COOKIE_NAME}={saved_session_token}; {db.WAREHOUSE_COOKIE_NAME}=1"}
        st, _ = owner.json("GET", "/api/auth/me", extra_headers=replay_headers)
        self.assertEqual(st, 401)
        st, _ = owner.json("GET", "/api/parts", extra_headers=replay_headers)
        self.assertEqual(st, 401)

        with db.connection_scope(self.db_path) as conn:
            remaining_sessions = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id = ?",
                (out["user"]["id"] if out.get("user") else login_ok["user"]["id"],),
            ).fetchone()[0]
        # Only relogin's session remains; owner's logged-out session was deleted
        self.assertEqual(remaining_sessions, 1)


class D1MultiWarehouseIsolationTest(_BaseD1ServerTestCase):
    """Tests for strict multi-warehouse scoping across data, settings, media, XLSX import, and deletion."""

    def test_multi_warehouse_isolation_import_replace_and_delete(self) -> None:
        owner = self.new_client()
        st, _ = owner.register("whowner", "OwnerPass1!")
        self.assertEqual(st, 201)

        # 1. Populate Warehouse #1
        st, wh1_ph = owner.json("POST", "/api/photos", {"data": _TINY_PNG_B64, "width": 10, "height": 10})
        self.assertEqual(st, 201)
        wh1_photo_id = wh1_ph["photo_id"]

        st, wh1_inv = owner.json("POST", "/api/photos", {"data": _TINY_JPEG_B64, "width": 10, "height": 10})
        self.assertEqual(st, 201)
        wh1_inv_id = wh1_inv["photo_id"]

        st, wh1_man = owner.json("POST", "/api/manuals", {"data": _MINIMAL_PDF_B64, "filename": "wh1_manual.pdf"})
        self.assertEqual(st, 201)
        wh1_manual_id = wh1_man["manual_pdf_id"]

        st, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "WH1-SET",
                "set_name": "Warehouse 1 Fortress",
                "photo_id": wh1_photo_id,
                "receipt_photo_id": wh1_inv_id,
                "manual_pdf_id": wh1_manual_id,
                "purchase_price": 500.0,
            },
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/parts",
            {
                "part_id": "P-101",
                "part_name": "WH1 Unique Brick",
                "quantity": 10,
                "photo_id": wh1_photo_id,
                "receipt_photo_id": wh1_inv_id,
                "purchase_price": 40.0,
            },
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/missing",
            {"missing_id": "E-101", "part_name": "WH1 Missing Tile", "missing_quantity": 3},
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-101", "quantity": 2, "recipient_or_location": "WH1 Borrower"},
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/parts/P-101/remove",
            {"quantity": 2, "reason": "Sold", "sale_price": 80.0, "currency": "TRY"},
        )
        self.assertEqual(st, 200)

        st, _ = owner.json("POST", "/api/lookups", {"category": "Brands", "value": "WH1Brand"})
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "PUT",
            "/api/settings",
            {"brickset_enabled": True, "brickset_api_key": "wh1-brickset-secret", "rebrickable_enabled": False},
        )
        self.assertEqual(st, 200)

        st, wh1_feed = owner.json(
            "POST", "/api/rss-feeds", {"name": "WH1 Feed", "url": "https://example.com/wh1.xml"}
        )
        self.assertEqual(st, 201)

        st, wh1_tpl = owner.json(
            "POST",
            "/api/label-templates",
            {"name": "WH1 Label", "paper_mode": "roll", "label_width_mm": 50, "label_height_mm": 30},
        )
        self.assertEqual(st, 201)

        # 2. Create Warehouse #2 and switch to it
        st, wh2 = owner.json(
            "POST",
            "/api/warehouses",
            {"name": "Secondary Lab", "description": "Isolated Warehouse 2"},
        )
        self.assertEqual(st, 201)
        wh2_id = wh2["id"]
        self.assertGreater(wh2_id, 1)

        st, switched = owner.json("POST", f"/api/warehouses/{wh2_id}/switch", {})
        self.assertEqual(st, 200)
        self.assertEqual(switched["warehouse_id"], wh2_id)
        self.assertEqual(owner.cookies.get(db.WAREHOUSE_COOKIE_NAME), str(wh2_id))

        # Verify Warehouse #2 is completely isolated from Warehouse #1
        self.assertEqual(owner.json("GET", "/api/parts")[1]["items"], [])
        self.assertEqual(owner.json("GET", "/api/sets")[1]["items"], [])
        self.assertEqual(owner.json("GET", "/api/missing")[1]["items"], [])
        self.assertEqual(owner.json("GET", "/api/loans")[1]["items"], [])
        self.assertEqual(owner.json("GET", "/api/removals")[1]["items"], [])
        self.assertEqual(owner.json("GET", "/api/parts/P-101")[0], 404)
        self.assertEqual(owner.json("GET", "/api/sets/WH1-SET")[0], 404)
        self.assertEqual(owner.raw("GET", f"/api/photos/{wh1_photo_id}")[0], 404)
        self.assertEqual(owner.raw("GET", f"/api/photos/{wh1_inv_id}")[0], 404)
        self.assertEqual(owner.raw("GET", f"/api/manuals/{wh1_manual_id}")[0], 404)

        st, wh2_lookups = owner.json("GET", "/api/lookups")
        self.assertEqual(st, 200)
        self.assertNotIn("WH1Brand", [x["value"] for x in wh2_lookups["Brands"]])

        st, wh2_settings = owner.json("GET", "/api/settings")
        self.assertEqual(st, 200)
        self.assertFalse(wh2_settings["brickset_enabled"])
        self.assertFalse(wh2_settings["has_brickset_key"])
        self.assertFalse(wh2_settings["rebrickable_enabled"])
        self.assertFalse(wh2_settings["has_rebrickable_key"])
        self.assertNotIn(wh1_feed["id"], [f["id"] for f in wh2_settings["rss_feeds"]])
        self.assertNotIn(wh1_tpl["id"], [t["id"] for t in wh2_settings["label_templates"]])

        # 3. Populate Warehouse #2 with distinct records, settings, media
        st, wh2_ph = owner.json("POST", "/api/photos", {"data": _TINY_PNG_B64, "width": 12, "height": 12})
        self.assertEqual(st, 201)
        wh2_photo_id = wh2_ph["photo_id"]

        st, wh2_man = owner.json("POST", "/api/manuals", {"data": _MINIMAL_PDF_B64, "filename": "wh2_manual.pdf"})
        self.assertEqual(st, 201)
        wh2_manual_id = wh2_man["manual_pdf_id"]

        st, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "WH2-SET",
                "set_name": "Warehouse 2 Spaceship",
                "photo_id": wh2_photo_id,
                "manual_pdf_id": wh2_manual_id,
                "purchase_price": 333.0,
            },
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/parts",
            {"part_id": "P-201", "part_name": "WH2 Unique Slope", "quantity": 7, "photo_id": wh2_photo_id},
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/missing",
            {"missing_id": "E-201", "part_name": "WH2 Missing Slope", "missing_quantity": 1},
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-201", "quantity": 1, "recipient_or_location": "WH2 Borrower"},
        )
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "POST",
            "/api/parts/P-201/remove",
            {"quantity": 1, "reason": "Sold", "sale_price": 19.0, "currency": "USD"},
        )
        self.assertEqual(st, 200)

        st, _ = owner.json("POST", "/api/lookups", {"category": "Brands", "value": "WH2Brand"})
        self.assertEqual(st, 201)

        st, _ = owner.json(
            "PUT",
            "/api/settings",
            {"rebrickable_enabled": True, "rebrickable_api_key": "wh2-reb-secret"},
        )
        self.assertEqual(st, 200)

        st, wh2_feed = owner.json(
            "POST", "/api/rss-feeds", {"name": "WH2 Feed", "url": "https://example.com/wh2.xml"}
        )
        self.assertEqual(st, 201)

        st, wh2_tpl = owner.json(
            "POST",
            "/api/label-templates",
            {"name": "WH2 Label", "paper_mode": "roll", "label_width_mm": 60, "label_height_mm": 40},
        )
        self.assertEqual(st, 201)

        st, wh2_summary = owner.json("GET", "/api/summary")
        self.assertEqual(st, 200)
        self.assertEqual(wh2_summary["kpis"]["total_sets"], 1)
        self.assertEqual(wh2_summary["kpis"]["total_parts_in_stock"], 6)
        self.assertEqual(wh2_summary["kpis"]["sales_totals"], {"USD": 19.0})
        self.assertEqual(owner.raw("GET", f"/api/photos/{wh2_photo_id}")[0], 200)
        self.assertEqual(owner.raw("GET", f"/api/manuals/{wh2_manual_id}")[0], 200)

        # Switch to WH1 and verify WH2 data is invisible
        st, _ = owner.json("POST", "/api/warehouses/1/switch", {})
        self.assertEqual(st, 200)
        self.assertEqual([p["part_id"] for p in owner.json("GET", "/api/parts")[1]["items"]], ["P-101"])
        self.assertEqual([s["set_code"] for s in owner.json("GET", "/api/sets")[1]["items"]], ["WH1-SET"])
        self.assertEqual(owner.raw("GET", f"/api/photos/{wh2_photo_id}")[0], 404)
        self.assertEqual(owner.raw("GET", f"/api/manuals/{wh2_manual_id}")[0], 404)
        wh1_summary = owner.json("GET", "/api/summary")[1]
        self.assertEqual(wh1_summary["kpis"]["sales_totals"], {"TRY": 80.0})

        # 4. Import XLSX with replace=True in Warehouse #2 -> leaves Warehouse #1 100% intact
        st, _ = owner.json("POST", f"/api/warehouses/{wh2_id}/switch", {})
        self.assertEqual(st, 200)
        wh2_xlsx = _build_minimal_xlsx(
            {
                "Lists": [["Brands"], ["WH2ImportedBrand"]],
                "Sets": [["Set Code", "Brand", "Set Name"], ["WH2-IMP-1", "WH2ImportedBrand", "Imported Set"]],
                "Parça Envanteri": [
                    ["Kayıt ID", "Brand", "Parça Adı / Açıklama", "Mevcut Adet"],
                    ["P-901", "WH2ImportedBrand", "WH2 Imported Brick", "25"],
                ],
                "Missing Parts": [
                    ["Missing ID", "İlgili Set Kodu", "Brand", "Parça Adı / Açıklama", "Missing Qty"],
                    ["E-901", "WH2-IMP-1", "WH2ImportedBrand", "WH2 Imported Missing", "4"],
                ],
            }
        )
        st, imp = owner.json(
            "POST",
            "/api/import/xlsx",
            {"data": base64.b64encode(wh2_xlsx).decode("ascii"), "replace": True},
        )
        self.assertEqual(st, 200)
        self.assertEqual(imp["imported"]["sets"], 1)
        self.assertEqual(imp["imported"]["parts"], 1)
        self.assertEqual(imp["imported"]["missing_parts"], 1)

        self.assertEqual([s["set_code"] for s in owner.json("GET", "/api/sets")[1]["items"]], ["WH2-IMP-1"])
        self.assertEqual([p["part_id"] for p in owner.json("GET", "/api/parts")[1]["items"]], ["P-901"])
        self.assertEqual([m["missing_id"] for m in owner.json("GET", "/api/missing")[1]["items"]], ["E-901"])
        self.assertEqual(owner.raw("GET", f"/api/photos/{wh2_photo_id}")[0], 404)
        self.assertEqual(owner.raw("GET", f"/api/manuals/{wh2_manual_id}")[0], 404)

        # Verify Warehouse #1 was completely untouched by WH2 replace=True import
        st, _ = owner.json("POST", "/api/warehouses/1/switch", {})
        self.assertEqual(st, 200)
        self.assertEqual([s["set_code"] for s in owner.json("GET", "/api/sets")[1]["items"]], ["WH1-SET"])
        self.assertEqual([p["part_id"] for p in owner.json("GET", "/api/parts")[1]["items"]], ["P-101"])
        self.assertEqual([m["missing_id"] for m in owner.json("GET", "/api/missing")[1]["items"]], ["E-101"])
        self.assertEqual(len(owner.json("GET", "/api/loans")[1]["items"]), 1)
        self.assertEqual(len(owner.json("GET", "/api/removals")[1]["items"]), 1)
        self.assertIn("WH1Brand", [x["value"] for x in owner.json("GET", "/api/lookups")[1]["Brands"]])
        self.assertEqual(owner.raw("GET", f"/api/photos/{wh1_photo_id}")[0], 200)
        self.assertEqual(owner.raw("GET", f"/api/photos/{wh1_inv_id}")[0], 200)
        self.assertEqual(owner.raw("GET", f"/api/manuals/{wh1_manual_id}")[0], 200)
        wh1_set_after = owner.json("GET", "/api/settings")[1]
        self.assertTrue(wh1_set_after["brickset_enabled"])
        self.assertTrue(wh1_set_after["has_brickset_key"])
        self.assertIn(wh1_feed["id"], [f["id"] for f in wh1_set_after["rss_feeds"]])
        self.assertIn(wh1_tpl["id"], [t["id"] for t in wh1_set_after["label_templates"]])

        # 5. Delete Warehouse #2 (while active on WH2) -> cleans WH2, preserves WH1, blocks last warehouse delete
        st, _ = owner.json("POST", f"/api/warehouses/{wh2_id}/switch", {})
        self.assertEqual(st, 200)
        st, del_wh2 = owner.json("DELETE", f"/api/warehouses/{wh2_id}")
        self.assertEqual(st, 200)
        self.assertEqual(del_wh2["deleted"], wh2_id)
        self.assertEqual(del_wh2["warehouse_id"], 1)
        self.assertEqual(owner.cookies.get(db.WAREHOUSE_COOKIE_NAME), "1")

        with db.connection_scope(self.db_path) as conn:
            for tbl in (
                "parts",
                "sets",
                "missing_parts",
                "loans",
                "inventory_removals",
                "lookup_options",
                "photos",
                "manuals",
                "warehouse_settings",
                "warehouse_members",
            ):
                cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE warehouse_id = ?", (wh2_id,)).fetchone()[0]
                self.assertEqual(cnt, 0, msg=f"Expected 0 remaining rows in {tbl} for deleted WH2")
            wh_cnt = conn.execute("SELECT COUNT(*) FROM warehouses WHERE id = ?", (wh2_id,)).fetchone()[0]
            self.assertEqual(wh_cnt, 0)

        # WH1 still intact
        self.assertEqual([s["set_code"] for s in owner.json("GET", "/api/sets")[1]["items"]], ["WH1-SET"])
        self.assertEqual([p["part_id"] for p in owner.json("GET", "/api/parts")[1]["items"]], ["P-101"])

        # Cannot delete last remaining warehouse -> 400
        st, err_last = owner.json("DELETE", "/api/warehouses/1")
        self.assertEqual(st, 400)
        self.assertIn("error", err_last)


class D1RbacMatrixAndDynamicToggleTest(_BaseD1ServerTestCase):
    """Tests for Role x Feature RBAC matrix, price/invoice masking, restricted editor, and live toggles."""

    def test_member_onboarding_viewer_rbac_matrix_and_price_masking(self) -> None:
        owner = self.new_client()
        st, reg = owner.register("matowner", "OwnerPass1!")
        self.assertEqual(st, 201)
        owner_id = reg["user"]["id"]

        # Seed Warehouse #1 data, media, brand logo, and integrations
        part_photo_id = owner.json("POST", "/api/photos", {"data": _TINY_PNG_B64, "width": 16, "height": 16})[1]["photo_id"]
        invoice_photo_id = owner.json("POST", "/api/photos", {"data": _TINY_JPEG_B64, "width": 16, "height": 16})[1]["photo_id"]
        brand_logo_id = owner.json("POST", "/api/photos", {"data": _TINY_PNG_B64, "width": 32, "height": 32})[1]["photo_id"]
        manual_id = owner.json("POST", "/api/manuals", {"data": _MINIMAL_PDF_B64, "filename": "m1.pdf"})[1]["manual_pdf_id"]

        self.assertEqual(
            owner.json("PUT", "/api/branding", {"brand_name": "MatrixBrand", "logo_photo_id": brand_logo_id})[0],
            200,
        )
        self.assertEqual(
            owner.json(
                "PUT",
                "/api/settings",
                {
                    "bricklink_xml_export_enabled": True,
                    "rebrickable_enabled": True,
                    "rebrickable_api_key": "reb-secret",
                },
            )[0],
            200,
        )

        self.assertEqual(
            owner.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "SET-M1",
                    "set_name": "Matrix Modular",
                    "purchase_price": 1500.0,
                    "currency": "EUR",
                    "photo_id": part_photo_id,
                    "receipt_photo_id": invoice_photo_id,
                    "manual_pdf_id": manual_id,
                },
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "POST",
                "/api/parts",
                {
                    "part_id": "P-M1",
                    "part_name": "Matrix Slope",
                    "quantity": 10,
                    "set_connection": "Belongs to Set",
                    "linked_set_code": "SET-M1",
                    "purchase_price": 250.75,
                    "currency": "USD",
                    "photo_id": part_photo_id,
                    "receipt_photo_id": invoice_photo_id,
                },
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "POST",
                "/api/missing",
                {"missing_id": "E-M1", "related_set_code": "SET-M1", "part_name": "Matrix Missing", "missing_quantity": 1},
            )[0],
            201,
        )
        st_loan, loan_res = owner.json(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-M1", "quantity": 2, "recipient_or_location": "Friend A"},
        )
        self.assertEqual(st_loan, 201)
        loan_id = loan_res["id"]

        st_rem, rem_res = owner.json(
            "POST",
            "/api/parts/P-M1/remove",
            {"quantity": 2, "reason": "Sold", "sale_price": 99.5, "currency": "TRY"},
        )
        self.assertEqual(st_rem, 200)
        rem_id = rem_res["removal"]["id"]

        custom_lookup_id = owner.json("POST", "/api/lookups", {"category": "Brands", "value": "CustomBrandM1"})[1]["id"]
        custom_tpl_id = owner.json(
            "POST",
            "/api/label-templates",
            {"name": "Matrix Label", "paper_mode": "roll", "label_width_mm": 50, "label_height_mm": 30},
        )[1]["id"]
        custom_feed_id = owner.json(
            "POST", "/api/rss-feeds", {"name": "Matrix Feed", "url": "https://example.com/m.xml"}
        )[1]["id"]
        custom_sp_id = owner.json(
            "POST",
            "/api/search-providers",
            {"name": "Matrix Search", "url_template": "https://example.com/s?q={query}", "scope": "both"},
        )[1]["id"]

        # Nonexistent user without password fails with 400
        st, _ = owner.json(
            "POST",
            "/api/warehouses/1/members",
            {"username": "ghost_user", "role": "viewer"},
        )
        self.assertEqual(st, 400)

        # Inline user creation with password (viewer)
        st, created_viewer = owner.json(
            "POST",
            "/api/warehouses/1/members",
            {
                "username": "viewer_inline",
                "role": "viewer",
                "password": "ViewerPass1!",
                "display_name": "Viewer Inline",
                "email": "viewer@example.com",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(created_viewer["role"], "viewer")
        viewer_uid = created_viewer["user_id"]

        # Register existing user independently (enable public registration first), then add without password (editor)
        self.assertEqual(owner.json("PUT", "/api/settings", {"allow_public_registration": True})[0], 200)
        editor_reg_client = self.new_client()
        st, _ = editor_reg_client.register("editor_existing", "EditorPass1!")
        self.assertEqual(st, 201)

        st, added_editor = owner.json(
            "POST",
            "/api/warehouses/1/members",
            {"username": "editor_existing", "role": "editor"},
        )
        self.assertEqual(st, 201)
        self.assertEqual(added_editor["role"], "editor")

        # Cannot demote primary owner -> 400
        st, _ = owner.json("PUT", f"/api/warehouses/1/members/{owner_id}", {"role": "editor"})
        self.assertEqual(st, 400)

        # Login as viewer and test ALL RBAC 403 restrictions under default matrix
        viewer = self.new_client()
        st, v_login = viewer.login("viewer_inline", "ViewerPass1!")
        self.assertEqual(st, 200)
        self.assertEqual(v_login["role"], "viewer")
        self.assertFalse(any(v_login["permissions"].values()))

        dummy_xlsx_b64 = base64.b64encode(
            _build_minimal_xlsx({"Sets": [["Set Code", "Set Name"], ["X-1", "X"]]})
        ).decode("ascii")

        blocked_calls: list[tuple[str, str, dict[str, Any] | None]] = [
            # manage_inventory
            ("POST", "/api/parts", {"part_name": "Blocked"}),
            ("PUT", "/api/parts/P-M1", {"part_name": "Blocked Update"}),
            ("DELETE", "/api/parts/P-M1", None),
            ("POST", "/api/parts/P-M1/remove", {"reason": "Kayıp / Bulunamıyor", "quantity": 1}),
            ("POST", "/api/sets", {"set_code": "S-BLK", "set_name": "Blocked Set"}),
            ("PUT", "/api/sets/SET-M1", {"set_name": "Blocked Set Update"}),
            ("DELETE", "/api/sets/SET-M1", None),
            ("POST", "/api/sets/SET-M1/remove", {"reason": "Kayıp / Bulunamıyor"}),
            ("POST", f"/api/removals/{rem_id}/restore", {}),
            ("POST", "/api/missing", {"part_name": "Blocked Missing"}),
            ("PUT", "/api/missing/E-M1", {"part_name": "Blocked Missing Update"}),
            ("DELETE", "/api/missing/E-M1", None),
            ("POST", "/api/photos", {"data": _TINY_PNG_B64}),
            ("DELETE", f"/api/photos/{part_photo_id}", None),
            ("POST", "/api/manuals", {"data": _MINIMAL_PDF_B64, "filename": "b.pdf"}),
            ("DELETE", f"/api/manuals/{manual_id}", None),
            ("POST", "/api/barcodes/generate", {"scope": "parts", "ids": ["P-M1"]}),
            ("GET", "/api/integrations/lookup?type=part&code=3001", None),
            # manage_loans
            ("POST", "/api/loans", {"item_type": "part", "item_id": "P-M1", "recipient_or_location": "No"}),
            ("POST", f"/api/loans/{loan_id}/return", {}),
            ("DELETE", f"/api/loans/{loan_id}", None),
            # export_data / import_data
            ("GET", "/api/export/parts.csv", None),
            ("GET", "/api/export/sets.csv", None),
            ("GET", "/api/export/missing.csv", None),
            ("GET", "/api/export/missing_bricklink.xml", None),
            ("GET", "/api/templates/import.xlsx", None),
            ("POST", "/api/import/xlsx", {"data": dummy_xlsx_b64, "replace": False}),
            # print_labels / manage_integrations
            ("POST", "/api/label-templates", {"name": "Blocked Tpl", "paper_mode": "roll", "label_width_mm": 50, "label_height_mm": 30}),
            ("PUT", f"/api/label-templates/{custom_tpl_id}", {"name": "Blocked Tpl Upd"}),
            ("DELETE", f"/api/label-templates/{custom_tpl_id}", None),
            ("POST", "/api/label-templates/reset", {}),
            # manage_lookups
            ("POST", "/api/lookups", {"category": "Brands", "value": "BlockedBrand"}),
            ("PUT", f"/api/lookups/{custom_lookup_id}", {"label_tr": "Blocked"}),
            ("DELETE", f"/api/lookups/{custom_lookup_id}", None),
            # manage_integrations
            ("PUT", "/api/settings", {"rss_news_enabled": True}),
            ("POST", "/api/rss-feeds", {"name": "Blk", "url": "https://example.com/b.xml"}),
            ("PUT", f"/api/rss-feeds/{custom_feed_id}", {"name": "Blk2"}),
            ("DELETE", f"/api/rss-feeds/{custom_feed_id}", None),
            ("POST", "/api/search-providers", {"name": "BlkSP", "url_template": "https://example.com/?q={query}"}),
            ("PUT", f"/api/search-providers/{custom_sp_id}", {"name": "BlkSP2"}),
            ("DELETE", f"/api/search-providers/{custom_sp_id}", None),
            # Owner-only
            ("PUT", "/api/branding", {"brand_name": "HackedBrand"}),
            ("POST", "/api/branding/reset", {}),
            ("PUT", "/api/warehouses/1", {"name": "Hacked WH"}),
            ("DELETE", "/api/warehouses/1", None),
            ("PUT", "/api/warehouses/1/permissions", {"viewer": {"manage_inventory": True}}),
            ("POST", "/api/warehouses/1/members", {"username": "editor_existing", "role": "owner"}),
            ("PUT", f"/api/warehouses/1/members/{viewer_uid}", {"role": "owner"}),
            ("DELETE", f"/api/warehouses/1/members/{viewer_uid}", None),
        ]
        for method, path, body in blocked_calls:
            st, _ = viewer.json(method, path, body)
            self.assertEqual(st, 403, msg=f"Expected 403 for viewer on {method} {path}")

        # Price & invoice fields stripped on API endpoints for viewer
        st, v_parts = viewer.json("GET", "/api/parts")
        self.assertEqual(st, 200)
        vp = v_parts["items"][0]
        self.assertIsNone(vp["purchase_price"])
        self.assertEqual(vp["currency"], "")
        self.assertEqual(vp["receipt_photo_id"], "")
        self.assertEqual(vp["receipt_photo_url"], "")
        self.assertEqual(vp["photo_id"], part_photo_id)
        self.assertEqual(vp["photo_url"], f"/api/photos/{part_photo_id}")

        st, v_part_det = viewer.json("GET", "/api/parts/P-M1")
        self.assertEqual(st, 200)
        self.assertIsNone(v_part_det["part"]["purchase_price"])
        self.assertEqual(v_part_det["part"]["currency"], "")
        self.assertEqual(v_part_det["part"]["receipt_photo_id"], "")
        self.assertEqual(v_part_det["part"]["receipt_photo_url"], "")
        self.assertIsNone(v_part_det["removals"][0]["sale_price"])
        self.assertEqual(v_part_det["removals"][0]["currency"], "")

        st, v_sets = viewer.json("GET", "/api/sets")
        self.assertEqual(st, 200)
        vs = v_sets["items"][0]
        self.assertIsNone(vs["purchase_price"])
        self.assertEqual(vs["currency"], "")
        self.assertEqual(vs["receipt_photo_id"], "")
        self.assertEqual(vs["receipt_photo_url"], "")

        st, v_set_det = viewer.json("GET", "/api/sets/SET-M1")
        self.assertEqual(st, 200)
        self.assertIsNone(v_set_det["set"]["purchase_price"])
        self.assertEqual(v_set_det["set"]["currency"], "")
        self.assertEqual(v_set_det["set"]["receipt_photo_id"], "")
        self.assertEqual(v_set_det["set"]["receipt_photo_url"], "")
        self.assertIsNone(v_set_det["parts"][0]["purchase_price"])
        self.assertEqual(v_set_det["parts"][0]["receipt_photo_id"], "")

        st, v_removals = viewer.json("GET", "/api/removals")
        self.assertEqual(st, 200)
        self.assertIsNone(v_removals["items"][0]["sale_price"])
        self.assertEqual(v_removals["items"][0]["currency"], "")

        st, v_summary = viewer.json("GET", "/api/summary")
        self.assertEqual(st, 200)
        self.assertEqual(v_summary["kpis"]["sales_totals"], {})

        # SSR #ssr-initial-data also masks prices & invoice fields for viewer
        st_html, _, raw_html = viewer.raw("GET", "/")
        self.assertEqual(st_html, 200)
        html_text = raw_html.decode("utf-8")
        boot = _extract_ssr_initial_data(html_text)
        self.assertIsNone(boot["parts"][0]["purchase_price"])
        self.assertEqual(boot["parts"][0]["currency"], "")
        self.assertEqual(boot["parts"][0]["receipt_photo_id"], "")
        self.assertEqual(boot["parts"][0]["receipt_photo_url"], "")
        self.assertIsNone(boot["sets"][0]["purchase_price"])
        self.assertEqual(boot["sets"][0]["receipt_photo_id"], "")
        self.assertIsNone(boot["removals"][0]["sale_price"])
        self.assertEqual(boot["removals"][0]["currency"], "")
        self.assertEqual(boot["summary"]["kpis"]["sales_totals"], {})
        self.assertNotIn(invoice_photo_id, json.dumps(boot))

        # Invoice photo blocked (403) while non-invoice photo (200), manual (200), and public brand logo (200) work
        self.assertEqual(viewer.raw("GET", f"/api/photos/{invoice_photo_id}")[0], 403)
        self.assertEqual(viewer.raw("GET", f"/api/photos/{part_photo_id}")[0], 200)
        self.assertEqual(viewer.raw("GET", f"/api/manuals/{manual_id}")[0], 200)
        self.assertEqual(viewer.raw("GET", f"/api/photos/{brand_logo_id}")[0], 200)
        anon = self.new_client()
        self.assertEqual(anon.raw("GET", f"/api/photos/{brand_logo_id}")[0], 200)

    def test_restricted_editor_preserves_existing_prices_and_invoice_photos(self) -> None:
        owner = self.new_client()
        self.assertEqual(owner.register("edowner", "OwnerPass1!")[0], 201)

        inv_id = owner.json("POST", "/api/photos", {"data": _TINY_JPEG_B64})[1]["photo_id"]
        part_ph_id = owner.json("POST", "/api/photos", {"data": _TINY_PNG_B64})[1]["photo_id"]

        self.assertEqual(
            owner.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "SET-E1",
                    "set_name": "Original Set Name",
                    "purchase_price": 1200.0,
                    "currency": "USD",
                    "receipt_photo_id": inv_id,
                    "photo_id": part_ph_id,
                },
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "POST",
                "/api/parts",
                {
                    "part_id": "P-E1",
                    "part_name": "Original Part Name",
                    "quantity": 10,
                    "purchase_price": 350.25,
                    "currency": "EUR",
                    "receipt_photo_id": inv_id,
                    "photo_id": part_ph_id,
                },
            )[0],
            201,
        )

        # Register editor (enable public registration first) and add to Warehouse #1
        self.assertEqual(owner.json("PUT", "/api/settings", {"allow_public_registration": True})[0], 200)
        editor = self.new_client()
        self.assertEqual(editor.register("restricted_ed", "EditorPass1!")[0], 201)
        self.assertEqual(
            owner.json("POST", "/api/warehouses/1/members", {"username": "restricted_ed", "role": "editor"})[0],
            201,
        )

        # Restrict editor's view_prices_invoices while keeping manage_inventory=True
        st, mat_res = owner.json(
            "PUT",
            "/api/warehouses/1/permissions",
            {"editor": {"view_prices_invoices": False}},
        )
        self.assertEqual(st, 200)
        self.assertFalse(mat_res["visibility_matrix"]["editor"]["view_prices_invoices"])
        self.assertTrue(mat_res["visibility_matrix"]["editor"]["manage_inventory"])

        st, sw = editor.json("POST", "/api/warehouses/1/switch", {})
        self.assertEqual(st, 200)
        self.assertEqual(sw["role"], "editor")
        self.assertFalse(sw["permissions"]["view_prices_invoices"])
        self.assertTrue(sw["permissions"]["manage_inventory"])

        # Editor blocked on invoice photo and disabled features (import_data, manage_integrations, owner-only)
        self.assertEqual(editor.raw("GET", f"/api/photos/{inv_id}")[0], 403)
        dummy_xlsx = base64.b64encode(
            _build_minimal_xlsx({"Sets": [["Set Code", "Set Name"], ["X-2", "X2"]]})
        ).decode("ascii")
        self.assertEqual(editor.json("POST", "/api/import/xlsx", {"data": dummy_xlsx})[0], 403)
        self.assertEqual(editor.json("PUT", "/api/settings", {"rss_news_enabled": True})[0], 403)
        self.assertEqual(editor.json("PUT", "/api/branding", {"brand_name": "Nope"})[0], 403)
        self.assertEqual(editor.json("PUT", "/api/warehouses/1/permissions", {"viewer": {"manage_loans": True}})[0], 403)

        # Editor CAN export CSV and manage lookups
        self.assertEqual(editor.raw("GET", "/api/export/parts.csv")[0], 200)
        self.assertEqual(
            editor.json("POST", "/api/lookups", {"category": "Brands", "value": "EditorAddedBrand"})[0],
            201,
        )

        # Editor updates part & set (even attempting to pass price/invoice fields) -> masked in response, preserved in DB
        st, upd_part = editor.json(
            "PUT",
            "/api/parts/P-E1",
            {
                "part_name": "Editor Updated Brick",
                "quantity": 15,
                "purchase_price": 0,
                "currency": "GBP",
                "receipt_photo_id": "",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(upd_part["part_name"], "Editor Updated Brick")
        self.assertEqual(upd_part["quantity"], 15)
        self.assertIsNone(upd_part["purchase_price"])
        self.assertEqual(upd_part["receipt_photo_id"], "")

        st, upd_set = editor.json(
            "PUT",
            "/api/sets/SET-E1",
            {
                "set_name": "Editor Updated Set",
                "purchase_price": 1.0,
                "receipt_photo_id": "",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(upd_set["set_name"], "Editor Updated Set")
        self.assertIsNone(upd_set["purchase_price"])

        # Owner verifies DB preserved original prices, currencies, and invoice photo IDs
        st, owner_part = owner.json("GET", "/api/parts/P-E1")
        self.assertEqual(st, 200)
        self.assertEqual(owner_part["part"]["part_name"], "Editor Updated Brick")
        self.assertEqual(owner_part["part"]["quantity"], 15)
        self.assertEqual(owner_part["part"]["purchase_price"], 350.25)
        self.assertEqual(owner_part["part"]["currency"], "EUR")
        self.assertEqual(owner_part["part"]["receipt_photo_id"], inv_id)

        st, owner_set = owner.json("GET", "/api/sets/SET-E1")
        self.assertEqual(st, 200)
        self.assertEqual(owner_set["set"]["set_name"], "Editor Updated Set")
        self.assertEqual(owner_set["set"]["purchase_price"], 1200.0)
        self.assertEqual(owner_set["set"]["currency"], "USD")
        self.assertEqual(owner_set["set"]["receipt_photo_id"], inv_id)

    def test_dynamic_rbac_toggle_without_relogin(self) -> None:
        owner = self.new_client()
        self.assertEqual(owner.register("dynowner", "OwnerPass1!")[0], 201)

        inv_id = owner.json("POST", "/api/photos", {"data": _TINY_JPEG_B64})[1]["photo_id"]
        self.assertEqual(
            owner.json(
                "POST",
                "/api/parts",
                {
                    "part_id": "P-D1",
                    "part_name": "Dynamic Brick",
                    "quantity": 10,
                    "purchase_price": 88.5,
                    "currency": "USD",
                    "receipt_photo_id": inv_id,
                },
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "POST",
                "/api/parts/P-D1/remove",
                {"quantity": 2, "reason": "Sold", "sale_price": 44.0, "currency": "USD"},
            )[0],
            200,
        )
        self.assertEqual(
            owner.json(
                "POST",
                "/api/warehouses/1/members",
                {"username": "dyn_viewer", "role": "viewer", "password": "ViewerPass1!"},
            )[0],
            201,
        )

        viewer = self.new_client()
        self.assertEqual(viewer.login("dyn_viewer", "ViewerPass1!")[0], 200)
        initial_cookie = viewer.cookies[db.SESSION_COOKIE_NAME]

        # Before toggle: prices hidden, invoice 403, loans 403, inventory 403
        self.assertIsNone(viewer.json("GET", "/api/parts/P-D1")[1]["part"]["purchase_price"])
        self.assertEqual(viewer.raw("GET", f"/api/photos/{inv_id}")[0], 403)
        self.assertEqual(
            viewer.json("POST", "/api/loans", {"item_type": "part", "item_id": "P-D1", "recipient_or_location": "A"})[0],
            403,
        )
        self.assertEqual(viewer.json("POST", "/api/parts", {"part_name": "Blocked"})[0], 403)

        # Owner dynamically grants view_prices_invoices + manage_loans to viewer
        st, upd = owner.json(
            "PUT",
            "/api/warehouses/1/permissions",
            {"visibility_matrix": {"viewer": {"view_prices_invoices": True, "manage_loans": True}}},
        )
        self.assertEqual(st, 200)
        self.assertTrue(upd["visibility_matrix"]["viewer"]["view_prices_invoices"])
        self.assertTrue(upd["visibility_matrix"]["viewer"]["manage_loans"])
        self.assertFalse(upd["visibility_matrix"]["viewer"]["manage_inventory"])

        # Same viewer session WITHOUT re-login immediately sees updated permissions
        self.assertEqual(viewer.cookies[db.SESSION_COOKIE_NAME], initial_cookie)
        st, me = viewer.json("GET", "/api/auth/me")
        self.assertEqual(st, 200)
        self.assertTrue(me["permissions"]["view_prices_invoices"])
        self.assertTrue(me["permissions"]["manage_loans"])
        self.assertFalse(me["permissions"]["manage_inventory"])

        st, p_det = viewer.json("GET", "/api/parts/P-D1")
        self.assertEqual(st, 200)
        self.assertEqual(p_det["part"]["purchase_price"], 88.5)
        self.assertEqual(p_det["part"]["currency"], "USD")
        self.assertEqual(p_det["part"]["receipt_photo_id"], inv_id)
        self.assertEqual(p_det["part"]["receipt_photo_url"], f"/api/photos/{inv_id}")

        st, rems = viewer.json("GET", "/api/removals")
        self.assertEqual(st, 200)
        self.assertEqual(rems["items"][0]["sale_price"], 44.0)

        st, summary = viewer.json("GET", "/api/summary")
        self.assertEqual(st, 200)
        self.assertEqual(summary["kpis"]["sales_totals"], {"USD": 44.0})

        st_html, _, raw_html = viewer.raw("GET", "/")
        self.assertEqual(st_html, 200)
        boot = _extract_ssr_initial_data(raw_html.decode("utf-8"))
        self.assertEqual(boot["parts"][0]["purchase_price"], 88.5)
        self.assertEqual(boot["parts"][0]["receipt_photo_id"], inv_id)

        self.assertEqual(viewer.raw("GET", f"/api/photos/{inv_id}")[0], 200)

        # Viewer can now create and return loans
        st, created_loan = viewer.json(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-D1", "quantity": 2, "recipient_or_location": "Friend B"},
        )
        self.assertEqual(st, 201)
        loan_id = created_loan["id"]
        self.assertEqual(created_loan["status"], "On Loan")

        st, returned_loan = viewer.json("POST", f"/api/loans/{loan_id}/return", {})
        self.assertEqual(st, 200)
        self.assertEqual(returned_loan["status"], "Returned")

        # Viewer is STILL blocked on manage_inventory
        self.assertEqual(viewer.json("POST", "/api/parts", {"part_name": "Still Blocked"})[0], 403)
        self.assertEqual(viewer.json("PUT", "/api/parts/P-D1", {"part_name": "Still Blocked"})[0], 403)
        self.assertEqual(viewer.json("DELETE", "/api/parts/P-D1")[0], 403)


class D1CrossWarehouseAuthorizationTest(_BaseD1ServerTestCase):
    """Tests ensuring users cannot access, switch to, or administer unauthorized warehouses."""

    def test_cross_warehouse_access_returns_403_and_blocks_cookie_tampering(self) -> None:
        owner = self.new_client()
        self.assertEqual(owner.register("cross_owner", "OwnerPass1!")[0], 201)
        self.assertEqual(
            owner.json("POST", "/api/parts", {"part_id": "P-WH1", "part_name": "WH1 Private Part"})[0],
            201,
        )

        # Public 2nd-user registration is disabled (403) by default
        user2 = self.new_client()
        st_blocked, _ = user2.register("user2", "User2Pass1!", display_name="User Two")
        self.assertEqual(st_blocked, 403)

        # Admin explicitly enables public registration -> 2nd user receives personal warehouse #2
        self.assertEqual(owner.json("PUT", "/api/settings", {"allow_public_registration": True})[0], 200)
        st, u2_reg = user2.register("user2", "User2Pass1!", display_name="User Two")
        self.assertEqual(st, 201)
        wh2_id = u2_reg["warehouse_id"]
        self.assertEqual(wh2_id, 2)
        self.assertEqual(u2_reg["role"], "owner")

        # Non-admin Warehouse #2 owner cannot modify global branding
        self.assertEqual(user2.json("PUT", "/api/branding", {"brand_name": "HijackedBrand"})[0], 403)
        self.assertEqual(user2.json("POST", "/api/branding/reset", {})[0], 403)

        # user2 sees only their own warehouse and cannot reach Warehouse #1
        st, u2_whs = user2.json("GET", "/api/warehouses")
        self.assertEqual(st, 200)
        self.assertEqual([w["id"] for w in u2_whs["items"]], [wh2_id])
        self.assertEqual(user2.json("GET", "/api/parts")[1]["items"], [])

        for method, path, body in (
            ("POST", "/api/warehouses/1/switch", {}),
            ("GET", "/api/warehouses/1/members", None),
            ("POST", "/api/warehouses/1/members", {"username": "user2", "role": "editor"}),
            ("PUT", "/api/warehouses/1/members/1", {"role": "viewer"}),
            ("DELETE", "/api/warehouses/1/members/1", None),
            ("GET", "/api/warehouses/1/permissions", None),
            ("PUT", "/api/warehouses/1/permissions", {"viewer": {"manage_inventory": True}}),
            ("PUT", "/api/warehouses/1", {"name": "Tampered"}),
            ("DELETE", "/api/warehouses/1", None),
        ):
            st, _ = user2.json(method, path, body)
            self.assertEqual(st, 403, msg=f"Expected 403 for user2 on {method} {path}")

        # Tampering with app_warehouse=1 cookie does not grant access to Warehouse #1
        tampered_cookie = f"{db.SESSION_COOKIE_NAME}={user2.cookies[db.SESSION_COOKIE_NAME]}; {db.WAREHOUSE_COOKIE_NAME}=1"
        st, me_tampered = user2.json("GET", "/api/auth/me", extra_headers={"Cookie": tampered_cookie})
        self.assertEqual(st, 200)
        self.assertEqual(me_tampered["warehouse_id"], wh2_id)
        st, parts_tampered = user2.json("GET", "/api/parts", extra_headers={"Cookie": tampered_cookie})
        self.assertEqual(st, 200)
        self.assertEqual(parts_tampered["items"], [])

        # Owner creates Warehouse #3 and adds user2 ONLY to Warehouse #3 as editor
        st, wh3 = owner.json("POST", "/api/warehouses", {"name": "Shared WH3"})
        self.assertEqual(st, 201)
        wh3_id = wh3["id"]
        self.assertEqual(
            owner.json("POST", f"/api/warehouses/{wh3_id}/members", {"username": "user2", "role": "editor"})[0],
            201,
        )

        # user2 can switch to WH3 and inspect its members/permissions, but not owner-only actions or WH1
        st, sw3 = user2.json("POST", f"/api/warehouses/{wh3_id}/switch", {})
        self.assertEqual(st, 200)
        self.assertEqual(sw3["warehouse_id"], wh3_id)
        self.assertEqual(sw3["role"], "editor")
        self.assertEqual(user2.json("GET", f"/api/warehouses/{wh3_id}/members")[0], 200)
        self.assertEqual(user2.json("GET", f"/api/warehouses/{wh3_id}/permissions")[0], 200)

        # Owner-only ops on WH3 are 403 for editor user2
        self.assertEqual(user2.json("PUT", f"/api/warehouses/{wh3_id}", {"name": "Hijacked"})[0], 403)
        self.assertEqual(user2.json("DELETE", f"/api/warehouses/{wh3_id}")[0], 403)
        self.assertEqual(
            user2.json("PUT", f"/api/warehouses/{wh3_id}/permissions", {"viewer": {"manage_loans": True}})[0],
            403,
        )
        self.assertEqual(
            user2.json("POST", f"/api/warehouses/{wh3_id}/members", {"username": "cross_owner", "role": "viewer"})[0],
            403,
        )

        # Cross-warehouse WH1 ops remain 403 for user2
        self.assertEqual(user2.json("POST", "/api/warehouses/1/switch", {})[0], 403)
        self.assertEqual(user2.json("GET", "/api/warehouses/1/members")[0], 403)
        self.assertEqual(user2.json("PUT", "/api/warehouses/1/permissions", {"viewer": {"manage_loans": True}})[0], 403)
        self.assertEqual(user2.json("PUT", "/api/warehouses/1", {"name": "Hijacked WH1"})[0], 403)
        self.assertEqual(user2.json("DELETE", "/api/warehouses/1")[0], 403)


if __name__ == "__main__":
    unittest.main()
