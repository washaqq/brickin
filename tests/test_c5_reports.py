"""Comprehensive Phase C5 tests for self-hosted preset reports."""

from __future__ import annotations

import csv
import datetime
import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch

import db
import server

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"

FORBIDDEN_FINANCIAL_KEYS = frozenset(
    {
        "satin_alma_fiyati",
        "fiyat",
        "price",
        "guncel_deger",
        "current_value",
        "fatura_foto_id",
        "invoice",
        "satis_fiyati",
        "purchase_price",
        "purchase_base",
        "current_value_base",
        "recorded_base_total",
        "current_base_total",
    }
)


def _find_forbidden_keys(obj: Any, path: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            cur_path = f"{path}.{k}"
            if kl in FORBIDDEN_FINANCIAL_KEYS:
                hits.append(cur_path)
            hits.extend(_find_forbidden_keys(v, cur_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_find_forbidden_keys(item, f"{path}[{idx}]"))
    return hits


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


def _parse_csv(raw_bytes: bytes) -> tuple[list[str], list[list[str]]]:
    text = raw_bytes.decode("utf-8")
    assert text.startswith("\ufeff"), "CSV export must start with UTF-8 BOM"
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=";")
    rows = list(reader)
    return (rows[0] if rows else []), rows[1:]


class ReportsApiTest(unittest.TestCase):
    """End-to-end tests for /api/reports/{purchases,valuation,inventory,loans}."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "c5_test.db"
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

    def _with_db(self, fn: Any) -> Any:
        conn = db.get_connection(self.db_path)
        try:
            res = fn(conn)
            conn.commit()
            return res
        finally:
            conn.close()

    def _setup_auth_owner(self) -> tuple[_SessionClient, int, int]:
        owner = self.new_client()
        st, reg = owner.register("owner_c5", "OwnerPass1!", "Owner C5", "Warehouse A")
        self.assertEqual(st, 201)
        wh_a = int(reg["warehouse"]["id"])

        st, wh2 = owner.json("POST", "/api/warehouses", {"name": "Warehouse B"})
        self.assertEqual(st, 201)
        wh_b = int(wh2["id"])

        st, _ = owner.json("POST", f"/api/warehouses/{wh_a}/switch", {})
        self.assertEqual(st, 200)
        return owner, wh_a, wh_b

    def test_01_purchases_union_and_filters(self) -> None:
        c = self.new_client()
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "10305",
                "set_name": "Lion Knights Castle",
                "brand": "LEGO",
                "source_type": "Purchase",
                "source_date": "2026-01-15",
                "source_person_place": "Official Store",
                "purchase_price": 10000,
                "currency": "USD",
            },
        )
        self.assertEqual(st, 201)

        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "GIFT-01",
                "set_name": "Gift Set",
                "brand": "LEGO",
                "source_type": "Gift",
                "source_date": "2026-02-01",
            },
        )
        self.assertEqual(st, 201)

        st, p1 = c.json(
            "POST",
            "/api/parts",
            {
                "part_code": "3001",
                "part_name": "Brick 2x4 Red",
                "brand": "LEGO",
                "quantity": 10,
                "source_type": "Purchase",
                "source_date": "2026-02-10",
                "source_person_place": "BrickShop",
                "purchase_price": 250,
                "currency": "USD",
            },
        )
        self.assertEqual(st, 201)

        st, _ = c.json(
            "POST",
            "/api/parts",
            {
                "part_code": "9999",
                "part_name": "Mould King Gear",
                "brand": "Mould King",
                "quantity": 4,
                "source_type": "Purchase",
                "source_date": "2026-03-05",
                "source_person_place": "Online",
                "purchase_price": 50,
                "currency": "EUR",
            },
        )
        self.assertEqual(st, 201)

        # Unfiltered union: 1 set + 2 parts (gift set without price excluded)
        st, rep = c.json("GET", "/api/reports/purchases")
        self.assertEqual(st, 200)
        self.assertEqual(rep["report_type"], "purchases")
        self.assertEqual(rep["summary"]["row_count"], 3)
        self.assertEqual(rep["summary"]["total_quantity"], 15)  # 1 + 10 + 4
        ids = {(r["item_type"], r["code"]) for r in rep["rows"]}
        self.assertEqual(ids, {("set", "10305"), ("part", "3001"), ("part", "9999")})

        # Verify exact row fields
        part_row = next(r for r in rep["rows"] if r["code"] == "3001")
        self.assertEqual(part_row["id"], p1["part_id"])
        self.assertEqual(part_row["seller"], "BrickShop")
        self.assertEqual(part_row["source_type"], "Purchase")
        self.assertEqual(part_row["purchase_date"], "2026-02-10")
        self.assertEqual(part_row["price"], 250.0)
        self.assertEqual(part_row["currency"], "USD")
        self.assertFalse(part_row["has_invoice"])

        # Filter: date_from & date_to
        st, rep_d = c.json("GET", "/api/reports/purchases?date_from=2026-02-01&date_to=2026-02-28")
        self.assertEqual(st, 200)
        self.assertEqual(rep_d["summary"]["row_count"], 1)
        self.assertEqual(rep_d["rows"][0]["code"], "3001")

        # Filter: brand (case-insensitive)
        st, rep_b = c.json("GET", "/api/reports/purchases?brand=mould%20king")
        self.assertEqual(st, 200)
        self.assertEqual(rep_b["summary"]["row_count"], 1)
        self.assertEqual(rep_b["rows"][0]["code"], "9999")

        # Filter: item_type
        st, rep_s = c.json("GET", "/api/reports/purchases?item_type=set")
        self.assertEqual(st, 200)
        self.assertEqual(rep_s["summary"]["row_count"], 1)
        self.assertEqual(rep_s["rows"][0]["item_type"], "set")

        st, rep_p = c.json("GET", "/api/reports/purchases?item_type=part")
        self.assertEqual(st, 200)
        self.assertEqual(rep_p["summary"]["row_count"], 2)

        # Filter: currency
        st, rep_c = c.json("GET", "/api/reports/purchases?currency=EUR")
        self.assertEqual(st, 200)
        self.assertEqual(rep_c["summary"]["row_count"], 1)
        self.assertEqual(rep_c["rows"][0]["currency"], "EUR")

    def test_02_purchases_multicurrency_fx_and_zero_http(self) -> None:
        c = self.new_client()

        def _seed_fx(conn: Any) -> None:
            # 1 TRY = 0.025 USD => 1 USD = 40 TRY; 1 TRY = 0.02 EUR => 1 EUR = 50 TRY
            conn.execute(
                """
                INSERT OR REPLACE INTO exchange_rates_cache (base_currency, rates_json, fetched_at, source)
                VALUES ('TRY', ?, '2026-04-01T12:00:00Z', 'frankfurter')
                """,
                (json.dumps({"TRY": 1.0, "USD": 0.025, "EUR": 0.02}),),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO warehouse_settings (warehouse_id, key, value, updated_at)
                VALUES (1, 'base_currency', 'TRY', '2026-04-01T12:00:00Z')
                """
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO warehouse_settings (warehouse_id, key, value, updated_at)
                VALUES (1, 'exchange_rate_provider', 'frankfurter', '2026-04-01T12:00:00Z')
                """
            )

        self._with_db(_seed_fx)

        # Set 1: USD 100 with recorded rate 30 TRY/USD (matching base TRY)
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "FX-USD",
                "set_name": "USD Set",
                "brand": "LEGO",
                "source_type": "Purchase",
                "source_date": "2026-01-10",
                "purchase_price": 100,
                "currency": "USD",
                "purchase_exchange_rate": 30.0,
                "purchase_rate_base": "TRY",
            },
        )
        self.assertEqual(st, 201)

        # Set 2: EUR 20 with NO recorded rate (uses current cached rate 50 TRY/EUR => 1000 TRY)
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "FX-EUR",
                "set_name": "EUR Set",
                "brand": "CaDA",
                "source_type": "Purchase",
                "source_date": "2026-01-12",
                "purchase_price": 20,
                "currency": "EUR",
            },
        )
        self.assertEqual(st, 201)

        # Set 3: GBP 50 with NO cached rate and NO recorded rate => unconverted
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "FX-GBP",
                "set_name": "GBP Set",
                "brand": "LEGO",
                "source_type": "Purchase",
                "source_date": "2026-01-14",
                "purchase_price": 50,
                "currency": "GBP",
            },
        )
        self.assertEqual(st, 201)

        with patch.object(
            urllib.request, "urlopen", side_effect=AssertionError("Live HTTP forbidden in reports")
        ):
            st, rep = c.json("GET", "/api/reports/purchases")

        self.assertEqual(st, 200)
        summary = rep["summary"]
        self.assertEqual(summary["base_currency"], "TRY")
        self.assertEqual(summary["rates_source"], "frankfurter")
        self.assertEqual(summary["recorded_rates_used_count"], 1)
        self.assertEqual(summary["unconverted_currencies"], ["GBP"])
        # recorded: 100*30 + 20*50 = 4000; current: 100*40 + 20*50 = 5000
        self.assertEqual(summary["recorded_total_base"], 4000.0)
        self.assertEqual(summary["current_total_base"], 5000.0)

        rows_by_code = {r["code"]: r for r in rep["rows"]}
        self.assertTrue(rows_by_code["FX-USD"]["used_recorded_rate"])
        self.assertEqual(rows_by_code["FX-USD"]["recorded_base_total"], 3000.0)
        self.assertEqual(rows_by_code["FX-USD"]["current_base_total"], 4000.0)
        self.assertFalse(rows_by_code["FX-EUR"]["used_recorded_rate"])
        self.assertEqual(rows_by_code["FX-EUR"]["recorded_base_total"], 1000.0)
        self.assertEqual(rows_by_code["FX-EUR"]["current_base_total"], 1000.0)
        self.assertIsNone(rows_by_code["FX-GBP"]["recorded_base_total"])
        self.assertIsNone(rows_by_code["FX-GBP"]["current_base_total"])

        by_cur = {e["currency"]: e for e in summary["by_currency"]}
        self.assertEqual(by_cur["USD"]["original_total"], 100.0)
        self.assertEqual(by_cur["EUR"]["original_total"], 20.0)
        self.assertEqual(by_cur["GBP"]["original_total"], 50.0)

        by_brand = {e["brand"]: e for e in summary["by_brand"]}
        self.assertEqual(by_brand["LEGO"]["recorded_total_base"], 3000.0)
        self.assertEqual(by_brand["LEGO"]["current_total_base"], 4000.0)
        self.assertEqual(by_brand["CaDA"]["current_total_base"], 1000.0)

    def test_03_valuation_report_and_edge_cases(self) -> None:
        c = self.new_client()
        # Set 1: Active, priced, valued, with pieces
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "VAL-1",
                "set_name": "Castle",
                "brand": "LEGO",
                "catalog_part_count": 1000,
                "eol_status": "active",
                "purchase_price": 2000,
                "currency": "USD",
                "current_value": 2500,
            },
        )
        self.assertEqual(st, 201)

        # Set 2: Retired, missing current value and zero pieces
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "VAL-2",
                "set_name": "Old Ship",
                "brand": "Cobi",
                "catalog_part_count": 0,
                "eol_status": "retired",
                "purchase_price": 1000,
                "currency": "USD",
            },
        )
        self.assertEqual(st, 201)

        # Set 3: Zero current value (edge case: should still compute P/L = -500, -100%)
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "VAL-3",
                "set_name": "Damaged Box",
                "brand": "LEGO",
                "catalog_part_count": 100,
                "eol_status": "retired",
                "purchase_price": 500,
                "currency": "USD",
                "current_value": 0,
            },
        )
        self.assertEqual(st, 201)

        st, rep = c.json("GET", "/api/reports/valuation")
        self.assertEqual(st, 200)
        self.assertEqual(rep["report_type"], "valuation")
        summary = rep["summary"]
        self.assertEqual(summary["set_count"], 3)
        self.assertEqual(summary["valued_count"], 2)
        self.assertEqual(summary["total_purchase_base"], 3500.0)
        self.assertEqual(summary["total_current_base"], 2500.0)
        # Paired P/L uses VAL-1 (2000->2500) and VAL-3 (500->0): total purchase 2500, current 2500
        self.assertEqual(summary["total_profit_loss_base"], 0.0)
        self.assertEqual(summary["total_profit_loss_pct"], 0.0)

        rows = {r["set_code"]: r for r in rep["rows"]}
        self.assertEqual(rows["VAL-1"]["profit_loss_base"], 500.0)
        self.assertEqual(rows["VAL-1"]["profit_loss_pct"], 25.0)
        self.assertEqual(rows["VAL-1"]["cost_per_piece_base"], 2.0)

        self.assertIsNone(rows["VAL-2"]["current_value_base"])
        self.assertIsNone(rows["VAL-2"]["profit_loss_base"])
        self.assertIsNone(rows["VAL-2"]["profit_loss_pct"])
        self.assertIsNone(rows["VAL-2"]["cost_per_piece_base"])

        self.assertEqual(rows["VAL-3"]["current_value_base"], 0.0)
        self.assertEqual(rows["VAL-3"]["profit_loss_base"], -500.0)
        self.assertEqual(rows["VAL-3"]["profit_loss_pct"], -100.0)

        eol_map = {e["eol_status"]: e for e in summary["eol_breakdown"]}
        self.assertEqual(eol_map["active"]["set_count"], 1)
        self.assertEqual(eol_map["retired"]["set_count"], 2)

        # Filters: brand & eol_status
        st, rep_f = c.json("GET", "/api/reports/valuation?brand=LEGO&eol_status=retired")
        self.assertEqual(st, 200)
        self.assertEqual(rep_f["summary"]["set_count"], 1)
        self.assertEqual(rep_f["rows"][0]["set_code"], "VAL-3")

    def test_04_inventory_report_locations_missing_and_no_financial_keys(self) -> None:
        c = self.new_client()
        st, loc1 = c.json("POST", "/api/locations", {"code": "A-01", "name": "Shelf A"})
        self.assertEqual(st, 201)
        loc1_id = loc1["id"]

        # Assigned part & set with prices/invoices (must NOT leak)
        st, _ = c.json(
            "POST",
            "/api/parts",
            {
                "part_name": "Red Brick",
                "brand": "LEGO",
                "quantity": 12,
                "location_id": loc1_id,
                "purchase_price": 999,
            },
        )
        self.assertEqual(st, 201)
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "INV-1",
                "set_name": "Station",
                "brand": "LEGO",
                "location_id": loc1_id,
                "purchase_price": 5000,
                "current_value": 6500,
            },
        )
        self.assertEqual(st, 201)

        # Unassigned legacy part with storage_location text
        st, _ = c.json(
            "POST",
            "/api/parts",
            {
                "part_name": "Loose Tile",
                "brand": "CaDA",
                "quantity": 7,
                "storage_location": "Legacy Box 9",
            },
        )
        self.assertEqual(st, 201)

        # Open missing part linked to INV-1
        st, _ = c.json(
            "POST",
            "/api/missing",
            {
                "part_name": "Missing Roof",
                "related_set_code": "INV-1",
                "brand": "LEGO",
                "missing_quantity": 3,
                "procurement_status": "Missing / Searching",
            },
        )
        self.assertEqual(st, 201)

        st, rep = c.json("GET", "/api/reports/inventory")
        self.assertEqual(st, 200)
        self.assertEqual(rep["report_type"], "inventory")
        self.assertEqual(_find_forbidden_keys(rep), [], "Financial key leaked in inventory report!")

        s = rep["summary"]
        self.assertEqual(s["total_part_lots"], 2)
        self.assertEqual(s["total_part_qty"], 19)
        self.assertEqual(s["total_sets"], 1)
        self.assertEqual(s["open_missing_count"], 3)
        self.assertEqual(s["defined_locations_count"], 1)

        loc_by_id = {e["location_id"]: e for e in rep["by_location"]}
        self.assertEqual(loc_by_id[loc1_id]["part_qty"], 12)
        self.assertEqual(loc_by_id[loc1_id]["set_count"], 1)
        self.assertEqual(loc_by_id[None]["part_qty"], 7)

        brand_map = {e["brand"]: e for e in rep["by_brand"]}
        self.assertEqual(brand_map["LEGO"]["open_missing"], 3)
        self.assertEqual(brand_map["CaDA"]["part_qty"], 7)

        self.assertEqual(len(rep["missing_sets"]), 1)
        self.assertEqual(rep["missing_sets"][0]["set_code"], "INV-1")
        self.assertEqual(rep["missing_sets"][0]["open_missing_count"], 3)

        # Filter: location_id integer
        st, rep_l1 = c.json("GET", f"/api/reports/inventory?location_id={loc1_id}")
        self.assertEqual(st, 200)
        self.assertEqual(rep_l1["summary"]["total_part_qty"], 12)
        self.assertEqual(rep_l1["summary"]["total_sets"], 1)
        self.assertEqual(rep_l1["summary"]["open_missing_count"], 3)

        # Filter: location_id=unassigned
        st, rep_u = c.json("GET", "/api/reports/inventory?location_id=unassigned")
        self.assertEqual(st, 200)
        self.assertEqual(rep_u["summary"]["total_part_qty"], 7)
        self.assertEqual(rep_u["summary"]["total_sets"], 0)
        self.assertEqual(rep_u["summary"]["open_missing_count"], 0)

        # Filter: brand
        st, rep_br = c.json("GET", "/api/reports/inventory?brand=CaDA")
        self.assertEqual(st, 200)
        self.assertEqual(rep_br["summary"]["total_part_qty"], 7)
        self.assertEqual(rep_br["summary"]["total_sets"], 0)

    def test_05_loans_and_trades_report_and_no_financial_keys(self) -> None:
        c = self.new_client()
        yesterday = (datetime.date.today() - datetime.timedelta(days=5)).isoformat()
        next_week = (datetime.date.today() + datetime.timedelta(days=7)).isoformat()

        st, p_loan = c.json(
            "POST",
            "/api/parts",
            {"part_name": "Motor", "brand": "LEGO", "quantity": 10, "purchase_price": 800},
        )
        self.assertEqual(st, 201)
        pid = p_loan["part_id"]

        # Overdue active loan
        st, l_over = c.json(
            "POST",
            "/api/loans",
            {
                "item_type": "part",
                "item_id": pid,
                "loan_type": "Loan",
                "recipient_or_location": "Ali",
                "quantity": 2,
                "loan_date": "2026-01-10",
                "expected_return_date": yesterday,
            },
        )
        self.assertEqual(st, 201)

        # Active non-overdue loan
        st, _ = c.json(
            "POST",
            "/api/loans",
            {
                "item_type": "part",
                "item_id": pid,
                "loan_type": "Loan",
                "recipient_or_location": "Ayşe",
                "quantity": 1,
                "loan_date": "2026-02-15",
                "expected_return_date": next_week,
            },
        )
        self.assertEqual(st, 201)

        # Returned loan
        st, l_ret = c.json(
            "POST",
            "/api/loans",
            {
                "item_type": "part",
                "item_id": pid,
                "loan_type": "Loan",
                "recipient_or_location": "Mehmet",
                "quantity": 1,
                "loan_date": "2026-01-05",
                "expected_return_date": next_week,
            },
        )
        self.assertEqual(st, 201)
        st, _ = c.json("POST", f"/api/loans/{l_ret['id']}/return", {"return_date": "2026-01-20"})
        self.assertEqual(st, 200)

        # Removal: trade with sale price (must NOT leak!)
        st, _ = c.json(
            "POST",
            f"/api/parts/{pid}/remove",
            {
                "quantity": 2,
                "reason": "Traded",
                "removal_date": "2026-02-20",
                "related_person_place": "Trader",
                "sale_price": 300,
                "trade_received_description": "Green Plates",
            },
        )
        self.assertEqual(st, 200)

        # Removal: regular removal then restore
        st, rem_res = c.json(
            "POST",
            f"/api/parts/{pid}/remove",
            {
                "quantity": 1,
                "reason": "Sold",
                "removal_date": "2026-03-01",
                "sale_price": 150,
            },
        )
        self.assertEqual(st, 200)
        rem_id = rem_res["removal"]["id"] if "removal" in rem_res else rem_res.get("id")
        if rem_id is None:
            st, rem_list = c.json("GET", "/api/removals")
            self.assertEqual(st, 200)
            rem_id = rem_list["items"][0]["id"]
        st, _ = c.json("POST", f"/api/removals/{rem_id}/restore", {})
        self.assertEqual(st, 200)

        st, rep = c.json("GET", "/api/reports/loans")
        self.assertEqual(st, 200)
        self.assertEqual(rep["report_type"], "loans")
        self.assertEqual(_find_forbidden_keys(rep), [], "Financial key leaked in loans report!")

        s = rep["summary"]
        self.assertEqual(s["active_loans"], 2)
        self.assertEqual(s["overdue_loans"], 1)
        self.assertEqual(s["returned_loans"], 1)
        self.assertEqual(s["total_removals"], 2)
        self.assertEqual(s["trade_count"], 1)
        self.assertEqual(s["restored_removals"], 1)

        # Status filters
        st, r_over = c.json("GET", "/api/reports/loans?status=overdue")
        self.assertEqual(st, 200)
        self.assertEqual(len(r_over["loans"]), 1)
        self.assertEqual(r_over["loans"][0]["id"], l_over["id"])

        st, r_act = c.json("GET", "/api/reports/loans?status=active")
        self.assertEqual(st, 200)
        self.assertEqual(len(r_act["loans"]), 2)

        st, r_ret = c.json("GET", "/api/reports/loans?status=returned")
        self.assertEqual(st, 200)
        self.assertEqual(len(r_ret["loans"]), 1)
        self.assertEqual(r_ret["loans"][0]["borrower"], "Mehmet")

        # Canonical English status string filter
        st, r_canon = c.json(
            "GET",
            "/api/reports/loans?status=" + urllib.parse.quote("Returned"),
        )
        self.assertEqual(st, 200)
        self.assertEqual(len(r_canon["loans"]), 1)

        # Date range filter
        st, r_date = c.json("GET", "/api/reports/loans?date_from=2026-02-01&date_to=2026-02-28")
        self.assertEqual(st, 200)
        self.assertEqual(len(r_date["loans"]), 1)
        self.assertEqual(r_date["loans"][0]["borrower"], "Ayşe")
        self.assertEqual(len(r_date["removals"]), 1)
        self.assertTrue(r_date["removals"][0]["is_trade"])

    def test_06_csv_export_all_four_types_tr_and_en(self) -> None:
        c = self.new_client()
        st, _ = c.json(
            "POST",
            "/api/sets",
            {
                "set_code": "CSV-1",
                "set_name": "Test Set",
                "brand": "LEGO",
                "source_type": "Purchase",
                "source_date": "2026-01-20",
                "purchase_price": 1000,
                "currency": "USD",
                "current_value": 1200,
            },
        )
        self.assertEqual(st, 201)
        st, p = c.json(
            "POST",
            "/api/parts",
            {"part_name": "CSV Part", "brand": "LEGO", "quantity": 3},
        )
        self.assertEqual(st, 201)
        st, _ = c.json(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": p["part_id"], "recipient_or_location": "Friend", "quantity": 1},
        )
        self.assertEqual(st, 201)

        today_stamp = datetime.date.today().strftime("%Y%m%d")
        for rtype in ("purchases", "valuation", "inventory", "loans"):
            st_tr, hdr_tr, body_tr = c.raw("GET", f"/api/reports/{rtype}?format=csv&lang=tr")
            st_en, hdr_en, body_en = c.raw("GET", f"/api/reports/{rtype}?format=csv&lang=en")
            self.assertEqual((st_tr, st_en), (200, 200))
            self.assertEqual(hdr_tr.get("content-type"), "text/csv; charset=utf-8")
            self.assertEqual(hdr_en.get("content-type"), "text/csv; charset=utf-8")
            expected_disp = f'attachment; filename="report_{rtype}_{today_stamp}.csv"'
            self.assertEqual(hdr_tr.get("content-disposition"), expected_disp)
            self.assertEqual(hdr_en.get("content-disposition"), expected_disp)

            h_tr, rows_tr = _parse_csv(body_tr)
            h_en, rows_en = _parse_csv(body_en)
            self.assertEqual(len(h_tr), len(h_en))
            self.assertNotEqual(h_tr, h_en, f"Headers should differ TR vs EN for {rtype}")
            self.assertGreaterEqual(len(rows_tr), 1, f"Expected CSV rows for {rtype} TR")
            self.assertEqual(len(rows_tr), len(rows_en))

    def test_07_csv_formula_injection_neutralization(self) -> None:
        c = self.new_client()
        dangerous_names = [
            "=SUM(A1:A2)",
            "+CMD|' /C calc'!A0",
            "@evil",
            "-note",
        ]
        for idx, name in enumerate(dangerous_names):
            st, _ = c.json(
                "POST",
                "/api/sets",
                {
                    "set_code": f"INJ-{idx}",
                    "set_name": name,
                    "brand": "LEGO",
                    "source_type": "Purchase",
                    "source_date": "2026-01-10",
                    "purchase_price": 100,
                    "currency": "USD",
                    "current_value": 120,
                },
            )
            self.assertEqual(st, 201)

        st, _, raw_csv = c.raw("GET", "/api/reports/purchases?format=csv&lang=en")
        self.assertEqual(st, 200)
        _, rows = _parse_csv(raw_csv)
        csv_names = {r[3] for r in rows}
        for name in dangerous_names:
            self.assertIn(f"'{name}", csv_names, f"Formula payload {name!r} was not neutralized!")

    def test_08_warehouse_isolation_all_four_reports(self) -> None:
        owner, wh_a, wh_b = self._setup_auth_owner()

        # Populate Warehouse A
        st, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "WHA-SET",
                "set_name": "Alpha Set",
                "brand": "LEGO",
                "source_type": "Purchase",
                "purchase_price": 100,
                "currency": "USD",
            },
        )
        self.assertEqual(st, 201)

        # Switch to Warehouse B and populate distinct data
        st, _ = owner.json("POST", f"/api/warehouses/{wh_b}/switch", {})
        self.assertEqual(st, 200)
        st, loc_b = owner.json("POST", "/api/locations", {"code": "WHB-LOC", "name": "Beta Bin"})
        self.assertEqual(st, 201)
        st, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "WHB-SET",
                "set_name": "Beta Secret Set",
                "brand": "CaDA",
                "location_id": loc_b["id"],
                "source_type": "Purchase",
                "purchase_price": 9999,
                "currency": "USD",
                "current_value": 12000,
            },
        )
        self.assertEqual(st, 201)
        st, p_b = owner.json(
            "POST",
            "/api/parts",
            {"part_name": "Beta Secret Part", "brand": "CaDA", "quantity": 5},
        )
        self.assertEqual(st, 201)
        st, _ = owner.json(
            "POST",
            "/api/missing",
            {"part_name": "Beta Missing", "related_set_code": "WHB-SET", "brand": "CaDA", "missing_quantity": 2},
        )
        self.assertEqual(st, 201)
        st, _ = owner.json(
            "POST",
            "/api/loans",
            {"item_type": "part", "item_id": p_b["part_id"], "recipient_or_location": "Beta Borrower", "quantity": 1},
        )
        self.assertEqual(st, 201)
        st, _ = owner.json(
            "POST",
            f"/api/parts/{p_b['part_id']}/remove",
            {"quantity": 1, "reason": "Traded", "related_person_place": "Beta Trader"},
        )
        self.assertEqual(st, 200)

        # Switch back to Warehouse A and confirm zero leakage from Warehouse B
        st, _ = owner.json("POST", f"/api/warehouses/{wh_a}/switch", {})
        self.assertEqual(st, 200)
        for rtype in ("purchases", "valuation", "inventory", "loans"):
            st, payload = owner.json("GET", f"/api/reports/{rtype}")
            self.assertEqual(st, 200)
            blob = json.dumps(payload, ensure_ascii=False)
            for secret in ("WHB-SET", "Beta Secret", "WHB-LOC", "Beta Borrower", "Beta Trader"):
                self.assertNotIn(secret, blob, f"Warehouse B data {secret!r} leaked into WH A {rtype}")

    def test_09_rbac_enforcement_prices_and_export(self) -> None:
        owner, wh_a, _ = self._setup_auth_owner()
        st, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "RBAC-1",
                "set_name": "Secure Set",
                "brand": "LEGO",
                "source_type": "Purchase",
                "purchase_price": 500,
                "currency": "USD",
                "current_value": 700,
            },
        )
        self.assertEqual(st, 201)

        # Configure matrix:
        # viewer: view_prices_invoices=False, export_data=False
        # editor: view_prices_invoices=True, export_data=False
        st, _ = owner.json(
            "PUT",
            f"/api/warehouses/{wh_a}/permissions",
            {
                "visibility_matrix": {
                    "viewer": {"view_prices_invoices": False, "export_data": False},
                    "editor": {"view_prices_invoices": True, "export_data": False},
                }
            },
        )
        self.assertEqual(st, 200)

        # Add viewer and editor users
        st, _ = owner.json(
            "POST",
            f"/api/warehouses/{wh_a}/members",
            {"username": "viewer_c5", "role": "viewer", "password": "ViewerPass1!"},
        )
        self.assertEqual(st, 201)
        st, _ = owner.json(
            "POST",
            f"/api/warehouses/{wh_a}/members",
            {"username": "editor_c5", "role": "editor", "password": "EditorPass1!"},
        )
        self.assertEqual(st, 201)

        viewer = self.new_client()
        self.assertEqual(viewer.login("viewer_c5", "ViewerPass1!")[0], 200)

        editor = self.new_client()
        self.assertEqual(editor.login("editor_c5", "EditorPass1!")[0], 200)

        # Owner: 200 on all 4 JSON and CSV
        for rtype in ("purchases", "valuation", "inventory", "loans"):
            self.assertEqual(owner.json("GET", f"/api/reports/{rtype}")[0], 200)
            self.assertEqual(owner.raw("GET", f"/api/reports/{rtype}?format=csv")[0], 200)

        # Viewer: 403 on purchases & valuation (JSON & CSV), 200 on inventory & loans JSON (no prices), 403 on all CSV
        for fin in ("purchases", "valuation"):
            self.assertEqual(viewer.json("GET", f"/api/reports/{fin}")[0], 403)
            self.assertEqual(viewer.raw("GET", f"/api/reports/{fin}?format=csv")[0], 403)
        for nonfin in ("inventory", "loans"):
            st, body = viewer.json("GET", f"/api/reports/{nonfin}")
            self.assertEqual(st, 200)
            self.assertEqual(_find_forbidden_keys(body), [])
            self.assertEqual(viewer.raw("GET", f"/api/reports/{nonfin}?format=csv")[0], 403)

        # Editor (has view_prices_invoices, lacks export_data): 200 on all 4 JSON, 403 on all 4 CSV
        for rtype in ("purchases", "valuation", "inventory", "loans"):
            self.assertEqual(editor.json("GET", f"/api/reports/{rtype}")[0], 200)
            self.assertEqual(editor.raw("GET", f"/api/reports/{rtype}?format=csv")[0], 403)

    def test_10_invalid_query_parameter_validation(self) -> None:
        c = self.new_client()
        bad_requests = [
            "/api/reports/purchases?format=xlsx",
            "/api/reports/purchases?date_from=2026-13-45",
            "/api/reports/purchases?date_to=not-a-date",
            "/api/reports/purchases?item_type=tool",
            "/api/reports/purchases?currency=INVALID",
            "/api/reports/valuation?format=pdf",
            "/api/reports/valuation?eol_status=destroyed",
            "/api/reports/inventory?location_id=abc",
            "/api/reports/inventory?location_id=-1",
            "/api/reports/inventory?location_id=0",
            "/api/reports/loans?date_from=2026-99-01",
            "/api/reports/loans?date_to=bad-date",
            "/api/reports/loans?format=xml",
        ]
        for url in bad_requests:
            st, _, _ = c.raw("GET", url)
            self.assertEqual(st, 400, f"Expected 400 for {url}, got {st}")


if __name__ == "__main__":
    unittest.main()
