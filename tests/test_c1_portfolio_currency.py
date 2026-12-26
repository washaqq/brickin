"""Comprehensive Phase C1 tests for portfolio valuation, exchange rate caching, and set metrics."""

from __future__ import annotations

import datetime
import http.client
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

import db
import integrations
import server

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"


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


class _BaseC1ServerTestCase(unittest.TestCase):
    """Base TestCase spinning up an isolated TempDir SQLite DB + ThreadingHTTPServer."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "c1_test.db"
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


class SetValuationAndSettingsTest(_BaseC1ServerTestCase):
    """Tests for set current_value, eol_status, computed metrics, and base_currency settings."""

    def test_create_update_clear_and_computed_metrics(self) -> None:
        client = self.new_client()

        st, created = client.json(
            "POST",
            "/api/sets",
            {
                "set_code": "10316",
                "set_name": "Rivendell",
                "catalog_part_count": 1000,
                "purchase_price": 500.0,
                "currency": "EUR",
                "current_value": 650.0,
                "eol_status": "retiring_soon",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(created["current_value"], 650.0)
        self.assertEqual(created["eol_status"], "retiring_soon")
        self.assertEqual(created["cost_per_piece"], 0.5)
        self.assertEqual(created["profit_loss"], 150.0)
        self.assertEqual(created["profit_loss_pct"], 30.0)

        st_get, fetched_resp = client.json("GET", "/api/sets/10316")
        self.assertEqual(st_get, 200)
        fetched = fetched_resp["set"]
        self.assertEqual(fetched["current_value"], 650.0)
        self.assertEqual(fetched["eol_status"], "retiring_soon")
        self.assertEqual(fetched["cost_per_piece"], 0.5)
        self.assertEqual(fetched["profit_loss"], 150.0)
        self.assertEqual(fetched["profit_loss_pct"], 30.0)

        # Update current_value and eol_status
        st_upd, updated = client.json(
            "PUT",
            "/api/sets/10316",
            {
                "current_value": 400.0,
                "eol_status": "retired",
            },
        )
        self.assertEqual(st_upd, 200)
        self.assertEqual(updated["current_value"], 400.0)
        self.assertEqual(updated["eol_status"], "retired")
        self.assertEqual(updated["profit_loss"], -100.0)
        self.assertEqual(updated["profit_loss_pct"], -20.0)

        # Clear current_value to None
        st_clr, cleared = client.json(
            "PUT",
            "/api/sets/10316",
            {"current_value": None},
        )
        self.assertEqual(st_clr, 200)
        self.assertIsNone(cleared["current_value"])
        self.assertIsNone(cleared["profit_loss"])
        self.assertIsNone(cleared["profit_loss_pct"])
        self.assertEqual(cleared["eol_status"], "retired")
        self.assertEqual(cleared["cost_per_piece"], 0.5)

    def test_zero_and_none_metric_edge_cases(self) -> None:
        client = self.new_client()

        # Zero pieces & zero purchase price & None current value
        st1, s1 = client.json(
            "POST",
            "/api/sets",
            {
                "set_code": "ZERO-1",
                "set_name": "Zero Pieces",
                "catalog_part_count": 0,
                "purchase_price": 0.0,
                "current_value": None,
            },
        )
        self.assertEqual(st1, 201)
        self.assertIsNone(s1["cost_per_piece"])
        self.assertIsNone(s1["current_value"])
        self.assertIsNone(s1["profit_loss"])
        self.assertIsNone(s1["profit_loss_pct"])
        self.assertEqual(s1["eol_status"], "")

        # Zero purchase price with positive current value: profit_loss defined, pct is None (no div/0)
        st2, s2 = client.json(
            "POST",
            "/api/sets",
            {
                "set_code": "ZERO-2",
                "set_name": "Gift Set",
                "catalog_part_count": 200,
                "purchase_price": 0.0,
                "current_value": 120.0,
                "eol_status": "active",
            },
        )
        self.assertEqual(st2, 201)
        self.assertEqual(s2["cost_per_piece"], 0.0)
        self.assertEqual(s2["profit_loss"], 120.0)
        self.assertIsNone(s2["profit_loss_pct"])
        self.assertEqual(s2["eol_status"], "active")

    def test_validation_rejects_invalid_current_value_and_eol(self) -> None:
        client = self.new_client()

        for bad_val in (-1, -0.01, "abc", True):
            st, err = client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": f"BAD-{bad_val}",
                    "set_name": "Bad Val",
                    "current_value": bad_val,
                },
            )
            self.assertEqual(st, 400, f"Expected 400 for current_value={bad_val!r}, got {err}")

        st_eol, _ = client.json(
            "POST",
            "/api/sets",
            {
                "set_code": "BAD-EOL",
                "set_name": "Bad EOL",
                "eol_status": "discontinued_forever",
            },
        )
        self.assertEqual(st_eol, 400)

        # Create valid set then verify PUT rejects invalid values
        st_ok, _ = client.json("POST", "/api/sets", {"set_code": "VAL-1", "set_name": "Valid"})
        self.assertEqual(st_ok, 201)

        for bad_val in (-10, "not-a-number", False):
            st, _ = client.json("PUT", "/api/sets/VAL-1", {"current_value": bad_val})
            self.assertEqual(st, 400)

        st_put_eol, _ = client.json("PUT", "/api/sets/VAL-1", {"eol_status": "invalid_state"})
        self.assertEqual(st_put_eol, 400)

    def test_settings_base_currency_validation(self) -> None:
        client = self.new_client()

        for cur in ("TRY", "USD", "EUR", "GBP"):
            st, res = client.json("PUT", "/api/settings", {"base_currency": cur})
            self.assertEqual(st, 200)
            self.assertEqual(res["base_currency"], cur)

        # Lowercase accepted & normalized
        st_lc, res_lc = client.json("PUT", "/api/settings", {"base_currency": "eur"})
        self.assertEqual(st_lc, 200)
        self.assertEqual(res_lc["base_currency"], "EUR")

        st_bad, _ = client.json("PUT", "/api/settings", {"base_currency": "XYZ"})
        self.assertEqual(st_bad, 400)


class ExchangeRatesCachingTest(_BaseC1ServerTestCase):
    """Tests for 6-hour DB caching, force refresh, invalid base, and offline fallback."""

    def test_db_caching_ttl_and_force_refresh(self) -> None:
        calls: list[str] = []

        def fake_fetcher(base: str) -> dict[str, Any]:
            calls.append(base)
            seq = len(calls)
            return {
                "base": base,
                "date": "2026-12-25",
                "source": "frankfurter",
                "rates": {"USD": 0.03 * seq, "EUR": 0.025 * seq, "GBP": 0.02 * seq},
            }

        with db.connection_scope(self.db_path) as conn:
            first = db.get_exchange_rates_cached(
                conn, base_currency="TRY", fetcher=fake_fetcher
            )
            self.assertFalse(first["cached"])
            self.assertFalse(first["stale"])
            self.assertFalse(first["offline_fallback"])
            self.assertEqual(first["rates"]["TRY"], 1.0)
            self.assertAlmostEqual(first["rates"]["USD"], 0.03)
            self.assertEqual(calls, ["TRY"])

            # Second call within 6h TTL returns cache without invoking fetcher
            second = db.get_exchange_rates_cached(
                conn, base_currency="TRY", fetcher=fake_fetcher
            )
            self.assertTrue(second["cached"])
            self.assertFalse(second["stale"])
            self.assertAlmostEqual(second["rates"]["USD"], 0.03)
            self.assertEqual(calls, ["TRY"])

            # force_refresh bypasses fresh cache and updates DB
            refreshed = db.get_exchange_rates_cached(
                conn, base_currency="TRY", force_refresh=True, fetcher=fake_fetcher
            )
            self.assertFalse(refreshed["cached"])
            self.assertFalse(refreshed["stale"])
            self.assertAlmostEqual(refreshed["rates"]["USD"], 0.06)
            self.assertEqual(calls, ["TRY", "TRY"])

            # Expired cache (>6h) triggers a fresh fetch
            old_ts = (
                datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=7)
            ).isoformat()
            conn.execute(
                "UPDATE exchange_rates_cache SET fetched_at = ? WHERE base_currency = 'TRY'",
                (old_ts,),
            )
            conn.commit()
            expired_res = db.get_exchange_rates_cached(
                conn, base_currency="TRY", fetcher=fake_fetcher
            )
            self.assertFalse(expired_res["cached"])
            self.assertAlmostEqual(expired_res["rates"]["USD"], 0.09)
            self.assertEqual(calls, ["TRY", "TRY", "TRY"])

    def test_offline_fallback_with_and_without_cache(self) -> None:
        def failing_fetcher(base: str) -> dict[str, Any]:
            raise RuntimeError(f"Network unreachable for {base}")

        with db.connection_scope(self.db_path) as conn:
            # No cache exists -> {base: 1.0}, stale=True, offline_fallback=True
            empty_res = db.get_exchange_rates_cached(
                conn, base_currency="USD", fetcher=failing_fetcher
            )
            self.assertFalse(empty_res["cached"])
            self.assertTrue(empty_res["stale"])
            self.assertTrue(empty_res["offline_fallback"])
            self.assertEqual(empty_res["rates"], {"USD": 1.0})

            # Seed cache for EUR then force failure -> stale=True, cached=True
            seeded = db.get_exchange_rates_cached(
                conn,
                base_currency="EUR",
                fetcher=lambda base: {
                    "base": base,
                    "source": "frankfurter",
                    "rates": {"TRY": 40.0, "USD": 1.1, "GBP": 0.85},
                },
            )
            self.assertFalse(seeded["cached"])

            stale_res = db.get_exchange_rates_cached(
                conn, base_currency="EUR", force_refresh=True, fetcher=failing_fetcher
            )
            self.assertTrue(stale_res["cached"])
            self.assertTrue(stale_res["stale"])
            self.assertFalse(stale_res["offline_fallback"])
            self.assertAlmostEqual(stale_res["rates"]["TRY"], 40.0)
            self.assertAlmostEqual(stale_res["rates"]["USD"], 1.1)

    def test_http_currency_rates_endpoint_refresh_default_and_validation(self) -> None:
        client = self.new_client()

        # Invalid base returns 400
        st_bad, _ = client.json("GET", "/api/currency/rates?base=XYZ")
        self.assertEqual(st_bad, 400)

        # Configure warehouse base_currency to EUR
        st_set, _ = client.json("PUT", "/api/settings", {"base_currency": "EUR"})
        self.assertEqual(st_set, 200)

        call_count = 0

        def mock_fetch(base: str) -> dict[str, Any]:
            nonlocal call_count
            call_count += 1
            return {
                "base": base,
                "date": "2026-12-25",
                "source": "frankfurter",
                "rates": {"TRY": 40.0 + call_count, "USD": 1.1, "GBP": 0.85},
            }

        with mock.patch.object(integrations, "fetch_exchange_rates", side_effect=mock_fetch):
            # Missing ?base= defaults to warehouse base_currency (EUR)
            st1, r1 = client.json("GET", "/api/currency/rates")
            self.assertEqual(st1, 200)
            self.assertEqual(r1["base"], "EUR")
            self.assertFalse(r1["cached"])
            self.assertAlmostEqual(r1["rates"]["TRY"], 41.0)
            self.assertEqual(call_count, 1)

            # Cached repeat
            st2, r2 = client.json("GET", "/api/currency/rates?base=EUR")
            self.assertEqual(st2, 200)
            self.assertTrue(r2["cached"])
            self.assertAlmostEqual(r2["rates"]["TRY"], 41.0)
            self.assertEqual(call_count, 1)

            # refresh=1 bypasses cache and updates DB
            st3, r3 = client.json("GET", "/api/currency/rates?base=EUR&refresh=1")
            self.assertEqual(st3, 200)
            self.assertFalse(r3["cached"])
            self.assertAlmostEqual(r3["rates"]["TRY"], 42.0)
            self.assertEqual(call_count, 2)


class PortfolioConversionAndIsolationTest(_BaseC1ServerTestCase):
    """Tests for multi-currency conversion direction, aggregations, and warehouse isolation."""

    def test_multi_currency_frankfurter_conversion_and_metrics(self) -> None:
        client = self.new_client()
        self.assertEqual(client.json("PUT", "/api/settings", {"base_currency": "TRY"})[0], 200)

        # Frankfurter format for base=TRY:
        # 1 TRY = 0.025 USD  => 1 USD = 40 TRY  => amount_in_TRY = amount_in_USD / 0.025
        # 1 TRY = 0.02 EUR   => 1 EUR = 50 TRY  => amount_in_TRY = amount_in_EUR / 0.02
        # 1 TRY = 0.02 GBP   => 1 GBP = 50 TRY  => amount_in_TRY = amount_in_GBP / 0.02
        def mock_fetch(base: str) -> dict[str, Any]:
            if base == "TRY":
                return {
                    "base": "TRY",
                    "date": "2026-12-25",
                    "source": "frankfurter",
                    "rates": {"USD": 0.025, "EUR": 0.02, "GBP": 0.02},
                }
            if base == "EUR":
                return {
                    "base": "EUR",
                    "date": "2026-12-25",
                    "source": "frankfurter",
                    "rates": {"TRY": 50.0, "USD": 1.25, "GBP": 1.0},
                }
            return {"base": base, "source": "frankfurter", "rates": {base: 1.0}}

        # Set A: 100 USD cost, 150 USD current, 400 pieces -> 4000 TRY cost, 6000 TRY value
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "S-USD",
                    "set_name": "USD Set",
                    "purchase_price": 100.0,
                    "currency": "USD",
                    "current_value": 150.0,
                    "catalog_part_count": 400,
                    "eol_status": "active",
                },
            )[0],
            201,
        )
        # Set B: 20 EUR cost, None current, 100 pieces -> 1000 TRY cost, unvalued
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "S-EUR",
                    "set_name": "EUR Set",
                    "purchase_price": 20.0,
                    "currency": "EUR",
                    "current_value": None,
                    "catalog_part_count": 100,
                    "eol_status": "retiring_soon",
                },
            )[0],
            201,
        )
        # Set C: 10 GBP cost, 12 GBP current, 500 pieces -> 500 TRY cost, 600 TRY value
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "S-GBP",
                    "set_name": "GBP Set",
                    "purchase_price": 10.0,
                    "currency": "GBP",
                    "current_value": 12.0,
                    "catalog_part_count": 500,
                    "eol_status": "retired",
                },
            )[0],
            201,
        )
        # Set D: 500 JPY (unknown rate -> unconverted_currencies)
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "S-JPY",
                    "set_name": "JPY Set",
                    "purchase_price": 500.0,
                    "currency": "JPY",
                    "current_value": 600.0,
                    "catalog_part_count": 50,
                    "eol_status": "rumored",
                },
            )[0],
            201,
        )
        # Part: 25 USD -> 1000 TRY
        self.assertEqual(
            client.json(
                "POST",
                "/api/parts",
                {
                    "part_name": "Brick 2x4",
                    "quantity": 10,
                    "purchase_price": 25.0,
                    "currency": "USD",
                },
            )[0],
            201,
        )

        with mock.patch.object(integrations, "fetch_exchange_rates", side_effect=mock_fetch):
            st, pf = client.json("GET", "/api/portfolio")
            self.assertEqual(st, 200)
            self.assertEqual(pf["base_currency"], "TRY")
            # Total purchase cost: 4000 + 1000 + 500 = 5500 TRY (JPY unconverted)
            self.assertAlmostEqual(pf["total_purchase_cost"], 5500.0, places=2)
            # Total current value: 6000 + 600 = 6600 TRY
            self.assertAlmostEqual(pf["total_current_value"], 6600.0, places=2)
            # Profit/loss calculated across valued sets WITH cost (Set A + Set C):
            # valued_current=6600, valued_purchase=4000+500=4500 -> +2100 (+46.67%)
            self.assertAlmostEqual(pf["total_profit_loss"], 2100.0, places=2)
            self.assertAlmostEqual(pf["total_profit_loss_pct"], 46.67, places=2)
            self.assertEqual(pf["sets_total_count"], 4)
            self.assertEqual(pf["sets_valued_count"], 2)
            self.assertAlmostEqual(pf["parts_cost_total"], 1000.0, places=2)
            # avg_price_per_piece: 5500 / (400 + 100 + 500) = 5.5
            self.assertAlmostEqual(pf["avg_price_per_piece"], 5.5, places=4)
            self.assertEqual(pf["eol_counts"]["active"], 1)
            self.assertEqual(pf["eol_counts"]["retiring_soon"], 1)
            self.assertEqual(pf["eol_counts"]["retired"], 1)
            self.assertEqual(pf["eol_counts"]["rumored"], 1)
            self.assertEqual(pf["unconverted_currencies"], ["JPY"])

            # Switch warehouse base_currency to EUR -> totals convert using EUR base rates
            self.assertEqual(
                client.json("PUT", "/api/settings", {"base_currency": "EUR"})[0], 200
            )
            st_eur, pf_eur = client.json("GET", "/api/portfolio")
            self.assertEqual(st_eur, 200)
            self.assertEqual(pf_eur["base_currency"], "EUR")
            # Costs in EUR: Set A=100/1.25=80, Set B=20, Set C=10/1=10 -> total 110 EUR
            self.assertAlmostEqual(pf_eur["total_purchase_cost"], 110.0, places=2)
            # Values in EUR: Set A=150/1.25=120, Set C=12 -> total 132 EUR
            self.assertAlmostEqual(pf_eur["total_current_value"], 132.0, places=2)
            # Profit/loss (A + C): 132 - (80 + 10) = 42 EUR (+46.67%)
            self.assertAlmostEqual(pf_eur["total_profit_loss"], 42.0, places=2)
            self.assertAlmostEqual(pf_eur["total_profit_loss_pct"], 46.67, places=2)
            # Parts: 25 USD / 1.25 = 20 EUR
            self.assertAlmostEqual(pf_eur["parts_cost_total"], 20.0, places=2)
            self.assertEqual(pf_eur["unconverted_currencies"], ["JPY"])

    def test_portfolio_warehouse_isolation(self) -> None:
        owner = self.new_client()
        self.assertEqual(owner.register("pfowner", "OwnerPass1!")[0], 201)

        # Warehouse 1: 1 set (1000 USD) + 1 part (200 USD)
        self.assertEqual(
            owner.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "WH1-S",
                    "set_name": "WH1 Set",
                    "purchase_price": 1000.0,
                    "currency": "USD",
                    "current_value": 1500.0,
                },
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "POST",
                "/api/parts",
                {
                    "part_name": "WH1 Part",
                    "quantity": 1,
                    "purchase_price": 200.0,
                    "currency": "USD",
                },
            )[0],
            201,
        )

        # Create Warehouse 2 and switch to it
        st_w2, w2 = owner.json("POST", "/api/warehouses", {"name": "Second Warehouse"})
        self.assertEqual(st_w2, 201)
        w2_id = w2["warehouse"]["id"] if "warehouse" in w2 else w2["id"]
        self.assertEqual(owner.json("POST", f"/api/warehouses/{w2_id}/switch", {})[0], 200)

        # Warehouse 2: 1 set (5000 USD) + 1 part (800 USD)
        self.assertEqual(
            owner.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "WH2-S",
                    "set_name": "WH2 Set",
                    "purchase_price": 5000.0,
                    "currency": "USD",
                    "current_value": 5500.0,
                },
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "POST",
                "/api/parts",
                {
                    "part_name": "WH2 Part",
                    "quantity": 1,
                    "purchase_price": 800.0,
                    "currency": "USD",
                },
            )[0],
            201,
        )

        mock_rates = lambda base: {"base": base, "source": "frankfurter", "rates": {base: 1.0}}
        with mock.patch.object(integrations, "fetch_exchange_rates", side_effect=mock_rates):
            st2, pf2 = owner.json("GET", "/api/portfolio")
            self.assertEqual(st2, 200)
            self.assertEqual(pf2["sets_total_count"], 1)
            self.assertAlmostEqual(pf2["total_purchase_cost"], 5000.0)
            self.assertAlmostEqual(pf2["total_current_value"], 5500.0)
            self.assertAlmostEqual(pf2["parts_cost_total"], 800.0)

            self.assertEqual(owner.json("POST", "/api/warehouses/1/switch", {})[0], 200)
            st1, pf1 = owner.json("GET", "/api/portfolio")
            self.assertEqual(st1, 200)
            self.assertEqual(pf1["sets_total_count"], 1)
            self.assertAlmostEqual(pf1["total_purchase_cost"], 1000.0)
            self.assertAlmostEqual(pf1["total_current_value"], 1500.0)
            self.assertAlmostEqual(pf1["parts_cost_total"], 200.0)


class PortfolioRbacMaskingTest(_BaseC1ServerTestCase):
    """Tests that view_prices_invoices=False enforces 403 on portfolio and masks set valuations."""

    def test_restricted_editor_cannot_read_portfolio_or_modify_current_value(self) -> None:
        owner = self.new_client()
        self.assertEqual(owner.register("rbacowner", "OwnerPass1!")[0], 201)

        # Owner creates set with price & current_value
        st_set, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "RBAC-1",
                "set_name": "Secret Value Set",
                "catalog_part_count": 500,
                "purchase_price": 1000.0,
                "currency": "TRY",
                "current_value": 1800.0,
                "eol_status": "active",
            },
        )
        self.assertEqual(st_set, 201)

        # Register editor and add to Warehouse 1 with view_prices_invoices=False
        self.assertEqual(
            owner.json("PUT", "/api/settings", {"allow_public_registration": True})[0], 200
        )
        editor = self.new_client()
        self.assertEqual(editor.register("rbaceditor", "EditorPass1!")[0], 201)
        self.assertEqual(
            owner.json(
                "POST",
                "/api/warehouses/1/members",
                {"username": "rbaceditor", "role": "editor"},
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "PUT",
                "/api/warehouses/1/permissions",
                {"editor": {"view_prices_invoices": False}},
            )[0],
            200,
        )
        # Switch editor to Warehouse 1 (upon register they start in their own personal warehouse)
        self.assertEqual(editor.json("POST", "/api/warehouses/1/switch", {})[0], 200)

        # 1. GET /api/portfolio -> 403
        st_pf, _ = editor.json("GET", "/api/portfolio")
        self.assertEqual(st_pf, 403)

        # 2. GET /api/sets and GET /api/sets/RBAC-1 mask all valuation metrics
        st_list, listed = editor.json("GET", "/api/sets")
        self.assertEqual(st_list, 200)
        item_list = next(s for s in listed["items"] if s["set_code"] == "RBAC-1")
        for field in ("current_value", "cost_per_piece", "profit_loss", "profit_loss_pct"):
            self.assertIsNone(item_list[field], f"Expected {field} masked in GET /api/sets")

        st_det, detail_resp = editor.json("GET", "/api/sets/RBAC-1")
        self.assertEqual(st_det, 200)
        detail = detail_resp["set"]
        for field in ("current_value", "cost_per_piece", "profit_loss", "profit_loss_pct"):
            self.assertIsNone(detail[field], f"Expected {field} masked in GET /api/sets/<id>")

        # 3. POST /api/sets by restricted editor ignores current_value (stored as None) and masks response
        st_post, post_res = editor.json(
            "POST",
            "/api/sets",
            {
                "set_code": "RBAC-2",
                "set_name": "Editor Created Set",
                "catalog_part_count": 100,
                "purchase_price": 999.0,
                "current_value": 2500.0,
                "eol_status": "rumored",
            },
        )
        self.assertEqual(st_post, 201)
        for field in ("current_value", "cost_per_piece", "profit_loss", "profit_loss_pct"):
            self.assertIsNone(post_res[field])
        self.assertEqual(post_res["eol_status"], "rumored")

        st_owner_get2, owner_s2_resp = owner.json("GET", "/api/sets/RBAC-2")
        self.assertEqual(st_owner_get2, 200)
        owner_s2 = owner_s2_resp["set"]
        self.assertIsNone(owner_s2["current_value"])
        self.assertIsNone(owner_s2["purchase_price"])
        self.assertEqual(owner_s2["eol_status"], "rumored")

        # 4. PUT /api/sets/RBAC-1 by restricted editor preserves existing current_value while updating eol_status
        st_put, put_res = editor.json(
            "PUT",
            "/api/sets/RBAC-1",
            {
                "current_value": None,
                "eol_status": "retiring_soon",
            },
        )
        self.assertEqual(st_put, 200)
        for field in ("current_value", "cost_per_piece", "profit_loss", "profit_loss_pct"):
            self.assertIsNone(put_res[field])
        self.assertEqual(put_res["eol_status"], "retiring_soon")

        # Verify owner still sees preserved current_value and updated eol_status
        st_owner_get1, owner_s1_resp = owner.json("GET", "/api/sets/RBAC-1")
        self.assertEqual(st_owner_get1, 200)
        owner_s1 = owner_s1_resp["set"]
        self.assertEqual(owner_s1["current_value"], 1800.0)
        self.assertEqual(owner_s1["profit_loss"], 800.0)
        self.assertEqual(owner_s1["profit_loss_pct"], 80.0)
        self.assertEqual(owner_s1["eol_status"], "retiring_soon")


_SAMPLE_TCMB_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<Tarih_Date Tarih="25.12.2026" Date="12/25/2026" Bulten_No="2026/248">
    <Currency CrossOrder="0" Kod="USD" CurrencyCode="USD">
        <Unit>1</Unit>
        <ForexBuying>39.9000</ForexBuying>
        <ForexSelling>40.0000</ForexSelling>
        <BanknoteSelling>40.1000</BanknoteSelling>
    </Currency>
    <Currency CrossOrder="9" Kod="EUR" CurrencyCode="EUR">
        <Unit>1</Unit>
        <ForexBuying>49.8000</ForexBuying>
        <ForexSelling></ForexSelling>
        <BanknoteSelling>50.2000</BanknoteSelling>
    </Currency>
    <Currency CrossOrder="10" Kod="GBP" CurrencyCode="GBP">
        <Unit>1</Unit>
        <ForexBuying></ForexBuying>
        <ForexSelling></ForexSelling>
        <BanknoteSelling>50.0000</BanknoteSelling>
    </Currency>
    <Currency CrossOrder="11" Kod="JPY" CurrencyCode="JPY">
        <Unit>100</Unit>
        <ForexBuying>24.9000</ForexBuying>
        <ForexSelling>25.0000</ForexSelling>
        <BanknoteSelling>25.1000</BanknoteSelling>
    </Currency>
</Tarih_Date>
"""


