"""Core SQLite connection, schema initialization, migrations, and constants."""

from __future__ import annotations

from contextlib import contextmanager
import datetime
import json
import sqlite3
from pathlib import Path
from typing import Iterator

import i18n

DEFAULT_WAREHOUSE_ID: int = 1
DEFAULT_WAREHOUSE_NAME: str = "Main Warehouse"
DEFAULT_WAREHOUSE_SLUG: str = "main-warehouse"
SUPPORTED_CURRENCIES: tuple[str, ...] = ("USD", "EUR", "GBP", "TRY")
VALID_ISO_CURRENCIES: frozenset[str] = frozenset(
    {
        "USD", "EUR", "GBP", "TRY", "CAD", "AUD", "CHF", "JPY", "PLN", "SEK",
        "NOK", "DKK", "CZK", "HUF", "RON", "BGN", "BRL", "MXN", "KRW", "CNY",
        "INR", "IDR", "ILS", "ISK", "MYR", "NZD", "PHP", "SGD", "THB", "ZAR",
        "HKD", "AED", "SAR", "QAR", "KWD", "BHD", "OMR", "JOD", "EGP", "MAD",
        "TND", "AZN", "GEL", "UAH", "RUB", "KZT", "PKR", "BDT", "VND", "TWD",
        "ARS", "CLP", "COP", "PEN", "UYU", "NGN", "KES", "GHS", "HRK", "RSD",
        "BAM", "MKD", "ALL", "MDL", "BYN", "AMD", "UZS", "KGS", "TJS", "TMT",
        "LKR", "NPR", "MMK", "KHR", "LAK", "MNT", "FJD", "PGK", "XOF", "XAF",
        "XCD", "XPF", "DZD", "LYD", "IQD", "LBP", "SYP", "YER", "AFN", "IRR",
        "ETB", "TZS", "UGX", "RWF", "ZMW", "BWP", "NAD", "MUR", "SCR", "MZN",
        "AOA", "DOP", "GTQ", "HNL", "NIO", "CRC", "PAB", "JMD", "TTD", "BBD",
        "BSD", "BZD", "PYG", "BOB", "VES", "GYD", "SRD", "HTG", "CUP",
    }
)
EXCHANGE_RATE_PROVIDERS: tuple[str, ...] = ("frankfurter", "tcmb", "manual")
VALID_EOL_STATUSES: tuple[str, ...] = (
    "",
    "active",
    "retiring_soon",
    "retired",
    "rumored",
    "unknown",
)
VALID_WAREHOUSE_ROLES: tuple[str, ...] = ("owner", "editor", "viewer")
RBAC_FEATURES: tuple[str, ...] = (
    "view_prices_invoices",
    "manage_inventory",
    "manage_loans",
    "export_data",
    "import_data",
    "print_labels",
    "manage_lookups",
    "manage_integrations",
)
DEFAULT_VISIBILITY_MATRIX: dict[str, dict[str, bool]] = {
    "owner": {feat: True for feat in RBAC_FEATURES},
    "editor": {
        "view_prices_invoices": True,
        "manage_inventory": True,
        "manage_loans": True,
        "export_data": True,
        "import_data": False,
        "print_labels": True,
        "manage_lookups": True,
        "manage_integrations": False,
    },
    "viewer": {feat: False for feat in RBAC_FEATURES},
}

OPEN_MISSING_STATUSES = ("Missing / Searching", "Ordered")
UNKNOWN_SET_CONNECTION = "Unknown (Unspecified Set)"
FREE_SET_CONNECTION = "Loose / Single Part"
DEFAULT_COMPATIBILITY_SYSTEM = "Standard / System"
NEW_B3_BRANDS: tuple[str, ...] = (
    "Mega Construx",
    "Cobi",
    "CaDA",
    "Mould King",
    "BlueBrixx",
    "Wange",
    "Qman",
    "Xingbao",
    "Kazi",
)

DEFAULT_LOOKUPS: dict[str, list[str]] = {
    "Brands": [
        "LEGO",
        "Unico",
        "Mega Bloks",
        "Mega Construx",
        "Sluban",
        "Cobi",
        "CaDA",
        "Mould King",
        "BlueBrixx",
        "Wange",
        "Qman",
        "Xingbao",
        "Kazi",
        "Other",
    ],
    "Compatibility System": [
        "Standard / System",
        "Duplo / Large Block",
        "Mini / Micro",
        "Technic",
        "Other",
    ],
    "Categories": [
        "Brick",
        "Plate",
        "Tile",
        "Slope",
        "Technic",
        "Minifigure",
        "Window / Door",
        "Wheel / Vehicle",
        "Plant / Accessory",
        "Other",
    ],
    "Set Connection": ["Belongs to Set", "Loose / Single Part", "Unknown (Unspecified Set)"],
    "Condition": ["Very Good", "Good", "Worn", "Broken / Damaged"],
    "Set Completeness": [
        "Complete",
        "Missing Parts",
        "Built",
        "Disassembled / Mixed Parts",
        "Sealed Box",
    ],
    "Box / Manual": ["Box + Manual", "Manual Only", "Box Only", "None"],
    "Procurement Status": [
        "Missing / Searching",
        "Ordered",
        "Found / Completed",
        "Substituted with Spare",
    ],
    "Priority": ["High", "Medium", "Low"],
    "Source Type": ["Purchase", "Gift", "Found", "Trade", "Other"],
    "Removal Reason": [
        "Broken / Discarded",
        "Gifted",
        "Lost / Missing",
        "Sold",
        "Traded",
        "Other",
    ],
    "Loan Type": ["Loaned to Person", "Temporary Location"],
}

PROTECTED_LOOKUPS: dict[str, set[str]] = {
    "Set Connection": {"Belongs to Set", "Loose / Single Part", "Unknown (Unspecified Set)"},
    "Set Completeness": {"Complete", "Missing Parts"},
    "Procurement Status": {"Missing / Searching", "Ordered", "Found / Completed"},
}

ALLOWED_PREFIXED_TARGETS: dict[str, set[str]] = {
    "parts": {"part_id"},
    "missing_parts": {"missing_id"},
}

UNKNOWN_SET_KEYWORDS: set[str] = {"unknown", "bilinmiyor", "bılınmıyor"}

COLOR_FAMILIES: tuple[str, ...] = (
    "white",
    "black",
    "gray",
    "red",
    "orange",
    "yellow",
    "green",
    "blue",
    "purple",
    "pink",
    "brown_tan",
    "transparent",
    "metallic_pearl",
    "multicolor_other",
)

