"""Inventory repository for parts, sets, missing parts, color inference, and summary KPIs."""

from __future__ import annotations

import datetime
import json
import math
import re
import sqlite3
import zlib
from typing import Any, Optional

import i18n
from backend.db_core import (
    COLOR_FAMILIES,
    DEFAULT_COMPATIBILITY_SYSTEM,
    DEFAULT_SETTINGS,
    DEFAULT_WAREHOUSE_ID,
    EXCHANGE_RATE_PROVIDERS,
    FREE_SET_CONNECTION,
    OPEN_MISSING_STATUSES,
    SUPPORTED_CURRENCIES,
    UNKNOWN_SET_CONNECTION,
    UNKNOWN_SET_KEYWORDS,
    VALID_EOL_STATUSES,
    VALID_ISO_CURRENCIES,
    tr_lower,
)
from backend.repos.lifecycle import (
    attach_loan_summary,
    get_active_loan_summaries,
    list_loans,
    list_removals,
)
from backend.repos.photos import get_manual_meta, get_manual_meta_map


def normalize_color_family(raw: str | None) -> str:
    """Normalize a color family ID, Turkish label, or English label to its canonical ASCII ID (or '')."""
    clean = (raw or "").strip()
    if not clean:
        return ""
    low = clean.lower()
    if low in COLOR_FAMILIES:
        return low
    tr_low = tr_lower(clean)
    for lang in i18n.SUPPORTED_LANGS:
        fam_map = i18n.load_locale(lang).get("colorFamilies", {})
        if isinstance(fam_map, dict):
            for cid, label in fam_map.items():
                if isinstance(label, str) and (label.lower() == low or tr_lower(label) == tr_low):
                    return cid
    return ""


def infer_color_family(color: str | None) -> str:
    """Infer a canonical 14-family color ID from a free-text Turkish or English color string."""
    clean = (color or "").strip()
    if not clean:
        return ""
    direct = normalize_color_family(clean)
    if direct:
        return direct
    t_low = tr_lower(clean)
    e_low = clean.lower()
    if any(k in t_low or k in e_low for k in ("şeffaf", "seffaf", "trans-", "trans ", "transparent")):
        return "transparent"
    if any(
        k in t_low or k in e_low
        for k in (
            "sedef",
            "metalik",
            "krom",
            "bakır",
            "bakir",
            "altın",
            "altin",
            "gümüş",
            "gumus",
            "pearl",
            "metallic",
            "chrome",
            "gunmetal",
            "copper",
            "gold",
            "silver",
        )
    ):
        return "metallic_pearl"
    if any(
        k in t_low or k in e_low
        for k in (
            "kamuflaj",
            "çok renk",
            "cok renk",
            "baskılı",
            "baskili",
            "mermer",
            "camouflage",
            "multicolor",
            "printed",
            "marbled",
        )
    ):
        return "multicolor_other"
    if any(k in t_low or k in e_low for k in ("yeşil", "yesil", "green", "limon", "lime", "zeytin", "olive", "çimen", "cimen", "grass")):
        return "green"
    if any(k in t_low or k in e_low for k in ("mavi", "blue", "turkuaz", "turquoise", "lacivert", "navy", "cyan")):
        return "blue"
    if any(k in t_low or k in e_low for k in ("kahve", "bej", "nuga", "çöl", "col kumu", "kum", "brown", "tan", "beige", "nougat", "desert", "sand")):
        return "brown_tan"
    if any(k in t_low or k in e_low for k in ("gri", "füme", "fume", "panzer", "gray", "grey")):
        return "gray"
    if any(k in t_low or k in e_low for k in ("pembe", "gül", "gul", "pink", "rose")):
        return "pink"
    if any(k in t_low or k in e_low for k in ("mor", "lavanta", "macenta", "lila", "purple", "lavender", "magenta", "lilac", "violet")):
        return "purple"
    if any(k in t_low or k in e_low for k in ("turuncu", "şeftali", "seftali", "orange", "peach")):
        return "orange"
    if any(k in t_low or k in e_low for k in ("sarı", "sari", "hardal", "yellow", "mustard")):
        return "yellow"
    if any(k in t_low or k in e_low for k in ("kırmızı", "kirmizi", "kızıl", "kizil", "mercan", "bordo", "red", "crimson", "coral")):
        return "red"
    if any(k in t_low or k in e_low for k in ("beyaz", "parlayan", "white", "glow")):
        return "white"
    if any(k in t_low or k in e_low for k in ("siyah", "black")):
        return "black"
    return "multicolor_other"


def get_set_name_map(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> dict[str, str]:
    rows = conn.execute(
        "SELECT set_code, set_name FROM sets WHERE warehouse_id = ? AND inventory_status = 'Active'",
        (int(warehouse_id),),
    ).fetchall()
    return {row["set_code"]: row["set_name"] for row in rows}


def resolve_part_set_name(
    set_connection: str, linked_set_code: str | None, set_map: dict[str, str], lang: str = "en"
) -> str:
    if set_connection == UNKNOWN_SET_CONNECTION:
        return i18n.t("computed.unknown_set", lang)
    if set_connection == FREE_SET_CONNECTION:
        return i18n.t("computed.loose_part", lang)
    code = (linked_set_code or "").strip()
    if not code or code == "-":
        return ""
    return set_map.get(code, i18n.t("computed.not_in_sets", lang))


def resolve_missing_set_name(
    related_set_code: str | None, set_map: dict[str, str], lang: str = "en"
) -> str:
    code = (related_set_code or "").strip()
    if (
        not code
        or code == "-"
        or tr_lower(code) in UNKNOWN_SET_KEYWORDS
        or code.lower() in UNKNOWN_SET_KEYWORDS
    ):
        return i18n.t("computed.unknown_set_general", lang)
    return set_map.get(code, i18n.t("computed.not_in_sets", lang))


def _attach_photo_fields(item: dict[str, Any]) -> None:
    fid = (item.get("photo_id") or "").strip()
    item["photo_id"] = fid
    item["photo_url"] = f"/api/photos/{fid}" if fid else ""
    rfid = (item.get("receipt_photo_id") or "").strip()
    item["receipt_photo_id"] = rfid
    item["receipt_photo_url"] = f"/api/photos/{rfid}" if rfid else ""


def _attach_color_fields(item: dict[str, Any], lang: str = "en") -> None:
    fam = (item.get("color_family") or "").strip()
    item["color_family"] = fam
    item["color_family_name"] = i18n.t(f"colorFamilies.{fam}", lang) if fam in COLOR_FAMILIES else ""


def _normalize_compat(raw: Any) -> str:
    val = str(raw or "").strip()
    return val or DEFAULT_COMPATIBILITY_SYSTEM


def _to_finite_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, str):
        raw = raw.strip().replace(",", ".")
        if not raw:
            return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _to_finite_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return None
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return None
    return val


