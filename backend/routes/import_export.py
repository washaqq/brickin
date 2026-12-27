"""Import, template download, CSV export, and BrickLink XML export routes."""

from __future__ import annotations

import base64
import binascii
import datetime
import sqlite3
import urllib.parse
from http import HTTPStatus
from typing import Any

import db
import excel_importer
import i18n
import integrations
from backend import importers, ldraw
from backend.http_utils import (
    ForbiddenError,
    PayloadTooLargeError,
    RouteResult,
    _csv_response,
    bytes_result,
    json_result,
)
from backend.routes.auth_warehouses import require_ctx_access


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

    if method == "GET":
        if path == "/api/templates/import.xlsx":
            require_ctx_access(resolved_ctx, lang)
            if not (
                resolved_ctx.permissions.get("import_data")
                or resolved_ctx.permissions.get("export_data")
            ):
                raise ForbiddenError(i18n.t("errors.forbidden", lang))
            slug = db.get_branding(conn)["file_slug"]
            xlsx_bytes = excel_importer.build_import_template_xlsx(lang=lang)
            return bytes_result(
                HTTPStatus.OK,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                xlsx_bytes,
                i18n.t("template.filename", lang, brandSlug=slug),
            )
        if path == "/api/export/missing_bricklink.xml":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "export_data", lang=lang)
            pub_settings = db.get_public_settings(conn, warehouse_id=wid)
            if not pub_settings.get("bricklink_xml_export_enabled"):
                return json_result(
                    HTTPStatus.FORBIDDEN, {"error": i18n.t("errors.feature_disabled", lang)}
                )
            xml_bytes = integrations.build_bricklink_wanted_xml(
                db.list_missing_parts(conn, lang=lang, warehouse_id=wid)
            )
            return bytes_result(
                HTTPStatus.OK,
                "application/xml; charset=utf-8",
                xml_bytes,
                "bricklink_wanted.xml",
            )
        if path == "/api/export/parts.csv":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "export_data", lang=lang)
            slug = db.get_branding(conn)["file_slug"]
            items = db.list_parts(conn, lang=lang, warehouse_id=wid)
            headers = i18n.get_entry("csv.parts_headers", lang) or []
            csv_bytes = _csv_response(
                headers,
                [
                    [
                        i["part_id"],
                        i18n.translate_value(i["brand"], lang),
                        i["part_code"],
                        i["part_name"],
                        i["color"],
                        i18n.translate_value(i["category"], lang),
                        i18n.translate_value(i["set_connection"], lang),
                        i["linked_set_code"],
                        i.get("linked_set_name", ""),
                        i["quantity"],
                        "" if i["target_quantity"] is None else i["target_quantity"],
                        i.get("missing_quantity", 0),
                        i["storage_location"],
                        i18n.translate_value(i["condition"], lang),
                        i["notes"],
                        i.get("color_family_name", ""),
                    ]
                    for i in items
                ],
            )
            return bytes_result(
                HTTPStatus.OK,
                "text/csv; charset=utf-8",
                csv_bytes,
                f"{slug}_{i18n.t('csv.filename_parts', lang)}",
            )
        if path == "/api/export/sets.csv":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "export_data", lang=lang)
            slug = db.get_branding(conn)["file_slug"]
            items = db.list_sets(conn, lang=lang, warehouse_id=wid)
            headers = i18n.get_entry("csv.sets_headers", lang) or []
            csv_bytes = _csv_response(
                headers,
                [
                    [
                        i["set_code"],
                        i18n.translate_value(i["brand"], lang),
                        i["set_name"],
                        i["theme_series"],
                        "" if i["year"] is None else i["year"],
                        ""
                        if i["catalog_part_count"] is None
                        else i["catalog_part_count"],
                        i.get("logged_part_count", i.get("inventory_part_count", 0)),
                        i.get("open_missing_count", 0),
                        i18n.translate_value(i["completeness_status"], lang),
                        i18n.translate_value(i["box_manual"], lang),
                        i["storage_location"],
                        i["notes"],
                    ]
                    for i in items
                ],
            )
            return bytes_result(
                HTTPStatus.OK,
                "text/csv; charset=utf-8",
                csv_bytes,
                f"{slug}_{i18n.t('csv.filename_sets', lang)}",
            )
        if path == "/api/export/missing.csv":
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "export_data", lang=lang)
            slug = db.get_branding(conn)["file_slug"]
            items = db.list_missing_parts(conn, lang=lang, warehouse_id=wid)
            headers = i18n.get_entry("csv.missing_headers", lang) or []
            csv_bytes = _csv_response(
                headers,
                [
                    [
                        i["missing_id"],
                        i["related_set_code"],
                        i.get("related_set_name", ""),
                        i18n.translate_value(i["brand"], lang),
                        i["part_code"],
                        i["part_name"],
                        i["color"],
                        i["missing_quantity"],
                        i18n.translate_value(i["procurement_status"], lang),
                        i18n.translate_value(i["priority"], lang),
                        i["detected_date"],
                        i["notes"],
                        i.get("color_family_name", ""),
                    ]
                    for i in items
                ],
            )
            return bytes_result(
                HTTPStatus.OK,
                "text/csv; charset=utf-8",
                csv_bytes,
                f"{slug}_{i18n.t('csv.filename_missing', lang)}",
            )
        return None

    if method == "POST" and path == "/api/import/xlsx":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "import_data", lang=lang)
        raw_data = body.get("data")
        if not isinstance(raw_data, str) or not raw_data.strip():
            raise ValueError(i18n.t("errors.xlsx_data_missing", lang))
        b64 = raw_data.strip()
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        max_b64_len = ((excel_importer.MAX_XLSX_BYTES * 4) // 3) + 4
        if len(b64) > max_b64_len * 2:
            raise PayloadTooLargeError(i18n.t("errors.payload_too_large", lang))
        b64_compact = "".join(b64.split())
        if not b64_compact:
            raise ValueError(i18n.t("errors.xlsx_data_missing", lang))
        if len(b64_compact) > max_b64_len:
            raise PayloadTooLargeError(i18n.t("errors.payload_too_large", lang))
        try:
            xlsx_bytes = base64.b64decode(b64_compact, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(i18n.t("errors.invalid_base64", lang)) from exc
        if len(xlsx_bytes) > excel_importer.MAX_XLSX_BYTES:
            raise PayloadTooLargeError(i18n.t("errors.payload_too_large", lang))
        replace = bool(body.get("replace", True))
        can_view_prices = bool(resolved_ctx.permissions.get("view_prices_invoices", False))
        counts = excel_importer.import_xlsx_into_db(
            conn,
            xlsx_bytes,
            replace=replace,
            lang=lang,
            warehouse_id=wid,
            can_view_prices=can_view_prices,
        )
        return json_result(HTTPStatus.OK, {"imported": counts})

    if method == "POST" and path == "/api/import/external":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "import_data", lang=lang)
        raw_data = body.get("data")
        if not isinstance(raw_data, str) or not raw_data.strip():
            raise ValueError(i18n.t("errors.invalid_base64", lang))
        b64 = raw_data.strip()
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        max_b64_len = ((importers.MAX_IMPORT_BYTES * 4) // 3) + 4
        if len(b64) > max_b64_len * 2:
            raise ValueError(i18n.t("errors.import_file_too_large", lang))
        b64_compact = "".join(b64.split())
        if not b64_compact:
            raise ValueError(i18n.t("errors.invalid_base64", lang))
        if len(b64_compact) > max_b64_len:
            raise ValueError(i18n.t("errors.import_file_too_large", lang))
        try:
            file_bytes = base64.b64decode(b64_compact, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(i18n.t("errors.invalid_base64", lang)) from exc
        if len(file_bytes) > importers.MAX_IMPORT_BYTES:
            raise ValueError(i18n.t("errors.import_file_too_large", lang))

        filename = str(body.get("filename") or "")
        source = str(body.get("source") or "auto").strip().lower()
        if source not in importers.VALID_SOURCES:
            raise ValueError(i18n.t("errors.unsupported_import_format", lang))
        mode = str(body.get("mode") or "preview").strip().lower()
        if mode not in ("preview", "commit"):
            raise ValueError(i18n.t("errors.invalid_import_mode", lang))
        strategy = str(body.get("strategy") or "skip").strip().lower()
        if strategy not in importers.VALID_STRATEGIES:
            raise ValueError(i18n.t("errors.invalid_import_strategy", lang))
        can_view_prices = bool(resolved_ctx.permissions.get("view_prices_invoices", False))

        if mode == "preview":
            result = importers.preview_external_import(
                conn,
                file_bytes,
                source=source,
                filename=filename,
                warehouse_id=wid,
                lang=lang,
                can_view_prices=can_view_prices,
            )
            return json_result(HTTPStatus.OK, result)

        result = importers.commit_external_import(
            conn,
            file_bytes,
            source=source,
            filename=filename,
            strategy=strategy,
            warehouse_id=wid,
            lang=lang,
            can_view_prices=can_view_prices,
        )
        return json_result(HTTPStatus.OK, result)

    if method == "POST" and path == "/api/ldraw/analyze":
        require_ctx_access(resolved_ctx, lang)
        raw_data = body.get("data")
        if not isinstance(raw_data, str) or not raw_data.strip():
            raise ValueError(i18n.t("errors.invalid_base64", lang))
        b64 = raw_data.strip()
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        max_b64_len = ((ldraw.MAX_LDRAW_BYTES * 4) // 3) + 4
        if len(b64) > max_b64_len * 2:
            raise ValueError(i18n.t("errors.ldraw_file_too_large", lang))
        b64_compact = "".join(b64.split())
        if not b64_compact:
            raise ValueError(i18n.t("errors.invalid_base64", lang))
        if len(b64_compact) > max_b64_len:
            raise ValueError(i18n.t("errors.ldraw_file_too_large", lang))
        try:
            file_bytes = base64.b64decode(b64_compact, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(i18n.t("errors.invalid_base64", lang)) from exc
        if len(file_bytes) > ldraw.MAX_LDRAW_BYTES:
            raise ValueError(i18n.t("errors.ldraw_file_too_large", lang))

        filename = str(body.get("filename") or "")
        match_mode = str(body.get("match_mode") or "exact").strip().lower()
        if match_mode not in ldraw.VALID_MATCH_MODES:
            raise ValueError(i18n.t("errors.ldraw_invalid_match_mode", lang))

        try:
            text = ldraw.extract_ldraw_text(file_bytes, filename=filename)
            bom = ldraw.parse_ldraw_bom(text, main_name=filename)
            report = ldraw.analyze_buildability(conn, wid, bom, match_mode=match_mode)
            status_map = {
                (it["part_code"], int(it["ldraw_color"])): it["status"]
                for it in report.get("items", [])
            }
            report["scene"] = ldraw.extract_ldraw_scene(
                text, main_name=filename, item_statuses=status_map
            )
        except ldraw.LDrawError as exc:
            raise ValueError(i18n.t(exc.i18n_key, lang)) from exc
        return json_result(HTTPStatus.OK, report)

    if method == "POST" and path == "/api/ldraw/add-missing":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
        raw_items = body.get("items") if "items" in body else body.get("missing_items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError(i18n.t("errors.ldraw_no_missing_items", lang))

        today = datetime.date.today().isoformat()
        related_set_code = str(body.get("related_set_code") or "UNKNOWN").strip() or "UNKNOWN"
        default_note = str(body.get("notes") or "LDraw BOM").strip() or "LDraw BOM"

        conn.execute("BEGIN IMMEDIATE")
        ids: list[str] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            raw_missing = entry.get("missing")
            if isinstance(raw_missing, bool) or raw_missing is None or raw_missing == "":
                continue
            try:
                missing_qty = int(raw_missing)
            except (TypeError, ValueError) as exc:
                raise ValueError(i18n.t("errors.missing_qty_min_one", lang)) from exc
            if missing_qty <= 0:
                continue
            part_code = ldraw.normalize_part_code(str(entry.get("part_code") or ""))
            if not part_code:
                continue
            color_name = str(entry.get("color_name") or "").strip()
            raw_family = str(entry.get("color_family") or "").strip()
            color_family = db.normalize_color_family(raw_family) or db.infer_color_family(color_name)
            part_name = str(entry.get("part_name") or part_code).strip() or part_code
            brand = str(entry.get("brand") or "LEGO").strip() or "LEGO"
            priority = str(entry.get("priority") or "Medium").strip() or "Medium"
            notes = str(entry.get("notes") or default_note).strip() or default_note
            missing_id = db.next_prefixed_id(
                conn, "missing_parts", "missing_id", "M-", lang=lang, warehouse_id=wid
            )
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
                    db.DEFAULT_COMPATIBILITY_SYSTEM,
                    part_code,
                    part_name,
                    color_name,
                    color_family,
                    missing_qty,
                    "Missing / Searching",
                    priority,
                    today,
                    notes,
                ),
            )
            ids.append(missing_id)
        if not ids:
            raise ValueError(i18n.t("errors.ldraw_no_missing_items", lang))
        return json_result(HTTPStatus.CREATED, {"added": len(ids), "ids": ids})

    if method == "POST" and path == "/api/ldraw/export-tray":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "export_data", lang=lang)
        db_rows = conn.execute(
            """
            SELECT part_code, color, color_family, quantity
            FROM parts
            WHERE warehouse_id = ? AND inventory_status = 'Active'
            ORDER BY part_id ASC
            """,
            (wid,),
        ).fetchall()
        rows = [dict(r) for r in db_rows]
        raw_codes = body.get("part_codes")
        if isinstance(raw_codes, list) and raw_codes:
            wanted = {
                norm
                for c in raw_codes
                if (norm := ldraw.normalize_part_code(str(c or "")))
            }
            if wanted:
                rows = [
                    r
                    for r in rows
                    if ldraw.normalize_part_code(str(r.get("part_code") or "")) in wanted
                ]
        title = str(body.get("title") or "Parts Tray").strip() or "Parts Tray"
        ldr_text = ldraw.export_parts_as_ldr_tray(rows, title=title)
        return bytes_result(
            HTTPStatus.OK,
            "text/plain; charset=utf-8",
            ldr_text.encode("utf-8"),
            "parts_tray.ldr",
        )

    return None