COLOR_FAMILY_SHADES: dict[str, list[str]] = {
    "white": ["pure_white", "off_white", "milky_white", "glow_in_dark"],
    "black": ["gloss_black", "matte_black"],
    "gray": ["light_bluish_gray", "dark_bluish_gray", "light_gray", "dark_gray", "panzer_gray"],
    "red": ["bright_red", "dark_red", "crimson", "hull_red", "coral"],
    "orange": ["bright_orange", "dark_orange", "medium_orange", "peach"],
    "yellow": ["bright_yellow", "light_yellow", "dark_yellow", "mustard"],
    "green": ["bright_green", "dark_green", "lime", "olive_drab", "sand_green", "grass_green"],
    "blue": ["bright_blue", "dark_blue", "light_blue", "turquoise", "sand_blue", "baby_blue"],
    "purple": ["dark_purple", "lavender", "magenta", "lilac"],
    "pink": ["bright_pink", "light_pink", "dark_pink", "rose"],
    "brown_tan": ["reddish_brown", "dark_brown", "tan", "dark_tan", "desert_sand", "nougat"],
    "transparent": [
        "trans_clear",
        "trans_red",
        "trans_blue",
        "trans_green",
        "trans_yellow",
        "trans_orange",
        "trans_black",
        "trans_neon",
    ],
    "metallic_pearl": [
        "pearl_gold",
        "pearl_dark_gray",
        "metallic_silver",
        "metallic_gold",
        "chrome_silver",
        "gunmetal",
        "copper",
    ],
    "multicolor_other": ["camouflage", "printed", "marbled", "other"],
}

_MIGRATION_COLUMNS: list[tuple[str, str]] = [
    ("photo_id", "TEXT DEFAULT ''"),
    ("source_type", "TEXT DEFAULT ''"),
    ("source_date", "TEXT DEFAULT ''"),
    ("source_person_place", "TEXT DEFAULT ''"),
    ("purchase_price", "REAL"),
    ("currency", "TEXT DEFAULT 'USD'"),
    ("purchase_exchange_rate", "REAL"),
    ("purchase_rate_base", "TEXT DEFAULT ''"),
    ("receipt_photo_id", "TEXT DEFAULT ''"),
    ("source_note", "TEXT DEFAULT ''"),
    ("inventory_status", "TEXT NOT NULL DEFAULT 'Active'"),
    ("trade_given_description", "TEXT DEFAULT ''"),
    ("trade_removal_id", "INTEGER"),
    ("barcode", "TEXT DEFAULT ''"),
    ("compatibility_system", "TEXT DEFAULT 'Standard / System'"),
    ("location_id", "INTEGER"),
]

DEFAULT_SETTINGS: dict[str, str] = {
    "default_language": "en",
    "base_currency": "USD",
    "active_currencies_json": json.dumps(["USD", "EUR", "GBP", "TRY"]),
    "exchange_rate_provider": "frankfurter",
    "manual_exchange_rates_json": "{}",
    "auth_mode": "",
    "allow_public_registration": "false",
    "lego_deep_links_enabled": "true",
    "bricklink_xml_export_enabled": "true",
    "rebrickable_enabled": "false",
    "rebrickable_api_key": "",
    "brickset_enabled": "false",
    "brickset_api_key": "",
    "brickognize_enabled": "false",
    "rss_news_enabled": "false",
    "rss_sources": '["newelementary","brothersbrick","jaysbrickblog","thebrickfan"]',
    "print_labels_enabled": "true",
    "telegram_chat_id": "",
    "webhooks_enabled": "false",
    "webhook_on_missing": "true",
    "webhook_on_loan_overdue": "true",
    "discord_webhook_url": "",
    "telegram_bot_token": "",
}

BOOL_SETTING_KEYS: tuple[str, ...] = (
    "lego_deep_links_enabled",
    "bricklink_xml_export_enabled",
    "rebrickable_enabled",
    "brickset_enabled",
    "brickognize_enabled",
    "rss_news_enabled",
    "print_labels_enabled",
    "webhooks_enabled",
    "webhook_on_missing",
    "webhook_on_loan_overdue",
)

SECRET_SETTING_KEYS: tuple[str, ...] = (
    "rebrickable_api_key",
    "brickset_api_key",
    "discord_webhook_url",
    "telegram_bot_token",
)

WAREHOUSE_SETTING_KEYS: tuple[str, ...] = (
    tuple(BOOL_SETTING_KEYS)
    + tuple(SECRET_SETTING_KEYS)
    + (
        "rss_sources",
        "rss_feeds",
        "custom_search_providers",
        "label_templates",
        "b3_brands_seeded",
        "base_currency",
        "active_currencies_json",
        "exchange_rate_provider",
        "manual_exchange_rates_json",
        "telegram_chat_id",
    )
)

VALID_RSS_SOURCES: frozenset[str] = frozenset(
    {"newelementary", "brothersbrick", "jaysbrickblog", "thebrickfan"}
)

DEFAULT_RSS_FEEDS: list[dict[str, object]] = [
    {
        "id": "newelementary",
        "name": "New Elementary",
        "url": "https://follow.it/newelementary/rss",
        "enabled": True,
    },
    {
        "id": "brothersbrick",
        "name": "The Brothers Brick",
        "url": "https://www.brothers-brick.com/feed/",
        "enabled": True,
    },
    {
        "id": "jaysbrickblog",
        "name": "Jay's Brick Blog",
        "url": "https://jaysbrickblog.com/feed/",
        "enabled": True,
    },
    {
        "id": "thebrickfan",
        "name": "The Brick Fan",
        "url": "https://www.thebrickfan.com/feed/",
        "enabled": True,
    },
]

VALID_SEARCH_PROVIDER_SCOPES: frozenset[str] = frozenset({"part", "set", "both"})

DEFAULT_SEARCH_PROVIDERS: list[dict[str, object]] = [
    {
        "id": "bricklink_part",
        "name": "BrickLink",
        "url_template": "https://www.bricklink.com/v2/catalog/catalogitem.page?P={code}",
        "scope": "part",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "bricklink_set",
        "name": "BrickLink",
        "url_template": "https://www.bricklink.com/v2/catalog/catalogitem.page?S={set_num}",
        "scope": "set",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "brickowl",
        "name": "BrickOwl",
        "url_template": "https://www.brickowl.com/search/catalog?query={query}",
        "scope": "both",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "bricksdirect",
        "name": "BricksDirect (TR)",
        "url_template": "https://bricksdirect.com.tr/tr/arama?s={query}",
        "url_template_en": "https://bricksdirect.com.tr/en/search?s={query}",
        "scope": "both",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "rebrickable_part",
        "name": "Rebrickable",
        "url_template": "https://rebrickable.com/parts/{code}/",
        "scope": "part",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "rebrickable_set",
        "name": "Rebrickable",
        "url_template": "https://rebrickable.com/sets/{set_num}/",
        "scope": "set",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "brickset_part",
        "name": "Brickset",
        "url_template": "https://brickset.com/parts/design-{code}",
        "scope": "part",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "brickset_set",
        "name": "Brickset",
        "url_template": "https://brickset.com/sets/{set_num}",
        "scope": "set",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "brickarchitect_part",
        "name": "Brick Architect",
        "url_template": "https://brickarchitect.com/parts/search/?q={query}",
        "scope": "part",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "brickarchitect_set",
        "name": "Brick Architect",
        "url_template": "https://brickarchitect.com/?s={query}",
        "scope": "set",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "webuybricks",
        "name": "WeBuyBricks",
        "url_template": "https://www.webuybricks.co.uk/",
        "scope": "both",
        "builtin": True,
        "enabled": True,
    },
    {
        "id": "lego_instructions",
        "name": "LEGO Building Instructions",
        "url_template": "https://www.lego.com/service/buildinginstructions/{code}",
        "scope": "set",
        "builtin": True,
        "enabled": True,
    },
]

