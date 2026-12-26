"""Inventory routes: /api/health, /api/summary, /api/portfolio, /api/locations*, /api/parts*, /api/sets*, /api/missing*."""

from __future__ import annotations

import datetime
import sqlite3
import threading
import urllib.parse
from http import HTTPStatus
from typing import Any

import db
import i18n
import integrations
from backend.http_utils import RouteResult, _clean_float, _clean_int, json_result
from backend.repos.inventory import parse_current_value, validate_eol_status
from backend.routes.auth_warehouses import require_ctx_access


def _parse_location_id(path: str, lang: str) -> int:
    raw = path[len("/api/locations/") :].strip("/")
    if not raw or not raw.isdigit():
        raise LookupError(i18n.t("errors.location_not_found", lang))
    return int(raw)


def _validate_manual_url(raw: Any, lang: str) -> str:
    cleaned = str(raw or "").strip()[:500]
    if not cleaned:
        return ""
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError as exc:
        raise ValueError(i18n.t("errors.invalid_manual_url", lang)) from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(i18n.t("errors.invalid_manual_url", lang))
    return cleaned


def _resolve_color_family_for_create(body: dict[str, Any], color: str, lang: str) -> str:
    raw_fam = (body.get("color_family") or "").strip()
    if raw_fam:
        norm = db.normalize_color_family(raw_fam)
        if not norm:
            raise ValueError(i18n.t("errors.invalidColorFamily", lang))
        return norm
    return db.infer_color_family(color) if color else ""


def _resolve_color_family_for_update(
    body: dict[str, Any], existing_fam: str, color: str, lang: str
) -> str:
    if "color_family" in body:
        raw_fam = (body.get("color_family") or "").strip()
        if raw_fam:
            norm = db.normalize_color_family(raw_fam)
            if not norm:
                raise ValueError(i18n.t("errors.invalidColorFamily", lang))
            return norm
        return db.infer_color_family(color) if color else ""
    return existing_fam or (db.infer_color_family(color) if color else "")


def _get_warehouse_base_currency(conn: sqlite3.Connection, wid: int) -> str:
    row = conn.execute(
        "SELECT value FROM warehouse_settings WHERE warehouse_id = ? AND key = 'base_currency'",
        (int(wid),),
    ).fetchone()
    raw = str(row["value"] if row else db.DEFAULT_SETTINGS.get("base_currency", "USD")).strip().upper()
    return raw if raw in db.VALID_ISO_CURRENCIES else "USD"


def _resolve_price_fields_for_create(
    conn: sqlite3.Connection,
    body: dict[str, Any],
    can_view_prices: bool,
    wid: int,
    lang: str,
) -> tuple[float | None, str, str, float | None, str]:
    if not can_view_prices:
        return None, "USD", "", None, ""
    receipt_photo_id = (body.get("receipt_photo_id") or "").strip()
    if receipt_photo_id and not db.photo_exists(conn, receipt_photo_id, warehouse_id=wid):
        raise ValueError(i18n.t("errors.receipt_photo_not_found", lang))
    purchase_price = _clean_float(body.get("purchase_price"), None, lang=lang)
    if purchase_price is not None and purchase_price < 0:
        raise ValueError(i18n.t("errors.purchase_price_non_negative", lang))
    currency = (body.get("currency") or "USD").strip() or "USD"
    purchase_exchange_rate = db.parse_purchase_rate(body.get("purchase_exchange_rate"), lang=lang)
    purchase_rate_base = db.parse_purchase_rate_base(body.get("purchase_rate_base"), lang=lang)
    if purchase_exchange_rate is not None:
        if not purchase_rate_base:
            purchase_rate_base = _get_warehouse_base_currency(conn, wid)
    else:
        purchase_rate_base = ""
    return purchase_price, currency, receipt_photo_id, purchase_exchange_rate, purchase_rate_base


def _resolve_price_fields_for_update(
    conn: sqlite3.Connection,
    body: dict[str, Any],
    existing: sqlite3.Row,
    can_view_prices: bool,
    wid: int,
    lang: str,
) -> tuple[float | None, str, str, str, float | None, str]:
    old_receipt_id = (existing["receipt_photo_id"] or "").strip()
    if not can_view_prices:
        return (
            existing["purchase_price"],
            existing["currency"],
            old_receipt_id,
            old_receipt_id,
            existing["purchase_exchange_rate"],
            (existing["purchase_rate_base"] or "").strip(),
        )
    if "receipt_photo_id" in body:
        receipt_photo_id = (body.get("receipt_photo_id") or "").strip()
        if receipt_photo_id and not db.photo_exists(conn, receipt_photo_id, warehouse_id=wid):
            raise ValueError(i18n.t("errors.receipt_photo_not_found", lang))
    else:
        receipt_photo_id = old_receipt_id
    purchase_price = (
        _clean_float(body.get("purchase_price"), None, lang=lang)
        if "purchase_price" in body
        else existing["purchase_price"]
    )
    if purchase_price is not None and purchase_price < 0:
        raise ValueError(i18n.t("errors.purchase_price_non_negative", lang))
    currency = (body.get("currency", existing["currency"]) or "USD").strip() or "USD"
    if "purchase_exchange_rate" in body:
        purchase_exchange_rate = db.parse_purchase_rate(body.get("purchase_exchange_rate"), lang=lang)
    else:
        purchase_exchange_rate = existing["purchase_exchange_rate"]
    if purchase_exchange_rate is None:
        purchase_rate_base = ""
    elif "purchase_rate_base" in body:
        purchase_rate_base = db.parse_purchase_rate_base(
            body.get("purchase_rate_base"), lang=lang
        ) or _get_warehouse_base_currency(conn, wid)
    else:
        purchase_rate_base = (
            existing["purchase_rate_base"] or ""
        ).strip().upper() or _get_warehouse_base_currency(conn, wid)
    return (
        purchase_price,
        currency,
        receipt_photo_id,
        old_receipt_id,
        purchase_exchange_rate,
        purchase_rate_base,
    )