def parse_current_value(raw: Any, lang: str = "en") -> float | None:
    """Validate and parse nullable non-negative set current value (current_value)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(i18n.t("errors.invalid_current_value", lang))
    if isinstance(raw, str):
        cleaned = raw.strip().replace(",", ".")
        if not cleaned:
            return None
        try:
            val = float(cleaned)
        except ValueError as exc:
            raise ValueError(i18n.t("errors.invalid_current_value", lang)) from exc
    else:
        try:
            val = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(i18n.t("errors.invalid_current_value", lang)) from exc
    if not math.isfinite(val) or val < 0:
        raise ValueError(i18n.t("errors.invalid_current_value", lang))
    return val


def validate_eol_status(raw: Any, lang: str = "en") -> str:
    """Normalize and validate set EOL status (eol_status)."""
    status = str(raw or "").strip().lower()
    if status not in VALID_EOL_STATUSES:
        raise ValueError(i18n.t("errors.invalid_eol_status", lang))
    return status


def _enrich_set_metrics(item: dict[str, Any]) -> dict[str, Any]:
    """Attach computed valuation and piece-cost metrics to a set dict."""
    price = _to_finite_float(item.get("purchase_price"))
    current_val = _to_finite_float(item.get("current_value"))
    raw_pieces = (
        item.get("catalog_part_count")
        if "catalog_part_count" in item
        else item.get("part_count")
    )
    pieces = _to_finite_int(raw_pieces)
    eol_raw = str(item.get("eol_status") or "").strip().lower()
    item["eol_status"] = eol_raw if eol_raw in VALID_EOL_STATUSES else "unknown"
    item["current_value"] = current_val
    item["cost_per_piece"] = (
        round(price / pieces, 4)
        if price is not None and pieces is not None and pieces > 0
        else None
    )
    item["profit_loss"] = (
        round(current_val - price, 2)
        if current_val is not None and price is not None
        else None
    )
    item["profit_loss_pct"] = (
        round(((current_val - price) / price) * 100, 2)
        if current_val is not None and price is not None and price > 0
        else None
    )
    return item


def _parse_iso_utc(raw: str | None) -> datetime.datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _normalize_rates_map(raw_rates: Any, base: str) -> dict[str, float]:
    if not isinstance(raw_rates, dict):
        raise ValueError("Invalid exchange rate payload: missing 'rates' object")
    rates: dict[str, float] = {}
    for k, v in raw_rates.items():
        cur = str(k or "").strip().upper()
        if not cur:
            continue
        num = _to_finite_float(v)
        if num is not None and num > 0:
            rates[cur] = num
    rates[base] = 1.0
    return rates


def _convert_to_base(
    amount: float,
    currency: str | None,
    base_currency: str,
    rates: dict[str, float],
    unconverted: set[str],
) -> float | None:
    cur = str(currency or "").strip().upper() or base_currency
    if cur == base_currency:
        return amount
    rate = _to_finite_float(rates.get(cur))
    if rate is not None and rate > 0:
        return amount / rate
    unconverted.add(cur)
    return None


def _attach_manual_fields(
    item: dict[str, Any], manual_meta: dict[str, Any] | None = None
) -> None:
    mid = (item.get("manual_pdf_id") or "").strip()
    item["manual_pdf_id"] = mid
    item["manual_pdf_url"] = f"/api/manuals/{mid}" if mid else ""
    item["manual_pdf_filename"] = (manual_meta or {}).get("filename", "") if mid else ""
    item["manual_pdf_size"] = int((manual_meta or {}).get("byte_size") or 0) if mid else 0
    item["manual_url"] = (item.get("manual_url") or "").strip()


_TOKEN_RE = re.compile(r"[0-9a-zçğıöşü]+")
_DIM_TOKEN_RE = re.compile(r"^\d+x\d+$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_purchase_rate(raw_val: Any, lang: str = "en") -> float | None:
    """Validate and parse nullable positive purchase exchange rate (purchase_exchange_rate)."""
    if raw_val is None:
        return None
    if isinstance(raw_val, bool):
        raise ValueError(i18n.t("errors.invalid_purchase_rate", lang))
    if isinstance(raw_val, str):
        cleaned = raw_val.strip().replace(",", ".")
        if not cleaned:
            return None
        try:
            val = float(cleaned)
        except ValueError as exc:
            raise ValueError(i18n.t("errors.invalid_purchase_rate", lang)) from exc
    else:
        try:
            val = float(raw_val)
        except (TypeError, ValueError) as exc:
            raise ValueError(i18n.t("errors.invalid_purchase_rate", lang)) from exc
    if not math.isfinite(val) or val <= 0:
        raise ValueError(i18n.t("errors.invalid_purchase_rate", lang))
    return val


def parse_purchase_rate_base(raw_val: Any, lang: str = "en") -> str:
    """Validate and normalize nullable purchase rate base currency (purchase_rate_base)."""
    if raw_val is None:
        return ""
    cleaned = str(raw_val).strip().upper()
    if not cleaned:
        return ""
    if cleaned not in VALID_ISO_CURRENCIES:
        raise ValueError(i18n.t("errors.invalid_currency", lang))
    return cleaned


def find_equivalent_parts_for_missing(
    missing_item: dict[str, Any],
    active_parts: list[dict[str, Any]],
    max_results: int = 5,
) -> list[dict[str, Any]]:
    """Find available active inventory parts that can substitute a missing piece across compatible brands."""
    m_compat = _normalize_compat(missing_item.get("compatibility_system"))
    m_color_fam = (missing_item.get("color_family") or "").strip()
    m_color = tr_lower((missing_item.get("color") or "").strip())
    m_code = (missing_item.get("part_code") or "").strip().lower()
    m_name_raw = tr_lower((missing_item.get("part_name") or "").strip())
    m_tokens = set(_TOKEN_RE.findall(m_name_raw))
    m_brand = (missing_item.get("brand") or "").strip()

    ranked: list[tuple[int, int, str, dict[str, Any]]] = []
    for part in active_parts:
        on_hand = int(
            (part.get("on_hand_quantity") if "on_hand_quantity" in part else part.get("quantity")) or 0
        )
        if on_hand <= 0:
            continue

        p_compat = _normalize_compat(part.get("compatibility_system"))
        if m_compat != p_compat and m_compat != "Other" and p_compat != "Other":
            continue

        p_color_fam = (part.get("color_family") or "").strip()
        if m_color_fam and p_color_fam and m_color_fam != p_color_fam:
            continue

        p_code = (part.get("part_code") or "").strip().lower()
        match_type = ""
        base_score = 0
        if m_code and p_code and m_code == p_code:
            base_score = 100
            match_type = "code"
        elif m_name_raw:
            p_name_raw = tr_lower((part.get("part_name") or "").strip())
            p_tokens = set(_TOKEN_RE.findall(p_name_raw))
            shared = m_tokens & p_tokens
            has_dim_shared = any(_DIM_TOKEN_RE.match(tok) for tok in shared)
            if p_name_raw == m_name_raw:
                base_score = 70
                match_type = "name"
            elif m_tokens and (
                m_tokens.issubset(p_tokens)
                or len(shared) >= 2
                or (has_dim_shared and len(shared) >= 2)
            ):
                base_score = 70
                match_type = "name"

        if not match_type:
            continue

        score = base_score
        if (part.get("set_connection") or "") == FREE_SET_CONNECTION:
            score += 15
        p_brand = (part.get("brand") or "").strip()
        if m_brand and p_brand == m_brand:
            score += 5
        p_color = tr_lower((part.get("color") or "").strip())
        if m_color and p_color and m_color == p_color:
            score += 3

        part_id = str(part.get("part_id") or "")
        ranked.append(
            (
                -score,
                -on_hand,
                part_id,
                {
                    "part_id": part_id,
                    "brand": p_brand,
                    "part_code": (part.get("part_code") or "").strip(),
                    "part_name": (part.get("part_name") or "").strip(),
                    "color": (part.get("color") or "").strip(),
                    "color_family": p_color_fam,
                    "compatibility_system": p_compat,
                    "on_hand_quantity": on_hand,
                    "storage_location": (part.get("storage_location") or "").strip(),
                    "set_connection": (part.get("set_connection") or "").strip(),
                    "cross_brand": bool(m_brand and p_brand and p_brand != m_brand),
                    "match_type": match_type,
                },
            )
        )

    ranked.sort(key=lambda t: (t[0], t[1], t[2]))
    return [entry[3] for entry in ranked[:max_results]]


def _enrich_part(
    row: sqlite3.Row,
    set_map: dict[str, str],
    loan_summaries: dict[tuple[str, str], dict[str, Any]],
    lang: str,
) -> dict[str, Any]:
    item = dict(row)
    target = item["target_quantity"]
    qty = int(item["quantity"] or 0)
    item["compatibility_system"] = _normalize_compat(item.get("compatibility_system"))
    item["linked_set_name"] = resolve_part_set_name(
        item["set_connection"], item["linked_set_code"], set_map, lang=lang
    )
    item["missing_quantity"] = 0 if target is None else max(0, int(target) - qty)
    item["is_unknown_set"] = item["set_connection"] == UNKNOWN_SET_CONNECTION
    _attach_photo_fields(item)
    _attach_color_fields(item, lang)
    attach_loan_summary(item, "part", item["part_id"], loan_summaries)
    item["on_hand_quantity"] = max(0, qty - int(item["loaned_quantity"] or 0))
    return item


def compute_ean13_check_digit(digits12: str) -> str:
    """Compute GS1 Mod-10 EAN-13 check digit from a 12-digit numeric body."""
    clean = re.sub(r"\D", "", str(digits12 or ""))[:12].zfill(12)
    total = sum(int(clean[i]) * (1 if i % 2 == 0 else 3) for i in range(12))
    return str((10 - (total % 10)) % 10)


def is_valid_ean13(raw: str | None) -> bool:
    """Return True if raw is a valid 12-digit EAN-13 body or 13-digit EAN-13 with valid check digit."""
    clean = str(raw or "").strip()
    if re.fullmatch(r"\d{12}", clean):
        return True
    if re.fullmatch(r"\d{13}", clean):
        return clean[12] == compute_ean13_check_digit(clean[:12])
    return False


def _load_existing_barcodes(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> set[str]:
    wid = int(warehouse_id)
    rows = conn.execute(
        "SELECT barcode FROM parts WHERE warehouse_id = ? AND barcode IS NOT NULL AND barcode != '' "
        "UNION SELECT barcode FROM sets WHERE warehouse_id = ? AND barcode IS NOT NULL AND barcode != ''",
        (wid, wid),
    ).fetchall()
    return {str(r[0]).strip() for r in rows if r[0]}


def generate_unique_ean13(
    conn: sqlite3.Connection,
    item_type: str,
    item_id: str,
    used_barcodes: set[str] | None = None,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> str:
    """Generate a unique GS1 in-store 13-digit EAN-13 ('20' + type + 9-digit seq + check digit)."""
    used = (
        used_barcodes
        if used_barcodes is not None
        else _load_existing_barcodes(conn, warehouse_id=warehouse_id)
    )
    type_digit = "2" if item_type == "set" else "1"
    digits = re.sub(r"\D", "", str(item_id or ""))
    seq = int(digits[-9:]) if digits else (zlib.crc32(str(item_id or "").encode("utf-8")) % 1_000_000_000)
    for _ in range(10_000):
        body12 = f"20{type_digit}{seq % 1_000_000_000:09d}"
        candidate = body12 + compute_ean13_check_digit(body12)
        if candidate not in used:
            used.add(candidate)
            return candidate
        seq += 1
    raise ValueError("Unable to generate a unique EAN-13 barcode")


def bulk_generate_barcodes(
    conn: sqlite3.Connection,
    scope: str,
    item_ids: list[str],
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, str]:
    """Generate and persist unique EAN-13 barcodes for items whose barcode column is blank."""
    wid = int(warehouse_id)
    is_sets = scope == "sets"
    table = "sets" if is_sets else "parts"
    pk_col = "set_code" if is_sets else "part_id"
    item_type = "set" if is_sets else "part"
    used = _load_existing_barcodes(conn, warehouse_id=wid)
    generated: dict[str, str] = {}
    seen_ids: set[str] = set()

    for raw_id in item_ids:
        iid = str(raw_id or "").strip()
        if not iid or iid in seen_ids:
            continue
        seen_ids.add(iid)
        row = conn.execute(
            f"SELECT barcode FROM {table} WHERE warehouse_id = ? AND {pk_col} = ?",
            (wid, iid),
        ).fetchone()
        if not row or (row["barcode"] or "").strip():
            continue
        new_code = generate_unique_ean13(
            conn, item_type, iid, used_barcodes=used, warehouse_id=wid
        )
        conn.execute(
            f"UPDATE {table} SET barcode = ? WHERE warehouse_id = ? AND {pk_col} = ?",
            (new_code, wid, iid),
        )
        generated[iid] = new_code
    return generated


def _format_location_label(code: str, name: str) -> str:
    clean_code = (code or "").strip()
    clean_name = (name or "").strip()
    return f"{clean_code} — {clean_name}" if clean_name else clean_code


_STORAGE_LOCATION_SELECT = """
    SELECT
        sl.id,
        sl.warehouse_id,
        sl.code,
        sl.name,
        sl.notes,
        sl.created_at,
        (
            SELECT COUNT(*) FROM parts p
            WHERE p.warehouse_id = sl.warehouse_id
              AND p.location_id = sl.id
              AND p.inventory_status = 'Active'
        ) AS part_count,
        (
            SELECT COUNT(*) FROM sets s
            WHERE s.warehouse_id = sl.warehouse_id
              AND s.location_id = sl.id
              AND s.inventory_status = 'Active'
        ) AS set_count
    FROM storage_locations sl