DEFAULT_BRANDING: dict[str, str] = {
    "brand_name": "Brick Inventory",
    "tagline_tr": "LEGO, Unico ve diğer yapı blokları için parça, set, eksik parça, kaynak ve emanet yönetimi",
    "tagline_en": "Parts, sets, missing pieces, acquisition sources, and loan tracking for LEGO, Unico, and other building blocks",
    "taglines_json": "{}",
    "theme_color": "#d92323",
    "logo_photo_id": "",
    "operator_name": "",
    "contact_email": "",
    "social_url": "",
    "disclaimer_tr": "LEGO®, Unico, Sluban, Mega Bloks ve diğer tüm marka adları ilgili sahiplerinin tescilli markalarıdır. Bu platform bağımsızdır ve söz konusu markalarla resmi bir bağlantısı yoktur.",
    "disclaimer_en": "LEGO®, Unico, Sluban, Mega Bloks, and all other brand names are registered trademarks of their respective owners. This platform is independent and not affiliated with or endorsed by them.",
    "disclaimers_json": "{}",
}

VALID_LABEL_PAPER_MODES: frozenset[str] = frozenset({"sheet", "roll"})
VALID_BARCODE_TYPES: tuple[str, ...] = ("qr", "code128", "code39", "ean13", "none")

LABEL_FIELD_KEYS: tuple[str, ...] = (
    "brand_header",
    "photo",
    "brand_code",
    "name",
    "color",
    "qty",
    "storage",
    "category",
    "custom_text",
)

DEFAULT_LABEL_TEMPLATES: list[dict[str, object]] = [
    {
        "id": "tanex_tw2024",
        "name": "Tanex TW-2024 (A4 3x8 · 70x37 mm)",
        "paper_mode": "sheet",
        "page_width_mm": 210.0,
        "page_height_mm": 297.0,
        "label_width_mm": 70.0,
        "label_height_mm": 37.0,
        "columns": 3,
        "rows": 8,
        "margin_top_mm": 0.5,
        "margin_left_mm": 0.0,
        "gap_x_mm": 0.0,
        "gap_y_mm": 0.0,
        "font_size_pt": 8.5,
        "show_border": True,
        "barcode_type": "qr",
        "show_qr": True,
        "qr_size_mm": 16.0,
        "fields": {
            "brand_header": False,
            "photo": True,
            "brand_code": True,
            "name": True,
            "color": True,
            "qty": True,
            "storage": True,
            "category": False,
            "custom_text": False,
        },
        "custom_text": "",
        "is_default": True,
    },
    {
        "id": "tanex_tw2021",
        "name": "Tanex TW-2021 (A4 3x7 · 70x42.3 mm)",
        "paper_mode": "sheet",
        "page_width_mm": 210.0,
        "page_height_mm": 297.0,
        "label_width_mm": 70.0,
        "label_height_mm": 42.3,
        "columns": 3,
        "rows": 7,
        "margin_top_mm": 0.4,
        "margin_left_mm": 0.0,
        "gap_x_mm": 0.0,
        "gap_y_mm": 0.0,
        "font_size_pt": 9.0,
        "show_border": True,
        "barcode_type": "qr",
        "show_qr": True,
        "qr_size_mm": 18.0,
        "fields": {
            "brand_header": False,
            "photo": True,
            "brand_code": True,
            "name": True,
            "color": True,
            "qty": True,
            "storage": True,
            "category": False,
            "custom_text": False,
        },
        "custom_text": "",
        "is_default": False,
    },
    {
        "id": "tanex_tw2016",
        "name": "Tanex TW-2016 (A4 2x8 · 99.1x34 mm)",
        "paper_mode": "sheet",
        "page_width_mm": 210.0,
        "page_height_mm": 297.0,
        "label_width_mm": 99.1,
        "label_height_mm": 34.0,
        "columns": 2,
        "rows": 8,
        "margin_top_mm": 12.5,
        "margin_left_mm": 4.7,
        "gap_x_mm": 2.5,
        "gap_y_mm": 0.0,
        "font_size_pt": 9.0,
        "show_border": True,
        "barcode_type": "qr",
        "show_qr": True,
        "qr_size_mm": 18.0,
        "fields": {
            "brand_header": True,
            "photo": True,
            "brand_code": True,
            "name": True,
            "color": True,
            "qty": True,
            "storage": True,
            "category": True,
            "custom_text": False,
        },
        "custom_text": "",
        "is_default": False,
    },
    {
        "id": "avery_l7160",
        "name": "Avery L7160 (A4 3x7 · 63.5x38.1 mm)",
        "paper_mode": "sheet",
        "page_width_mm": 210.0,
        "page_height_mm": 297.0,
        "label_width_mm": 63.5,
        "label_height_mm": 38.1,
        "columns": 3,
        "rows": 7,
        "margin_top_mm": 15.1,
        "margin_left_mm": 7.2,
        "gap_x_mm": 2.5,
        "gap_y_mm": 0.0,
        "font_size_pt": 8.5,
        "show_border": True,
        "barcode_type": "qr",
        "show_qr": True,
        "qr_size_mm": 16.0,
        "fields": {
            "brand_header": False,
            "photo": True,
            "brand_code": True,
            "name": True,
            "color": True,
            "qty": True,
            "storage": True,
            "category": False,
            "custom_text": False,
        },
        "custom_text": "",
        "is_default": False,
    },
    {
        "id": "thermal_62x29",
        "name": "Thermal 62x29 mm",
        "paper_mode": "roll",
        "page_width_mm": 62.0,
        "page_height_mm": 29.0,
        "label_width_mm": 62.0,
        "label_height_mm": 29.0,
        "columns": 1,
        "rows": 1,
        "margin_top_mm": 1.0,
        "margin_left_mm": 1.0,
        "gap_x_mm": 0.0,
        "gap_y_mm": 0.0,
        "font_size_pt": 8.0,
        "show_border": False,
        "barcode_type": "qr",
        "show_qr": True,
        "qr_size_mm": 16.0,
        "fields": {
            "brand_header": False,
            "photo": False,
            "brand_code": True,
            "name": True,
            "color": True,
            "qty": True,
            "storage": True,
            "category": False,
            "custom_text": False,
        },
        "custom_text": "",
        "is_default": False,
    },
    {
        "id": "thermal_100x50",
        "name": "Thermal 100x50 mm",
        "paper_mode": "roll",
        "page_width_mm": 100.0,
        "page_height_mm": 50.0,
        "label_width_mm": 100.0,
        "label_height_mm": 50.0,
        "columns": 1,
        "rows": 1,
        "margin_top_mm": 2.0,
        "margin_left_mm": 2.0,
        "gap_x_mm": 0.0,
        "gap_y_mm": 0.0,
        "font_size_pt": 10.0,
        "show_border": True,
        "barcode_type": "qr",
        "show_qr": True,
        "qr_size_mm": 24.0,
        "fields": {
            "brand_header": True,
            "photo": True,
            "brand_code": True,
            "name": True,
            "color": True,
            "qty": True,
            "storage": True,
            "category": True,
            "custom_text": True,
        },
        "custom_text": "",
        "is_default": False,
    },
]