def handle(
    method: str,
    path: str,
    parsed: urllib.parse.ParseResult,
    body: dict[str, Any],
    conn: sqlite3.Connection,
    lang: str,
    ctx: db.RequestContext | None = None,
) -> RouteResult | None:
    resolved_ctx = ctx if ctx is not None else db.resolve_request_context(conn)
    wid = resolved_ctx.warehouse_id
    can_view_prices = bool(resolved_ctx.permissions.get("view_prices_invoices", False))

    if method == "GET":
        if path == "/api/health":
            return json_result(HTTPStatus.OK, {"status": "ok"})
        if path == "/api/summary":
            require_ctx_access(resolved_ctx, lang)
            summary = db.get_summary(conn, warehouse_id=wid)
            if not can_view_prices:
                db.mask_prices_in_summary(summary)
            return json_result(HTTPStatus.OK, summary)
        if path == "/api/portfolio":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "view_prices_invoices", lang=lang)
            qs = urllib.parse.parse_qs(parsed.query)
            force_refresh = str(qs.get("refresh", [""])[0]).strip().lower() in (
                "1",
                "true",
                "yes",
            )
            portfolio = db.get_portfolio_summary(
                conn,
                warehouse_id=wid,
                force_refresh_rates=force_refresh,
            )
            return json_result(HTTPStatus.OK, portfolio)
        if path == "/api/parts":
            require_ctx_access(resolved_ctx, lang)
            items = db.list_parts(conn, lang=lang, warehouse_id=wid)
            if not can_view_prices:
                items = [db.mask_prices_in_item(p) for p in items]
            return json_result(HTTPStatus.OK, {"items": items})
        if path.startswith("/api/parts/"):
            require_ctx_access(resolved_ctx, lang)
            part_id = path[len("/api/parts/") :].strip("/")
            detail = db.get_part_detail(conn, part_id, lang=lang, warehouse_id=wid)
            if not detail:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.part_not_found", lang)})
            if not can_view_prices:
                db.mask_prices_in_item(detail["part"])
                for rem in detail.get("removals", []):
                    db.mask_prices_in_removal(rem)
            return json_result(HTTPStatus.OK, detail)
        if path == "/api/sets":
            require_ctx_access(resolved_ctx, lang)
            items = db.list_sets(conn, lang=lang, warehouse_id=wid)
            if not can_view_prices:
                items = [db.mask_prices_in_item(s) for s in items]
            return json_result(HTTPStatus.OK, {"items": items})
        if path.startswith("/api/sets/"):
            require_ctx_access(resolved_ctx, lang)
            set_code = path[len("/api/sets/") :].strip("/")
            detail = db.get_set_detail(conn, set_code, lang=lang, warehouse_id=wid)
            if not detail:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.set_not_found", lang)})
            if not can_view_prices:
                db.mask_prices_in_item(detail["set"])
                for part_item in detail.get("parts", []):
                    db.mask_prices_in_item(part_item)
                for rem in detail.get("removals", []):
                    db.mask_prices_in_removal(rem)
            return json_result(HTTPStatus.OK, detail)
        if path == "/api/locations":
            require_ctx_access(resolved_ctx, lang)
            return json_result(
                HTTPStatus.OK, {"items": db.list_storage_locations(conn, warehouse_id=wid)}
            )
        if path == "/api/missing":
            require_ctx_access(resolved_ctx, lang)
            return json_result(
                HTTPStatus.OK, {"items": db.list_missing_parts(conn, lang=lang, warehouse_id=wid)}
            )
        return None

    if method == "POST":
        if path == "/api/locations":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_lookups", lang=lang)
            try:
                created_loc = db.create_storage_location(
                    conn,
                    wid,
                    code=body.get("code", ""),
                    name=body.get("name", ""),
                    notes=body.get("notes", ""),
                    lang=lang,
                )
            except sqlite3.IntegrityError:
                return json_result(
                    HTTPStatus.CONFLICT,
                    {"error": i18n.t("errors.location_duplicate", lang)},
                )
            return json_result(HTTPStatus.CREATED, created_loc)

        if path == "/api/parts":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            conn.execute("BEGIN IMMEDIATE")
            part_id = (body.get("part_id") or "").strip() or db.next_prefixed_id(
                conn, "parts", "part_id", "P-", lang=lang, warehouse_id=wid
            )
            part_name = (body.get("part_name") or "").strip()
            if not part_name:
                raise ValueError(i18n.t("errors.part_name_required", lang))
            set_connection = (
                i18n.canonicalize_value((body.get("set_connection") or "").strip())
                or db.FREE_SET_CONNECTION
            )
            linked_set_code = (body.get("linked_set_code") or "-").strip()
            if set_connection != "Belongs to Set":
                linked_set_code = "-"
            quantity = _clean_int(body.get("quantity"), 0, lang=lang)
            if quantity is None or quantity < 0:
                raise ValueError(i18n.t("errors.current_qty_non_negative", lang))
            target_quantity = _clean_int(body.get("target_quantity"), None, lang=lang)
            if target_quantity is not None and target_quantity < 0:
                raise ValueError(i18n.t("errors.target_qty_non_negative", lang))
            photo_id = (body.get("photo_id") or "").strip()
            if photo_id and not db.photo_exists(conn, photo_id, warehouse_id=wid):
                raise ValueError(i18n.t("errors.referenced_photo_not_found", lang))
            (
                purchase_price,
                currency,
                receipt_photo_id,
                purchase_exchange_rate,
                purchase_rate_base,
            ) = _resolve_price_fields_for_create(
                conn, body, can_view_prices, wid, lang
            )
            color = (body.get("color") or "").strip()
            color_family = _resolve_color_family_for_create(body, color, lang)
            raw_storage_location = (body.get("storage_location") or "").strip()
            location_id, storage_location = db.resolve_location_fields(
                conn, wid, body.get("location_id"), fallback_text=raw_storage_location, lang=lang
            )
            trade_given_description = (body.get("trade_given_description") or "").strip()
            trade_removal_id = _clean_int(body.get("trade_removal_id"), None, lang=lang)
            brand = i18n.canonicalize_value((body.get("brand") or "LEGO").strip()) or "LEGO"
            compatibility_system = (
                i18n.canonicalize_value((body.get("compatibility_system") or "").strip())
                or db.DEFAULT_COMPATIBILITY_SYSTEM
            )
            category = i18n.canonicalize_value((body.get("category") or "Brick").strip()) or "Brick"
            condition = i18n.canonicalize_value((body.get("condition") or "Good").strip()) or "Good"
            source_type = i18n.canonicalize_value((body.get("source_type") or "").strip())
            conn.execute(
                """
                INSERT INTO parts (
                    warehouse_id, part_id, brand, compatibility_system, part_code, barcode, part_name, color, color_family, category,
                    set_connection, linked_set_code, quantity, target_quantity,
                    storage_location, location_id, condition, notes, photo_id,
                    source_type, source_date, source_person_place,
                    purchase_price, currency, purchase_exchange_rate, purchase_rate_base,
                    receipt_photo_id, source_note,
                    trade_given_description, trade_removal_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    part_id,
                    brand,
                    compatibility_system,
                    (body.get("part_code") or "").strip(),
                    (body.get("barcode") or "").strip(),
                    part_name,
                    color,
                    color_family,
                    category,
                    set_connection,
                    linked_set_code,
                    quantity,
                    target_quantity,
                    storage_location,
                    location_id,
                    condition,
                    (body.get("notes") or "").strip(),
                    photo_id,
                    source_type,
                    (body.get("source_date") or "").strip(),
                    (body.get("source_person_place") or "").strip(),
                    purchase_price,
                    currency,
                    purchase_exchange_rate,
                    purchase_rate_base,
                    receipt_photo_id,
                    (body.get("source_note") or "").strip(),
                    trade_given_description,
                    trade_removal_id,
                ),
            )
            if trade_removal_id is not None:
                conn.execute(
                    "UPDATE inventory_removals SET linked_item_type = 'part', linked_item_id = ? WHERE warehouse_id = ? AND id = ?",
                    (part_id, wid, trade_removal_id),
                )
            created_part = db.get_part(conn, part_id, lang=lang, warehouse_id=wid)
            if not can_view_prices and created_part:
                db.mask_prices_in_item(created_part)
            return json_result(HTTPStatus.CREATED, created_part)

        if path == "/api/sets":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            set_code = (body.get("set_code") or "").strip()
            set_name = (body.get("set_name") or "").strip()
            if not set_code:
                raise ValueError(i18n.t("errors.set_code_required", lang))
            if not set_name:
                raise ValueError(i18n.t("errors.set_name_required", lang))
            year = _clean_int(body.get("year"), None, lang=lang)
            if year is not None and not (1900 <= year <= 2100):
                raise ValueError(i18n.t("errors.year_range", lang))
            catalog_part_count = _clean_int(body.get("catalog_part_count"), None, lang=lang)
            if catalog_part_count is not None and catalog_part_count < 0:
                raise ValueError(i18n.t("errors.catalog_parts_non_negative", lang))
            photo_id = (body.get("photo_id") or "").strip()
            if photo_id and not db.photo_exists(conn, photo_id, warehouse_id=wid):
                raise ValueError(i18n.t("errors.referenced_photo_not_found", lang))
            (
                purchase_price,
                currency,
                receipt_photo_id,
                purchase_exchange_rate,
                purchase_rate_base,
            ) = _resolve_price_fields_for_create(
                conn, body, can_view_prices, wid, lang
            )
            eol_status = validate_eol_status(body.get("eol_status"), lang=lang)
            current_value = (
                parse_current_value(body.get("current_value"), lang=lang)
                if can_view_prices
                else None
            )
            manual_pdf_id = (body.get("manual_pdf_id") or "").strip()
            if manual_pdf_id and not db.manual_exists(conn, manual_pdf_id, warehouse_id=wid):
                raise ValueError(i18n.t("errors.referenced_manual_not_found", lang))
            manual_url = _validate_manual_url(body.get("manual_url"), lang)
            raw_storage_location = (body.get("storage_location") or "").strip()
            location_id, storage_location = db.resolve_location_fields(
                conn, wid, body.get("location_id"), fallback_text=raw_storage_location, lang=lang
            )
            trade_given_description = (body.get("trade_given_description") or "").strip()
            trade_removal_id = _clean_int(body.get("trade_removal_id"), None, lang=lang)
            brand = i18n.canonicalize_value((body.get("brand") or "LEGO").strip()) or "LEGO"
            compatibility_system = (
                i18n.canonicalize_value((body.get("compatibility_system") or "").strip())
                or db.DEFAULT_COMPATIBILITY_SYSTEM
            )
            completeness_status = (
                i18n.canonicalize_value((body.get("completeness_status") or "Missing Parts").strip())
                or "Missing Parts"
            )
            box_manual = (
                i18n.canonicalize_value((body.get("box_manual") or "None").strip()) or "None"
            )
            source_type = i18n.canonicalize_value((body.get("source_type") or "").strip())
            conn.execute(
                """
                INSERT INTO sets (
                    warehouse_id, set_code, brand, compatibility_system, barcode, set_name, theme_series, year,
                    catalog_part_count, completeness_status, box_manual,
                    storage_location, location_id, notes, photo_id,
                    manual_pdf_id, manual_url,
                    source_type, source_date, source_person_place,
                    purchase_price, currency, purchase_exchange_rate, purchase_rate_base,
                    receipt_photo_id, source_note,
                    current_value, eol_status,
                    trade_given_description, trade_removal_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    set_code,
                    brand,
                    compatibility_system,
                    (body.get("barcode") or "").strip(),
                    set_name,
                    (body.get("theme_series") or "").strip(),
                    year,
                    catalog_part_count,
                    completeness_status,
                    box_manual,
                    storage_location,
                    location_id,
                    (body.get("notes") or "").strip(),
                    photo_id,
                    manual_pdf_id,
                    manual_url,
                    source_type,
                    (body.get("source_date") or "").strip(),
                    (body.get("source_person_place") or "").strip(),
                    purchase_price,
                    currency,
                    purchase_exchange_rate,
                    purchase_rate_base,
                    receipt_photo_id,
                    (body.get("source_note") or "").strip(),
                    current_value,
                    eol_status,
                    trade_given_description,
                    trade_removal_id,
                ),
            )
            if trade_removal_id is not None:
                conn.execute(
                    "UPDATE inventory_removals SET linked_item_type = 'set', linked_item_id = ? WHERE warehouse_id = ? AND id = ?",
                    (set_code, wid, trade_removal_id),
                )
            created_set = db.get_set(conn, set_code, lang=lang, warehouse_id=wid)
            if not can_view_prices and created_set:
                db.mask_prices_in_item(created_set)
            return json_result(HTTPStatus.CREATED, created_set)

        if path == "/api/missing":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            conn.execute("BEGIN IMMEDIATE")
            missing_id = (body.get("missing_id") or "").strip() or db.next_prefixed_id(
                conn, "missing_parts", "missing_id", "M-", lang=lang, warehouse_id=wid
            )
            part_name = (body.get("part_name") or "").strip()
            if not part_name:
                raise ValueError(i18n.t("errors.part_name_required", lang))
            missing_quantity = _clean_int(body.get("missing_quantity"), 1, lang=lang)
            if missing_quantity is None or missing_quantity < 1:
                raise ValueError(i18n.t("errors.missing_qty_min_one", lang))
            detected_date = (
                (body.get("detected_date") or "").strip() or datetime.date.today().isoformat()
            )
            color = (body.get("color") or "").strip()
            color_family = _resolve_color_family_for_create(body, color, lang)
            related_set_code = (body.get("related_set_code") or "UNKNOWN").strip()
            if (
                db.tr_lower(related_set_code) in db.UNKNOWN_SET_KEYWORDS
                or related_set_code.lower() in db.UNKNOWN_SET_KEYWORDS
            ):
                related_set_code = "UNKNOWN"
            brand = i18n.canonicalize_value((body.get("brand") or "LEGO").strip()) or "LEGO"
            compatibility_system = (
                i18n.canonicalize_value((body.get("compatibility_system") or "").strip())
                or db.DEFAULT_COMPATIBILITY_SYSTEM
            )
            procurement_status = (
                i18n.canonicalize_value((body.get("procurement_status") or "Missing / Searching").strip())
                or "Missing / Searching"
            )
            priority = i18n.canonicalize_value((body.get("priority") or "Medium").strip()) or "Medium"
            conn.execute(
                """
                INSERT INTO missing_parts (
                    warehouse_id, missing_id, related_set_code, brand, compatibility_system, part_code, part_name,
                    color, color_family, missing_quantity, procurement_status, priority, detected_date, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    missing_id,
                    related_set_code,
                    brand,
                    compatibility_system,
                    (body.get("part_code") or "").strip(),
                    part_name,
                    color,
                    color_family,
                    missing_quantity,
                    procurement_status,
                    priority,
                    detected_date,
                    (body.get("notes") or "").strip(),
                ),
            )
            created_missing = db.get_missing_part(conn, missing_id, lang=lang, warehouse_id=wid)
            try:
                raw_settings = db.get_raw_settings(conn, warehouse_id=wid)
                if (
                    raw_settings.get("webhooks_enabled", "false").strip().lower() == "true"
                    and raw_settings.get("webhook_on_missing", "true").strip().lower() == "true"
                ):
                    settings_copy = dict(raw_settings)
                    title_key = "webhooks.missingEventTitle"
                    title = i18n.t(title_key, lang)
                    if title == title_key:
                        title = "New Missing Part"
                    msg = f"{missing_id}: {part_name} (x{missing_quantity})"

                    def _notify_missing() -> None:
                        try:
                            integrations.dispatch_warehouse_notification(
                                settings_copy, title, msg, event_type="missing"
                            )
                        except Exception:
                            pass

                    threading.Thread(target=_notify_missing, daemon=True).start()
            except Exception:
                pass
            return json_result(HTTPStatus.CREATED, created_missing)
        if path == "/api/barcodes/generate":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            scope = (body.get("scope") or "").strip().lower()
            if scope not in ("parts", "sets"):
                raise ValueError(i18n.t("errors.item_type_invalid", lang))
            raw_ids = body.get("ids")
            if not isinstance(raw_ids, list):
                raw_ids = []
            conn.execute("BEGIN IMMEDIATE")
            generated = db.bulk_generate_barcodes(
                conn, scope, [str(x) for x in raw_ids], warehouse_id=wid
            )
            return json_result(
                HTTPStatus.OK,
                {"generated": generated, "count": len(generated)},
            )
        return None

    if method == "PUT":
        if path.startswith("/api/locations/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_lookups", lang=lang)
            loc_id = _parse_location_id(path, lang)
            code_arg = ("" if body["code"] is None else body["code"]) if "code" in body else None
            name_arg = ("" if body["name"] is None else body["name"]) if "name" in body else None
            notes_arg = ("" if body["notes"] is None else body["notes"]) if "notes" in body else None
            try:
                updated_loc = db.update_storage_location(
                    conn,
                    wid,
                    loc_id,
                    code=code_arg,
                    name=name_arg,
                    notes=notes_arg,
                    lang=lang,
                )
            except sqlite3.IntegrityError:
                return json_result(
                    HTTPStatus.CONFLICT,
                    {"error": i18n.t("errors.location_duplicate", lang)},
                )
            return json_result(HTTPStatus.OK, updated_loc)

        if path.startswith("/api/parts/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            part_id = path[len("/api/parts/") :].strip("/")
            existing = conn.execute(
                "SELECT * FROM parts WHERE warehouse_id = ? AND part_id = ?",
                (wid, part_id),
            ).fetchone()
            if not existing:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.part_not_found", lang)})
            part_name = (body.get("part_name", existing["part_name"]) or "").strip()
            if not part_name:
                raise ValueError(i18n.t("errors.part_name_required", lang))
            set_connection = (
                i18n.canonicalize_value((body.get("set_connection") or existing["set_connection"]).strip())
                or existing["set_connection"]
            )
            linked_set_code = (
                body.get("linked_set_code")
                if "linked_set_code" in body
                else existing["linked_set_code"]
            )
            linked_set_code = (linked_set_code or "-").strip()
            if set_connection != "Belongs to Set":
                linked_set_code = "-"
            quantity = (
                _clean_int(body.get("quantity"), existing["quantity"], lang=lang)
                if "quantity" in body
                else existing["quantity"]
            )
            if quantity is None or quantity < 0:
                raise ValueError(i18n.t("errors.current_qty_non_negative", lang))
            active_loan_qty = db.get_active_loan_qty(
                conn, "part", part_id, warehouse_id=wid
            )
            if quantity < active_loan_qty:
                raise ValueError(i18n.t("errors.stock_below_active_loans", lang, min=active_loan_qty))
            target_quantity = (
                _clean_int(body.get("target_quantity"), None, lang=lang)
                if "target_quantity" in body
                else existing["target_quantity"]
            )
            if target_quantity is not None and target_quantity < 0:
                raise ValueError(i18n.t("errors.target_qty_non_negative", lang))
            old_photo_id = (existing["photo_id"] or "").strip()
            if "photo_id" in body:
                photo_id = (body.get("photo_id") or "").strip()
                if photo_id and not db.photo_exists(conn, photo_id, warehouse_id=wid):
                    raise ValueError(i18n.t("errors.referenced_photo_not_found", lang))
            else:
                photo_id = old_photo_id
            (
                purchase_price,
                currency,
                receipt_photo_id,
                old_receipt_id,
                purchase_exchange_rate,
                purchase_rate_base,
            ) = _resolve_price_fields_for_update(
                conn, body, existing, can_view_prices, wid, lang
            )
            color = (body.get("color", existing["color"]) or "").strip()
            color_family = _resolve_color_family_for_update(
                body, (existing["color_family"] or "").strip(), color, lang
            )
            raw_storage_location = (body.get("storage_location", existing["storage_location"]) or "").strip()
            if "location_id" in body:
                location_id, storage_location = db.resolve_location_fields(
                    conn, wid, body.get("location_id"), fallback_text=raw_storage_location, lang=lang
                )
            else:
                location_id = existing["location_id"]
                storage_location = raw_storage_location
            trade_given_description = (
                body.get("trade_given_description", existing["trade_given_description"]) or ""
            ).strip()
            old_trade_id = existing["trade_removal_id"]
            trade_removal_id = (
                _clean_int(body.get("trade_removal_id"), None, lang=lang)
                if "trade_removal_id" in body
                else old_trade_id
            )
            brand = i18n.canonicalize_value((body.get("brand", existing["brand"]) or "").strip())
            compatibility_system = (
                i18n.canonicalize_value(
                    (body.get("compatibility_system", existing["compatibility_system"]) or "").strip()
                )
                or db.DEFAULT_COMPATIBILITY_SYSTEM
            )
            category = i18n.canonicalize_value((body.get("category", existing["category"]) or "").strip())
            condition = i18n.canonicalize_value((body.get("condition", existing["condition"]) or "").strip())
            source_type = i18n.canonicalize_value((body.get("source_type", existing["source_type"]) or "").strip())
            conn.execute(
                """
                UPDATE parts SET
                    brand = ?, compatibility_system = ?, part_code = ?, barcode = ?, part_name = ?, color = ?, color_family = ?,
                    category = ?, set_connection = ?, linked_set_code = ?,
                    quantity = ?, target_quantity = ?, storage_location = ?, location_id = ?,
                    condition = ?, notes = ?, photo_id = ?,
                    source_type = ?, source_date = ?, source_person_place = ?,
                    purchase_price = ?, currency = ?, purchase_exchange_rate = ?, purchase_rate_base = ?,
                    receipt_photo_id = ?,
                    source_note = ?, trade_given_description = ?, trade_removal_id = ?
                WHERE warehouse_id = ? AND part_id = ?
                """,
                (
                    brand,
                    compatibility_system,
                    (body.get("part_code", existing["part_code"]) or "").strip(),
                    (body.get("barcode", existing["barcode"]) or "").strip(),
                    part_name,
                    color,
                    color_family,
                    category,
                    set_connection,
                    linked_set_code,
                    quantity,
                    target_quantity,
                    storage_location,
                    location_id,
                    condition,
                    (body.get("notes", existing["notes"]) or "").strip(),
                    photo_id,
                    source_type,
                    (body.get("source_date", existing["source_date"]) or "").strip(),
                    (body.get("source_person_place", existing["source_person_place"]) or "").strip(),
                    purchase_price,
                    currency,
                    purchase_exchange_rate,
                    purchase_rate_base,
                    receipt_photo_id,
                    (body.get("source_note", existing["source_note"]) or "").strip(),
                    trade_given_description,
                    trade_removal_id,
                    wid,
                    part_id,
                ),
            )
            if old_trade_id is not None and old_trade_id != trade_removal_id:
                conn.execute(
                    "UPDATE inventory_removals SET linked_item_type = '', linked_item_id = '' WHERE warehouse_id = ? AND id = ? AND linked_item_type = 'part' AND linked_item_id = ?",
                    (wid, old_trade_id, part_id),
                )
            if trade_removal_id is not None:
                conn.execute(
                    "UPDATE inventory_removals SET linked_item_type = 'part', linked_item_id = ? WHERE warehouse_id = ? AND id = ?",
                    (part_id, wid, trade_removal_id),
                )
            if old_photo_id and old_photo_id != photo_id:
                db.delete_photo_if_unused(conn, old_photo_id, warehouse_id=wid)
            if old_receipt_id and old_receipt_id != receipt_photo_id:
                db.delete_photo_if_unused(conn, old_receipt_id, warehouse_id=wid)
            updated_part = db.get_part(conn, part_id, lang=lang, warehouse_id=wid)
            if not can_view_prices and updated_part:
                db.mask_prices_in_item(updated_part)
            return json_result(HTTPStatus.OK, updated_part)

        if path.startswith("/api/sets/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            set_code = path[len("/api/sets/") :].strip("/")
            existing = conn.execute(
                "SELECT * FROM sets WHERE warehouse_id = ? AND set_code = ?",
                (wid, set_code),
            ).fetchone()
            if not existing:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.set_not_found", lang)})
            set_name = (body.get("set_name", existing["set_name"]) or "").strip()
            if not set_name:
                raise ValueError(i18n.t("errors.set_name_required", lang))
            year = _clean_int(body["year"], None, lang=lang) if "year" in body else existing["year"]
            if year is not None and not (1900 <= year <= 2100):
                raise ValueError(i18n.t("errors.year_range", lang))
            catalog_part_count = (
                _clean_int(body["catalog_part_count"], None, lang=lang)
                if "catalog_part_count" in body
                else existing["catalog_part_count"]
            )
            if catalog_part_count is not None and catalog_part_count < 0:
                raise ValueError(i18n.t("errors.catalog_parts_non_negative", lang))
            old_photo_id = (existing["photo_id"] or "").strip()
            if "photo_id" in body:
                photo_id = (body.get("photo_id") or "").strip()
                if photo_id and not db.photo_exists(conn, photo_id, warehouse_id=wid):
                    raise ValueError(i18n.t("errors.referenced_photo_not_found", lang))
            else:
                photo_id = old_photo_id
            (
                purchase_price,
                currency,
                receipt_photo_id,
                old_receipt_id,
                purchase_exchange_rate,
                purchase_rate_base,
            ) = _resolve_price_fields_for_update(
                conn, body, existing, can_view_prices, wid, lang
            )
            eol_status = (
                validate_eol_status(body.get("eol_status"), lang=lang)
                if "eol_status" in body
                else (existing["eol_status"] or "")
            )
            if not can_view_prices:
                current_value = existing["current_value"]
            elif "current_value" in body:
                current_value = parse_current_value(body.get("current_value"), lang=lang)
            else:
                current_value = existing["current_value"]
            old_manual_id = (existing["manual_pdf_id"] or "").strip()
            if "manual_pdf_id" in body:
                manual_pdf_id = (body.get("manual_pdf_id") or "").strip()
                if manual_pdf_id and not db.manual_exists(conn, manual_pdf_id, warehouse_id=wid):
                    raise ValueError(i18n.t("errors.referenced_manual_not_found", lang))
            else:
                manual_pdf_id = old_manual_id
            manual_url = (
                _validate_manual_url(body.get("manual_url"), lang)
                if "manual_url" in body
                else (existing["manual_url"] or "").strip()
            )
            raw_storage_location = (body.get("storage_location", existing["storage_location"]) or "").strip()
            if "location_id" in body:
                location_id, storage_location = db.resolve_location_fields(
                    conn, wid, body.get("location_id"), fallback_text=raw_storage_location, lang=lang
                )
            else:
                location_id = existing["location_id"]
                storage_location = raw_storage_location
            trade_given_description = (
                body.get("trade_given_description", existing["trade_given_description"]) or ""
            ).strip()
            old_trade_id = existing["trade_removal_id"]
            trade_removal_id = (
                _clean_int(body.get("trade_removal_id"), None, lang=lang)
                if "trade_removal_id" in body
                else old_trade_id
            )
            brand = i18n.canonicalize_value((body.get("brand", existing["brand"]) or "").strip())
            compatibility_system = (
                i18n.canonicalize_value(
                    (body.get("compatibility_system", existing["compatibility_system"]) or "").strip()
                )
                or db.DEFAULT_COMPATIBILITY_SYSTEM
            )
            completeness_status = i18n.canonicalize_value(
                (body.get("completeness_status", existing["completeness_status"]) or "").strip()
            )
            box_manual = i18n.canonicalize_value(
                (body.get("box_manual", existing["box_manual"]) or "").strip()
            )
            source_type = i18n.canonicalize_value(
                (body.get("source_type", existing["source_type"]) or "").strip()
            )
            conn.execute(
                """
                UPDATE sets SET
                    brand = ?, compatibility_system = ?, barcode = ?, set_name = ?, theme_series = ?, year = ?,
                    catalog_part_count = ?, completeness_status = ?, box_manual = ?,
                    storage_location = ?, location_id = ?, notes = ?, photo_id = ?,
                    manual_pdf_id = ?, manual_url = ?,
                    source_type = ?, source_date = ?, source_person_place = ?,
                    purchase_price = ?, currency = ?, purchase_exchange_rate = ?, purchase_rate_base = ?,
                    receipt_photo_id = ?,
                    source_note = ?, current_value = ?, eol_status = ?,
                    trade_given_description = ?, trade_removal_id = ?
                WHERE warehouse_id = ? AND set_code = ?
                """,
                (
                    brand,
                    compatibility_system,
                    (body.get("barcode", existing["barcode"]) or "").strip(),
                    set_name,
                    (body.get("theme_series", existing["theme_series"]) or "").strip(),
                    year,
                    catalog_part_count,
                    completeness_status,
                    box_manual,
                    storage_location,
                    location_id,
                    (body.get("notes", existing["notes"]) or "").strip(),
                    photo_id,
                    manual_pdf_id,
                    manual_url,
                    source_type,
                    (body.get("source_date", existing["source_date"]) or "").strip(),
                    (body.get("source_person_place", existing["source_person_place"]) or "").strip(),
                    purchase_price,
                    currency,
                    purchase_exchange_rate,
                    purchase_rate_base,
                    receipt_photo_id,
                    (body.get("source_note", existing["source_note"]) or "").strip(),
                    current_value,
                    eol_status,
                    trade_given_description,
                    trade_removal_id,
                    wid,
                    set_code,
                ),
            )
            if old_trade_id is not None and old_trade_id != trade_removal_id:
                conn.execute(
                    "UPDATE inventory_removals SET linked_item_type = '', linked_item_id = '' WHERE warehouse_id = ? AND id = ? AND linked_item_type = 'set' AND linked_item_id = ?",
                    (wid, old_trade_id, set_code),
                )
            if trade_removal_id is not None:
                conn.execute(
                    "UPDATE inventory_removals SET linked_item_type = 'set', linked_item_id = ? WHERE warehouse_id = ? AND id = ?",
                    (set_code, wid, trade_removal_id),
                )
            if old_photo_id and old_photo_id != photo_id:
                db.delete_photo_if_unused(conn, old_photo_id, warehouse_id=wid)
            if old_receipt_id and old_receipt_id != receipt_photo_id:
                db.delete_photo_if_unused(conn, old_receipt_id, warehouse_id=wid)
            if old_manual_id and old_manual_id != manual_pdf_id:
                db.delete_manual_if_unused(conn, old_manual_id, warehouse_id=wid)
            updated_set = db.get_set(conn, set_code, lang=lang, warehouse_id=wid)
            if not can_view_prices and updated_set:
                db.mask_prices_in_item(updated_set)
            return json_result(HTTPStatus.OK, updated_set)

        if path.startswith("/api/missing/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            missing_id = path[len("/api/missing/") :].strip("/")
            existing = conn.execute(
                "SELECT * FROM missing_parts WHERE warehouse_id = ? AND missing_id = ?",
                (wid, missing_id),
            ).fetchone()
            if not existing:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.missing_not_found", lang)}
                )
            part_name = (body.get("part_name", existing["part_name"]) or "").strip()
            if not part_name:
                raise ValueError(i18n.t("errors.part_name_required", lang))
            missing_quantity = (
                _clean_int(body.get("missing_quantity"), existing["missing_quantity"], lang=lang)
                if "missing_quantity" in body
                else existing["missing_quantity"]
            )
            if missing_quantity is None or missing_quantity < 1:
                raise ValueError(i18n.t("errors.missing_qty_min_one", lang))
            color = (body.get("color", existing["color"]) or "").strip()
            color_family = _resolve_color_family_for_update(
                body, (existing["color_family"] or "").strip(), color, lang
            )
            related_set_code = (body.get("related_set_code", existing["related_set_code"]) or "UNKNOWN").strip()
            if (
                db.tr_lower(related_set_code) in db.UNKNOWN_SET_KEYWORDS
                or related_set_code.lower() in db.UNKNOWN_SET_KEYWORDS
            ):
                related_set_code = "UNKNOWN"
            brand = i18n.canonicalize_value((body.get("brand", existing["brand"]) or "").strip())
            compatibility_system = (
                i18n.canonicalize_value(
                    (body.get("compatibility_system", existing["compatibility_system"]) or "").strip()
                )
                or db.DEFAULT_COMPATIBILITY_SYSTEM
            )
            procurement_status = i18n.canonicalize_value(
                (body.get("procurement_status", existing["procurement_status"]) or "").strip()
            )
            priority = i18n.canonicalize_value(
                (body.get("priority", existing["priority"]) or "").strip()
            )
            conn.execute(
                """
                UPDATE missing_parts SET
                    related_set_code = ?, brand = ?, compatibility_system = ?, part_code = ?, part_name = ?,
                    color = ?, color_family = ?, missing_quantity = ?, procurement_status = ?, priority = ?,
                    detected_date = ?, notes = ?
                WHERE warehouse_id = ? AND missing_id = ?
                """,
                (
                    related_set_code,
                    brand,
                    compatibility_system,
                    (body.get("part_code", existing["part_code"]) or "").strip(),
                    part_name,
                    color,
                    color_family,
                    missing_quantity,
                    procurement_status,
                    priority,
                    (body.get("detected_date", existing["detected_date"]) or "").strip(),
                    (body.get("notes", existing["notes"]) or "").strip(),
                    wid,
                    missing_id,
                ),
            )
            return json_result(
                HTTPStatus.OK, db.get_missing_part(conn, missing_id, lang=lang, warehouse_id=wid)
            )
        return None

    if method == "DELETE":
        if path.startswith("/api/locations/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_lookups", lang=lang)
            loc_id = _parse_location_id(path, lang)
            db.delete_storage_location(conn, wid, loc_id, lang=lang)
            return json_result(HTTPStatus.OK, {"deleted": True})

        if path.startswith("/api/parts/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            part_id = path[len("/api/parts/") :].strip("/")
            existing = conn.execute(
                "SELECT photo_id, receipt_photo_id FROM parts WHERE warehouse_id = ? AND part_id = ?",
                (wid, part_id),
            ).fetchone()
            if not existing:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.part_not_found", lang)})
            if db.get_active_loan_qty(conn, "part", part_id, warehouse_id=wid) > 0:
                raise ValueError(i18n.t("errors.return_active_loan_first", lang))
            old_photo_id = (existing["photo_id"] or "").strip()
            old_receipt_id = (existing["receipt_photo_id"] or "").strip()
            conn.execute(
                "DELETE FROM parts WHERE warehouse_id = ? AND part_id = ?",
                (wid, part_id),
            )
            conn.execute(
                "UPDATE inventory_removals SET linked_item_type = '', linked_item_id = '' WHERE warehouse_id = ? AND linked_item_type = 'part' AND linked_item_id = ?",
                (wid, part_id),
            )
            if old_photo_id:
                db.delete_photo_if_unused(conn, old_photo_id, warehouse_id=wid)
            if old_receipt_id:
                db.delete_photo_if_unused(conn, old_receipt_id, warehouse_id=wid)
            return json_result(HTTPStatus.OK, {"deleted": part_id})

        if path.startswith("/api/sets/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            set_code = path[len("/api/sets/") :].strip("/")
            existing = conn.execute(
                "SELECT photo_id, receipt_photo_id, manual_pdf_id FROM sets WHERE warehouse_id = ? AND set_code = ?",
                (wid, set_code),
            ).fetchone()
            if not existing:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.set_not_found", lang)})
            if db.get_active_loan_qty(conn, "set", set_code, warehouse_id=wid) > 0:
                raise ValueError(i18n.t("errors.return_active_loan_first", lang))
            old_photo_id = (existing["photo_id"] or "").strip()
            old_receipt_id = (existing["receipt_photo_id"] or "").strip()
            old_manual_id = (existing["manual_pdf_id"] or "").strip()
            conn.execute(
                "DELETE FROM sets WHERE warehouse_id = ? AND set_code = ?",
                (wid, set_code),
            )
            conn.execute(
                "UPDATE inventory_removals SET linked_item_type = '', linked_item_id = '' WHERE warehouse_id = ? AND linked_item_type = 'set' AND linked_item_id = ?",
                (wid, set_code),
            )
            if old_photo_id:
                db.delete_photo_if_unused(conn, old_photo_id, warehouse_id=wid)
            if old_receipt_id:
                db.delete_photo_if_unused(conn, old_receipt_id, warehouse_id=wid)
            if old_manual_id:
                db.delete_manual_if_unused(conn, old_manual_id, warehouse_id=wid)
            return json_result(HTTPStatus.OK, {"deleted": set_code})

        if path.startswith("/api/missing/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            missing_id = path[len("/api/missing/") :].strip("/")
            cur = conn.execute(
                "DELETE FROM missing_parts WHERE warehouse_id = ? AND missing_id = ?",
                (wid, missing_id),
            )
            if cur.rowcount == 0:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.missing_not_found", lang)}
                )
            return json_result(HTTPStatus.OK, {"deleted": missing_id})
        return None

    return None
