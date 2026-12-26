"""Read-only reporting repository (Phase C5).

Zero live HTTP calls: currency conversions rely exclusively on recorded purchase
rates (`purchase_exchange_rate`) and cached/manual rates already stored in SQLite.
Inventory and loans reports never include price, invoice, or cost fields.
"""

from __future__ import annotations

import datetime
import json
import re
import sqlite3
from typing import Any

import i18n
from backend.db_core import (
    DEFAULT_SETTINGS,
    EXCHANGE_RATE_PROVIDERS,
    OPEN_MISSING_STATUSES,
    VALID_EOL_STATUSES,
    VALID_ISO_CURRENCIES,
)
from backend.http_utils import _csv_response
from backend.repos.inventory import (
    _convert_to_base,
    _normalize_rates_map,
    _to_finite_float,
    _to_finite_int,
    resolve_missing_set_name,
)
from backend.repos.lifecycle import list_loans

_ISO_DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PURCHASE_SOURCE_VALUE = "Purchase"
_TRADE_REMOVAL_REASON = "Traded"


def _date_prefix(raw: Any) -> str:
    """Extract YYYY-MM-DD prefix from an ISO date or timestamp string, or ''."""
    s = str(raw or "").strip()
    if len(s) >= 10:
        head = s[:10]
        if _ISO_DATE_PREFIX_RE.match(head):
            return head
    return ""


def _matches_date_range(
    raw_date: Any, date_from: str | None, date_to: str | None
) -> bool:
    if not date_from and not date_to:
        return True
    d = _date_prefix(raw_date)
    if not d:
        return False
    if date_from and d < date_from:
        return False
    if date_to and d > date_to:
        return False
    return True


def _matches_brand(value: Any, brand_filter: str | None) -> bool:
    if not brand_filter:
        return True
    return str(value or "").strip().casefold() == brand_filter.casefold()


def _load_warehouse_fx_context(
    conn: sqlite3.Connection, warehouse_id: int
) -> tuple[str, dict[str, float], str, str]:
    """Load base currency and offline/cached/manual FX rates with zero HTTP calls.

    Returns `(base_currency, rates_map, source, fetched_at)`.
    `rates_map[CUR]` follows `backend.repos.inventory._convert_to_base` semantics:
    `1 base_currency = rates_map[CUR] CUR`, so converting `amount` in `CUR` to
    `base_currency` divides by `rates_map[CUR]`.
    """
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

    raw_base = (
        ws_map.get("base_currency") or DEFAULT_SETTINGS.get("base_currency", "USD")
    ).strip().upper()
    base_currency = raw_base if raw_base in VALID_ISO_CURRENCIES else "USD"

    raw_provider = (
        ws_map.get("exchange_rate_provider")
        or DEFAULT_SETTINGS.get("exchange_rate_provider", "frankfurter")
    ).strip().lower()
    provider = raw_provider if raw_provider in EXCHANGE_RATE_PROVIDERS else "frankfurter"

    if provider == "manual":
        rates: dict[str, float] = {base_currency: 1.0}
        try:
            parsed_manual = json.loads(ws_map.get("manual_exchange_rates_json") or "{}")
        except json.JSONDecodeError:
            parsed_manual = {}
        if isinstance(parsed_manual, dict):
            for raw_k, raw_v in parsed_manual.items():
                cur = str(raw_k or "").strip().upper()
                if cur not in VALID_ISO_CURRENCIES or cur == base_currency:
                    continue
                num = _to_finite_float(raw_v)
                if num is not None and num > 0:
                    rates[cur] = 1.0 / num
        return base_currency, rates, "manual", ""

    cache_key = base_currency if provider == "frankfurter" else f"{provider}:{base_currency}"
    cached_row = conn.execute(
        """
        SELECT rates_json, fetched_at, source
        FROM exchange_rates_cache
        WHERE base_currency = ?
        """,
        (cache_key,),
    ).fetchone()
    if cached_row is not None:
        try:
            parsed_rates = json.loads(cached_row["rates_json"] or "{}")
            rates = _normalize_rates_map(parsed_rates, base_currency)
            source = str(cached_row["source"] or provider).strip() or provider
            fetched_at = str(cached_row["fetched_at"] or "")
            return base_currency, rates, source, fetched_at
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    return base_currency, {base_currency: 1.0}, "offline", ""


def _convert_with_recorded_or_current(
    amount: float | None,
    currency: str,
    base_currency: str,
    rec_rate: float | None,
    rec_base: str,
    rates: dict[str, float],
    unconverted: set[str],
) -> tuple[float | None, float | None, bool]:
    """Return `(recorded_base_total, current_base_total, used_recorded_rate)`."""
    if amount is None:
        return None, None, False
    cur = currency or base_currency
    current_val = _convert_to_base(amount, cur, base_currency, rates, unconverted)
    rec_base_norm = (rec_base or "").strip().upper() or base_currency
    if (
        cur != base_currency
        and rec_rate is not None
        and rec_rate > 0
        and rec_base_norm == base_currency
    ):
        return amount * rec_rate, current_val, True
    return current_val, current_val, False


