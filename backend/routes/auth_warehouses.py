"""Authentication, session, warehouse management, member, and RBAC routes."""

from __future__ import annotations

import sqlite3
import urllib.parse
from http import HTTPStatus
from typing import Any

import db
import i18n
from backend.http_utils import ForbiddenError, RouteResult, _clean_int, json_result
from backend.repos import auth_rbac

_COOKIE_MAX_AGE = db.SESSION_TTL_DAYS * 86400


def require_ctx_access(ctx: db.RequestContext, lang: str) -> None:
    """Require an authenticated session and active warehouse when auth_mode == 'auth'."""
    if ctx.auth_mode == "auth":
        db.require_auth(ctx, lang=lang)
        if ctx.warehouse_id <= 0:
            raise ForbiddenError(i18n.t("errors.warehouse_access_denied", lang))


def _session_cookie(token: str, secure: bool = False) -> str:
    cookie = f"{db.SESSION_COOKIE_NAME}={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={_COOKIE_MAX_AGE}"
    return f"{cookie}; Secure" if secure else cookie


def _clear_session_cookie(secure: bool = False) -> str:
    cookie = f"{db.SESSION_COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
    return f"{cookie}; Secure" if secure else cookie


def _warehouse_cookie(warehouse_id: int) -> str:
    return f"{db.WAREHOUSE_COOKIE_NAME}={int(warehouse_id)}; SameSite=Lax; Path=/; Max-Age={_COOKIE_MAX_AGE}"


def _clear_warehouse_cookie() -> str:
    return f"{db.WAREHOUSE_COOKIE_NAME}=; SameSite=Lax; Path=/; Max-Age=0"


def _auth_cookies(raw_token: str | None, warehouse_id: int, secure: bool = False) -> list[str]:
    cookies: list[str] = []
    if raw_token:
        cookies.append(_session_cookie(raw_token, secure=secure))
    if warehouse_id > 0:
        cookies.append(_warehouse_cookie(warehouse_id))
    else:
        cookies.append(_clear_warehouse_cookie())
    return cookies