class TcmbXmlParserTest(unittest.TestCase):
    """Deterministic unit tests for integrations.parse_tcmb_xml_rates."""

    def test_parse_tcmb_xml_try_base_unit_100_and_fallbacks(self) -> None:
        parsed = integrations.parse_tcmb_xml_rates(_SAMPLE_TCMB_XML, base_currency="TRY")
        self.assertEqual(parsed["base"], "TRY")
        self.assertEqual(parsed["source"], "tcmb")
        self.assertEqual(parsed["date"], "2026-12-25")

        rates = parsed["rates"]
        self.assertEqual(rates["TRY"], 1.0)
        # USD: ForexSelling=40.0, Unit=1 -> tpu=40.0 -> 1/40.0 = 0.025
        self.assertEqual(rates["USD"], round(1.0 / 40.0, 8))
        # EUR: ForexSelling empty -> falls back to ForexBuying=49.8
        self.assertEqual(rates["EUR"], round(1.0 / 49.8, 8))
        # GBP: ForexSelling & ForexBuying empty -> falls back to BanknoteSelling=50.0
        self.assertEqual(rates["GBP"], round(1.0 / 50.0, 8))
        # JPY: Unit=100, ForexSelling=25.0 -> tpu=0.25 -> 1/0.25 = 4.0
        self.assertEqual(rates["JPY"], round(1.0 / (25.0 / 100.0), 8))

    def test_parse_tcmb_xml_cross_rate_eur_and_turkish_date(self) -> None:
        xml_tarih_only = b"""<?xml version="1.0" encoding="UTF-8"?>
        <Tarih_Date Tarih="25.12.2026">
            <Currency Kod="USD" CurrencyCode="USD">
                <Unit>1</Unit>
                <ForexSelling>40.0</ForexSelling>
            </Currency>
            <Currency Kod="EUR" CurrencyCode="EUR">
                <Unit>1</Unit>
                <ForexSelling>50.0</ForexSelling>
            </Currency>
        </Tarih_Date>
        """
        parsed = integrations.parse_tcmb_xml_rates(xml_tarih_only, base_currency="EUR")
        self.assertEqual(parsed["base"], "EUR")
        self.assertEqual(parsed["source"], "tcmb")
        self.assertEqual(parsed["date"], "2026-12-25")
        self.assertEqual(parsed["rates"]["EUR"], 1.0)
        self.assertEqual(parsed["rates"]["TRY"], round(50.0 / 1.0, 8))
        self.assertEqual(parsed["rates"]["USD"], round(50.0 / 40.0, 8))

    def test_parse_tcmb_xml_error_cases(self) -> None:
        # Missing base currency in TCMB XML raises RuntimeError
        xml_no_gbp = b"""<?xml version="1.0" encoding="UTF-8"?>
        <Tarih_Date Date="12/25/2026">
            <Currency CurrencyCode="USD"><Unit>1</Unit><ForexSelling>40.0</ForexSelling></Currency>
        </Tarih_Date>
        """
        with self.assertRaises(RuntimeError):
            integrations.parse_tcmb_xml_rates(xml_no_gbp, base_currency="GBP")

        # Oversized payload (> 512 KB) raises ValueError
        oversized = b"<Tarih_Date>" + (b"x" * (512 * 1024 + 1)) + b"</Tarih_Date>"
        with self.assertRaises(ValueError):
            integrations.parse_tcmb_xml_rates(oversized, base_currency="TRY")

        # Malformed XML raises ValueError
        with self.assertRaises(ValueError):
            integrations.parse_tcmb_xml_rates(b"<Tarih_Date><broken>", base_currency="TRY")


