"""Self-hosted preset report routes: /api/reports/{purchases,valuation,inventory,loans}."""

from __future__ import annotations

import datetime
import sqlite3
import urllib.parse
from http import HTTPStatus
from typing import Any

import db
import i18n
from backend.http_utils import RouteResult, bytes_result, json_result
from backend.repos import reports as reports_repo
from backend.routes.auth_warehouses import require_ctx_access

_VALID_FORMATS = ("", "json", "csv")
_VALID_ITEM_TYPES = ("", "set", "part")


def _qs_first(qs: dict[str, list[str]], key: str) -> str:
    vals = qs.get(key)
    if not vals:
        return ""
    return str(vals[0] or "").strip()


def _parse_iso_date_param(raw: str, lang: str) -> str | None:
    if not raw:
        return None
    if len(raw) != 10:
        raise ValueError(i18n.t("errors.invalid_date", lang))
    try:
        datetime.date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(i18n.t("errors.invalid_date", lang)) from exc
    return raw


def _parse_format_param(raw: str, lang: str) -> str:
    fmt = raw.lower()
    if fmt not in _VALID_FORMATS:
        raise ValueError(i18n.t("errors.invalid_report_format", lang))
    return fmt or "json"


def _parse_item_type_param(raw: str, lang: str) -> str | None:
    it = raw.lower()
    if it not in _VALID_ITEM_TYPES:
        raise ValueError(i18n.t("errors.item_type_invalid", lang))
    return it or None


def _parse_currency_param(raw: str, lang: str) -> str | None:
    if not raw:
        return None
    cur = raw.upper()
    if cur not in db.VALID_ISO_CURRENCIES:
        raise ValueError(i18n.t("errors.invalid_currency", lang))
    return cur


def _parse_eol_param(raw: str, lang: str) -> str | None:
    if not raw:
        return None
    eol = raw.lower()
    if eol not in db.VALID_EOL_STATUSES:
        raise ValueError(i18n.t("errors.invalid_eol_status", lang))
    return eol


def _parse_location_param(raw: str, lang: str) -> int | str | None:
    if not raw:
        return None
    if raw.lower() == "unassigned":
        return "unassigned"
    if not raw.isdigit() or int(raw) <= 0:
        raise ValueError(i18n.t("errors.invalid_location_id", lang))
    return int(raw)


def _emit_report(
    report_type: str, data: dict[str, Any], fmt: str, lang: str
) -> RouteResult:
    if fmt == "csv":
        stamp = datetime.date.today().strftime("%Y%m%d")
        csv_bytes = reports_repo.report_to_csv(report_type, data, lang=lang)
        return bytes_result(
            HTTPStatus.OK,
            "text/csv; charset=utf-8",
            csv_bytes,
            f"report_{report_type}_{stamp}.csv",
        )
    return json_result(HTTPStatus.OK, data)


def handle(
    method: str,
    path: str,
    parsed: urllib.parse.ParseResult,
    body: dict[str, Any],
    conn: sqlite3.Connection,
    lang: str,
    ctx: db.RequestContext | None = None,
) -> RouteResult | None:
    if method != "GET" or not path.startswith("/api/reports/"):
        return None

    resolved_ctx = ctx if ctx is not None else db.resolve_request_context(conn)
    wid = resolved_ctx.warehouse_id
    qs = urllib.parse.parse_qs(parsed.query)

    if path == "/api/reports/purchases":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "view_prices_invoices", lang=lang)
        fmt = _parse_format_param(_qs_first(qs, "format"), lang)
        if fmt == "csv":
            db.require_permission(resolved_ctx, "export_data", lang=lang)
        date_from = _parse_iso_date_param(_qs_first(qs, "date_from"), lang)
        date_to = _parse_iso_date_param(_qs_first(qs, "date_to"), lang)
        brand = _qs_first(qs, "brand") or None
        item_type = _parse_item_type_param(_qs_first(qs, "item_type"), lang)
        currency = _parse_currency_param(_qs_first(qs, "currency"), lang)
        data = reports_repo.get_purchases_report(
            conn,
            wid,
            date_from=date_from,
            date_to=date_to,
            brand=brand,
            item_type=item_type,
            currency=currency,
            lang=lang,
        )
        return _emit_report("purchases", data, fmt, lang)

    if path == "/api/reports/valuation":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "view_prices_invoices", lang=lang)
        fmt = _parse_format_param(_qs_first(qs, "format"), lang)
        if fmt == "csv":
            db.require_permission(resolved_ctx, "export_data", lang=lang)
        brand = _qs_first(qs, "brand") or None
        eol_status = _parse_eol_param(_qs_first(qs, "eol_status"), lang)
        data = reports_repo.get_valuation_report(
            conn,
            wid,
            brand=brand,
            eol_status=eol_status,
            lang=lang,
        )
        return _emit_report("valuation", data, fmt, lang)

    if path == "/api/reports/inventory":
        require_ctx_access(resolved_ctx, lang)
        fmt = _parse_format_param(_qs_first(qs, "format"), lang)
        if fmt == "csv":
            db.require_permission(resolved_ctx, "export_data", lang=lang)
        brand = _qs_first(qs, "brand") or None
        location_id = _parse_location_param(_qs_first(qs, "location_id"), lang)
        data = reports_repo.get_inventory_report(
            conn,
            wid,
            brand=brand,
            location_id=location_id,
            lang=lang,
        )
        return _emit_report("inventory", data, fmt, lang)

    if path == "/api/reports/loans":
        require_ctx_access(resolved_ctx, lang)
        fmt = _parse_format_param(_qs_first(qs, "format"), lang)
        if fmt == "csv":
            db.require_permission(resolved_ctx, "export_data", lang=lang)
        raw_status = _qs_first(qs, "status")
        if raw_status:
            status = (
                raw_status
                if raw_status.lower() in ("overdue", "active", "returned")
                else i18n.canonicalize_value(raw_status)
            )
        else:
            status = None
        date_from = _parse_iso_date_param(_qs_first(qs, "date_from"), lang)
        date_to = _parse_iso_date_param(_qs_first(qs, "date_to"), lang)
        data = reports_repo.get_loans_report(
            conn,
            wid,
            status=status,
            date_from=date_from,
            date_to=date_to,
            lang=lang,
        )
        return _emit_report("loans", data, fmt, lang)

    return None
