"""External ecosystem integration routes: /api/integrations/lookup, /api/integrations/rss, /api/integrations/brickognize, /api/currency/rates."""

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
import integrations
from backend.http_utils import (
    MAX_PHOTO_BYTES,
    PHOTO_ID_RE,
    ForbiddenError,
    PayloadTooLargeError,
    RouteResult,
    _detect_image_mime,
    json_result,
)
from backend.routes.auth_warehouses import require_ctx_access


def _t_fallback(key: str, lang: str, fallback: str, **kwargs: Any) -> str:
    text = i18n.t(key, lang, **kwargs)
    return fallback if text == key else text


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

    if method == "POST" and path == "/api/integrations/brickognize":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
        pub_settings = db.get_public_settings(conn, warehouse_id=wid)
        if not pub_settings.get("brickognize_enabled"):
            return json_result(
                HTTPStatus.FORBIDDEN, {"error": i18n.t("errors.feature_disabled", lang)}
            )
        raw: bytes | None = None
        mime_type = "image/jpeg"
        b64 = body.get("data")
        if isinstance(b64, str) and b64.strip():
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
            detected = _detect_image_mime(raw)
            if detected is None:
                raise ValueError(i18n.t("errors.unsupported_image_format", lang))
            mime_type = detected
        else:
            photo_id = str(body.get("photo_id") or "").strip()
            if not photo_id:
                raise ValueError(i18n.t("errors.photo_data_missing", lang))
            if not PHOTO_ID_RE.match(photo_id):
                return json_result(
                    HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_photo_id", lang)}
                )
            photo = db.get_photo(conn, photo_id, warehouse_id=wid)
            if not photo:
                return json_result(
                    HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.photo_not_found", lang)}
                )
            if db.is_invoice_photo(conn, photo_id, warehouse_id=wid) and not resolved_ctx.permissions.get("view_prices_invoices", False):
                raise ForbiddenError(i18n.t("errors.forbidden", lang))
            raw = bytes(photo["data"])
            mime_type = str(photo.get("mime_type") or "image/jpeg")

        try:
            result = integrations.recognize_part_with_brickognize(raw, mime_type=mime_type, lang=lang)
            return json_result(HTTPStatus.OK, result)
        except ValueError as exc:
            return json_result(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except RuntimeError as exc:
            return json_result(
                HTTPStatus.BAD_GATEWAY,
                {"error": integrations.scrub_sensitive_error(str(exc))},
            )

    if method == "POST" and path == "/api/integrations/webhooks/test":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
        raw_settings = db.get_raw_settings(conn, warehouse_id=wid)
        has_discord = bool((raw_settings.get("discord_webhook_url") or "").strip())
        has_tg = bool((raw_settings.get("telegram_bot_token") or "").strip()) and bool(
            (raw_settings.get("telegram_chat_id") or "").strip()
        )
        if not has_discord and not has_tg:
            return json_result(
                HTTPStatus.BAD_REQUEST,
                {
                    "error": _t_fallback(
                        "errors.webhook_not_configured",
                        lang,
                        "No webhook channel configured",
                    )
                },
            )
        title = _t_fallback("webhooks.testEventTitle", lang, "Test Notification")
        msg = _t_fallback(
            "webhooks.testEventBody",
            lang,
            "Webhook notification channel is working.",
        )
        result = integrations.dispatch_warehouse_notification(
            raw_settings, title, msg, event_type="test"
        )
        return json_result(HTTPStatus.OK, result)

    if method == "POST" and path == "/api/integrations/webhooks/check-overdue":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_integrations", lang=lang)
        today_iso = datetime.date.today().isoformat()
        rows = conn.execute(
            """
            SELECT id, item_type, item_id, recipient_or_location, quantity, expected_return_date
            FROM loans
            WHERE warehouse_id = ?
              AND status != 'Returned'
              AND expected_return_date != ''
              AND expected_return_date < ?
            ORDER BY expected_return_date ASC, id ASC
            """,
            (wid, today_iso),
        ).fetchall()
        overdue_count = len(rows)
        if overdue_count == 0:
            return json_result(
                HTTPStatus.OK, {"overdue_count": 0, "sent": False, "channels": []}
            )
        raw_settings = db.get_raw_settings(conn, warehouse_id=wid)
        has_discord = bool((raw_settings.get("discord_webhook_url") or "").strip())
        has_tg = bool((raw_settings.get("telegram_bot_token") or "").strip()) and bool(
            (raw_settings.get("telegram_chat_id") or "").strip()
        )
        if not has_discord and not has_tg:
            return json_result(
                HTTPStatus.BAD_REQUEST,
                {
                    "error": _t_fallback(
                        "errors.webhook_not_configured",
                        lang,
                        "No webhook channel configured",
                    )
                },
            )
        title = _t_fallback(
            "webhooks.overdueEventTitle",
            lang,
            f"Overdue Loans ({overdue_count})",
            count=overdue_count,
        )
        lines = [
            f"- {r['item_id']} ({r['recipient_or_location']}, x{r['quantity']}) - due {r['expected_return_date']}"
            for r in rows[:10]
        ]
        if overdue_count > 10:
            lines.append(f"... +{overdue_count - 10} more")
        msg = "\n".join(lines)
        res = integrations.dispatch_warehouse_notification(
            raw_settings, title, msg, event_type="loan_overdue"
        )
        return json_result(
            HTTPStatus.OK,
            {
                "overdue_count": overdue_count,
                "sent": res["sent"],
                "channels": res["channels"],
            },
        )

    if method != "GET":
        return None

    if path == "/api/currency/rates":
        require_ctx_access(resolved_ctx, lang)
        qs = urllib.parse.parse_qs(parsed.query)
        pub_settings = db.get_public_settings(conn, warehouse_id=wid)
        raw_base = (qs.get("base", [""])[0] or "").strip().upper()
        base = (
            raw_base
            if raw_base
            else str(pub_settings.get("base_currency") or "USD").strip().upper() or "USD"
        )
        if base not in db.VALID_ISO_CURRENCIES:
            return json_result(
                HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_currency", lang)}
            )
        raw_provider = (qs.get("provider", [""])[0] or "").strip().lower()
        if raw_provider:
            if raw_provider not in db.EXCHANGE_RATE_PROVIDERS:
                return json_result(
                    HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_rate_provider", lang)}
                )
            provider = raw_provider
        else:
            provider = str(pub_settings.get("exchange_rate_provider") or "frankfurter").strip().lower()
            if provider not in db.EXCHANGE_RATE_PROVIDERS:
                provider = "frankfurter"
        manual_rates = pub_settings.get("manual_exchange_rates") or {}
        force_refresh = str(qs.get("refresh", [""])[0]).strip().lower() in (
            "1",
            "true",
            "yes",
        )
        try:
            payload = db.get_exchange_rates_cached(
                conn,
                base_currency=base,
                force_refresh=force_refresh,
                lang=lang,
                provider=provider,
                manual_rates=manual_rates,
            )
            return json_result(HTTPStatus.OK, payload)
        except ValueError as exc:
            return json_result(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    if path == "/api/currency/verify-historical":
        require_ctx_access(resolved_ctx, lang)
        qs = urllib.parse.parse_qs(parsed.query)
        date_str = (qs.get("date", [""])[0] or "").strip()
        item_currency = (qs.get("currency", [""])[0] or "").strip()
        recorded_base = (qs.get("base", [""])[0] or "").strip()
        recorded_rate_raw = (qs.get("recorded_rate", [""])[0] or "").strip()
        provider = (qs.get("provider", [""])[0] or "").strip()
        try:
            payload = db.verify_historical_rate(
                conn,
                warehouse_id=wid,
                date_str=date_str,
                item_currency=item_currency,
                recorded_rate=recorded_rate_raw if recorded_rate_raw != "" else None,
                recorded_base=recorded_base,
                provider=provider,
                lang=lang,
            )
            return json_result(HTTPStatus.OK, payload)
        except ValueError as exc:
            return json_result(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except RuntimeError as exc:
            return json_result(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})

    if path == "/api/integrations/lookup":
        require_ctx_access(resolved_ctx, lang)
        db.require_permission(resolved_ctx, "manage_inventory", lang=lang)
        qs = urllib.parse.parse_qs(parsed.query)
        item_type = (qs.get("type", [""])[0] or "").strip()
        code = (qs.get("code", [""])[0] or "").strip()
        req_provider = (qs.get("provider", [""])[0] or "").strip().lower()
        raw_settings = db.get_raw_settings(conn, warehouse_id=wid)
        reb_on = raw_settings.get("rebrickable_enabled", "false").lower() == "true"
        bset_on = raw_settings.get("brickset_enabled", "false").lower() == "true"
        if req_provider:
            if req_provider not in ("rebrickable", "brickset"):
                return json_result(
                    HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.invalid_provider", lang)}
                )
            if (req_provider == "rebrickable" and not reb_on) or (
                req_provider == "brickset" and not bset_on
            ):
                return json_result(
                    HTTPStatus.FORBIDDEN, {"error": i18n.t("errors.feature_disabled", lang)}
                )
            provider = req_provider
        else:
            if reb_on:
                provider = "rebrickable"
            elif bset_on:
                provider = "brickset"
            else:
                return json_result(
                    HTTPStatus.FORBIDDEN, {"error": i18n.t("errors.feature_disabled", lang)}
                )
        api_key = (raw_settings.get(f"{provider}_api_key") or "").strip()
        if not api_key:
            return json_result(
                HTTPStatus.BAD_REQUEST, {"error": i18n.t("errors.api_key_missing", lang)}
            )
        try:
            result = integrations.lookup_external_catalog(
                provider, item_type, code, api_key, lang=lang
            )
            return json_result(HTTPStatus.OK, result)
        except ValueError as exc:
            return json_result(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except LookupError as exc:
            return json_result(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except RuntimeError as exc:
            secrets = (
                api_key,
                (raw_settings.get("brickset_api_key") or "").strip(),
                (raw_settings.get("rebrickable_api_key") or "").strip(),
            )
            return json_result(
                HTTPStatus.BAD_GATEWAY,
                {"error": integrations.scrub_sensitive_error(str(exc), secrets)},
            )

    if path == "/api/integrations/rss":
        require_ctx_access(resolved_ctx, lang)
        pub_settings = db.get_public_settings(conn, warehouse_id=wid)
        if not pub_settings.get("rss_news_enabled"):
            return json_result(HTTPStatus.OK, {"enabled": False, "items": []})
        qs = urllib.parse.parse_qs(parsed.query)
        force = (qs.get("refresh", ["0"])[0] or "").strip().lower() in ("1", "true")
        payload = integrations.fetch_rss_news(
            db.get_rss_feeds(conn, warehouse_id=wid),
            max_items=36,
            force_refresh=force,
        )
        return json_result(
            HTTPStatus.OK,
            {
                "enabled": True,
                "items": payload["items"],
                "sources": payload["sources"],
                "fetched_at": payload["fetched_at"],
            },
        )

    return None
