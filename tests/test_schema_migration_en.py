"""Tests for 100% English schema, lookup/warehouse defaults, legacy Turkish DB migration, and idempotency."""

from __future__ import annotations

import http.client
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import i18n
import server
from backend.db_core import (
    DEFAULT_LOOKUPS,
    DEFAULT_SETTINGS,
    DEFAULT_WAREHOUSE_ID,
    DEFAULT_WAREHOUSE_NAME,
    DEFAULT_WAREHOUSE_SLUG,
)

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"

ALL_17_TABLES: tuple[str, ...] = (
    "parts",
    "sets",
    "missing_parts",
    "loans",
    "inventory_removals",
    "lookup_options",
    "warehouses",
    "warehouse_settings",
    "app_settings",
    "users",
    "sessions",
    "warehouse_members",
    "storage_locations",
    "photos",
    "manuals",
    "exchange_rates_cache",
    "historical_rates_cache",
)

LEGACY_TURKISH_COLUMNS: set[str] = {
    "kayit_id",
    "marka",
    "parca_kodu",
    "parca_adi",
    "renk",
    "renk_ailesi",
    "kategori",
    "set_baglantisi",
    "bagli_set_kodu",
    "mevcut_adet",
    "hedef_adet",
    "saklama_yeri",
    "kondisyon",
    "notlar",
    "foto_id",
    "kaynak_turu",
    "kaynak_tarihi",
    "kaynak_kisi_yer",
    "satin_alma_fiyati",
    "para_birimi",
    "satin_alma_kuru",
    "satin_alma_kur_bazi",
    "fatura_foto_id",
    "kaynak_notu",
    "envanter_durumu",
    "takas_verilen_aciklama",
    "takas_cikis_id",
    "barkod",
    "uyumluluk_sistemi",
    "set_kodu",
    "set_adi",
    "tema_seri",
    "yil",
    "katalog_parca_sayisi",
    "tamlik_durumu",
    "kutu_kitapcik",
    "kilavuz_pdf_id",
    "kilavuz_url",
    "guncel_deger",
    "eol_durumu",
    "eksik_id",
    "ilgili_set_kodu",
    "eksik_adet",
    "temin_durumu",
    "oncelik",
    "tespit_tarihi",
    "emanet_turu",
    "kime_veya_nereye",
    "iletisim",
    "adet",
    "verilis_tarihi",
    "beklenen_iade_tarihi",
    "iade_tarihi",
    "durum",
    "neden",
    "ilgili_kisi_yer",
    "tarih",
    "tam_cikis",
    "geri_alindi",
    "satis_fiyati",
    "takas_karsiligi",
    "bagli_kayit_turu",
    "bagli_kayit_id",
}

LEGACY_TURKISH_LOOKUP_CATEGORIES: set[str] = {
    "Markalar",
    "Uyumluluk Sistemi",
    "Kategoriler",
    "Set Bağlantısı",
    "Kondisyon",
    "Set Tamlık Durumu",
    "Kutu / Kitapçık",
    "Temin Durumu",
    "Öncelik",
    "Kaynak Türü",
    "Çıkış Nedeni",
    "Emanet Türü",
    "Renk Tonları",
}

LEGACY_TURKISH_LOOKUP_VALUES: set[str] = {
    "Diğer",
    "Duplo / Büyük Blok",
    "Minifigür",
    "Pencere / Kapı",
    "Tekerlek / Araç",
    "Bitki / Aksesuar",
    "Sete Ait",
    "Serbest / Tekil Parça",
    "Bilinmiyor (Seti Belirsiz)",
    "Çok İyi",
    "Yeni / Sıfır",
    "İyi",
    "Orta",
    "Yıpranmış",
    "Kırık / Hasarlı",
    "Tam",
    "Eksik Parça Var",
    "Kurulu",
    "Dağıtılmış / Karışık Parça",
    "Kapalı Kutu",
    "Kutu + Kitapçık",
    "Sadece Kitapçık",
    "Sadece Kutu",
    "Yok",
    "Eksik / Aranıyor",
    "Sipariş Verildi",
    "Bulundu / Tamamlandı",
    "Yedek Parçayla Tamamlandı",
    "Yüksek",
    "Düşük",
    "Satın Alma",
    "Hediye",
    "Bulundu",
    "Takas",
    "Kırıldı / Atıldı",
    "Hediye Edildi",
    "Kayboldu / Eksik",
    "Satıldı",
    "Takas Edildi",
    "Kişiye Emanet",
    "Geçici Konum",
    "Standart / Sistem",
}


