"""Comprehensive Phase C4 tests for flat single-level storage locations."""

from __future__ import annotations

import http.client
import json
import os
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

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"
EM_DASH = "\u2014"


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
        display_name: str = "",
        warehouse_name: str = "",
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {"username": username, "password": password}
        if display_name:
            payload["display_name"] = display_name
        if warehouse_name:
            payload["warehouse_name"] = warehouse_name
        return self.json("POST", "/api/auth/register", payload)

    def login(self, username: str, password: str) -> tuple[int, dict[str, Any]]:
        return self.json("POST", "/api/auth/login", {"username": username, "password": password})


class StorageLocationsSchemaTest(unittest.TestCase):
    """Schema & legacy migration checks for flat storage_locations."""

    def test_fresh_schema_is_flat_single_level_with_location_id_columns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "fresh.db"
            conn = db.get_connection(db_path)
            try:
                db.init_db(conn)
                loc_cols = [
                    r["name"] for r in conn.execute("PRAGMA table_info(storage_locations)").fetchall()
                ]
                self.assertIn("id", loc_cols)
                self.assertIn("warehouse_id", loc_cols)
                self.assertIn("code", loc_cols)
                self.assertIn("name", loc_cols)
                self.assertIn("notes", loc_cols)
                self.assertNotIn("parent_id", loc_cols, "storage_locations must stay flat (no parent_id)")

                parts_cols = [r["name"] for r in conn.execute("PRAGMA table_info(parts)").fetchall()]
                sets_cols = [r["name"] for r in conn.execute("PRAGMA table_info(sets)").fetchall()]
                self.assertIn("location_id", parts_cols)
                self.assertIn("location_id", sets_cols)
            finally:
                conn.close()

    def test_legacy_db_migration_adds_storage_locations_and_location_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            raw_conn = sqlite3.connect(str(db_path))
            raw_conn.executescript(
                """
                CREATE TABLE parts (
                    kayit_id TEXT PRIMARY KEY,
                    marka TEXT NOT NULL DEFAULT 'LEGO',
                    parca_kodu TEXT NOT NULL DEFAULT '3001',
                    parca_adi TEXT NOT NULL DEFAULT '',
                    kategori TEXT NOT NULL DEFAULT 'Brick',
                    set_baglantisi TEXT NOT NULL DEFAULT 'Serbest / Tekil Parça',
                    saklama_yeri TEXT NOT NULL DEFAULT '',
                    mevcut_adet INTEGER NOT NULL DEFAULT 1,
                    envanter_durumu TEXT NOT NULL DEFAULT 'Aktif'
                );
                CREATE TABLE sets (
                    set_kodu TEXT PRIMARY KEY,
                    marka TEXT NOT NULL DEFAULT 'LEGO',
                    set_adi TEXT NOT NULL DEFAULT '',
                    saklama_yeri TEXT NOT NULL DEFAULT '',
                    envanter_durumu TEXT NOT NULL DEFAULT 'Aktif'
                );
                INSERT INTO parts (kayit_id, parca_adi, saklama_yeri) VALUES ('P-0001', 'Legacy Brick', 'Old Box');
                INSERT INTO sets (set_kodu, set_adi, saklama_yeri) VALUES ('10001', 'Legacy Set', 'Old Shelf');
                """
            )
            raw_conn.commit()
            raw_conn.close()

            conn = db.get_connection(db_path)
            try:
                db.init_db(conn)
                tables = {
                    r["name"]
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                self.assertIn("storage_locations", tables)
                loc_cols = [
                    r["name"] for r in conn.execute("PRAGMA table_info(storage_locations)").fetchall()
                ]
                self.assertNotIn("parent_id", loc_cols)

                parts_cols = [r["name"] for r in conn.execute("PRAGMA table_info(parts)").fetchall()]
                sets_cols = [r["name"] for r in conn.execute("PRAGMA table_info(sets)").fetchall()]
                self.assertIn("location_id", parts_cols)
                self.assertIn("location_id", sets_cols)

                p = conn.execute("SELECT location_id, storage_location FROM parts WHERE part_id = 'P-0001'").fetchone()
                s = conn.execute("SELECT location_id, storage_location FROM sets WHERE set_code = '10001'").fetchone()
                self.assertIsNone(p["location_id"])
                self.assertEqual(p["storage_location"], "Old Box")
                self.assertIsNone(s["location_id"])
                self.assertEqual(s["storage_location"], "Old Shelf")
            finally:
                conn.close()


class StorageLocationsApiTest(unittest.TestCase):
    """End-to-end API tests for CRUD, counts, sync, isolation, and RBAC."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "c4_test.db"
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
        self.tmp_dir.cleanup()

    def new_client(self) -> _SessionClient:
        return _SessionClient(self.port)

    def _setup_owner_and_second_warehouse(self) -> tuple[_SessionClient, int, int]:
        owner = self.new_client()
        st, reg = owner.register("owner_c4", "OwnerPass1!", "Owner C4", "Main Warehouse")
        self.assertEqual(st, 201)
        wh1_id = int(reg["warehouse"]["id"])

        st, wh2 = owner.json("POST", "/api/warehouses", {"name": "Second Warehouse"})
        self.assertEqual(st, 201)
        wh2_id = int(wh2["id"])

        st, _ = owner.json("POST", f"/api/warehouses/{wh1_id}/switch", {})
        self.assertEqual(st, 200)
        return owner, wh1_id, wh2_id

    def test_list_create_validate_trim_and_ordering(self) -> None:
        c = self.new_client()
        st, data = c.json("GET", "/api/locations")
        self.assertEqual(st, 200)
        self.assertEqual(data["items"], [])

        # Validation: empty / whitespace / >64 chars
        for bad_code in ("", "   ", "X" * 65):
            st, _ = c.json("POST", "/api/locations", {"code": bad_code, "name": "Bad"})
            self.assertEqual(st, 400, f"Expected 400 for code={bad_code!r}")

        # Trims fields
        st, loc_b = c.json(
            "POST",
            "/api/locations",
            {"code": "  B-01  ", "name": "  Red Drawer  ", "notes": "  Top shelf  "},
        )
        self.assertEqual(st, 201)
        self.assertEqual(loc_b["code"], "B-01")
        self.assertEqual(loc_b["name"], "Red Drawer")
        self.assertEqual(loc_b["notes"], "Top shelf")
        self.assertEqual(loc_b["part_count"], 0)
        self.assertEqual(loc_b["set_count"], 0)

        st, loc_a = c.json("POST", "/api/locations", {"code": "a-02", "name": ""})
        self.assertEqual(st, 201)
        self.assertEqual(loc_a["code"], "a-02")
        self.assertEqual(loc_a["name"], "")

        # Ordered by code COLLATE NOCASE
        st, listed = c.json("GET", "/api/locations")
        self.assertEqual(st, 200)
        self.assertEqual([x["code"] for x in listed["items"]], ["a-02", "B-01"])

    def test_duplicate_code_same_vs_different_warehouse_and_isolation(self) -> None:
        owner, wh1_id, wh2_id = self._setup_owner_and_second_warehouse()

        # Create A-1 in WH1
        st, loc1 = owner.json("POST", "/api/locations", {"code": "A-1", "name": "Shelf 1"})
        self.assertEqual(st, 201)
        loc1_id = loc1["id"]

        # Duplicate in same warehouse -> 409
        st, _ = owner.json("POST", "/api/locations", {"code": "A-1", "name": "Duplicate"})
        self.assertEqual(st, 409)

        # Switch to WH2: same code allowed -> 201
        st, _ = owner.json("POST", f"/api/warehouses/{wh2_id}/switch", {})
        self.assertEqual(st, 200)
        st, loc2 = owner.json("POST", "/api/locations", {"code": "A-1", "name": "WH2 Shelf"})
        self.assertEqual(st, 201)
        self.assertNotEqual(loc2["id"], loc1_id)

        # Cross-warehouse PUT / DELETE -> 404
        st, _ = owner.json("PUT", f"/api/locations/{loc1_id}", {"name": "Hacked"})
        self.assertEqual(st, 404)
        st, _ = owner.json("DELETE", f"/api/locations/{loc1_id}")
        self.assertEqual(st, 404)

        # Cross-warehouse link on POST/PUT parts & sets -> 400
        st, _ = owner.json(
            "POST",
            "/api/parts",
            {"part_name": "Cross Part", "quantity": 1, "location_id": loc1_id},
        )
        self.assertEqual(st, 400)
        st, _ = owner.json(
            "POST",
            "/api/sets",
            {"set_code": "CROSS-SET", "set_name": "Cross Set", "location_id": loc1_id},
        )
        self.assertEqual(st, 400)

        # Create valid items in WH2 linked to loc2
        st, p_wh2 = owner.json(
            "POST",
            "/api/parts",
            {"part_name": "WH2 Brick", "quantity": 2, "location_id": loc2["id"]},
        )
        self.assertEqual(st, 201)
        self.assertEqual(p_wh2["storage_location"], f"A-1 {EM_DASH} WH2 Shelf")

        st, s_wh2 = owner.json(
            "POST",
            "/api/sets",
            {"set_code": "WH2-01", "set_name": "WH2 Set", "location_id": loc2["id"]},
        )
        self.assertEqual(st, 201)
        self.assertEqual(s_wh2["storage_location"], f"A-1 {EM_DASH} WH2 Shelf")

        # Update WH2 part/set with WH1 location_id -> 400
        st, _ = owner.json("PUT", f"/api/parts/{p_wh2['part_id']}", {"location_id": loc1_id})
        self.assertEqual(st, 400)
        st, _ = owner.json("PUT", f"/api/sets/{s_wh2['set_code']}", {"location_id": loc1_id})
        self.assertEqual(st, 400)

        # Switch back to WH1 and verify WH1 location was untouched
        st, _ = owner.json("POST", f"/api/warehouses/{wh1_id}/switch", {})
        self.assertEqual(st, 200)
        st, wh1_list = owner.json("GET", "/api/locations")
        self.assertEqual(st, 200)
        self.assertEqual(len(wh1_list["items"]), 1)
        self.assertEqual(wh1_list["items"][0]["name"], "Shelf 1")

    def test_viewer_rbac_read_only(self) -> None:
        owner, wh1_id, _ = self._setup_owner_and_second_warehouse()
        st, loc = owner.json("POST", "/api/locations", {"code": "V-01", "name": "View Bin"})
        self.assertEqual(st, 201)
        loc_id = loc["id"]

        st, _ = owner.json(
            "POST",
            f"/api/warehouses/{wh1_id}/members",
            {
                "username": "viewer_c4",
                "role": "viewer",
                "password": "ViewerPass1!",
                "display_name": "Viewer C4",
            },
        )
        self.assertEqual(st, 201)

        viewer = self.new_client()
        st, _ = viewer.login("viewer_c4", "ViewerPass1!")
        self.assertEqual(st, 200)

        st, listed = viewer.json("GET", "/api/locations")
        self.assertEqual(st, 200)
        self.assertEqual(len(listed["items"]), 1)

        st, _ = viewer.json("POST", "/api/locations", {"code": "V-02", "name": "No"})
        self.assertEqual(st, 403)
        st, _ = viewer.json("PUT", f"/api/locations/{loc_id}", {"name": "No"})
        self.assertEqual(st, 403)
        st, _ = viewer.json("DELETE", f"/api/locations/{loc_id}")
        self.assertEqual(st, 403)

    def test_sync_omit_clear_rename_delete_and_active_counts(self) -> None:
        c = self.new_client()
        # Location with code + name
        st, loc_named = c.json("POST", "/api/locations", {"code": "R-01", "name": "Rack One"})
        self.assertEqual(st, 201)
        # Location with code only (empty name)
        st, loc_code_only = c.json("POST", "/api/locations", {"code": "R-02", "name": ""})
        self.assertEqual(st, 201)

        # POST part & set linked to named location -> em-dash format
        st, part1 = c.json(
            "POST",
            "/api/parts",
            {"part_name": "Brick 1", "quantity": 5, "location_id": loc_named["id"]},
        )
        self.assertEqual(st, 201)
        self.assertEqual(part1["location_id"], loc_named["id"])
        self.assertEqual(part1["storage_location"], f"R-01 {EM_DASH} Rack One")

        st, set1 = c.json(
            "POST",
            "/api/sets",
            {"set_code": "S-100", "set_name": "Castle", "location_id": loc_named["id"]},
        )
        self.assertEqual(st, 201)
        self.assertEqual(set1["location_id"], loc_named["id"])
        self.assertEqual(set1["storage_location"], f"R-01 {EM_DASH} Rack One")

        # POST part linked to code-only location -> "{code}" (no em-dash)
        st, part2 = c.json(
            "POST",
            "/api/parts",
            {"part_name": "Brick 2", "quantity": 3, "location_id": loc_code_only["id"]},
        )
        self.assertEqual(st, 201)
        self.assertEqual(part2["storage_location"], "R-02")

        # PUT part & set with location_id OMITTED keeps existing location_id intact
        st, part1_upd = c.json(
            "PUT",
            f"/api/parts/{part1['part_id']}",
            {"part_name": "Brick 1 Renamed"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(part1_upd["location_id"], loc_named["id"])
        self.assertEqual(part1_upd["storage_location"], f"R-01 {EM_DASH} Rack One")

        st, set1_upd = c.json(
            "PUT",
            f"/api/sets/{set1['set_code']}",
            {"set_name": "Castle Renamed"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(set1_upd["location_id"], loc_named["id"])
        self.assertEqual(set1_upd["storage_location"], f"R-01 {EM_DASH} Rack One")

        # Check active counts (add one removed part linked to loc_named via direct DB check or remove endpoint)
        st, part_rem = c.json(
            "POST",
            "/api/parts",
            {"part_name": "Removed Brick", "quantity": 1, "location_id": loc_named["id"]},
        )
        self.assertEqual(st, 201)
        st, _ = c.json(
            "POST",
            f"/api/parts/{part_rem['part_id']}/remove",
            {"quantity": 1, "reason": "Test", "removal_date": "2026-01-01"},
        )
        self.assertEqual(st, 200)

        st, listed = c.json("GET", "/api/locations")
        self.assertEqual(st, 200)
        by_code = {x["code"]: x for x in listed["items"]}
        self.assertEqual(by_code["R-01"]["part_count"], 1)
        self.assertEqual(by_code["R-01"]["set_count"], 1)
        self.assertEqual(by_code["R-02"]["part_count"], 1)
        self.assertEqual(by_code["R-02"]["set_count"], 0)

        # PUT location changing code & name re-syncs ALL linked parts & sets
        st, loc_renamed = c.json(
            "PUT",
            f"/api/locations/{loc_named['id']}",
            {"code": "R-01X", "name": "New Rack"},
        )
        self.assertEqual(st, 200)
        expected_label = f"R-01X {EM_DASH} New Rack"
        self.assertEqual(loc_renamed["code"], "R-01X")
        self.assertEqual(loc_renamed["name"], "New Rack")

        st, part1_after = c.json("GET", f"/api/parts/{part1['part_id']}")
        self.assertEqual(st, 200)
        self.assertEqual(part1_after["part"]["storage_location"], expected_label)

        st, set1_after = c.json("GET", f"/api/sets/{set1['set_code']}")
        self.assertEqual(st, 200)
        self.assertEqual(set1_after["set"]["storage_location"], expected_label)

        # PUT with location_id="" clears to NULL and stores submitted storage_location
        st, part2_cleared = c.json(
            "PUT",
            f"/api/parts/{part2['part_id']}",
            {"location_id": "", "storage_location": "Manual Box"},
        )
        self.assertEqual(st, 200)
        self.assertIsNone(part2_cleared["location_id"])
        self.assertEqual(part2_cleared["storage_location"], "Manual Box")

        # Link part2 again, then clear with location_id=None
        st, _ = c.json("PUT", f"/api/parts/{part2['part_id']}", {"location_id": loc_code_only["id"]})
        self.assertEqual(st, 200)
        st, part2_none = c.json(
            "PUT",
            f"/api/parts/{part2['part_id']}",
            {"location_id": None, "storage_location": "Loose Bin"},
        )
        self.assertEqual(st, 200)
        self.assertIsNone(part2_none["location_id"])
        self.assertEqual(part2_none["storage_location"], "Loose Bin")

        # Clear set1 with location_id=None, then re-link to test DELETE preservation
        st, set1_cleared = c.json(
            "PUT",
            f"/api/sets/{set1['set_code']}",
            {"location_id": None, "storage_location": "Display Table"},
        )
        self.assertEqual(st, 200)
        self.assertIsNone(set1_cleared["location_id"])
        self.assertEqual(set1_cleared["storage_location"], "Display Table")

        st, _ = c.json("PUT", f"/api/sets/{set1['set_code']}", {"location_id": loc_named["id"]})
        self.assertEqual(st, 200)

        # DELETE location -> 200 {"deleted": True}, sets location_id = NULL, preserves storage_location
        st, del_res = c.json("DELETE", f"/api/locations/{loc_named['id']}")
        self.assertEqual(st, 200)
        self.assertEqual(del_res, {"deleted": True})

        st, part1_post_del = c.json("GET", f"/api/parts/{part1['part_id']}")
        self.assertEqual(st, 200)
        self.assertIsNone(part1_post_del["part"]["location_id"])
        self.assertEqual(part1_post_del["part"]["storage_location"], expected_label)

        st, set1_post_del = c.json("GET", f"/api/sets/{set1['set_code']}")
        self.assertEqual(st, 200)
        self.assertIsNone(set1_post_del["set"]["location_id"])
        self.assertEqual(set1_post_del["set"]["storage_location"], expected_label)

    def test_rename_sync_does_not_touch_other_warehouses(self) -> None:
        owner, wh1_id, wh2_id = self._setup_owner_and_second_warehouse()

        st, loc1 = owner.json("POST", "/api/locations", {"code": "Z-1", "name": "WH1 Zone"})
        self.assertEqual(st, 201)
        st, p1 = owner.json(
            "POST",
            "/api/parts",
            {"part_name": "WH1 Part", "quantity": 1, "location_id": loc1["id"]},
        )
        self.assertEqual(st, 201)

        st, _ = owner.json("POST", f"/api/warehouses/{wh2_id}/switch", {})
        self.assertEqual(st, 200)
        st, loc2 = owner.json("POST", "/api/locations", {"code": "Z-1", "name": "WH2 Zone"})
        self.assertEqual(st, 201)
        st, p2 = owner.json(
            "POST",
            "/api/parts",
            {"part_name": "WH2 Part", "quantity": 1, "location_id": loc2["id"]},
        )
        self.assertEqual(st, 201)

        # Rename in WH2
        st, _ = owner.json("PUT", f"/api/locations/{loc2['id']}", {"code": "Z-2", "name": "WH2 Renamed"})
        self.assertEqual(st, 200)
        st, p2_after = owner.json("GET", f"/api/parts/{p2['part_id']}")
        self.assertEqual(st, 200)
        self.assertEqual(p2_after["part"]["storage_location"], f"Z-2 {EM_DASH} WH2 Renamed")

        # Verify WH1 part untouched
        st, _ = owner.json("POST", f"/api/warehouses/{wh1_id}/switch", {})
        self.assertEqual(st, 200)
        st, p1_after = owner.json("GET", f"/api/parts/{p1['part_id']}")
        self.assertEqual(st, 200)
        self.assertEqual(p1_after["part"]["storage_location"], f"Z-1 {EM_DASH} WH1 Zone")


if __name__ == "__main__":
    unittest.main()