class CurrencyProvidersAndManualRatesTest(_BaseC1ServerTestCase):
    """Tests for C1.5 provider switching, cache isolation, manual rates, and /api/currency/rates."""

    def test_settings_provider_switching_and_validation(self) -> None:
        client = self.new_client()

        for prov in ("tcmb", "manual", "frankfurter"):
            st, res = client.json("PUT", "/api/settings", {"exchange_rate_provider": prov})
            self.assertEqual(st, 200)
            self.assertEqual(res["exchange_rate_provider"], prov)

            st_get, got = client.json("GET", "/api/settings")
            self.assertEqual(st_get, 200)
            self.assertEqual(got["exchange_rate_provider"], prov)

        for bad_prov in ("ecb", "invalid", "openexchangerates"):
            st_bad, _ = client.json("PUT", "/api/settings", {"exchange_rate_provider": bad_prov})
            self.assertEqual(st_bad, 400, f"Expected 400 for provider={bad_prov!r}")

    def test_exchange_rates_cache_isolation_frankfurter_and_tcmb(self) -> None:
        def ff_fetcher(base: str) -> dict[str, Any]:
            return {
                "base": base,
                "date": "2026-12-25",
                "source": "frankfurter",
                "rates": {"USD": 0.025, "EUR": 0.02},
            }

        def tcmb_fetcher(base: str) -> dict[str, Any]:
            return {
                "base": base,
                "date": "2026-12-25",
                "source": "tcmb",
                "rates": {"USD": 0.024, "EUR": 0.019},
            }

        with db.connection_scope(self.db_path) as conn:
            ff = db.get_exchange_rates_cached(
                conn, base_currency="TRY", provider="frankfurter", fetcher=ff_fetcher
            )
            tcmb = db.get_exchange_rates_cached(
                conn, base_currency="TRY", provider="tcmb", fetcher=tcmb_fetcher
            )
            self.assertEqual(ff["provider"], "frankfurter")
            self.assertEqual(tcmb["provider"], "tcmb")

            rows = conn.execute(
                "SELECT base_currency, source, rates_json FROM exchange_rates_cache ORDER BY base_currency"
            ).fetchall()
            keys = {row["base_currency"]: row for row in rows}
            self.assertIn("TRY", keys)
            self.assertIn("tcmb:TRY", keys)
            self.assertEqual(keys["TRY"]["source"], "frankfurter")
            self.assertEqual(keys["tcmb:TRY"]["source"], "tcmb")
            self.assertAlmostEqual(json.loads(keys["TRY"]["rates_json"])["USD"], 0.025)
            self.assertAlmostEqual(json.loads(keys["tcmb:TRY"]["rates_json"])["USD"], 0.024)

    def test_manual_rates_validation_and_clearing(self) -> None:
        client = self.new_client()

        for bad_rates in (
            {"USD": 0},
            {"USD": -10},
            {"USD": "abc"},
            {"USD": True},
            {"USD": False},
            {"XYZ": 0.25},
            {"ZZZ": 1.0},
        ):
            st_bad, _ = client.json("PUT", "/api/settings", {"manual_exchange_rates": bad_rates})
            self.assertEqual(st_bad, 400, f"Expected 400 for manual_exchange_rates={bad_rates!r}")

        # Set valid rates
        st_ok, res_ok = client.json(
            "PUT",
            "/api/settings",
            {"manual_exchange_rates": {"USD": 40.0, "EUR": 50.0}},
        )
        self.assertEqual(st_ok, 200)
        self.assertEqual(res_ok["manual_exchange_rates"]["USD"], 40.0)
        self.assertEqual(res_ok["manual_exchange_rates"]["EUR"], 50.0)

        # Clear USD via None and EUR via ""
        st_clr, res_clr = client.json(
            "PUT",
            "/api/settings",
            {"manual_exchange_rates": {"USD": None, "EUR": ""}},
        )
        self.assertEqual(st_clr, 200)
        self.assertNotIn("USD", res_clr["manual_exchange_rates"])
        self.assertNotIn("EUR", res_clr["manual_exchange_rates"])

    def test_manual_mode_zero_http_and_exact_portfolio_valuation(self) -> None:
        client = self.new_client()

        # Unit check: fetcher must never be called in manual mode
        def forbidden_fetcher(base: str) -> dict[str, Any]:
            raise AssertionError(f"fetcher must not be called in manual mode (base={base})")

        with db.connection_scope(self.db_path) as conn:
            res = db.get_exchange_rates_cached(
                conn,
                base_currency="TRY",
                provider="manual",
                manual_rates={"USD": 40.0, "EUR": 50.0},
                fetcher=forbidden_fetcher,
            )
            self.assertEqual(res["source"], "manual")
            self.assertEqual(res["provider"], "manual")
            self.assertFalse(res["cached"])
            self.assertFalse(res["stale"])
            self.assertFalse(res["offline_fallback"])
            self.assertEqual(res["rates"]["TRY"], 1.0)
            self.assertAlmostEqual(res["rates"]["USD"], 1.0 / 40.0)
            self.assertAlmostEqual(res["rates"]["EUR"], 1.0 / 50.0)

        # API check: configure manual provider & rates, create sets, verify /api/portfolio
        self.assertEqual(
            client.json(
                "PUT",
                "/api/settings",
                {
                    "base_currency": "TRY",
                    "exchange_rate_provider": "manual",
                    "manual_exchange_rates": {"USD": 40.0, "EUR": 50.0},
                },
            )[0],
            200,
        )
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "MAN-USD",
                    "set_name": "Manual USD Set",
                    "purchase_price": 100.0,
                    "currency": "USD",
                    "current_value": 120.0,
                    "catalog_part_count": 400,
                },
            )[0],
            201,
        )
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "MAN-EUR",
                    "set_name": "Manual EUR Set",
                    "purchase_price": 20.0,
                    "currency": "EUR",
                    "current_value": 30.0,
                    "catalog_part_count": 100,
                },
            )[0],
            201,
        )

        with mock.patch.object(
            integrations,
            "fetch_exchange_rates",
            side_effect=AssertionError("fetch_exchange_rates must not be called in manual mode"),
        ):
            st_pf, pf = client.json("GET", "/api/portfolio")
            self.assertEqual(st_pf, 200)
            # Cost: 100*40 + 20*50 = 4000 + 1000 = 5000 TRY
            self.assertAlmostEqual(pf["total_purchase_cost"], 5000.0, places=2)
            # Value: 120*40 + 30*50 = 4800 + 1500 = 6300 TRY
            self.assertAlmostEqual(pf["total_current_value"], 6300.0, places=2)
            self.assertAlmostEqual(pf["total_profit_loss"], 1300.0, places=2)
            self.assertEqual(pf["rates_meta"]["provider"], "manual")
            self.assertAlmostEqual(pf["rates_meta"]["rates"]["USD"], 1.0 / 40.0)
            self.assertAlmostEqual(pf["rates_meta"]["rates"]["EUR"], 1.0 / 50.0)

    def test_http_currency_rates_provider_query_param(self) -> None:
        client = self.new_client()

        # Invalid provider query param -> 400
        st_bad, _ = client.json("GET", "/api/currency/rates?provider=invalid")
        self.assertEqual(st_bad, 400)

        # ?provider=tcmb uses mocked fetch_exchange_rates
        def mock_tcmb(base: str, provider: str = "frankfurter") -> dict[str, Any]:
            self.assertEqual(provider, "tcmb")
            return {
                "base": base,
                "date": "2026-12-25",
                "source": "tcmb",
                "rates": {"USD": 0.025, "EUR": 0.02},
            }

        with mock.patch.object(integrations, "fetch_exchange_rates", side_effect=mock_tcmb):
            st_tcmb, r_tcmb = client.json("GET", "/api/currency/rates?base=TRY&provider=tcmb")
            self.assertEqual(st_tcmb, 200)
            self.assertEqual(r_tcmb["provider"], "tcmb")
            self.assertEqual(r_tcmb["source"], "tcmb")
            self.assertAlmostEqual(r_tcmb["rates"]["USD"], 0.025)
            self.assertAlmostEqual(r_tcmb["rates"]["EUR"], 0.02)

        # ?provider=manual returns warehouse manual rates with zero external HTTP calls
        self.assertEqual(
            client.json(
                "PUT",
                "/api/settings",
                {"manual_exchange_rates": {"USD": 40.0, "GBP": 50.0}},
            )[0],
            200,
        )
        with mock.patch.object(
            integrations,
            "fetch_exchange_rates",
            side_effect=AssertionError("fetch_exchange_rates must not be called for provider=manual"),
        ):
            st_man, r_man = client.json("GET", "/api/currency/rates?base=TRY&provider=manual")
            self.assertEqual(st_man, 200)
            self.assertEqual(r_man["provider"], "manual")
            self.assertEqual(r_man["source"], "manual")
            self.assertAlmostEqual(r_man["rates"]["USD"], 1.0 / 40.0)
            self.assertAlmostEqual(r_man["rates"]["GBP"], 1.0 / 50.0)


