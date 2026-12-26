"""Domain route modules for Inventory REST API."""

from __future__ import annotations

import sqlite3
import urllib.parse
from typing import Any

import db
from backend.http_utils import RouteResult
from backend.routes import (
    admin,
    auth_warehouses,
    import_export,
    integrations as integrations_routes,
    inventory,
    lifecycle,
    lookups_settings,
    photos,
    reports,
)

_ROUTE_MODULES = (
    auth_warehouses,
    admin,
    lifecycle,
    inventory,
    photos,
    lookups_settings,
    import_export,
    reports,
    integrations_routes,
)


def dispatch_api(
    method: str,
    path: str,
    parsed: urllib.parse.ParseResult,
    body: dict[str, Any],
    conn: sqlite3.Connection,
    lang: str,
    ctx: db.RequestContext | None = None,
    session_token: str | None = None,
) -> RouteResult | None:
    """Dispatch an /api/* request to the first matching domain route module."""
    resolved_ctx = ctx if ctx is not None else db.resolve_request_context(conn)
    for mod in _ROUTE_MODULES:
        if mod is auth_warehouses:
            res = mod.handle(
                method,
                path,
                parsed,
                body,
                conn,
                lang,
                ctx=resolved_ctx,
                session_token=session_token,
            )
        else:
            res = mod.handle(method, path, parsed, body, conn, lang, ctx=resolved_ctx)
        if res is not None:
            return res
    return None