def _finalize_sum(
    total: float, converted_count: int, expected_count: int
) -> float | None:
    if expected_count == 0:
        return 0.0
    if converted_count == 0:
        return None
    return round(total, 2)


def get_purchases_report(
    conn: sqlite3.Connection,
    warehouse_id: int,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    brand: str | None = None,
    item_type: str | None = None,
    currency: str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Build purchases report across active sets and parts in `warehouse_id`.

    Note: `purchase_price` on `parts` is stored as the total lot price
    (consistent with `backend.repos.inventory.get_portfolio_summary`).
    """
    wid = int(warehouse_id)
    base_currency, rates, rates_source, rates_fetched_at = _load_warehouse_fx_context(
        conn, wid
    )
    clean_brand = str(brand or "").strip() or None
    clean_type = str(item_type or "").strip().lower() or None
    clean_currency = str(currency or "").strip().upper() or None
    clean_from = str(date_from or "").strip() or None
    clean_to = str(date_to or "").strip() or None

    raw_items: list[tuple[str, sqlite3.Row]] = []
    if clean_type in (None, "set"):
        set_rows = conn.execute(
            """
            SELECT set_code AS id, set_code AS code, set_name AS name, brand,
                   1 AS quantity, source_type, source_date, source_person_place,
                   purchase_price, currency, purchase_exchange_rate,
                   purchase_rate_base, receipt_photo_id
            FROM sets
            WHERE warehouse_id = ?
              AND inventory_status = 'Active'
              AND (source_type = ? OR purchase_price IS NOT NULL)
            """,
            (wid, _PURCHASE_SOURCE_VALUE),
        ).fetchall()
        raw_items.extend(("set", r) for r in set_rows)

    if clean_type in (None, "part"):
        part_rows = conn.execute(
            """
            SELECT part_id AS id, part_code AS code, part_name AS name, brand,
                   quantity, source_type, source_date, source_person_place,
                   purchase_price, currency, purchase_exchange_rate,
                   purchase_rate_base, receipt_photo_id
            FROM parts
            WHERE warehouse_id = ?
              AND inventory_status = 'Active'
              AND (source_type = ? OR purchase_price IS NOT NULL)
            """,
            (wid, _PURCHASE_SOURCE_VALUE),
        ).fetchall()
        raw_items.extend(("part", r) for r in part_rows)

    unconverted: set[str] = set()
    rows: list[dict[str, Any]] = []
    total_qty = 0
    priced_rows_count = 0
    rec_sum = 0.0
    rec_conv_count = 0
    cur_sum = 0.0
    cur_conv_count = 0
    rec_rates_used = 0
    by_currency_map: dict[str, dict[str, Any]] = {}
    by_brand_map: dict[str, dict[str, Any]] = {}

    for itype, r in raw_items:
        if not _matches_brand(r["brand"], clean_brand):
            continue
        if not _matches_date_range(r["source_date"], clean_from, clean_to):
            continue
        cur = str(r["currency"] or "").strip().upper() or base_currency
        if clean_currency and cur != clean_currency:
            continue

        price = _to_finite_float(r["purchase_price"])
        rec_rate = _to_finite_float(r["purchase_exchange_rate"])
        rec_base = str(r["purchase_rate_base"] or "").strip().upper()
        rec_total, cur_total, used_rec = _convert_with_recorded_or_current(
            price, cur, base_currency, rec_rate, rec_base, rates, unconverted
        )
        if used_rec:
            rec_rates_used += 1

        qty = int(r["quantity"] or 0)
        total_qty += qty
        if price is not None:
            priced_rows_count += 1
        if rec_total is not None:
            rec_sum += rec_total
            rec_conv_count += 1
        if cur_total is not None:
            cur_sum += cur_total
            cur_conv_count += 1

        c_entry = by_currency_map.setdefault(
            cur, {"currency": cur, "count": 0, "original_total": 0.0}
        )
        c_entry["count"] += 1
        if price is not None:
            c_entry["original_total"] += price

        brand_label = str(r["brand"] or "").strip()
        b_entry = by_brand_map.setdefault(
            brand_label,
            {
                "brand": brand_label,
                "count": 0,
                "total_quantity": 0,
                "priced_count": 0,
                "rec_sum": 0.0,
                "rec_count": 0,
                "cur_sum": 0.0,
                "cur_count": 0,
            },
        )
        b_entry["count"] += 1
        b_entry["total_quantity"] += qty
        if price is not None:
            b_entry["priced_count"] += 1
        if rec_total is not None:
            b_entry["rec_sum"] += rec_total
            b_entry["rec_count"] += 1
        if cur_total is not None:
            b_entry["cur_sum"] += cur_total
            b_entry["cur_count"] += 1

        receipt_id = str(r["receipt_photo_id"] or "").strip()
        purchase_date = _date_prefix(r["source_date"]) or str(
            r["source_date"] or ""
        ).strip()
        rows.append(
            {
                "item_type": itype,
                "id": str(r["id"] or ""),
                "code": str(r["code"] or ""),
                "name": str(r["name"] or ""),
                "brand": brand_label,
                "quantity": qty,
                "purchase_date": purchase_date,
                "seller": str(r["source_person_place"] or "").strip(),
                "source_type": str(r["source_type"] or "").strip(),
                "invoice_photo_id": receipt_id,
                "has_invoice": bool(receipt_id),
                "price": round(price, 2) if price is not None else None,
                "currency": cur,
                "purchase_rate": rec_rate,
                "purchase_rate_base": rec_base,
                "used_recorded_rate": used_rec,
                "recorded_base_total": round(rec_total, 2) if rec_total is not None else None,
                "current_base_total": round(cur_total, 2) if cur_total is not None else None,
            }
        )

    rows.sort(
        key=lambda x: (
            x["purchase_date"] or "",
            x["item_type"],
            x["code"],
        ),
        reverse=True,
    )

    by_currency = [
        {
            "currency": entry["currency"],
            "count": entry["count"],
            "original_total": round(entry["original_total"], 2),
        }
        for entry in sorted(by_currency_map.values(), key=lambda e: e["currency"])
    ]

    by_brand = [
        {
            "brand": entry["brand"],
            "count": entry["count"],
            "total_quantity": entry["total_quantity"],
            "recorded_total_base": _finalize_sum(
                entry["rec_sum"], entry["rec_count"], entry["priced_count"]
            ),
            "current_total_base": _finalize_sum(
                entry["cur_sum"], entry["cur_count"], entry["priced_count"]
            ),
        }
        for entry in by_brand_map.values()
    ]
    by_brand.sort(
        key=lambda e: (
            e["current_total_base"] is None,
            -(e["current_total_base"] or 0.0),
            e["brand"].casefold(),
        )
    )

    return {
        "report_type": "purchases",
        "base_currency": base_currency,
        "filters": {
            "date_from": clean_from,
            "date_to": clean_to,
            "brand": clean_brand,
            "item_type": clean_type,
            "currency": clean_currency,
        },
        "summary": {
            "row_count": len(rows),
            "total_quantity": total_qty,
            "base_currency": base_currency,
            "recorded_total_base": _finalize_sum(rec_sum, rec_conv_count, priced_rows_count),
            "current_total_base": _finalize_sum(cur_sum, cur_conv_count, priced_rows_count),
            "recorded_rates_used_count": rec_rates_used,
            "unconverted_currencies": sorted(unconverted),
            "rates_source": rates_source,
            "rates_fetched_at": rates_fetched_at,
            "by_currency": by_currency,
            "by_brand": by_brand,
        },
        "rows": rows,
    }


def get_valuation_report(
    conn: sqlite3.Connection,
    warehouse_id: int,
    *,
    brand: str | None = None,
    eol_status: str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Build set valuation report converted to the warehouse's `base_currency` (offline FX)."""
    wid = int(warehouse_id)
    base_currency, rates, rates_source, rates_fetched_at = _load_warehouse_fx_context(
        conn, wid
    )
    clean_brand = str(brand or "").strip() or None
    clean_eol = (
        str(eol_status).strip().lower()
        if eol_status is not None and str(eol_status).strip() != ""
        else None
    )

    set_rows = conn.execute(
        """
        SELECT set_code, set_name, brand, catalog_part_count, eol_status,
               purchase_price, currency, purchase_exchange_rate,
               purchase_rate_base, current_value
        FROM sets
        WHERE warehouse_id = ? AND inventory_status = 'Active'
        ORDER BY set_code ASC
        """,
        (wid,),
    ).fetchall()

    unconverted: set[str] = set()
    rows: list[dict[str, Any]] = []
    priced_count = 0
    valued_expected_count = 0
    valued_count = 0
    purchase_sum = 0.0
    purchase_conv_count = 0
    current_sum = 0.0
    pair_purchase_sum = 0.0
    pair_current_sum = 0.0
    pair_count = 0
    piece_cost_sum = 0.0
    piece_count_sum = 0
    eol_map: dict[str, dict[str, Any]] = {}

    for r in set_rows:
        if not _matches_brand(r["brand"], clean_brand):
            continue
        raw_eol = str(r["eol_status"] or "").strip().lower()
        norm_eol = raw_eol if raw_eol in VALID_EOL_STATUSES else "unknown"
        if clean_eol is not None:
            if clean_eol == "unknown":
                if norm_eol not in ("", "unknown"):
                    continue
            elif norm_eol != clean_eol:
                continue

        cur = str(r["currency"] or "").strip().upper() or base_currency
        price = _to_finite_float(r["purchase_price"])
        current_val = _to_finite_float(r["current_value"])
        pieces = _to_finite_int(r["catalog_part_count"])
        rec_rate = _to_finite_float(r["purchase_exchange_rate"])
        rec_base = str(r["purchase_rate_base"] or "").strip().upper()

        rec_purchase_base, purchase_base, _ = _convert_with_recorded_or_current(
            price, cur, base_currency, rec_rate, rec_base, rates, unconverted
        )
        current_base = (
            _convert_to_base(current_val, cur, base_currency, rates, unconverted)
            if current_val is not None
            else None
        )

        if price is not None:
            priced_count += 1
        if purchase_base is not None:
            purchase_sum += purchase_base
            purchase_conv_count += 1
            if pieces is not None and pieces > 0:
                piece_cost_sum += purchase_base
                piece_count_sum += pieces

        if current_val is not None:
            valued_expected_count += 1
        if current_base is not None:
            current_sum += current_base
            valued_count += 1

        if purchase_base is not None and current_base is not None:
            profit_loss_base: float | None = round(current_base - purchase_base, 2)
            profit_loss_pct: float | None = (
                round(((current_base - purchase_base) / purchase_base) * 100.0, 2)
                if purchase_base > 0
                else None
            )
            pair_purchase_sum += purchase_base
            pair_current_sum += current_base
            pair_count += 1
        else:
            profit_loss_base = None
            profit_loss_pct = None

        cost_per_piece_base: float | None = (
            round(purchase_base / pieces, 4)
            if purchase_base is not None and pieces is not None and pieces > 0
            else None
        )

        eol_key = norm_eol or "unknown"
        e_entry = eol_map.setdefault(
            eol_key,
            {
                "eol_status": eol_key,
                "set_count": 0,
                "priced_count": 0,
                "valued_expected_count": 0,
                "valued_count": 0,
                "purchase_sum": 0.0,
                "purchase_conv_count": 0,
                "current_sum": 0.0,
            },
        )
        e_entry["set_count"] += 1
        if price is not None:
            e_entry["priced_count"] += 1
        if purchase_base is not None:
            e_entry["purchase_sum"] += purchase_base
            e_entry["purchase_conv_count"] += 1
        if current_val is not None:
            e_entry["valued_expected_count"] += 1
        if current_base is not None:
            e_entry["current_sum"] += current_base
            e_entry["valued_count"] += 1

        rows.append(
            {
                "id": str(r["set_code"] or ""),
                "set_code": str(r["set_code"] or ""),
                "set_name": str(r["set_name"] or ""),
                "brand": str(r["brand"] or ""),
                "part_count": pieces,
                "eol_status": eol_key,
                "purchase_price": round(price, 2) if price is not None else None,
                "currency": cur,
                "purchase_base": round(purchase_base, 2) if purchase_base is not None else None,
                "recorded_purchase_base": (
                    round(rec_purchase_base, 2) if rec_purchase_base is not None else None
                ),
                "current_value": round(current_val, 2) if current_val is not None else None,
                "current_value_base": round(current_base, 2) if current_base is not None else None,
                "profit_loss_base": profit_loss_base,
                "profit_loss_pct": profit_loss_pct,
                "cost_per_piece_base": cost_per_piece_base,
            }
        )

    if pair_count > 0:
        total_pl: float | None = round(pair_current_sum - pair_purchase_sum, 2)
        total_pl_pct: float | None = (
            round(((pair_current_sum - pair_purchase_sum) / pair_purchase_sum) * 100.0, 2)
            if pair_purchase_sum > 0
            else None
        )
    else:
        total_pl = None
        total_pl_pct = None

    avg_cpp: float | None = (
        round(piece_cost_sum / piece_count_sum, 4) if piece_count_sum > 0 else None
    )

    eol_order = ("active", "retiring_soon", "retired", "rumored", "unknown")
    eol_breakdown = [
        {
            "eol_status": entry["eol_status"],
            "set_count": entry["set_count"],
            "valued_count": entry["valued_count"],
            "total_purchase_base": _finalize_sum(
                entry["purchase_sum"], entry["purchase_conv_count"], entry["priced_count"]
            ),
            "total_current_base": _finalize_sum(
                entry["current_sum"], entry["valued_count"], entry["valued_expected_count"]
            ),
        }
        for entry in sorted(
            eol_map.values(),
            key=lambda e: (
                eol_order.index(e["eol_status"])
                if e["eol_status"] in eol_order
                else len(eol_order),
                e["eol_status"],
            ),
        )
    ]

    return {
        "report_type": "valuation",
        "base_currency": base_currency,
        "filters": {
            "brand": clean_brand,
            "eol_status": clean_eol,
        },
        "summary": {
            "set_count": len(rows),
            "valued_count": valued_count,
            "base_currency": base_currency,
            "total_purchase_base": _finalize_sum(
                purchase_sum, purchase_conv_count, priced_count
            ),
            "total_current_base": _finalize_sum(
                current_sum, valued_count, valued_expected_count
            ),
            "total_profit_loss_base": total_pl,
            "total_profit_loss_pct": total_pl_pct,
            "avg_cost_per_piece_base": avg_cpp,
            "unconverted_currencies": sorted(unconverted),
            "rates_source": rates_source,
            "rates_fetched_at": rates_fetched_at,
            "eol_breakdown": eol_breakdown,
        },
        "rows": rows,
    }


def get_inventory_report(
    conn: sqlite3.Connection,
    warehouse_id: int,
    *,
    brand: str | None = None,
    location_id: int | str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Build non-financial inventory report by location, brand, and open missing parts."""
    wid = int(warehouse_id)
    clean_brand = str(brand or "").strip() or None
    loc_filter_mode: str | None = None
    loc_filter_id: int | None = None
    if location_id is not None and str(location_id).strip() != "":
        raw_loc = str(location_id).strip().lower()
        if raw_loc == "unassigned":
            loc_filter_mode = "unassigned"
        else:
            loc_filter_mode = "id"
            loc_filter_id = int(location_id)

    loc_rows = conn.execute(
        """
        SELECT id, code, name
        FROM storage_locations
        WHERE warehouse_id = ?
        ORDER BY code COLLATE NOCASE ASC
        """,
        (wid,),
    ).fetchall()
    defined_locations: dict[int, dict[str, Any]] = {
        int(r["id"]): {
            "location_id": int(r["id"]),
            "location_code": str(r["code"] or ""),
            "location_name": str(r["name"] or ""),
        }
        for r in loc_rows
    }

    part_rows = conn.execute(
        """
        SELECT brand, quantity, location_id
        FROM parts
        WHERE warehouse_id = ? AND inventory_status = 'Active'
        """,
        (wid,),
    ).fetchall()
    set_rows = conn.execute(
        """
        SELECT set_code, set_name, brand, location_id
        FROM sets
        WHERE warehouse_id = ? AND inventory_status = 'Active'
        """,
        (wid,),
    ).fetchall()

    # Track set names across all active sets in warehouse for missing-part enrichment.
    all_set_map: dict[str, str] = {
        str(r["set_code"]): str(r["set_name"] or "") for r in set_rows
    }
    all_set_brand: dict[str, str] = {
        str(r["set_code"]): str(r["brand"] or "") for r in set_rows
    }

    def _matches_loc(raw_lid: Any) -> tuple[bool, int | None]:
        lid = int(raw_lid) if raw_lid is not None and int(raw_lid) in defined_locations else None
        if loc_filter_mode == "unassigned":
            return lid is None, lid
        if loc_filter_mode == "id":
            return lid == loc_filter_id, lid
        return True, lid

    by_loc_map: dict[int | None, dict[str, Any]] = {}
    if not clean_brand:
        if loc_filter_mode is None:
            for lid, meta in defined_locations.items():
                by_loc_map[lid] = {
                    "location_id": lid,
                    "location_code": meta["location_code"],
                    "location_name": meta["location_name"],
                    "part_lots": 0,
                    "part_qty": 0,
                    "set_count": 0,
                }
        elif loc_filter_mode == "id" and loc_filter_id in defined_locations:
            meta = defined_locations[loc_filter_id]
            by_loc_map[loc_filter_id] = {
                "location_id": loc_filter_id,
                "location_code": meta["location_code"],
                "location_name": meta["location_name"],
                "part_lots": 0,
                "part_qty": 0,
                "set_count": 0,
            }

    by_brand_map: dict[str, dict[str, Any]] = {}

    def _ensure_loc_bucket(lid: int | None) -> dict[str, Any]:
        if lid not in by_loc_map:
            if lid is not None and lid in defined_locations:
                meta = defined_locations[lid]
                by_loc_map[lid] = {
                    "location_id": lid,
                    "location_code": meta["location_code"],
                    "location_name": meta["location_name"],
                    "part_lots": 0,
                    "part_qty": 0,
                    "set_count": 0,
                }
            else:
                by_loc_map[None] = {
                    "location_id": None,
                    "location_code": "",
                    "location_name": "",
                    "part_lots": 0,
                    "part_qty": 0,
                    "set_count": 0,
                }
        return by_loc_map[lid]

    def _ensure_brand_bucket(brand_val: str) -> dict[str, Any]:
        return by_brand_map.setdefault(
            brand_val,
            {
                "brand": brand_val,
                "part_lots": 0,
                "part_qty": 0,
                "set_count": 0,
                "open_missing": 0,
            },
        )

    total_part_lots = 0
    total_part_qty = 0
    for r in part_rows:
        if not _matches_brand(r["brand"], clean_brand):
            continue
        ok, lid = _matches_loc(r["location_id"])
        if not ok:
            continue
        qty = int(r["quantity"] or 0)
        b_label = str(r["brand"] or "").strip()
        total_part_lots += 1
        total_part_qty += qty
        lb = _ensure_loc_bucket(lid)
        lb["part_lots"] += 1
        lb["part_qty"] += qty
        bb = _ensure_brand_bucket(b_label)
        bb["part_lots"] += 1
        bb["part_qty"] += qty

    total_sets = 0
    matched_set_codes: set[str] = set()
    for r in set_rows:
        if not _matches_brand(r["brand"], clean_brand):
            continue
        ok, lid = _matches_loc(r["location_id"])
        if not ok:
            continue
        set_code = str(r["set_code"] or "")
        b_label = str(r["brand"] or "").strip()
        total_sets += 1
        matched_set_codes.add(set_code)
        lb = _ensure_loc_bucket(lid)
        lb["set_count"] += 1
        bb = _ensure_brand_bucket(b_label)
        bb["set_count"] += 1

    missing_rows = conn.execute(
        """
        SELECT related_set_code, brand, missing_quantity
        FROM missing_parts
        WHERE warehouse_id = ? AND procurement_status IN (?, ?)
        """,
        (wid, *OPEN_MISSING_STATUSES),
    ).fetchall()

    open_missing_count = 0
    open_missing_rows = 0
    missing_sets_map: dict[str, dict[str, Any]] = {}
    for r in missing_rows:
        set_code = str(r["related_set_code"] or "").strip()
        b_label = str(r["brand"] or "").strip()
        if not _matches_brand(b_label, clean_brand):
            continue
        if loc_filter_mode is not None and set_code not in matched_set_codes:
            continue
        qty = int(r["missing_quantity"] or 0)
        open_missing_count += qty
        open_missing_rows += 1
        bb = _ensure_brand_bucket(b_label)
        bb["open_missing"] += qty
        ms = missing_sets_map.setdefault(
            set_code,
            {
                "set_id": set_code,
                "set_code": set_code,
                "set_name": resolve_missing_set_name(set_code, all_set_map, lang=lang),
                "brand": all_set_brand.get(set_code) or b_label,
                "open_missing_rows": 0,
                "open_missing_count": 0,
            },
        )
        ms["open_missing_rows"] += 1
        ms["open_missing_count"] += qty

    by_location = sorted(
        by_loc_map.values(),
        key=lambda e: (
            e["location_id"] is None,
            e["location_code"].casefold(),
            e["location_id"] or 0,
        ),
    )
    by_brand = sorted(
        by_brand_map.values(),
        key=lambda e: (-e["part_qty"], -e["set_count"], e["brand"].casefold()),
    )
    missing_sets = sorted(
        missing_sets_map.values(),
        key=lambda e: (-e["open_missing_count"], e["set_code"].casefold()),
    )

    filter_loc_out: int | str | None = (
        "unassigned"
        if loc_filter_mode == "unassigned"
        else loc_filter_id if loc_filter_mode == "id" else None
    )

    return {
        "report_type": "inventory",
        "filters": {
            "brand": clean_brand,
            "location_id": filter_loc_out,
        },
        "summary": {
            "total_part_lots": total_part_lots,
            "total_part_qty": total_part_qty,
            "total_sets": total_sets,
            "open_missing_count": open_missing_count,
            "open_missing_rows": open_missing_rows,
            "defined_locations_count": len(defined_locations),
        },
        "by_location": by_location,
        "by_brand": by_brand,
        "missing_sets": missing_sets,
    }


def get_loans_report(
    conn: sqlite3.Connection,
    warehouse_id: int,
    *,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Build non-financial loans and removals/trades report for `warehouse_id`."""
    wid = int(warehouse_id)
    clean_status = str(status or "").strip() or None
    clean_status_low = clean_status.casefold() if clean_status else None
    clean_from = str(date_from or "").strip() or None
    clean_to = str(date_to or "").strip() or None
    today = datetime.date.today().isoformat()

    raw_loans = list_loans(conn, warehouse_id=wid)
    loans_out: list[dict[str, Any]] = []
    active_loans = 0
    overdue_loans = 0
    returned_loans = 0

    for item in raw_loans:
        if not _matches_date_range(item.get("loan_date"), clean_from, clean_to):
            continue
        loan_status = str(item.get("status") or "").strip()
        due_date = str(item.get("expected_return_date") or "").strip()
        due_prefix = _date_prefix(due_date)
        is_overdue = bool(loan_status == "On Loan" and due_prefix and due_prefix < today)

        if clean_status_low is not None:
            if clean_status_low == "overdue":
                if not is_overdue:
                    continue
            elif clean_status_low == "active":
                if loan_status != "On Loan":
                    continue
            elif clean_status_low == "returned":
                if loan_status != "Returned":
                    continue
            elif loan_status.casefold() != clean_status_low:
                continue

        if loan_status == "On Loan":
            active_loans += 1
        elif loan_status == "Returned":
            returned_loans += 1
        if is_overdue:
            overdue_loans += 1

        loans_out.append(
            {
                "id": int(item["id"]),
                "item_type": str(item.get("item_type") or ""),
                "item_id": str(item.get("item_id") or ""),
                "item_name": str(item.get("item_name") or ""),
                "brand": str(item.get("brand") or ""),
                "loan_type": str(item.get("loan_type") or ""),
                "borrower": str(item.get("recipient_or_location") or ""),
                "contact": str(item.get("contact") or ""),
                "quantity": int(item.get("quantity") or 0),
                "loan_date": str(item.get("loan_date") or ""),
                "due_date": due_date,
                "return_date": str(item.get("return_date") or ""),
                "status": loan_status,
                "is_overdue": is_overdue,
                "notes": str(item.get("notes") or ""),
            }
        )

    # Explicitly select non-financial columns only — never read sale_price / currency.
    removal_rows = conn.execute(
        """
        SELECT id, item_type, item_id, item_name, brand, color, quantity, reason,
               related_person_place, removal_date, notes, is_full_removal, is_restored,
               trade_received_description, linked_item_type, linked_item_id
        FROM inventory_removals
        WHERE warehouse_id = ?
        ORDER BY id DESC
        """,
        (wid,),
    ).fetchall()

    removals_out: list[dict[str, Any]] = []
    restored_removals = 0
    trade_count = 0

    for r in removal_rows:
        if not _matches_date_range(r["removal_date"], clean_from, clean_to):
            continue
        reason = str(r["reason"] or "").strip()
        is_restored = bool(r["is_restored"])
        is_trade = reason == _TRADE_REMOVAL_REASON
        if is_restored:
            restored_removals += 1
        if is_trade:
            trade_count += 1
        removals_out.append(
            {
                "id": int(r["id"]),
                "item_type": str(r["item_type"] or ""),
                "item_id": str(r["item_id"] or ""),
                "item_name": str(r["item_name"] or ""),
                "brand": str(r["brand"] or ""),
                "color": str(r["color"] or ""),
                "quantity": int(r["quantity"] or 0),
                "reason": reason,
                "person": str(r["related_person_place"] or ""),
                "date": str(r["removal_date"] or ""),
                "is_full_removal": bool(r["is_full_removal"]),
                "is_restored": is_restored,
                "is_trade": is_trade,
                "trade_counterpart": str(r["trade_received_description"] or ""),
                "linked_item_type": str(r["linked_item_type"] or ""),
                "linked_item_id": str(r["linked_item_id"] or ""),
                "notes": str(r["notes"] or ""),
            }
        )

    return {
        "report_type": "loans",
        "filters": {
            "status": clean_status,
            "date_from": clean_from,
            "date_to": clean_to,
        },
        "summary": {
            "active_loans": active_loans,
            "overdue_loans": overdue_loans,
            "returned_loans": returned_loans,
            "total_removals": len(removals_out),
            "restored_removals": restored_removals,
            "trade_count": trade_count,
        },
        "loans": loans_out,
        "removals": removals_out,
    }


def _csv_val(value: Any) -> Any:
    return "" if value is None else value


def _csv_bool(value: Any, lang: str) -> str:
    return i18n.t("reports.csv.yes" if value else "reports.csv.no", lang)


def _csv_item_type(value: str, lang: str) -> str:
    if value == "set":
        return i18n.t("reports.csv.item_set", lang)
    if value == "part":
        return i18n.t("reports.csv.item_part", lang)
    return value


def report_to_csv(
    report_type: str, data: dict[str, Any], lang: str = "en"
) -> bytes:
    """Serialize a report payload to UTF-8 BOM semicolon-delimited CSV with formula sanitization."""
    rtype = str(report_type or "").strip().lower()
    if rtype == "purchases":
        headers = [
            i18n.t("reports.csv.type", lang),
            i18n.t("reports.csv.id", lang),
            i18n.t("reports.csv.code", lang),
            i18n.t("reports.csv.name", lang),
            i18n.t("reports.csv.brand", lang),
            i18n.t("reports.csv.quantity", lang),
            i18n.t("reports.csv.purchase_date", lang),
            i18n.t("reports.csv.seller", lang),
            i18n.t("reports.csv.source_type", lang),
            i18n.t("reports.csv.has_invoice", lang),
            i18n.t("reports.csv.price", lang),
            i18n.t("reports.csv.currency", lang),
            i18n.t("reports.csv.purchase_rate", lang),
            i18n.t("reports.csv.purchase_rate_base", lang),
            i18n.t("reports.csv.recorded_base_total", lang),
            i18n.t("reports.csv.current_base_total", lang),
        ]
        rows = [
            [
                _csv_item_type(r["item_type"], lang),
                r["id"],
                r["code"],
                r["name"],
                i18n.translate_value(r["brand"], lang),
                r["quantity"],
                r["purchase_date"],
                r["seller"],
                i18n.translate_value(r["source_type"], lang),
                _csv_bool(r["has_invoice"], lang),
                _csv_val(r["price"]),
                r["currency"],
                _csv_val(r["purchase_rate"]),
                r["purchase_rate_base"],
                _csv_val(r["recorded_base_total"]),
                _csv_val(r["current_base_total"]),
            ]
            for r in data.get("rows", [])
        ]
        return _csv_response(headers, rows)

    if rtype == "valuation":
        headers = [
            i18n.t("reports.csv.set_no", lang),
            i18n.t("reports.csv.name", lang),
            i18n.t("reports.csv.brand", lang),
            i18n.t("reports.csv.piece_count", lang),
            i18n.t("reports.csv.eol_status", lang),
            i18n.t("reports.csv.purchase_price", lang),
            i18n.t("reports.csv.currency", lang),
            i18n.t("reports.csv.purchase_base", lang),
            i18n.t("reports.csv.current_value", lang),
            i18n.t("reports.csv.current_value_base", lang),
            i18n.t("reports.csv.profit_loss_base", lang),
            i18n.t("reports.csv.profit_loss_pct", lang),
            i18n.t("reports.csv.cost_per_piece_base", lang),
        ]
        rows = [
            [
                r["set_code"],
                r["set_name"],
                i18n.translate_value(r["brand"], lang),
                _csv_val(r["part_count"]),
                r["eol_status"],
                _csv_val(r["purchase_price"]),
                r["currency"],
                _csv_val(r["purchase_base"]),
                _csv_val(r["current_value"]),
                _csv_val(r["current_value_base"]),
                _csv_val(r["profit_loss_base"]),
                _csv_val(r["profit_loss_pct"]),
                _csv_val(r["cost_per_piece_base"]),
            ]
            for r in data.get("rows", [])
        ]
        return _csv_response(headers, rows)

    if rtype == "inventory":
        headers = [
            i18n.t("reports.csv.section", lang),
            i18n.t("reports.csv.code", lang),
            i18n.t("reports.csv.name", lang),
            i18n.t("reports.csv.brand", lang),
            i18n.t("reports.csv.part_lots", lang),
            i18n.t("reports.csv.part_qty", lang),
            i18n.t("reports.csv.set_count", lang),
            i18n.t("reports.csv.open_missing", lang),
        ]
        loc_sec = i18n.t("reports.csv.section_location", lang)
        brand_sec = i18n.t("reports.csv.section_brand", lang)
        miss_sec = i18n.t("reports.csv.section_missing_set", lang)
        unassigned_lbl = i18n.t("reports.csv.unassigned", lang)
        rows = []
        for entry in data.get("by_location", []):
            is_unassigned = entry["location_id"] is None
            rows.append(
                [
                    loc_sec,
                    "" if is_unassigned else entry["location_code"],
                    unassigned_lbl if is_unassigned else entry["location_name"],
                    "",
                    entry["part_lots"],
                    entry["part_qty"],
                    entry["set_count"],
                    "",
                ]
            )
        for entry in data.get("by_brand", []):
            rows.append(
                [
                    brand_sec,
                    "",
                    "",
                    i18n.translate_value(entry["brand"], lang),
                    entry["part_lots"],
                    entry["part_qty"],
                    entry["set_count"],
                    entry["open_missing"],
                ]
            )
        for entry in data.get("missing_sets", []):
            rows.append(
                [
                    miss_sec,
                    entry["set_code"],
                    entry["set_name"],
                    i18n.translate_value(entry["brand"], lang),
                    "",
                    "",
                    "",
                    entry["open_missing_count"],
                ]
            )
        return _csv_response(headers, rows)

    if rtype == "loans":
        headers = [
            i18n.t("reports.csv.section", lang),
            i18n.t("reports.csv.id", lang),
            i18n.t("reports.csv.type", lang),
            i18n.t("reports.csv.item_id", lang),
            i18n.t("reports.csv.name", lang),
            i18n.t("reports.csv.brand", lang),
            i18n.t("reports.csv.quantity", lang),
            i18n.t("reports.csv.date", lang),
            i18n.t("reports.csv.due_date", lang),
            i18n.t("reports.csv.return_date", lang),
            i18n.t("reports.csv.person", lang),
            i18n.t("reports.csv.status_or_reason", lang),
            i18n.t("reports.csv.is_overdue", lang),
            i18n.t("reports.csv.is_trade", lang),
            i18n.t("reports.csv.notes", lang),
        ]
        loan_sec = i18n.t("reports.csv.section_loan", lang)
        rem_sec = i18n.t("reports.csv.section_removal", lang)
        rows = []
        for entry in data.get("loans", []):
            rows.append(
                [
                    loan_sec,
                    entry["id"],
                    _csv_item_type(entry["item_type"], lang),
                    entry["item_id"],
                    entry["item_name"],
                    i18n.translate_value(entry["brand"], lang),
                    entry["quantity"],
                    entry["loan_date"],
                    entry["due_date"],
                    entry["return_date"],
                    entry["borrower"],
                    i18n.translate_value(entry["status"], lang),
                    _csv_bool(entry["is_overdue"], lang),
                    _csv_bool(False, lang),
                    entry["notes"],
                ]
            )
        for entry in data.get("removals", []):
            rows.append(
                [
                    rem_sec,
                    entry["id"],
                    _csv_item_type(entry["item_type"], lang),
                    entry["item_id"],
                    entry["item_name"],
                    i18n.translate_value(entry["brand"], lang),
                    entry["quantity"],
                    entry["date"],
                    "",
                    "",
                    entry["person"],
                    i18n.translate_value(entry["reason"], lang),
                    _csv_bool(False, lang),
                    _csv_bool(entry["is_trade"], lang),
                    entry["notes"],
                ]
            )
        return _csv_response(headers, rows)

    raise ValueError(f"Unsupported report type: {report_type}")
