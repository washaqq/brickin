"""Comprehensive regression tests for v1.0.1 security hardening controls."""

from __future__ import annotations

import base64
from http.cookiejar import CookieJar
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer

import db
import excel_importer
import integrations
import server
from backend import importers, ldraw
from backend.http_utils import (
    CONTENT_SECURITY_POLICY,
    HSTS_HEADER,
    MAX_MANUAL_BYTES,
    MAX_PHOTO_BYTES,
    SECURITY_HEADERS,
    csv_safe_cell,
    is_loopback_address,
    reset_auth_rate_limits,
)
from backend.repos import admin as admin_repo
from backend.repos.auth_rbac import MAX_PASSWORD_LENGTH

ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"
SCRIPTS_DIR = ROOT_DIR / "scripts"


def _build_minimal_xlsx(
    sheets: dict[str, list[list[object]]] | None = None,
    *,
    extra_entries: dict[str, bytes] | None = None,
    sheet_xml_override: bytes | None = None,
    shared_strings_override: bytes | None = None,
) -> bytes:
    """Create a valid minimal OOXML .xlsx zip archive in memory."""
    buf = io.BytesIO()
    sheets = sheets or {"Sheet1": [["a"]]}
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                + "".join(
                    f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                    for i in range(len(sheets))
                )
                + "</Types>"
            ),
        )
        zf.writestr(
            "_rels/.rels",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="xl/workbook.xml"/>'
                "</Relationships>"
            ),
        )
        wb_sheets = []
        wb_rels = []
        for idx, name in enumerate(sheets.keys(), start=1):
            wb_sheets.append(
                f'<sheet name="{name}" sheetId="{idx}" r:id="rId{idx}"/>'
            )
            wb_rels.append(
                f'<Relationship Id="rId{idx}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )
        zf.writestr(
            "xl/workbook.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f"<sheets>{''.join(wb_sheets)}</sheets>"
                "</workbook>"
            ),
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f"{''.join(wb_rels)}"
                "</Relationships>"
            ),
        )
        if shared_strings_override is not None:
            zf.writestr("xl/sharedStrings.xml", shared_strings_override)
        for idx, (_name, rows) in enumerate(sheets.items(), start=1):
            if idx == 1 and sheet_xml_override is not None:
                zf.writestr("xl/worksheets/sheet1.xml", sheet_xml_override)
                continue
            row_xml_parts: list[str] = []
            for r_idx, row in enumerate(rows, start=1):
                cells_xml: list[str] = []
                for c_idx, val in enumerate(row):
                    col_letter = chr(ord("A") + c_idx)
                    ref = f"{col_letter}{r_idx}"
                    if val is None:
                        continue
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
                    else:
                        s_val = (
                            str(val)
                            .replace("&", "&amp;")
                            .replace("<", "&lt;")
                            .replace(">", "&gt;")
                        )
                        cells_xml.append(
                            f'<c r="{ref}" t="inlineStr"><is><t>{s_val}</t></is></c>'
                        )
                row_xml_parts.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')
            zf.writestr(
                f"xl/worksheets/sheet{idx}.xml",
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    f"<sheetData>{''.join(row_xml_parts)}</sheetData>"
                    "</worksheet>"
                ),
            )
        if extra_entries:
            for k, v in extra_entries.items():
                zf.writestr(k, v)
    return buf.getvalue()


