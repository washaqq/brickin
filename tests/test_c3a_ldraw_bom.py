"""Comprehensive Phase C3a tests for LDraw (.ldr/.mpd) & Studio (.io) BOM parser, buildability, and tray export."""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import server
from backend import ldraw

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _make_io_zip(entries: dict[str, bytes], compress_type: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compress_type) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class _SessionClient:
    """Minimal stateful HTTP client with an independent cookie jar."""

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
        warehouse_name: str = "",
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {"username": username, "password": password}
        if warehouse_name:
            payload["warehouse_name"] = warehouse_name
        return self.json("POST", "/api/auth/register", payload)


class LDrawParserUnitTest(unittest.TestCase):
    """Unit tests for .ldr/.mpd parsing, recursion guards, and .io ZIP extraction."""

    def test_ldr_parsing_normalization_colors_and_ignored_lines(self) -> None:
        sample = "\n".join(
            [
                "0 Title: Sample Model",
                "0 Name: sample.ldr",
                "0 STEP",
                "2 24 0 0 0 10 0 0",
                "3 16 0 0 0 10 0 0 0 10 0",
                "4 16 0 0 0 10 0 0 10 10 0 0 10 0",
                "1 0 0 0 0 1 0 0 0 1 0 0 0 1 parts\\3001.DAT",
                "1 4 20 0 0 1 0 0 0 1 0 0 0 1 s\\3001.dat",
                "1 14 40 0 0 1 0 0 0 1 0 0 0 1 3002.dat",
                "1 15 60 0 0 1 0 0 0 1 0 0 0 1 3003.DAT",
                "1 71 80 0 0 1 0 0 0 1 0 0 0 1 3004.dat",
                "1 72 100 0 0 1 0 0 0 1 0 0 0 1 3005.dat",
                "1 9999 120 0 0 1 0 0 0 1 0 0 0 1 3010.dat",
                "1 0x2FF8800 140 0 0 1 0 0 0 1 0 0 0 1 3020.dat",
            ]
        )
        res = ldraw.parse_ldraw_bom(sample)
        self.assertEqual(res["submodels_found"], 0)
        self.assertEqual(res["total_parts"], 8)
        self.assertEqual(res["unique_parts"], 8)
        self.assertEqual(res["warnings"], [])

        by_key = {(b["part_code"], b["ldraw_color"]): b for b in res["bom"]}
        # Both parts\3001.DAT and s\3001.dat normalize to "3001"
        self.assertEqual(by_key[("3001", 0)]["color_name"], "Black")
        self.assertEqual(by_key[("3001", 0)]["color_family"], "black")
        self.assertEqual(by_key[("3001", 4)]["color_name"], "Red")
        self.assertEqual(by_key[("3001", 4)]["color_family"], "red")
        self.assertEqual(by_key[("3002", 14)]["color_name"], "Yellow")
        self.assertEqual(by_key[("3002", 14)]["color_family"], "yellow")
        self.assertEqual(by_key[("3003", 15)]["color_name"], "White")
        self.assertEqual(by_key[("3003", 15)]["color_family"], "white")
        self.assertEqual(by_key[("3004", 71)]["color_name"], "Light Bluish Gray")
        self.assertEqual(by_key[("3004", 71)]["color_family"], "gray")
        self.assertEqual(by_key[("3005", 72)]["color_name"], "Dark Bluish Gray")
        self.assertEqual(by_key[("3005", 72)]["color_family"], "gray")
        # Unknown color fallback
        self.assertEqual(by_key[("3010", 9999)]["color_name"], "LDraw #9999")
        self.assertEqual(by_key[("3010", 9999)]["color_family"], "multicolor_other")
        # Direct hex 0x2RRGGBB color handled gracefully
        self.assertEqual(by_key[("3020", -1)]["color_name"], "LDraw #-1")
        self.assertEqual(by_key[("3020", -1)]["color_family"], "multicolor_other")

    def test_mpd_recursive_submodel_expansion_and_color_16_inheritance(self) -> None:
        mpd = "\n".join(
            [
                "0 FILE main.ldr",
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 wheel.ldr",
                "1 1 20 0 0 1 0 0 0 1 0 0 0 1 wheel.ldr",
                "1 1 40 0 0 1 0 0 0 1 0 0 0 1 wheel.ldr",
                "0 FILE wheel.ldr",
                "1 16 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "1 16 20 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "1 0 0 10 0 1 0 0 0 1 0 0 0 1 3020.dat",
                "0 NOFILE",
            ]
        )
        res = ldraw.parse_ldraw_bom(mpd, main_name="main.ldr")
        self.assertEqual(res["submodels_found"], 1)
        self.assertEqual(res["warnings"], [])
        # Submodel references ("wheel.ldr") are NOT counted as leaf parts
        part_codes = {b["part_code"] for b in res["bom"]}
        self.assertNotIn("wheel.ldr", part_codes)
        self.assertNotIn("wheel", part_codes)

        by_key = {(b["part_code"], b["ldraw_color"]): b["qty"] for b in res["bom"]}
        # 1 red wheel * 2 inherited 3001 = 2; 2 blue wheels * 2 inherited 3001 = 4; 3 wheels * 1 black 3020 = 3
        self.assertEqual(by_key[("3001", 4)], 2)
        self.assertEqual(by_key[("3001", 1)], 4)
        self.assertEqual(by_key[("3020", 0)], 3)
        self.assertEqual(res["total_parts"], 9)

    def test_mpd_cycle_guard_terminates_cleanly(self) -> None:
        mpd = "\n".join(
            [
                "0 FILE a.ldr",
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "1 16 0 0 0 1 0 0 0 1 0 0 0 1 b.ldr",
                "0 FILE b.ldr",
                "1 1 0 0 0 1 0 0 0 1 0 0 0 1 3002.dat",
                "1 16 0 0 0 1 0 0 0 1 0 0 0 1 a.ldr",
            ]
        )
        res = ldraw.parse_ldraw_bom(mpd)
        self.assertEqual(res["total_parts"], 2)
        self.assertTrue(any("cycle" in w.lower() for w in res["warnings"]))

    def test_mpd_max_depth_guard_terminates_cleanly(self) -> None:
        lines: list[str] = []
        chain_len = ldraw.MAX_SUBMODEL_DEPTH + 4
        for i in range(chain_len):
            lines.append(f"0 FILE sub_{i}.ldr")
            lines.append("1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat")
            if i + 1 < chain_len:
                lines.append(f"1 16 0 0 0 1 0 0 0 1 0 0 0 1 sub_{i + 1}.ldr")
        res = ldraw.parse_ldraw_bom("\n".join(lines))
        self.assertTrue(any("depth" in w.lower() for w in res["warnings"]))
        self.assertGreater(res["total_parts"], 0)
        self.assertLess(res["total_parts"], chain_len)

    def test_studio_io_zip_priority_and_fallback(self) -> None:
        io_bytes = _make_io_zip(
            {
                "other.ldr": b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3003.dat\n",
                "model2.ldr": b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3002.dat\n",
                "model.ldr": b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat\n",
            }
        )
        text = ldraw.extract_ldraw_text(io_bytes, filename="ship.io")
        self.assertIn("3001.dat", text)

        io_model2 = _make_io_zip(
            {
                "notes.txt": b"readme",
                "other.mpd": b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3004.dat\n",
                "model2.ldr": b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3002.dat\n",
            }
        )
        self.assertIn("3002.dat", ldraw.extract_ldraw_text(io_model2, filename="ship.io"))

        io_fallback = _make_io_zip(
            {
                "notes.txt": b"readme",
                "custom.mpd": b"0 FILE custom.mpd\n1 4 0 0 0 1 0 0 0 1 0 0 0 1 3005.dat\n",
            }
        )
        self.assertIn("3005.dat", ldraw.extract_ldraw_text(io_fallback, filename="custom.io"))

    def test_studio_io_and_raw_security_rejections(self) -> None:
        # Path traversal members
        for bad_name in ("../evil.ldr", "/abs.ldr", "C:\\evil.ldr"):
            bad_zip = _make_io_zip({bad_name: b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat\n"})
            with self.assertRaises(ldraw.LDrawError) as ctx:
                ldraw.extract_ldraw_text(bad_zip, filename="bad.io")
            self.assertEqual(ctx.exception.i18n_key, "errors.ldraw_invalid_file")

        # Archive with no LDraw model
        no_model_zip = _make_io_zip({"readme.txt": b"hello world"})
        with self.assertRaises(ldraw.LDrawError) as ctx:
            ldraw.extract_ldraw_text(no_model_zip, filename="empty.io")
        self.assertEqual(ctx.exception.i18n_key, "errors.ldraw_no_model_found")

        # Zip bomb exceeding MAX_IO_UNCOMPRESSED_BYTES (15 MB)
        bomb_data = b"0 " + (b"A" * (ldraw.MAX_IO_UNCOMPRESSED_BYTES + 1024))
        bomb_zip = _make_io_zip({"model.ldr": bomb_data}, compress_type=zipfile.ZIP_DEFLATED)
        self.assertLess(len(bomb_zip), ldraw.MAX_LDRAW_BYTES)
        with self.assertRaises(ldraw.LDrawError) as ctx:
            ldraw.extract_ldraw_text(bomb_zip, filename="bomb.io")
        self.assertEqual(ctx.exception.i18n_key, "errors.ldraw_file_too_large")

        # Raw file exceeding MAX_LDRAW_BYTES (5 MB)
        oversized_raw = b"0 " + (b"B" * ldraw.MAX_LDRAW_BYTES)
        with self.assertRaises(ldraw.LDrawError) as ctx:
            ldraw.extract_ldraw_text(oversized_raw, filename="huge.ldr")
        self.assertEqual(ctx.exception.i18n_key, "errors.ldraw_file_too_large")

        # Binary null bytes and invalid ZIP bytes
        with self.assertRaises(ldraw.LDrawError) as ctx:
            ldraw.extract_ldraw_text(b"1 4 0 0 0\x00bad", filename="bin.ldr")
        self.assertEqual(ctx.exception.i18n_key, "errors.ldraw_invalid_file")

        with self.assertRaises(ldraw.LDrawError) as ctx:
            ldraw.extract_ldraw_text(b"PK\x03\x04not_a_real_zip", filename="corrupt.io")
        self.assertEqual(ctx.exception.i18n_key, "errors.ldraw_invalid_file")


class LDrawBuildabilityAndTrayTest(unittest.TestCase):
    """Unit tests for buildability match modes, non-double-counting, isolation, and tray export."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "ldraw_test.db"
        self.conn = db.get_connection(self.db_path)
        db.init_db(self.conn)
        self.wh_a = 1
        ctx = db.resolve_request_context(self.conn)
        self.wh_b = db.create_warehouse(self.conn, ctx, "Warehouse B")["id"]

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp_dir.cleanup()

    def _insert_part(
        self,
        warehouse_id: int,
        part_id: str,
        code: str,
        color: str,
        family: str,
        qty: int,
        status: str = "Active",
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO parts (
                warehouse_id, part_id, brand, compatibility_system, part_code, part_name,
                color, color_family, category, set_connection, quantity, inventory_status
            ) VALUES (?, ?, 'LEGO', 'Standard System', ?, ?, ?, ?, 'Brick', 'Loose / Single Part', ?, ?)
            """,
            (warehouse_id, part_id, code, f"Part {code}", color, family, qty, status),
        )
        self.conn.commit()

    def test_exact_vs_color_family_vs_any_color_and_shades(self) -> None:
        # Warehouse A stock: 3x Red, 2x Dark Red, 4x Mavi (TR), 5x Dark Blue (family blue)
        self._insert_part(self.wh_a, "P-001", "3001", "Kırmızı", "red", 3)
        self._insert_part(self.wh_a, "P-002", "3001", "Dark Red", "red", 2)
        self._insert_part(self.wh_a, "P-003", "3002", "Mavi", "blue", 4)
        self._insert_part(self.wh_a, "P-004", "3002", "Dark Blue", "blue", 5)
        self._insert_part(self.wh_a, "P-005", "3003", "Green", "green", 6)

        bom = {
            "bom": [
                {"part_code": "3001", "ldraw_color": 4, "color_name": "Red", "color_family": "red", "qty": 5},
                {"part_code": "3002", "ldraw_color": 1, "color_name": "Blue", "color_family": "blue", "qty": 6},
                {"part_code": "3003", "ldraw_color": 14, "color_name": "Yellow", "color_family": "yellow", "qty": 4},
            ]
        }

        exact = ldraw.analyze_buildability(self.conn, self.wh_a, bom, match_mode="exact")
        exact_by_code = {i["part_code"]: i for i in exact["items"]}
        # Red matches Kırmızı (3), NOT Dark Red (2)
        self.assertEqual(exact_by_code["3001"]["available"], 3)
        self.assertEqual(exact_by_code["3001"]["missing"], 2)
        self.assertEqual(exact_by_code["3001"]["status"], "partial")
        # Blue matches Mavi (4), NOT Dark Blue (5)
        self.assertEqual(exact_by_code["3002"]["available"], 4)
        # Yellow has no match
        self.assertEqual(exact_by_code["3003"]["available"], 0)
        self.assertEqual(exact_by_code["3003"]["status"], "missing")

        family = ldraw.analyze_buildability(self.conn, self.wh_a, bom, match_mode="color_family")
        fam_by_code = {i["part_code"]: i for i in family["items"]}
        # Red + Dark Red = 5
        self.assertEqual(fam_by_code["3001"]["available"], 5)
        self.assertEqual(fam_by_code["3001"]["status"], "ok")
        # Mavi + Dark Blue >= 6
        self.assertEqual(fam_by_code["3002"]["available"], 6)
        self.assertEqual(fam_by_code["3003"]["available"], 0)

        any_c = ldraw.analyze_buildability(self.conn, self.wh_a, bom, match_mode="any_color")
        any_by_code = {i["part_code"]: i for i in any_c["items"]}
        self.assertEqual(any_by_code["3003"]["available"], 4)
        self.assertEqual(any_c["buildability_pct"], 100.0)

    def test_no_double_counting_shared_inventory_pool(self) -> None:
        # Only 5 physical bricks of part 3001 (Green)
        self._insert_part(self.wh_a, "P-010", "3001", "Green", "green", 5)
        bom = {
            "bom": [
                {"part_code": "3001", "ldraw_color": 4, "color_name": "Red", "color_family": "red", "qty": 4},
                {"part_code": "3001", "ldraw_color": 1, "color_name": "Blue", "color_family": "blue", "qty": 4},
            ]
        }
        any_res = ldraw.analyze_buildability(self.conn, self.wh_a, bom, match_mode="any_color")
        self.assertEqual(any_res["total_required"], 8)
        self.assertEqual(any_res["total_available"], 5)
        self.assertEqual(any_res["total_missing"], 3)
        self.assertEqual(any_res["items"][0]["available"], 4)
        self.assertEqual(any_res["items"][1]["available"], 1)

        # Same check for color_family with two red-family BOM rows sharing 3 red bricks
        self._insert_part(self.wh_a, "P-011", "3004", "Kırmızı", "red", 3)
        bom_fam = {
            "bom": [
                {"part_code": "3004", "ldraw_color": 4, "color_name": "Red", "color_family": "red", "qty": 2},
                {"part_code": "3004", "ldraw_color": 320, "color_name": "Dark Red", "color_family": "red", "qty": 3},
            ]
        }
        fam_res = ldraw.analyze_buildability(self.conn, self.wh_a, bom_fam, match_mode="color_family")
        self.assertEqual(fam_res["total_required"], 5)
        self.assertEqual(fam_res["total_available"], 3)
        self.assertEqual(fam_res["total_missing"], 2)

    def test_warehouse_isolation_archived_exclusion_empty_bom_and_invalid_mode(self) -> None:
        self._insert_part(self.wh_a, "P-020", "3001", "Red", "red", 10, status="Removed")
        self._insert_part(self.wh_b, "P-021", "3001", "Red", "red", 10, status="Active")

        bom = {"bom": [{"part_code": "3001", "ldraw_color": 4, "color_name": "Red", "color_family": "red", "qty": 5}]}
        res_a = ldraw.analyze_buildability(self.conn, self.wh_a, bom, match_mode="exact")
        self.assertEqual(res_a["total_available"], 0)
        self.assertEqual(res_a["total_missing"], 5)

        res_b = ldraw.analyze_buildability(self.conn, self.wh_b, bom, match_mode="exact")
        self.assertEqual(res_b["total_available"], 5)
        self.assertEqual(res_b["buildability_pct"], 100.0)

        empty_res = ldraw.analyze_buildability(self.conn, self.wh_a, {"bom": []}, match_mode="exact")
        self.assertEqual(empty_res["buildability_pct"], 100.0)
        self.assertEqual(empty_res["total_required"], 0)

        with self.assertRaises(ldraw.LDrawError) as ctx:
            ldraw.analyze_buildability(self.conn, self.wh_a, bom, match_mode="fuzzy")
        self.assertEqual(ctx.exception.i18n_key, "errors.ldraw_invalid_match_mode")

    def test_export_parts_as_ldr_tray_grid_sanitization_and_colors(self) -> None:
        rows = [
            {"part_code": f"300{i}.DAT", "color": "Kırmızı" if i == 0 else "Black", "color_family": "red" if i == 0 else "black"}
            for i in range(12)
        ]
        # Add row with CR/LF injection attempt and family-only fallback
        rows.append({"part_code": "3020.dat\r\n0 EVIL", "color": "", "color_family": "yellow"})
        out = ldraw.export_parts_as_ldr_tray(rows, title="My Tray\r\n0 INJECTED")
        self.assertNotIn("brickcraft", out.lower())

        lines = out.strip().splitlines()
        self.assertEqual(lines[0], "0 My Tray 0 INJECTED")
        type1_lines = [ln for ln in lines if ln.startswith("1 ")]
        self.assertEqual(len(type1_lines), 13)

        # First item at (0, 0, 0) red=4, no ".dat.dat" duplication
        self.assertTrue(type1_lines[0].startswith("1 4 0 0 0 "))
        self.assertTrue(type1_lines[0].endswith(" 3000.dat"))
        self.assertNotIn(".dat.dat", out.lower())

        # Second item at x=80, z=0
        self.assertTrue(type1_lines[1].startswith("1 0 80 0 0 "))
        # 11th item (index 10) wraps to second row: x=0, z=80
        self.assertTrue(type1_lines[10].startswith("1 0 0 0 80 "))
        # 12th item (index 11): x=80, z=80
        self.assertTrue(type1_lines[11].startswith("1 0 80 0 80 "))
        # Family-only yellow maps to code 14
        self.assertTrue(type1_lines[12].startswith("1 14 160 0 80 "))


class LDrawApiIntegrationTest(unittest.TestCase):
    """End-to-end HTTP API tests for /api/ldraw/* with auth, RBAC, and warehouse isolation."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "ldraw_api.db"
        self.cfg = server.AppConfig(db_path=self.db_path, public_dir=PUBLIC_DIR)
        server.ensure_initialized(self.cfg)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        self.owner = _SessionClient(self.port)
        self.viewer = _SessionClient(self.port)

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp_dir.cleanup()

    def _enable_auth_and_seed_users(self) -> tuple[int, int]:
        st, data = self.owner.register("owner_ldraw", "OwnerPass123!", warehouse_name="Owner Depot")
        self.assertEqual(st, 201, data)
        owner_wh_id = data["warehouse_id"]

        # Create viewer member directly in owner's warehouse
        st, member_res = self.owner.json(
            "POST",
            f"/api/warehouses/{owner_wh_id}/members",
            {"username": "viewer_ldraw", "password": "ViewerPass123!", "role": "viewer"},
        )
        self.assertIn(st, (200, 201), member_res)
        st, login_res = self.viewer.json(
            "POST",
            "/api/auth/login",
            {"username": "viewer_ldraw", "password": "ViewerPass123!"},
        )
        self.assertEqual(st, 200, login_res)

        # Create second isolated warehouse owned by owner
        st, wh2_res = self.owner.json("POST", "/api/warehouses", {"name": "Other Depot"})
        self.assertEqual(st, 201, wh2_res)
        other_wh_id = wh2_res["warehouse"]["id"] if "warehouse" in wh2_res else wh2_res["id"]

        # Switch owner back to Warehouse A (in case POST /api/warehouses switches active)
        st, sw_res = self.owner.json("POST", f"/api/warehouses/{owner_wh_id}/switch")
        self.assertEqual(st, 200, sw_res)
        return owner_wh_id, other_wh_id

    def test_ldraw_analyze_add_missing_and_export_tray_flows(self) -> None:
        owner_wh_id, other_wh_id = self._enable_auth_and_seed_users()

        # Unauthenticated request must return 401 once users exist
        anon = _SessionClient(self.port)
        ldr_bytes = b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat\n1 1 20 0 0 1 0 0 0 1 0 0 0 1 3002.dat\n"
        st_anon, _ = anon.json("POST", "/api/ldraw/analyze", {"data": _b64(ldr_bytes), "filename": "m.ldr"})
        self.assertEqual(st_anon, 401)

        # Seed owner warehouse with 1x 3001 Red; other warehouse with 1x 3002 Blue
        st, _ = self.owner.json(
            "POST", "/api/parts", {"part_code": "3001", "part_name": "Brick 2x4", "color": "Red", "quantity": 1}
        )
        self.assertEqual(st, 201)
        st, _ = self.owner.json(
            "POST", "/api/parts", {"part_code": "3005", "part_name": "Brick 1x1", "color": "Yellow", "quantity": 2}
        )
        self.assertEqual(st, 201)
        st, _ = self.owner.json("POST", f"/api/warehouses/{other_wh_id}/switch")
        self.assertEqual(st, 200)
        st, _ = self.owner.json(
            "POST", "/api/parts", {"part_code": "3002", "part_name": "Brick 2x3", "color": "Blue", "quantity": 1}
        )
        self.assertEqual(st, 201)
        st, _ = self.owner.json("POST", f"/api/warehouses/{owner_wh_id}/switch")
        self.assertEqual(st, 200)

        # 1) POST /api/ldraw/analyze (.ldr)
        st, report = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(ldr_bytes), "filename": "test.ldr", "match_mode": "exact"},
        )
        self.assertEqual(st, 200, report)
        self.assertEqual(report["total_required"], 2)
        self.assertEqual(report["total_available"], 1)
        self.assertEqual(report["total_missing"], 1)
        self.assertEqual(len(report["missing_items"]), 1)
        self.assertEqual(report["missing_items"][0]["part_code"], "3002")

        # Valid .io archive
        io_bytes = _make_io_zip({"model.ldr": ldr_bytes})
        st, report_io = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(io_bytes), "filename": "ship.io", "match_mode": "exact"},
        )
        self.assertEqual(st, 200, report_io)
        self.assertEqual(report_io["buildability_pct"], 50.0)

        # Invalid match_mode -> 400
        st, err = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(ldr_bytes), "filename": "test.ldr", "match_mode": "nope"},
        )
        self.assertEqual(st, 400, err)

        # Invalid base64 -> 400
        st, err = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": "!!!not-base64!!!", "filename": "test.ldr"},
        )
        self.assertEqual(st, 400, err)

        # >5 MB payload -> 400
        oversized = b"0 " + (b"X" * ldraw.MAX_LDRAW_BYTES)
        st, err = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(oversized), "filename": "huge.ldr"},
        )
        self.assertEqual(st, 400, err)

        # Viewer can analyze (read-only)
        st, viewer_report = self.viewer.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(ldr_bytes), "filename": "test.ldr", "match_mode": "exact"},
        )
        self.assertEqual(st, 200, viewer_report)

        # 2) POST /api/ldraw/add-missing
        st, err = self.owner.json("POST", "/api/ldraw/add-missing", {"items": []})
        self.assertEqual(st, 400, err)

        # Viewer denied (403 - manage_inventory)
        st, err = self.viewer.json(
            "POST",
            "/api/ldraw/add-missing",
            {"items": report["missing_items"]},
        )
        self.assertEqual(st, 403, err)

        st, added_res = self.owner.json(
            "POST",
            "/api/ldraw/add-missing",
            {"items": report["missing_items"]},
        )
        self.assertEqual(st, 201, added_res)
        self.assertEqual(added_res["added"], 1)
        self.assertEqual(len(added_res["ids"]), 1)

        # Warehouse isolation: other warehouse must NOT see owner's newly inserted missing item
        st, owner_missing = self.owner.json("GET", "/api/missing")
        self.assertEqual(st, 200)
        self.assertEqual(len(owner_missing["items"]), 1)
        self.assertEqual(owner_missing["items"][0]["part_code"], "3002")

        st, _ = self.owner.json("POST", f"/api/warehouses/{other_wh_id}/switch")
        self.assertEqual(st, 200)
        st, other_missing = self.owner.json("GET", "/api/missing")
        self.assertEqual(st, 200)
        self.assertEqual(len(other_missing["items"]), 0)
        st, _ = self.owner.json("POST", f"/api/warehouses/{owner_wh_id}/switch")
        self.assertEqual(st, 200)
        self.assertNotEqual(owner_wh_id, other_wh_id)

        # 3) POST /api/ldraw/export-tray
        # Viewer denied (403 - export_data)
        st, _, _ = self.viewer.raw("POST", "/api/ldraw/export-tray", {"title": "Viewer Try"})
        self.assertEqual(st, 403)

        st, hdrs, raw_ldr = self.owner.raw(
            "POST",
            "/api/ldraw/export-tray",
            {"title": "Filtered Tray", "part_codes": ["3001"]},
        )
        self.assertEqual(st, 200)
        self.assertIn("text/plain", hdrs.get("content-type", ""))
        self.assertIn("parts_tray.ldr", hdrs.get("content-disposition", ""))
        tray_text = raw_ldr.decode("utf-8")
        self.assertIn("0 Filtered Tray", tray_text)
        self.assertIn("3001.dat", tray_text)
        self.assertNotIn("3005.dat", tray_text)


if __name__ == "__main__":
    unittest.main()
