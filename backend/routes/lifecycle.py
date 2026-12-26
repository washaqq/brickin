"""Lifecycle routes: removals, restores, bidirectional trades, and loans."""

from __future__ import annotations

import datetime
import sqlite3
import urllib.parse
from http import HTTPStatus
from typing import Any

import db
import i18n
from backend.http_utils import RouteResult, _clean_float, _clean_int, json_result
from backend.routes.auth_warehouses import require_ctx_access


def _create_trade_incoming_item(
    conn: sqlite3.Connection,
    incoming: dict[str, Any],
    removal_id: int,
    trade_desc: str,
    person: str,
    date_str: str,
    lang: str,
    warehouse_id: int = db.DEFAULT_WAREHOUSE_ID,
    can_view_prices: bool = True,
) -> tuple[str, str, dict[str, Any]]:
    wid = int(warehouse_id)
    g_type = (incoming.get("item_type") or "").strip()
    if g_type not in ("part", "set"):
        raise ValueError(i18n.t("errors.trade_incoming_invalid", lang))
    if can_view_prices:
        purchase_price = _clean_float(incoming.get("purchase_price"), None, lang=lang)
        if purchase_price is not None and purchase_price < 0:
            raise ValueError(i18n.t("errors.purchase_price_non_negative", lang))
    else:
        purchase_price = None
    compatibility_system = (
        i18n.canonicalize_value((incoming.get("compatibility_system") or "").strip())
        or db.DEFAULT_COMPATIBILITY_SYSTEM
    )
    barcode = (incoming.get("barcode") or "").strip()[:64]
    brand = i18n.canonicalize_value((incoming.get("brand") or "LEGO").strip()) or "LEGO"

    if g_type == "part":
        part_name = (incoming.get("part_name") or "").strip()
        if not part_name:
            raise ValueError(i18n.t("errors.part_name_required", lang))
        new_id = (incoming.get("part_id") or "").strip() or db.next_prefixed_id(
            conn, "parts", "part_id", "P-", lang=lang, warehouse_id=wid
        )
        quantity = _clean_int(incoming.get("quantity"), 1, lang=lang)
        if quantity is None or quantity < 1:
            raise ValueError(i18n.t("errors.qty_min_one", lang))
        target_quantity = _clean_int(incoming.get("target_quantity"), None, lang=lang)
        if target_quantity is not None and target_quantity < 0:
            raise ValueError(i18n.t("errors.target_qty_non_negative", lang))
        color = (incoming.get("color") or "").strip()
        raw_fam = (incoming.get("color_family") or "").strip()
        if raw_fam:
            color_family = db.normalize_color_family(raw_fam)
            if not color_family:
                raise ValueError(i18n.t("errors.invalidColorFamily", lang))
        else:
            color_family = db.infer_color_family(color) if color else ""
        set_connection = (
            i18n.canonicalize_value((incoming.get("set_connection") or "").strip())
            or db.FREE_SET_CONNECTION
        )
        linked_set_code = (incoming.get("linked_set_code") or "-").strip()
        if set_connection != "Belongs to Set":
            linked_set_code = "-"
        category = i18n.canonicalize_value((incoming.get("category") or "Brick").strip()) or "Brick"
        condition = i18n.canonicalize_value((incoming.get("condition") or "Good").strip()) or "Good"
        conn.execute(
            """
            INSERT INTO parts (
                warehouse_id, part_id, brand, compatibility_system, part_code, barcode, part_name, color, color_family, category,
                set_connection, linked_set_code, quantity, target_quantity,
                storage_location, condition, notes,
                source_type, source_date, source_person_place,
                purchase_price, trade_given_description, trade_removal_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Trade', ?, ?, ?, ?, ?)
            """,
            (
                wid,
                new_id,
                brand,
                compatibility_system,
                (incoming.get("part_code") or "").strip(),
                barcode,
                part_name,
                color,
                color_family,
                category,
                set_connection,
                linked_set_code,
                quantity,
                target_quantity,
                (incoming.get("storage_location") or "").strip(),
                condition,
                (incoming.get("notes") or "").strip(),
                date_str,
                person,
                purchase_price,
                trade_desc,
                removal_id,
            ),
        )
        created_part = db.get_part(conn, new_id, lang=lang, warehouse_id=wid) or {}
        if not can_view_prices and created_part:
            db.mask_prices_in_item(created_part)
        return "part", new_id, created_part

    set_name = (incoming.get("set_name") or "").strip()
    if not set_name:
        raise ValueError(i18n.t("errors.set_name_required", lang))
    set_code = (incoming.get("set_code") or "").strip()
    if not set_code:
        rows = conn.execute("SELECT set_code FROM sets WHERE warehouse_id = ?", (wid,)).fetchall()
        max_n = 0
        for r in rows:
            v = str(r[0] or "")
            if v.startswith("T-") and v[2:].isdigit():
                max_n = max(max_n, int(v[2:]))
        set_code = f"T-{max_n + 1:03d}"
    year = _clean_int(incoming.get("year"), None, lang=lang)
    if year is not None and not (1900 <= year <= 2100):
        raise ValueError(i18n.t("errors.year_range", lang))
    catalog_part_count = _clean_int(incoming.get("catalog_part_count"), None, lang=lang)
    if catalog_part_count is not None and catalog_part_count < 0:
        raise ValueError(i18n.t("errors.catalog_parts_non_negative", lang))
    completeness_status = (
        i18n.canonicalize_value((incoming.get("completeness_status") or "Missing Parts").strip())
        or "Missing Parts"
    )
    box_manual = i18n.canonicalize_value((incoming.get("box_manual") or "None").strip()) or "None"
    conn.execute(
        """
        INSERT INTO sets (
            warehouse_id, set_code, brand, compatibility_system, barcode, set_name, theme_series, year, catalog_part_count,
            completeness_status, box_manual, storage_location, notes,
            source_type, source_date, source_person_place,
            purchase_price, trade_given_description, trade_removal_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Trade', ?, ?, ?, ?, ?)
        """,
        (
            wid,
            set_code,
            brand,
            compatibility_system,
            barcode,
            set_name,
            (incoming.get("theme_series") or "").strip(),
            year,
            catalog_part_count,
            completeness_status,
            box_manual,
            (incoming.get("storage_location") or "").strip(),
            (incoming.get("notes") or "").strip(),
            date_str,
            person,
            purchase_price,
            trade_desc,
            removal_id,
        ),
    )
    created_set = db.get_set(conn, set_code, lang=lang, warehouse_id=wid) or {}
    if not can_view_prices and created_set:
        db.mask_prices_in_item(created_set)
    return "set", set_code, created_set