class _HttpTestMixin:
    """Shared HTTP server + cookie-jar helper for security tests."""

    def _start_server(self, *, handler_wrapper=None, auth_mode: str = "local"):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        db_path = Path(tmpdir.name) / "test.db"
        cfg = server.AppConfig(db_path=db_path, public_dir=PUBLIC_DIR)
        server.ensure_initialized(cfg)
        with db.connection_scope(db_path) as conn:
            if auth_mode == "local":
                db.setup_local_mode(conn, lang="en")
        base_handler = server.make_handler(cfg)
        handler_cls = handler_wrapper(base_handler) if handler_wrapper else base_handler
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        def _stop():
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

        self.addCleanup(_stop)
        port = httpd.server_address[1]
        return cfg, db_path, f"http://127.0.0.1:{port}"

    def _make_opener(self) -> tuple[urllib.request.OpenerDirector, CookieJar]:
        jar = CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        return opener, jar

    def _req(
        self,
        opener: urllib.request.OpenerDirector,
        base_url: str,
        method: str,
        path: str,
        payload: dict | bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        hdrs = dict(headers or {})
        data: bytes | None = None
        if isinstance(payload, dict):
            data = json.dumps(payload).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(payload, (bytes, bytearray)):
            data = bytes(payload)
        req = urllib.request.Request(f"{base_url}{path}", data=data, method=method)
        for k, v in hdrs.items():
            req.add_header(k, v)
        try:
            with opener.open(req, timeout=10) as resp:
                hdrs_map = {k.lower(): v for k, v in resp.headers.items()}
                hdrs_map["__set_cookies__"] = resp.headers.get_all("Set-Cookie") or []
                return resp.status, hdrs_map, resp.read()
        except urllib.error.HTTPError as err:
            hdrs_map = {k.lower(): v for k, v in err.headers.items()}
            hdrs_map["__set_cookies__"] = err.headers.get_all("Set-Cookie") or []
            return err.code, hdrs_map, err.read()


class SecurityHardeningTests(_HttpTestMixin, unittest.TestCase):
    def setUp(self) -> None:
        reset_auth_rate_limits()

    def tearDown(self) -> None:
        reset_auth_rate_limits()

    # ------------------------------------------------------------------
    # HIGH-01: Local-mode register restricted to loopback / admin
    # ------------------------------------------------------------------
    def test_high_01_local_mode_register_blocks_remote_even_with_spoofed_xff(self) -> None:
        self.assertTrue(is_loopback_address("127.0.0.1"))
        self.assertTrue(is_loopback_address("::1"))
        self.assertTrue(is_loopback_address("::ffff:127.0.0.1"))
        self.assertFalse(is_loopback_address("203.0.113.10"))

        def _remote_wrapper(base_cls):
            class RemoteHandler(base_cls):
                def setup(self):
                    super().setup()
                    self.client_address = ("203.0.113.10", 54321)

            return RemoteHandler

        _, _, remote_url = self._start_server(handler_wrapper=_remote_wrapper, auth_mode="local")
        opener, _ = self._make_opener()
        st, _, raw = self._req(
            opener,
            remote_url,
            "POST",
            "/api/auth/register",
            {"username": "attacker", "password": "Password123!"},
            headers={"X-Forwarded-For": "127.0.0.1"},
        )
        self.assertEqual(st, 403, msg=f"Expected 403 for remote local-mode register, got {st}: {raw!r}")

        # Loopback client IS allowed to upgrade local mode -> auth mode
        _, _, local_url = self._start_server(auth_mode="local")
        st_ok, _, raw_ok = self._req(
            opener,
            local_url,
            "POST",
            "/api/auth/register",
            {"username": "owner1", "password": "Password123!"},
        )
        self.assertEqual(st_ok, 201, msg=f"Expected 201 for loopback register, got {st_ok}: {raw_ok!r}")
        data_ok = json.loads(raw_ok)
        self.assertEqual(data_ok["auth_mode"], "auth")
        self.assertTrue(data_ok["user"]["is_platform_admin"])

    # ------------------------------------------------------------------
    # HIGH-02: Concurrent first-admin registration race (BEGIN IMMEDIATE)
    # ------------------------------------------------------------------
    def test_high_02_concurrent_first_admin_registration_race(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "race.db"
            with db.connection_scope(db_path) as conn:
                db.init_db(conn)

            barrier = threading.Barrier(2)
            results: list[tuple[str, str]] = []
            lock = threading.Lock()

            def _worker(uname: str) -> None:
                try:
                    with db.connection_scope(db_path) as conn:
                        barrier.wait(timeout=5)
                        db.register_user(
                            conn,
                            uname,
                            "StrongPass123!",
                            allow_local_upgrade=True,
                        )
                    with lock:
                        results.append(("ok", uname))
                except Exception as exc:
                    with lock:
                        results.append(("err", str(exc)))

            t1 = threading.Thread(target=_worker, args=("admin_a",))
            t2 = threading.Thread(target=_worker, args=("admin_b",))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

            oks = [r for r in results if r[0] == "ok"]
            errs = [r for r in results if r[0] == "err"]
            self.assertEqual(len(oks), 1, msg=f"Expected exactly 1 winner, got {results}")
            self.assertEqual(len(errs), 1, msg=f"Expected exactly 1 loser, got {results}")
            with db.connection_scope(db_path) as conn:
                admin_cnt = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE is_platform_admin = 1"
                ).fetchone()[0]
                self.assertEqual(admin_cnt, 1)

    # ------------------------------------------------------------------
    # HIGH-03: Service worker shell & cache purge hardening
    # ------------------------------------------------------------------
    def test_high_03_sw_and_api_cache_purge(self) -> None:
        sw_text = (PUBLIC_DIR / "sw.js").read_text(encoding="utf-8")
        self.assertIn("app-shell-v55", sw_text)
        self.assertIn("PURGE_AUTH_CACHES", sw_text)
        self.assertIn("app-photos-", sw_text)
        self.assertIn("app-shell-", sw_text)
        # Must NOT precache "/" or "/index.html"
        app_shell_block = sw_text.split("const APP_SHELL_URLS = [", 1)[1].split("];", 1)[0]
        self.assertNotIn("'/'", app_shell_block)
        self.assertNotIn('"/"', app_shell_block)
        self.assertNotIn("'/index.html'", app_shell_block)
        self.assertNotIn('"/index.html"', app_shell_block)
        # Must NOT store SSR HTML in SHELL_CACHE
        self.assertIn("!isHtmlRequest && !contentType.includes('text/html')", sw_text)

        api_js = (PUBLIC_DIR / "js" / "api.js").read_text(encoding="utf-8")
        self.assertIn("export async function clearApiCache()", api_js)
        self.assertIn("PURGE_AUTH_CACHES", api_js)
        self.assertIn("app-photos-", api_js)
        self.assertIn("app-shell-", api_js)

    # ------------------------------------------------------------------
    # HIGH-04: Pre-decode base64 cap & bounded XLSX ZIP bomb rejection
    # ------------------------------------------------------------------
    def test_high_04_xlsx_predecode_cap_and_zip_bombs(self) -> None:
        # 1. Pre-decode cap on /api/import/xlsx
        _, _, base_url = self._start_server(auth_mode="local")
        opener, _ = self._make_opener()
        max_b64_len = ((excel_importer.MAX_XLSX_BYTES * 4) // 3) + 4
        oversized_b64 = "A" * (max_b64_len + 10)
        # Note: exceeds MAX_BODY_BYTES (10MB) at HTTP layer OR pre-decode cap at route layer.
        # Test route-level pre-decode cap directly via dispatch_api with base64.b64decode mocked.
        from backend.routes import import_export as ie_routes
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "xlsx.db"
            with db.connection_scope(db_path) as conn:
                db.init_db(conn)
                db.setup_local_mode(conn, lang="en")
                ctx = db.resolve_request_context(conn)
                with mock.patch("backend.routes.import_export.base64.b64decode") as m_b64:
                    with self.assertRaises(ie_routes.PayloadTooLargeError):
                        ie_routes.handle(
                            "POST",
                            "/api/import/xlsx",
                            urllib.parse.urlparse("/api/import/xlsx"),
                            {"data": oversized_b64},
                            conn,
                            "en",
                            ctx=ctx,
                        )
                    m_b64.assert_not_called()

        # 2. Entry count > MAX_XLSX_ZIP_ENTRIES (500)
        many_entries = {f"xl/extra_{i}.xml": b"<x/>" for i in range(505)}
        bomb_entries_xlsx = _build_minimal_xlsx(extra_entries=many_entries)
        with self.assertRaises(ValueError):
            excel_importer.parse_xlsx_bytes(bomb_entries_xlsx, lang="en")

        # 3. Cumulative uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES (50 MB)
        big_sheet = b"<worksheet>" + (b" " * (51 * 1024 * 1024)) + b"</worksheet>"
        bomb_size_xlsx = _build_minimal_xlsx(sheet_xml_override=big_sheet)
        with self.assertRaises(ValueError):
            excel_importer.parse_xlsx_bytes(bomb_size_xlsx, lang="en")

    # ------------------------------------------------------------------
    # HIGH-05: LDraw MPD exponential DAG memoization & visit budget
    # ------------------------------------------------------------------
    def test_high_05_ldraw_exponential_dag_memoization_and_budget(self) -> None:
        lines = ["0 FILE main.ldr", "1 16 0 0 0 1 0 0 0 1 0 0 0 1 sub0.ldr"]
        for i in range(10):
            lines.append(f"0 FILE sub{i}.ldr")
            nxt = f"sub{i + 1}.ldr" if i < 9 else "3001.dat"
            for offset in (0, 20, 40, 60):
                lines.append(f"1 16 {offset} 0 0 1 0 0 0 1 0 0 0 1 {nxt}")
        mpd_text = "\n".join(lines)
        mpd_bytes = mpd_text.encode("utf-8")

        t0 = time.monotonic()
        bom = ldraw.parse_ldraw_bom(mpd_text)
        elapsed_bom = time.monotonic() - t0
        self.assertLess(elapsed_bom, 2.0)
        self.assertEqual(bom["total_parts"], 4**10)

        t1 = time.monotonic()
        scene = ldraw.extract_ldraw_scene(mpd_text)
        elapsed_scene = time.monotonic() - t1
        self.assertLess(elapsed_scene, 2.0)
        self.assertTrue(scene["truncated"])

    # ------------------------------------------------------------------
    # MEDIUM-01 & INFO-01: SSRF IP blocking & safe redirects
    # ------------------------------------------------------------------
    def test_medium_01_ssrf_ip_blocking_and_redirect_handler(self) -> None:
        blocked = [
            "127.0.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",
            "100.64.0.1",
            "::1",
            "::ffff:127.0.0.1",
            "::ffff:169.254.169.254",
            "fe80::1",
            "fc00::1",
        ]
        for ip in blocked:
            self.assertTrue(integrations._is_blocked_ip(ip), msg=f"Expected blocked IP: {ip}")
        self.assertFalse(integrations._is_blocked_ip("8.8.8.8"))

        handler = integrations._SafeRedirectHandler(allow_private=False)
        req = urllib.request.Request("https://example.com/start")
        with self.assertRaises(ValueError):
            handler.redirect_request(
                req, None, 302, "Found", {}, "http://127.0.0.1/admin"
            )
        with self.assertRaises(ValueError):
            handler.redirect_request(
                req, None, 302, "Found", {}, "http://100.64.0.1/internal"
            )
        with self.assertRaises(ValueError):
            handler.redirect_request(
                req, None, 302, "Found", {}, "file:///etc/passwd"
            )

    # ------------------------------------------------------------------
    # MEDIUM-02: CSRF Origin/Referer & Content-Type enforcement
    # ------------------------------------------------------------------
    def test_medium_02_csrf_origin_referer_and_content_type(self) -> None:
        _, _, base_url = self._start_server(auth_mode="local")
        opener, _ = self._make_opener()

        # Cross-origin Origin -> 403
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/sets",
            {"set_code": "1001", "set_name": "Test"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(st, 403)

        # Cross-origin Referer -> 403
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/sets",
            {"set_code": "1001", "set_name": "Test"},
            headers={"Referer": "https://evil.example/page"},
        )
        self.assertEqual(st, 403)

        # Same-origin Origin -> allowed (201)
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/sets",
            {"set_code": "1001", "set_name": "Test"},
            headers={"Origin": base_url},
        )
        self.assertEqual(st, 201)

        # No Origin/Referer CLI request -> allowed (201)
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/sets",
            {"set_code": "1002", "set_name": "Test 2"},
        )
        self.assertEqual(st, 201)

        # Non-JSON Content-Type with non-empty body on mutating /api/* -> 415
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/sets",
            b'{"set_code": "1003", "set_name": "Test 3"}',
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(st, 415)

    # ------------------------------------------------------------------
    # MEDIUM-03: Password change / admin reset revokes old sessions
    # ------------------------------------------------------------------
    def test_medium_03_password_change_and_admin_reset_revoke_sessions(self) -> None:
        _, db_path, base_url = self._start_server(auth_mode="local")
        opener1, jar1 = self._make_opener()
        opener2, _ = self._make_opener()

        # Register admin user (upgrades local -> auth)
        st, _, _ = self._req(
            opener1,
            base_url,
            "POST",
            "/api/auth/register",
            {"username": "admin", "password": "Password123!"},
        )
        self.assertEqual(st, 201)

        # Log in second session for admin
        st, _, _ = self._req(
            opener2,
            base_url,
            "POST",
            "/api/auth/login",
            {"username": "admin", "password": "Password123!"},
        )
        self.assertEqual(st, 200)
        old_token_1 = next(c.value for c in jar1 if c.name == "app_session")

        # Self password change via opener1
        st, hdrs, _ = self._req(
            opener1,
            base_url,
            "PUT",
            "/api/auth/profile",
            {"current_password": "Password123!", "new_password": "NewPassword456!"},
        )
        self.assertEqual(st, 200)
        new_token_1 = next(c.value for c in jar1 if c.name == "app_session")
        self.assertNotEqual(new_token_1, old_token_1)

        # Second session (opener2) must now be rejected (401)
        st_old, _, _ = self._req(opener2, base_url, "GET", "/api/sets")
        self.assertEqual(st_old, 401)

        # Create a regular user and log them in, then admin resets their password
        st, _, raw_u = self._req(
            opener1,
            base_url,
            "POST",
            "/api/admin/users",
            {"username": "member1", "password": "MemberPass123!"},
        )
        self.assertEqual(st, 201)
        u_json = json.loads(raw_u)
        member_id = u_json["id"] if "id" in u_json else u_json["user"]["id"]

        opener_m, _ = self._make_opener()
        st, _, _ = self._req(
            opener_m,
            base_url,
            "POST",
            "/api/auth/login",
            {"username": "member1", "password": "MemberPass123!"},
        )
        self.assertEqual(st, 200)

        st, _, _ = self._req(
            opener1,
            base_url,
            "PUT",
            f"/api/admin/users/{member_id}",
            {"new_password": "ResetPass789!"},
        )
        self.assertEqual(st, 200)

        # Member's old session must now be revoked (401)
        st_m, _, _ = self._req(opener_m, base_url, "GET", "/api/auth/me")
        self.assertEqual(st_m, 401)
        with db.connection_scope(db_path) as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id = ?", (member_id,)
            ).fetchone()[0]
            self.assertEqual(cnt, 0)

    # ------------------------------------------------------------------
    # MEDIUM-04: ; Secure flag on app_session cookie over HTTPS
    # ------------------------------------------------------------------
    def test_medium_04_secure_cookie_flag_on_https(self) -> None:
        _, _, base_url = self._start_server(auth_mode="local")
        opener, _ = self._make_opener()

        # Plain HTTP -> no ; Secure
        st, hdrs_http, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/auth/register",
            {"username": "secuser", "password": "Password123!"},
        )
        self.assertEqual(st, 201)
        sc_http = [c for c in hdrs_http["__set_cookies__"] if "app_session=" in c][0]
        self.assertNotIn("; Secure", sc_http)

        # X-Forwarded-Proto: https -> includes ; Secure
        st, hdrs_https, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/auth/login",
            {"username": "secuser", "password": "Password123!"},
            headers={"X-Forwarded-Proto": "https"},
        )
        self.assertEqual(st, 200)
        sc_https = [c for c in hdrs_https["__set_cookies__"] if "app_session=" in c][0]
        self.assertIn("; Secure", sc_https)

    # ------------------------------------------------------------------
    # MEDIUM-05: Auth rate limiting & max password length (128)
    # ------------------------------------------------------------------
    def test_medium_05_rate_limiting_and_max_password_length(self) -> None:
        _, _, base_url = self._start_server(auth_mode="local")
        opener, _ = self._make_opener()

        # Password > 128 rejected on register (400)
        too_long = "A" * (MAX_PASSWORD_LENGTH + 1)
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/auth/register",
            {"username": "user_one", "password": too_long},
        )
        self.assertEqual(st, 400)

        # Register valid user
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/auth/register",
            {"username": "user_one", "password": "ValidPassword123!"},
        )
        self.assertEqual(st, 201)

        # Password > 128 rejected on login (401)
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/auth/login",
            {"username": "user_one", "password": too_long},
        )
        self.assertEqual(st, 401)

        # Password > 128 rejected on profile update (400)
        st, _, _ = self._req(
            opener,
            base_url,
            "PUT",
            "/api/auth/profile",
            {"current_password": "ValidPassword123!", "new_password": too_long},
        )
        self.assertEqual(st, 400)

        # Exhaust login rate limit (15 attempts -> 16th returns 429 + Retry-After)
        reset_auth_rate_limits()
        for _ in range(15):
            st_i, _, _ = self._req(
                opener,
                base_url,
                "POST",
                "/api/auth/login",
                {"username": "user_one", "password": "wrong"},
            )
            self.assertEqual(st_i, 401)

        st_429, hdrs_429, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/auth/login",
            {"username": "user_one", "password": "wrong"},
        )
        self.assertEqual(st_429, 429)
        self.assertIn("retry-after", hdrs_429)
        self.assertGreaterEqual(int(hdrs_429["retry-after"]), 1)

        # Reset restores normal login
        reset_auth_rate_limits()
        st_ok, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/auth/login",
            {"username": "user_one", "password": "ValidPassword123!"},
        )
        self.assertEqual(st_ok, 200)

    # ------------------------------------------------------------------
    # MEDIUM-06: Global security headers & zero inline scripts in index.html
    # ------------------------------------------------------------------
    def test_medium_06_security_headers_and_no_inline_scripts(self) -> None:
        _, _, base_url = self._start_server(auth_mode="local")
        opener, _ = self._make_opener()

        st, hdrs, _ = self._req(opener, base_url, "GET", "/")
        self.assertEqual(st, 200)
        for name, val in SECURITY_HEADERS:
            self.assertEqual(hdrs.get(name.lower()), val)
        self.assertNotIn("'unsafe-inline'", CONTENT_SECURITY_POLICY.split("script-src", 1)[1].split(";", 1)[0])
        self.assertNotIn("strict-transport-security", hdrs)

        st_s, hdrs_s, _ = self._req(
            opener,
            base_url,
            "GET",
            "/api/health",
            headers={"X-Forwarded-Proto": "https"},
        )
        self.assertEqual(st_s, 200)
        self.assertEqual(hdrs_s.get(HSTS_HEADER[0].lower()), HSTS_HEADER[1])

        index_html = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="/js/tab_init.js"></script>', index_html)
        import re
        inline_scripts = [
            m.group(0)
            for m in re.finditer(r"<script\b([^>]*)>([\s\S]*?)</script>", index_html, re.IGNORECASE)
            if "src=" not in m.group(1).lower() and m.group(2).strip()
        ]
        self.assertEqual(inline_scripts, [], msg=f"Found inline <script> blocks: {inline_scripts}")

    # ------------------------------------------------------------------
    # MEDIUM-07: Cache-Control on photos, invoices, manuals, brand logo
    # ------------------------------------------------------------------
    def test_medium_07_media_cache_control_tiers(self) -> None:
        _, db_path, base_url = self._start_server(auth_mode="local")
        opener, _ = self._make_opener()
        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"X" * 32).decode("ascii")
        pdf_b64 = base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode("ascii")

        # Regular photo -> private, max-age=3600 + Vary: Cookie
        st, _, raw = self._req(opener, base_url, "POST", "/api/photos", {"data": png_b64})
        self.assertEqual(st, 201)
        photo_id = json.loads(raw)["photo_id"]
        st_g, hdr_g, _ = self._req(opener, base_url, "GET", f"/api/photos/{photo_id}")
        self.assertEqual(st_g, 200)
        self.assertEqual(hdr_g.get("cache-control"), "private, max-age=3600")
        self.assertEqual(hdr_g.get("vary"), "Cookie")

        # Invoice/receipt photo -> private, no-store + Vary: Cookie
        st, _, raw_inv = self._req(opener, base_url, "POST", "/api/photos", {"data": png_b64})
        inv_photo_id = json.loads(raw_inv)["photo_id"]
        st, _, _ = self._req(
            opener,
            base_url,
            "POST",
            "/api/sets",
            {"set_code": "S-INV", "set_name": "Inv Set", "receipt_photo_id": inv_photo_id},
        )
        self.assertEqual(st, 201)
        st_inv, hdr_inv, _ = self._req(opener, base_url, "GET", f"/api/photos/{inv_photo_id}")
        self.assertEqual(st_inv, 200)
        self.assertEqual(hdr_inv.get("cache-control"), "private, no-store")
        self.assertEqual(hdr_inv.get("vary"), "Cookie")

        # Manual PDF -> private, max-age=3600 + Vary: Cookie
        st, _, raw_m = self._req(
            opener, base_url, "POST", "/api/manuals", {"data": pdf_b64, "filename": "book.pdf"}
        )
        self.assertEqual(st, 201)
        manual_id = json.loads(raw_m)["manual_pdf_id"]
        st_m, hdr_m, _ = self._req(opener, base_url, "GET", f"/api/manuals/{manual_id}")
        self.assertEqual(st_m, 200)
        self.assertEqual(hdr_m.get("cache-control"), "private, max-age=3600")
        self.assertEqual(hdr_m.get("vary"), "Cookie")

        # Brand logo -> public, max-age=31536000, immutable
        st, _, raw_logo = self._req(opener, base_url, "POST", "/api/photos", {"data": png_b64})
        logo_id = json.loads(raw_logo)["photo_id"]
        with db.connection_scope(db_path) as conn:
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES ('brand_logo_photo_id', ?, '2026-01-01') "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (logo_id,),
            )
        st_l, hdr_l, _ = self._req(opener, base_url, "GET", f"/api/photos/{logo_id}")
        self.assertEqual(st_l, 200)
        self.assertIn("public", hdr_l.get("cache-control", ""))
        self.assertIn("immutable", hdr_l.get("cache-control", ""))

    # ------------------------------------------------------------------
    # MEDIUM-08: CSV formula injection sanitization
    # ------------------------------------------------------------------
    def test_medium_08_csv_safe_cell(self) -> None:
        self.assertEqual(csv_safe_cell("-"), "-")
        self.assertEqual(csv_safe_cell("-5"), "-5")
        self.assertEqual(csv_safe_cell("-12.34"), "-12.34")
        for payload in ("=1+1", "+cmd", "-cmd", "@SUM(A1)", "\t=1+1", "\r=1+1", "\n=1+1", " =1+1", "  \t=1+1"):
            out = csv_safe_cell(payload)
            self.assertTrue(out.startswith("'"), msg=f"Expected leading quote for {payload!r}, got {out!r}")

    # ------------------------------------------------------------------
    # MEDIUM-09: Dockerfile & docker-compose hardening
    # ------------------------------------------------------------------
    def test_medium_09_docker_hardening(self) -> None:
        dockerfile = (ROOT_DIR / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("USER appuser", dockerfile)
        self.assertIn("chown -R appuser:appuser /data", dockerfile)
        self.assertNotIn("chown -R appuser:appuser /app", dockerfile)

        compose = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
        for expected in (
            "read_only: true",
            "tmpfs:",
            "cap_drop:",
            "- ALL",
            "no-new-privileges:true",
            "mem_limit:",
            "pids_limit:",
        ):
            self.assertIn(expected, compose)

    # ------------------------------------------------------------------
    # LOW-01: Price stripping when can_view_prices=False
    # ------------------------------------------------------------------
    def test_low_01_price_stripping_when_can_view_prices_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "prices.db"
            with db.connection_scope(db_path) as conn:
                db.init_db(conn)
                db.setup_local_mode(conn, lang="en")
                xlsx = _build_minimal_xlsx(
                    {
                        "Sets": [
                            ["Set Code", "Set Name", "Purchase Price", "Current Value"],
                            ["10294", "Titanic", "679.99", "750.00"],
                        ]
                    }
                )
                excel_importer.import_xlsx_into_db(
                    conn, xlsx, replace=True, lang="en", can_view_prices=False
                )
                row = conn.execute(
                    "SELECT purchase_price, current_value FROM sets WHERE set_code = '10294'"
                ).fetchone()
                self.assertIsNone(row["purchase_price"])
                self.assertIsNone(row["current_value"])

                xml_payload = (
                    b"<INVENTORY><ITEM><ITEMTYPE>P</ITEMTYPE><ITEMID>3001</ITEMID>"
                    b"<COLOR>1</COLOR><QTY>5</QTY><PRICE>1.25</PRICE></ITEM></INVENTORY>"
                )
                importers.commit_external_import(
                    conn, xml_payload, source="bricklink_xml", strategy="merge", lang="en", can_view_prices=False
                )
                p_row = conn.execute(
                    "SELECT purchase_price FROM parts WHERE part_code = '3001'"
                ).fetchone()
                self.assertIsNone(p_row["purchase_price"])

    # ------------------------------------------------------------------
    # LOW-02: SQLite restore rejects trigger, view, VIRTUAL TABLE
    # ------------------------------------------------------------------
    def test_low_02_sqlite_restore_rejects_triggers_views_virtual_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            live_db = Path(tmpdir) / "live.db"
            with db.connection_scope(live_db) as live_conn:
                db.init_db(live_conn)
                for ddl in (
                    "CREATE TRIGGER evil_trig AFTER INSERT ON sets BEGIN SELECT 1; END;",
                    "CREATE VIEW evil_view AS SELECT * FROM sets;",
                    "CREATE VIRTUAL TABLE evil_vt USING fts5(content);",
                ):
                    src_db = Path(tmpdir) / f"bad_{abs(hash(ddl))}.db"
                    with db.connection_scope(src_db) as sconn:
                        db.init_db(sconn)
                        sconn.execute(ddl)
                    raw_bytes = src_db.read_bytes()
                    with self.assertRaises(ValueError):
                        admin_repo.restore_sqlite_backup_bytes(live_conn, raw_bytes, lang="en")

    # ------------------------------------------------------------------
    # LOW-03: Default allow_public_registration == "false"
    # ------------------------------------------------------------------
    def test_low_03_default_allow_public_registration_false(self) -> None:
        self.assertEqual(db.DEFAULT_SETTINGS["allow_public_registration"], "false")

    # ------------------------------------------------------------------
    # LOW-04: API key scrubbing & Rebrickable path quoting
    # ------------------------------------------------------------------
    def test_low_04_api_key_scrubbing_and_rebrickable_path_quoting(self) -> None:
        err = Exception("HTTP 502 from https://rebrickable.com/api?key=SECRET_KEY_123&apiKey=BS_SECRET")
        scrubbed = integrations.scrub_sensitive_error(err, ("SECRET_KEY_123", "BS_SECRET"))
        self.assertNotIn("SECRET_KEY_123", scrubbed)
        self.assertNotIn("BS_SECRET", scrubbed)
        self.assertIn("***", scrubbed)

        captured_urls: list[str] = []

        def _fake_http_get(url, headers=None, timeout=12, **kwargs):
            captured_urls.append(url)
            return b"{}"

        with mock.patch.object(integrations, "_http_get", side_effect=_fake_http_get):
            integrations.lookup_external_catalog(
                "rebrickable",
                "part",
                "3001/../../admin?x=1",
                "RB_KEY_XYZ",
                lang="en",
            )
        self.assertTrue(captured_urls)
        self.assertNotIn("../", captured_urls[0])
        self.assertIn("3001%2F..%2F..%2Fadmin%3Fx%3D1", captured_urls[0])

    # ------------------------------------------------------------------
    # LOW-05: Pre-decode base64 caps on photos, manuals, brickognize, xlsx
    # ------------------------------------------------------------------
    def test_low_05_predecode_base64_caps(self) -> None:
        from backend.routes import import_export as ie_routes
        from backend.routes import integrations as int_routes
        from backend.routes import photos as photo_routes

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "b64.db"
            with db.connection_scope(db_path) as conn:
                db.init_db(conn)
                db.setup_local_mode(conn, lang="en")
                ctx = db.resolve_request_context(conn)

                oversized_photo = "A" * (((MAX_PHOTO_BYTES * 4) // 3) + 10)
                with mock.patch("backend.routes.photos.base64.b64decode") as m1:
                    with self.assertRaises(photo_routes.PayloadTooLargeError):
                        photo_routes.handle(
                            "POST", "/api/photos", urllib.parse.urlparse("/api/photos"),
                            {"data": oversized_photo}, conn, "en", ctx=ctx
                        )
                    m1.assert_not_called()

                oversized_manual = "A" * (((MAX_MANUAL_BYTES * 4) // 3) + 10)
                with mock.patch("backend.routes.photos.base64.b64decode") as m2:
                    with self.assertRaises(photo_routes.PayloadTooLargeError):
                        photo_routes.handle(
                            "POST", "/api/manuals", urllib.parse.urlparse("/api/manuals"),
                            {"data": oversized_manual}, conn, "en", ctx=ctx
                        )
                    m2.assert_not_called()

                with (
                    mock.patch("db.get_public_settings", return_value={"brickognize_enabled": True}),
                    mock.patch("backend.routes.integrations.base64.b64decode") as m3,
                ):
                    with self.assertRaises(int_routes.PayloadTooLargeError):
                        int_routes.handle(
                            "POST", "/api/integrations/brickognize",
                            urllib.parse.urlparse("/api/integrations/brickognize"),
                            {"data": oversized_photo}, conn, "en", ctx=ctx
                        )
                    m3.assert_not_called()

                oversized_xlsx = "A" * (((excel_importer.MAX_XLSX_BYTES * 4) // 3) + 10)
                with mock.patch("backend.routes.import_export.base64.b64decode") as m4:
                    with self.assertRaises(ie_routes.PayloadTooLargeError):
                        ie_routes.handle(
                            "POST", "/api/import/xlsx", urllib.parse.urlparse("/api/import/xlsx"),
                            {"data": oversized_xlsx}, conn, "en", ctx=ctx
                        )
                    m4.assert_not_called()

    # ------------------------------------------------------------------
    # LOW-06: Bounded upstream HTTP reads
    # ------------------------------------------------------------------
    def test_low_06_bounded_upstream_http_reads(self) -> None:
        class _FakeResp:
            def read(self, n=-1):
                return b"x" * (n if n > 0 else 1024)

        with self.assertRaises(ValueError):
            integrations._read_bounded(_FakeResp(), 100)
        self.assertEqual(len(integrations._read_bounded(io.BytesIO(b"hello"), 100)), 5)

    # ------------------------------------------------------------------
    # LOW-07: XML DOCTYPE / ENTITY rejected before ET.fromstring
    # ------------------------------------------------------------------
    def test_low_07_xml_xxe_doctype_entity_rejected(self) -> None:
        xxe_xml = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><root/>'
        xlsx_xxe = _build_minimal_xlsx(shared_strings_override=xxe_xml)
        with mock.patch("excel_importer.ET.fromstring") as m_et:
            with self.assertRaises(ValueError):
                excel_importer.parse_xlsx_bytes(xlsx_xxe, lang="en")
            m_et.assert_not_called()

        tcmb_xxe = b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x "1">]><rss><channel/></rss>'
        with mock.patch("integrations.ET.fromstring") as m_int_et:
            with self.assertRaises(ValueError):
                integrations._parse_feed_xml("test", "Test", tcmb_xxe)
            m_int_et.assert_not_called()

        with mock.patch("backend.importers.ET.fromstring") as m_imp_et:
            with self.assertRaises(ValueError):
                importers._parse_bricklink_xml(xxe_xml, lang="en")
            m_imp_et.assert_not_called()

    # ------------------------------------------------------------------
    # LOW-08: Frontend sanitizeManualUrl & demo_api.js XML escaping
    # ------------------------------------------------------------------
    def test_low_08_frontend_sanitization_and_demo_api_xml_escaping(self) -> None:
        inv_js = (PUBLIC_DIR / "js" / "views" / "inventory.js").read_text(encoding="utf-8")
        rec_js = (PUBLIC_DIR / "js" / "modals" / "records.js").read_text(encoding="utf-8")
        labels_js = (PUBLIC_DIR / "js" / "modals" / "labels.js").read_text(encoding="utf-8")
        self.assertIn("function sanitizeManualUrl(url)", inv_js)
        self.assertIn("function sanitizeManualUrl(url)", rec_js)
        self.assertIn("esc(", labels_js)

        if (SCRIPTS_DIR / "demo_api.js").is_file():
            demo_js = (SCRIPTS_DIR / "demo_api.js").read_text(encoding="utf-8")
            self.assertIn("function escapeXml(val)", demo_js)

    # ------------------------------------------------------------------
    # LOW-09: Sanitized 409/500 HTTP JSON responses (no sqlite3/path leaks)
    # ------------------------------------------------------------------
    def test_low_09_sanitized_409_and_500_responses(self) -> None:
        _, _, base_url = self._start_server(auth_mode="local")
        opener, _ = self._make_opener()

        # Duplicate set -> 409 without raw sqlite3 constraint internals
        st1, _, _ = self._req(opener, base_url, "POST", "/api/sets", {"set_code": "DUP1", "set_name": "A"})
        self.assertEqual(st1, 201)
        st2, _, raw2 = self._req(opener, base_url, "POST", "/api/sets", {"set_code": "DUP1", "set_name": "B"})
        self.assertEqual(st2, 409)
        body2 = json.loads(raw2)["error"]
        self.assertNotIn("UNIQUE constraint", body2)
        self.assertNotIn("sqlite3", body2.lower())

        # Unhandled internal error -> 500 without raw path/traceback
        with mock.patch("server.dispatch_api", side_effect=RuntimeError("C:\\secret\\path\\db.sqlite boom")):
            st500, _, raw500 = self._req(opener, base_url, "GET", "/api/sets")
            self.assertEqual(st500, 500)
            body500 = json.loads(raw500)["error"]
            self.assertNotIn("C:\\secret", body500)
            self.assertNotIn("boom", body500)

    # ------------------------------------------------------------------
    # INFO-01: parse_xlsx_bytes handles malformed cell refs & out-of-range shared strings
    # ------------------------------------------------------------------
    def test_info_01_xlsx_malformed_cell_refs_and_oob_shared_strings(self) -> None:
        bad_sheet = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<sheetData>'
            b'<row r="1">'
            b'<c r="A"><v>1</v></c>'
            b'<c r="123"><v>2</v></c>'
            b'<c r="B1" t="inlineStr"><is><t>ok</t></is></c>'
            b'</row>'
            b'</sheetData>'
            b'</worksheet>'
        )
        shared = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="1" uniqueCount="1">'
            b'<si><t>hello</t></si>'
            b'</sst>'
        )
        xlsx = _build_minimal_xlsx(
            sheet_xml_override=bad_sheet,
            shared_strings_override=shared,
        )
        parsed = excel_importer.parse_xlsx_bytes(xlsx, lang="en")
        self.assertIsInstance(parsed, dict)

        oob_sheet = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<sheetData><row r="1"><c r="A1" t="s"><v>9999</v></c></row></sheetData>'
            b'</worksheet>'
        )
        xlsx_oob = _build_minimal_xlsx(
            sheet_xml_override=oob_sheet,
            shared_strings_override=shared,
        )
        with self.assertRaises(ValueError):
            excel_importer.parse_xlsx_bytes(xlsx_oob, lang="en")


if __name__ == "__main__":
    unittest.main()