class UniversalCurrenciesC16Test(_BaseC1ServerTestCase):
    """Tests for C1.6 universal ISO 4217 currencies, active_currencies CRUD, and direct cross-rate conversion."""

    def test_active_currencies_crud_dedup_and_validation(self) -> None:
        client = self.new_client()

        # Default active currencies include the core 4
        st_init, init_settings = client.json("GET", "/api/settings")
        self.assertEqual(st_init, 200)
        self.assertEqual(init_settings["active_currencies"], ["USD", "EUR", "GBP", "TRY"])

        # Add CAD, JPY, PLN (including lowercase + duplicates) -> normalized & deduplicated preserving order
        st_add, added = client.json(
            "PUT",
            "/api/settings",
            {"active_currencies": ["TRY", "usd", "CAD", "CAD", "jpy", "PLN", "USD"]},
        )
        self.assertEqual(st_add, 200)
        self.assertEqual(added["active_currencies"], ["TRY", "USD", "CAD", "JPY", "PLN"])

        # Remove JPY & PLN
        st_rem, removed = client.json(
            "PUT",
            "/api/settings",
            {"active_currencies": ["TRY", "USD", "CAD"]},
        )
        self.assertEqual(st_rem, 200)
        self.assertEqual(removed["active_currencies"], ["TRY", "USD", "CAD"])

        # Reject invalid code, mixed list with invalid code, empty list, and >30 items
        too_many = sorted(list(db.VALID_ISO_CURRENCIES))[:31]
        for bad_list in (
            ["XYZ"],
            ["CAD", "XYZ"],
            [],
            too_many,
        ):
            st_bad, _ = client.json("PUT", "/api/settings", {"active_currencies": bad_list})
            self.assertEqual(st_bad, 400, f"Expected 400 for active_currencies={bad_list!r}")

        # Verify persisted state was not corrupted by rejected updates
        st_get, after = client.json("GET", "/api/settings")
        self.assertEqual(st_get, 200)
        self.assertEqual(after["active_currencies"], ["TRY", "USD", "CAD"])

    def test_base_currency_auto_sync_with_active_currencies(self) -> None:
        client = self.new_client()

        # Switching base_currency to CAD automatically appends CAD to active_currencies
        st_sw, switched = client.json("PUT", "/api/settings", {"base_currency": "CAD"})
        self.assertEqual(st_sw, 200)
        self.assertEqual(switched["base_currency"], "CAD")
        self.assertIn("CAD", switched["active_currencies"])
        self.assertEqual(switched["active_currencies"], ["USD", "EUR", "GBP", "TRY", "CAD"])

        # Removing current base_currency (CAD) switches base_currency to active_currencies[0]
        st_rm, removed = client.json("PUT", "/api/settings", {"active_currencies": ["EUR", "USD", "JPY"]})
        self.assertEqual(st_rm, 200)
        self.assertEqual(removed["active_currencies"], ["EUR", "USD", "JPY"])
        self.assertEqual(removed["base_currency"], "EUR")

        st_get, persisted = client.json("GET", "/api/settings")
        self.assertEqual(st_get, 200)
        self.assertEqual(persisted["base_currency"], "EUR")
        self.assertEqual(persisted["active_currencies"], ["EUR", "USD", "JPY"])

    def test_direct_usd_base_cross_rate_portfolio_conversion_without_try(self) -> None:
        client = self.new_client()

        self.assertEqual(
            client.json(
                "PUT",
                "/api/settings",
                {
                    "base_currency": "USD",
                    "exchange_rate_provider": "frankfurter",
                },
            )[0],
            200,
        )

        # Seed sets in EUR, GBP, CAD, JPY (none in TRY)
        sets_payload = [
            ("DIR-EUR", "EUR Set", 90.0, "EUR", 108.0),
            ("DIR-GBP", "GBP Set", 80.0, "GBP", 100.0),
            ("DIR-CAD", "CAD Set", 140.0, "CAD", 168.0),
            ("DIR-JPY", "JPY Set", 15000.0, "JPY", 18000.0),
        ]
        for code, name, cost, curr, val in sets_payload:
            st, _ = client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": code,
                    "set_name": name,
                    "purchase_price": cost,
                    "currency": curr,
                    "current_value": val,
                    "catalog_part_count": 100,
                },
            )
            self.assertEqual(st, 201)

        # Mock direct USD-base rates with NO TRY key present
        usd_rates = {"EUR": 0.9, "GBP": 0.8, "CAD": 1.4, "JPY": 150.0}

        def mock_usd_fetch(base: str, provider: str = "frankfurter") -> dict[str, Any]:
            self.assertEqual(base, "USD")
            return {
                "base": "USD",
                "date": "2026-12-25",
                "source": "frankfurter",
                "rates": usd_rates,
            }

        with mock.patch.object(integrations, "fetch_exchange_rates", side_effect=mock_usd_fetch):
            st_pf, pf = client.json("GET", "/api/portfolio")
            self.assertEqual(st_pf, 200)
            self.assertEqual(pf["base_currency"], "USD")
            # Each set cost in USD = 100.0 -> total 400.0
            self.assertAlmostEqual(pf["total_purchase_cost"], 400.0, places=2)
            # EUR: 108/0.9=120, GBP: 100/0.8=125, CAD: 168/1.4=120, JPY: 18000/150=120 -> total 485.0
            self.assertAlmostEqual(pf["total_current_value"], 485.0, places=2)
            self.assertAlmostEqual(pf["total_profit_loss"], 85.0, places=2)
            self.assertNotIn("TRY", pf["rates_meta"]["rates"])
            self.assertAlmostEqual(pf["rates_meta"]["rates"]["CAD"], 1.4)
            self.assertAlmostEqual(pf["rates_meta"]["rates"]["JPY"], 150.0)

    def test_manual_rates_accept_custom_iso_currencies_and_reflect_in_api(self) -> None:
        client = self.new_client()

        st_set, updated = client.json(
            "PUT",
            "/api/settings",
            {
                "base_currency": "TRY",
                "exchange_rate_provider": "manual",
                "manual_exchange_rates": {"CAD": 28.0, "JPY": 0.25},
            },
        )
        self.assertEqual(st_set, 200)
        self.assertEqual(updated["manual_exchange_rates"]["CAD"], 28.0)
        self.assertEqual(updated["manual_exchange_rates"]["JPY"], 0.25)

        st_get, got = client.json("GET", "/api/settings")
        self.assertEqual(st_get, 200)
        self.assertEqual(got["manual_exchange_rates"]["CAD"], 28.0)
        self.assertEqual(got["manual_exchange_rates"]["JPY"], 0.25)

        with mock.patch.object(
            integrations,
            "fetch_exchange_rates",
            side_effect=AssertionError("fetch_exchange_rates must not be called in manual mode"),
        ):
            st_r, rates_res = client.json("GET", "/api/currency/rates")
            self.assertEqual(st_r, 200)
            self.assertEqual(rates_res["provider"], "manual")
            self.assertAlmostEqual(rates_res["rates"]["CAD"], 1.0 / 28.0)
            self.assertAlmostEqual(rates_res["rates"]["JPY"], 1.0 / 0.25)

    def test_currency_rates_base_query_param_validation(self) -> None:
        client = self.new_client()

        # Invalid base currency -> 400
        st_bad, _ = client.json("GET", "/api/currency/rates?base=XYZ")
        self.assertEqual(st_bad, 400)

        # Valid ISO base currency CAD -> 200 with mocked fetch
        def mock_cad_fetch(base: str, provider: str = "frankfurter") -> dict[str, Any]:
            self.assertEqual(base, "CAD")
            return {
                "base": "CAD",
                "date": "2026-12-25",
                "source": "frankfurter",
                "rates": {"USD": 0.72, "EUR": 0.65, "JPY": 108.0},
            }

        with mock.patch.object(integrations, "fetch_exchange_rates", side_effect=mock_cad_fetch):
            st_ok, res = client.json("GET", "/api/currency/rates?base=CAD")
            self.assertEqual(st_ok, 200)
            self.assertEqual(res["base"], "CAD")
            self.assertAlmostEqual(res["rates"]["USD"], 0.72)
            self.assertAlmostEqual(res["rates"]["JPY"], 108.0)