def _link_existing_trade_item(
    conn: sqlite3.Connection,
    item_type: str,
    item_id: str,
    removal_id: int,
    trade_desc: str,
    warehouse_id: int = db.DEFAULT_WAREHOUSE_ID,
) -> None:
    wid = int(warehouse_id)
    if item_type == "part" and item_id:
        conn.execute(
            """
            UPDATE parts
            SET trade_removal_id = ?,
                trade_given_description = CASE
                    WHEN COALESCE(trade_given_description, '') = '' THEN ?
                    ELSE trade_given_description
                END
            WHERE warehouse_id = ? AND part_id = ?
            """,
            (removal_id, trade_desc, wid, item_id),
        )
    elif item_type == "set" and item_id:
        conn.execute(
            """
            UPDATE sets
            SET trade_removal_id = ?,
                trade_given_description = CASE
                    WHEN COALESCE(trade_given_description, '') = '' THEN ?
                    ELSE trade_given_description
                END
            WHERE warehouse_id = ? AND set_code = ?
            """,
            (removal_id, trade_desc, wid, item_id),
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
        if path == "/api/removals":
            require_ctx_access(resolved_ctx, lang)
            items = db.list_removals(conn, warehouse_id=wid)
            if not can_view_prices:
                items = [db.mask_prices_in_removal(r) for r in items]
            return json_result(HTTPStatus.OK, {"items": items})
        if path == "/api/loans":
            require_ctx_access(resolved_ctx, lang)
            return json_result(HTTPStatus.OK, {"items": db.list_loans(conn, warehouse_id=wid)})
        return None

    if method == "POST":
        if path.startswith("/api/parts/") and path.endswith("/remove"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            conn.execute("BEGIN IMMEDIATE")
            part_id = path[len("/api/parts/") : -len("/remove")].strip("/")
            existing = conn.execute(
                "SELECT * FROM parts WHERE warehouse_id = ? AND part_id = ?",
                (wid, part_id),
            ).fetchone()
            if not existing:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.part_not_found", lang)})
            permanent_delete = bool(body.get("permanent_delete", False))
            active_loan_qty = db.get_active_loan_qty(conn, "part", part_id, warehouse_id=wid)
            if permanent_delete:
                if active_loan_qty > 0:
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
                return json_result(HTTPStatus.OK, {"deleted": part_id, "permanent_delete": True})

            reason = i18n.canonicalize_value((body.get("reason") or "").strip())
            if not reason:
                raise ValueError(i18n.t("errors.reason_required", lang))
            current_qty = int(existing["quantity"] or 0)
            available = current_qty - active_loan_qty
            if available <= 0:
                raise ValueError(i18n.t("errors.no_available_stock", lang))
            quantity = _clean_int(body.get("quantity"), available, lang=lang)
            if quantity is None or quantity < 1 or quantity > available:
                raise ValueError(i18n.t("errors.remove_qty_range", lang, max=available))
            related_person_place = (body.get("related_person_place") or "").strip()
            removal_date = (body.get("removal_date") or "").strip() or datetime.date.today().isoformat()
            notes = (body.get("notes") or "").strip()
            if can_view_prices:
                sale_price = _clean_float(body.get("sale_price"), None, lang=lang)
                if sale_price is not None and sale_price < 0:
                    raise ValueError(i18n.t("errors.sale_price_non_negative", lang))
                currency = (body.get("currency") or "USD").strip() or "USD"
            else:
                sale_price = None
                currency = "USD"
            trade_received_description = (body.get("trade_received_description") or "").strip()
            linked_item_type = (body.get("linked_item_type") or "").strip()
            linked_item_id = (body.get("linked_item_id") or "").strip()
            incoming_record = body.get("incoming_record")
            add_to_missing = bool(body.get("add_to_missing", False))
            is_full_removal = 1 if quantity == current_qty else 0
            if is_full_removal:
                conn.execute(
                    "UPDATE parts SET quantity = 0, inventory_status = 'Removed' WHERE warehouse_id = ? AND part_id = ?",
                    (wid, part_id),
                )
            else:
                conn.execute(
                    "UPDATE parts SET quantity = ? WHERE warehouse_id = ? AND part_id = ?",
                    (current_qty - quantity, wid, part_id),
                )
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            cur = conn.execute(
                """
                INSERT INTO inventory_removals (
                    warehouse_id, item_type, item_id, item_name, brand, color, quantity,
                    reason, related_person_place, removal_date, notes,
                    is_full_removal, is_restored, sale_price, currency,
                    trade_received_description, linked_item_type, linked_item_id, created_at
                ) VALUES (?, 'part', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    part_id,
                    existing["part_name"],
                    existing["brand"],
                    existing["color"],
                    quantity,
                    reason,
                    related_person_place,
                    removal_date,
                    notes,
                    is_full_removal,
                    sale_price,
                    currency,
                    trade_received_description,
                    linked_item_type,
                    linked_item_id,
                    now_iso,
                ),
            )
            removal_id = int(cur.lastrowid or 0)
            created_trade_item = None
            if reason == "Traded":
                trade_desc = f"{part_id} — {existing['part_name']} ({quantity})"
                if isinstance(incoming_record, dict):
                    g_type, g_id, created_trade_item = _create_trade_incoming_item(
                        conn,
                        incoming_record,
                        removal_id,
                        trade_desc,
                        related_person_place,
                        removal_date,
                        lang,
                        warehouse_id=wid,
                        can_view_prices=can_view_prices,
                    )
                    conn.execute(
                        "UPDATE inventory_removals SET linked_item_type = ?, linked_item_id = ? WHERE warehouse_id = ? AND id = ?",
                        (g_type, g_id, wid, removal_id),
                    )
                elif linked_item_type in ("part", "set") and linked_item_id:
                    _link_existing_trade_item(
                        conn,
                        linked_item_type,
                        linked_item_id,
                        removal_id,
                        trade_desc,
                        warehouse_id=wid,
                    )
            created_missing = None
            if add_to_missing:
                missing_id = db.next_prefixed_id(
                    conn, "missing_parts", "missing_id", "M-", lang=lang, warehouse_id=wid
                )
                linked = (existing["linked_set_code"] or "").strip()
                related_set = (
                    linked
                    if existing["set_connection"] == "Belongs to Set" and linked and linked != "-"
                    else "UNKNOWN"
                )
                compat_sys = (
                    (existing["compatibility_system"] or "").strip()
                    or db.DEFAULT_COMPATIBILITY_SYSTEM
                )
                conn.execute(
                    """
                    INSERT INTO missing_parts (
                        warehouse_id, missing_id, related_set_code, brand, compatibility_system, part_code, part_name,
                        color, color_family, missing_quantity, procurement_status, priority, detected_date, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Missing / Searching', 'Medium', ?, ?)
                    """,
                    (
                        wid,
                        missing_id,
                        related_set,
                        existing["brand"],
                        compat_sys,
                        existing["part_code"],
                        existing["part_name"],
                        existing["color"],
                        existing["color_family"],
                        quantity,
                        removal_date,
                        notes
                        or i18n.t(
                            "computed.removal_missing_note",
                            lang,
                            reason=i18n.translate_value(reason, lang),
                        ),
                    ),
                )
                created_missing = db.get_missing_part(
                    conn, missing_id, lang=lang, warehouse_id=wid
                )
            removal_out = db.get_removal(conn, removal_id, warehouse_id=wid)
            part_out = db.get_part(conn, part_id, lang=lang, warehouse_id=wid)
            if not can_view_prices:
                if removal_out:
                    db.mask_prices_in_removal(removal_out)
                if part_out:
                    db.mask_prices_in_item(part_out)
                if created_trade_item:
                    db.mask_prices_in_item(created_trade_item)
            return json_result(
                HTTPStatus.OK,
                {
                    "removal": removal_out,
                    "part": part_out,
                    "created_missing": created_missing,
                    "created_trade_item": created_trade_item,
                },
            )

        if path.startswith("/api/sets/") and path.endswith("/remove"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            conn.execute("BEGIN IMMEDIATE")
            set_code = path[len("/api/sets/") : -len("/remove")].strip("/")
            existing = conn.execute(
                "SELECT * FROM sets WHERE warehouse_id = ? AND set_code = ?",
                (wid, set_code),
            ).fetchone()
            if not existing:
                return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.set_not_found", lang)})
            active_loan_qty = db.get_active_loan_qty(conn, "set", set_code, warehouse_id=wid)
            if active_loan_qty > 0:
                raise ValueError(i18n.t("errors.return_active_loan_first", lang))
            permanent_delete = bool(body.get("permanent_delete", False))
            if permanent_delete:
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
                return json_result(HTTPStatus.OK, {"deleted": set_code, "permanent_delete": True})

            if existing["inventory_status"] != "Active":
                raise ValueError(i18n.t("errors.active_set_not_found", lang))
            reason = i18n.canonicalize_value((body.get("reason") or "").strip())
            if not reason:
                raise ValueError(i18n.t("errors.reason_required", lang))
            related_person_place = (body.get("related_person_place") or "").strip()
            removal_date = (body.get("removal_date") or "").strip() or datetime.date.today().isoformat()
            notes = (body.get("notes") or "").strip()
            if can_view_prices:
                sale_price = _clean_float(body.get("sale_price"), None, lang=lang)
                if sale_price is not None and sale_price < 0:
                    raise ValueError(i18n.t("errors.sale_price_non_negative", lang))
                currency = (body.get("currency") or "USD").strip() or "USD"
            else:
                sale_price = None
                currency = "USD"
            trade_received_description = (body.get("trade_received_description") or "").strip()
            linked_item_type = (body.get("linked_item_type") or "").strip()
            linked_item_id = (body.get("linked_item_id") or "").strip()
            incoming_record = body.get("incoming_record")
            conn.execute(
                "UPDATE sets SET inventory_status = 'Removed' WHERE warehouse_id = ? AND set_code = ?",
                (wid, set_code),
            )
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            cur = conn.execute(
                """
                INSERT INTO inventory_removals (
                    warehouse_id, item_type, item_id, item_name, brand, color, quantity,
                    reason, related_person_place, removal_date, notes,
                    is_full_removal, is_restored, sale_price, currency,
                    trade_received_description, linked_item_type, linked_item_id, created_at
                ) VALUES (?, 'set', ?, ?, ?, '', 1, ?, ?, ?, ?, 1, 0, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    set_code,
                    existing["set_name"],
                    existing["brand"],
                    reason,
                    related_person_place,
                    removal_date,
                    notes,
                    sale_price,
                    currency,
                    trade_received_description,
                    linked_item_type,
                    linked_item_id,
                    now_iso,
                ),
            )
            removal_id = int(cur.lastrowid or 0)
            created_trade_item = None
            if reason == "Traded":
                trade_desc = f"{set_code} — {existing['set_name']} (1)"
                if isinstance(incoming_record, dict):
                    g_type, g_id, created_trade_item = _create_trade_incoming_item(
                        conn,
                        incoming_record,
                        removal_id,
                        trade_desc,
                        related_person_place,
                        removal_date,
                        lang,
                        warehouse_id=wid,
                        can_view_prices=can_view_prices,
                    )
                    conn.execute(
                        "UPDATE inventory_removals SET linked_item_type = ?, linked_item_id = ? WHERE warehouse_id = ? AND id = ?",
                        (g_type, g_id, wid, removal_id),
                    )
                elif linked_item_type in ("part", "set") and linked_item_id:
                    _link_existing_trade_item(
                        conn,
                        linked_item_type,
                        linked_item_id,
                        removal_id,
                        trade_desc,
                        warehouse_id=wid,
                    )
            removal_out = db.get_removal(conn, removal_id, warehouse_id=wid)
            set_out = db.get_set(conn, set_code, lang=lang, warehouse_id=wid)
            if not can_view_prices:
                if removal_out:
                    db.mask_prices_in_removal(removal_out)
                if set_out:
                    db.mask_prices_in_item(set_out)
                if created_trade_item:
                    db.mask_prices_in_item(created_trade_item)
            return json_result(
                HTTPStatus.OK,
                {
                    "removal": removal_out,
                    "set": set_out,
                    "created_trade_item": created_trade_item,
                },
            )

        if path.startswith("/api/removals/") and path.endswith("/restore"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
            removal_id = _clean_int(
                path[len("/api/removals/") : -len("/restore")].strip("/"), lang=lang
            )
            row = conn.execute(
                "SELECT * FROM inventory_removals WHERE warehouse_id = ? AND id = ?",
                (wid, removal_id),
            ).fetchone()
            if not row:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.removal_not_found", lang)}
                )
            if row["is_restored"]:
                raise ValueError(i18n.t("errors.removal_already_restored", lang))
            if row["item_type"] == "part":
                part_row = conn.execute(
                    "SELECT 1 FROM parts WHERE warehouse_id = ? AND part_id = ?",
                    (wid, row["item_id"]),
                ).fetchone()
                if not part_row:
                    raise ValueError(i18n.t("errors.related_part_deleted", lang))
                conn.execute(
                    "UPDATE parts SET quantity = quantity + ?, inventory_status = 'Active' WHERE warehouse_id = ? AND part_id = ?",
                    (int(row["quantity"]), wid, row["item_id"]),
                )
            elif row["item_type"] == "set":
                set_row = conn.execute(
                    "SELECT 1 FROM sets WHERE warehouse_id = ? AND set_code = ?",
                    (wid, row["item_id"]),
                ).fetchone()
                if not set_row:
                    raise ValueError(i18n.t("errors.related_set_deleted", lang))
                conn.execute(
                    "UPDATE sets SET inventory_status = 'Active' WHERE warehouse_id = ? AND set_code = ?",
                    (wid, row["item_id"]),
                )
            conn.execute(
                "UPDATE inventory_removals SET is_restored = 1 WHERE warehouse_id = ? AND id = ?",
                (wid, removal_id),
            )
            removal_out = db.get_removal(conn, int(removal_id or 0), warehouse_id=wid)
            if not can_view_prices and removal_out:
                db.mask_prices_in_removal(removal_out)
            return json_result(HTTPStatus.OK, {"removal": removal_out})

        if path == "/api/loans":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_loans", lang=lang)
            item_type = (body.get("item_type") or "").strip()
            if item_type not in ("part", "set"):
                raise ValueError(i18n.t("errors.item_type_invalid", lang))
            item_id = (body.get("item_id") or "").strip()
            if not item_id:
                raise ValueError(i18n.t("errors.item_id_required", lang))
            recipient_or_location = (body.get("recipient_or_location") or "").strip()
            if not recipient_or_location:
                raise ValueError(i18n.t("errors.loan_target_required", lang))
            loan_type = (
                i18n.canonicalize_value((body.get("loan_type") or "Loaned to Person").strip())
                or "Loaned to Person"
            )
            contact = (body.get("contact") or "").strip()
            loan_date = (
                (body.get("loan_date") or "").strip() or datetime.date.today().isoformat()
            )
            expected_return_date = (body.get("expected_return_date") or "").strip()
            notes = (body.get("notes") or "").strip()
            if item_type == "part":
                part_row = conn.execute(
                    "SELECT quantity, inventory_status FROM parts WHERE warehouse_id = ? AND part_id = ?",
                    (wid, item_id),
                ).fetchone()
                if not part_row or part_row["inventory_status"] != "Active":
                    return json_result(
                        HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.active_part_not_found", lang)}
                    )
                quantity = _clean_int(body.get("quantity"), 1, lang=lang)
                if quantity is None or quantity < 1:
                    raise ValueError(i18n.t("errors.qty_min_one", lang))
                active_qty = db.get_active_loan_qty(
                    conn, "part", item_id, warehouse_id=wid
                )
                available = int(part_row["quantity"] or 0) - active_qty
                if quantity > available:
                    raise ValueError(i18n.t("errors.loan_qty_exceeds_stock", lang, max=available))
            else:
                set_row = conn.execute(
                    "SELECT inventory_status FROM sets WHERE warehouse_id = ? AND set_code = ?",
                    (wid, item_id),
                ).fetchone()
                if not set_row or set_row["inventory_status"] != "Active":
                    return json_result(
                        HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.active_set_not_found", lang)}
                    )
                quantity = 1
                if db.get_active_loan_qty(conn, "set", item_id, warehouse_id=wid) > 0:
                    raise ValueError(i18n.t("errors.set_already_on_loan", lang))

            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            cur = conn.execute(
                """
                INSERT INTO loans (
                    warehouse_id, item_type, item_id, loan_type, recipient_or_location, contact,
                    quantity, loan_date, expected_return_date, return_date,
                    status, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'On Loan', ?, ?)
                """,
                (
                    wid,
                    item_type,
                    item_id,
                    loan_type,
                    recipient_or_location,
                    contact,
                    quantity,
                    loan_date,
                    expected_return_date,
                    notes,
                    now_iso,
                ),
            )
            return json_result(
                HTTPStatus.CREATED,
                db.get_loan(conn, int(cur.lastrowid or 0), warehouse_id=wid),
            )

        if path.startswith("/api/loans/") and path.endswith("/return"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_loans", lang=lang)
            loan_id = _clean_int(path[len("/api/loans/") : -len("/return")].strip("/"), lang=lang)
            row = conn.execute(
                "SELECT * FROM loans WHERE warehouse_id = ? AND id = ?",
                (wid, loan_id),
            ).fetchone()
            if not row:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.loan_not_found", lang)}
                )
            if row["status"] != "On Loan":
                raise ValueError(i18n.t("errors.loan_already_returned", lang))
            return_date = (
                (body.get("return_date") or "").strip() or datetime.date.today().isoformat()
            )
            conn.execute(
                "UPDATE loans SET status = 'Returned', return_date = ? WHERE warehouse_id = ? AND id = ?",
                (return_date, wid, loan_id),
            )
            return json_result(
                HTTPStatus.OK, db.get_loan(conn, int(loan_id or 0), warehouse_id=wid)
            )
        return None

    if method == "DELETE":
        if path.startswith("/api/loans/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_loans", lang=lang)
            loan_id = _clean_int(path[len("/api/loans/") :].strip("/"), lang=lang)
            cur = conn.execute(
                "DELETE FROM loans WHERE warehouse_id = ? AND id = ?",
                (wid, loan_id),
            )
            if cur.rowcount == 0:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.loan_not_found", lang)}
                )
            return json_result(HTTPStatus.OK, {"deleted": loan_id})
        return None

    return None