"""


def _row_to_storage_location(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "warehouse_id": int(row["warehouse_id"]),
        "code": str(row["code"] or ""),
        "name": str(row["name"] or ""),
        "notes": str(row["notes"] or ""),
        "created_at": str(row["created_at"] or ""),
        "part_count": int(row["part_count"] or 0),
        "set_count": int(row["set_count"] or 0),
    }


def _get_storage_location(
    conn: sqlite3.Connection, warehouse_id: int, loc_id: int
) -> dict[str, Any]:
    row = conn.execute(
        f"{_STORAGE_LOCATION_SELECT} WHERE sl.warehouse_id = ? AND sl.id = ?",
        (int(warehouse_id), int(loc_id)),
    ).fetchone()
    return _row_to_storage_location(row)


def list_storage_locations(
    conn: sqlite3.Connection,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    """List flat storage locations for a warehouse ordered by code with linked item counts."""
    wid = int(warehouse_id)
    rows = conn.execute(
        f"{_STORAGE_LOCATION_SELECT} WHERE sl.warehouse_id = ? ORDER BY sl.code COLLATE NOCASE ASC",
        (wid,),
    ).fetchall()
    return [_row_to_storage_location(r) for r in rows]


def create_storage_location(
    conn: sqlite3.Connection,
    warehouse_id: int,
    code: str,
    name: str = "",
    notes: str = "",
    lang: str = "en",
) -> dict[str, Any]:
    """Create a flat storage location scoped to warehouse_id."""
    wid = int(warehouse_id)
    clean_code = str(code or "").strip()
    if not clean_code or len(clean_code) > 64:
        raise ValueError(i18n.t("errors.location_code_required", lang))
    clean_name = str(name or "").strip()
    clean_notes = str(notes or "").strip()
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        cur = conn.execute(
            """
            INSERT INTO storage_locations (warehouse_id, code, name, notes, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (wid, clean_code, clean_name, clean_notes, now_iso),
        )
    except sqlite3.IntegrityError as exc:
        raise sqlite3.IntegrityError(i18n.t("errors.location_duplicate", lang)) from exc
    return _get_storage_location(conn, wid, int(cur.lastrowid))