BRANDING_DB_KEYS: dict[str, str] = {
    "brand_name": "brand_name",
    "tagline_tr": "brand_tagline_tr",
    "tagline_en": "brand_tagline_en",
    "taglines_json": "brand_taglines_json",
    "theme_color": "brand_theme_color",
    "logo_photo_id": "brand_logo_photo_id",
    "operator_name": "brand_operator_name",
    "contact_email": "brand_contact_email",
    "social_url": "brand_social_url",
    "disclaimer_tr": "brand_disclaimer_tr",
    "disclaimer_en": "brand_disclaimer_en",
    "disclaimers_json": "brand_disclaimers_json",
}


def is_protected_lookup(category: str, value: str) -> bool:
    """Check if a lookup option is protected from deletion."""
    return value in PROTECTED_LOOKUPS.get(category, set())


def tr_lower(text: str) -> str:
    """Turkish-aware lowercase conversion handling İ -> i and I -> ı."""
    return text.replace("İ", "i").replace("I", "ı").lower()


def get_connection(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    # Set links are soft references supporting '-', 'UNKNOWN', and standalone sets.
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def connection_scope(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Execute a block inside an explicit BEGIN IMMEDIATE transaction when not already in one."""
    started = False
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
        started = True
    try:
        yield
        if started and conn.in_transaction:
            conn.commit()
    except Exception:
        if started and conn.in_transaction:
            conn.rollback()
        raise


_LOOKUP_OPTIONS_DDL = """
CREATE TABLE {if_not_exists}{table} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    warehouse_id INTEGER NOT NULL DEFAULT 1,
    category TEXT NOT NULL,
    value TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    parent_key TEXT DEFAULT '',
    label_tr TEXT DEFAULT '',
    label_en TEXT DEFAULT '',
    labels_json TEXT DEFAULT '{{}}',
    UNIQUE(warehouse_id, category, value)
);
"""

_SETS_DDL = """
CREATE TABLE {if_not_exists}{table} (
    warehouse_id INTEGER NOT NULL DEFAULT 1,
    set_code TEXT NOT NULL,
    brand TEXT NOT NULL,
    set_name TEXT NOT NULL,
    theme_series TEXT DEFAULT '',
    year INTEGER,
    catalog_part_count INTEGER,
    completeness_status TEXT NOT NULL DEFAULT 'Missing Parts',
    box_manual TEXT NOT NULL DEFAULT 'None',
    storage_location TEXT DEFAULT '',
    location_id INTEGER,
    notes TEXT DEFAULT '',
    photo_id TEXT DEFAULT '',
    source_type TEXT DEFAULT '',
    source_date TEXT DEFAULT '',
    source_person_place TEXT DEFAULT '',
    purchase_price REAL,
    currency TEXT DEFAULT 'USD',
    purchase_exchange_rate REAL,
    purchase_rate_base TEXT DEFAULT '',
    receipt_photo_id TEXT DEFAULT '',
    source_note TEXT DEFAULT '',
    inventory_status TEXT NOT NULL DEFAULT 'Active',
    trade_given_description TEXT DEFAULT '',
    trade_removal_id INTEGER,
    barcode TEXT DEFAULT '',
    compatibility_system TEXT DEFAULT 'Standard / System',
    manual_pdf_id TEXT DEFAULT '',
    manual_url TEXT DEFAULT '',
    current_value REAL,
    eol_status TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (warehouse_id, set_code)
);
"""

_PARTS_DDL = """
CREATE TABLE {if_not_exists}{table} (
    warehouse_id INTEGER NOT NULL DEFAULT 1,
    part_id TEXT NOT NULL,
    brand TEXT NOT NULL,
    part_code TEXT NOT NULL,
    part_name TEXT NOT NULL,
    color TEXT DEFAULT '',
    color_family TEXT DEFAULT '',
    category TEXT NOT NULL,
    set_connection TEXT NOT NULL,
    linked_set_code TEXT DEFAULT '-',
    quantity INTEGER NOT NULL DEFAULT 0,
    target_quantity INTEGER,
    storage_location TEXT DEFAULT '',
    location_id INTEGER,
    condition TEXT NOT NULL DEFAULT 'Good',
    notes TEXT DEFAULT '',
    photo_id TEXT DEFAULT '',
    source_type TEXT DEFAULT '',
    source_date TEXT DEFAULT '',
    source_person_place TEXT DEFAULT '',
    purchase_price REAL,
    currency TEXT DEFAULT 'USD',
    purchase_exchange_rate REAL,
    purchase_rate_base TEXT DEFAULT '',
    receipt_photo_id TEXT DEFAULT '',
    source_note TEXT DEFAULT '',
    inventory_status TEXT NOT NULL DEFAULT 'Active',
    trade_given_description TEXT DEFAULT '',
    trade_removal_id INTEGER,
    barcode TEXT DEFAULT '',
    compatibility_system TEXT DEFAULT 'Standard / System',
    PRIMARY KEY (warehouse_id, part_id)
);
"""

_MISSING_PARTS_DDL = """
CREATE TABLE {if_not_exists}{table} (
    warehouse_id INTEGER NOT NULL DEFAULT 1,
    missing_id TEXT NOT NULL,
    related_set_code TEXT DEFAULT 'UNKNOWN',
    brand TEXT NOT NULL,
    part_code TEXT DEFAULT '',
    part_name TEXT NOT NULL,
    color TEXT DEFAULT '',
    color_family TEXT DEFAULT '',
    missing_quantity INTEGER NOT NULL DEFAULT 1,
    procurement_status TEXT NOT NULL DEFAULT 'Missing / Searching',
    priority TEXT NOT NULL DEFAULT 'Medium',
    detected_date TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    compatibility_system TEXT DEFAULT 'Standard / System',
    PRIMARY KEY (warehouse_id, missing_id)
);
"""

_INVENTORY_REMOVALS_DDL = """
CREATE TABLE {if_not_exists}{table} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    warehouse_id INTEGER NOT NULL DEFAULT 1,
    item_type TEXT NOT NULL,
    item_id TEXT NOT NULL,
    item_name TEXT NOT NULL,
    brand TEXT DEFAULT '',
    color TEXT DEFAULT '',
    quantity INTEGER NOT NULL DEFAULT 1,
    reason TEXT NOT NULL,
    related_person_place TEXT DEFAULT '',
    removal_date TEXT NOT NULL,
    notes TEXT DEFAULT '',
    is_full_removal INTEGER NOT NULL DEFAULT 1,
    is_restored INTEGER NOT NULL DEFAULT 0,
    sale_price REAL,
    currency TEXT DEFAULT 'USD',
    trade_received_description TEXT DEFAULT '',
    linked_item_type TEXT DEFAULT '',
    linked_item_id TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""

_LOANS_DDL = """
CREATE TABLE {if_not_exists}{table} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    warehouse_id INTEGER NOT NULL DEFAULT 1,
    item_type TEXT NOT NULL,
    item_id TEXT NOT NULL,
    loan_type TEXT NOT NULL DEFAULT 'Loaned to Person',
    recipient_or_location TEXT NOT NULL,
    contact TEXT DEFAULT '',
    quantity INTEGER NOT NULL DEFAULT 1,
    loan_date TEXT NOT NULL,
    expected_return_date TEXT DEFAULT '',
    return_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'On Loan',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""

_D1_REBUILD_TABLES: tuple[tuple[str, str], ...] = (
    ("lookup_options", _LOOKUP_OPTIONS_DDL),
    ("sets", _SETS_DDL),
    ("parts", _PARTS_DDL),
    ("missing_parts", _MISSING_PARTS_DDL),
)

_LEGACY_COLUMN_RENAMES: dict[str, tuple[tuple[str, str], ...]] = {
    "parts": (
        ("kayit_id", "part_id"),
        ("marka", "brand"),
        ("parca_kodu", "part_code"),
        ("parca_adi", "part_name"),
        ("renk", "color"),
        ("renk_ailesi", "color_family"),
        ("kategori", "category"),
        ("set_baglantisi", "set_connection"),
        ("bagli_set_kodu", "linked_set_code"),
        ("mevcut_adet", "quantity"),
        ("hedef_adet", "target_quantity"),
        ("saklama_yeri", "storage_location"),
        ("kondisyon", "condition"),
        ("notlar", "notes"),
        ("foto_id", "photo_id"),
        ("kaynak_turu", "source_type"),
        ("kaynak_tarihi", "source_date"),
        ("kaynak_kisi_yer", "source_person_place"),
        ("satin_alma_fiyati", "purchase_price"),
        ("para_birimi", "currency"),
        ("satin_alma_kuru", "purchase_exchange_rate"),
        ("satin_alma_kur_bazi", "purchase_rate_base"),
        ("fatura_foto_id", "receipt_photo_id"),
        ("kaynak_notu", "source_note"),
        ("envanter_durumu", "inventory_status"),
        ("takas_verilen_aciklama", "trade_given_description"),
        ("takas_cikis_id", "trade_removal_id"),
        ("barkod", "barcode"),
        ("uyumluluk_sistemi", "compatibility_system"),
    ),
    "sets": (
        ("set_kodu", "set_code"),
        ("marka", "brand"),
        ("set_adi", "set_name"),
        ("tema_seri", "theme_series"),
        ("yil", "year"),
        ("katalog_parca_sayisi", "catalog_part_count"),
        ("tamlik_durumu", "completeness_status"),
        ("kutu_kitapcik", "box_manual"),
        ("saklama_yeri", "storage_location"),
        ("notlar", "notes"),
        ("foto_id", "photo_id"),
        ("kaynak_turu", "source_type"),
        ("kaynak_tarihi", "source_date"),
        ("kaynak_kisi_yer", "source_person_place"),
        ("satin_alma_fiyati", "purchase_price"),
        ("para_birimi", "currency"),
        ("satin_alma_kuru", "purchase_exchange_rate"),
        ("satin_alma_kur_bazi", "purchase_rate_base"),
        ("fatura_foto_id", "receipt_photo_id"),
        ("kaynak_notu", "source_note"),
        ("envanter_durumu", "inventory_status"),
        ("takas_verilen_aciklama", "trade_given_description"),
        ("takas_cikis_id", "trade_removal_id"),
        ("barkod", "barcode"),
        ("uyumluluk_sistemi", "compatibility_system"),
        ("kilavuz_pdf_id", "manual_pdf_id"),
        ("kilavuz_url", "manual_url"),
        ("guncel_deger", "current_value"),
        ("eol_durumu", "eol_status"),
    ),
    "missing_parts": (
        ("eksik_id", "missing_id"),
        ("ilgili_set_kodu", "related_set_code"),
        ("marka", "brand"),
        ("parca_kodu", "part_code"),
        ("parca_adi", "part_name"),
        ("renk", "color"),
        ("renk_ailesi", "color_family"),
        ("eksik_adet", "missing_quantity"),
        ("temin_durumu", "procurement_status"),
        ("oncelik", "priority"),
        ("tespit_tarihi", "detected_date"),
        ("notlar", "notes"),
        ("uyumluluk_sistemi", "compatibility_system"),
    ),
    "loans": (
        ("emanet_turu", "loan_type"),
        ("kime_veya_nereye", "recipient_or_location"),
        ("iletisim", "contact"),
        ("adet", "quantity"),
        ("verilis_tarihi", "loan_date"),
        ("beklenen_iade_tarihi", "expected_return_date"),
        ("iade_tarihi", "return_date"),
        ("durum", "status"),
        ("notlar", "notes"),
    ),
    "inventory_removals": (
        ("marka", "brand"),
        ("renk", "color"),
        ("adet", "quantity"),
        ("neden", "reason"),
        ("ilgili_kisi_yer", "related_person_place"),
        ("tarih", "removal_date"),
        ("notlar", "notes"),
        ("tam_cikis", "is_full_removal"),
        ("geri_alindi", "is_restored"),
        ("satis_fiyati", "sale_price"),
        ("para_birimi", "currency"),
        ("takas_karsiligi", "trade_received_description"),
        ("bagli_kayit_turu", "linked_item_type"),
        ("bagli_kayit_id", "linked_item_id"),
    ),
}

_LEGACY_CATEGORY_MAP: dict[str, str] = {
    "Markalar": "Brands",
    "Uyumluluk Sistemi": "Compatibility System",
    "Kategoriler": "Categories",
    "Set Bağlantısı": "Set Connection",
    "Kondisyon": "Condition",
    "Set Tamlık Durumu": "Set Completeness",
    "Kutu / Kitapçık": "Box / Manual",
    "Temin Durumu": "Procurement Status",
    "Öncelik": "Priority",
    "Kaynak Türü": "Source Type",
    "Çıkış Nedeni": "Removal Reason",
    "Emanet Türü": "Loan Type",
    "Renk Tonları": "Color Shades",
}

_LEGACY_VALUE_MAP: dict[str, str] = {
    "Diğer": "Other",
    "Standart / System": "Standard / System",
    "Standart / Sistem": "Standard / System",
    "Duplo / Büyük Blok": "Duplo / Large Block",
    "Minifigür": "Minifigure",
    "Pencere / Kapı": "Window / Door",
    "Tekerlek / Araç": "Wheel / Vehicle",
    "Bitki / Aksesuar": "Plant / Accessory",
    "Sete Ait": "Belongs to Set",
    "Serbest / Tekil Parça": "Loose / Single Part",
    "Bilinmiyor (Seti Belirsiz)": "Unknown (Unspecified Set)",
    "Çok İyi": "Very Good",
    "Yeni / Sıfır": "Very Good",
    "İyi": "Good",
    "Yıpranmış": "Worn",
    "Kırık / Hasarlı": "Broken / Damaged",
    "Tam": "Complete",
    "Eksik Parçalı": "Missing Parts",
    "Kurulu": "Built",
    "Dağıtılmış / Parçalar Karışık": "Disassembled / Mixed Parts",
    "Kutu Açılmadı": "Sealed Box",
    "Kutu + Kitapçık": "Box + Manual",
    "Sadece Kitapçık": "Manual Only",
    "Sadece Kutu": "Box Only",
    "Yok": "None",
    "Eksik / Aranıyor": "Missing / Searching",
    "Sipariş Verildi": "Ordered",
    "Bulundu / Tamamlandı": "Found / Completed",
    "Yedek ile İdare Edildi": "Substituted with Spare",
    "Yüksek": "High",
    "Orta": "Medium",
    "Düşük": "Low",
    "Satın Alma": "Purchase",
    "Hediye": "Gift",
    "Bulundu": "Found",
    "Takas": "Trade",
    "Kırıldı / Çöpe Atıldı": "Broken / Discarded",
    "Hediye Edildi": "Gifted",
    "Kayıp / Bulunamıyor": "Lost / Missing",
    "Satıldı": "Sold",
    "Takas Edildi": "Traded",
    "Hatalı Kayıt (Kalıcı Sil)": "Erroneous Entry (Delete Permanently)",
    "Kişiye Emanet": "Loaned to Person",
    "Geçici Konum": "Temporary Location",
    "Emanette": "On Loan",
    "İade Edildi": "Returned",
    "Aktif": "Active",
    "Çıkarıldı": "Removed",
    "BİLİNMİYOR": "UNKNOWN",
}

_LEGACY_SET_SENTINEL_MAP: dict[str, str] = {
    "BİLİNMİYOR": "UNKNOWN",
    "Bilinmiyor": "UNKNOWN",
    "bilinmiyor": "UNKNOWN",
    "bılınmıyor": "UNKNOWN",
}

_LEGACY_DEFAULT_VALUES: frozenset[str] = frozenset(
    {
        "'Aktif'",
        "'İyi'",
        "'Eksik Parçalı'",
        "'Yok'",
        "'BİLİNMİYOR'",
        "'Eksik / Aranıyor'",
        "'Orta'",
        "'Kişiye Emanet'",
        "'Emanette'",
        "'Standart / System'",
        "'Standart / Sistem'",
    }
)


def _rebuild_tables_with_legacy_defaults(conn: sqlite3.Connection) -> None:
    """Rebuild tables whose column DEFAULT clauses still carry legacy Turkish or TRY defaults."""
    targets: tuple[tuple[str, str], ...] = (
        ("parts", _PARTS_DDL),
        ("sets", _SETS_DDL),
        ("missing_parts", _MISSING_PARTS_DDL),
        ("loans", _LOANS_DDL),
        ("inventory_removals", _INVENTORY_REMOVALS_DDL),
    )
    for tbl, ddl_tpl in targets:
        cols_info = conn.execute(f"PRAGMA table_info({tbl})").fetchall()
        if not cols_info:
            continue
        has_legacy_default = any(
            (r[4] in _LEGACY_DEFAULT_VALUES)
            or (r[1] in ("para_birimi", "currency") and r[4] == "'TRY'")
            for r in cols_info
        )
        if not has_legacy_default:
            continue
        existing_col_names = {r[1] for r in cols_info}
        tmp_tbl = f"{tbl}_legacy_dflt_new"
        conn.execute(f"DROP TABLE IF EXISTS {tmp_tbl}")
        conn.execute(ddl_tpl.format(if_not_exists="", table=tmp_tbl))
        new_col_names = [
            r[1] for r in conn.execute(f"PRAGMA table_info({tmp_tbl})").fetchall()
        ]
        shared_cols = [c for c in new_col_names if c in existing_col_names]
        cols_sql = ", ".join(shared_cols)
        conn.execute(f"INSERT INTO {tmp_tbl} ({cols_sql}) SELECT {cols_sql} FROM {tbl}")
        conn.execute(f"DROP TABLE {tbl}")
        conn.execute(f"ALTER TABLE {tmp_tbl} RENAME TO {tbl}")


def _rename_legacy_columns(conn: sqlite3.Connection) -> None:
    """Losslessly rename legacy Turkish SQLite columns to canonical English names."""
    for tbl, pairs in _LEGACY_COLUMN_RENAMES.items():
        existing_cols = {
            r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()
        }
        if not existing_cols:
            continue
        for old_col, new_col in pairs:
            if old_col in existing_cols and new_col not in existing_cols:
                conn.execute(f"ALTER TABLE {tbl} RENAME COLUMN {old_col} TO {new_col}")
                existing_cols.discard(old_col)
                existing_cols.add(new_col)


def _migrate_column_values(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    mapping: dict[str, str],
) -> None:
    """Idempotently normalize legacy Turkish values in a single table column."""
    present = {
        r[0]
        for r in conn.execute(
            f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL AND {column} != ''"
        ).fetchall()
    }
    for old_val in present:
        new_val = mapping.get(old_val)
        if new_val and new_val != old_val:
            conn.execute(
                f"UPDATE {table} SET {column} = ? WHERE {column} = ?",
                (new_val, old_val),
            )


def _migrate_legacy_lookup_options(conn: sqlite3.Connection) -> None:
    """Normalize legacy Turkish lookup categories/values while handling UNIQUE collisions."""
    lo_rows = conn.execute(
        "SELECT id, warehouse_id, category, value, parent_key, label_tr, label_en, labels_json "
        "FROM lookup_options ORDER BY id"
    ).fetchall()
    for row in lo_rows:
        old_cat = row["category"]
        old_val = row["value"]
        new_cat = _LEGACY_CATEGORY_MAP.get(old_cat, old_cat)
        new_val = _LEGACY_VALUE_MAP.get(old_val, old_val)
        if new_cat == old_cat and new_val == old_val:
            continue
        existing = conn.execute(
            "SELECT id, parent_key, label_tr, label_en, labels_json FROM lookup_options "
            "WHERE warehouse_id = ? AND category = ? AND value = ?",
            (row["warehouse_id"], new_cat, new_val),
        ).fetchone()
        if existing and existing["id"] != row["id"]:
            merged_parent = existing["parent_key"] or row["parent_key"] or ""
            merged_tr = existing["label_tr"] or row["label_tr"] or ""
            merged_en = existing["label_en"] or row["label_en"] or ""
            merged_json = (
                existing["labels_json"]
                if existing["labels_json"] not in ("", "{}")
                else (row["labels_json"] or "{}")
            )
            conn.execute(
                "UPDATE lookup_options SET parent_key = ?, label_tr = ?, label_en = ?, labels_json = ? "
                "WHERE id = ?",
                (merged_parent, merged_tr, merged_en, merged_json, existing["id"]),
            )
            conn.execute("DELETE FROM lookup_options WHERE id = ?", (row["id"],))
        else:
            conn.execute(
                "UPDATE lookup_options SET category = ?, value = ? WHERE id = ?",
                (new_cat, new_val, row["id"]),
            )


def _migrate_legacy_values(conn: sqlite3.Connection) -> None:
    """Idempotently normalize legacy Turkish lookup values and statuses across all tables."""
    _migrate_legacy_lookup_options(conn)
    for col in (
        "brand",
        "compatibility_system",
        "category",
        "set_connection",
        "condition",
        "source_type",
        "inventory_status",
    ):
        _migrate_column_values(conn, "parts", col, _LEGACY_VALUE_MAP)
    _migrate_column_values(conn, "parts", "linked_set_code", _LEGACY_SET_SENTINEL_MAP)

    for col in (
        "brand",
        "compatibility_system",
        "completeness_status",
        "box_manual",
        "source_type",
        "inventory_status",
    ):
        _migrate_column_values(conn, "sets", col, _LEGACY_VALUE_MAP)

    for col in ("brand", "compatibility_system", "procurement_status", "priority"):
        _migrate_column_values(conn, "missing_parts", col, _LEGACY_VALUE_MAP)
    _migrate_column_values(conn, "missing_parts", "related_set_code", _LEGACY_SET_SENTINEL_MAP)

    for col in ("loan_type", "status"):
        _migrate_column_values(conn, "loans", col, _LEGACY_VALUE_MAP)

    for col in ("brand", "reason"):
        _migrate_column_values(conn, "inventory_removals", col, _LEGACY_VALUE_MAP)


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL DEFAULT '',
            email TEXT DEFAULT '',
            password_hash TEXT NOT NULL,
            is_platform_admin INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            active_warehouse_id INTEGER NOT NULL DEFAULT 1,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS warehouses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT NOT NULL UNIQUE,
            description TEXT DEFAULT '',
            owner_user_id INTEGER,
            visibility_matrix_json TEXT NOT NULL DEFAULT '{{}}',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS warehouse_members (
            warehouse_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL DEFAULT 'viewer',
            created_at TEXT NOT NULL,
            PRIMARY KEY (warehouse_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS warehouse_settings (
            warehouse_id INTEGER NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (warehouse_id, key)
        );

        CREATE TABLE IF NOT EXISTS storage_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            warehouse_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(warehouse_id, code)
        );

        {_LOOKUP_OPTIONS_DDL.format(if_not_exists="IF NOT EXISTS ", table="lookup_options")}
        {_SETS_DDL.format(if_not_exists="IF NOT EXISTS ", table="sets")}
        {_PARTS_DDL.format(if_not_exists="IF NOT EXISTS ", table="parts")}
        {_MISSING_PARTS_DDL.format(if_not_exists="IF NOT EXISTS ", table="missing_parts")}

        CREATE TABLE IF NOT EXISTS photos (
            id TEXT PRIMARY KEY,
            warehouse_id INTEGER NOT NULL DEFAULT 1,
            mime_type TEXT NOT NULL,
            data BLOB NOT NULL,
            byte_size INTEGER NOT NULL,
            width INTEGER,
            height INTEGER,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS manuals (
            id TEXT PRIMARY KEY,
            warehouse_id INTEGER NOT NULL DEFAULT 1,
            filename TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            data BLOB NOT NULL,
            byte_size INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );

        {_INVENTORY_REMOVALS_DDL.format(if_not_exists="IF NOT EXISTS ", table="inventory_removals")}
        {_LOANS_DDL.format(if_not_exists="IF NOT EXISTS ", table="loans")}

        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS exchange_rates_cache (
            base_currency TEXT PRIMARY KEY,
            rates_json TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'frankfurter'
        );

        CREATE TABLE IF NOT EXISTS historical_rates_cache (
            cache_key TEXT PRIMARY KEY,
            rates_json TEXT NOT NULL,
            effective_date TEXT NOT NULL DEFAULT '',
            fetched_at TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'frankfurter'
        );
        """
    )

    _rename_legacy_columns(conn)

    for tbl in ("parts", "sets"):
        existing_cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        for col_name, col_def in _MIGRATION_COLUMNS:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col_name} {col_def}")
    set_cols = {r[1] for r in conn.execute("PRAGMA table_info(sets)").fetchall()}
    for col_name, col_def in (
        ("manual_pdf_id", "TEXT DEFAULT ''"),
        ("manual_url", "TEXT DEFAULT ''"),
        ("current_value", "REAL"),
        ("eol_status", "TEXT NOT NULL DEFAULT ''"),
    ):
        if col_name not in set_cols:
            conn.execute(f"ALTER TABLE sets ADD COLUMN {col_name} {col_def}")
    missing_cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_parts)").fetchall()}
    if "compatibility_system" not in missing_cols:
        conn.execute(
            "ALTER TABLE missing_parts ADD COLUMN compatibility_system TEXT DEFAULT 'Standard / System'"
        )
    for tbl in ("parts", "missing_parts"):
        t_cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        if "color_family" not in t_cols:
            conn.execute(f"ALTER TABLE {tbl} ADD COLUMN color_family TEXT DEFAULT ''")
    lo_cols = {r[1] for r in conn.execute("PRAGMA table_info(lookup_options)").fetchall()}
    for col_name, col_def in (
        ("parent_key", "TEXT DEFAULT ''"),
        ("label_tr", "TEXT DEFAULT ''"),
        ("label_en", "TEXT DEFAULT ''"),
        ("labels_json", "TEXT DEFAULT '{}'"),
    ):
        if col_name not in lo_cols:
            conn.execute(f"ALTER TABLE lookup_options ADD COLUMN {col_name} {col_def}")
    rem_cols = {r[1] for r in conn.execute("PRAGMA table_info(inventory_removals)").fetchall()}
    for col_name, col_def in (
        ("sale_price", "REAL"),
        ("currency", "TEXT DEFAULT 'USD'"),
        ("trade_received_description", "TEXT DEFAULT ''"),
        ("linked_item_type", "TEXT DEFAULT ''"),
        ("linked_item_id", "TEXT DEFAULT ''"),
    ):
        if col_name not in rem_cols:
            conn.execute(f"ALTER TABLE inventory_removals ADD COLUMN {col_name} {col_def}")

    for tbl in ("photos", "manuals", "inventory_removals", "loans"):
        t_cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        if "warehouse_id" not in t_cols:
            conn.execute(f"ALTER TABLE {tbl} ADD COLUMN warehouse_id INTEGER NOT NULL DEFAULT 1")

    for tbl, ddl_tpl in _D1_REBUILD_TABLES:
        existing_col_names = [r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
        if "warehouse_id" in existing_col_names:
            continue
        tmp_tbl = f"{tbl}_d1_new"
        conn.execute(f"DROP TABLE IF EXISTS {tmp_tbl}")
        conn.execute(ddl_tpl.format(if_not_exists="", table=tmp_tbl))
        new_col_names = [r[1] for r in conn.execute(f"PRAGMA table_info({tmp_tbl})").fetchall()]
        shared_cols = [c for c in new_col_names if c != "warehouse_id" and c in existing_col_names]
        insert_cols = ", ".join(["warehouse_id", *shared_cols])
        select_cols = ", ".join(["1", *shared_cols])
        conn.execute(f"INSERT INTO {tmp_tbl} ({insert_cols}) SELECT {select_cols} FROM {tbl}")
        conn.execute(f"DROP TABLE {tbl}")
        conn.execute(f"ALTER TABLE {tmp_tbl} RENAME TO {tbl}")

    _rebuild_tables_with_legacy_defaults(conn)

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO warehouses (
            id, name, slug, description, owner_user_id, visibility_matrix_json, created_at
        ) VALUES (?, ?, ?, '', NULL, ?, ?)
        """,
        (
            DEFAULT_WAREHOUSE_ID,
            DEFAULT_WAREHOUSE_NAME,
            DEFAULT_WAREHOUSE_SLUG,
            json.dumps(DEFAULT_VISIBILITY_MATRIX),
            now_iso,
        ),
    )
    slug_taken = conn.execute(
        "SELECT 1 FROM warehouses WHERE slug = ? AND id != ?",
        (DEFAULT_WAREHOUSE_SLUG, DEFAULT_WAREHOUSE_ID),
    ).fetchone()
    if not slug_taken:
        conn.execute(
            """
            UPDATE warehouses
            SET name = ?, slug = ?
            WHERE id = ? AND name = 'Ana Depo' AND slug = 'ana-depo'
            """,
            (DEFAULT_WAREHOUSE_NAME, DEFAULT_WAREHOUSE_SLUG, DEFAULT_WAREHOUSE_ID),
        )

    wh_placeholders = ",".join("?" for _ in WAREHOUSE_SETTING_KEYS)
    wh1_settings_cnt = conn.execute(
        "SELECT COUNT(*) FROM warehouse_settings WHERE warehouse_id = ?",
        (DEFAULT_WAREHOUSE_ID,),
    ).fetchone()[0]
    if wh1_settings_cnt == 0:
        conn.execute(
            f"""
            INSERT OR IGNORE INTO warehouse_settings (warehouse_id, key, value, updated_at)
            SELECT ?, key, value, updated_at FROM app_settings
            WHERE key IN ({wh_placeholders})
            """,
            (DEFAULT_WAREHOUSE_ID, *WAREHOUSE_SETTING_KEYS),
        )
    conn.execute(
        f"DELETE FROM app_settings WHERE key IN ({wh_placeholders})",
        WAREHOUSE_SETTING_KEYS,
    )

    _migrate_legacy_values(conn)

    from backend.repos.inventory import infer_color_family

    for tbl, pk_col in (("parts", "part_id"), ("missing_parts", "missing_id")):
        rows_to_fill = conn.execute(
            f"SELECT warehouse_id, {pk_col}, color FROM {tbl} WHERE (color_family IS NULL OR color_family = '') AND color IS NOT NULL AND color != ''"
        ).fetchall()
        for r in rows_to_fill:
            inferred = infer_color_family(r["color"])
            if inferred:
                conn.execute(
                    f"UPDATE {tbl} SET color_family = ? WHERE warehouse_id = ? AND {pk_col} = ?",
                    (inferred, r["warehouse_id"], r[pk_col]),
                )

    brand_wh_rows = conn.execute(
        "SELECT DISTINCT warehouse_id FROM lookup_options WHERE category = 'Brands'"
    ).fetchall()
    for wh_row in brand_wh_rows:
        wid = int(wh_row[0])
        seeded_row = conn.execute(
            "SELECT 1 FROM warehouse_settings WHERE warehouse_id = ? AND key = 'b3_brands_seeded'",
            (wid,),
        ).fetchone()
        if not seeded_row:
            max_order = conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM lookup_options WHERE warehouse_id = ? AND category = 'Brands'",
                (wid,),
            ).fetchone()[0]
            for offset, brand_val in enumerate(NEW_B3_BRANDS, start=1):
                conn.execute(
                    "INSERT OR IGNORE INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (?, 'Brands', ?, ?)",
                    (wid, brand_val, max_order + offset),
                )
            conn.execute(
                "INSERT OR IGNORE INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'b3_brands_seeded', 'true', ?)",
                (wid, now_iso),
            )
    conn.commit()


def is_db_empty(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> bool:
    counts = [
        conn.execute("SELECT COUNT(*) FROM sets WHERE warehouse_id = ?", (warehouse_id,)).fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM parts WHERE warehouse_id = ?", (warehouse_id,)).fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM missing_parts WHERE warehouse_id = ?", (warehouse_id,)).fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM lookup_options WHERE warehouse_id = ?", (warehouse_id,)).fetchone()[0],
    ]
    return sum(counts) == 0


def ensure_default_lookups(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> None:
    for category, values in DEFAULT_LOOKUPS.items():
        cat_count = conn.execute(
            "SELECT COUNT(*) FROM lookup_options WHERE warehouse_id = ? AND category = ?",
            (warehouse_id, category),
        ).fetchone()[0]
        if cat_count == 0:
            for idx, value in enumerate(values, start=1):
                conn.execute(
                    "INSERT OR IGNORE INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (?, ?, ?, ?)",
                    (warehouse_id, category, value, idx),
                )
            if category == "Brands":
                now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
                conn.execute(
                    "INSERT OR IGNORE INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'b3_brands_seeded', 'true', ?)",
                    (warehouse_id, now_iso),
                )
        else:
            for value in PROTECTED_LOOKUPS.get(category, set()):
                idx = values.index(value) + 1 if value in values else 0
                conn.execute(
                    "INSERT OR IGNORE INTO lookup_options (warehouse_id, category, value, sort_order) VALUES (?, ?, ?, ?)",
                    (warehouse_id, category, value, idx),
                )
    conn.commit()


def next_prefixed_id(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    prefix: str,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> str:
    if table not in ALLOWED_PREFIXED_TARGETS or column not in ALLOWED_PREFIXED_TARGETS[table]:
        raise ValueError(
            i18n.t("errors.invalid_table_or_column", lang, table=table, column=column)
        )
    rows = conn.execute(
        f"SELECT {column} FROM {table} WHERE warehouse_id = ?",
        (warehouse_id,),
    ).fetchall()
    max_num = 0
    for row in rows:
        val = str(row[0] or "")
        if val.startswith(prefix):
            suffix = val[len(prefix) :]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"{prefix}{max_num + 1:03d}"