class _MockHttpResponse:
    """Minimal context-manager mock for urllib.request.urlopen responses."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_MockHttpResponse":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def read(self, amt: int = -1) -> bytes:
        if amt is None or amt < 0:
            return self._body
        return self._body[:amt]


class PurchaseRateAndHistoricalVerifyC17Test(_BaseC1ServerTestCase):
    """Tests for C1.7 purchase rate fields, RBAC masking, dual portfolio, caching, and historical verification."""

    def test_purchase_rate_crud_validation_and_clearing_on_sets_and_parts(self) -> None:
        client = self.new_client()

        # Create set with foreign currency and purchase_exchange_rate (base omitted -> defaults to USD)
        st_s, created_set = client.json(
            "POST",
            "/api/sets",
            {
                "set_code": "C17-S1",
                "set_name": "Rate Set",
                "purchase_price": 100.0,
                "currency": "EUR",
                "purchase_exchange_rate": 1.15,
            },
        )
        self.assertEqual(st_s, 201)
        self.assertAlmostEqual(created_set["purchase_exchange_rate"], 1.15)
        self.assertEqual(created_set["purchase_rate_base"], "USD")

        # Create part with comma-decimal string rate
        st_p, created_part = client.json(
            "POST",
            "/api/parts",
            {
                "part_name": "Rate Brick",
                "quantity": 5,
                "purchase_price": 20.0,
                "currency": "EUR",
                "purchase_exchange_rate": "38,25",
            },
        )
        self.assertEqual(st_p, 201)
        part_id = created_part["part_id"]
        self.assertAlmostEqual(created_part["purchase_exchange_rate"], 38.25)
        self.assertEqual(created_part["purchase_rate_base"], "USD")

        # Update set & part with explicit purchase_exchange_rate and lowercase purchase_rate_base
        st_su, updated_set = client.json(
            "PUT",
            "/api/sets/C17-S1",
            {"purchase_exchange_rate": 35.75, "purchase_rate_base": "eur"},
        )
        self.assertEqual(st_su, 200)
        self.assertAlmostEqual(updated_set["purchase_exchange_rate"], 35.75)
        self.assertEqual(updated_set["purchase_rate_base"], "EUR")

        st_pu, updated_part = client.json(
            "PUT",
            f"/api/parts/{part_id}",
            {"purchase_exchange_rate": "40,5", "purchase_rate_base": "try"},
        )
        self.assertEqual(st_pu, 200)
        self.assertAlmostEqual(updated_part["purchase_exchange_rate"], 40.5)
        self.assertEqual(updated_part["purchase_rate_base"], "TRY")

        # Invalid purchase_exchange_rate values -> 400
        for bad_rate in (0, -1.5, "NaN", "Inf", "-Inf", True, False, "abc"):
            st_bad_s, _ = client.json(
                "PUT",
                "/api/sets/C17-S1",
                {"purchase_exchange_rate": bad_rate},
            )
            self.assertEqual(st_bad_s, 400, f"Expected 400 for set purchase_exchange_rate={bad_rate!r}")
            st_bad_p, _ = client.json(
                "PUT",
                f"/api/parts/{part_id}",
                {"purchase_exchange_rate": bad_rate},
            )
            self.assertEqual(st_bad_p, 400, f"Expected 400 for part purchase_exchange_rate={bad_rate!r}")

        # Invalid purchase_rate_base -> 400
        st_bad_base_s, _ = client.json(
            "PUT",
            "/api/sets/C17-S1",
            {"purchase_rate_base": "XYZ"},
        )
        self.assertEqual(st_bad_base_s, 400)
        st_bad_base_p, _ = client.json(
            "PUT",
            f"/api/parts/{part_id}",
            {"purchase_rate_base": "ZZZ"},
        )
        self.assertEqual(st_bad_base_p, 400)

        # Clearing purchase_exchange_rate to None / "" clears purchase_rate_base to ""
        st_clr_s, cleared_set = client.json(
            "PUT",
            "/api/sets/C17-S1",
            {"purchase_exchange_rate": None},
        )
        self.assertEqual(st_clr_s, 200)
        self.assertIsNone(cleared_set["purchase_exchange_rate"])
        self.assertEqual(cleared_set["purchase_rate_base"], "")

        st_clr_p, cleared_part = client.json(
            "PUT",
            f"/api/parts/{part_id}",
            {"purchase_exchange_rate": ""},
        )
        self.assertEqual(st_clr_p, 200)
        self.assertIsNone(cleared_part["purchase_exchange_rate"])
        self.assertEqual(cleared_part["purchase_rate_base"], "")

    def test_purchase_rate_rbac_masking_and_preservation(self) -> None:
        owner = self.new_client()
        self.assertEqual(owner.register("c17owner", "OwnerPass1!")[0], 201)

        st_s, _ = owner.json(
            "POST",
            "/api/sets",
            {
                "set_code": "C17-RBAC-S",
                "set_name": "Secret Rate Set",
                "purchase_price": 100.0,
                "currency": "USD",
                "purchase_exchange_rate": 34.5,
                "purchase_rate_base": "TRY",
            },
        )
        self.assertEqual(st_s, 201)

        st_p, created_part = owner.json(
            "POST",
            "/api/parts",
            {
                "part_name": "Secret Rate Part",
                "quantity": 3,
                "purchase_price": 25.0,
                "currency": "EUR",
                "purchase_exchange_rate": 38.0,
                "purchase_rate_base": "TRY",
            },
        )
        self.assertEqual(st_p, 201)
        part_id = created_part["part_id"]

        self.assertEqual(
            owner.json("PUT", "/api/settings", {"allow_public_registration": True})[0], 200
        )
        editor = self.new_client()
        self.assertEqual(editor.register("c17editor", "EditorPass1!")[0], 201)
        self.assertEqual(
            owner.json(
                "POST",
                "/api/warehouses/1/members",
                {"username": "c17editor", "role": "editor"},
            )[0],
            201,
        )
        self.assertEqual(
            owner.json(
                "PUT",
                "/api/warehouses/1/permissions",
                {"editor": {"view_prices_invoices": False}},
            )[0],
            200,
        )
        self.assertEqual(editor.json("POST", "/api/warehouses/1/switch", {})[0], 200)

        # Read masking on sets list, set detail, and parts list
        st_sl, sets_list = editor.json("GET", "/api/sets")
        self.assertEqual(st_sl, 200)
        masked_set_item = next(s for s in sets_list["items"] if s["set_code"] == "C17-RBAC-S")
        self.assertIsNone(masked_set_item["purchase_exchange_rate"])
        self.assertEqual(masked_set_item["purchase_rate_base"], "")

        st_sd, set_det = editor.json("GET", "/api/sets/C17-RBAC-S")
        self.assertEqual(st_sd, 200)
        self.assertIsNone(set_det["set"]["purchase_exchange_rate"])
        self.assertEqual(set_det["set"]["purchase_rate_base"], "")

        st_pl, parts_list = editor.json("GET", "/api/parts")
        self.assertEqual(st_pl, 200)
        masked_part_item = next(p for p in parts_list["items"] if p["part_id"] == part_id)
        self.assertIsNone(masked_part_item["purchase_exchange_rate"])
        self.assertEqual(masked_part_item["purchase_rate_base"], "")

        # Restricted editor PUT preserves existing purchase_exchange_rate and purchase_rate_base
        st_su, put_set = editor.json(
            "PUT",
            "/api/sets/C17-RBAC-S",
            {
                "purchase_exchange_rate": None,
                "purchase_rate_base": "GBP",
                "notes": "Updated by editor",
            },
        )
        self.assertEqual(st_su, 200)
        self.assertIsNone(put_set["purchase_exchange_rate"])
        self.assertEqual(put_set["purchase_rate_base"], "")

        st_pu, put_part = editor.json(
            "PUT",
            f"/api/parts/{part_id}",
            {
                "purchase_exchange_rate": 99.0,
                "purchase_rate_base": "USD",
                "notes": "Part updated by editor",
            },
        )
        self.assertEqual(st_pu, 200)
        self.assertIsNone(put_part["purchase_exchange_rate"])
        self.assertEqual(put_part["purchase_rate_base"], "")

        # Verify owner still sees preserved DB values
        st_os, owner_set = owner.json("GET", "/api/sets/C17-RBAC-S")
        self.assertEqual(st_os, 200)
        self.assertAlmostEqual(owner_set["set"]["purchase_exchange_rate"], 34.5)
        self.assertEqual(owner_set["set"]["purchase_rate_base"], "TRY")
        self.assertEqual(owner_set["set"]["notes"], "Updated by editor")

        st_op, owner_parts = owner.json("GET", "/api/parts")
        self.assertEqual(st_op, 200)
        owner_part = next(p for p in owner_parts["items"] if p["part_id"] == part_id)
        self.assertAlmostEqual(owner_part["purchase_exchange_rate"], 38.0)
        self.assertEqual(owner_part["purchase_rate_base"], "TRY")
        self.assertEqual(owner_part["notes"], "Part updated by editor")

    def test_dual_portfolio_summary_with_recorded_rates_and_fallbacks(self) -> None:
        client = self.new_client()
        self.assertEqual(client.json("PUT", "/api/settings", {"base_currency": "TRY"})[0], 200)

        # Set 1: 100 USD, value 120 USD, recorded rate 30 TRY/USD -> rec_cost=3000, cur_cost=4000, cur_val=4800
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "DUAL-1",
                    "set_name": "Recorded Rate Set",
                    "purchase_price": 100.0,
                    "currency": "USD",
                    "purchase_exchange_rate": 30.0,
                    "purchase_rate_base": "TRY",
                    "current_value": 120.0,
                },
            )[0],
            201,
        )
        # Set 2: 100 EUR, value 100 EUR, no recorded rate -> fallback to current rate (50 TRY/EUR) = 5000
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "DUAL-2",
                    "set_name": "Fallback No Rate",
                    "purchase_price": 100.0,
                    "currency": "EUR",
                    "current_value": 100.0,
                },
            )[0],
            201,
        )
        # Set 3: 100 USD, value 100 USD, mismatched base EUR -> fallback to current rate (40 TRY/USD) = 4000
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "DUAL-3",
                    "set_name": "Fallback Mismatched Base",
                    "purchase_price": 100.0,
                    "currency": "USD",
                    "purchase_exchange_rate": 0.9,
                    "purchase_rate_base": "EUR",
                    "current_value": 100.0,
                },
            )[0],
            201,
        )
        # Part 1: 10 USD, recorded rate 32 TRY/USD -> rec_cost=320, cur_cost=400
        self.assertEqual(
            client.json(
                "POST",
                "/api/parts",
                {
                    "part_name": "Dual Part 1",
                    "quantity": 1,
                    "purchase_price": 10.0,
                    "currency": "USD",
                    "purchase_exchange_rate": 32.0,
                    "purchase_rate_base": "TRY",
                },
            )[0],
            201,
        )
        # Part 2: 10 EUR, no recorded rate -> fallback cur_cost=500, rec_cost=500
        self.assertEqual(
            client.json(
                "POST",
                "/api/parts",
                {
                    "part_name": "Dual Part 2",
                    "quantity": 1,
                    "purchase_price": 10.0,
                    "currency": "EUR",
                },
            )[0],
            201,
        )

        # Active rates: 1 TRY = 0.025 USD (40 TRY/USD), 1 TRY = 0.02 EUR (50 TRY/EUR)
        def mock_fetch(base: str) -> dict[str, Any]:
            return {
                "base": base,
                "date": "2026-12-25",
                "source": "frankfurter",
                "rates": {"USD": 0.025, "EUR": 0.02},
            }

        with mock.patch.object(integrations, "fetch_exchange_rates", side_effect=mock_fetch):
            st, pf = client.json("GET", "/api/portfolio")
            self.assertEqual(st, 200)
            self.assertAlmostEqual(pf["total_purchase_cost"], 13000.0, places=2)
            self.assertAlmostEqual(pf["total_current_value"], 13800.0, places=2)
            self.assertAlmostEqual(pf["total_profit_loss"], 800.0, places=2)
            self.assertAlmostEqual(pf["parts_cost_total"], 900.0, places=2)

            self.assertAlmostEqual(pf["recorded_purchase_cost"], 12000.0, places=2)
            self.assertAlmostEqual(pf["recorded_parts_cost_total"], 820.0, places=2)
            self.assertAlmostEqual(pf["recorded_profit_loss"], 1800.0, places=2)
            self.assertAlmostEqual(pf["recorded_profit_loss_pct"], 15.0, places=2)
            self.assertEqual(pf["recorded_rates_used_count"], 2)

    def test_historical_rates_permanent_caching_and_date_validation(self) -> None:
        calls: list[tuple[str, str]] = []

        def fake_hist_fetcher(date_str: str, base: str) -> dict[str, Any]:
            calls.append((date_str, base))
            return {
                "base": base,
                "date": date_str,
                "source": "frankfurter",
                "rates": {"USD": 0.0285, "EUR": 0.026},
            }

        with db.connection_scope(self.db_path) as conn:
            first = db.get_historical_rates_cached(
                conn,
                "2026-01-15",
                base_currency="TRY",
                provider="frankfurter",
                fetcher=fake_hist_fetcher,
            )
            self.assertFalse(first["cached"])
            self.assertEqual(first["effective_date"], "2026-01-15")
            self.assertAlmostEqual(first["rates"]["USD"], 0.0285)
            self.assertEqual(calls, [("2026-01-15", "TRY")])

            second = db.get_historical_rates_cached(
                conn,
                "2026-01-15",
                base_currency="TRY",
                provider="frankfurter",
                fetcher=fake_hist_fetcher,
            )
            self.assertTrue(second["cached"])
            self.assertAlmostEqual(second["rates"]["USD"], 0.0285)
            self.assertEqual(calls, [("2026-01-15", "TRY")])

            # Aging fetched_at by 1 year still hits permanent cache
            old_ts = (
                datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=365)
            ).isoformat()
            conn.execute(
                "UPDATE historical_rates_cache SET fetched_at = ?",
                (old_ts,),
            )
            conn.commit()
            third = db.get_historical_rates_cached(
                conn,
                "2026-01-15",
                base_currency="TRY",
                provider="frankfurter",
                fetcher=fake_hist_fetcher,
            )
            self.assertTrue(third["cached"])
            self.assertEqual(calls, [("2026-01-15", "TRY")])

            # Reject future date and malformed dates with ValueError
            tomorrow = (
                datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=1)
            ).isoformat()
            for bad_date in (tomorrow, "2026/01/15", "not-a-date", "2026-02-30"):
                with self.assertRaises(ValueError, msg=f"Expected ValueError for {bad_date!r}"):
                    db.get_historical_rates_cached(
                        conn,
                        bad_date,
                        base_currency="TRY",
                        provider="frankfurter",
                        fetcher=fake_hist_fetcher,
                    )

    def test_fetch_tcmb_historical_rates_weekend_404_step_back(self) -> None:
        requested_urls: list[str] = []

        def fake_urlopen(req: Any, timeout: float = 8.0) -> _MockHttpResponse:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            requested_urls.append(url)
            if "27122026.xml" in url or "26122026.xml" in url:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)  # type: ignore[arg-type]
            if "25122026.xml" in url:
                return _MockHttpResponse(_SAMPLE_TCMB_XML)
            raise AssertionError(f"Unexpected TCMB URL: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = integrations.fetch_tcmb_historical_rates("2026-12-27", base_currency="TRY")

        self.assertEqual(len(requested_urls), 3)
        self.assertTrue(requested_urls[0].endswith("/202612/27122026.xml"))
        self.assertTrue(requested_urls[1].endswith("/202612/26122026.xml"))
        self.assertTrue(requested_urls[2].endswith("/202612/25122026.xml"))
        self.assertEqual(res["source"], "tcmb")
        self.assertEqual(res["date"], "2026-12-25")
        self.assertEqual(res["rates"]["USD"], round(1.0 / 40.0, 8))

    def test_verify_historical_endpoint_matches_mismatch_manual_and_no_mutation(self) -> None:
        client = self.new_client()

        # Seed a set with recorded rate 34.50 TRY/USD
        self.assertEqual(
            client.json(
                "POST",
                "/api/sets",
                {
                    "set_code": "VER-1",
                    "set_name": "Verify Set",
                    "purchase_price": 100.0,
                    "currency": "USD",
                    "purchase_exchange_rate": 34.5,
                    "purchase_rate_base": "TRY",
                    "source_date": "2026-01-15",
                },
            )[0],
            201,
        )

        # Configure warehouse provider as manual -> verify must switch to frankfurter
        self.assertEqual(
            client.json("PUT", "/api/settings", {"exchange_rate_provider": "manual"})[0], 200
        )

        provider_seen: list[str] = []

        def mock_hist(
            date_str: str, base_currency: str = "TRY", provider: str = "frankfurter"
        ) -> dict[str, Any]:
            provider_seen.append(provider)
            # 1 USD = 34.60 TRY  => Frankfurter TRY-base rate USD = 1 / 34.60
            return {
                "base": base_currency,
                "date": date_str,
                "source": provider,
                "rates": {"USD": 1.0 / 34.60},
            }

        with mock.patch.object(
            integrations, "fetch_historical_exchange_rates", side_effect=mock_hist
        ):
            # 1. matches=True (diff +0.10, +0.29% < 0.5%) and manual switches to frankfurter
            st_ok, v_ok = client.json(
                "GET",
                "/api/currency/verify-historical?date=2026-01-15&currency=USD&base=TRY&recorded_rate=34.50",
            )
            self.assertEqual(st_ok, 200)
            self.assertEqual(v_ok["provider"], "frankfurter")
            self.assertEqual(provider_seen, ["frankfurter"])
            self.assertTrue(v_ok["matches"])
            self.assertAlmostEqual(v_ok["provider_rate"], 34.6, places=4)
            self.assertAlmostEqual(v_ok["diff_amount"], 0.1, places=4)
            self.assertAlmostEqual(v_ok["diff_pct"], 0.29, places=2)

            # 2. matches=False (recorded 30.0 vs provider 34.6 -> diff +4.6, +15.33%)
            st_mm, v_mm = client.json(
                "GET",
                "/api/currency/verify-historical?date=2026-01-15&currency=USD&base=TRY&recorded_rate=30.0",
            )
            self.assertEqual(st_mm, 200)
            self.assertTrue(v_mm["cached"])
            self.assertFalse(v_mm["matches"])
            self.assertAlmostEqual(v_mm["diff_amount"], 4.6, places=4)
            self.assertAlmostEqual(v_mm["diff_pct"], 15.33, places=2)

            # 3. No recorded_rate -> matches=None
            st_nr, v_nr = client.json(
                "GET",
                "/api/currency/verify-historical?date=2026-01-15&currency=USD&base=TRY",
            )
            self.assertEqual(st_nr, 200)
            self.assertIsNone(v_nr["matches"])
            self.assertIsNone(v_nr["diff_amount"])
            self.assertIsNone(v_nr["diff_pct"])
            self.assertAlmostEqual(v_nr["provider_rate"], 34.6, places=4)

            # 4. Invalid date & future date -> 400
            st_bad, _ = client.json(
                "GET",
                "/api/currency/verify-historical?date=not-a-date&currency=USD&base=TRY",
            )
            self.assertEqual(st_bad, 400)

            tomorrow = (
                datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=1)
            ).isoformat()
            st_fut, _ = client.json(
                "GET",
                f"/api/currency/verify-historical?date={tomorrow}&currency=USD&base=TRY",
            )
            self.assertEqual(st_fut, 400)

        # Verify zero DB mutation of the set record
        st_after, after_resp = client.json("GET", "/api/sets/VER-1")
        self.assertEqual(st_after, 200)
        after_set = after_resp["set"]
        self.assertAlmostEqual(after_set["purchase_price"], 100.0)
        self.assertAlmostEqual(after_set["purchase_exchange_rate"], 34.5)
        self.assertEqual(after_set["purchase_rate_base"], "TRY")


if __name__ == "__main__":
    unittest.main()
