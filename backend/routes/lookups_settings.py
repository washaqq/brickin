"""Lookups and modular app settings routes: /api/lookups*, /api/settings."""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
from http import HTTPStatus
from pathlib import Path
from typing import Any

import db
import i18n
from backend.http_utils import ForbiddenError, RouteResult, _clean_int, bytes_result, json_result
from backend.routes.auth_warehouses import require_ctx_access

_ROOT_DIR = Path(__file__).resolve().parent.parent.parent
_LEGAL_DOCS = {
    "/api/legal/license": "LICENSE",
    "/api/legal/notices": "THIRD_PARTY_NOTICES.md",
}
_GLOBAL_SETTING_KEYS = frozenset({"default_language", "allow_public_registration"})


def _require_label_template_edit(ctx: db.RequestContext, lang: str) -> None:
    require_ctx_access(ctx, lang)
    if not (ctx.permissions.get("print_labels") or ctx.permissions.get("manage_integrations")):
        raise ForbiddenError(i18n.t("errors.forbidden", lang))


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
        if path in _LEGAL_DOCS:
            doc_path = _ROOT_DIR / _LEGAL_DOCS[path]
            if not doc_path.is_file():
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.file_not_found", lang)}
                )
            return bytes_result(
                HTTPStatus.OK,
                "text/plain; charset=utf-8",
                doc_path.read_bytes(),
                extra_headers={"Cache-Control": "no-cache"},
            )
        if path.startswith("/api/legal/"):
            return json_result(
                HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.endpoint_not_found", lang)}
            )
        if path == "/api/lookups":
            require_ctx_access(resolved_ctx, lang)
            return json_result(HTTPStatus.OK, db.get_lookups(conn, warehouse_id=wid))
        if path == "/api/settings":
            require_ctx_access(resolved_ctx, lang)
            return json_result(HTTPStatus.OK, db.get_public_settings(conn, warehouse_id=wid))
        if path == "/api/branding":
            return json_result(HTTPStatus.OK, db.get_branding(conn))
        if path == "/api/rss-feeds":
            require_ctx_access(resolved_ctx, lang)
            return json_result(HTTPStatus.OK, {"items": db.get_rss_feeds(conn, warehouse_id=wid)})
        if path == "/api/search-providers":
            require_ctx_access(resolved_ctx, lang)
            return json_result(
                HTTPStatus.OK, {"items": db.get_search_providers(conn, warehouse_id=wid)}
            )
        if path == "/api/label-templates":
            require_ctx_access(resolved_ctx, lang)
            return json_result(
                HTTPStatus.OK, {"items": db.get_label_templates(conn, warehouse_id=wid)}
            )
        return None

    if method == "POST" and path == "/api/branding/reset":
        db.require_platform_admin(resolved_ctx, lang=lang)
        return json_result(HTTPStatus.OK, db.reset_branding(conn))

    if method == "POST" and path == "/api/rss-feeds":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
        return json_result(
            HTTPStatus.CREATED, db.add_rss_feed(conn, body, lang=lang, warehouse_id=wid)
        )

    if method == "POST" and path == "/api/search-providers":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
        return json_result(
            HTTPStatus.CREATED, db.add_search_provider(conn, body, lang=lang, warehouse_id=wid)
        )

    if method == "POST" and path == "/api/label-templates":
        _require_label_template_edit(resolved_ctx, lang)
        return json_result(
            HTTPStatus.CREATED, db.add_label_template(conn, body, lang=lang, warehouse_id=wid)
        )

    if method == "POST" and path == "/api/label-templates/reset":
        _require_label_template_edit(resolved_ctx, lang)
        return json_result(
            HTTPStatus.OK, {"items": db.reset_label_templates(conn, warehouse_id=wid)}
        )

    if method == "POST" and path == "/api/lookups":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_lookups", lang=lang)
        category = i18n.canonicalize_category((body.get("category") or "").strip())
        raw_labels = body.get("labels") if isinstance(body.get("labels"), dict) else {}
        label_tr_in = (body.get("label_tr") or "").strip() if "label_tr" in body else None
        label_en_in = (body.get("label_en") or "").strip() if "label_en" in body else None
        labels = db.normalize_lookup_labels(raw_labels, label_tr=label_tr_in, label_en=label_en_in)
        label_tr = labels.get("tr", "")
        label_en = labels.get("en", "")
        first_label = next(iter(labels.values()), "")
        raw_value = (body.get("value") or "").strip() or label_tr or label_en or first_label
        value = i18n.canonicalize_value(raw_value)
        parent_key = (body.get("parent_key") or "").strip()
        if not category or not value:
            raise ValueError(i18n.t("errors.category_value_required", lang))
        if category == "Color Shades":
            norm_parent = db.normalize_color_family(parent_key)
            if not norm_parent:
                raise ValueError(i18n.t("errors.invalidColorFamily", lang))
            parent_key = norm_parent
        else:
            parent_key = ""
        max_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM lookup_options WHERE warehouse_id = ? AND category = ?",
            (wid, category),
        ).fetchone()[0]
        labels_json = json.dumps(labels, ensure_ascii=False)
        cur = conn.execute(
            """
            INSERT INTO lookup_options (warehouse_id, category, value, sort_order, parent_key, label_tr, label_en, labels_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (wid, category, value, max_order + 1, parent_key, label_tr, label_en, labels_json),
        )
        return json_result(
            HTTPStatus.CREATED,
            {
                "id": int(cur.lastrowid or 0),
                "category": category,
                "value": value,
                "parent_key": parent_key,
                "label_tr": label_tr,
                "label_en": label_en,
                "labels": labels,
                "protected": db.is_protected_lookup(category, value),
            },
        )

    if method == "PUT":
        if path == "/api/settings":
            require_ctx_access(resolved_ctx, lang)
            if "default_language" in body or "allow_public_registration" in body:
                db.require_platform_admin(resolved_ctx, lang=lang)
            if not body or any(k not in _GLOBAL_SETTING_KEYS for k in body):
                db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
            return json_result(
                HTTPStatus.OK,
                db.update_settings(
                    conn,
                    body,
                    lang=lang,
                    warehouse_id=wid,
                    allow_global=db.is_platform_admin_ctx(resolved_ctx),
                ),
            )
        if path == "/api/branding":
            db.require_platform_admin(resolved_ctx, lang=lang)
            return json_result(HTTPStatus.OK, db.update_branding(conn, body, lang=lang))
        if path.startswith("/api/rss-feeds/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
            feed_id = path[len("/api/rss-feeds/") :].strip("/")
            updated_feed = db.update_rss_feed(
                conn, feed_id, body, lang=lang, warehouse_id=wid
            )
            if updated_feed is None:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.rss_feed_not_found", lang)}
                )
            return json_result(HTTPStatus.OK, updated_feed)
        if path.startswith("/api/search-providers/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
            provider_id = path[len("/api/search-providers/") :].strip("/")
            updated_sp = db.update_search_provider(
                conn, provider_id, body, lang=lang, warehouse_id=wid
            )
            if updated_sp is None:
                return json_result(
                    HTTPStatus.NOT_FOUND,
                    {"error": i18n.t("errors.search_provider_not_found", lang)},
                )
            return json_result(HTTPStatus.OK, updated_sp)
        if path.startswith("/api/label-templates/"):
            _require_label_template_edit(resolved_ctx, lang)
            tpl_id = path[len("/api/label-templates/") :].strip("/")
            updated_tpl = db.update_label_template(
                conn, tpl_id, body, lang=lang, warehouse_id=wid
            )
            if updated_tpl is None:
                return json_result(
                    HTTPStatus.NOT_FOUND,
                    {"error": i18n.t("errors.label_template_not_found", lang)},
                )
            return json_result(HTTPStatus.OK, updated_tpl)
        if path.startswith("/api/lookups/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_lookups", lang=lang)
            option_id = _clean_int(path[len("/api/lookups/") :].strip("/"), lang=lang)
            existing = conn.execute(
                "SELECT * FROM lookup_options WHERE warehouse_id = ? AND id = ?",
                (wid, option_id),
            ).fetchone()
            if not existing:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.option_not_found", lang)}
                )
            canon_cat = i18n.canonicalize_category(existing["category"])
            canon_val = i18n.canonicalize_value(existing["value"])
            if db.is_protected_lookup(canon_cat, canon_val):
                return json_result(
                    HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.protected_option", lang)}
                )
            if isinstance(body.get("labels"), dict):
                labels = db.normalize_lookup_labels(
                    body["labels"],
                    label_tr=(body.get("label_tr") or "").strip() if "label_tr" in body else None,
                    label_en=(body.get("label_en") or "").strip() if "label_en" in body else None,
                )
            else:
                existing_labels = db.normalize_lookup_labels(
                    existing["labels_json"] if "labels_json" in existing.keys() else "{}",
                    label_tr=existing["label_tr"] or "",
                    label_en=existing["label_en"] or "",
                )
                if "label_tr" in body:
                    v_tr = (body.get("label_tr") or "").strip()
                    if v_tr:
                        existing_labels["tr"] = v_tr
                    else:
                        existing_labels.pop("tr", None)
                if "label_en" in body:
                    v_en = (body.get("label_en") or "").strip()
                    if v_en:
                        existing_labels["en"] = v_en
                    else:
                        existing_labels.pop("en", None)
                labels = existing_labels

            label_tr = labels.get("tr", "")
            label_en = labels.get("en", "")
            labels_json = json.dumps(labels, ensure_ascii=False)
            parent_key = existing["parent_key"] or ""
            if canon_cat == "Color Shades":
                if "parent_key" in body:
                    norm_parent = db.normalize_color_family(body.get("parent_key"))
                    if not norm_parent:
                        raise ValueError(i18n.t("errors.invalidColorFamily", lang))
                    parent_key = norm_parent
            else:
                parent_key = ""
            conn.execute(
                "UPDATE lookup_options SET parent_key = ?, label_tr = ?, label_en = ?, labels_json = ? WHERE warehouse_id = ? AND id = ?",
                (parent_key, label_tr, label_en, labels_json, wid, option_id),
            )
            updated = conn.execute(
                """
                SELECT id, category, value, sort_order,
                       COALESCE(parent_key, '') AS parent_key,
                       COALESCE(label_tr, '') AS label_tr,
                       COALESCE(label_en, '') AS label_en,
                       COALESCE(labels_json, '{}') AS labels_json
                FROM lookup_options WHERE warehouse_id = ? AND id = ?
                """,
                (wid, option_id),
            ).fetchone()
            item = dict(updated)
            item_labels = db.normalize_lookup_labels(
                item.pop("labels_json", "{}"),
                label_tr=item.get("label_tr", "") or None,
                label_en=item.get("label_en", "") or None,
            )
            item["labels"] = item_labels
            item["label_tr"] = item_labels.get("tr", "")
            item["label_en"] = item_labels.get("en", "")
            item["protected"] = db.is_protected_lookup(item["category"], item["value"])
            return json_result(HTTPStatus.OK, item)
        return None

    if method == "DELETE":
        if path.startswith("/api/rss-feeds/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
            feed_id = path[len("/api/rss-feeds/") :].strip("/")
            if not db.delete_rss_feed(conn, feed_id, warehouse_id=wid):
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.rss_feed_not_found", lang)}
                )
            return json_result(HTTPStatus.OK, {"deleted": feed_id})
        if path.startswith("/api/search-providers/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
            provider_id = path[len("/api/search-providers/") :].strip("/")
            if not db.delete_search_provider(conn, provider_id, warehouse_id=wid):
                return json_result(
                    HTTPStatus.NOT_FOUND,
                    {"error": i18n.t("errors.search_provider_not_found", lang)},
                )
            return json_result(HTTPStatus.OK, {"deleted": provider_id})
        if path.startswith("/api/label-templates/"):
            _require_label_template_edit(resolved_ctx, lang)
            tpl_id = path[len("/api/label-templates/") :].strip("/")
            if not db.delete_label_template(conn, tpl_id, lang=lang, warehouse_id=wid):
                return json_result(
                    HTTPStatus.NOT_FOUND,
                    {"error": i18n.t("errors.label_template_not_found", lang)},
                )
            return json_result(HTTPStatus.OK, {"deleted": tpl_id})
        if path.startswith("/api/lookups/"):
            require_ctx_access(resolved_ctx, lang)
            db.require_permission(resolved_ctx, "manage_lookups", lang=lang)
            option_id = _clean_int(path[len("/api/lookups/") :].strip("/"), lang=lang)
            row = conn.execute(
                "SELECT category, value FROM lookup_options WHERE warehouse_id = ? AND id = ?",
                (wid, option_id),
            ).fetchone()
            if not row:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.option_not_found", lang)}
                )
            if db.is_protected_lookup(
                i18n.canonicalize_category(row["category"]),
                i18n.canonicalize_value(row["value"]),
            ):
                return json_result(
                    HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.protected_option", lang)}
                )
            cur = conn.execute(
                "DELETE FROM lookup_options WHERE warehouse_id = ? AND id = ?",
                (wid, option_id),
            )
            if cur.rowcount == 0:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.option_not_found", lang)}
                )
            return json_result(HTTPStatus.OK, {"deleted": option_id})

    return None