def handle(
    method: str,
    path: str,
    parsed: urllib.parse.ParseResult,
    body: dict[str, Any],
    conn: sqlite3.Connection,
    lang: str,
    ctx: db.RequestContext | None = None,
    session_token: str | None = None,
) -> RouteResult | None:
    resolved_ctx = ctx if ctx is not None else db.resolve_request_context(conn)

    if method == "GET" and path == "/api/auth/status":
        return json_result(HTTPStatus.OK, db.auth_context_payload(resolved_ctx))

    if method == "GET" and path == "/api/auth/me":
        if resolved_ctx.auth_mode == "auth":
            db.require_auth(resolved_ctx, lang=lang)
        return json_result(HTTPStatus.OK, db.auth_context_payload(resolved_ctx))

    if method == "POST" and path == "/api/auth/setup-local":
        db.setup_local_mode(conn, lang=lang)
        new_ctx = db.resolve_request_context(conn, session_token=session_token)
        return json_result(HTTPStatus.OK, db.auth_context_payload(new_ctx))

    if method == "POST" and path == "/api/auth/register":
        is_admin = bool(
            resolved_ctx.authenticated
            and resolved_ctx.user
            and resolved_ctx.user.get("is_platform_admin")
        )
        raw_token, _, new_ctx = db.register_user(
            conn,
            body.get("username") or "",
            body.get("password") or "",
            display_name=body.get("display_name") or "",
            email=body.get("email") or "",
            lang=lang,
            create_session=True,
            warehouse_name=body.get("warehouse_name") or "",
            allow_local_upgrade=bool(resolved_ctx.is_loopback or is_admin),
        )
        cookies = _auth_cookies(
            raw_token, new_ctx.warehouse_id, secure=resolved_ctx.is_secure
        )
        return json_result(
            HTTPStatus.CREATED,
            db.auth_context_payload(new_ctx),
            extra_headers={"Set-Cookie": cookies},
        )

    if method == "POST" and path == "/api/auth/login":
        raw_token, _, new_ctx = db.login_user(
            conn,
            body.get("username") or "",
            body.get("password") or "",
            lang=lang,
        )
        cookies = _auth_cookies(
            raw_token, new_ctx.warehouse_id, secure=resolved_ctx.is_secure
        )
        return json_result(
            HTTPStatus.OK,
            db.auth_context_payload(new_ctx),
            extra_headers={"Set-Cookie": cookies},
        )

    if method == "POST" and path == "/api/auth/logout":
        db.logout_session(conn, session_token)
        new_ctx = db.resolve_request_context(conn)
        return json_result(
            HTTPStatus.OK,
            db.auth_context_payload(new_ctx),
            extra_headers={
                "Set-Cookie": [
                    _clear_session_cookie(secure=resolved_ctx.is_secure),
                    _clear_warehouse_cookie(),
                ]
            },
        )

    if method == "PUT" and path == "/api/auth/profile":
        db.require_auth(resolved_ctx, lang=lang)
        assert resolved_ctx.user is not None
        pw_changing = body.get("new_password") is not None and body.get("new_password") != ""
        db.update_profile(
            conn,
            resolved_ctx.user["id"],
            display_name=body.get("display_name") if "display_name" in body else None,
            email=body.get("email") if "email" in body else None,
            current_password=body.get("current_password"),
            new_password=body.get("new_password"),
            lang=lang,
        )
        wh_cookie = str(resolved_ctx.warehouse_id) if resolved_ctx.warehouse_id > 0 else None
        active_token = session_token
        extra_headers: dict[str, str | list[str]] | None = None
        if pw_changing:
            active_token = auth_rbac.create_user_session(
                conn, resolved_ctx.user["id"], resolved_ctx.warehouse_id
            )
            extra_headers = {
                "Set-Cookie": _auth_cookies(
                    active_token,
                    resolved_ctx.warehouse_id,
                    secure=resolved_ctx.is_secure,
                )
            }
        new_ctx = db.resolve_request_context(
            conn, session_token=active_token, warehouse_cookie=wh_cookie
        )
        return json_result(
            HTTPStatus.OK,
            db.auth_context_payload(new_ctx),
            extra_headers=extra_headers,
        )

    if path == "/api/warehouses":
        if method == "GET":
            if resolved_ctx.auth_mode == "auth":
                db.require_auth(resolved_ctx, lang=lang)
            return json_result(
                HTTPStatus.OK,
                {
                    "items": resolved_ctx.warehouses,
                    "warehouse_id": resolved_ctx.warehouse_id,
                },
            )
        if method == "POST":
            created = db.create_warehouse(
                conn,
                resolved_ctx,
                body.get("name") or "",
                description=body.get("description") or "",
                lang=lang,
            )
            return json_result(HTTPStatus.CREATED, created)
        return None

    if not path.startswith("/api/warehouses/"):
        return None

    rel = path[len("/api/warehouses/") :].strip("/")
    segs = [s for s in rel.split("/") if s]
    if not segs:
        return None

    if len(segs) == 1:
        wid = _clean_int(segs[0], lang=lang)
        assert wid is not None
        if method == "PUT":
            updated = db.update_warehouse(
                conn,
                resolved_ctx,
                wid,
                name=body.get("name") if "name" in body else None,
                description=body.get("description") if "description" in body else None,
                lang=lang,
            )
            return json_result(HTTPStatus.OK, updated)
        if method == "DELETE":
            fallback_wid = db.delete_warehouse(conn, resolved_ctx, wid, lang=lang)
            extra_headers: dict[str, str | list[str]] | None = None
            if resolved_ctx.warehouse_id == wid:
                cookie_val = (
                    _warehouse_cookie(fallback_wid)
                    if fallback_wid > 0
                    else _clear_warehouse_cookie()
                )
                extra_headers = {"Set-Cookie": cookie_val}
            return json_result(
                HTTPStatus.OK,
                {"deleted": wid, "warehouse_id": fallback_wid},
                extra_headers=extra_headers,
            )
        return None

    if len(segs) == 2 and segs[1] == "switch" and method == "POST":
        wid = _clean_int(segs[0], lang=lang)
        assert wid is not None
        new_ctx = db.switch_warehouse(
            conn,
            resolved_ctx,
            wid,
            session_token=session_token,
            lang=lang,
        )
        cookie_val = (
            _warehouse_cookie(new_ctx.warehouse_id)
            if new_ctx.warehouse_id > 0
            else _clear_warehouse_cookie()
        )
        return json_result(
            HTTPStatus.OK,
            db.auth_context_payload(new_ctx),
            extra_headers={"Set-Cookie": cookie_val},
        )

    if len(segs) == 2 and segs[1] == "members":
        wid = _clean_int(segs[0], lang=lang)
        assert wid is not None
        if method == "GET":
            items = db.list_warehouse_members(conn, resolved_ctx, wid, lang=lang)
            return json_result(HTTPStatus.OK, {"items": items})
        if method == "POST":
            member = db.add_or_create_warehouse_member(
                conn,
                resolved_ctx,
                wid,
                body.get("username") or "",
                role=body.get("role") or "viewer",
                password=body.get("password") or "",
                display_name=body.get("display_name") or "",
                email=body.get("email") or "",
                lang=lang,
            )
            return json_result(HTTPStatus.CREATED, member)
        return None

    if len(segs) == 3 and segs[1] == "members":
        wid = _clean_int(segs[0], lang=lang)
        uid = _clean_int(segs[2], lang=lang)
        assert wid is not None and uid is not None
        if method == "PUT":
            updated = db.update_warehouse_member_role(
                conn, resolved_ctx, wid, uid, body.get("role") or "", lang=lang
            )
            return json_result(HTTPStatus.OK, updated)
        if method == "DELETE":
            db.remove_warehouse_member(conn, resolved_ctx, wid, uid, lang=lang)
            return json_result(HTTPStatus.OK, {"deleted": uid})
        return None

    if len(segs) == 2 and segs[1] == "permissions":
        wid = _clean_int(segs[0], lang=lang)
        assert wid is not None
        if method == "GET":
            db.list_warehouse_members(conn, resolved_ctx, wid, lang=lang)
            row = conn.execute(
                "SELECT visibility_matrix_json FROM warehouses WHERE id = ?",
                (wid,),
            ).fetchone()
            matrix = db.normalize_visibility_matrix(
                row["visibility_matrix_json"] if row else "{}"
            )
            return json_result(
                HTTPStatus.OK,
                {"warehouse_id": wid, "visibility_matrix": matrix},
            )
        if method == "PUT":
            matrix_updates = body["visibility_matrix"] if "visibility_matrix" in body else body
            updated = db.update_warehouse_permissions(
                conn, resolved_ctx, wid, matrix_updates, lang=lang
            )
            return json_result(
                HTTPStatus.OK,
                {"warehouse_id": wid, "visibility_matrix": updated},
            )
        return None

    return None