def _http_json(
    port: int,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    headers: dict[str, str] = {"Connection": "close"}
    payload: bytes | None = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        if not raw:
            return resp.status, {}
        return resp.status, json.loads(raw.decode("utf-8"))
    finally:
        conn.close()


def _build_legacy_turkish_db(db_path: Path) -> None:
    """Create a SQLite DB populated with the full legacy Turkish schema and sample data."""
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE warehouses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                description TEXT DEFAULT '',
                owner_user_id INTEGER,
                visibility_matrix_json TEXT DEFAULT '{}',
                created_at TEXT DEFAULT ''
            );

            CREATE TABLE lookup_options (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                warehouse_id INTEGER NOT NULL DEFAULT 1,
                category TEXT NOT NULL,
                value TEXT NOT NULL,
                sort_order INTEGER DEFAULT 0,
                parent_key TEXT DEFAULT '',
                label_tr TEXT DEFAULT '',
                label_en TEXT DEFAULT '',
                labels_json TEXT DEFAULT '{}',
                UNIQUE(warehouse_id, category, value)
            );

            CREATE TABLE parts (
                warehouse_id INTEGER NOT NULL DEFAULT 1,
                kayit_id TEXT NOT NULL,
                marka TEXT DEFAULT 'LEGO',
                parca_kodu TEXT DEFAULT '',
                parca_adi TEXT DEFAULT '',
                renk TEXT DEFAULT '',
                renk_ailesi TEXT DEFAULT '',
                kategori TEXT DEFAULT 'Brick',
                set_baglantisi TEXT DEFAULT 'Serbest / Tekil Parça',
                bagli_set_kodu TEXT DEFAULT '',
                mevcut_adet INTEGER DEFAULT 0,
                hedef_adet INTEGER,
                saklama_yeri TEXT DEFAULT '',
                location_id INTEGER,
                kondisyon TEXT DEFAULT 'İyi',
                notlar TEXT DEFAULT '',
                foto_id TEXT DEFAULT '',
                kaynak_turu TEXT DEFAULT 'Satın Alma',
                kaynak_tarihi TEXT DEFAULT '',
                kaynak_kisi_yer TEXT DEFAULT '',
                satin_alma_fiyati REAL,
                para_birimi TEXT DEFAULT 'TRY',
                satin_alma_kuru REAL,
                satin_alma_kur_bazi TEXT DEFAULT '',
                fatura_foto_id TEXT DEFAULT '',
                kaynak_notu TEXT DEFAULT '',
                envanter_durumu TEXT DEFAULT 'Aktif',
                takas_verilen_aciklama TEXT DEFAULT '',
                takas_cikis_id INTEGER,
                barkod TEXT DEFAULT '',
                uyumluluk_sistemi TEXT DEFAULT 'Standart / Sistem',
                PRIMARY KEY (warehouse_id, kayit_id)
            );

            CREATE TABLE sets (
                warehouse_id INTEGER NOT NULL DEFAULT 1,
                set_kodu TEXT NOT NULL,
                marka TEXT DEFAULT 'LEGO',
                set_adi TEXT DEFAULT '',
                tema_seri TEXT DEFAULT '',
                yil INTEGER,
                katalog_parca_sayisi INTEGER,
                tamlik_durumu TEXT DEFAULT 'Tam',
                kutu_kitapcik TEXT DEFAULT 'Yok',
                saklama_yeri TEXT DEFAULT '',
                location_id INTEGER,
                notlar TEXT DEFAULT '',
                foto_id TEXT DEFAULT '',
                kaynak_turu TEXT DEFAULT 'Satın Alma',
                kaynak_tarihi TEXT DEFAULT '',
                kaynak_kisi_yer TEXT DEFAULT '',
                satin_alma_fiyati REAL,
                para_birimi TEXT DEFAULT 'TRY',
                satin_alma_kuru REAL,
                satin_alma_kur_bazi TEXT DEFAULT '',
                fatura_foto_id TEXT DEFAULT '',
                kaynak_notu TEXT DEFAULT '',
                envanter_durumu TEXT DEFAULT 'Aktif',
                takas_verilen_aciklama TEXT DEFAULT '',
                takas_cikis_id INTEGER,
                barkod TEXT DEFAULT '',
                uyumluluk_sistemi TEXT DEFAULT 'Standart / Sistem',
                kilavuz_pdf_id TEXT DEFAULT '',
                kilavuz_url TEXT DEFAULT '',
                guncel_deger REAL,
                eol_durumu TEXT DEFAULT 'unknown',
                PRIMARY KEY (warehouse_id, set_kodu)
            );

            CREATE TABLE missing_parts (
                warehouse_id INTEGER NOT NULL DEFAULT 1,
                eksik_id TEXT NOT NULL,
                ilgili_set_kodu TEXT DEFAULT '',
                marka TEXT DEFAULT 'LEGO',
                parca_kodu TEXT DEFAULT '',
                parca_adi TEXT DEFAULT '',
                renk TEXT DEFAULT '',
                renk_ailesi TEXT DEFAULT '',
                eksik_adet INTEGER DEFAULT 1,
                temin_durumu TEXT DEFAULT 'Eksik / Aranıyor',
                oncelik TEXT DEFAULT 'Orta',
                tespit_tarihi TEXT DEFAULT '',
                notlar TEXT DEFAULT '',
                uyumluluk_sistemi TEXT DEFAULT 'Standart / Sistem',
                PRIMARY KEY (warehouse_id, eksik_id)
            );

            CREATE TABLE loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                warehouse_id INTEGER NOT NULL DEFAULT 1,
                item_type TEXT NOT NULL,
                item_id TEXT NOT NULL,
                emanet_turu TEXT DEFAULT 'Kişiye Emanet',
                kime_veya_nereye TEXT NOT NULL,
                iletisim TEXT DEFAULT '',
                adet INTEGER DEFAULT 1,
                verilis_tarihi TEXT DEFAULT '',
                beklenen_iade_tarihi TEXT DEFAULT '',
                iade_tarihi TEXT DEFAULT '',
                durum TEXT DEFAULT 'Emanette',
                notlar TEXT DEFAULT '',
                created_at TEXT DEFAULT ''
            );

            CREATE TABLE inventory_removals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                warehouse_id INTEGER NOT NULL DEFAULT 1,
                item_type TEXT NOT NULL,
                item_id TEXT NOT NULL,
                item_name TEXT DEFAULT '',
                marka TEXT DEFAULT '',
                renk TEXT DEFAULT '',
                adet INTEGER DEFAULT 1,
                neden TEXT DEFAULT '',
                ilgili_kisi_yer TEXT DEFAULT '',
                tarih TEXT DEFAULT '',
                notlar TEXT DEFAULT '',
                tam_cikis INTEGER DEFAULT 0,
                geri_alindi INTEGER DEFAULT 0,
                satis_fiyati REAL,
                para_birimi TEXT DEFAULT 'TRY',
                takas_karsiligi TEXT DEFAULT '',
                bagli_kayit_turu TEXT DEFAULT '',
                bagli_kayit_id TEXT DEFAULT '',
                created_at TEXT DEFAULT ''
            );
            """
        )

        # Legacy warehouse id=1 ('Ana Depo' / 'ana-depo')
        conn.execute(
            "INSERT INTO warehouses (id, name, slug, description, created_at) VALUES (1, 'Ana Depo', 'ana-depo', 'Legacy WH', '2025-01-01T00:00:00Z')"
        )

        # Legacy lookup options PLUS a pre-existing English collision row to verify collision-safe dedup
        conn.execute(
            "INSERT INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (1, 'Brands', 'LEGO', 1)"
        )
        conn.execute(
            "INSERT INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (1, 'Markalar', 'LEGO', 1)"
        )
        conn.execute(
            "INSERT INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (1, 'Markalar', 'CustomLegacyBrand', 2)"
        )
        conn.execute(
            "INSERT INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (1, 'Çıkış Nedeni', 'Satıldı', 1)"
        )
        conn.execute(
            "INSERT INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (1, 'Temin Durumu', 'Eksik / Aranıyor', 1)"
        )

        # Realistic Turkish legacy inventory rows
        conn.execute(
            """
            INSERT INTO sets (
                warehouse_id, set_kodu, marka, set_adi, tema_seri, yil, katalog_parca_sayisi,
                tamlik_durumu, kutu_kitapcik, saklama_yeri, notlar, kaynak_turu,
                satin_alma_fiyati, para_birimi, envanter_durumu, uyumluluk_sistemi, guncel_deger
            ) VALUES (
                1, 'SET-TR-01', 'LEGO', 'Legacy Castle', 'Castle', 2022, 1200,
                'Eksik Parça Var', 'Kutu + Kitapçık', 'Shelf A1', 'Turkish legacy set', 'Satın Alma',
                250.0, 'USD', 'Aktif', 'Standart / System', 310.0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO parts (
                warehouse_id, kayit_id, marka, parca_kodu, parca_adi, renk, renk_ailesi,
                kategori, set_baglantisi, bagli_set_kodu, mevcut_adet, hedef_adet,
                saklama_yeri, kondisyon, notlar, kaynak_turu, satin_alma_fiyati,
                para_birimi, envanter_durumu, uyumluluk_sistemi
            ) VALUES (
                1, 'P-TR-01', 'LEGO', '3001', 'Brick 2x4', 'Red', 'Red',
                'Brick', 'Sete Ait', 'SET-TR-01', 10, 12,
                'Bin B2', 'İyi', 'Turkish legacy part', 'Satın Alma', 15.0,
                'USD', 'Aktif', 'Standart / System'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO missing_parts (
                warehouse_id, eksik_id, ilgili_set_kodu, marka, parca_kodu, parca_adi,
                renk, renk_ailesi, eksik_adet, temin_durumu, oncelik, tespit_tarihi,
                notlar, uyumluluk_sistemi
            ) VALUES (
                1, 'E-001', 'BİLİNMİYOR', 'LEGO', '3020', 'Plate 2x4',
                'Blue', 'Blue', 2, 'Eksik / Aranıyor', 'Orta', '2025-02-01',
                'Legacy missing E-001', 'Standart / System'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO loans (
                warehouse_id, item_type, item_id, emanet_turu, kime_veya_nereye,
                iletisim, adet, verilis_tarihi, beklenen_iade_tarihi, durum, notlar, created_at
            ) VALUES (
                1, 'part', 'P-TR-01', 'Kişiye Emanet', 'Ahmet',
                '555-0100', 2, '2025-03-01', '2025-04-01', 'Emanette', 'Legacy loan', '2025-03-01T10:00:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO inventory_removals (
                warehouse_id, item_type, item_id, item_name, marka, renk,
                adet, neden, ilgili_kisi_yer, tarih, notlar, tam_cikis, geri_alindi,
                satis_fiyati, para_birimi, takas_karsiligi, bagli_kayit_turu, bagli_kayit_id, created_at
            ) VALUES
            (
                1, 'part', 'P-TR-01', 'Brick 2x4', 'LEGO', 'Red',
                1, 'Satıldı', 'Buyer One', '2025-03-05', 'Legacy sale', 0, 0,
                5.5, 'USD', '', '', '', '2025-03-05T10:00:00Z'
            ),
            (
                1, 'part', 'P-TR-01', 'Brick 2x4', 'LEGO', 'Red',
                1, 'Takas Edildi', 'Trader Two', '2025-03-06', 'Legacy trade', 0, 0,
                NULL, 'USD', 'Received Tile 1x2', 'part', 'P-TR-02', '2025-03-06T10:00:00Z'
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


class EnglishSchemaAuditTest(unittest.TestCase):
    """Suite 1: Static 100% English schema, lookup, and default warehouse audit."""

    def test_fresh_schema_lookups_warehouse_and_defaults_are_100_percent_english(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            db.init_db(conn)
            db.ensure_default_lookups(conn)
            raw_settings = db.get_raw_settings(conn)

            existing_tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            for tbl in ALL_17_TABLES:
                self.assertIn(tbl, existing_tables, f"Missing table: {tbl}")
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                overlap = cols & LEGACY_TURKISH_COLUMNS
                self.assertEqual(
                    overlap,
                    set(),
                    f"Legacy Turkish columns found in {tbl}: {sorted(overlap)}",
                )

            wh1 = conn.execute("SELECT id, name, slug FROM warehouses WHERE id = 1").fetchone()
            self.assertIsNotNone(wh1)
            self.assertEqual(wh1["name"], "Main Warehouse")
            self.assertEqual(wh1["slug"], "main-warehouse")
            self.assertEqual(DEFAULT_WAREHOUSE_ID, 1)
            self.assertEqual(DEFAULT_WAREHOUSE_NAME, "Main Warehouse")
            self.assertEqual(DEFAULT_WAREHOUSE_SLUG, "main-warehouse")

            lookup_rows = conn.execute("SELECT category, value FROM lookup_options").fetchall()
            categories = {r["category"] for r in lookup_rows}
            values = {r["value"] for r in lookup_rows}
            self.assertTrue(categories.issubset(set(DEFAULT_LOOKUPS.keys())))
            self.assertEqual(categories & LEGACY_TURKISH_LOOKUP_CATEGORIES, set())
            self.assertEqual(values & LEGACY_TURKISH_LOOKUP_VALUES, set())

            self.assertEqual(DEFAULT_SETTINGS["default_language"], "en")
            self.assertEqual(DEFAULT_SETTINGS["base_currency"], "USD")
            self.assertEqual(raw_settings.get("default_language"), "en")
            self.assertEqual(raw_settings.get("base_currency"), "USD")
            self.assertEqual(i18n.DEFAULT_LANG, "en")
        finally:
            conn.close()


class LegacyTurkishMigrationAndLiveApiTest(unittest.TestCase):
    """Suite 2 & 3: Lossless legacy Turkish DB migration, live API CRUD/reports, and double-init idempotency."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "legacy_tr.db"
        _build_legacy_turkish_db(self.db_path)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_lossless_migration_live_api_and_double_init_idempotency(self) -> None:
        # 1. Run db.init_db on legacy Turkish DB
        with db.connection_scope(self.db_path) as conn:
            db.init_db(conn)

            # Verify all 17 tables have zero Turkish columns
            for tbl in ALL_17_TABLES:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                self.assertEqual(cols & LEGACY_TURKISH_COLUMNS, set(), f"Legacy cols left in {tbl}")

            # Verify exact row counts preserved (zero data loss)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM missing_parts").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM inventory_removals").fetchone()[0], 2)

            # Verify warehouse id=1 migrated to Main Warehouse / main-warehouse
            wh1 = conn.execute("SELECT name, slug FROM warehouses WHERE id = 1").fetchone()
            self.assertEqual(wh1["name"], "Main Warehouse")
            self.assertEqual(wh1["slug"], "main-warehouse")

            # Verify missing_parts preserved E-001 and migrated BİLİNMİYOR -> UNKNOWN
            mp = conn.execute("SELECT * FROM missing_parts WHERE missing_id = 'E-001'").fetchone()
            self.assertIsNotNone(mp)
            self.assertEqual(mp["related_set_code"], "UNKNOWN")
            self.assertEqual(mp["procurement_status"], "Missing / Searching")
            self.assertEqual(mp["priority"], "Medium")
            self.assertEqual(mp["compatibility_system"], "Standard / System")

            # Verify next_prefixed_id returns M-001 cleanly without crashing on E-001
            self.assertEqual(
                db.next_prefixed_id(conn, "missing_parts", "missing_id", "M-", warehouse_id=1),
                "M-001",
            )

            # Verify loans & removals values migrated to English
            loan = conn.execute("SELECT * FROM loans").fetchone()
            self.assertEqual(loan["status"], "On Loan")
            self.assertEqual(loan["loan_type"], "Loaned to Person")

            reasons = {
                r[0]
                for r in conn.execute("SELECT reason FROM inventory_removals").fetchall()
            }
            self.assertEqual(reasons, {"Sold", "Traded"})

            # Verify collision-safe lookup migration
            brands = {
                r[0]
                for r in conn.execute(
                    "SELECT value FROM lookup_options WHERE warehouse_id = 1 AND category = 'Brands'"
                ).fetchall()
            }
            self.assertIn("LEGO", brands)
            self.assertIn("CustomLegacyBrand", brands)
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM lookup_options WHERE category = 'Markalar'"
                ).fetchone()[0],
                0,
            )

            # 2. Double-init idempotency on migrated legacy DB
            db.init_db(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM missing_parts").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM inventory_removals").fetchone()[0], 2)

        # 3. Live HTTP server CRUD / Summary / Reports integration test against migrated DB
        cfg = server.AppConfig(db_path=self.db_path, public_dir=PUBLIC_DIR)
        server.ensure_initialized(cfg)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cfg))
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            st, setup_res = _http_json(port, "POST", "/api/auth/setup-local", {})
            self.assertEqual(st, 200)
            self.assertEqual(setup_res["auth_mode"], "local")

            # GET /api/summary
            st, summary = _http_json(port, "GET", "/api/summary")
            self.assertEqual(st, 200)
            self.assertEqual(summary["kpis"]["total_sets"], 1)
            self.assertEqual(summary["kpis"]["active_loans"], 1)
            self.assertEqual(summary["kpis"]["sales_totals"].get("USD"), 5.5)

            # GET / POST / PUT /api/parts
            st, parts_list = _http_json(port, "GET", "/api/parts")
            self.assertEqual(st, 200)
            self.assertEqual(parts_list["items"][0]["part_id"], "P-TR-01")

            st, created_part = _http_json(
                port,
                "POST",
                "/api/parts",
                {"part_id": "P-NEW-01", "part_name": "New Slope 2x2", "quantity": 4, "purchase_price": 8.0, "currency": "USD"},
            )
            self.assertEqual(st, 201)
            self.assertEqual(created_part["part_id"], "P-NEW-01")

            st, updated_part = _http_json(
                port,
                "PUT",
                "/api/parts/P-NEW-01",
                {"quantity": 6},
            )
            self.assertEqual(st, 200)
            self.assertEqual(updated_part["quantity"], 6)

            # GET / POST /api/sets
            st, sets_list = _http_json(port, "GET", "/api/sets")
            self.assertEqual(st, 200)
            self.assertEqual(sets_list["items"][0]["set_code"], "SET-TR-01")

            st, created_set = _http_json(
                port,
                "POST",
                "/api/sets",
                {"set_code": "SET-NEW-01", "set_name": "New Spaceship", "purchase_price": 120.0, "currency": "USD"},
            )
            self.assertEqual(st, 201)
            self.assertEqual(created_set["set_code"], "SET-NEW-01")

            # GET / POST /api/missing
            st, missing_list = _http_json(port, "GET", "/api/missing")
            self.assertEqual(st, 200)
            self.assertEqual(missing_list["items"][0]["missing_id"], "E-001")

            st, created_missing = _http_json(
                port,
                "POST",
                "/api/missing",
                {"part_name": "Missing Tile", "missing_quantity": 2},
            )
            self.assertEqual(st, 201)
            self.assertEqual(created_missing["missing_id"], "M-001")

            # GET / POST /api/loans
            st, loans_list = _http_json(port, "GET", "/api/loans")
            self.assertEqual(st, 200)
            self.assertEqual(len(loans_list["items"]), 1)

            st, created_loan = _http_json(
                port,
                "POST",
                "/api/loans",
                {"item_type": "part", "item_id": "P-TR-01", "recipient_or_location": "Bob", "quantity": 1},
            )
            self.assertEqual(st, 201)
            self.assertEqual(created_loan["status"], "On Loan")

            # GET /api/removals
            st, removals_list = _http_json(port, "GET", "/api/removals")
            self.assertEqual(st, 200)
            self.assertEqual(len(removals_list["items"]), 2)

            # GET /api/reports/{inventory,purchases,loans,valuation}
            for report_path in (
                "/api/reports/inventory",
                "/api/reports/purchases",
                "/api/reports/loans",
                "/api/reports/valuation",
            ):
                st, rep = _http_json(port, "GET", report_path)
                self.assertEqual(st, 200, f"Report failed: {report_path}")
                self.assertIsInstance(rep, dict)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    def test_fresh_db_double_init_idempotency(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            db.init_db(conn)
            db.ensure_default_lookups(conn)
            count_lookups_1 = conn.execute("SELECT COUNT(*) FROM lookup_options").fetchone()[0]
            count_wh_1 = conn.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0]

            db.init_db(conn)
            db.ensure_default_lookups(conn)
            count_lookups_2 = conn.execute("SELECT COUNT(*) FROM lookup_options").fetchone()[0]
            count_wh_2 = conn.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0]

            self.assertEqual(count_lookups_1, count_lookups_2)
            self.assertEqual(count_wh_1, count_wh_2)
            self.assertEqual(count_wh_2, 1)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
