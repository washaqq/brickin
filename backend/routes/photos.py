"""Photo routes: POST /api/photos, GET /api/photos/<id>, DELETE /api/photos/<id>."""

from __future__ import annotations

import base64
import binascii
import sqlite3
import urllib.parse
from http import HTTPStatus
from typing import Any

import db
import i18n
from backend.http_utils import (
    MANUAL_ID_RE,
    MAX_MANUAL_BYTES,
    MAX_PHOTO_BYTES,
    PHOTO_ID_RE,
    ForbiddenError,
    PayloadTooLargeError,
    RouteResult,
    _clean_int,
    _detect_image_mime,
    _is_pdf_bytes,
    _sanitize_manual_filename,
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

    if method == "GET" and path.startswith("/api/photos/"):
        photo_id = path[len("/api/photos/") :].strip("/")
        if not PHOTO_ID_RE.match(photo_id):
            return json_result(
                HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_photo_id", lang)}
            )
        brand_logo_id = (db.get_branding(conn).get("logo_photo_id") or "").strip()
        is_brand_logo = bool(brand_logo_id and photo_id == brand_logo_id)
        is_invoice = False
        if is_brand_logo:
            photo = db.get_photo(conn, photo_id, warehouse_id=None)
        else:
            require_ctx_access(resolved_ctx, lang)
            photo = db.get_photo(conn, photo_id, warehouse_id=wid)
            if photo:
                is_invoice = db.is_invoice_photo(conn, photo_id, warehouse_id=wid)
                if is_invoice and not resolved_ctx.permissions.get("view_prices_invoices", False):
                    raise ForbiddenError(i18n.t("errors.forbidden", lang))
        if not photo:
            return json_result(
                HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.photo_not_found", lang)}
            )
        if is_brand_logo:
            photo_headers = {
                "Cache-Control": "public, max-age=31536000, immutable",
                "X-Content-Type-Options": "nosniff",
            }
        elif is_invoice:
            photo_headers = {
                "Cache-Control": "private, no-store",
                "Vary": "Cookie",
                "X-Content-Type-Options": "nosniff",
            }
        else:
            photo_headers = {
                "Cache-Control": "private, max-age=3600",
                "Vary": "Cookie",
                "X-Content-Type-Options": "nosniff",
            }
        return bytes_result(
            HTTPStatus.OK,
            photo["mime_type"],
            bytes(photo["data"]),
            extra_headers=photo_headers,
        )

    if method == "POST" and path == "/api/photos":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
        b64 = body.get("data")
        if not b64 or not isinstance(b64, str):
            raise ValueError(i18n.t("errors.photo_data_missing", lang))
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        b64 = b64.strip()
        if not b64:
            raise ValueError(i18n.t("errors.photo_data_empty", lang))
        if len(b64) > ((MAX_PHOTO_BYTES * 4) // 3) + 4:
            raise PayloadTooLargeError(i18n.t("errors.photo_too_large", lang))
        try:
            raw = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(i18n.t("errors.invalid_photo_base64", lang)) from exc
        if not raw:
            raise ValueError(i18n.t("errors.photo_data_empty", lang))
        if len(raw) > MAX_PHOTO_BYTES:
            raise PayloadTooLargeError(i18n.t("errors.photo_too_large", lang))
        mime_type = _detect_image_mime(raw)
        if mime_type is None:
            raise ValueError(i18n.t("errors.unsupported_image_format", lang))
        width = _clean_int(body.get("width"), None, lang=lang)
        height = _clean_int(body.get("height"), None, lang=lang)
        if (width is not None and width <= 0) or (height is not None and height <= 0):
            raise ValueError(i18n.t("errors.invalid_image_dimensions", lang))
        saved_photo = dict(db.save_photo(conn, raw, mime_type, width, height, warehouse_id=wid))
        if "foto_id" in saved_photo and "photo_id" not in saved_photo:
            saved_photo["photo_id"] = saved_photo.pop("foto_id")
        if "foto_url" in saved_photo and "photo_url" not in saved_photo:
            saved_photo["photo_url"] = saved_photo.pop("foto_url")
        return json_result(HTTPStatus.CREATED, saved_photo)

    if method == "DELETE" and path.startswith("/api/photos/"):
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
        photo_id = path[len("/api/photos/") :].strip("/")
        if not PHOTO_ID_RE.match(photo_id):
            return json_result(
                HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_photo_id", lang)}
            )
        brand_logo_id = (db.get_branding(conn).get("logo_photo_id") or "").strip()
        if brand_logo_id and photo_id == brand_logo_id and resolved_ctx.role != "owner":
            raise ForbiddenError(i18n.t("errors.forbidden", lang))
        if not db.photo_exists(conn, photo_id, warehouse_id=wid):
            return json_result(
                HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.photo_not_found", lang)}
            )
        if db.is_invoice_photo(conn, photo_id, warehouse_id=wid) and not resolved_ctx.permissions.get("view_prices_invoices", False):
            raise ForbiddenError(i18n.t("errors.forbidden", lang))
        conn.execute(
            "UPDATE parts SET photo_id = '' WHERE warehouse_id = ? AND photo_id = ?",
            (wid, photo_id),
        )
        conn.execute(
            "UPDATE sets SET photo_id = '' WHERE warehouse_id = ? AND photo_id = ?",
            (wid, photo_id),
        )
        if resolved_ctx.permissions.get("view_prices_invoices", False):
            conn.execute(
                "UPDATE parts SET receipt_photo_id = '' WHERE warehouse_id = ? AND receipt_photo_id = ?",
                (wid, photo_id),
            )
            conn.execute(
                "UPDATE sets SET receipt_photo_id = '' WHERE warehouse_id = ? AND receipt_photo_id = ?",
                (wid, photo_id),
            )
        if resolved_ctx.role == "owner":
            conn.execute(
                "UPDATE app_settings SET value = '' WHERE key = 'brand_logo_photo_id' AND value = ?",
                (photo_id,),
            )
        conn.execute(
            "DELETE FROM photos WHERE id = ? AND warehouse_id = ?",
            (photo_id, wid),
        )
        return json_result(HTTPStatus.OK, {"deleted": photo_id})

    if method == "GET" and path.startswith("/api/manuals/"):
        manual_id = path[len("/api/manuals/") :].strip("/")
        if not MANUAL_ID_RE.match(manual_id):
            return json_result(
                HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_manual_id", lang)}
            )
        require_ctx_access(resolved_ctx, lang)
        manual = db.get_manual(conn, manual_id, warehouse_id=wid)
        if not manual:
            return json_result(
                HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.manual_not_found", lang)}
            )
        safe_name = _sanitize_manual_filename(manual.get("filename"))
        return bytes_result(
            HTTPStatus.OK,
            manual["mime_type"] or "application/pdf",
            bytes(manual["data"]),
            extra_headers={
                "Content-Disposition": f'inline; filename="{safe_name}"',
                "Cache-Control": "private, max-age=3600",
                "Vary": "Cookie",
                "X-Content-Type-Options": "nosniff",
            },
        )

    if method == "POST" and path == "/api/manuals":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
        b64 = body.get("data")
        if not b64 or not isinstance(b64, str):
            raise ValueError(i18n.t("errors.manual_data_missing", lang))
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        b64 = b64.strip()
        if not b64:
            raise ValueError(i18n.t("errors.manual_data_empty", lang))
        if len(b64) > ((MAX_MANUAL_BYTES * 4) // 3) + 4:
            raise PayloadTooLargeError(i18n.t("errors.manual_too_large", lang))
        try:
            raw = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(i18n.t("errors.invalid_manual_base64", lang)) from exc
        if not raw:
            raise ValueError(i18n.t("errors.manual_data_empty", lang))
        if len(raw) > MAX_MANUAL_BYTES:
            raise PayloadTooLargeError(i18n.t("errors.manual_too_large", lang))
        if not _is_pdf_bytes(raw):
            raise ValueError(i18n.t("errors.unsupported_manual_format", lang))
        filename = _sanitize_manual_filename(body.get("filename"))
        saved_manual = dict(db.save_manual(conn, raw, filename=filename, warehouse_id=wid))
        if "kilavuz_pdf_id" in saved_manual and "manual_pdf_id" not in saved_manual:
            saved_manual["manual_pdf_id"] = saved_manual.pop("kilavuz_pdf_id")
        if "kilavuz_pdf_url" in saved_manual and "manual_pdf_url" not in saved_manual:
            saved_manual["manual_pdf_url"] = saved_manual.pop("kilavuz_pdf_url")
        return json_result(HTTPStatus.CREATED, saved_manual)

    if method == "DELETE" and path.startswith("/api/manuals/"):
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
        manual_id = path[len("/api/manuals/") :].strip("/")
        if not MANUAL_ID_RE.match(manual_id):
            return json_result(
                HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_manual_id", lang)}
            )
        if not db.manual_exists(conn, manual_id, warehouse_id=wid):
            return json_result(
                HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.manual_not_found", lang)}
            )
        conn.execute(
            "UPDATE sets SET manual_pdf_id = '' WHERE warehouse_id = ? AND manual_pdf_id = ?",
            (wid, manual_id),
        )
        conn.execute(
            "DELETE FROM manuals WHERE id = ? AND warehouse_id = ?",
            (manual_id, wid),
        )
        return json_result(HTTPStatus.OK, {"deleted": manual_id})

    return None