def update_storage_location(
    conn: sqlite3.Connection,
    warehouse_id: int,
    loc_id: int,
    code: str | None = None,
    name: str | None = None,
    notes: str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Update a flat storage location and re-sync storage_location on linked parts and sets."""
    wid = int(warehouse_id)
    lid = int(loc_id)
    existing = conn.execute(
        "SELECT id, code, name, notes FROM storage_locations WHERE warehouse_id = ? AND id = ?",
        (wid, lid),
    ).fetchone()
    if not existing:
        raise LookupError(i18n.t("errors.location_not_found", lang))

    old_code = str(existing["code"] or "")
    old_name = str(existing["name"] or "")
    new_code = old_code if code is None else str(code).strip()
    if not new_code or len(new_code) > 64:
        raise ValueError(i18n.t("errors.location_code_required", lang))
    new_name = old_name if name is None else str(name).strip()
    new_notes = str(existing["notes"] or "") if notes is None else str(notes).strip()

    try:
        conn.execute(
            """
            UPDATE storage_locations
            SET code = ?, name = ?, notes = ?
            WHERE warehouse_id = ? AND id = ?
            """,
            (new_code, new_name, new_notes, wid, lid),
        )
    except sqlite3.IntegrityError as exc:
        raise sqlite3.IntegrityError(i18n.t("errors.location_duplicate", lang)) from exc

    if new_code != old_code or new_name != old_name:
        new_label = _format_location_label(new_code, new_name)
        conn.execute(
            "UPDATE parts SET storage_location = ? WHERE warehouse_id = ? AND location_id = ?",
            (new_label, wid, lid),
        )
        conn.execute(
            "UPDATE sets SET storage_location = ? WHERE warehouse_id = ? AND location_id = ?",
            (new_label, wid, lid),
        )

    return _get_storage_location(conn, wid, lid)


def delete_storage_location(
    conn: sqlite3.Connection,
    warehouse_id: int,
    loc_id: int,
    lang: str = "en",
) -> bool:
    """Delete a flat storage location, unlinking items while preserving storage_location text."""
    wid = int(warehouse_id)
    lid = int(loc_id)
    existing = conn.execute(
        "SELECT id FROM storage_locations WHERE warehouse_id = ? AND id = ?",
        (wid, lid),
    ).fetchone()
    if not existing:
        raise LookupError(i18n.t("errors.location_not_found", lang))
    conn.execute(
        "UPDATE parts SET location_id = NULL WHERE warehouse_id = ? AND location_id = ?",
        (wid, lid),
    )
    conn.execute(
        "UPDATE sets SET location_id = NULL WHERE warehouse_id = ? AND location_id = ?",
        (wid, lid),
    )
    conn.execute(
        "DELETE FROM storage_locations WHERE warehouse_id = ? AND id = ?",
        (wid, lid),
    )
    return True


def resolve_location_fields(
    conn: sqlite3.Connection,
    warehouse_id: int,
    location_id_raw: Any,
    fallback_text: str = "",
    lang: str = "en",
) -> tuple[int | None, str]:
    """Resolve optional location_id to (location_id, storage_location label) within warehouse_id."""
    if location_id_raw is None or location_id_raw == "" or location_id_raw == 0:
        return None, fallback_text
    if isinstance(location_id_raw, bool):
        raise ValueError(i18n.t("errors.location_not_found", lang))
    if isinstance(location_id_raw, float) and not location_id_raw.is_integer():
        raise ValueError(i18n.t("errors.location_not_found", lang))
    if isinstance(location_id_raw, str):
        cleaned = location_id_raw.strip()
        if not cleaned or cleaned == "0":
            return None, fallback_text
        try:
            loc_id = int(cleaned)
        except ValueError as exc:
            raise ValueError(i18n.t("errors.location_not_found", lang)) from exc
    else:
        try:
            loc_id = int(location_id_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(i18n.t("errors.location_not_found", lang)) from exc
    if loc_id == 0:
        return None, fallback_text
    if loc_id < 0:
        raise ValueError(i18n.t("errors.location_not_found", lang))
    row = conn.execute(
        "SELECT id, code, name FROM storage_locations WHERE warehouse_id = ? AND id = ?",
        (int(warehouse_id), loc_id),
    ).fetchone()
    if not row:
        raise ValueError(i18n.t("errors.location_not_found", lang))
    return int(row["id"]), _format_location_label(row["code"], row["name"])


def get_part(
    conn: sqlite3.Connection,
    part_id: str,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> Optional[dict[str, Any]]:
    wid = int(warehouse_id)
    row = conn.execute(
        "SELECT * FROM parts WHERE warehouse_id = ? AND part_id = ?",
        (wid, part_id),
    ).fetchone()
    if not row:
        return None
    set_map = get_set_name_map(conn, warehouse_id=wid)
    loan_summaries = get_active_loan_summaries(
        conn, item_type="part", item_id=part_id, warehouse_id=wid
    )
    return _enrich_part(row, set_map, loan_summaries, lang)


def get_part_detail(
    conn: sqlite3.Connection,
    part_id: str,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> Optional[dict[str, Any]]:
    wid = int(warehouse_id)
    p = get_part(conn, part_id, lang=lang, warehouse_id=wid)
    if not p:
        return None
    return {
        "part": p,
        "loans": list_loans(conn, item_type="part", item_id=part_id, warehouse_id=wid),
        "removals": list_removals(conn, item_type="part", item_id=part_id, warehouse_id=wid),
    }


def get_set(
    conn: sqlite3.Connection,
    set_code: str,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> Optional[dict[str, Any]]:
    wid = int(warehouse_id)
    row = conn.execute(
        "SELECT * FROM sets WHERE warehouse_id = ? AND set_code = ?",
        (wid, set_code),
    ).fetchone()
    if not row:
        return None
    loan_summaries = get_active_loan_summaries(
        conn, item_type="set", item_id=set_code, warehouse_id=wid
    )
    item = dict(row)
    part_sum = conn.execute(
        """
        SELECT COALESCE(SUM(quantity), 0)
        FROM parts
        WHERE warehouse_id = ? AND inventory_status = 'Active'
          AND linked_set_code = ? AND linked_set_code != '' AND linked_set_code != '-'
        """,
        (wid, set_code),
    ).fetchone()[0]
    missing_sum = conn.execute(
        """
        SELECT COALESCE(SUM(missing_quantity), 0)
        FROM missing_parts
        WHERE warehouse_id = ? AND related_set_code = ? AND procurement_status IN (?, ?)
        """,
        (wid, set_code, *OPEN_MISSING_STATUSES),
    ).fetchone()[0]
    item["compatibility_system"] = _normalize_compat(item.get("compatibility_system"))
    item["recorded_part_count"] = int(part_sum or 0)
    item["open_missing_quantity"] = int(missing_sum or 0)
    _attach_photo_fields(item)
    mid = (item.get("manual_pdf_id") or "").strip()
    _attach_manual_fields(item, get_manual_meta(conn, mid, warehouse_id=wid) if mid else None)
    attach_loan_summary(item, "set", set_code, loan_summaries)
    _enrich_set_metrics(item)
    return item


def get_set_detail(
    conn: sqlite3.Connection,
    set_code: str,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> Optional[dict[str, Any]]:
    wid = int(warehouse_id)
    s = get_set(conn, set_code, lang=lang, warehouse_id=wid)
    if not s:
        return None
    set_map = get_set_name_map(conn, warehouse_id=wid)
    part_loan_summaries = get_active_loan_summaries(conn, item_type="part", warehouse_id=wid)
    part_rows = conn.execute(
        "SELECT * FROM parts WHERE warehouse_id = ? AND linked_set_code = ? AND inventory_status = 'Active' ORDER BY part_id ASC",
        (wid, set_code),
    ).fetchall()
    parts = [_enrich_part(r, set_map, part_loan_summaries, lang) for r in part_rows]
    missing_rows = conn.execute(
        "SELECT * FROM missing_parts WHERE warehouse_id = ? AND related_set_code = ? ORDER BY missing_id ASC",
        (wid, set_code),
    ).fetchall()
    missing: list[dict[str, Any]] = []
    for r in missing_rows:
        item = dict(r)
        item["compatibility_system"] = _normalize_compat(item.get("compatibility_system"))
        item["related_set_name"] = resolve_missing_set_name(
            item["related_set_code"], set_map, lang=lang
        )
        _attach_color_fields(item, lang)
        missing.append(item)
    return {
        "set": s,
        "parts": parts,
        "missing_parts": missing,
        "loans": list_loans(conn, item_type="set", item_id=set_code, warehouse_id=wid),
        "removals": list_removals(conn, item_type="set", item_id=set_code, warehouse_id=wid),
    }


def get_missing_part(
    conn: sqlite3.Connection,
    missing_id: str,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> Optional[dict[str, Any]]:
    wid = int(warehouse_id)
    row = conn.execute(
        "SELECT * FROM missing_parts WHERE warehouse_id = ? AND missing_id = ?",
        (wid, missing_id),
    ).fetchone()
    if not row:
        return None
    set_map = get_set_name_map(conn, warehouse_id=wid)
    item = dict(row)
    item["compatibility_system"] = _normalize_compat(item.get("compatibility_system"))
    item["related_set_name"] = resolve_missing_set_name(item["related_set_code"], set_map, lang=lang)
    _attach_color_fields(item, lang)
    if (item.get("procurement_status") or "").strip() in OPEN_MISSING_STATUSES:
        active_parts = list_parts(conn, lang=lang, warehouse_id=wid)
        item["substitute_suggestions"] = find_equivalent_parts_for_missing(item, active_parts)
    else:
        item["substitute_suggestions"] = []
    return item


def list_parts(
    conn: sqlite3.Connection,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    wid = int(warehouse_id)
    set_map = get_set_name_map(conn, warehouse_id=wid)
    loan_summaries = get_active_loan_summaries(conn, item_type="part", warehouse_id=wid)
    rows = conn.execute(
        "SELECT * FROM parts WHERE warehouse_id = ? AND inventory_status = 'Active' ORDER BY part_id ASC",
        (wid,),
    ).fetchall()
    return [_enrich_part(r, set_map, loan_summaries, lang) for r in rows]


def list_sets(
    conn: sqlite3.Connection,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    wid = int(warehouse_id)
    loan_summaries = get_active_loan_summaries(conn, item_type="set", warehouse_id=wid)
    manual_meta_map = get_manual_meta_map(conn, warehouse_id=wid)
    part_sums = {
        r["linked_set_code"]: int(r["total"] or 0)
        for r in conn.execute(
            """
            SELECT linked_set_code, SUM(quantity) AS total
            FROM parts
            WHERE warehouse_id = ? AND inventory_status = 'Active'
              AND linked_set_code IS NOT NULL AND linked_set_code != '' AND linked_set_code != '-'
            GROUP BY linked_set_code
            """,
            (wid,),
        ).fetchall()
    }
    missing_sums = {
        r["related_set_code"]: int(r["total"] or 0)
        for r in conn.execute(
            """
            SELECT related_set_code, SUM(missing_quantity) AS total
            FROM missing_parts
            WHERE warehouse_id = ? AND procurement_status IN (?, ?)
            GROUP BY related_set_code
            """,
            (wid, *OPEN_MISSING_STATUSES),
        ).fetchall()
    }
    rows = conn.execute(
        "SELECT * FROM sets WHERE warehouse_id = ? AND inventory_status = 'Active' ORDER BY set_code ASC",
        (wid,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        code = item["set_code"]
        item["compatibility_system"] = _normalize_compat(item.get("compatibility_system"))
        item["recorded_part_count"] = part_sums.get(code, 0)
        item["open_missing_quantity"] = missing_sums.get(code, 0)
        _attach_photo_fields(item)
        mid = (item.get("manual_pdf_id") or "").strip()
        _attach_manual_fields(item, manual_meta_map.get(mid) if mid else None)
        attach_loan_summary(item, "set", code, loan_summaries)
        _enrich_set_metrics(item)
        result.append(item)
    return result


def list_missing_parts(
    conn: sqlite3.Connection,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    wid = int(warehouse_id)
    set_map = get_set_name_map(conn, warehouse_id=wid)
    active_parts = list_parts(conn, lang=lang, warehouse_id=wid)
    rows = conn.execute(
        "SELECT * FROM missing_parts WHERE warehouse_id = ? ORDER BY missing_id ASC",
        (wid,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["compatibility_system"] = _normalize_compat(item.get("compatibility_system"))
        item["related_set_name"] = resolve_missing_set_name(
            item["related_set_code"], set_map, lang=lang
        )
        _attach_color_fields(item, lang)
        if (item.get("procurement_status") or "").strip() in OPEN_MISSING_STATUSES:
            item["substitute_suggestions"] = find_equivalent_parts_for_missing(item, active_parts)
        else:
            item["substitute_suggestions"] = []
        result.append(item)
    return result


def get_summary(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> dict[str, Any]:
    wid = int(warehouse_id)
    part_entries = conn.execute(
        "SELECT COUNT(*) FROM parts WHERE warehouse_id = ? AND inventory_status = 'Active'",
        (wid,),
    ).fetchone()[0]
    total_parts_in_stock = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM parts WHERE warehouse_id = ? AND inventory_status = 'Active'",
        (wid,),
    ).fetchone()[0]
    total_sets = conn.execute(
        "SELECT COUNT(*) FROM sets WHERE warehouse_id = ? AND inventory_status = 'Active'",
        (wid,),
    ).fetchone()[0]
    complete_sets = conn.execute(
        "SELECT COUNT(*) FROM sets WHERE warehouse_id = ? AND inventory_status = 'Active' AND completeness_status = 'Complete'",
        (wid,),
    ).fetchone()[0]
    incomplete_sets = conn.execute(
        "SELECT COUNT(*) FROM sets WHERE warehouse_id = ? AND inventory_status = 'Active' AND completeness_status = 'Missing Parts'",
        (wid,),
    ).fetchone()[0]
    unknown_set_entries = conn.execute(
        "SELECT COUNT(*) FROM parts WHERE warehouse_id = ? AND inventory_status = 'Active' AND set_connection = ?",
        (wid, UNKNOWN_SET_CONNECTION),
    ).fetchone()[0]
    unknown_set_part_qty = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM parts WHERE warehouse_id = ? AND inventory_status = 'Active' AND set_connection = ?",
        (wid, UNKNOWN_SET_CONNECTION),
    ).fetchone()[0]
    open_missing_parts = conn.execute(
        "SELECT COALESCE(SUM(missing_quantity), 0) FROM missing_parts WHERE warehouse_id = ? AND procurement_status IN (?, ?)",
        (wid, *OPEN_MISSING_STATUSES),
    ).fetchone()[0]

    today = datetime.date.today().isoformat()
    active_loans = conn.execute(
        "SELECT COUNT(*) FROM loans WHERE warehouse_id = ? AND status = 'On Loan'",
        (wid,),
    ).fetchone()[0]
    total_loaned_quantity = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM loans WHERE warehouse_id = ? AND status = 'On Loan'",
        (wid,),
    ).fetchone()[0]
    loaned_parts = int(
        conn.execute(
            """
            SELECT COALESCE(SUM(l.quantity), 0)
            FROM loans l
            JOIN parts p ON p.warehouse_id = l.warehouse_id AND p.part_id = l.item_id
            WHERE l.warehouse_id = ? AND l.status = 'On Loan' AND l.item_type = 'part' AND p.inventory_status = 'Active'
            """,
            (wid,),
        ).fetchone()[0]
        or 0
    )
    on_hand_parts = max(0, int(total_parts_in_stock or 0) - loaned_parts)
    overdue_loans = conn.execute(
        "SELECT COUNT(*) FROM loans WHERE warehouse_id = ? AND status = 'On Loan' AND expected_return_date != '' AND expected_return_date < ?",
        (wid, today),
    ).fetchone()[0]
    removed_records = conn.execute(
        "SELECT COUNT(*) FROM inventory_removals WHERE warehouse_id = ? AND is_restored = 0",
        (wid,),
    ).fetchone()[0]
    sold_records = conn.execute(
        "SELECT COUNT(*) FROM inventory_removals WHERE warehouse_id = ? AND is_restored = 0 AND reason = 'Sold'",
        (wid,),
    ).fetchone()[0]
    sales_totals = {
        (r["cur"] or "USD"): round(float(r["total"] or 0.0), 2)
        for r in conn.execute(
            """
            SELECT COALESCE(NULLIF(currency, ''), 'USD') AS cur,
                   SUM(sale_price) AS total
            FROM inventory_removals
            WHERE warehouse_id = ? AND is_restored = 0 AND reason = 'Sold' AND sale_price IS NOT NULL
            GROUP BY cur
            """,
            (wid,),
        ).fetchall()
    }

    brand_rows = conn.execute(
        "SELECT value FROM lookup_options WHERE warehouse_id = ? AND category = 'Brands' ORDER BY sort_order, id",
        (wid,),
    ).fetchall()
    brands = [r["value"] for r in brand_rows]

    part_by_brand = {
        r["brand"]: int(r["qty"] or 0)
        for r in conn.execute(
            "SELECT brand, COALESCE(SUM(quantity), 0) AS qty FROM parts WHERE warehouse_id = ? AND inventory_status = 'Active' GROUP BY brand",
            (wid,),
        ).fetchall()
    }
    sets_by_brand = {
        r["brand"]: int(r["cnt"] or 0)
        for r in conn.execute(
            "SELECT brand, COUNT(*) AS cnt FROM sets WHERE warehouse_id = ? AND inventory_status = 'Active' GROUP BY brand",
            (wid,),
        ).fetchall()
    }
    missing_by_brand = {
        r["brand"]: int(r["qty"] or 0)
        for r in conn.execute(
            """
            SELECT brand, COALESCE(SUM(missing_quantity), 0) AS qty
            FROM missing_parts
            WHERE warehouse_id = ? AND procurement_status IN (?, ?)
            GROUP BY brand
            """,
            (wid, *OPEN_MISSING_STATUSES),
        ).fetchall()
    }

    all_brands = list(brands)
    for b in [*part_by_brand.keys(), *sets_by_brand.keys(), *missing_by_brand.keys()]:
        if b and b not in all_brands:
            all_brands.append(b)

    brand_breakdown = [
        {
            "brand": brand,
            "part_quantity": part_by_brand.get(brand, 0),
            "set_count": sets_by_brand.get(brand, 0),
            "open_missing_count": missing_by_brand.get(brand, 0),
        }
        for brand in all_brands
    ]

    brand_totals = {
        "part_quantity": sum(item["part_quantity"] for item in brand_breakdown),
        "set_count": sum(item["set_count"] for item in brand_breakdown),
        "open_missing_count": sum(item["open_missing_count"] for item in brand_breakdown),
    }

    return {
        "kpis": {
            "part_entries": part_entries,
            "total_parts_in_stock": total_parts_in_stock,
            "on_hand_parts": on_hand_parts,
            "loaned_parts": loaned_parts,
            "total_sets": total_sets,
            "complete_sets": complete_sets,
            "incomplete_sets": incomplete_sets,
            "unknown_set_entries": unknown_set_entries,
            "unknown_set_part_qty": unknown_set_part_qty,
            "open_missing_parts": open_missing_parts,
            "active_loans": active_loans,
            "total_loaned_quantity": total_loaned_quantity,
            "overdue_loans": overdue_loans,
            "removed_records": removed_records,
            "sold_records": sold_records,
            "sales_totals": sales_totals,
        },
        "brand_breakdown": brand_breakdown,
        "brand_totals": brand_totals,
    }


def get_exchange_rates_cached(
    conn: sqlite3.Connection,
    base_currency: str = "USD",
    force_refresh: bool = False,
    ttl_seconds: int = 21600,
    fetcher: Any = None,
    lang: str = "en",
    provider: str = "frankfurter",
    manual_rates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return cached or freshly fetched exchange rates for base_currency with offline fallback."""
    base = str(base_currency or "").strip().upper()
    if base not in VALID_ISO_CURRENCIES:
        raise ValueError(i18n.t("errors.invalid_currency", lang))
    prov = str(provider or "frankfurter").strip().lower()
    if prov not in EXCHANGE_RATE_PROVIDERS:
        raise ValueError(i18n.t("errors.invalid_rate_provider", lang))

    if prov == "manual":
        rates: dict[str, float] = {base: 1.0}
        if isinstance(manual_rates, dict):
            for raw_k, raw_v in manual_rates.items():
                cur = str(raw_k or "").strip().upper()
                if cur not in VALID_ISO_CURRENCIES or cur == base:
                    continue
                num = _to_finite_float(raw_v)
                if num is not None and num > 0:
                    rates[cur] = 1.0 / num
        return {
            "base": base,
            "rates": rates,
            "fetched_at": "",
            "source": "manual",
            "provider": "manual",
            "cached": False,
            "stale": False,
            "offline_fallback": False,
        }

    cache_key = base if prov == "frankfurter" else f"{prov}:{base}"
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cached_row = conn.execute(
        """
        SELECT base_currency, rates_json, fetched_at, source
        FROM exchange_rates_cache
        WHERE base_currency = ?
        """,
        (cache_key,),
    ).fetchone()

    cached_rates: dict[str, float] | None = None
    cached_fetched_at = ""
    cached_source = prov
    cached_dt: datetime.datetime | None = None

    if cached_row is not None:
        cached_fetched_at = str(cached_row["fetched_at"] or "")
        cached_source = str(cached_row["source"] or prov)
        cached_dt = _parse_iso_utc(cached_fetched_at)
        try:
            parsed_rates = json.loads(cached_row["rates_json"] or "{}")
            cached_rates = _normalize_rates_map(parsed_rates, base)
        except (json.JSONDecodeError, TypeError, ValueError):
            cached_rates = None

    if (
        cached_rates is not None
        and cached_dt is not None
        and not force_refresh
        and (now_utc - cached_dt).total_seconds() < ttl_seconds
    ):
        return {
            "base": base,
            "rates": cached_rates,
            "fetched_at": cached_fetched_at,
            "source": cached_source,
            "provider": prov,
            "cached": True,
            "stale": False,
            "offline_fallback": False,
        }

    if fetcher is None:
        import integrations

        if prov == "frankfurter":
            fetcher = integrations.fetch_exchange_rates
        else:
            fetcher = lambda b: integrations.fetch_exchange_rates(b, provider=prov)

    try:
        payload = fetcher(base)
        rates = _normalize_rates_map(
            payload.get("rates") if isinstance(payload, dict) else None, base
        )
        source = str((payload or {}).get("source") or prov).strip() or prov
        date_str = str((payload or {}).get("date") or "").strip()
        fetched_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO exchange_rates_cache (base_currency, rates_json, fetched_at, source)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(base_currency) DO UPDATE SET
                rates_json = excluded.rates_json,
                fetched_at = excluded.fetched_at,
                source = excluded.source
            """,
            (cache_key, json.dumps(rates), fetched_at, source),
        )
        conn.commit()
        result: dict[str, Any] = {
            "base": base,
            "rates": rates,
            "fetched_at": fetched_at,
            "source": source,
            "provider": prov,
            "cached": False,
            "stale": False,
            "offline_fallback": False,
        }
        if date_str:
            result["date"] = date_str
        return result
    except Exception as exc:
        if cached_rates is not None:
            return {
                "base": base,
                "rates": cached_rates,
                "fetched_at": cached_fetched_at,
                "source": cached_source,
                "provider": prov,
                "cached": True,
                "stale": True,
                "offline_fallback": False,
                "error": str(exc),
            }
        return {
            "base": base,
            "rates": {base: 1.0},
            "fetched_at": "",
            "source": "offline",
            "provider": prov,
            "cached": False,
            "stale": True,
            "offline_fallback": True,
            "error": str(exc),
        }


def get_historical_rates_cached(
    conn: sqlite3.Connection,
    date_str: str,
    base_currency: str = "USD",
    provider: str = "frankfurter",
    fetcher: Any = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Return permanently cached or freshly fetched historical exchange rates for date_str."""
    clean_date = str(date_str or "").strip()
    if not _ISO_DATE_RE.match(clean_date):
        raise ValueError(i18n.t("errors.invalid_date", lang))
    try:
        parsed_date = datetime.date.fromisoformat(clean_date)
    except ValueError as exc:
        raise ValueError(i18n.t("errors.invalid_date", lang)) from exc
    if parsed_date > datetime.datetime.now(datetime.timezone.utc).date():
        raise ValueError(i18n.t("errors.invalid_date", lang))

    base = str(base_currency or "USD").strip().upper()
    if base not in VALID_ISO_CURRENCIES:
        raise ValueError(i18n.t("errors.invalid_currency", lang))
    prov = str(provider or "frankfurter").strip().lower()
    if prov not in ("frankfurter", "tcmb"):
        raise ValueError(i18n.t("errors.invalid_rate_provider", lang))

    cache_key = f"{prov}:{base}:{clean_date}"
    cached_row = conn.execute(
        """
        SELECT rates_json, effective_date, fetched_at, source
        FROM historical_rates_cache
        WHERE cache_key = ?
        """,
        (cache_key,),
    ).fetchone()
    if cached_row is not None:
        try:
            parsed_rates = json.loads(cached_row["rates_json"] or "{}")
            rates = _normalize_rates_map(parsed_rates, base)
            return {
                "base": base,
                "requested_date": clean_date,
                "effective_date": str(cached_row["effective_date"] or clean_date),
                "rates": rates,
                "fetched_at": str(cached_row["fetched_at"] or ""),
                "source": str(cached_row["source"] or prov),
                "provider": prov,
                "cached": True,
            }
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    if fetcher is not None:
        res = fetcher(clean_date, base)
    else:
        import integrations

        res = integrations.fetch_historical_exchange_rates(
            clean_date, base_currency=base, provider=prov
        )

    rates = _normalize_rates_map(res.get("rates") if isinstance(res, dict) else None, base)
    effective_date = str((res or {}).get("date") or clean_date).strip() or clean_date
    source = str((res or {}).get("source") or prov).strip() or prov
    fetched_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR REPLACE INTO historical_rates_cache
            (cache_key, rates_json, effective_date, fetched_at, source)
        VALUES (?, ?, ?, ?, ?)
        """,
        (cache_key, json.dumps(rates), effective_date, fetched_at, source),
    )
    conn.commit()
    return {
        "base": base,
        "requested_date": clean_date,
        "effective_date": effective_date,
        "rates": rates,
        "fetched_at": fetched_at,
        "source": source,
        "provider": prov,
        "cached": False,
    }


def verify_historical_rate(
    conn: sqlite3.Connection,
    warehouse_id: int,
    date_str: str,
    item_currency: str,
    recorded_rate: Any = None,
    recorded_base: str = "",
    provider: str = "",
    fetcher: Any = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Compare a recorded purchase rate against the provider's historical rate without modifying inventory."""
    wid = int(warehouse_id)
    ws_rows = conn.execute(
        """
        SELECT key, value FROM warehouse_settings
        WHERE warehouse_id = ?
          AND key IN ('base_currency', 'exchange_rate_provider')
        """,
        (wid,),
    ).fetchall()
    ws_map = {str(r["key"]): str(r["value"] or "") for r in ws_rows}
    raw_wh_base = (ws_map.get("base_currency") or DEFAULT_SETTINGS.get("base_currency", "USD")).strip().upper()
    wh_base = raw_wh_base if raw_wh_base in VALID_ISO_CURRENCIES else "USD"
    raw_wh_provider = (
        ws_map.get("exchange_rate_provider")
        or DEFAULT_SETTINGS.get("exchange_rate_provider", "frankfurter")
    ).strip().lower()
    wh_provider = raw_wh_provider if raw_wh_provider in EXCHANGE_RATE_PROVIDERS else "frankfurter"

    base = parse_purchase_rate_base(recorded_base, lang=lang) or wh_base
    eff_provider = str(provider or "").strip().lower() or wh_provider
    if eff_provider == "manual":
        eff_provider = "frankfurter"
    if eff_provider not in ("frankfurter", "tcmb"):
        raise ValueError(i18n.t("errors.invalid_rate_provider", lang))

    rec_rate = parse_purchase_rate(recorded_rate, lang=lang)
    item_cur = str(item_currency or "").strip().upper()
    if item_cur not in VALID_ISO_CURRENCIES:
        raise ValueError(i18n.t("errors.invalid_currency", lang))

    res = get_historical_rates_cached(
        conn,
        date_str,
        base_currency=base,
        provider=eff_provider,
        fetcher=fetcher,
        lang=lang,
    )
    rates = res["rates"]
    if item_cur == base:
        provider_rate: float | None = 1.0
    else:
        raw_inv = _to_finite_float(rates.get(item_cur))
        provider_rate = round(1.0 / raw_inv, 6) if raw_inv is not None and raw_inv > 0 else None

    if rec_rate is not None and provider_rate is not None:
        diff_amount: float | None = round(provider_rate - rec_rate, 6)
        diff_pct: float | None = round((provider_rate - rec_rate) / rec_rate * 100.0, 2)
        matches: bool | None = abs(diff_pct) < 0.5
    else:
        diff_amount = None
        diff_pct = None
        matches = None

    return {
        "requested_date": res["requested_date"],
        "effective_date": res["effective_date"],
        "item_currency": item_cur,
        "base_currency": base,
        "provider": eff_provider,
        "source": res["source"],
        "cached": res["cached"],
        "recorded_rate": rec_rate,
        "provider_rate": provider_rate,
        "diff_amount": diff_amount,
        "diff_pct": diff_pct,
        "matches": matches,
    }


def get_portfolio_summary(
    conn: sqlite3.Connection,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
    force_refresh_rates: bool = False,
    fetcher: Any = None,
) -> dict[str, Any]:
    """Compute warehouse portfolio valuation summary converted to base_currency."""
    wid = int(warehouse_id)
    ws_rows = conn.execute(
        """
        SELECT key, value FROM warehouse_settings
        WHERE warehouse_id = ?
          AND key IN ('base_currency', 'exchange_rate_provider', 'manual_exchange_rates_json')
        """,
        (wid,),
    ).fetchall()
    ws_map = {str(r["key"]): str(r["value"] or "") for r in ws_rows}

    raw_base = (ws_map.get("base_currency") or DEFAULT_SETTINGS.get("base_currency", "USD")).strip().upper()
    base_currency = raw_base if raw_base in VALID_ISO_CURRENCIES else "USD"

    raw_provider = (
        ws_map.get("exchange_rate_provider")
        or DEFAULT_SETTINGS.get("exchange_rate_provider", "frankfurter")
    ).strip().lower()
    provider = raw_provider if raw_provider in EXCHANGE_RATE_PROVIDERS else "frankfurter"

    manual_rates: dict[str, float] = {}
    try:
        parsed_manual = json.loads(ws_map.get("manual_exchange_rates_json") or "{}")
    except json.JSONDecodeError:
        parsed_manual = {}
    if isinstance(parsed_manual, dict):
        for raw_k, raw_v in parsed_manual.items():
            cur = str(raw_k or "").strip().upper()
            if cur not in VALID_ISO_CURRENCIES:
                continue
            num = _to_finite_float(raw_v)
            if num is not None and num > 0:
                manual_rates[cur] = num

    rates_result = get_exchange_rates_cached(
        conn,
        base_currency=base_currency,
        force_refresh=force_refresh_rates,
        fetcher=fetcher,
        provider=provider,
        manual_rates=manual_rates,
    )
    rates = rates_result["rates"]

    set_rows = conn.execute(
        """
        SELECT purchase_price, currency, purchase_exchange_rate, purchase_rate_base,
               current_value, eol_status, catalog_part_count
        FROM sets
        WHERE warehouse_id = ? AND inventory_status = 'Active'
        """,
        (wid,),
    ).fetchall()

    part_rows = conn.execute(
        """
        SELECT purchase_price, currency, purchase_exchange_rate, purchase_rate_base
        FROM parts
        WHERE warehouse_id = ? AND inventory_status = 'Active' AND purchase_price IS NOT NULL
        """,
        (wid,),
    ).fetchall()

    sets_total_count = len(set_rows)
    sets_valued_count = 0
    sets_valued_with_cost_count = 0
    sets_valued_with_rec_cost_count = 0
    total_purchase_cost = 0.0
    recorded_purchase_cost = 0.0
    total_current_value = 0.0
    valued_with_cost_current = 0.0
    valued_with_cost_purchase = 0.0
    valued_with_cost_rec_current = 0.0
    valued_with_cost_rec_purchase = 0.0
    piece_cost_sum = 0.0
    piece_count_sum = 0
    parts_cost_total = 0.0
    recorded_parts_cost_total = 0.0
    recorded_rates_used_count = 0
    eol_counts: dict[str, int] = {status: 0 for status in VALID_EOL_STATUSES}
    unconverted: set[str] = set()

    for row in set_rows:
        eol = str(row["eol_status"] or "").strip().lower()
        if eol not in eol_counts:
            eol = "unknown"
        eol_counts[eol] += 1

        raw_cur = str(row["currency"] or "").strip().upper() or base_currency
        raw_cost = _to_finite_float(row["purchase_price"])
        raw_val = _to_finite_float(row["current_value"])
        raw_pieces = _to_finite_int(row["catalog_part_count"])

        conv_cost = (
            _convert_to_base(raw_cost, raw_cur, base_currency, rates, unconverted)
            if raw_cost is not None
            else None
        )
        conv_val = (
            _convert_to_base(raw_val, raw_cur, base_currency, rates, unconverted)
            if raw_val is not None
            else None
        )

        rec_cost: float | None = None
        if raw_cost is not None:
            rec_rate = _to_finite_float(row["purchase_exchange_rate"])
            rec_base = str(row["purchase_rate_base"] or "").strip().upper() or base_currency
            if (
                raw_cur != base_currency
                and rec_rate is not None
                and rec_rate > 0
                and rec_base == base_currency
            ):
                rec_cost = raw_cost * rec_rate
                recorded_rates_used_count += 1
            else:
                rec_cost = conv_cost

        if conv_cost is not None:
            total_purchase_cost += conv_cost
            if raw_pieces is not None and raw_pieces > 0:
                piece_cost_sum += conv_cost
                piece_count_sum += raw_pieces

        if rec_cost is not None:
            recorded_purchase_cost += rec_cost

        if conv_val is not None:
            total_current_value += conv_val
            sets_valued_count += 1
            if conv_cost is not None:
                valued_with_cost_current += conv_val
                valued_with_cost_purchase += conv_cost
                sets_valued_with_cost_count += 1
            if rec_cost is not None:
                valued_with_cost_rec_current += conv_val
                valued_with_cost_rec_purchase += rec_cost
                sets_valued_with_rec_cost_count += 1

    for row in part_rows:
        raw_cost = _to_finite_float(row["purchase_price"])
        if raw_cost is None:
            continue
        raw_cur = str(row["currency"] or "").strip().upper() or base_currency
        conv_cost = _convert_to_base(
            raw_cost, raw_cur, base_currency, rates, unconverted
        )
        if conv_cost is not None:
            parts_cost_total += conv_cost

        rec_rate = _to_finite_float(row["purchase_exchange_rate"])
        rec_base = str(row["purchase_rate_base"] or "").strip().upper() or base_currency
        if (
            raw_cur != base_currency
            and rec_rate is not None
            and rec_rate > 0
            and rec_base == base_currency
        ):
            rec_cost = raw_cost * rec_rate
            recorded_rates_used_count += 1
        else:
            rec_cost = conv_cost

        if rec_cost is not None:
            recorded_parts_cost_total += rec_cost

    if sets_valued_with_cost_count > 0:
        total_profit_loss: float | None = round(
            valued_with_cost_current - valued_with_cost_purchase, 2
        )
        total_profit_loss_pct: float | None = (
            round(
                ((valued_with_cost_current - valued_with_cost_purchase) / valued_with_cost_purchase)
                * 100,
                2,
            )
            if valued_with_cost_purchase > 0
            else None
        )
    else:
        total_profit_loss = None
        total_profit_loss_pct = None

    if sets_valued_with_rec_cost_count > 0:
        recorded_profit_loss: float | None = round(
            valued_with_cost_rec_current - valued_with_cost_rec_purchase, 2
        )
        recorded_profit_loss_pct: float | None = (
            round(
                (
                    (valued_with_cost_rec_current - valued_with_cost_rec_purchase)
                    / valued_with_cost_rec_purchase
                )
                * 100,
                2,
            )
            if valued_with_cost_rec_purchase > 0
            else None
        )
    else:
        recorded_profit_loss = None
        recorded_profit_loss_pct = None

    avg_price_per_piece = (
        round(piece_cost_sum / piece_count_sum, 4) if piece_count_sum > 0 else None
    )

    rates_meta: dict[str, Any] = {
        "base": rates_result["base"],
        "rates": rates,
        "provider": rates_result.get("provider", provider),
        "fetched_at": rates_result.get("fetched_at", ""),
        "source": rates_result.get("source", ""),
        "cached": bool(rates_result.get("cached", False)),
        "stale": bool(rates_result.get("stale", False)),
        "offline_fallback": bool(rates_result.get("offline_fallback", False)),
    }
    if rates_result.get("date"):
        rates_meta["date"] = rates_result["date"]
    if rates_result.get("error"):
        rates_meta["error"] = rates_result["error"]

    return {
        "base_currency": base_currency,
        "total_purchase_cost": round(total_purchase_cost, 2),
        "total_current_value": round(total_current_value, 2),
        "total_profit_loss": total_profit_loss,
        "total_profit_loss_pct": total_profit_loss_pct,
        "sets_total_count": sets_total_count,
        "sets_valued_count": sets_valued_count,
        "parts_cost_total": round(parts_cost_total, 2),
        "recorded_purchase_cost": round(recorded_purchase_cost, 2),
        "recorded_parts_cost_total": round(recorded_parts_cost_total, 2),
        "recorded_profit_loss": recorded_profit_loss,
        "recorded_profit_loss_pct": recorded_profit_loss_pct,
        "recorded_rates_used_count": recorded_rates_used_count,
        "avg_price_per_piece": avg_price_per_piece,
        "eol_counts": eol_counts,
        "unconverted_currencies": sorted(unconverted),
        "rates_meta": rates_meta,
    }
