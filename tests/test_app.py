"""Automated tests for Excel import, computed formulas, and HTTP REST API."""

from __future__ import annotations

import base64
import csv
import http.client
import io
import json
import os
import sqlite3
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import xml.sax.saxutils as saxutils
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import db
import excel_importer
import integrations
import server

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent


def _col_letter(idx: int) -> str:
    """Convert 0-based column index to Excel column letters (A, B, ..., AA)."""
    letters = []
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
        wb_sheets = []
        rels = []
        for idx, name in enumerate(sheet_names, start=1):
            rid = f"rId{idx}"
            esc_name = saxutils.escape(name, {'"': "&quot;"})
            wb_sheets.append(f'<sheet name="{esc_name}" sheetId="{idx}" r:id="{rid}"/>')
            rels.append(
                f'<Relationship Id="{rid}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )

            rows_xml = []
            for r_idx, row in enumerate(sheets[name], start=1):
                cells_xml = []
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


def _build_sample_workbook_xlsx() -> bytes:
    """Build a synthetic in-memory workbook fixture with sets, parts, and missing parts."""
    return _build_minimal_xlsx(
        {
            "Listeler": [
                ["Markalar", "Kategoriler"],
                ["LEGO", "Brick"],
                ["Unico", "Plate"],
                ["Mega Bloks", "Tile"],
                ["Sluban", "Slope"],
                ["Diğer", "Diğer"],
            ],
            "Setler": [
                [
                    "Set Kodu",
                    "Marka",
                    "Set Adı",
                    "Tema / Seri",
                    "Yıl",
                    "Katalog Parça Sayısı",
                    "Tamlık Durumu",
                    "Kutu / Kitapçık",
                    "Saklama Yeri",
                    "Notlar",
                ],
                [
                    "10698",
                    "LEGO",
                    "Classic Büyük Boy Yaratıcı Yapım Kutusu",
                    "Classic",
                    "2015",
                    "790",
                    "Eksik Parçalı",
                    "Kutu + Kitapçık",
                    "Dolap 1",
                    "",
                ],
                [
                    "8502",
                    "Unico",
                    "İtfaiye İstasyonu",
                    "City",
                    "2020",
                    "120",
                    "Tam",
                    "Kutu + Kitapçık",
                    "Dolap 2",
                    "",
                ],
            ],
            "Parça Envanteri": [
                [
                    "Kayıt ID",
                    "Marka",
                    "Parça Kodu",
                    "Parça Adı / Açıklama",
                    "Renk",
                    "Kategori",
                    "Set Bağlantısı",
                    "Bağlı Set Kodu",
                    "Mevcut Adet",
                    "Hedef Adet",
                    "Saklama Yeri",
                    "Kondisyon",
                    "Notlar",
                ],
                [
                    "P-001",
                    "LEGO",
                    "3001",
                    "Brick 2x4",
                    "Kırmızı",
                    "Brick",
                    "Sete Ait",
                    "10698",
                    "6",
                    "8",
                    "Kutu A1",
                    "İyi",
                    "",
                ],
                [
                    "P-002",
                    "Unico",
                    "U-10",
                    "Plate 4x4",
                    "Mavi",
                    "Plate",
                    "Sete Ait",
                    "8502",
                    "12",
                    "12",
                    "Kutu B1",
                    "Çok İyi",
                    "",
                ],
                [
                    "P-003",
                    "LEGO",
                    "3005",
                    "Brick 1x1",
                    "Sarı",
                    "Brick",
                    "Serbest / Tekil Parça",
                    "-",
                    "15",
                    "",
                    "Kutu C1",
                    "İyi",
                    "",
                ],
                [
                    "P-004",
                    "LEGO",
                    "3020",
                    "Plate 2x4",
                    "Siyah",
                    "Plate",
                    "Bilinmiyor (Seti Belirsiz)",
                    "-",
                    "3",
                    "",
                    "Kutu D1",
                    "İyi",
                    "",
                ],
            ],
            "Eksik Parçalar": [
                [
                    "Eksik ID",
                    "İlgili Set Kodu",
                    "Marka",
                    "Parça Kodu",
                    "Parça Adı / Açıklama",
                    "Renk",
                    "Eksik Adet",
                    "Temin Durumu",
                    "Öncelik",
                    "Tespit Tarihi",
                    "Notlar",
                ],
                [
                    "E-001",
                    "10698",
                    "LEGO",
                    "3001",
                    "Brick 2x4",
                    "Kırmızı",
                    "2",
                    "Eksik / Aranıyor",
                    "Yüksek",
                    "2026-11-25",
                    "",
                ],
                [
                    "E-002",
                    "BİLİNMİYOR",
                    "LEGO",
                    "3020",
                    "Plate 2x4",
                    "Siyah",
                    "1",
                    "Sipariş Verildi",
                    "Orta",
                    "2026-11-25",
                    "",
                ],
            ],
        }
    )


class AppApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test.db"
        self.cfg = server.AppConfig(
            db_path=self.db_path,
            public_dir=ROOT_DIR / "public",
        )
        server.ensure_initialized(self.cfg)
        with db.connection_scope(self.db_path) as conn:
            excel_importer.import_xlsx_into_db(conn, _build_sample_workbook_xlsx(), replace=True)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp_dir.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | str]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req) as resp:
                raw = resp.read().decode("utf-8")
                ctype = resp.headers.get("Content-Type", "")
                if "application/json" in ctype:
                    return resp.status, json.loads(raw)
                return resp.status, raw
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8")
            return err.code, json.loads(raw)

    def _req_raw(self, method: str, path: str) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, headers={"Connection": "close"})
            resp = conn.getresponse()
            body = resp.read()
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, body
        finally:
            conn.close()

    def test_seeded_excel_summary_matches_workbook(self) -> None:
        status, summary = self._req("GET", "/api/summary")
        self.assertEqual(status, 200)
        kpis = summary["kpis"]
        self.assertEqual(kpis["part_entries"], 4)
        self.assertEqual(kpis["total_parts_in_stock"], 36)
        self.assertEqual(kpis["total_sets"], 2)
        self.assertEqual(kpis["complete_sets"], 1)
        self.assertEqual(kpis["incomplete_sets"], 1)
        self.assertEqual(kpis["unknown_set_entries"], 1)
        self.assertEqual(kpis["unknown_set_part_qty"], 3)
        self.assertEqual(kpis["open_missing_parts"], 3)

        totals = summary["brand_totals"]
        self.assertEqual(totals["part_quantity"], 36)
        self.assertEqual(totals["set_count"], 2)
        self.assertEqual(totals["open_missing_count"], 3)

    def test_computed_fields_on_parts_sets_and_missing(self) -> None:
        _, parts_res = self._req("GET", "/api/parts")
        parts = {p["part_id"]: p for p in parts_res["items"]}
        self.assertEqual(parts["P-001"]["linked_set_name"], "Classic Büyük Boy Yaratıcı Yapım Kutusu")
        self.assertEqual(parts["P-001"]["missing_quantity"], 2)
        self.assertFalse(parts["P-001"]["is_unknown_set"])
        self.assertEqual(parts["P-003"]["linked_set_name"], "Loose Part")
        self.assertEqual(parts["P-004"]["linked_set_name"], "Unknown Set")
        self.assertTrue(parts["P-004"]["is_unknown_set"])

        _, sets_res = self._req("GET", "/api/sets")
        sets = {s["set_code"]: s for s in sets_res["items"]}
        self.assertEqual(sets["10698"]["recorded_part_count"], 6)
        self.assertEqual(sets["10698"]["open_missing_quantity"], 2)
        self.assertEqual(sets["8502"]["recorded_part_count"], 12)
        self.assertEqual(sets["8502"]["open_missing_quantity"], 0)

        _, missing_res = self._req("GET", "/api/missing")
        missing = {m["missing_id"]: m for m in missing_res["items"]}
        self.assertEqual(missing["E-001"]["related_set_name"], "Classic Büyük Boy Yaratıcı Yapım Kutusu")
        self.assertEqual(missing["E-001"]["detected_date"], "2026-11-25")
        self.assertEqual(missing["E-002"]["related_set_name"], "Unknown Set / General")

    def test_crud_and_live_recalculation(self) -> None:
        # Create a new part linked to set 10698
        st, created_part = self._req(
            "POST",
            "/api/parts",
            {
                "brand": "LEGO",
                "part_code": "3004",
                "part_name": "Brick 1x2",
                "color": "Red",
                "category": "Brick",
                "set_connection": "Belongs to Set",
                "linked_set_code": "10698",
                "quantity": 4,
                "target_quantity": 6,
                "storage_location": "Box A2",
                "condition": "Good",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(created_part["part_id"], "P-005")
        self.assertEqual(created_part["missing_quantity"], 2)

        # Verify Set 10698 recorded_part_count jumped from 6 to 10
        _, set_detail = self._req("GET", "/api/sets/10698")
        self.assertEqual(set_detail["set"]["recorded_part_count"], 10)

        # Mark E-001 as found -> open missing count drops from 3 to 1
        st, updated_missing = self._req(
            "PUT", "/api/missing/E-001", {"procurement_status": "Found / Completed"}
        )
        self.assertEqual(st, 200)
        self.assertEqual(updated_missing["procurement_status"], "Found / Completed")

        _, summary = self._req("GET", "/api/summary")
        self.assertEqual(summary["kpis"]["open_missing_parts"], 1)
        self.assertEqual(summary["kpis"]["total_parts_in_stock"], 40)

        # Delete the created part
        st, _ = self._req("DELETE", "/api/parts/P-005")
        self.assertEqual(st, 200)

    def test_static_frontend_and_csv_export(self) -> None:
        st, html = self._req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("BRICK INVENTORY", html)

        st, csv_body = self._req("GET", "/api/export/parts.csv")
        self.assertEqual(st, 200)
        self.assertIn("P-001", csv_body)
        self.assertIn("Brick 2x4", csv_body)

    def test_starts_cleanly_without_excel_file(self) -> None:
        with tempfile.TemporaryDirectory() as empty_dir:
            fresh_cfg = server.AppConfig(
                db_path=Path(empty_dir) / "fresh.db",
                public_dir=ROOT_DIR / "public",
            )
            server.ensure_initialized(fresh_cfg)
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(fresh_cfg))
            port = httpd.server_address[1]
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/lookups") as resp:
                    lookups = json.loads(resp.read().decode("utf-8"))
                self.assertIn("Brands", lookups)
                self.assertGreaterEqual(len(lookups["Brands"]), 5)

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/summary") as resp:
                    summary = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(summary["kpis"]["part_entries"], 0)
                self.assertEqual(summary["kpis"]["total_sets"], 0)
                self.assertEqual(summary["kpis"]["open_missing_parts"], 0)

                # Independent XLSX import works on the clean DB
                b64 = base64.b64encode(_build_sample_workbook_xlsx()).decode("ascii")
                import_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/import/xlsx",
                    data=json.dumps({"data": b64, "replace": True}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(import_req) as resp:
                    self.assertEqual(resp.status, 200)
                    imported = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(imported["imported"]["sets"], 2)
                self.assertEqual(imported["imported"]["parts"], 4)

                # Independent CSV exports work on the clean DB
                for ep in ("/api/export/parts.csv", "/api/export/sets.csv", "/api/export/missing.csv"):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}") as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn("text/csv", resp.headers.get("Content-Type", ""))
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_import_xlsx_valid_base64(self) -> None:
        xlsx_bytes = _build_minimal_xlsx(
            {
                "Listeler": [
                    ["Markalar", "Kategoriler"],
                    ["LEGO", "Brick"],
                    ["Cobi", "Plate"],
                ],
                "Setler": [
                    [
                        "Set Kodu",
                        "Marka",
                        "Set Adı",
                        "Tema / Seri",
                        "Yıl",
                        "Katalog Parça Sayısı",
                        "Tamlık Durumu",
                        "Kutu / Kitapçık",
                        "Saklama Yeri",
                        "Notlar",
                    ],
                    [
                        "99001",
                        "Cobi",
                        "Test Gemisi",
                        "Tarihi",
                        "2024",
                        "500",
                        "Tam",
                        "Kutu + Kitapçık",
                        "Raf 1",
                        "İçe aktarıldı",
                    ],
                ],
                "Parça Envanteri": [
                    [
                        "Kayıt ID",
                        "Marka",
                        "Parça Kodu",
                        "Parça Adı / Açıklama",
                        "Renk",
                        "Kategori",
                        "Set Bağlantısı",
                        "Bağlı Set Kodu",
                        "Mevcut Adet",
                        "Hedef Adet",
                        "Saklama Yeri",
                        "Kondisyon",
                        "Notlar",
                    ],
                    [
                        "P-101",
                        "Cobi",
                        "C-24",
                        "Gövde Parçası",
                        "Gri",
                        "Brick",
                        "Sete Ait",
                        "99001",
                        "10",
                        "12",
                        "Kutu Z",
                        "İyi",
                        "",
                    ],
                ],
                "Eksik Parçalar": [
                    [
                        "Eksik ID",
                        "İlgili Set Kodu",
                        "Marka",
                        "Parça Kodu",
                        "Parça Adı / Açıklama",
                        "Renk",
                        "Eksik Adet",
                        "Temin Durumu",
                        "Öncelik",
                        "Tespit Tarihi",
                        "Notlar",
                    ],
                    [
                        "E-101",
                        "99001",
                        "Cobi",
                        "C-24",
                        "Gövde Parçası",
                        "Gri",
                        "2",
                        "Eksik / Aranıyor",
                        "Yüksek",
                        "2026-11-26",
                        "",
                    ],
                ],
            }
        )
        b64_payload = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(
            xlsx_bytes
        ).decode("ascii")

        st, res = self._req("POST", "/api/import/xlsx", {"data": b64_payload, "replace": True})
        self.assertEqual(st, 200)
        self.assertEqual(res["imported"]["sets"], 1)
        self.assertEqual(res["imported"]["parts"], 1)
        self.assertEqual(res["imported"]["missing_parts"], 1)

        st, sets_res = self._req("GET", "/api/sets")
        self.assertEqual(st, 200)
        self.assertEqual(len(sets_res["items"]), 1)
        self.assertEqual(sets_res["items"][0]["set_code"], "99001")
        self.assertEqual(sets_res["items"][0]["set_name"], "Test Gemisi")
        self.assertEqual(sets_res["items"][0]["recorded_part_count"], 10)
        self.assertEqual(sets_res["items"][0]["open_missing_quantity"], 2)

        st, parts_res = self._req("GET", "/api/parts")
        self.assertEqual(st, 200)
        self.assertEqual(len(parts_res["items"]), 1)
        self.assertEqual(parts_res["items"][0]["part_id"], "P-101")
        self.assertEqual(parts_res["items"][0]["linked_set_name"], "Test Gemisi")
        self.assertEqual(parts_res["items"][0]["missing_quantity"], 2)

        st, missing_res = self._req("GET", "/api/missing")
        self.assertEqual(st, 200)
        self.assertEqual(len(missing_res["items"]), 1)
        self.assertEqual(missing_res["items"][0]["missing_id"], "E-101")
        self.assertEqual(missing_res["items"][0]["related_set_name"], "Test Gemisi")

    def test_import_xlsx_invalid_base64_and_corrupt_zip(self) -> None:
        # Empty data
        st, _ = self._req("POST", "/api/import/xlsx", {"data": ""})
        self.assertEqual(st, 400)

        # Invalid base64
        st, _ = self._req("POST", "/api/import/xlsx", {"data": "!!!not-valid-base64!!!"})
        self.assertEqual(st, 400)

        # Valid base64 but not a zip archive
        corrupt_b64 = base64.b64encode(b"this is definitely not a zip file").decode("ascii")
        st, _ = self._req("POST", "/api/import/xlsx", {"data": corrupt_b64})
        self.assertEqual(st, 400)

        # Valid zip archive but missing required xlsx XML entries
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("hello.txt", "world")
        bad_xlsx_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        st, _ = self._req("POST", "/api/import/xlsx", {"data": bad_xlsx_b64})
        self.assertEqual(st, 400)

    def test_import_xlsx_unexpected_sheets_preserves_existing_data(self) -> None:
        _, before_summary = self._req("GET", "/api/summary")
        _, before_parts = self._req("GET", "/api/parts")
        _, before_sets = self._req("GET", "/api/sets")
        _, before_missing = self._req("GET", "/api/missing")

        unexpected_xlsx = _build_minimal_xlsx(
            {
                "AlakasizSayfa": [
                    ["Kolon1", "Kolon2"],
                    ["Deger1", "Deger2"],
                ]
            }
        )
        b64 = base64.b64encode(unexpected_xlsx).decode("ascii")
        st, _ = self._req("POST", "/api/import/xlsx", {"data": b64, "replace": True})
        self.assertEqual(st, 400)

        # Verify existing DB data was NOT deleted or corrupted
        _, after_summary = self._req("GET", "/api/summary")
        _, after_parts = self._req("GET", "/api/parts")
        _, after_sets = self._req("GET", "/api/sets")
        _, after_missing = self._req("GET", "/api/missing")
        self.assertEqual(after_summary["kpis"], before_summary["kpis"])
        self.assertEqual(after_parts["items"], before_parts["items"])
        self.assertEqual(after_sets["items"], before_sets["items"])
        self.assertEqual(after_missing["items"], before_missing["items"])

    def test_import_xlsx_empty_listeler_restores_default_lookups(self) -> None:
        empty_listeler_xlsx = _build_minimal_xlsx({"Listeler": []})
        b64 = base64.b64encode(empty_listeler_xlsx).decode("ascii")
        st, res = self._req("POST", "/api/import/xlsx", {"data": b64, "replace": True})
        self.assertEqual(st, 200)
        self.assertEqual(res["imported"]["lookups"], 0)

        st, lookups = self._req("GET", "/api/lookups")
        self.assertEqual(st, 200)
        for category, expected_values in db.DEFAULT_LOOKUPS.items():
            self.assertIn(category, lookups)
            actual_values = [item["value"] for item in lookups[category]]
            for val in expected_values:
                self.assertIn(val, actual_values)

    def test_lookups_crud_and_protection(self) -> None:
        # Add new option
        st, created = self._req(
            "POST", "/api/lookups", {"category": "Brands", "value": "Pantasy"}
        )
        self.assertIn(st, (200, 201))
        self.assertEqual(created["category"], "Brands")
        self.assertEqual(created["value"], "Pantasy")

        # Duplicate option -> 409
        st, _ = self._req(
            "POST", "/api/lookups", {"category": "Brands", "value": "Pantasy"}
        )
        self.assertEqual(st, 409)

        # Fetch lookups and locate the newly added custom option
        st, lookups = self._req("GET", "/api/lookups")
        self.assertEqual(st, 200)
        pantasy_item = next(
            (item for item in lookups["Brands"] if item["value"] == "Pantasy"), None
        )
        self.assertIsNotNone(pantasy_item)
        self.assertFalse(pantasy_item["protected"])

        # Delete custom (unprotected) option -> 200
        st, _ = self._req("DELETE", f"/api/lookups/{pantasy_item['id']}")
        self.assertEqual(st, 200)

        # Verify removed
        _, lookups_after = self._req("GET", "/api/lookups")
        self.assertFalse(
            any(item["value"] == "Pantasy" for item in lookups_after["Brands"])
        )

        # Locate a protected option and attempt deletion -> 400
        protected_item = next(
            (
                item
                for item in lookups_after["Set Connection"]
                if item["value"] == "Belongs to Set"
            ),
            None,
        )
        self.assertIsNotNone(protected_item)
        self.assertTrue(protected_item["protected"])

        st, _ = self._req("DELETE", f"/api/lookups/{protected_item['id']}")
        self.assertEqual(st, 400)

        # Verify protected option still exists in DB
        _, lookups_check = self._req("GET", "/api/lookups")
        self.assertTrue(
            any(
                item["id"] == protected_item["id"] and item["value"] == "Belongs to Set"
                for item in lookups_check["Set Connection"]
            )
        )

        # Delete unknown ID -> 404
        st, _ = self._req("DELETE", "/api/lookups/999999")
        self.assertEqual(st, 404)

    def test_crud_edge_cases_validation(self) -> None:
        # PUT with empty required name -> 400
        st, _ = self._req("PUT", "/api/parts/P-001", {"part_name": ""})
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/parts/P-001", {"part_name": "   "})
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/sets/10698", {"set_name": ""})
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/sets/10698", {"set_name": "   "})
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/missing/E-001", {"part_name": ""})
        self.assertEqual(st, 400)

        # Negative numbers on POST and PUT -> 400
        st, _ = self._req(
            "POST",
            "/api/parts",
            {"part_name": "Negative Qty", "quantity": -1},
        )
        self.assertEqual(st, 400)

        st, _ = self._req(
            "POST",
            "/api/parts",
            {"part_name": "Negative Target", "quantity": 1, "target_quantity": -5},
        )
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/parts/P-001", {"quantity": -1})
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/parts/P-001", {"target_quantity": -3})
        self.assertEqual(st, 400)

        st, _ = self._req(
            "POST",
            "/api/sets",
            {"set_code": "NEG-1", "set_name": "Negative Catalog", "catalog_part_count": -10},
        )
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/sets/10698", {"catalog_part_count": -1})
        self.assertEqual(st, 400)

        st, _ = self._req(
            "POST", "/api/missing", {"part_name": "Zero Missing", "missing_quantity": 0}
        )
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/missing/E-001", {"missing_quantity": -2})
        self.assertEqual(st, 400)

        # Invalid year (< 1900 or > 2100) on POST and PUT -> 400
        st, _ = self._req(
            "POST",
            "/api/sets",
            {"set_code": "YIL-1", "set_name": "Old Set", "year": 1899},
        )
        self.assertEqual(st, 400)

        st, _ = self._req(
            "POST",
            "/api/sets",
            {"set_code": "YIL-2", "set_name": "Future Set", "year": 2101},
        )
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/sets/10698", {"year": 1899})
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/sets/10698", {"year": 2101})
        self.assertEqual(st, 400)

    def test_crud_duplicate_pk_and_not_found(self) -> None:
        # Duplicate PK -> 409
        st, _ = self._req(
            "POST",
            "/api/sets",
            {"set_code": "10698", "set_name": "Duplicate Set"},
        )
        self.assertEqual(st, 409)

        st, _ = self._req(
            "POST",
            "/api/parts",
            {"part_id": "P-001", "part_name": "Duplicate Part"},
        )
        self.assertEqual(st, 409)

        st, _ = self._req(
            "POST",
            "/api/missing",
            {"missing_id": "E-001", "part_name": "Duplicate Missing"},
        )
        self.assertEqual(st, 409)

        # Not found (GET / PUT / DELETE) -> 404
        st, _ = self._req("GET", "/api/sets/NONEXISTENT-999")
        self.assertEqual(st, 404)
        st, _ = self._req("PUT", "/api/sets/NONEXISTENT-999", {"set_name": "X"})
        self.assertEqual(st, 404)
        st, _ = self._req("DELETE", "/api/sets/NONEXISTENT-999")
        self.assertEqual(st, 404)

        st, _ = self._req("PUT", "/api/parts/P-999", {"part_name": "X"})
        self.assertEqual(st, 404)
        st, _ = self._req("DELETE", "/api/parts/P-999")
        self.assertEqual(st, 404)

        st, _ = self._req("PUT", "/api/missing/E-999", {"part_name": "X"})
        self.assertEqual(st, 404)
        st, _ = self._req("DELETE", "/api/missing/E-999")
        self.assertEqual(st, 404)

    def test_turkish_unknown_set_resolution(self) -> None:
        variants = ["bilinmiyor", "Bilinmiyor", "BİLİNMİYOR", "BILINMIYOR", "UNKNOWN", "unknown"]
        set_map = {"10698": "Classic Büyük Boy Yaratıcı Yapım Kutusu"}

        for variant in variants:
            # Direct helper check
            self.assertEqual(
                db.resolve_missing_set_name(variant, set_map),
                "Unknown Set / General",
                msg=f"Failed for variant: {variant}",
            )

            # End-to-end API check
            st, created = self._req(
                "POST",
                "/api/missing",
                {
                    "related_set_code": variant,
                    "part_name": f"Test Part ({variant})",
                    "missing_quantity": 1,
                },
            )
            self.assertEqual(st, 201)
            self.assertEqual(
                created["related_set_name"],
                "Unknown Set / General",
                msg=f"API resolution failed for variant: {variant}",
            )

    def test_security_path_traversal(self) -> None:
        traversal_paths = [
            "/../server.py",
            "/%2e%2e/server.py",
            "/..%2f..%2fserver.py",
        ]
        for raw_path in traversal_paths:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            try:
                conn.request("GET", raw_path, headers={"Connection": "close"})
                resp = conn.getresponse()
                body = resp.read().decode("utf-8", errors="replace")
                self.assertIn(resp.status, (403, 404), msg=f"Path traversal allowed for {raw_path}")
                self.assertNotIn("def make_handler", body)
            finally:
                conn.close()

    def test_security_payload_too_large(self) -> None:
        oversized_length = str(server.MAX_BODY_BYTES + 1)
        for method, path in [("POST", "/api/parts"), ("PUT", "/api/parts/P-001")]:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            try:
                conn.putrequest(method, path)
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", oversized_length)
                conn.putheader("Connection", "close")
                conn.endheaders()
                resp = conn.getresponse()
                raw = resp.read().decode("utf-8", errors="replace")
                self.assertEqual(resp.status, 413, msg=f"Expected 413 for {method} {path}, got {resp.status}: {raw}")
            finally:
                conn.close()

    def test_csv_exports_formula_injection_sanitization(self) -> None:
        # 1. parts.csv: formula payloads + plain "-" in linked_set_code
        st, created_part = self._req(
            "POST",
            "/api/parts",
            {
                "brand": "LEGO",
                "part_code": "CSV-1",
                "part_name": "=SUM(A1)",
                "color": "+1+1",
                "category": "Brick",
                "set_connection": "Loose / Single Part",
                "linked_set_code": "-",
                "quantity": 1,
                "storage_location": "@cmd",
                "condition": "Good",
                "notes": "-cmd",
            },
        )
        self.assertEqual(st, 201)
        part_id = created_part["part_id"]

        st, parts_csv = self._req("GET", "/api/export/parts.csv")
        self.assertEqual(st, 200)
        part_rows = list(csv.reader(io.StringIO(parts_csv.lstrip("\ufeff")), delimiter=";"))
        part_row = next((r for r in part_rows if r and r[0] == part_id), None)
        self.assertIsNotNone(part_row)
        self.assertEqual(part_row[3], "'=SUM(A1)")   # Part Name
        self.assertEqual(part_row[4], "'+1+1")       # Color
        self.assertEqual(part_row[7], "-")           # Linked Set Code (plain "-" preserved)
        self.assertEqual(part_row[12], "'@cmd")      # Storage Location
        self.assertEqual(part_row[14], "'-cmd")      # Notes

        # 2. sets.csv: formula payloads + plain "-"
        st, _ = self._req(
            "POST",
            "/api/sets",
            {
                "set_code": "CSV-SET-1",
                "brand": "LEGO",
                "set_name": "=SUM(A1)",
                "theme_series": "+1+1",
                "storage_location": "@cmd",
                "notes": "-cmd",
            },
        )
        self.assertEqual(st, 201)
        st, _ = self._req(
            "POST",
            "/api/sets",
            {
                "set_code": "CSV-SET-2",
                "brand": "LEGO",
                "set_name": "Normal Set",
                "notes": "-",
            },
        )
        self.assertEqual(st, 201)

        st, sets_csv = self._req("GET", "/api/export/sets.csv")
        self.assertEqual(st, 200)
        set_rows = list(csv.reader(io.StringIO(sets_csv.lstrip("\ufeff")), delimiter=";"))
        set_row_1 = next((r for r in set_rows if r and r[0] == "CSV-SET-1"), None)
        set_row_2 = next((r for r in set_rows if r and r[0] == "CSV-SET-2"), None)
        self.assertIsNotNone(set_row_1)
        self.assertIsNotNone(set_row_2)
        self.assertEqual(set_row_1[2], "'=SUM(A1)")  # Set Name
        self.assertEqual(set_row_1[3], "'+1+1")      # Theme / Series
        self.assertEqual(set_row_1[10], "'@cmd")     # Storage Location
        self.assertEqual(set_row_1[11], "'-cmd")     # Notes
        self.assertEqual(set_row_2[11], "-")         # Plain "-" preserved

        # 3. missing.csv: formula payloads + plain "-" in related_set_code
        st, created_missing = self._req(
            "POST",
            "/api/missing",
            {
                "related_set_code": "-",
                "brand": "LEGO",
                "part_code": "@cmd",
                "part_name": "=SUM(A1)",
                "color": "+1+1",
                "missing_quantity": 1,
                "notes": "-cmd",
            },
        )
        self.assertEqual(st, 201)
        missing_id = created_missing["missing_id"]

        st, missing_csv = self._req("GET", "/api/export/missing.csv")
        self.assertEqual(st, 200)
        missing_rows = list(csv.reader(io.StringIO(missing_csv.lstrip("\ufeff")), delimiter=";"))
        missing_row = next((r for r in missing_rows if r and r[0] == missing_id), None)
        self.assertIsNotNone(missing_row)
        self.assertEqual(missing_row[1], "-")          # Related Set Code (plain "-" preserved)
        self.assertEqual(missing_row[4], "'@cmd")      # Part Code
        self.assertEqual(missing_row[5], "'=SUM(A1)")  # Part Name
        self.assertEqual(missing_row[6], "'+1+1")      # Color
        self.assertEqual(missing_row[11], "'-cmd")     # Notes

    def test_pwa_endpoints_and_html_meta(self) -> None:
        # manifest.webmanifest
        st, headers, raw = self._req_raw("GET", "/manifest.webmanifest")
        self.assertEqual(st, 200)
        self.assertIn("application/manifest+json", headers.get("content-type", ""))
        manifest = json.loads(raw.decode("utf-8"))
        for key in ("name", "short_name", "start_url", "display", "theme_color", "background_color", "icons"):
            self.assertIn(key, manifest)
        self.assertGreaterEqual(len(manifest["icons"]), 3)
        icon_sizes = {icon.get("sizes") for icon in manifest["icons"]}
        self.assertIn("192x192", icon_sizes)
        self.assertIn("512x512", icon_sizes)
        self.assertTrue(any("maskable" in (icon.get("purpose") or "") for icon in manifest["icons"]))

        # sw.js with Cache-Control: no-cache
        st, headers, raw = self._req_raw("GET", "/sw.js")
        self.assertEqual(st, 200)
        self.assertIn("no-cache", headers.get("cache-control", "").lower())
        self.assertGreater(len(raw), 0)

        # PNG icons with valid PNG header and IHDR dimensions
        png_specs = [
            ("/icons/icon-192.png", 192, 192),
            ("/icons/icon-512.png", 512, 512),
            ("/icons/icon-maskable-512.png", 512, 512),
        ]
        for icon_path, exp_w, exp_h in png_specs:
            st, headers, raw = self._req_raw("GET", icon_path)
            self.assertEqual(st, 200, msg=f"Failed fetching {icon_path}")
            self.assertEqual(headers.get("content-type"), "image/png")
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(raw[12:16], b"IHDR")
            width, height = struct.unpack(">II", raw[16:24])
            self.assertEqual((width, height), (exp_w, exp_h), msg=f"Unexpected dimensions for {icon_path}")

        # SVG icon
        st, headers, raw = self._req_raw("GET", "/icons/icon.svg")
        self.assertEqual(st, 200)
        self.assertEqual(headers.get("content-type"), "image/svg+xml")
        self.assertIn(b"<svg", raw)

        # index.html PWA meta tags and UI elements
        st, html = self._req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("manifest.webmanifest", html)
        self.assertIn("theme-color", html)
        self.assertIn("apple-touch-icon", html)
        self.assertIn('id="offline-banner"', html)
        self.assertIn('id="btn-install-pwa"', html)

    def test_photo_upload_get_and_validation(self) -> None:
        valid_samples = [
            ("image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, False),
            ("image/jpeg", b"\xff\xd8\xff\xe0" + b"\x00" * 32, True),
            ("image/webp", b"RIFF\x24\x00\x00\x00WEBP" + b"\x00" * 32, True),
        ]
        for expected_mime, raw_bytes, use_data_url in valid_samples:
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            payload_data = f"data:{expected_mime};base64,{b64}" if use_data_url else b64
            st, res = self._req(
                "POST",
                "/api/photos",
                {"data": payload_data, "width": 320, "height": 240},
            )
            self.assertEqual(st, 201, msg=f"Failed upload for {expected_mime}")
            self.assertEqual(res["mime_type"], expected_mime)
            self.assertEqual(res["byte_size"], len(raw_bytes))
            self.assertEqual(res["width"], 320)
            self.assertEqual(res["height"], 240)
            self.assertEqual(res["photo_url"], f"/api/photos/{res['photo_id']}")

            st, headers, fetched = self._req_raw("GET", res["photo_url"])
            self.assertEqual(st, 200)
            self.assertEqual(headers.get("content-type"), expected_mime)
            self.assertEqual(headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(headers.get("cache-control"), "private, max-age=3600")
            self.assertEqual(headers.get("vary"), "Cookie")
            self.assertEqual(fetched, raw_bytes)

        # Reject SVG, HTML, corrupt base64, empty, and plain text -> 400
        invalid_payloads = [
            base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>').decode("ascii"),
            base64.b64encode(b"<html><body><script>alert(1)</script></body></html>").decode("ascii"),
            "!!!not-valid-base64!!!",
            "",
            base64.b64encode(b"just some plain text").decode("ascii"),
        ]
        for bad_data in invalid_payloads:
            st, _ = self._req("POST", "/api/photos", {"data": bad_data})
            self.assertEqual(st, 400, msg=f"Expected 400 for invalid photo payload: {bad_data[:30]}")

        # Reject > 512 KB photo -> 413
        oversized_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (server.MAX_PHOTO_BYTES - 7))
        self.assertGreater(len(oversized_png), server.MAX_PHOTO_BYTES)
        st, _ = self._req(
            "POST",
            "/api/photos",
            {"data": base64.b64encode(oversized_png).decode("ascii")},
        )
        self.assertEqual(st, 413)

    def test_photo_lifecycle_with_parts_and_sets(self) -> None:
        def upload_png(tag: bytes) -> str:
            raw = b"\x89PNG\r\n\x1a\n" + tag.ljust(32, b"\x00")
            st, res = self._req(
                "POST",
                "/api/photos",
                {"data": base64.b64encode(raw).decode("ascii"), "width": 100, "height": 100},
            )
            self.assertEqual(st, 201)
            return res["photo_id"]

        photo_a = upload_png(b"A")
        photo_b = upload_png(b"B")
        photo_c = upload_png(b"C")
        photo_d = upload_png(b"D")
        photo_e = upload_png(b"E")

        # Non-existent photo_id rejected on POST/PUT for parts and sets -> 400
        st, _ = self._req("POST", "/api/parts", {"part_name": "Bad Photo", "photo_id": "nonexistent123"})
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/parts/P-001", {"photo_id": "nonexistent123"})
        self.assertEqual(st, 400)
        st, _ = self._req(
            "POST",
            "/api/sets",
            {"set_code": "BAD-F", "set_name": "Bad Photo Set", "photo_id": "nonexistent123"},
        )
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/sets/10698", {"photo_id": "nonexistent123"})
        self.assertEqual(st, 400)

        # Create part with photo_a
        st, part = self._req(
            "POST",
            "/api/parts",
            {"part_name": "Part With Photo", "quantity": 2, "photo_id": photo_a},
        )
        self.assertEqual(st, 201)
        part_id = part["part_id"]
        self.assertEqual(part["photo_id"], photo_a)
        self.assertEqual(part["photo_url"], f"/api/photos/{photo_a}")

        # Verify photo_id / photo_url in GET /api/parts list
        _, parts_list = self._req("GET", "/api/parts")
        listed_part = next(p for p in parts_list["items"] if p["part_id"] == part_id)
        self.assertEqual(listed_part["photo_id"], photo_a)
        self.assertEqual(listed_part["photo_url"], f"/api/photos/{photo_a}")

        # PUT without photo_id preserves existing photo_a
        st, updated = self._req("PUT", f"/api/parts/{part_id}", {"notes": "Keep photo"})
        self.assertEqual(st, 200)
        self.assertEqual(updated["photo_id"], photo_a)
        st_get, _, _ = self._req_raw("GET", f"/api/photos/{photo_a}")
        self.assertEqual(st_get, 200)

        # PUT replacing photo_a with photo_b auto-deletes photo_a
        st, updated = self._req("PUT", f"/api/parts/{part_id}", {"photo_id": photo_b})
        self.assertEqual(st, 200)
        self.assertEqual(updated["photo_id"], photo_b)
        st_a, _, _ = self._req_raw("GET", f"/api/photos/{photo_a}")
        st_b, _, _ = self._req_raw("GET", f"/api/photos/{photo_b}")
        self.assertEqual(st_a, 404)
        self.assertEqual(st_b, 200)

        # PUT with photo_id="" clears reference and auto-deletes photo_b
        st, updated = self._req("PUT", f"/api/parts/{part_id}", {"photo_id": ""})
        self.assertEqual(st, 200)
        self.assertEqual(updated["photo_id"], "")
        self.assertEqual(updated["photo_url"], "")
        st_b, _, _ = self._req_raw("GET", f"/api/photos/{photo_b}")
        self.assertEqual(st_b, 404)

        # Attach photo_c and DELETE part -> auto-deletes photo_c
        st, _ = self._req("PUT", f"/api/parts/{part_id}", {"photo_id": photo_c})
        self.assertEqual(st, 200)
        st, _ = self._req("DELETE", f"/api/parts/{part_id}")
        self.assertEqual(st, 200)
        st_c, _, _ = self._req_raw("GET", f"/api/photos/{photo_c}")
        self.assertEqual(st_c, 404)

        # Create set with photo_d, verify list + detail, then DELETE set -> auto-deletes photo_d
        st, created_set = self._req(
            "POST",
            "/api/sets",
            {"set_code": "FOTO-SET", "set_name": "Set With Photo", "photo_id": photo_d},
        )
        self.assertEqual(st, 201)
        self.assertEqual(created_set["photo_id"], photo_d)
        self.assertEqual(created_set["photo_url"], f"/api/photos/{photo_d}")

        _, sets_list = self._req("GET", "/api/sets")
        listed_set = next(s for s in sets_list["items"] if s["set_code"] == "FOTO-SET")
        self.assertEqual(listed_set["photo_id"], photo_d)
        self.assertEqual(listed_set["photo_url"], f"/api/photos/{photo_d}")

        _, set_detail = self._req("GET", "/api/sets/FOTO-SET")
        self.assertEqual(set_detail["set"]["photo_id"], photo_d)
        self.assertEqual(set_detail["set"]["photo_url"], f"/api/photos/{photo_d}")

        st, _ = self._req("DELETE", "/api/sets/FOTO-SET")
        self.assertEqual(st, 200)
        st_d, _, _ = self._req_raw("GET", f"/api/photos/{photo_d}")
        self.assertEqual(st_d, 404)

        # DELETE /api/photos/<id> clears references on both parts and sets
        st, _ = self._req("PUT", "/api/parts/P-001", {"photo_id": photo_e})
        self.assertEqual(st, 200)
        st, _ = self._req("PUT", "/api/sets/10698", {"photo_id": photo_e})
        self.assertEqual(st, 200)

        st, _ = self._req("DELETE", f"/api/photos/{photo_e}")
        self.assertEqual(st, 200)
        st_e, _, _ = self._req_raw("GET", f"/api/photos/{photo_e}")
        self.assertEqual(st_e, 404)

        _, parts_after = self._req("GET", "/api/parts")
        p001 = next(p for p in parts_after["items"] if p["part_id"] == "P-001")
        self.assertEqual(p001["photo_id"], "")
        self.assertEqual(p001["photo_url"], "")

        _, set_after = self._req("GET", "/api/sets/10698")
        self.assertEqual(set_after["set"]["photo_id"], "")
        self.assertEqual(set_after["set"]["photo_url"], "")

    def test_backward_compatible_migration_and_lookup_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as mig_dir:
            legacy_db = Path(mig_dir) / "legacy.db"
            conn = sqlite3.connect(legacy_db)
            conn.row_factory = sqlite3.Row
            try:
                # Create legacy schema WITHOUT photos table and WITHOUT foto_id columns
                conn.executescript(
                    """
                    CREATE TABLE lookup_options (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL,
                        value TEXT NOT NULL,
                        sort_order INTEGER NOT NULL DEFAULT 0,
                        UNIQUE(category, value)
                    );
                    CREATE TABLE sets (
                        set_kodu TEXT PRIMARY KEY,
                        marka TEXT NOT NULL,
                        set_adi TEXT NOT NULL,
                        tema_seri TEXT DEFAULT '',
                        yil INTEGER,
                        katalog_parca_sayisi INTEGER,
                        tamlik_durumu TEXT NOT NULL DEFAULT 'Eksik Parçalı',
                        kutu_kitapcik TEXT NOT NULL DEFAULT 'Yok',
                        saklama_yeri TEXT DEFAULT '',
                        notlar TEXT DEFAULT ''
                    );
                    CREATE TABLE parts (
                        kayit_id TEXT PRIMARY KEY,
                        marka TEXT NOT NULL,
                        parca_kodu TEXT NOT NULL,
                        parca_adi TEXT NOT NULL,
                        renk TEXT DEFAULT '',
                        kategori TEXT NOT NULL,
                        set_baglantisi TEXT NOT NULL,
                        bagli_set_kodu TEXT DEFAULT '-',
                        mevcut_adet INTEGER NOT NULL DEFAULT 0,
                        hedef_adet INTEGER,
                        saklama_yeri TEXT DEFAULT '',
                        kondisyon TEXT NOT NULL DEFAULT 'İyi',
                        notlar TEXT DEFAULT ''
                    );
                    CREATE TABLE missing_parts (
                        eksik_id TEXT PRIMARY KEY,
                        ilgili_set_kodu TEXT DEFAULT 'BİLİNMİYOR',
                        marka TEXT NOT NULL,
                        parca_kodu TEXT DEFAULT '',
                        parca_adi TEXT NOT NULL,
                        renk TEXT DEFAULT '',
                        eksik_adet INTEGER NOT NULL DEFAULT 1,
                        temin_durumu TEXT NOT NULL DEFAULT 'Eksik / Aranıyor',
                        oncelik TEXT NOT NULL DEFAULT 'Orta',
                        tespit_tarihi TEXT DEFAULT '',
                        notlar TEXT DEFAULT ''
                    );
                    INSERT INTO sets (set_kodu, marka, set_adi) VALUES ('OLD-1', 'LEGO', 'Eski Set');
                    INSERT INTO parts (kayit_id, marka, parca_kodu, parca_adi, kategori, set_baglantisi, bagli_set_kodu, mevcut_adet)
                    VALUES ('P-OLD', 'LEGO', '3001', 'Eski Parça', 'Brick', 'Sete Ait', 'OLD-1', 5);
                    """
                )
                conn.commit()

                # Run init_db migration
                db.init_db(conn)

                # Verify photos table and foto_id columns exist
                tables = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                self.assertIn("photos", tables)
                part_cols = {r[1] for r in conn.execute("PRAGMA table_info(parts)").fetchall()}
                set_cols = {r[1] for r in conn.execute("PRAGMA table_info(sets)").fetchall()}
                self.assertIn("photo_id", part_cols)
                self.assertIn("photo_id", set_cols)

                # Verify legacy data is preserved intact
                migrated_set = db.get_set(conn, "OLD-1")
                migrated_part = db.get_part(conn, "P-OLD")
                self.assertIsNotNone(migrated_set)
                self.assertIsNotNone(migrated_part)
                self.assertEqual(migrated_set["set_name"], "Eski Set")
                self.assertEqual(migrated_set["photo_id"], "")
                self.assertEqual(migrated_set["photo_url"], "")
                self.assertEqual(migrated_part["part_name"], "Eski Parça")
                self.assertEqual(migrated_part["photo_id"], "")
                self.assertEqual(migrated_part["photo_url"], "")

                # Lookup preservation: seed defaults, delete an optional lookup, re-run ensure_default_lookups
                db.ensure_default_lookups(conn)
                conn.execute(
                    "DELETE FROM lookup_options WHERE category = 'Brands' AND value = 'Sluban'"
                )
                # Also remove a protected value directly to confirm it gets restored
                conn.execute(
                    "DELETE FROM lookup_options WHERE category = 'Set Connection' AND value = 'Belongs to Set'"
                )
                conn.commit()

                db.ensure_default_lookups(conn)
                lookups = db.get_lookups(conn)
                brand_values = [item["value"] for item in lookups["Brands"]]
                self.assertNotIn("Sluban", brand_values)
                for cat, protected_vals in db.PROTECTED_LOOKUPS.items():
                    actual_vals = {item["value"] for item in lookups.get(cat, [])}
                    for pval in protected_vals:
                        self.assertIn(pval, actual_vals)
            finally:
                conn.close()

    def test_excel_template_merge_replace_and_auto_ids(self) -> None:
        # 1. GET /api/templates/import.xlsx returns valid 3-sheet .xlsx
        st, headers, tpl_bytes = self._req_raw("GET", "/api/templates/import.xlsx")
        self.assertEqual(st, 200)
        self.assertIn("spreadsheetml.sheet", headers.get("content-type", ""))
        parsed_sheets = excel_importer.parse_xlsx_bytes(tpl_bytes)
        self.assertEqual(
            set(parsed_sheets.keys()),
            {"Sets", "Parts Inventory", "Missing Parts"},
        )

        # Attach photos to existing P-001 and 10698, plus create a loan and removal
        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"TPL".ljust(32, b"\x00")).decode("ascii")
        st, p_photo = self._req("POST", "/api/photos", {"data": png_b64})
        self.assertEqual(st, 201)
        st, s_photo = self._req("POST", "/api/photos", {"data": png_b64})
        self.assertEqual(st, 201)
        st, _ = self._req("PUT", "/api/parts/P-001", {"photo_id": p_photo["photo_id"]})
        self.assertEqual(st, 200)
        st, _ = self._req("PUT", "/api/sets/10698", {"photo_id": s_photo["photo_id"]})
        self.assertEqual(st, 200)

        st, _ = self._req(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-002", "quantity": 1, "recipient_or_location": "Borrower"},
        )
        self.assertEqual(st, 201)
        st, _ = self._req(
            "POST",
            "/api/parts/P-003/remove",
            {"quantity": 1, "reason": "Lost / Missing"},
        )
        self.assertEqual(st, 200)

        # 2. Merge import (replace=False) with template preserves other records and existing photos
        tpl_b64 = base64.b64encode(tpl_bytes).decode("ascii")
        st, res = self._req("POST", "/api/import/xlsx", {"data": tpl_b64, "replace": False})
        self.assertEqual(st, 200)
        self.assertGreaterEqual(res["imported"]["sets"], 1)
        self.assertGreaterEqual(res["imported"]["parts"], 1)
        self.assertGreaterEqual(res["imported"]["missing_parts"], 1)

        _, sets_after_merge = self._req("GET", "/api/sets")
        set_map = {s["set_code"]: s for s in sets_after_merge["items"]}
        self.assertIn("8502", set_map)  # non-template set preserved
        self.assertEqual(set_map["10698"]["photo_id"], s_photo["photo_id"])
        st_sp, _, _ = self._req_raw("GET", f"/api/photos/{s_photo['photo_id']}")
        self.assertEqual(st_sp, 200)

        _, parts_after_merge = self._req("GET", "/api/parts")
        part_map = {p["part_id"]: p for p in parts_after_merge["items"]}
        self.assertIn("P-002", part_map)  # non-template part preserved
        self.assertEqual(part_map["P-001"]["photo_id"], p_photo["photo_id"])
        st_pp, _, _ = self._req_raw("GET", f"/api/photos/{p_photo['photo_id']}")
        self.assertEqual(st_pp, 200)

        # 3. Blank Part ID and Missing ID rows auto-generate IDs
        auto_id_xlsx = _build_minimal_xlsx(
            {
                "Parça Envanteri": [
                    ["Kayıt ID", "Marka", "Parça Kodu", "Parça Adı / Açıklama", "Mevcut Adet"],
                    ["", "LEGO", "3002", "Otomatik ID Parça", "3"],
                ],
                "Eksik Parçalar": [
                    ["Eksik ID", "İlgili Set Kodu", "Marka", "Parça Adı / Açıklama", "Eksik Adet"],
                    ["", "10698", "LEGO", "Otomatik ID Eksik", "1"],
                ],
            }
        )
        st, _ = self._req(
            "POST",
            "/api/import/xlsx",
            {"data": base64.b64encode(auto_id_xlsx).decode("ascii"), "replace": False},
        )
        self.assertEqual(st, 200)

        _, parts_with_auto = self._req("GET", "/api/parts")
        self.assertTrue(
            any(
                p["part_name"] == "Otomatik ID Parça" and p["part_id"].startswith("P-")
                for p in parts_with_auto["items"]
            )
        )
        _, missing_with_auto = self._req("GET", "/api/missing")
        self.assertTrue(
            any(
                m["part_name"] == "Otomatik ID Eksik" and m["missing_id"].startswith("M-")
                for m in missing_with_auto["items"]
            )
        )

        # 4. Full replace (replace=True) clears loans, inventory_removals, and old records
        st, _ = self._req("POST", "/api/import/xlsx", {"data": tpl_b64, "replace": True})
        self.assertEqual(st, 200)
        _, loans_after = self._req("GET", "/api/loans")
        _, removals_after = self._req("GET", "/api/removals")
        _, sets_after = self._req("GET", "/api/sets")
        self.assertEqual(loans_after["items"], [])
        self.assertEqual(removals_after["items"], [])
        self.assertEqual([s["set_code"] for s in sets_after["items"]], ["10698"])

    def test_provenance_and_invoice_photo_lifecycle(self) -> None:
        def upload_png(tag: bytes) -> str:
            raw = b"\x89PNG\r\n\x1a\n" + tag.ljust(32, b"\x00")
            st, res = self._req("POST", "/api/photos", {"data": base64.b64encode(raw).decode("ascii")})
            self.assertEqual(st, 201)
            return res["photo_id"]

        inv_a = upload_png(b"INVA")
        inv_b = upload_png(b"INVB")
        inv_c = upload_png(b"INVC")
        inv_d = upload_png(b"INVD")

        # Negative purchase_price and nonexistent receipt_photo_id -> 400
        st, _ = self._req(
            "POST", "/api/parts", {"part_name": "Negative Price", "purchase_price": -5}
        )
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/parts/P-001", {"purchase_price": -1})
        self.assertEqual(st, 400)
        st, _ = self._req(
            "POST",
            "/api/sets",
            {"set_code": "NEG-P", "set_name": "Negative Price Set", "purchase_price": -10.5},
        )
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/sets/10698", {"purchase_price": -0.1})
        self.assertEqual(st, 400)

        st, _ = self._req(
            "POST", "/api/parts", {"part_name": "No Receipt", "receipt_photo_id": "no_such_inv"}
        )
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/parts/P-001", {"receipt_photo_id": "no_such_inv"})
        self.assertEqual(st, 400)
        st, _ = self._req(
            "POST",
            "/api/sets",
            {"set_code": "BAD-INV", "set_name": "No Receipt Set", "receipt_photo_id": "no_such_inv"},
        )
        self.assertEqual(st, 400)
        st, _ = self._req("PUT", "/api/sets/10698", {"receipt_photo_id": "no_such_inv"})
        self.assertEqual(st, 400)

        # Create part with full provenance + receipt_photo_id
        st, part = self._req(
            "POST",
            "/api/parts",
            {
                "part_name": "Part With Receipt",
                "quantity": 3,
                "source_type": "Purchase",
                "source_date": "2026-01-15",
                "source_person_place": "BrickLink",
                "purchase_price": 125.5,
                "currency": "USD",
                "receipt_photo_id": inv_a,
                "source_note": "Invoice #101",
            },
        )
        self.assertEqual(st, 201)
        pid = part["part_id"]
        self.assertEqual(part["source_type"], "Purchase")
        self.assertEqual(part["source_date"], "2026-01-15")
        self.assertEqual(part["source_person_place"], "BrickLink")
        self.assertEqual(part["purchase_price"], 125.5)
        self.assertEqual(part["currency"], "USD")
        self.assertEqual(part["receipt_photo_id"], inv_a)
        self.assertEqual(part["receipt_photo_url"], f"/api/photos/{inv_a}")
        self.assertEqual(part["source_note"], "Invoice #101")

        # Verify in list & detail
        _, parts_list = self._req("GET", "/api/parts")
        listed_p = next(p for p in parts_list["items"] if p["part_id"] == pid)
        self.assertEqual(listed_p["receipt_photo_url"], f"/api/photos/{inv_a}")
        st, part_detail = self._req("GET", f"/api/parts/{pid}")
        self.assertEqual(st, 200)
        self.assertEqual(part_detail["part"]["receipt_photo_url"], f"/api/photos/{inv_a}")

        # PUT replacing receipt_photo_id auto-deletes inv_a
        st, _ = self._req("PUT", f"/api/parts/{pid}", {"receipt_photo_id": inv_b})
        self.assertEqual(st, 200)
        st_a, _, _ = self._req_raw("GET", f"/api/photos/{inv_a}")
        st_b, _, _ = self._req_raw("GET", f"/api/photos/{inv_b}")
        self.assertEqual(st_a, 404)
        self.assertEqual(st_b, 200)

        # DELETE part auto-deletes inv_b
        st, _ = self._req("DELETE", f"/api/parts/{pid}")
        self.assertEqual(st, 200)
        st_b, _, _ = self._req_raw("GET", f"/api/photos/{inv_b}")
        self.assertEqual(st_b, 404)

        # Create set with full provenance + receipt_photo_id
        st, cset = self._req(
            "POST",
            "/api/sets",
            {
                "set_code": "PROV-1",
                "set_name": "Set With Receipt",
                "source_type": "Gift",
                "source_date": "2026-02-20",
                "source_person_place": "Birthday",
                "purchase_price": 0,
                "currency": "TRY",
                "receipt_photo_id": inv_c,
                "source_note": "Receipt added",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(cset["receipt_photo_url"], f"/api/photos/{inv_c}")
        _, set_detail = self._req("GET", "/api/sets/PROV-1")
        self.assertEqual(set_detail["set"]["receipt_photo_url"], f"/api/photos/{inv_c}")
        st, _ = self._req("DELETE", "/api/sets/PROV-1")
        self.assertEqual(st, 200)
        st_c, _, _ = self._req_raw("GET", f"/api/photos/{inv_c}")
        self.assertEqual(st_c, 404)

        # DELETE /api/photos/<id> clears receipt_photo_id references on both parts and sets
        st, _ = self._req("PUT", "/api/parts/P-001", {"receipt_photo_id": inv_d})
        self.assertEqual(st, 200)
        st, _ = self._req("PUT", "/api/sets/10698", {"receipt_photo_id": inv_d})
        self.assertEqual(st, 200)
        st, _ = self._req("DELETE", f"/api/photos/{inv_d}")
        self.assertEqual(st, 200)

        _, p_det = self._req("GET", "/api/parts/P-001")
        _, s_det = self._req("GET", "/api/sets/10698")
        self.assertEqual(p_det["part"]["receipt_photo_id"], "")
        self.assertEqual(p_det["part"]["receipt_photo_url"], "")
        self.assertEqual(s_det["set"]["receipt_photo_id"], "")
        self.assertEqual(s_det["set"]["receipt_photo_url"], "")

    def test_inventory_removal_sales_tracking_and_restore(self) -> None:
        # Negative sale_price rejected -> 400
        st, _ = self._req(
            "POST",
            "/api/parts/P-001/remove",
            {"quantity": 1, "reason": "Sold", "sale_price": -10},
        )
        self.assertEqual(st, 400)
        st, _ = self._req(
            "POST",
            "/api/sets/10698/remove",
            {"reason": "Sold", "sale_price": -5},
        )
        self.assertEqual(st, 400)

        # 1. Partial part removal + add_to_missing=True on P-001 (quantity: 6 -> 4)
        st, res1 = self._req(
            "POST",
            "/api/parts/P-001/remove",
            {"quantity": 2, "reason": "Lost / Missing", "add_to_missing": True, "notes": "Lost under carpet"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(res1["part"]["quantity"], 4)
        self.assertEqual(res1["part"]["inventory_status"], "Active")
        self.assertEqual(res1["removal"]["is_full_removal"], 0)
        self.assertIsNotNone(res1["created_missing"])
        self.assertEqual(res1["created_missing"]["missing_quantity"], 2)
        self.assertEqual(res1["created_missing"]["related_set_code"], "10698")

        # 2. Full part removal (Sold + price + currency + buyer) on P-003 (quantity: 15 -> 0, Removed)
        st, res2 = self._req(
            "POST",
            "/api/parts/P-003/remove",
            {
                "quantity": 15,
                "reason": "Sold",
                "sale_price": 250.5,
                "currency": "TRY",
                "related_person_place": "Ali",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(res2["removal"]["is_full_removal"], 1)
        self.assertEqual(res2["part"]["inventory_status"], "Removed")
        rem_p003_id = res2["removal"]["id"]

        # P-003 no longer appears in active parts list
        _, active_parts = self._req("GET", "/api/parts")
        self.assertFalse(any(p["part_id"] == "P-003" for p in active_parts["items"]))

        # 3. Full set removal (Sold in EUR) on 8502
        st, res3 = self._req(
            "POST",
            "/api/sets/8502/remove",
            {
                "reason": "Sold",
                "sale_price": 45.0,
                "currency": "EUR",
                "related_person_place": "Veli",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(res3["set"]["inventory_status"], "Removed")
        _, active_sets = self._req("GET", "/api/sets")
        self.assertFalse(any(s["set_code"] == "8502" for s in active_sets["items"]))

        # Verify GET /api/removals and GET /api/summary sales KPIs
        st, removals_res = self._req("GET", "/api/removals")
        self.assertEqual(st, 200)
        self.assertEqual(len(removals_res["items"]), 3)

        _, summary = self._req("GET", "/api/summary")
        kpis = summary["kpis"]
        self.assertEqual(kpis["removed_records"], 3)
        self.assertEqual(kpis["sold_records"], 2)
        self.assertEqual(kpis["sales_totals"], {"TRY": 250.5, "EUR": 45.0})
        self.assertEqual(kpis["part_entries"], 3)
        self.assertEqual(kpis["total_sets"], 1)

        # 4. Restore P-003 removal -> active again, KPIs updated; double restore -> 400
        st, restored = self._req("POST", f"/api/removals/{rem_p003_id}/restore", {})
        self.assertEqual(st, 200)
        self.assertEqual(restored["removal"]["is_restored"], 1)

        st, _ = self._req("POST", f"/api/removals/{rem_p003_id}/restore", {})
        self.assertEqual(st, 400)

        _, active_parts_after = self._req("GET", "/api/parts")
        p003 = next((p for p in active_parts_after["items"] if p["part_id"] == "P-003"), None)
        self.assertIsNotNone(p003)
        self.assertEqual(p003["quantity"], 15)
        self.assertEqual(p003["inventory_status"], "Active")

        _, summary_after = self._req("GET", "/api/summary")
        self.assertEqual(summary_after["kpis"]["removed_records"], 2)
        self.assertEqual(summary_after["kpis"]["sold_records"], 1)
        self.assertEqual(summary_after["kpis"]["sales_totals"], {"EUR": 45.0})

        # 5. Active loan blocks over-removal and permanent_delete
        st, part_loan = self._req(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-001", "quantity": 2, "recipient_or_location": "Mehmet"},
        )
        self.assertEqual(st, 201)
        # P-001 has quantity=4, loaned=2 -> available=2; removing 3 must fail
        st, _ = self._req("POST", "/api/parts/P-001/remove", {"quantity": 3, "reason": "Lost / Missing"})
        self.assertEqual(st, 400)
        st, _ = self._req("POST", "/api/parts/P-001/remove", {"permanent_delete": True})
        self.assertEqual(st, 400)

        st, set_loan = self._req(
            "POST",
            "/api/loans",
            {"item_type": "set", "item_id": "10698", "recipient_or_location": "Zeynep"},
        )
        self.assertEqual(st, 201)
        st, _ = self._req("POST", "/api/sets/10698/remove", {"reason": "Sold"})
        self.assertEqual(st, 400)
        st, _ = self._req("POST", "/api/sets/10698/remove", {"permanent_delete": True})
        self.assertEqual(st, 400)

        # Clean up loans
        self._req("POST", f"/api/loans/{part_loan['id']}/return", {})
        self._req("POST", f"/api/loans/{set_loan['id']}/return", {})

        # 6. permanent_delete=True deletes part and cleans up both photo_id and receipt_photo_id
        png1 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"K1".ljust(32, b"\x00")).decode("ascii")
        png2 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"K2".ljust(32, b"\x00")).decode("ascii")
        _, f1 = self._req("POST", "/api/photos", {"data": png1})
        _, f2 = self._req("POST", "/api/photos", {"data": png2})
        st, temp_part = self._req(
            "POST",
            "/api/parts",
            {
                "part_name": "To Permanently Delete",
                "quantity": 1,
                "photo_id": f1["photo_id"],
                "receipt_photo_id": f2["photo_id"],
            },
        )
        self.assertEqual(st, 201)
        st, del_res = self._req("POST", f"/api/parts/{temp_part['part_id']}/remove", {"permanent_delete": True})
        self.assertEqual(st, 200)
        self.assertTrue(del_res["permanent_delete"])
        st1, _, _ = self._req_raw("GET", f"/api/photos/{f1['photo_id']}")
        st2, _, _ = self._req_raw("GET", f"/api/photos/{f2['photo_id']}")
        self.assertEqual(st1, 404)
        self.assertEqual(st2, 404)

    def test_loans_lifecycle_overdue_return_and_delete(self) -> None:
        # 1. Partial part loan with past due date -> overdue (is_overdue=True)
        st, loan1 = self._req(
            "POST",
            "/api/loans",
            {
                "item_type": "part",
                "item_id": "P-001",
                "quantity": 2,
                "loan_type": "Loaned to Person",
                "recipient_or_location": "Ayşe",
                "expected_return_date": "2020-01-01",
            },
        )
        self.assertEqual(st, 201)
        self.assertTrue(loan1["is_overdue"])
        self.assertEqual(loan1["status"], "On Loan")

        # Available on-hand stock visibility & PUT guard (P-001 has 6 total, 2 loaned -> 4 on-hand)
        st_part, p_detail = self._req("GET", "/api/parts/P-001")
        self.assertEqual(st_part, 200)
        self.assertEqual(p_detail["part"]["quantity"], 6)
        self.assertEqual(p_detail["part"]["loaned_quantity"], 2)
        self.assertEqual(p_detail["part"]["on_hand_quantity"], 4)

        st_sum, sum_data = self._req("GET", "/api/summary")
        self.assertEqual(st_sum, 200)
        self.assertEqual(sum_data["kpis"]["loaned_parts"], 2)
        self.assertEqual(
            sum_data["kpis"]["on_hand_parts"],
            sum_data["kpis"]["total_parts_in_stock"] - 2,
        )

        st_low, _ = self._req("PUT", "/api/parts/P-001", {"quantity": 1})
        self.assertEqual(st_low, 400)

        # Over-stock loan rejected -> 400 (P-001 has 6 total, 2 loaned -> 4 available)
        st, _ = self._req(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-001", "quantity": 5, "recipient_or_location": "Can"},
        )
        self.assertEqual(st, 400)

        # Loan remaining 4 units of P-001 -> 201
        st, loan2 = self._req(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-001", "quantity": 4, "recipient_or_location": "Can"},
        )
        self.assertEqual(st, 201)
        self.assertFalse(loan2["is_overdue"])

        # 2. Set loan -> 201, duplicate active set loan -> 400
        st, set_loan = self._req(
            "POST",
            "/api/loans",
            {
                "item_type": "set",
                "item_id": "10698",
                "loan_type": "Temporary Location",
                "recipient_or_location": "School Club",
            },
        )
        self.assertEqual(st, 201)
        st, _ = self._req(
            "POST",
            "/api/loans",
            {"item_type": "set", "item_id": "10698", "recipient_or_location": "Someone Else"},
        )
        self.assertEqual(st, 400)

        # 3. Verify loaned_quantity, loan_summary, has_overdue_loan in lists and loans/removals in details
        _, parts_list = self._req("GET", "/api/parts")
        p001 = next(p for p in parts_list["items"] if p["part_id"] == "P-001")
        self.assertEqual(p001["loaned_quantity"], 6)
        self.assertTrue(p001["has_overdue_loan"])
        self.assertTrue(bool(p001["loan_summary"]))

        _, sets_list = self._req("GET", "/api/sets")
        s10698 = next(s for s in sets_list["items"] if s["set_code"] == "10698")
        self.assertEqual(s10698["loaned_quantity"], 1)
        self.assertIn("School Club", s10698["loan_summary"])

        st, p_detail = self._req("GET", "/api/parts/P-001")
        self.assertEqual(st, 200)
        self.assertEqual(len(p_detail["loans"]), 2)
        self.assertIn("removals", p_detail)

        st, s_detail = self._req("GET", "/api/sets/10698")
        self.assertEqual(st, 200)
        self.assertEqual(len(s_detail["loans"]), 1)
        self.assertIn("removals", s_detail)

        # 4. Verify summary KPIs
        _, summary = self._req("GET", "/api/summary")
        kpis = summary["kpis"]
        self.assertEqual(kpis["active_loans"], 3)
        self.assertEqual(kpis["total_loaned_quantity"], 7)
        self.assertEqual(kpis["overdue_loans"], 1)

        # 5. Return overdue loan -> 200, double return -> 400
        st, returned = self._req("POST", f"/api/loans/{loan1['id']}/return", {})
        self.assertEqual(st, 200)
        self.assertEqual(returned["status"], "Returned")
        self.assertFalse(returned["is_overdue"])

        st, _ = self._req("POST", f"/api/loans/{loan1['id']}/return", {})
        self.assertEqual(st, 400)

        _, summary_after_ret = self._req("GET", "/api/summary")
        self.assertEqual(summary_after_ret["kpis"]["active_loans"], 2)
        self.assertEqual(summary_after_ret["kpis"]["total_loaned_quantity"], 5)
        self.assertEqual(summary_after_ret["kpis"]["overdue_loans"], 0)

        # 6. DELETE /api/loans/<id> removes loan and updates KPIs
        st, _ = self._req("DELETE", f"/api/loans/{set_loan['id']}")
        self.assertEqual(st, 200)
        _, summary_after_del = self._req("GET", "/api/summary")
        self.assertEqual(summary_after_del["kpis"]["active_loans"], 1)
        self.assertEqual(summary_after_del["kpis"]["total_loaned_quantity"], 4)

        _, s_after = self._req("GET", "/api/sets/10698")
        self.assertEqual(s_after["set"]["loaned_quantity"], 0)

    def test_migration_adds_phase25_tables_columns_and_new_lookup_categories(self) -> None:
        with tempfile.TemporaryDirectory() as mig_dir:
            legacy_db = Path(mig_dir) / "legacy_p25.db"
            conn = sqlite3.connect(legacy_db)
            conn.row_factory = sqlite3.Row
            try:
                # Old schema without loans, inventory_removals, new provenance/status columns, or new lookup categories
                conn.executescript(
                    """
                    CREATE TABLE lookup_options (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL,
                        value TEXT NOT NULL,
                        sort_order INTEGER NOT NULL DEFAULT 0,
                        UNIQUE(category, value)
                    );
                    CREATE TABLE sets (
                        set_kodu TEXT PRIMARY KEY,
                        marka TEXT NOT NULL,
                        set_adi TEXT NOT NULL,
                        tema_seri TEXT DEFAULT '',
                        yil INTEGER,
                        katalog_parca_sayisi INTEGER,
                        tamlik_durumu TEXT NOT NULL DEFAULT 'Eksik Parçalı',
                        kutu_kitapcik TEXT NOT NULL DEFAULT 'Yok',
                        saklama_yeri TEXT DEFAULT '',
                        notlar TEXT DEFAULT '',
                        foto_id TEXT DEFAULT ''
                    );
                    CREATE TABLE parts (
                        kayit_id TEXT PRIMARY KEY,
                        marka TEXT NOT NULL,
                        parca_kodu TEXT NOT NULL,
                        parca_adi TEXT NOT NULL,
                        renk TEXT DEFAULT '',
                        kategori TEXT NOT NULL,
                        set_baglantisi TEXT NOT NULL,
                        bagli_set_kodu TEXT DEFAULT '-',
                        mevcut_adet INTEGER NOT NULL DEFAULT 0,
                        hedef_adet INTEGER,
                        saklama_yeri TEXT DEFAULT '',
                        kondisyon TEXT NOT NULL DEFAULT 'İyi',
                        notlar TEXT DEFAULT '',
                        foto_id TEXT DEFAULT ''
                    );
                    CREATE TABLE missing_parts (
                        eksik_id TEXT PRIMARY KEY,
                        ilgili_set_kodu TEXT DEFAULT 'BİLİNMİYOR',
                        marka TEXT NOT NULL,
                        parca_kodu TEXT DEFAULT '',
                        parca_adi TEXT NOT NULL,
                        renk TEXT DEFAULT '',
                        eksik_adet INTEGER NOT NULL DEFAULT 1,
                        temin_durumu TEXT NOT NULL DEFAULT 'Eksik / Aranıyor',
                        oncelik TEXT NOT NULL DEFAULT 'Orta',
                        tespit_tarihi TEXT DEFAULT '',
                        notlar TEXT DEFAULT ''
                    );
                    INSERT INTO lookup_options (category, value, sort_order) VALUES ('Markalar', 'LEGO', 1);
                    INSERT INTO sets (set_kodu, marka, set_adi) VALUES ('LEG-1', 'LEGO', 'Miras Set');
                    INSERT INTO parts (kayit_id, marka, parca_kodu, parca_adi, kategori, set_baglantisi, bagli_set_kodu, mevcut_adet)
                    VALUES ('P-LEG', 'LEGO', '3001', 'Miras Parça', 'Brick', 'Sete Ait', 'LEG-1', 7);
                    """
                )
                conn.commit()

                db.init_db(conn)
                db.ensure_default_lookups(conn)

                tables = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                self.assertIn("loans", tables)
                self.assertIn("inventory_removals", tables)

                expected_new_cols = {
                    "inventory_status",
                    "source_type",
                    "source_date",
                    "source_person_place",
                    "purchase_price",
                    "currency",
                    "receipt_photo_id",
                    "source_note",
                }
                part_cols = {r[1] for r in conn.execute("PRAGMA table_info(parts)").fetchall()}
                set_cols = {r[1] for r in conn.execute("PRAGMA table_info(sets)").fetchall()}
                self.assertTrue(expected_new_cols.issubset(part_cols))
                self.assertTrue(expected_new_cols.issubset(set_cols))

                # Existing records preserved with inventory_status == 'Active'
                p_leg = db.get_part(conn, "P-LEG")
                s_leg = db.get_set(conn, "LEG-1")
                self.assertIsNotNone(p_leg)
                self.assertIsNotNone(s_leg)
                self.assertEqual(p_leg["inventory_status"], "Active")
                self.assertEqual(s_leg["inventory_status"], "Active")

                # New lookup categories auto-populated while deleted optional value in existing category stays deleted
                lookups = db.get_lookups(conn)
                for new_cat in ("Source Type", "Removal Reason", "Loan Type"):
                    self.assertIn(new_cat, lookups)
                    self.assertGreater(len(lookups[new_cat]), 0)
                brand_values = [item["value"] for item in lookups["Brands"]]
                self.assertIn("LEGO", brand_values)
                self.assertNotIn("Sluban", brand_values)
            finally:
                conn.close()

    def test_color_family_crud_inference_and_validation(self) -> None:
        def post_with_lang(method: str, path: str, body: dict, lang: str) -> tuple[int, dict]:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            try:
                conn.request(
                    method,
                    path,
                    body=json.dumps(body).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Accept-Language": lang,
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                return resp.status, json.loads(resp.read().decode("utf-8"))
            finally:
                conn.close()

        # 1. Valid color_family on POST/PUT parts & missing returns color_family + localized color_family_name
        st, part_tr = post_with_lang(
            "POST",
            "/api/parts",
            {"part_name": "Colorful Part", "color_family": "blue", "color": "Dark Blue", "quantity": 2},
            "tr",
        )
        self.assertEqual(st, 201)
        self.assertEqual(part_tr["color_family"], "blue")
        self.assertEqual(part_tr["color_family_name"], "Mavi")

        st, part_en = post_with_lang(
            "PUT",
            f"/api/parts/{part_tr['part_id']}",
            {"color_family": "transparent", "color": "Trans-Red"},
            "en",
        )
        self.assertEqual(st, 200)
        self.assertEqual(part_en["color_family"], "transparent")
        self.assertEqual(part_en["color_family_name"], "Transparent")

        # 2. Empty color_family + populated color auto-infers color family
        st, inferred_part = self._req(
            "POST",
            "/api/parts",
            {"part_name": "Inferred Part", "color_family": "", "color": "Şeffaf Kırmızı", "quantity": 1},
        )
        self.assertEqual(st, 201)
        self.assertEqual(inferred_part["color_family"], "transparent")

        st, inferred_missing = self._req(
            "POST",
            "/api/missing",
            {"part_name": "Inferred Missing", "color_family": "", "color": "Açık Gri", "missing_quantity": 1},
        )
        self.assertEqual(st, 201)
        self.assertEqual(inferred_missing["color_family"], "gray")

        # 3. Invalid color_family -> 400 with distinct TR and EN messages on POST & PUT
        for method, path, payload in (
            ("POST", "/api/parts", {"part_name": "Invalid", "color_family": "invalid_rainbow"}),
            ("PUT", f"/api/parts/{part_tr['part_id']}", {"color_family": "invalid_rainbow"}),
            ("POST", "/api/missing", {"part_name": "Invalid", "color_family": "invalid_rainbow"}),
            ("PUT", f"/api/missing/{inferred_missing['missing_id']}", {"color_family": "invalid_rainbow"}),
        ):
            st_tr, err_tr = post_with_lang(method, path, payload, "tr")
            st_en, err_en = post_with_lang(method, path, payload, "en")
            self.assertEqual((st_tr, st_en), (400, 400))
            self.assertNotEqual(err_tr["error"], err_en["error"])
            self.assertFalse(any(ch in err_en["error"] for ch in "çğışöüÇĞİÖŞÜ"))

    def test_color_family_migration_infers_legacy_colors(self) -> None:
        with tempfile.TemporaryDirectory() as mig_dir:
            legacy_db = Path(mig_dir) / "legacy_colors.db"
            conn = sqlite3.connect(legacy_db)
            conn.row_factory = sqlite3.Row
            try:
                conn.executescript(
                    """
                    CREATE TABLE parts (
                        kayit_id TEXT PRIMARY KEY,
                        marka TEXT NOT NULL,
                        parca_kodu TEXT NOT NULL,
                        parca_adi TEXT NOT NULL,
                        renk TEXT DEFAULT '',
                        kategori TEXT NOT NULL,
                        set_baglantisi TEXT NOT NULL,
                        bagli_set_kodu TEXT DEFAULT '-',
                        mevcut_adet INTEGER NOT NULL DEFAULT 0,
                        hedef_adet INTEGER,
                        saklama_yeri TEXT DEFAULT '',
                        kondisyon TEXT NOT NULL DEFAULT 'İyi',
                        notlar TEXT DEFAULT ''
                    );
                    CREATE TABLE missing_parts (
                        eksik_id TEXT PRIMARY KEY,
                        ilgili_set_kodu TEXT DEFAULT 'BİLİNMİYOR',
                        marka TEXT NOT NULL,
                        parca_kodu TEXT DEFAULT '',
                        parca_adi TEXT NOT NULL,
                        renk TEXT DEFAULT '',
                        eksik_adet INTEGER NOT NULL DEFAULT 1,
                        temin_durumu TEXT NOT NULL DEFAULT 'Eksik / Aranıyor',
                        oncelik TEXT NOT NULL DEFAULT 'Orta',
                        tespit_tarihi TEXT DEFAULT '',
                        notlar TEXT DEFAULT ''
                    );
                    INSERT INTO parts (kayit_id, marka, parca_kodu, parca_adi, renk, kategori, set_baglantisi, mevcut_adet) VALUES
                        ('P-1', 'LEGO', '3001', 'A', 'Sarı', 'Brick', 'Serbest / Tekil Parça', 1),
                        ('P-2', 'LEGO', '3002', 'B', 'Açık Gri', 'Brick', 'Serbest / Tekil Parça', 1),
                        ('P-3', 'LEGO', '3003', 'C', 'Şeffaf Kırmızı', 'Brick', 'Serbest / Tekil Parça', 1),
                        ('P-4', 'LEGO', '3004', 'D', 'Beyaz', 'Brick', 'Serbest / Tekil Parça', 1);
                    INSERT INTO missing_parts (eksik_id, marka, parca_adi, renk, eksik_adet) VALUES
                        ('E-1', 'LEGO', 'A', 'Sarı', 1),
                        ('E-2', 'LEGO', 'B', 'Açık Gri', 1),
                        ('E-3', 'LEGO', 'C', 'Şeffaf Kırmızı', 1),
                        ('E-4', 'LEGO', 'D', 'Beyaz', 1);
                    """
                )
                conn.commit()

                db.init_db(conn)

                expected = {
                    "1": "yellow",
                    "2": "gray",
                    "3": "transparent",
                    "4": "white",
                }
                for num, fam in expected.items():
                    p = db.get_part(conn, f"P-{num}")
                    m = db.get_missing_part(conn, f"E-{num}")
                    self.assertEqual(p["color_family"], fam)
                    self.assertEqual(m["color_family"], fam)
            finally:
                conn.close()

    def test_bilingual_lookups_and_custom_color_shades(self) -> None:
        # 1. Create custom bilingual lookup -> 201, then update with PUT -> 200
        st, created = self._req(
            "POST",
            "/api/lookups",
            {
                "category": "Brands",
                "value": "Funwhole",
                "label_tr": "Funwhole",
                "label_en": "Funwhole Bricks",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(created["label_tr"], "Funwhole")
        self.assertEqual(created["label_en"], "Funwhole Bricks")

        st, updated = self._req(
            "PUT",
            f"/api/lookups/{created['id']}",
            {
                "labels": {
                    "tr": "Funwhole Blok",
                    "en": "Funwhole Master",
                    "de": "Funwhole Klemmbausteine",
                    "fr": "Funwhole Briques",
                }
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(updated["label_tr"], "Funwhole Blok")
        self.assertEqual(updated["label_en"], "Funwhole Master")
        self.assertEqual(updated["labels"]["de"], "Funwhole Klemmbausteine")
        self.assertEqual(updated["labels"]["fr"], "Funwhole Briques")

        _, lookups_all = self._req("GET", "/api/lookups")
        persisted_funwhole = next(i for i in lookups_all["Brands"] if i["id"] == created["id"])
        self.assertEqual(persisted_funwhole["labels"]["de"], "Funwhole Klemmbausteine")
        self.assertEqual(persisted_funwhole["labels"]["fr"], "Funwhole Briques")
        manual_only = next(
            i for i in lookups_all["Box / Manual"] if i["value"] == "Manual Only"
        )
        self.assertEqual(
            manual_only["builtin_labels"],
            {"en": "Manual Only", "tr": "Sadece Kitapçık"},
        )

        # 2. Color Shades requires valid parent_key
        st, shade = self._req(
            "POST",
            "/api/lookups",
            {
                "category": "Color Shades",
                "value": "Midnight Blue",
                "label_tr": "Gece Mavisi",
                "label_en": "Midnight Blue",
                "parent_key": "blue",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(shade["parent_key"], "blue")

        st, _ = self._req(
            "POST",
            "/api/lookups",
            {"category": "Color Shades", "value": "Empty Family", "parent_key": ""},
        )
        self.assertEqual(st, 400)

        st, _ = self._req(
            "POST",
            "/api/lookups",
            {"category": "Color Shades", "value": "Invalid Family", "parent_key": "nope_family"},
        )
        self.assertEqual(st, 400)

        # 3. Protected lookup PUT -> 400; unknown ID PUT -> 404
        _, lookups = self._req("GET", "/api/lookups")
        protected = next(i for i in lookups["Set Connection"] if i["protected"])
        st, _ = self._req("PUT", f"/api/lookups/{protected['id']}", {"label_en": "Hacked"})
        self.assertEqual(st, 400)

        st, _ = self._req("PUT", "/api/lookups/999999", {"label_en": "Ghost"})
        self.assertEqual(st, 404)

    def test_bidirectional_trade_atomic_creation_and_linking(self) -> None:
        st, res = self._req(
            "POST",
            "/api/parts/P-001/remove",
            {
                "quantity": 2,
                "reason": "Traded",
                "related_person_place": "Ahmet",
                "trade_received_description": "3x Technic Pin",
                "incoming_record": {
                    "item_type": "part",
                    "part_name": "Traded Technic Pin",
                    "brand": "LEGO",
                    "quantity": 3,
                    "color_family": "black",
                    "color": "Black",
                },
            },
        )
        self.assertEqual(st, 200)
        removal = res["removal"]
        incoming = res["created_trade_item"]
        self.assertIsNotNone(incoming)
        self.assertEqual(incoming["source_type"], "Trade")
        self.assertEqual(incoming["trade_removal_id"], removal["id"])
        self.assertEqual(removal["linked_item_type"], "part")
        self.assertEqual(removal["linked_item_id"], incoming["part_id"])

        # Verify persisted bidirectional links via GET
        st, detail = self._req("GET", f"/api/parts/{incoming['part_id']}")
        self.assertEqual(st, 200)
        self.assertEqual(detail["part"]["trade_removal_id"], removal["id"])
        self.assertEqual(detail["part"]["source_type"], "Trade")

        _, removals = self._req("GET", "/api/removals")
        rem_row = next(r for r in removals["items"] if r["id"] == removal["id"])
        self.assertEqual(rem_row["linked_item_id"], incoming["part_id"])

    def test_modular_settings_and_external_integrations(self) -> None:
        def raw_req(path: str, lang: str = "tr") -> tuple[int, dict[str, str], bytes]:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            try:
                conn.request("GET", path, headers={"Accept-Language": lang, "Connection": "close"})
                resp = conn.getresponse()
                return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
            finally:
                conn.close()

        # 1. GET /api/settings never returns raw API keys
        st, settings = self._req("GET", "/api/settings")
        self.assertEqual(st, 200)
        self.assertNotIn("rebrickable_api_key", settings)
        self.assertNotIn("brickset_api_key", settings)
        self.assertFalse(settings["has_rebrickable_key"])
        self.assertFalse(settings["has_brickset_key"])

        # 2. PUT /api/settings toggles features and stores keys securely
        st, updated = self._req(
            "PUT",
            "/api/settings",
            {
                "bricklink_xml_export_enabled": False,
                "rebrickable_enabled": False,
                "brickset_enabled": False,
                "rss_news_enabled": False,
                "rebrickable_api_key": "reb_secret_123",
                "brickset_api_key": "bset_secret_456",
            },
        )
        self.assertEqual(st, 200)
        self.assertNotIn("rebrickable_api_key", updated)
        self.assertNotIn("brickset_api_key", updated)
        self.assertTrue(updated["has_rebrickable_key"])
        self.assertTrue(updated["has_brickset_key"])

        # "__KEEP__" preserves key, "" clears key
        st, kept = self._req(
            "PUT",
            "/api/settings",
            {"rebrickable_api_key": "__KEEP__", "brickset_api_key": ""},
        )
        self.assertEqual(st, 200)
        self.assertTrue(kept["has_rebrickable_key"])
        self.assertFalse(kept["has_brickset_key"])

        # 3. BrickLink XML: disabled -> 403 (TR & EN), enabled -> 200 valid <INVENTORY><ITEM>
        st_tr, _, raw_tr = raw_req("/api/export/missing_bricklink.xml", "tr")
        st_en, _, raw_en = raw_req("/api/export/missing_bricklink.xml", "en")
        self.assertEqual((st_tr, st_en), (403, 403))
        err_tr, err_en = json.loads(raw_tr)["error"], json.loads(raw_en)["error"]
        self.assertNotEqual(err_tr, err_en)
        self.assertFalse(any(ch in err_en for ch in "çğışöüÇĞİÖŞÜ"))

        self._req("PUT", "/api/settings", {"bricklink_xml_export_enabled": True})
        st_xml, _, xml_bytes = raw_req("/api/export/missing_bricklink.xml", "en")
        self.assertEqual(st_xml, 200)
        root = ET.fromstring(xml_bytes)
        self.assertEqual(root.tag, "INVENTORY")
        items = root.findall("ITEM")
        self.assertGreaterEqual(len(items), 1)
        self.assertEqual(items[0].findtext("ITEMTYPE"), "P")

        # 4. External lookup: disabled -> 403, missing key -> 400, mocked Rebrickable & Brickset -> 200
        st, _ = self._req("GET", "/api/integrations/lookup?provider=rebrickable&type=set&code=10698")
        self.assertEqual(st, 403)

        self._req("PUT", "/api/settings", {"brickset_enabled": True})  # key was cleared above
        st, _ = self._req("GET", "/api/integrations/lookup?provider=brickset&type=set&code=10698")
        self.assertEqual(st, 400)

        self._req(
            "PUT",
            "/api/settings",
            {"rebrickable_enabled": True, "brickset_api_key": "bset_mock_key"},
        )
        reb_payload = json.dumps(
            {
                "set_num": "10698-1",
                "name": "Large Creative Brick Box",
                "year": 2015,
                "num_parts": 790,
                "theme_id": 621,
                "set_img_url": "https://example.com/10698.jpg",
                "set_url": "https://rebrickable.com/sets/10698-1/",
            }
        ).encode("utf-8")
        bset_payload = json.dumps(
            {
                "sets": [
                    {
                        "number": "10698",
                        "name": "Large Creative Brick Box",
                        "year": 2015,
                        "pieces": 790,
                        "theme": "Classic",
                        "image": {"imageURL": "https://example.com/bset.jpg"},
                        "bricksetURL": "https://brickset.com/sets/10698-1",
                    }
                ]
            }
        ).encode("utf-8")

        def fake_http_get(url: str, headers=None, timeout=8.0) -> bytes:
            if "rebrickable.com" in url:
                return reb_payload
            if "brickset.com" in url:
                return bset_payload
            if "newelementary" in url:
                return (
                    b'<?xml version="1.0"?><rss><channel><item>'
                    b"<title>RSS Brick News</title><link>https://example.com/rss1</link>"
                    b"<pubDate>Fri, 27 Nov 2026 10:00:00 GMT</pubDate><description>Desc</description>"
                    b"</item></channel></rss>"
                )
            return (
                b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                b'<title>Atom Brick News</title><link rel="alternate" href="https://example.com/atom1"/>'
                b"<updated>2026-11-27T10:00:00Z</updated><summary>Atom desc</summary>"
                b"</entry></feed>"
            )

        with mock.patch.object(integrations, "_http_get", side_effect=fake_http_get):
            st_r, res_r = self._req(
                "GET", "/api/integrations/lookup?provider=rebrickable&type=set&code=10698"
            )
            self.assertEqual(st_r, 200)
            self.assertEqual(res_r["provider"], "rebrickable")
            self.assertEqual(res_r["num_parts"], 790)

            st_b, res_b = self._req(
                "GET", "/api/integrations/lookup?provider=brickset&type=set&code=10698"
            )
            self.assertEqual(st_b, 200)
            self.assertEqual(res_b["provider"], "brickset")
            self.assertEqual(res_b["theme"], "Classic")

            # 5. RSS: disabled -> {enabled: False, items: []}, enabled -> parses both RSS & Atom
            st_rss_off, res_rss_off = self._req("GET", "/api/integrations/rss")
            self.assertEqual(st_rss_off, 200)
            self.assertEqual(res_rss_off, {"enabled": False, "items": []})

            self._req(
                "PUT",
                "/api/settings",
                {
                    "rss_news_enabled": True,
                    "rss_sources": ["newelementary", "brothersbrick"],
                },
            )
            st_rss_on, res_rss_on = self._req("GET", "/api/integrations/rss?refresh=1")
            self.assertEqual(st_rss_on, 200)
            self.assertTrue(res_rss_on["enabled"])
            titles = {item["title"] for item in res_rss_on["items"]}
            self.assertIn("RSS Brick News", titles)
            self.assertIn("Atom Brick News", titles)

    def test_migration_phase28_schema_upgrades(self) -> None:
        with tempfile.TemporaryDirectory() as mig_dir:
            legacy_db = Path(mig_dir) / "legacy_p28.db"
            conn = sqlite3.connect(legacy_db)
            conn.row_factory = sqlite3.Row
            try:
                conn.executescript(
                    """
                    CREATE TABLE lookup_options (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL,
                        value TEXT NOT NULL,
                        sort_order INTEGER NOT NULL DEFAULT 0,
                        UNIQUE(category, value)
                    );
                    CREATE TABLE sets (
                        set_kodu TEXT PRIMARY KEY,
                        marka TEXT NOT NULL,
                        set_adi TEXT NOT NULL
                    );
                    CREATE TABLE parts (
                        kayit_id TEXT PRIMARY KEY,
                        marka TEXT NOT NULL,
                        parca_kodu TEXT NOT NULL,
                        parca_adi TEXT NOT NULL,
                        renk TEXT DEFAULT '',
                        kategori TEXT NOT NULL,
                        set_baglantisi TEXT NOT NULL,
                        bagli_set_kodu TEXT DEFAULT '-',
                        mevcut_adet INTEGER NOT NULL DEFAULT 0,
                        hedef_adet INTEGER
                    );
                    CREATE TABLE inventory_removals (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        item_type TEXT NOT NULL,
                        item_id TEXT NOT NULL,
                        item_name TEXT NOT NULL,
                        marka TEXT DEFAULT '',
                        renk TEXT DEFAULT '',
                        adet INTEGER NOT NULL DEFAULT 1,
                        neden TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    INSERT INTO lookup_options (category, value, sort_order) VALUES ('Markalar', 'LEGO', 1);
                    INSERT INTO sets (set_kodu, marka, set_adi) VALUES ('S-OLD', 'LEGO', 'Old Set');
                    INSERT INTO parts (kayit_id, marka, parca_kodu, parca_adi, kategori, set_baglantisi, mevcut_adet)
                    VALUES ('P-OLD', 'LEGO', '3001', 'Old Part', 'Brick', 'Serbest / Tekil Parça', 2);
                    """
                )
                conn.commit()

                db.init_db(conn)

                tables = {
                    r[0]
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                self.assertIn("app_settings", tables)

                lookup_cols = {r[1] for r in conn.execute("PRAGMA table_info(lookup_options)").fetchall()}
                rem_cols = {r[1] for r in conn.execute("PRAGMA table_info(inventory_removals)").fetchall()}
                part_cols = {r[1] for r in conn.execute("PRAGMA table_info(parts)").fetchall()}
                set_cols = {r[1] for r in conn.execute("PRAGMA table_info(sets)").fetchall()}

                self.assertTrue({"parent_key", "label_tr", "label_en"}.issubset(lookup_cols))
                self.assertTrue({"trade_received_description", "linked_item_type", "linked_item_id"}.issubset(rem_cols))
                self.assertTrue({"trade_removal_id", "trade_given_description"}.issubset(part_cols))
                self.assertTrue({"trade_removal_id", "trade_given_description"}.issubset(set_cols))

                # Existing records preserved
                self.assertEqual(db.get_set(conn, "S-OLD")["set_name"], "Old Set")
                self.assertEqual(db.get_part(conn, "P-OLD")["part_name"], "Old Part")
            finally:
                conn.close()

    def test_phase285_bug_regressions(self) -> None:
        # 1. Whitespace-only strings on PUT clear optional numeric fields to None
        st, p_upd = self._req(
            "PUT",
            "/api/parts/P-001",
            {"target_quantity": "   ", "purchase_price": "   "},
        )
        self.assertEqual(st, 200)
        self.assertIsNone(p_upd["target_quantity"])
        self.assertIsNone(p_upd["purchase_price"])

        st, s_upd = self._req(
            "PUT",
            "/api/sets/10698",
            {"year": "   ", "catalog_part_count": "   ", "purchase_price": "   "},
        )
        self.assertEqual(st, 200)
        self.assertIsNone(s_upd["year"])
        self.assertIsNone(s_upd["catalog_part_count"])
        self.assertIsNone(s_upd["purchase_price"])

        # 2. Booleans rejected (400) for numeric fields on POST & PUT
        for method, path, payload in (
            ("POST", "/api/parts", {"part_name": "BoolQty", "quantity": True}),
            ("PUT", "/api/parts/P-001", {"target_quantity": False}),
            ("PUT", "/api/parts/P-001", {"purchase_price": True}),
            ("POST", "/api/sets", {"set_code": "BOOL-1", "set_name": "BoolSet", "year": True}),
            ("PUT", "/api/sets/10698", {"catalog_part_count": False}),
            ("POST", "/api/missing", {"part_name": "BoolMiss", "missing_quantity": True}),
        ):
            st, _ = self._req(method, path, payload)
            self.assertEqual(st, 400, msg=f"Expected 400 for bool numeric payload on {method} {path}: {payload}")

        # 3. Direct DELETE /api/parts/<id> and /api/sets/<code> rejected (400) while active loan exists
        st, p_loan = self._req(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": "P-001", "quantity": 1, "recipient_or_location": "Ali"},
        )
        self.assertEqual(st, 201)
        st, _ = self._req("DELETE", "/api/parts/P-001")
        self.assertEqual(st, 400)

        st, s_loan = self._req(
            "POST",
            "/api/loans",
            {"item_type": "set", "item_id": "10698", "recipient_or_location": "Veli"},
        )
        self.assertEqual(st, 201)
        st, _ = self._req("DELETE", "/api/sets/10698")
        self.assertEqual(st, 400)

        # Clean up loans
        self._req("POST", f"/api/loans/{p_loan['id']}/return", {})
        self._req("POST", f"/api/loans/{s_loan['id']}/return", {})

        # 4. Atomic rollback on remove + reason='Traded' + invalid incoming_record
        _, before_part = self._req("GET", "/api/parts/P-001")
        _, before_rems = self._req("GET", "/api/removals")
        st, _ = self._req(
            "POST",
            "/api/parts/P-001/remove",
            {
                "quantity": 2,
                "reason": "Traded",
                "incoming_record": {"item_type": "part", "part_name": ""},
            },
        )
        self.assertEqual(st, 400)
        _, after_part = self._req("GET", "/api/parts/P-001")
        _, after_rems = self._req("GET", "/api/removals")
        self.assertEqual(after_part["part"]["quantity"], before_part["part"]["quantity"])
        self.assertEqual(len(after_rems["items"]), len(before_rems["items"]))

        # 5. Removing an already-removed set a second time (permanent_delete=False) rejected -> 400
        st, _ = self._req("POST", "/api/sets/8502/remove", {"reason": "Sold"})
        self.assertEqual(st, 200)
        st, _ = self._req("POST", "/api/sets/8502/remove", {"reason": "Sold"})
        self.assertEqual(st, 400)

        # 6. Non-"Color Shades" lookup categories clear parent_key to "" on POST & PUT
        st, created_lo = self._req(
            "POST",
            "/api/lookups",
            {"category": "Brands", "value": "Lumibricks", "parent_key": "blue"},
        )
        self.assertEqual(st, 201)
        self.assertEqual(created_lo["parent_key"], "")

        st, updated_lo = self._req(
            "PUT",
            f"/api/lookups/{created_lo['id']}",
            {"label_en": "Lumibricks", "parent_key": "red"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(updated_lo["parent_key"], "")

    def test_dynamic_branding_api_manifest_logo_and_reset(self) -> None:
        # 1. GET /api/branding returns neutral defaults
        st, default_b = self._req("GET", "/api/branding")
        self.assertEqual(st, 200)
        self.assertEqual(default_b["brand_name"], "Brick Inventory")
        self.assertEqual(default_b["theme_color"], "#d92323")
        self.assertEqual(default_b["logo_photo_id"], "")
        self.assertEqual(default_b["logo_url"], "")
        self.assertEqual(default_b["file_slug"], "brick_inventory")

        # 2. Validation rejections -> 400 (TR and EN check)
        for bad_payload in (
            {"brand_name": "   "},
            {"theme_color": "red"},
            {"theme_color": "#12345"},
            {"contact_email": "not-an-email"},
            {"social_url": "javascript:alert(1)"},
            {"logo_photo_id": "nonexistent123"},
        ):
            st_bad, err_body = self._req("PUT", "/api/branding", bad_payload)
            self.assertEqual(st_bad, 400, msg=f"Expected 400 for {bad_payload}")
            self.assertTrue(err_body.get("error"))

        # 3. Upload two logo photos and update branding
        png_a = b"\x89PNG\r\n\x1a\n" + b"LOGO-A".ljust(32, b"\x00")
        png_b = b"\x89PNG\r\n\x1a\n" + b"LOGO-B".ljust(32, b"\x00")
        st_pa, res_pa = self._req(
            "POST",
            "/api/photos",
            {"data": base64.b64encode(png_a).decode("ascii"), "width": 192, "height": 192},
        )
        st_pb, res_pb = self._req(
            "POST",
            "/api/photos",
            {"data": base64.b64encode(png_b).decode("ascii"), "width": 256, "height": 256},
        )
        self.assertEqual((st_pa, st_pb), (201, 201))
        logo_a = res_pa["photo_id"]
        logo_b = res_pb["photo_id"]

        st, updated = self._req(
            "PUT",
            "/api/branding",
            {
                "brand_name": "Blok Atölyesi",
                "tagline_tr": "Özel envanter",
                "tagline_en": "Custom inventory",
                "theme_color": "#2563EB",
                "logo_photo_id": logo_a,
                "operator_name": "Atölye A.Ş.",
                "contact_email": "hello@example.org",
                "social_url": "https://example.org/bricks",
                "disclaimer_tr": "Özel feragatname TR",
                "disclaimer_en": "Custom disclaimer EN",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(updated["brand_name"], "Blok Atölyesi")
        self.assertEqual(updated["theme_color"], "#2563eb")
        self.assertEqual(updated["logo_photo_id"], logo_a)
        self.assertEqual(updated["logo_url"], f"/api/photos/{logo_a}")
        self.assertEqual(updated["file_slug"], "blok_atolyesi")

        # 4. Dynamic /manifest.webmanifest reflects DB branding, lang, custom icon, no-cache
        st_m_en, hdr_m_en, raw_m_en = self._req_raw("GET", "/manifest.webmanifest?lang=en")
        self.assertEqual(st_m_en, 200)
        self.assertIn("application/manifest+json", hdr_m_en.get("content-type", ""))
        self.assertIn("no-cache", hdr_m_en.get("cache-control", "").lower())
        manifest_en = json.loads(raw_m_en.decode("utf-8"))
        self.assertEqual(manifest_en["short_name"], "Blok Atölyesi")
        self.assertIn("Blok Atölyesi", manifest_en["name"])
        self.assertEqual(manifest_en["lang"], "en")
        self.assertEqual(manifest_en["theme_color"], "#2563eb")
        self.assertEqual(manifest_en["icons"][0]["src"], f"/api/photos/{logo_a}")
        self.assertEqual(manifest_en["icons"][0]["sizes"], "192x192")

        # 5. Export filenames use dynamic brand file_slug
        st_tpl, hdr_tpl, _ = self._req_raw("GET", "/api/templates/import.xlsx?lang=en")
        self.assertEqual(st_tpl, 200)
        self.assertIn("blok_atolyesi_template.xlsx", hdr_tpl.get("content-disposition", ""))

        st_csv, hdr_csv, _ = self._req_raw("GET", "/api/export/parts.csv?lang=tr")
        self.assertEqual(st_csv, 200)
        self.assertIn("blok_atolyesi_parca_envanteri.csv", hdr_csv.get("content-disposition", ""))

        # 6. Replacing logo auto-deletes unused logo_a; DELETE /api/photos/<id> clears branding reference
        st, _ = self._req("PUT", "/api/branding", {"logo_photo_id": logo_b})
        self.assertEqual(st, 200)
        st_ga, _, _ = self._req_raw("GET", f"/api/photos/{logo_a}")
        self.assertEqual(st_ga, 404)

        st_del_b, _ = self._req("DELETE", f"/api/photos/{logo_b}")
        self.assertEqual(st_del_b, 200)
        _, after_del = self._req("GET", "/api/branding")
        self.assertEqual(after_del["logo_photo_id"], "")
        self.assertEqual(after_del["logo_url"], "")

        # 6b. N-language taglines & disclaimers persistence (TR, EN, DE)
        st_nl, upd_nl = self._req(
            "PUT",
            "/api/branding",
            {
                "taglines": {
                    "tr": "Çoklu dil sloganı",
                    "en": "Multilingual tagline",
                    "de": "Mehrsprachiger Slogan",
                },
                "disclaimers": {
                    "tr": "Feragatname TR",
                    "en": "Disclaimer EN",
                    "de": "Haftungsausschluss DE",
                },
            },
        )
        self.assertEqual(st_nl, 200)
        self.assertEqual(upd_nl["taglines"]["de"], "Mehrsprachiger Slogan")
        self.assertEqual(upd_nl["disclaimers"]["de"], "Haftungsausschluss DE")
        self.assertEqual(upd_nl["tagline_tr"], "Çoklu dil sloganı")
        self.assertEqual(upd_nl["disclaimer_en"], "Disclaimer EN")

        # 7. POST /api/branding/reset restores defaults and cleans up unused logo photo
        png_c = b"\x89PNG\r\n\x1a\n" + b"LOGO-C".ljust(32, b"\x00")
        st_pc, res_pc = self._req(
            "POST",
            "/api/photos",
            {"data": base64.b64encode(png_c).decode("ascii"), "width": 128, "height": 128},
        )
        self.assertEqual(st_pc, 201)
        logo_c = res_pc["photo_id"]
        self._req("PUT", "/api/branding", {"logo_photo_id": logo_c})

        st_reset, reset_b = self._req("POST", "/api/branding/reset", {})
        self.assertEqual(st_reset, 200)
        self.assertEqual(reset_b["brand_name"], "Brick Inventory")
        self.assertEqual(reset_b["theme_color"], "#d92323")
        self.assertEqual(reset_b["logo_photo_id"], "")
        self.assertNotIn("de", reset_b["taglines"])
        self.assertNotIn("de", reset_b["disclaimers"])
        st_gc, _, _ = self._req_raw("GET", f"/api/photos/{logo_c}")
        self.assertEqual(st_gc, 404)

    def test_custom_rss_feeds_ssrf_sorting_and_search_providers(self) -> None:
        # 1. Default 4 RSS feeds present
        st, feeds_res = self._req("GET", "/api/rss-feeds")
        self.assertEqual(st, 200)
        self.assertEqual(len(feeds_res["items"]), 4)

        # 2. SSRF protection blocks localhost, private IPs, link-local, bad schemes, and DNS resolving to private IP
        for bad_url in (
            "http://127.0.0.1:8080/feed.xml",
            "http://localhost/rss",
            "http://192.168.1.1/feed",
            "http://169.254.169.254/latest/meta-data",
            "http://[::1]/feed",
            "file:///etc/passwd",
            "ftp://example.com/feed",
            "http://user:pass@example.com/feed",
        ):
            st_bad, _ = self._req(
                "POST", "/api/rss-feeds", {"name": "BadFeed", "url": bad_url}
            )
            self.assertEqual(st_bad, 400, msg=f"Expected SSRF/URL rejection for {bad_url}")

        with mock.patch.object(integrations, "_resolve_host_ips", return_value=["10.0.0.5"]):
            with self.assertRaises(ValueError):
                integrations.validate_rss_url("https://internal-rebind.example/feed", check_dns=True)

        # ALLOW_PRIVATE_RSS=1 override allows local IP when explicitly opted in
        with mock.patch.dict(os.environ, {"ALLOW_PRIVATE_RSS": "1"}):
            allowed = integrations.validate_rss_url("http://192.168.1.50:3000/rss", check_dns=False)
            self.assertEqual(allowed, "http://192.168.1.50:3000/rss")

        # 3. RSS Feed CRUD
        st_f1, f1 = self._req(
            "POST",
            "/api/rss-feeds",
            {"name": "Custom Older", "url": "https://feeds.example.org/old.xml", "enabled": True},
        )
        st_f2, f2 = self._req(
            "POST",
            "/api/rss-feeds",
            {"name": "Custom Newer", "url": "https://feeds.example.org/new.xml", "enabled": True},
        )
        st_f3, f3 = self._req(
            "POST",
            "/api/rss-feeds",
            {"name": "Broken Feed", "url": "https://feeds.example.org/broken.xml", "enabled": True},
        )
        self.assertEqual((st_f1, st_f2, st_f3), (201, 201, 201))

        st_upd, f1_upd = self._req(
            "PUT", f"/api/rss-feeds/{f1['id']}", {"name": "Custom Older Renamed"}
        )
        self.assertEqual(st_upd, 200)
        self.assertEqual(f1_upd["name"], "Custom Older Renamed")

        # Enable only the 3 custom feeds + RSS master toggle
        self._req(
            "PUT",
            "/api/settings",
            {"rss_news_enabled": True, "rss_sources": [f1["id"], f2["id"], f3["id"]]},
        )

        def mocked_rss_get(url: str, headers=None, timeout=8.0) -> bytes:
            if "old.xml" in url:
                return (
                    b'<?xml version="1.0"?><rss><channel>'
                    b"<item><title>Older Post</title><link>https://example.org/old</link>"
                    b"<pubDate>Mon, 23 Nov 2026 09:00:00 GMT</pubDate></item>"
                    b"<item><title>XSS Post</title><link>javascript:alert(1)</link>"
                    b"<pubDate>Tue, 24 Nov 2026 09:00:00 GMT</pubDate></item>"
                    b"</channel></rss>"
                )
            if "new.xml" in url:
                return (
                    b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
                    b'<entry><title>Newer Post</title><link rel="alternate" href="https://example.org/new"/>'
                    b"<updated>2026-11-28T12:00:00Z</updated></entry></feed>"
                )
            raise OSError("Simulated upstream timeout")

        with mock.patch.object(integrations, "_http_get", side_effect=mocked_rss_get):
            st_rss, res_rss = self._req("GET", "/api/integrations/rss?refresh=1")
            self.assertEqual(st_rss, 200)
            self.assertTrue(res_rss["enabled"])
            titles = [item["title"] for item in res_rss["items"]]
            self.assertEqual(titles, ["Newer Post", "Older Post"])
            self.assertNotIn("XSS Post", titles)
            status_map = {s["id"]: s for s in res_rss["sources"]}
            self.assertTrue(status_map[f1["id"]]["ok"])
            self.assertEqual(status_map[f1["id"]]["count"], 1)
            self.assertTrue(status_map[f2["id"]]["ok"])
            self.assertFalse(status_map[f3["id"]]["ok"])

        st_del, _ = self._req("DELETE", f"/api/rss-feeds/{f3['id']}")
        self.assertEqual(st_del, 200)
        st_del_404, _ = self._req("DELETE", f"/api/rss-feeds/{f3['id']}")
        self.assertEqual(st_del_404, 404)

        # 4. External Search Providers: 12 built-in defaults + CRUD & validation
        st_sp_init, sp_init = self._req("GET", "/api/search-providers")
        self.assertEqual(st_sp_init, 200)
        self.assertEqual(len(sp_init["items"]), len(db.DEFAULT_SEARCH_PROVIDERS))

        for bad_sp in (
            {"name": "", "url_template": "https://example.org/?q={code}", "scope": "both"},
            {"name": "BadUrl", "url_template": "not-a-url", "scope": "both"},
            {"name": "BadScheme", "url_template": "javascript:alert('{code}')", "scope": "part"},
            {"name": "BadScope", "url_template": "https://example.org/?q={code}", "scope": "invalid"},
        ):
            st_sp_bad, _ = self._req("POST", "/api/search-providers", bad_sp)
            self.assertEqual(st_sp_bad, 400, msg=f"Expected 400 for {bad_sp}")

        st_sp, sp_created = self._req(
            "POST",
            "/api/search-providers",
            {
                "name": "My Store",
                "url_template": "https://store.example.org/search?q={code}",
                "scope": "part",
                "enabled": True,
            },
        )
        self.assertEqual(st_sp, 201)
        sp_id = sp_created["id"]

        st_sp_upd, sp_upd = self._req(
            "PUT",
            f"/api/search-providers/{sp_id}",
            {"scope": "both", "enabled": False},
        )
        self.assertEqual(st_sp_upd, 200)
        self.assertEqual(sp_upd["scope"], "both")
        self.assertFalse(sp_upd["enabled"])

        _, settings_now = self._req("GET", "/api/settings")
        self.assertTrue(any(p["id"] == sp_id for p in settings_now["custom_search_providers"]))

        st_sp_del, _ = self._req("DELETE", f"/api/search-providers/{sp_id}")
        self.assertEqual(st_sp_del, 200)
        st_sp_404, _ = self._req("DELETE", f"/api/search-providers/{sp_id}")
        self.assertEqual(st_sp_404, 404)

        # 5. HTML auto-discovery follows safe <link rel="alternate"> RSS/Atom URLs and blocks SSRF targets
        def discovery_http_get(url: str, headers=None, timeout=8.0) -> bytes:
            if url == "https://blog.example.org/":
                return (
                    b'<!doctype html><html><head>'
                    b'<link rel="alternate" type="application/rss+xml" href="https://follow.it/demo/rss" />'
                    b"</head><body>HTML page</body></html>"
                )
            if url == "https://follow.it/demo/rss":
                return (
                    b'<?xml version="1.0"?><rss><channel><item>'
                    b"<title>Discovered RSS Item</title><link>https://blog.example.org/post-1</link>"
                    b"<pubDate>Sat, 28 Nov 2026 10:00:00 GMT</pubDate></item></channel></rss>"
                )
            if url == "https://evil.example.org/":
                return (
                    b'<!doctype html><html><head>'
                    b'<link rel="alternate" type="application/rss+xml" href="http://127.0.0.1/secret.xml" />'
                    b"</head></html>"
                )
            raise OSError("Unexpected URL")

        integrations.clear_rss_cache()
        with mock.patch.object(integrations, "_http_get", side_effect=discovery_http_get):
            disc_res = integrations.fetch_rss_news(
                [
                    {"id": "blog", "name": "Demo Blog", "url": "https://blog.example.org/", "enabled": True},
                    {"id": "evil", "name": "Evil Blog", "url": "https://evil.example.org/", "enabled": True},
                ],
                force_refresh=True,
            )
            self.assertEqual([i["title"] for i in disc_res["items"]], ["Discovered RSS Item"])
            disc_statuses = {s["id"]: s for s in disc_res["sources"]}
            self.assertTrue(disc_statuses["blog"]["ok"])
            self.assertFalse(disc_statuses["evil"]["ok"])

    def test_label_templates_crud_validation_and_reset(self) -> None:
        # 1. Defaults returned via GET /api/label-templates and /api/settings (including Tanex A4 + Thermal)
        st_list, res_list = self._req("GET", "/api/label-templates")
        self.assertEqual(st_list, 200)
        items = res_list["items"]
        self.assertEqual(len(items), len(db.DEFAULT_LABEL_TEMPLATES))
        ids = {t["id"] for t in items}
        self.assertIn("tanex_tw2024", ids)
        self.assertIn("thermal_62x29", ids)
        self.assertEqual(sum(1 for t in items if t["is_default"]), 1)

        _, settings_init = self._req("GET", "/api/settings")
        self.assertEqual(len(settings_init["label_templates"]), len(items))

        # 2. Validation errors in TR & EN
        for bad_payload in (
            {"name": "   ", "paper_mode": "sheet"},
            {"name": "Bad Mode", "paper_mode": "poster"},
            {"name": "Tiny Label", "paper_mode": "sheet", "label_width_mm": 5, "label_height_mm": 37},
            {"name": "Zero Cols", "paper_mode": "sheet", "columns": 0, "rows": 8},
            {"name": "Bad Barcode", "paper_mode": "sheet", "barcode_type": "datamatrix"},
        ):
            st_tr, err_tr = self._req("POST", "/api/label-templates?lang=tr", bad_payload)
            st_en, err_en = self._req("POST", "/api/label-templates?lang=en", bad_payload)
            self.assertEqual((st_tr, st_en), (400, 400), msg=f"Expected 400 for {bad_payload}")
            self.assertNotEqual(err_tr["error"], err_en["error"])

        # 3. Create custom sheet template with selectable fields + alphanumeric custom_text + is_default=True
        st_create, created = self._req(
            "POST",
            "/api/label-templates",
            {
                "name": "Custom Tanex TW-2050",
                "paper_mode": "sheet",
                "page_width_mm": 210,
                "page_height_mm": 297,
                "label_width_mm": 52.5,
                "label_height_mm": 29.7,
                "columns": 4,
                "rows": 10,
                "margin_top_mm": 0,
                "margin_left_mm": 0,
                "gap_x_mm": 0,
                "gap_y_mm": 0,
                "font_size_pt": 7.5,
                "show_border": False,
                "barcode_type": "code128",
                "show_qr": True,
                "qr_size_mm": 13,
                "custom_text": "RAF-B2 / LOT-99",
                "fields": {
                    "brand_header": True,
                    "photo": False,
                    "brand_code": True,
                    "name": True,
                    "color": True,
                    "qty": False,
                    "storage": True,
                    "category": False,
                    "custom_text": True,
                },
                "is_default": True,
            },
        )
        self.assertEqual(st_create, 201)
        cid = created["id"]
        self.assertEqual(created["name"], "Custom Tanex TW-2050")
        self.assertEqual(created["columns"], 4)
        self.assertEqual(created["barcode_type"], "code128")
        self.assertEqual(created["custom_text"], "RAF-B2 / LOT-99")
        self.assertTrue(created["is_default"])
        self.assertTrue(created["fields"]["brand_header"])
        self.assertFalse(created["fields"]["photo"])

        # Exactly one default remains
        _, after_create = self._req("GET", "/api/label-templates")
        defaults = [t["id"] for t in after_create["items"] if t["is_default"]]
        self.assertEqual(defaults, [cid])

        # 4. Partial PUT updates custom_text, barcode_type='ean13', paper_mode='roll', and handles 404
        st_upd, updated = self._req(
            "PUT",
            f"/api/label-templates/{cid}",
            {
                "paper_mode": "roll",
                "label_width_mm": 80,
                "label_height_mm": 40,
                "barcode_type": "ean13",
                "custom_text": "BIN-80X40",
            },
        )
        self.assertEqual(st_upd, 200)
        self.assertEqual(updated["paper_mode"], "roll")
        self.assertEqual((updated["columns"], updated["rows"]), (1, 1))
        self.assertEqual(updated["barcode_type"], "ean13")
        self.assertTrue(updated["show_qr"])
        self.assertEqual(updated["custom_text"], "BIN-80X40")

        st_404, _ = self._req("PUT", "/api/label-templates/nonexistent", {"name": "Nope"})
        self.assertEqual(st_404, 404)

        # 5. Delete custom template promotes next default; cannot delete last remaining template
        st_del, _ = self._req("DELETE", f"/api/label-templates/{cid}")
        self.assertEqual(st_del, 200)
        st_del_404, _ = self._req("DELETE", f"/api/label-templates/{cid}")
        self.assertEqual(st_del_404, 404)

        _, rem_list = self._req("GET", "/api/label-templates")
        self.assertEqual(sum(1 for t in rem_list["items"] if t["is_default"]), 1)
        for tpl in rem_list["items"][:-1]:
            st_d, _ = self._req("DELETE", f"/api/label-templates/{tpl['id']}")
            self.assertEqual(st_d, 200)
        _, one_left = self._req("GET", "/api/label-templates")
        self.assertEqual(len(one_left["items"]), 1)
        st_last_err, _ = self._req("DELETE", f"/api/label-templates/{one_left['items'][0]['id']}")
        self.assertEqual(st_last_err, 400)

        # 6. Reset restores factory defaults
        st_rst, res_rst = self._req("POST", "/api/label-templates/reset", {})
        self.assertEqual(st_rst, 200)
        self.assertEqual(len(res_rst["items"]), len(db.DEFAULT_LABEL_TEMPLATES))

    def test_barcode_persistence_and_bulk_ean13_generation(self) -> None:
        # 1. Create part with explicit barcode and part without barcode
        st, p1 = self._req(
            "POST",
            "/api/parts",
            {"part_name": "Part With Barcode", "quantity": 3, "barcode": "5901234123457"},
        )
        self.assertEqual(st, 201)
        self.assertEqual(p1["barcode"], "5901234123457")

        st, p2 = self._req(
            "POST",
            "/api/parts",
            {"part_name": "Part Without Barcode", "quantity": 2},
        )
        self.assertEqual(st, 201)
        self.assertEqual(p2["barcode"], "")

        # Partial PUT without barcode preserves existing barcode
        st, p1_upd = self._req("PUT", f"/api/parts/{p1['part_id']}", {"notes": "keep barcode"})
        self.assertEqual(st, 200)
        self.assertEqual(p1_upd["barcode"], "5901234123457")

        # 2. Bulk generate EAN-13 for parts: skips p1, generates valid unique EAN-13 for p2
        st, gen_parts = self._req(
            "POST",
            "/api/barcodes/generate",
            {"scope": "parts", "ids": [p1["part_id"], p2["part_id"]]},
        )
        self.assertEqual(st, 200)
        self.assertEqual(gen_parts["count"], 1)
        self.assertNotIn(p1["part_id"], gen_parts["generated"])
        new_part_ean = gen_parts["generated"][p2["part_id"]]
        self.assertEqual(len(new_part_ean), 13)
        self.assertTrue(new_part_ean.startswith("201"))
        self.assertTrue(db.is_valid_ean13(new_part_ean))

        _, p2_detail = self._req("GET", f"/api/parts/{p2['part_id']}")
        self.assertEqual(p2_detail["part"]["barcode"], new_part_ean)

        # 3. Create set without barcode and bulk generate EAN-13 ('202...' prefix)
        st, s1 = self._req(
            "POST",
            "/api/sets",
            {"set_code": "BC-999", "brand": "LEGO", "set_name": "Set With Barcode"},
        )
        self.assertEqual(st, 201)
        self.assertEqual(s1["barcode"], "")

        st, gen_sets = self._req(
            "POST",
            "/api/barcodes/generate",
            {"scope": "sets", "ids": ["BC-999"]},
        )
        self.assertEqual(st, 200)
        self.assertEqual(gen_sets["count"], 1)
        new_set_ean = gen_sets["generated"]["BC-999"]
        self.assertEqual(len(new_set_ean), 13)
        self.assertTrue(new_set_ean.startswith("202"))
        self.assertTrue(db.is_valid_ean13(new_set_ean))

        # Invalid scope returns 400
        st_bad, _ = self._req("POST", "/api/barcodes/generate", {"scope": "boxes", "ids": ["A1"]})
        self.assertEqual(st_bad, 400)

    def test_b3_compatibility_and_substitute_matching(self) -> None:
        # 1. Verify fresh DB initialization has expanded default brands & Compatibility System lookups
        with tempfile.TemporaryDirectory() as clean_dir:
            fresh_cfg = server.AppConfig(
                db_path=Path(clean_dir) / "fresh_b3.db",
                public_dir=ROOT_DIR / "public",
            )
            server.ensure_initialized(fresh_cfg)
            with db.connection_scope(fresh_cfg.db_path) as fconn:
                fresh_lookups = db.get_lookups(fconn)
                fresh_brands = [x["value"] for x in fresh_lookups["Brands"]]
                for expected_brand in ("LEGO", "Cobi", "CaDA", "Mould King", "BlueBrixx"):
                    self.assertIn(expected_brand, fresh_brands)

        st, lookups = self._req("GET", "/api/lookups")
        self.assertEqual(st, 200)
        self.assertIn("Compatibility System", lookups)
        compat_vals = [x["value"] for x in lookups["Compatibility System"]]
        self.assertIn("Standard / System", compat_vals)
        self.assertIn("Duplo / Large Block", compat_vals)

        # 2. Add Cobi Standard Brick 2x4 Red (loose) + Unico Duplo Brick 2x4 Red (incompatible) + Cobi Standard Blue (wrong color)
        st, p_cobi = self._req(
            "POST",
            "/api/parts",
            {
                "brand": "Cobi",
                "compatibility_system": "Standard / System",
                "part_code": "3001",
                "part_name": "Brick 2x4",
                "color_family": "red",
                "color": "Bright Red",
                "set_connection": "Loose / Single Part",
                "quantity": 5,
                "storage_location": "Drawer C1",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(p_cobi["compatibility_system"], "Standard / System")

        st, p_duplo = self._req(
            "POST",
            "/api/parts",
            {
                "brand": "Unico",
                "compatibility_system": "Duplo / Large Block",
                "part_code": "3001",
                "part_name": "Brick 2x4",
                "color_family": "red",
                "color": "Red",
                "quantity": 4,
            },
        )
        self.assertEqual(st, 201)

        st, p_blue = self._req(
            "POST",
            "/api/parts",
            {
                "brand": "LEGO",
                "compatibility_system": "Standard / System",
                "part_code": "3001",
                "part_name": "Brick 2x4",
                "color_family": "blue",
                "color": "Blue",
                "quantity": 6,
            },
        )
        self.assertEqual(st, 201)

        # 3. Missing LEGO Standard Red 3001 -> matches Cobi Standard Red cross-brand, excludes Duplo and Blue
        st, m1 = self._req(
            "POST",
            "/api/missing",
            {
                "brand": "LEGO",
                "compatibility_system": "Standard / System",
                "part_code": "3001",
                "part_name": "Brick 2x4",
                "color_family": "red",
                "color": "Red",
                "missing_quantity": 2,
            },
        )
        self.assertEqual(st, 201)
        sub_ids = [c["part_id"] for c in m1["substitute_suggestions"]]
        self.assertIn(p_cobi["part_id"], sub_ids)
        self.assertNotIn(p_duplo["part_id"], sub_ids)
        self.assertNotIn(p_blue["part_id"], sub_ids)
        cobi_match = next(c for c in m1["substitute_suggestions"] if c["part_id"] == p_cobi["part_id"])
        self.assertTrue(cobi_match["cross_brand"])
        self.assertEqual(cobi_match["match_type"], "code")

        # 4. Closing missing part as substituted clears substitute suggestions
        st, m1_closed = self._req(
            "PUT",
            f"/api/missing/{m1['missing_id']}",
            {"procurement_status": "Substituted with Spare"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(m1_closed["substitute_suggestions"], [])

    def test_b3_pdf_manuals_lifecycle_and_validation(self) -> None:
        # 1. Invalid non-PDF magic bytes rejected -> 400
        bad_b64 = base64.b64encode(b"NOT_A_PDF_FILE").decode("ascii")
        st_bad, _ = self._req("POST", "/api/manuals", {"data": bad_b64, "filename": "fake.pdf"})
        self.assertEqual(st_bad, 400)

        # 2. Valid minimal PDF upload -> 201 and inline GET with security headers
        pdf_bytes = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
        pdf_b64 = "data:application/pdf;base64," + base64.b64encode(pdf_bytes).decode("ascii")
        st_up, man = self._req(
            "POST", "/api/manuals", {"data": pdf_b64, "filename": "../../test_manual.pdf"}
        )
        self.assertEqual(st_up, 201)
        mid = man["manual_pdf_id"]
        self.assertEqual(man["filename"], "test_manual.pdf")
        self.assertEqual(man["manual_pdf_url"], f"/api/manuals/{mid}")

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", f"/api/manuals/{mid}", headers={"Connection": "close"})
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.getheader("Content-Type"), "application/pdf")
            self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
            self.assertIn("inline;", resp.getheader("Content-Disposition") or "")
            self.assertEqual(body, pdf_bytes)
        finally:
            conn.close()

        # 3. Invalid external manual URL rejected -> 400
        st_url, _ = self._req(
            "POST",
            "/api/sets",
            {
                "set_code": "MAN-BAD",
                "brand": "CaDA",
                "set_name": "Bad Manual URL Set",
                "manual_url": "javascript:alert(1)",
            },
        )
        self.assertEqual(st_url, 400)

        # 4. Attach PDF + https URL to a set, then clear on PUT -> orphan PDF auto-deleted
        st_set, created_set = self._req(
            "POST",
            "/api/sets",
            {
                "set_code": "MAN-100",
                "brand": "CaDA",
                "compatibility_system": "Technic",
                "set_name": "Super Car",
                "manual_pdf_id": mid,
                "manual_url": "https://example.com/cada-car.pdf",
            },
        )
        self.assertEqual(st_set, 201)
        self.assertEqual(created_set["manual_pdf_id"], mid)
        self.assertEqual(created_set["manual_pdf_url"], f"/api/manuals/{mid}")
        self.assertEqual(created_set["manual_pdf_filename"], "test_manual.pdf")
        self.assertEqual(created_set["manual_url"], "https://example.com/cada-car.pdf")

        st_upd, updated_set = self._req(
            "PUT", "/api/sets/MAN-100", {"manual_pdf_id": ""}
        )
        self.assertEqual(st_upd, 200)
        self.assertEqual(updated_set["manual_pdf_id"], "")
        conn2 = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn2.request("GET", f"/api/manuals/{mid}", headers={"Connection": "close"})
            self.assertEqual(conn2.getresponse().status, 404)
        finally:
            conn2.close()

    def test_b3_brickognize_feature_flag_and_proxy(self) -> None:
        # Minimal valid 1x1 PNG
        png_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        png_b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

        # 1. Disabled by default -> 403
        st_off, _ = self._req("POST", "/api/integrations/brickognize", {"data": png_b64})
        self.assertEqual(st_off, 403)

        # 2. Enable in settings
        st_set, pub = self._req("PUT", "/api/settings", {"brickognize_enabled": True})
        self.assertEqual(st_set, 200)
        self.assertTrue(pub["brickognize_enabled"])

        # 3. Upload photo & test mocked Brickognize prediction via both data & photo_id
        st_ph, ph = self._req("POST", "/api/photos", {"data": png_b64, "width": 1, "height": 1})
        self.assertEqual(st_ph, 201)

        mock_response = json.dumps(
            {
                "items": [
                    {
                        "id": "3001",
                        "name": "Brick 2 x 4",
                        "category": "Brick",
                        "type": "part",
                        "score": 0.94123,
                        "img_url": "https://cdn.example.com/3001.png",
                    },
                    {
                        "id": "3003",
                        "name": "Brick 2 x 2",
                        "category": "Brick",
                        "type": "part",
                        "score": 0.21,
                        "img_url": "javascript:alert(1)",
                    },
                ]
            }
        ).encode("utf-8")

        with mock.patch("integrations._http_post_multipart", return_value=mock_response) as mocked_post:
            st_ok, res1 = self._req("POST", "/api/integrations/brickognize", {"data": png_b64})
            self.assertEqual(st_ok, 200)
            self.assertEqual(res1["provider"], "brickognize")
            self.assertEqual(len(res1["items"]), 2)
            self.assertEqual(res1["items"][0]["id"], "3001")
            self.assertEqual(res1["items"][0]["score"], 0.9412)
            self.assertEqual(res1["items"][0]["img_url"], "https://cdn.example.com/3001.png")
            # Unsafe img_url stripped
            self.assertEqual(res1["items"][1]["img_url"], "")

            st_ok2, res2 = self._req(
                "POST", "/api/integrations/brickognize", {"photo_id": ph["photo_id"]}
            )
            self.assertEqual(st_ok2, 200)
            self.assertEqual(res2["items"][0]["id"], "3001")
            self.assertEqual(mocked_post.call_count, 2)

    def test_maintenance_orphan_manuals_provider_en_and_trade_fields(self) -> None:
        pdf_bytes = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
        pdf_b64 = "data:application/pdf;base64," + base64.b64encode(pdf_bytes).decode("ascii")

        # 1. Permanent set removal (permanent_delete=True) deletes orphan PDF manual
        st_up1, man1 = self._req(
            "POST", "/api/manuals", {"data": pdf_b64, "filename": "orphan_perm.pdf"}
        )
        self.assertEqual(st_up1, 201)
        mid1 = man1["manual_pdf_id"]

        st_set, _ = self._req(
            "POST",
            "/api/sets",
            {
                "set_code": "MAN-PERM-1",
                "brand": "LEGO",
                "set_name": "Permanent Delete Set",
                "manual_pdf_id": mid1,
            },
        )
        self.assertEqual(st_set, 201)

        st_rem, rem_res = self._req(
            "POST", "/api/sets/MAN-PERM-1/remove", {"permanent_delete": True}
        )
        self.assertEqual(st_rem, 200)
        self.assertTrue(rem_res["permanent_delete"])
        st_man_404, _ = self._req("GET", f"/api/manuals/{mid1}")
        self.assertEqual(st_man_404, 404)

        # 2. XLSX import with replace=True clears previously uploaded PDF manuals
        st_up2, man2 = self._req(
            "POST", "/api/manuals", {"data": pdf_b64, "filename": "before_replace.pdf"}
        )
        self.assertEqual(st_up2, 201)
        mid2 = man2["manual_pdf_id"]

        xlsx_b64 = base64.b64encode(_build_sample_workbook_xlsx()).decode("ascii")
        st_imp, _ = self._req(
            "POST", "/api/import/xlsx", {"data": xlsx_b64, "replace": True}
        )
        self.assertEqual(st_imp, 200)
        st_man2_404, _ = self._req("GET", f"/api/manuals/{mid2}")
        self.assertEqual(st_man2_404, 404)

        # 3. PUT /api/search-providers/<id> updates, validates scheme, and clears url_template_en
        st_sp, sp_created = self._req(
            "POST",
            "/api/search-providers",
            {
                "name": "Bilingual Shop",
                "url_template": "https://shop.example.org/tr?q={code}",
                "scope": "both",
            },
        )
        self.assertEqual(st_sp, 201)
        sp_id = sp_created["id"]

        st_en_ok, sp_en_upd = self._req(
            "PUT",
            f"/api/search-providers/{sp_id}",
            {"url_template_en": "  https://shop.example.org/en?q={code}  "},
        )
        self.assertEqual(st_en_ok, 200)
        self.assertEqual(sp_en_upd["url_template_en"], "https://shop.example.org/en?q={code}")

        st_en_bad, _ = self._req(
            "PUT",
            f"/api/search-providers/{sp_id}",
            {"url_template_en": "javascript:alert(1)"},
        )
        self.assertEqual(st_en_bad, 400)

        st_en_clr, sp_en_cleared = self._req(
            "PUT",
            f"/api/search-providers/{sp_id}",
            {"url_template_en": "   "},
        )
        self.assertEqual(st_en_clr, 200)
        self.assertNotIn("url_template_en", sp_en_cleared)

        _, sp_list = self._req("GET", "/api/search-providers")
        persisted_sp = next(p for p in sp_list["items"] if p["id"] == sp_id)
        self.assertNotIn("url_template_en", persisted_sp)

        # 4. Trade removal incoming part & set persist compatibility_system and barcode
        st_tr_part, tr_part_res = self._req(
            "POST",
            "/api/parts/P-001/remove",
            {
                "quantity": 1,
                "reason": "Traded",
                "related_person_place": "Mehmet",
                "trade_received_description": "Technic Axle",
                "incoming_record": {
                    "item_type": "part",
                    "part_name": "Trade Technic Axle",
                    "brand": "CaDA",
                    "quantity": 4,
                    "compatibility_system": "Technic",
                    "barcode": "5901234123457",
                },
            },
        )
        self.assertEqual(st_tr_part, 200)
        in_part = tr_part_res["created_trade_item"]
        self.assertEqual(in_part["compatibility_system"], "Technic")
        self.assertEqual(in_part["barcode"], "5901234123457")
        _, in_part_detail = self._req("GET", f"/api/parts/{in_part['part_id']}")
        self.assertEqual(in_part_detail["part"]["compatibility_system"], "Technic")
        self.assertEqual(in_part_detail["part"]["barcode"], "5901234123457")

        st_tr_set, tr_set_res = self._req(
            "POST",
            "/api/sets/8502/remove",
            {
                "reason": "Traded",
                "related_person_place": "Ayşe",
                "trade_received_description": "Duplo Farm",
                "incoming_record": {
                    "item_type": "set",
                    "set_name": "Trade Duplo Farm",
                    "brand": "Unico",
                    "compatibility_system": "Duplo / Large Block",
                    "barcode": "9876543210987",
                },
            },
        )
        self.assertEqual(st_tr_set, 200)
        in_set = tr_set_res["created_trade_item"]
        self.assertEqual(in_set["compatibility_system"], "Duplo / Large Block")
        self.assertEqual(in_set["barcode"], "9876543210987")
        _, in_set_detail = self._req("GET", f"/api/sets/{in_set['set_code']}")
        self.assertEqual(in_set_detail["set"]["compatibility_system"], "Duplo / Large Block")
        self.assertEqual(in_set_detail["set"]["barcode"], "9876543210987")


if __name__ == "__main__":
    unittest.main()
