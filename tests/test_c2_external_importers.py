"""Comprehensive Phase C2 tests for external competitor importers, HTTP API, RBAC, isolation, and security."""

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
import urllib.request
import zipfile
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

import db
import server
from backend import importers

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"


def _make_bsx_bytes(xml_bytes: bytes, entry_name: str = "inventory.xml") -> bytes:
    """Build an in-memory ZIP-wrapped BrickStore .bsx payload."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(entry_name, xml_bytes)
    return buf.getvalue()


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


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


_BRICKLINK_INVENTORY_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<INVENTORY>
  <ITEM>
    <ITEMTYPE>S</ITEMTYPE>
    <ITEMID>75192-1</ITEMID>
    <ITEMNAME>Millennium Falcon</ITEMNAME>
    <QTY>1</QTY>
    <PRICE>849.99</PRICE>
    <REMARKS>UCS</REMARKS>
  </ITEM>
  <ITEM>
    <ITEMTYPE>P</ITEMTYPE>
    <ITEMID>3001</ITEMID>
    <ITEMNAME>Brick 2 x 4</ITEMNAME>
    <COLORNAME>Red</COLORNAME>
    <QTY>12</QTY>
    <CONDITION>N</CONDITION>
    <PRICE>0.25</PRICE>
    <REMARKS>Fresh lot</REMARKS>
  </ITEM>
  <ITEM>
    <ITEMTYPE>M</ITEMTYPE>
    <ITEMID>sw0001a</ITEMID>
    <ITEMNAME>Han Solo</ITEMNAME>
    <COLORNAME>Brown</COLORNAME>
    <QTY>2</QTY>
    <CONDITION>U</CONDITION>
    <PRICE>15.00</PRICE>
  </ITEM>
  <ITEM>
    <ITEMTYPE>G</ITEMTYPE>
    <ITEMID>60601</ITEMID>
    <ITEMNAME>Glass Window</ITEMNAME>
    <COLORNAME>Trans-Clear</COLORNAME>
    <QTY>4</QTY>
    <CONDITION>U</CONDITION>
  </ITEM>
</INVENTORY>
"""

_BRICKSTORE_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<BrickStoreXML>
  <Inventory>
    <Item>
      <ItemType>S</ItemType>
      <ItemID>10316-1</ItemID>
      <ItemName>Rivendell</ItemName>
      <Qty>1</Qty>
      <Price>499.99</Price>
    </Item>
    <Item>
      <ItemType>P</ItemType>
      <ItemID>3020</ItemID>
      <ItemName>Plate 2 x 4</ItemName>
      <ColorName>Black</ColorName>
      <Qty>5</Qty>
      <Condition>N</Condition>
    </Item>
  </Inventory>
