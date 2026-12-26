"""Platform administration routes: /api/admin/*."""

from __future__ import annotations

import base64
import binascii
import datetime
import sqlite3
import urllib.parse
from http import HTTPStatus
from typing import Any

import db
import i18n
from backend.http_utils import RouteResult, _clean_int, bytes_result, json_result


def _parse_positive_id(raw_id: str, lang: str) -> int:
    val = _clean_int(raw_id, default=None, lang=lang)
    if val is None or val <= 0:
        raise ValueError(i18n.t("errors.invalid_int", lang, val=raw_id))
    return val


def handle(
    method: str,
    path: str,
    parsed: urllib.parse.ParseResult,
    body: dict[str, Any],
    conn: sqlite3.Connection,
    lang: str,
    ctx: db.RequestContext | None = None,
) -> RouteResult | None:
    _ = parsed
    if path != "/api/admin" and not path.startswith("/api/admin/"):
        return None

    resolved_ctx = ctx if ctx is not None else db.resolve_request_context(conn)
    db.require_platform_admin(resolved_ctx, lang=lang)

    if method == "GET":
        if path == "/api/admin/overview":
            return json_result(HTTPStatus.OK, db.get_admin_overview(conn))
        if path == "/api/admin/users":
            return json_result(HTTPStatus.OK, {"items": db.list_admin_users(conn)})
        if path == "/api/admin/warehouses":
            return json_result(HTTPStatus.OK, {"items": db.list_admin_warehouses(conn)})
        if path == "/api/admin/backup":
            raw_bytes = db.create_sqlite_backup_bytes(conn)
            branding = db.get_branding(conn)
            slug = db.slugify_brand_name(branding.get("brand_name") or "") or "backup"
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
            return bytes_result(
                HTTPStatus.OK,
                "application/octet-stream",
                raw_bytes,
                filename=f"{slug}-backup-{stamp}.db",
                extra_headers={"Cache-Control": "no-store"},
            )
        return None

    if method == "POST":
        if path == "/api/admin/users":
            create_wh = (
                bool(body["create_warehouse_for_user"])
                if "create_warehouse_for_user" in body and body["create_warehouse_for_user"] is not None
                else True
            )
            created = db.admin_create_user(
                conn,
                resolved_ctx,
                body.get("username") or "",
                body.get("password") or "",
                display_name=body.get("display_name") or "",
                email=body.get("email") or "",
                is_platform_admin=bool(body.get("is_platform_admin", False)),
                warehouse_name=body.get("warehouse_name") or "",
                create_warehouse_for_user=create_wh,
                lang=lang,
            )
            return json_result(HTTPStatus.CREATED, created)
        if path == "/api/admin/restore":
            b64_str = body.get("data_base64")
            if not isinstance(b64_str, str) or not b64_str.strip():
                raise ValueError(i18n.t("errors.invalid_backup_file", lang))
            if "," in b64_str and b64_str.lstrip().startswith("data:"):
                b64_str = b64_str.split(",", 1)[1]
            b64_str = b64_str.strip()
            if not b64_str:
                raise ValueError(i18n.t("errors.invalid_backup_file", lang))
            try:
                raw_bytes = base64.b64decode(b64_str, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError(i18n.t("errors.invalid_base64", lang)) from exc
            if not raw_bytes:
                raise ValueError(i18n.t("errors.invalid_backup_file", lang))
            overview = db.restore_sqlite_backup_bytes(conn, raw_bytes, lang=lang)
            return json_result(HTTPStatus.OK, overview)
        return None

    if method == "PUT":
        if path.startswith("/api/admin/users/"):
            raw_id = path[len("/api/admin/users/") :].strip("/")
            if not raw_id or "/" in raw_id:
                return None
            user_id = _parse_positive_id(raw_id, lang)
            kwargs: dict[str, Any] = {}
            if "display_name" in body:
                kwargs["display_name"] = body.get("display_name")
            if "email" in body:
                kwargs["email"] = body.get("email")
            if "is_active" in body and body.get("is_active") is not None:
                kwargs["is_active"] = bool(body.get("is_active"))
            if "is_platform_admin" in body and body.get("is_platform_admin") is not None:
                kwargs["is_platform_admin"] = bool(body.get("is_platform_admin"))
            if "new_password" in body:
                kwargs["new_password"] = body.get("new_password")
            updated = db.admin_update_user(conn, resolved_ctx, user_id, lang=lang, **kwargs)
            return json_result(HTTPStatus.OK, updated)
        if path.startswith("/api/admin/warehouses/"):
            raw_id = path[len("/api/admin/warehouses/") :].strip("/")
            if not raw_id or "/" in raw_id:
                return None
            warehouse_id = _parse_positive_id(raw_id, lang)
            kwargs = {}
            if "name" in body:
                kwargs["name"] = body.get("name")
            if "description" in body:
                kwargs["description"] = body.get("description")
            if "owner_user_id" in body and body.get("owner_user_id") is not None:
                kwargs["owner_user_id"] = _clean_int(body.get("owner_user_id"), lang=lang)
            updated = db.admin_update_warehouse(
                conn, resolved_ctx, warehouse_id, lang=lang, **kwargs
            )
            return json_result(HTTPStatus.OK, updated)
        return None

    if method == "DELETE":
        if path.startswith("/api/admin/users/"):
            raw_id = path[len("/api/admin/users/") :].strip("/")
            if not raw_id or "/" in raw_id:
                return None
            user_id = _parse_positive_id(raw_id, lang)
            return json_result(
                HTTPStatus.OK,
                db.admin_delete_user(conn, resolved_ctx, user_id, lang=lang),
            )
        if path.startswith("/api/admin/warehouses/"):
            raw_id = path[len("/api/admin/warehouses/") :].strip("/")
            if not raw_id or "/" in raw_id:
                return None
            warehouse_id = _parse_positive_id(raw_id, lang)
            return json_result(
                HTTPStatus.OK,
                db.admin_delete_warehouse(conn, resolved_ctx, warehouse_id, lang=lang),
            )
        return None

    return None