</BrickStoreXML>
"""

_REBRICKABLE_SETS_CSV = (
    "set_num,name,year,theme_name,num_parts,quantity\n"
    "42143-1,Ferrari Daytona SP3,2022,Technic,3778,1\n"
    "10307-1,Eiffel Tower,2022,Icons,10001,2\n"
).encode("utf-8")

_REBRICKABLE_PARTS_CSV = (
    "part_num,name,color_name,quantity,is_spare\n"
    "3001,Brick 2 x 4,Blue,10,false\n"
    "3005,Brick 1 x 1,Yellow,3,true\n"
).encode("utf-8")

_BRICKSET_CSV = (
    "SetID,Number,Variant,SetName,Theme,YearFrom,Pieces,QtyOwned,USRetailPrice,UKRetailPrice,EURetailPrice,UserNotes\n"
    "1001,75367,1,Venator-Class Republic Attack Cruiser,Star Wars,2023,5374,1,649.99,559.99,649.99,US price\n"
    "1002,42154,1,2022 Ford GT,Technic,2022,1466,0,119.99,104.99,119.99,Should skip\n"
    "1003,10312,1,Jazz Club,Icons,2023,2899,2,,199.99,229.99,UK price\n"
    "1004,10318,1,Concorde,Icons,2023,2083,1,,,199.99,EU price\n"
).encode("utf-8")

_BRICKSET_OWNED_COL_CSV = (
    "Number,Variant,SetName,Owned,USRetailPrice\n"
    "10294,1,Titanic,1,679.99\n"
    "10295,1,Porsche 911,0,169.99\n"
    "10296,1,Ghostbusters,false,199.99\n"
).encode("utf-8")

_BRICKFACT_CSV = (
    "Set Number,Name,Theme,Year,Pieces,Purchase Price,Current Value,Currency,Purchase Date,EoL,Notes\n"
    "10283,NASA Space Shuttle Discovery,Icons,2021,2354,179.99,220.00,EUR,2023-05-12,Retired,Sealed\n"
    "76139,1989 Batmobile,DC,2019,3306,249.99,450.00,USD,2022-01-10,Retiring Soon,Box wear\n"
).encode("utf-8")

_BRICKFACT_ALT_HEADERS_CSV = (
    "Set,Set Name,Buying Price,Market Value,Currency,Purchase Date,Status,Notes\n"
    "21335,Motorized Lighthouse,269.99,299.99,GBP,2024-02-01,Active,Shelf display\n"
).encode("utf-8")


class ExternalImportersParserTest(unittest.TestCase):
    """Unit tests for auto-detection, parsing, and zero outbound network usage."""

    def test_bricklink_xml_inventory_and_brickstore(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden")) as m_url:
            parsed = importers.parse_external_import(_BRICKLINK_INVENTORY_XML, source="auto", filename="want.xml")
            self.assertEqual(parsed["detected_source"], "bricklink_xml")
            self.assertEqual(len(parsed["sets"]), 1)
            self.assertEqual(len(parsed["parts"]), 3)

            s = parsed["sets"][0]
            self.assertEqual(s["set_code"], "75192-1")
            self.assertEqual(s["set_name"], "Millennium Falcon")
            self.assertEqual(s["purchase_price"], 849.99)
            self.assertEqual(s["notes"], "UCS")

            p_by_code = {p["part_code"]: p for p in parsed["parts"]}
            self.assertEqual(p_by_code["3001"]["condition"], "Very Good")
            self.assertEqual(p_by_code["3001"]["quantity"], 12)
            self.assertEqual(p_by_code["3001"]["category"], "Other")
            self.assertEqual(p_by_code["sw0001a"]["condition"], "Good")
            self.assertEqual(p_by_code["sw0001a"]["category"], "Minifigure")
            self.assertEqual(p_by_code["60601"]["condition"], "Good")
            self.assertEqual(p_by_code["60601"]["category"], "Other")

            parsed_bs = importers.parse_external_import(_BRICKSTORE_XML, source="auto", filename="store.xml")
            self.assertEqual(parsed_bs["detected_source"], "bricklink_xml")
            self.assertEqual(len(parsed_bs["sets"]), 1)
            self.assertEqual(parsed_bs["sets"][0]["set_code"], "10316-1")
            self.assertEqual(len(parsed_bs["parts"]), 1)
            self.assertEqual(parsed_bs["parts"][0]["condition"], "Very Good")

            m_url.assert_not_called()

    def test_brickstore_bsx_zip_archive(self) -> None:
        bsx_bytes = _make_bsx_bytes(_BRICKSTORE_XML, entry_name="collection.bsx")
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden")) as m_url:
            parsed = importers.parse_external_import(bsx_bytes, source="auto", filename="backup.bsx")
            self.assertEqual(parsed["detected_source"], "bricklink_xml")
            self.assertEqual(len(parsed["sets"]), 1)
            self.assertEqual(parsed["sets"][0]["set_code"], "10316-1")
            self.assertEqual(len(parsed["parts"]), 1)
            self.assertEqual(parsed["parts"][0]["part_code"], "3020")
            m_url.assert_not_called()

    def test_rebrickable_sets_and_parts_csv(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden")) as m_url:
            parsed_sets = importers.parse_external_import(_REBRICKABLE_SETS_CSV, source="auto", filename="sets.csv")
            self.assertEqual(parsed_sets["detected_source"], "rebrickable_csv")
            self.assertEqual(len(parsed_sets["sets"]), 2)
            self.assertEqual(len(parsed_sets["parts"]), 0)
            self.assertEqual(parsed_sets["sets"][0]["set_code"], "42143-1")
            self.assertEqual(parsed_sets["sets"][0]["year"], 2022)
            self.assertEqual(parsed_sets["sets"][0]["catalog_part_count"], 3778)
            self.assertEqual(parsed_sets["sets"][1]["qty"], 2)

            parsed_parts = importers.parse_external_import(
                _REBRICKABLE_PARTS_CSV, source="auto", filename="parts.csv", lang="en"
            )
            self.assertEqual(parsed_parts["detected_source"], "rebrickable_csv")
            self.assertEqual(len(parsed_parts["sets"]), 0)
            self.assertEqual(len(parsed_parts["parts"]), 2)
            p_by_code = {p["part_code"]: p for p in parsed_parts["parts"]}
            self.assertFalse(p_by_code["3001"]["is_spare"])
            self.assertEqual(p_by_code["3001"]["notes"], "")
            self.assertTrue(p_by_code["3005"]["is_spare"])
            self.assertEqual(p_by_code["3005"]["notes"], "Spare")

            m_url.assert_not_called()

    def test_brickset_csv_variant_qty_filter_and_currency_priority(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden")) as m_url:
            parsed = importers.parse_external_import(_BRICKSET_CSV, source="auto", filename="brickset.csv")
            self.assertEqual(parsed["detected_source"], "brickset_csv")
            self.assertEqual(len(parsed["sets"]), 3)
            by_code = {s["set_code"]: s for s in parsed["sets"]}
            self.assertNotIn("42154-1", by_code)

            self.assertEqual(by_code["75367-1"]["purchase_price"], 649.99)
            self.assertEqual(by_code["75367-1"]["currency"], "USD")
            self.assertEqual(by_code["10312-1"]["purchase_price"], 199.99)
            self.assertEqual(by_code["10312-1"]["currency"], "GBP")
            self.assertEqual(by_code["10318-1"]["purchase_price"], 199.99)
            self.assertEqual(by_code["10318-1"]["currency"], "EUR")

            parsed_owned = importers.parse_external_import(_BRICKSET_OWNED_COL_CSV, source="auto")
            self.assertEqual(parsed_owned["detected_source"], "brickset_csv")
            self.assertEqual([s["set_code"] for s in parsed_owned["sets"]], ["10294-1"])

            m_url.assert_not_called()

    def test_brickfact_csv_primary_and_alt_headers(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden")) as m_url:
            parsed = importers.parse_external_import(_BRICKFACT_CSV, source="auto", filename="brickfact.csv")
            self.assertEqual(parsed["detected_source"], "brickfact_csv")
            self.assertEqual(len(parsed["sets"]), 2)
            s0, s1 = parsed["sets"]
            self.assertEqual(s0["set_code"], "10283")
            self.assertEqual(s0["purchase_price"], 179.99)
            self.assertEqual(s0["current_value"], 220.0)
            self.assertEqual(s0["currency"], "EUR")
            self.assertEqual(s0["source_date"], "2023-05-12")
            self.assertEqual(s0["eol_status"], "retired")
            self.assertEqual(s0["notes"], "Sealed")

            self.assertEqual(s1["set_code"], "76139")
            self.assertEqual(s1["currency"], "USD")
            self.assertEqual(s1["eol_status"], "retiring_soon")

            parsed_alt = importers.parse_external_import(_BRICKFACT_ALT_HEADERS_CSV, source="auto")
            self.assertEqual(parsed_alt["detected_source"], "brickfact_csv")
            self.assertEqual(len(parsed_alt["sets"]), 1)
            sa = parsed_alt["sets"][0]
            self.assertEqual(sa["set_code"], "21335")
            self.assertEqual(sa["purchase_price"], 269.99)
            self.assertEqual(sa["current_value"], 299.99)
            self.assertEqual(sa["currency"], "GBP")
            self.assertEqual(sa["eol_status"], "active")
            self.assertEqual(sa["notes"], "Shelf display")

            m_url.assert_not_called()

    def test_security_rejections_direct(self) -> None:
        xxe_utf8 = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><INVENTORY><ITEM><ITEMTYPE>S</ITEMTYPE><ITEMID>&xxe;</ITEMID></ITEM></INVENTORY>'
        with self.assertRaises(ValueError):
            importers.parse_external_import(xxe_utf8, source="auto")

        entity_utf8 = b'<?xml version="1.0"?><INVENTORY><!ENTITY x "y"><ITEM><ITEMTYPE>S</ITEMTYPE><ITEMID>100</ITEMID></ITEM></INVENTORY>'
        with self.assertRaises(ValueError):
            importers.parse_external_import(entity_utf8, source="bricklink_xml")

        xxe_utf16 = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE foo><INVENTORY/>'.encode("utf-16")
        with self.assertRaises(ValueError):
            importers.parse_external_import(xxe_utf16, source="auto")

        entity_utf16 = '<?xml version="1.0" encoding="UTF-16"?><INVENTORY><!ENTITY a "b"/></INVENTORY>'.encode("utf-16")
        with self.assertRaises(ValueError):
            importers.parse_external_import(entity_utf16, source="bricklink_xml")

        # Oversized payload (> 5 MB)
        oversized = b"A" * (importers.MAX_IMPORT_BYTES + 1)
        with self.assertRaises(ValueError):
            importers.parse_external_import(oversized, source="auto")

        # Corrupt XML, empty payload, unsupported CSV headers, invalid source
        with self.assertRaises(ValueError):
            importers.parse_external_import(b"<INVENTORY><ITEM><broken", source="auto")
        with self.assertRaises(ValueError):
            importers.parse_external_import(b"", source="auto")
        with self.assertRaises(ValueError):
            importers.parse_external_import(b"foo,bar,baz\n1,2,3\n", source="auto")
        with self.assertRaises(ValueError):
            importers.parse_external_import(_BRICKLINK_INVENTORY_XML, source="unknown_source")

        # ZIP path traversal inside .bsx
        traversal_bsx = _make_bsx_bytes(_BRICKSTORE_XML, entry_name="../evil.xml")
        with self.assertRaises(ValueError):
            importers.parse_external_import(traversal_bsx, source="auto", filename="evil.bsx")

        # ZIP bomb (> MAX_ZIP_UNCOMPRESSED_BYTES) inside .bsx
        huge_xml = b"<INVENTORY>" + (b" " * (importers.MAX_ZIP_UNCOMPRESSED_BYTES + 1024)) + b"</INVENTORY>"
        bomb_bsx = _make_bsx_bytes(huge_xml, entry_name="bomb.xml")
        self.assertLess(len(bomb_bsx), importers.MAX_IMPORT_BYTES)
        with self.assertRaises(ValueError):
            importers.parse_external_import(bomb_bsx, source="auto", filename="bomb.bsx")


class ExternalImportersDbAndCommitTest(unittest.TestCase):
    """Direct DB tests for preview (zero mutation), skip/merge commits, and color family inference."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "c2_db.db"
        self.conn = db.get_connection(self.db_path)
        db.init_db(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp_dir.cleanup()

    def test_preview_zero_mutation_and_expected_counts(self) -> None:
        # Seed 1 existing set and 1 existing part in warehouse 1
        self.conn.execute(
            "INSERT INTO sets (warehouse_id, set_code, brand, set_name) VALUES (1, '75192-1', 'LEGO', 'Existing Falcon')"
        )
        self.conn.execute(
            """
            INSERT INTO parts (
                warehouse_id, part_id, brand, part_code, part_name, color,
                color_family, category, set_connection, linked_set_code, quantity, condition
            ) VALUES (1, 'P-001', 'LEGO', '3001', 'Brick 2 x 4', 'Red', 'red', 'Other', 'Loose', '-', 3, 'Good')
            """
        )
        self.conn.commit()

        before_sets = self.conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0]
        before_parts = self.conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0]

        preview = importers.preview_external_import(
            self.conn, _BRICKLINK_INVENTORY_XML, source="auto", warehouse_id=1
        )
        self.assertEqual(preview["detected_source"], "bricklink_xml")
        self.assertEqual(preview["total_rows"], 4)
        self.assertEqual(preview["sets_to_add"], 0)
        self.assertEqual(preview["sets_existing"], 1)
        self.assertEqual(preview["parts_to_add"], 2)
        self.assertEqual(preview["parts_existing"], 1)
        self.assertEqual(len(preview["sample_sets"]), 1)
        self.assertTrue(preview["sample_sets"][0]["exists"])
        self.assertEqual(len(preview["sample_parts"]), 3)

        # Ensure DB tables were not mutated at all
        after_sets = self.conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0]
        after_parts = self.conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0]
        self.assertEqual(before_sets, after_sets)
        self.assertEqual(before_parts, after_parts)

    def test_commit_skip_and_merge_and_color_family(self) -> None:
        # Seed existing set with blank valuation/name (name == code) and populated theme_series
        self.conn.execute(
            """
            INSERT INTO sets (
                warehouse_id, set_code, brand, set_name, theme_series, purchase_price, current_value, currency
            ) VALUES (1, '10283', 'LEGO', '10283', 'KeepTheme', NULL, NULL, 'USD')
            """
        )
        # Seed existing part with qty 5 and NULL price
        self.conn.execute(
            """
            INSERT INTO parts (
                warehouse_id, part_id, brand, part_code, part_name, color,
                color_family, category, set_connection, linked_set_code, quantity, condition, purchase_price
            ) VALUES (1, 'P-001', 'LEGO', '3001', 'Brick 2 x 4', 'Red', 'red', 'Other', 'Loose', '-', 5, 'Good', NULL)
            """
        )
        self.conn.commit()

        # 1. SKIP strategy on Brickfact CSV
        res_skip = importers.commit_external_import(
            self.conn, _BRICKFACT_CSV, source="auto", strategy="skip", warehouse_id=1
        )
        self.assertEqual(res_skip["sets_added"], 1)  # 76139
        self.assertEqual(res_skip["sets_updated"], 0)
        self.assertEqual(res_skip["sets_skipped"], 1)  # 10283
        row_10283 = self.conn.execute(
            "SELECT set_name, theme_series, purchase_price, current_value FROM sets WHERE warehouse_id=1 AND set_code='10283'"
        ).fetchone()
        self.assertEqual(row_10283["set_name"], "10283")
        self.assertIsNone(row_10283["purchase_price"])
        self.assertIsNone(row_10283["current_value"])

        # 2. MERGE strategy on Brickfact CSV fills blank fields without overwriting KeepTheme
        res_merge = importers.commit_external_import(
            self.conn, _BRICKFACT_CSV, source="auto", strategy="merge", warehouse_id=1
        )
        self.assertEqual(res_merge["sets_added"], 0)
        self.assertEqual(res_merge["sets_updated"], 1)
        self.assertEqual(res_merge["sets_skipped"], 1)  # 76139 already complete
        row_10283_m = self.conn.execute(
            "SELECT set_name, theme_series, purchase_price, current_value, currency, eol_status FROM sets WHERE warehouse_id=1 AND set_code='10283'"
        ).fetchone()
        self.assertEqual(row_10283_m["set_name"], "NASA Space Shuttle Discovery")
        self.assertEqual(row_10283_m["theme_series"], "KeepTheme")
        self.assertEqual(row_10283_m["purchase_price"], 179.99)
        self.assertEqual(row_10283_m["current_value"], 220.0)
        self.assertEqual(row_10283_m["currency"], "EUR")
        self.assertEqual(row_10283_m["eol_status"], "retired")

        # 3. MERGE strategy on BrickLink XML adds qty + fills blank price on existing part & infers color family
        res_xml = importers.commit_external_import(
            self.conn, _BRICKLINK_INVENTORY_XML, source="auto", strategy="merge", warehouse_id=1
        )
        self.assertEqual(res_xml["parts_updated"], 1)  # 3001
        self.assertEqual(res_xml["parts_added"], 2)  # sw0001a, 60601
        p_3001 = self.conn.execute(
            "SELECT quantity, purchase_price FROM parts WHERE warehouse_id=1 AND part_code='3001'"
        ).fetchone()
        self.assertEqual(p_3001["quantity"], 17)  # 5 + 12
        self.assertEqual(p_3001["purchase_price"], 0.25)

        p_brown = self.conn.execute(
            "SELECT color_family FROM parts WHERE warehouse_id=1 AND part_code='sw0001a'"
        ).fetchone()
        self.assertEqual(p_brown["color_family"], db.infer_color_family("Brown"))
        self.assertTrue(p_brown["color_family"])

        # 4. Invalid strategy rejected
        with self.assertRaises(ValueError):
            importers.commit_external_import(
                self.conn, _BRICKFACT_CSV, source="auto", strategy="overwrite", warehouse_id=1
            )


class ExternalImportHttpApiTest(unittest.TestCase):
    """Full ThreadingHTTPServer integration tests for POST /api/import/external."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "c2_http.db"
        self.cfg = server.AppConfig(db_path=self.db_path, public_dir=PUBLIC_DIR)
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

    def test_owner_preview_commit_data_url_and_raw_b64(self) -> None:
        owner = self.new_client()
        st, reg = owner.register("owner1", "StrongPass1!", display_name="Owner One", warehouse_name="WH1")
        self.assertEqual(st, 201)
        self.assertGreater(reg["warehouse_id"], 0)

        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden")) as m_url:
            # Preview with data-URL
            data_url = f"data:text/xml;base64,{_b64(_BRICKLINK_INVENTORY_XML)}"
            st_prev, prev = owner.json(
                "POST",
                "/api/import/external",
                {"data": data_url, "filename": "list.xml", "source": "auto", "mode": "preview"},
            )
            self.assertEqual(st_prev, 200)
            self.assertEqual(prev["detected_source"], "bricklink_xml")
            self.assertEqual(prev["sets_to_add"], 1)
            self.assertEqual(prev["parts_to_add"], 3)

            # Confirm preview did not insert anything
            st_sets0, sets0 = owner.json("GET", "/api/sets")
            self.assertEqual(st_sets0, 200)
            self.assertEqual(len(sets0["items"]), 0)

            # Commit with raw base64
            st_com, com = owner.json(
                "POST",
                "/api/import/external",
                {
                    "data": _b64(_BRICKLINK_INVENTORY_XML),
                    "filename": "list.xml",
                    "source": "auto",
                    "mode": "commit",
                    "strategy": "skip",
                },
            )
            self.assertEqual(st_com, 200)
            self.assertEqual(com["sets_added"], 1)
            self.assertEqual(com["parts_added"], 3)

            st_sets1, sets1 = owner.json("GET", "/api/sets")
            self.assertEqual(st_sets1, 200)
            self.assertEqual(len(sets1["items"]), 1)
            self.assertEqual(sets1["items"][0]["set_code"], "75192-1")

            m_url.assert_not_called()

    def test_viewer_rbac_forbidden(self) -> None:
        owner = self.new_client()
        st_reg, reg = owner.register("owner_rbac", "StrongPass1!", warehouse_name="MainWH")
        self.assertEqual(st_reg, 201)
        wid = reg["warehouse_id"]

        st_mem, _ = owner.json(
            "POST",
            f"/api/warehouses/{wid}/members",
            {"username": "viewer1", "password": "ViewerPass1!", "role": "viewer"},
        )
        self.assertEqual(st_mem, 201)

        viewer = self.new_client()
        st_log, _ = viewer.login("viewer1", "ViewerPass1!")
        self.assertEqual(st_log, 200)

        st_prev, _ = viewer.json(
            "POST",
            "/api/import/external",
            {"data": _b64(_BRICKFACT_CSV), "mode": "preview"},
        )
        self.assertEqual(st_prev, 403)

        st_com, _ = viewer.json(
            "POST",
            "/api/import/external",
            {"data": _b64(_BRICKFACT_CSV), "mode": "commit"},
        )
        self.assertEqual(st_com, 403)

    def test_multi_warehouse_isolation(self) -> None:
        owner = self.new_client()
        st_reg, reg = owner.register("iso_owner", "StrongPass1!", warehouse_name="WH-A")
        self.assertEqual(st_reg, 201)
        wh1 = reg["warehouse_id"]

        st_w2, w2 = owner.json("POST", "/api/warehouses", {"name": "WH-B"})
        self.assertEqual(st_w2, 201)
        wh2 = w2["id"]

        # Import BrickLink XML into WH-A
        st_c1, c1 = owner.json(
            "POST",
            "/api/import/external",
            {"data": _b64(_BRICKLINK_INVENTORY_XML), "mode": "commit", "strategy": "skip"},
        )
        self.assertEqual(st_c1, 200)
        self.assertEqual(c1["sets_added"], 1)

        # Switch to WH-B -> should be completely empty
        st_sw2, _ = owner.json("POST", f"/api/warehouses/{wh2}/switch")
        self.assertEqual(st_sw2, 200)
        st_sets_b0, sets_b0 = owner.json("GET", "/api/sets")
        self.assertEqual(st_sets_b0, 200)
        self.assertEqual(len(sets_b0["items"]), 0)

        # Import Brickfact CSV into WH-B
        st_c2, c2 = owner.json(
            "POST",
            "/api/import/external",
            {"data": _b64(_BRICKFACT_CSV), "mode": "commit", "strategy": "skip"},
        )
        self.assertEqual(st_c2, 200)
        self.assertEqual(c2["sets_added"], 2)

        st_sets_b1, sets_b1 = owner.json("GET", "/api/sets")
        self.assertEqual(st_sets_b1, 200)
        self.assertEqual({s["set_code"] for s in sets_b1["items"]}, {"10283", "76139"})

        # Switch back to WH-A -> should still contain only 75192-1
        st_sw1, _ = owner.json("POST", f"/api/warehouses/{wh1}/switch")
        self.assertEqual(st_sw1, 200)
        st_sets_a, sets_a = owner.json("GET", "/api/sets")
        self.assertEqual(st_sets_a, 200)
        self.assertEqual({s["set_code"] for s in sets_a["items"]}, {"75192-1"})

    def test_http_validation_and_security_400(self) -> None:
        owner = self.new_client()
        st_reg, _ = owner.register("sec_owner", "StrongPass1!", warehouse_name="SecWH")
        self.assertEqual(st_reg, 201)

        bad_cases: list[dict[str, Any]] = [
            {"data": "", "mode": "preview"},
            {"data": "!!!not-base64!!!", "mode": "preview"},
            {"data": _b64(_BRICKFACT_CSV), "source": "invalid_src", "mode": "preview"},
            {"data": _b64(_BRICKFACT_CSV), "mode": "delete_all"},
            {"data": _b64(_BRICKFACT_CSV), "mode": "commit", "strategy": "nuke"},
            {"data": _b64(b"<!DOCTYPE x><INVENTORY/>"), "mode": "preview"},
            {"data": _b64(b"a,b,c\n1,2,3\n"), "mode": "preview"},
            {"data": _b64(b"<INVENTORY><broken"), "mode": "preview"},
        ]
        for payload in bad_cases:
            st, resp = owner.json("POST", "/api/import/external", payload)
            self.assertEqual(st, 400, f"Expected 400 for payload={payload!r}, got {st}: {resp}")

        # Oversized base64 (> 5 MB decoded)
        huge_b64 = _b64(b"A" * (importers.MAX_IMPORT_BYTES + 10))
        st_huge, _ = owner.json("POST", "/api/import/external", {"data": huge_b64, "mode": "preview"})
        self.assertIn(st_huge, (400, 413))


if __name__ == "__main__":
    unittest.main()
