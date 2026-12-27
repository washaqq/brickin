"""Platform administration repository: overview, users, warehouses, and SQLite backup/restore."""

from __future__ import annotations

import datetime
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

import i18n
from backend.db_core import init_db
from backend.http_utils import MAX_BACKUP_BYTES, PayloadTooLargeError
from backend.repos.auth_rbac import (
    RequestContext,
    _parse_iso_utc,
    _public_user,
    _validate_email,
    _validate_password,
    delete_warehouse,
    get_auth_status_row,
    hash_password,
    register_user,
)
from backend.repos.settings_lookups import get_default_language

_SQLITE_MAGIC = b"SQLite format 3\x00"
_REQUIRED_BACKUP_TABLES = frozenset({"warehouses", "parts", "sets", "app_settings"})

_ADMIN_WAREHOUSE_SELECT = """
SELECT
    w.id,
    w.name,
    w.slug,
    COALESCE(w.description, '') AS description,
    w.owner_user_id,
    COALESCE(u.username, '') AS owner_username,
    COALESCE(u.display_name, '') AS owner_display_name,
    w.created_at,
    (SELECT COUNT(*) FROM warehouse_members wm WHERE wm.warehouse_id = w.id) AS members_count,
    (SELECT COUNT(*) FROM parts p WHERE p.warehouse_id = w.id) AS parts_count,
    (SELECT COUNT(*) FROM sets s WHERE s.warehouse_id = w.id) AS sets_count,
    (SELECT COUNT(*) FROM missing_parts m WHERE m.warehouse_id = w.id) AS missing_count
FROM warehouses w
LEFT JOIN users u ON u.id = w.owner_user_id
"""


def _count_active_sessions(
    conn: sqlite3.Connection,
    user_id: int,
    now_utc: datetime.datetime | None = None,
) -> int:
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    rows = conn.execute(
        "SELECT expires_at FROM sessions WHERE user_id = ?",
        (int(user_id),),
    ).fetchall()
    count = 0
    for r in rows:
        exp_dt = _parse_iso_utc(r["expires_at"])
        if exp_dt is not None and exp_dt > now:
            count += 1
    return count


def _format_admin_user(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    out = _public_user(row)
    uid = out["id"]
    wh_count = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT id FROM warehouses WHERE owner_user_id = ?
                UNION
                SELECT warehouse_id FROM warehouse_members WHERE user_id = ?
            )
            """,
            (uid, uid),
        ).fetchone()[0]
        or 0
    )
    out["warehouses_count"] = wh_count
    out["active_sessions_count"] = _count_active_sessions(conn, uid, now_utc=now_utc)
    return out


def _format_admin_warehouse(row: sqlite3.Row) -> dict[str, Any]:
    owner_uid = row["owner_user_id"]
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "slug": str(row["slug"]),
        "description": str(row["description"] or ""),
        "owner_user_id": int(owner_uid) if owner_uid is not None else None,
        "owner_username": str(row["owner_username"] or ""),
        "owner_display_name": str(row["owner_display_name"] or ""),
        "members_count": int(row["members_count"] or 0),
        "parts_count": int(row["parts_count"] or 0),
        "sets_count": int(row["sets_count"] or 0),
        "missing_count": int(row["missing_count"] or 0),
        "created_at": str(row["created_at"]),
    }


def _count_active_platform_admins(conn: sqlite3.Connection) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM users WHERE is_active = 1 AND is_platform_admin = 1"
        ).fetchone()[0]
        or 0
    )


def get_admin_overview(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return global system metrics and configuration flags for the admin panel."""
    auth_status = get_auth_status_row(conn)
    page_count = int(conn.execute("PRAGMA page_count").fetchone()[0] or 0)
    page_size = int(conn.execute("PRAGMA page_size").fetchone()[0] or 0)

    return {
        "users_total": int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] or 0),
        "users_active": int(
            conn.execute("SELECT COUNT(*) FROM users WHERE is_active = 1").fetchone()[0] or 0
        ),
        "admins_count": _count_active_platform_admins(conn),
        "warehouses_count": int(conn.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0] or 0),
        "parts_count": int(conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0] or 0),
        "sets_count": int(conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0] or 0),
        "missing_count": int(conn.execute("SELECT COUNT(*) FROM missing_parts").fetchone()[0] or 0),
        "photos_count": int(conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0] or 0),
        "manuals_count": int(conn.execute("SELECT COUNT(*) FROM manuals").fetchone()[0] or 0),
        "db_size_bytes": page_count * page_size,
        "auth_mode": auth_status["auth_mode"],
        "allow_public_registration": auth_status["allow_public_registration"],
        "default_language": get_default_language(conn),
    }


def list_admin_users(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """List all user accounts ordered by id with warehouse and session counts."""
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    return [_format_admin_user(conn, r, now_utc=now_utc) for r in rows]


def admin_create_user(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    username: str,
    password: str,
    display_name: str = "",
    email: str = "",
    is_platform_admin: bool = False,
    warehouse_name: str = "",
    create_warehouse_for_user: bool = True,
    lang: str = "en",
) -> dict[str, Any]:
    """Create a user account as platform admin, bypassing public registration restriction."""
    _ = ctx
    _, created_user, _ = register_user(
        conn,
        username,
        password,
        display_name=display_name,
        email=email,
        lang=lang,
        create_session=False,
        allow_bypass_public=True,
        warehouse_name=warehouse_name,
        create_warehouse_for_user=create_warehouse_for_user,
    )
    uid = int(created_user["id"])
    if bool(is_platform_admin):
        conn.execute(
            "UPDATE users SET is_platform_admin = 1 WHERE id = ?",
            (uid,),
        )
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return _format_admin_user(conn, row)


def admin_update_user(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    user_id: int,
    display_name: str | None = None,
    email: str | None = None,
    is_active: bool | None = None,
    is_platform_admin: bool | None = None,
    new_password: str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Update a user's profile, status, admin flag, or password with self/last-admin guards."""
    uid = int(user_id)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if row is None:
        raise LookupError(i18n.t("errors.user_not_found", lang))

    acting_uid = int(ctx.user["id"]) if ctx.user and ctx.user.get("id") is not None else None
    if acting_uid is not None and acting_uid == uid:
        if is_active is False or is_platform_admin is False:
            raise ValueError(i18n.t("errors.cannot_modify_self_admin", lang))

    curr_active = bool(row["is_active"])
    curr_admin = bool(row["is_platform_admin"])
    next_active = curr_active if is_active is None else bool(is_active)
    next_admin = curr_admin if is_platform_admin is None else bool(is_platform_admin)

    if curr_active and curr_admin and (not next_active or not next_admin):
        if _count_active_platform_admins(conn) <= 1:
            raise ValueError(i18n.t("errors.cannot_remove_last_admin", lang))

    next_display = (
        str(display_name).strip()[:80] or str(row["username"])
        if display_name is not None
        else str(row["display_name"] or "")
    )
    next_email = (
        _validate_email(email, lang=lang)
        if email is not None
        else str(row["email"] or "")
    )
    next_hash = str(row["password_hash"])
    password_changed = False
    if new_password is not None and str(new_password) != "":
        _validate_password(new_password, lang=lang)
        next_hash = hash_password(new_password)
        password_changed = True

    conn.execute(
        """
        UPDATE users
        SET display_name = ?, email = ?, is_active = ?, is_platform_admin = ?, password_hash = ?
        WHERE id = ?
        """,
        (next_display, next_email, int(next_active), int(next_admin), next_hash, uid),
    )

    if not next_active or password_changed:
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))

    updated = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return _format_admin_user(conn, updated)


def admin_delete_user(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    user_id: int,
    lang: str = "en",
) -> dict[str, Any]:
    """Delete a user account and reassign any owned warehouses to the acting admin."""
    uid = int(user_id)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if row is None:
        raise LookupError(i18n.t("errors.user_not_found", lang))

    acting_uid = int(ctx.user["id"]) if ctx.user and ctx.user.get("id") is not None else None
    if acting_uid is not None and acting_uid == uid:
        raise ValueError(i18n.t("errors.cannot_delete_self", lang))

    if bool(row["is_active"]) and bool(row["is_platform_admin"]):
        if _count_active_platform_admins(conn) <= 1:
            raise ValueError(i18n.t("errors.cannot_remove_last_admin", lang))

    owned_rows = conn.execute(
        "SELECT id FROM warehouses WHERE owner_user_id = ?",
        (uid,),
    ).fetchall()
    reassigned_count = len(owned_rows)
    if reassigned_count > 0:
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            "UPDATE warehouses SET owner_user_id = ? WHERE owner_user_id = ?",
            (acting_uid, uid),
        )
        if acting_uid is not None:
            for wh_row in owned_rows:
                conn.execute(
                    """
                    INSERT INTO warehouse_members (warehouse_id, user_id, role, created_at)
                    VALUES (?, ?, 'owner', ?)
                    ON CONFLICT(warehouse_id, user_id) DO UPDATE SET role = 'owner'
                    """,
                    (int(wh_row["id"]), acting_uid, now_iso),
                )

    conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
    conn.execute("DELETE FROM warehouse_members WHERE user_id = ?", (uid,))
    conn.execute("DELETE FROM users WHERE id = ?", (uid,))
    return {"deleted": uid, "reassigned_warehouses": reassigned_count}


def list_admin_warehouses(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """List all warehouses with owner info and record counts."""
    rows = conn.execute(f"{_ADMIN_WAREHOUSE_SELECT} ORDER BY w.id ASC").fetchall()
    return [_format_admin_warehouse(r) for r in rows]


def admin_update_warehouse(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    name: str | None = None,
    description: str | None = None,
    owner_user_id: int | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Update warehouse metadata or transfer ownership as platform admin."""
    _ = ctx
    wid = int(warehouse_id)
    wh_row = conn.execute("SELECT * FROM warehouses WHERE id = ?", (wid,)).fetchone()
    if wh_row is None:
        raise LookupError(i18n.t("errors.warehouse_not_found", lang))

    if name is not None:
        next_name = str(name).strip()[:80]
        if not next_name:
            raise ValueError(i18n.t("errors.warehouse_name_required", lang))
    else:
        next_name = str(wh_row["name"])

    next_desc = (
        str(description).strip()[:400]
        if description is not None
        else str(wh_row["description"] or "")
    )

    next_owner_uid = wh_row["owner_user_id"]
    target_uid: int | None = None
    if owner_user_id is not None:
        target_uid = int(owner_user_id)
        target_user = conn.execute(
            "SELECT id, is_active FROM users WHERE id = ?",
            (target_uid,),
        ).fetchone()
        if target_user is None:
            raise LookupError(i18n.t("errors.user_not_found", lang))
        if not bool(target_user["is_active"]):
            raise ValueError(i18n.t("errors.target_user_inactive", lang))
        next_owner_uid = target_uid

    conn.execute(
        "UPDATE warehouses SET name = ?, description = ?, owner_user_id = ? WHERE id = ?",
        (next_name, next_desc, next_owner_uid, wid),
    )

    if target_uid is not None:
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO warehouse_members (warehouse_id, user_id, role, created_at)
            VALUES (?, ?, 'owner', ?)
            ON CONFLICT(warehouse_id, user_id) DO UPDATE SET role = 'owner'
            """,
            (wid, target_uid, now_iso),
        )

    updated = conn.execute(
        f"{_ADMIN_WAREHOUSE_SELECT} WHERE w.id = ?",
        (wid,),
    ).fetchone()
    return _format_admin_warehouse(updated)


def admin_delete_warehouse(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    lang: str = "en",
) -> dict[str, Any]:
    """Delete a warehouse using canonical cascade cleanup (cannot delete last warehouse)."""
    wid = int(warehouse_id)
    wh_row = conn.execute("SELECT id FROM warehouses WHERE id = ?", (wid,)).fetchone()
    if wh_row is None:
        raise LookupError(i18n.t("errors.warehouse_not_found", lang))

    total_wh = int(conn.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0] or 0)
    if total_wh <= 1:
        raise ValueError(i18n.t("errors.warehouse_cannot_delete_last", lang))

    next_wid = delete_warehouse(conn, ctx, wid, lang=lang)
    return {"deleted": wid, "active_warehouse_id": int(next_wid or 0)}


def _backup_with_deadline(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    timeout_sec: float = 15.0,
) -> None:
    """Copy a SQLite database online with a bounded monotonic deadline."""
    deadline = time.monotonic() + timeout_sec

    def _progress(_status: int, _remaining: int, _total: int) -> None:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"SQLite backup exceeded {timeout_sec:.0f}s deadline")

    src.backup(dst, pages=100, sleep=0.05, progress=_progress)


def create_sqlite_backup_bytes(conn: sqlite3.Connection) -> bytes:
    """Create a consistent online SQLite backup snapshot using sqlite3.Connection.backup()."""
    if conn.in_transaction:
        conn.commit()
    with tempfile.TemporaryDirectory() as tmpdir:
        backup_path = Path(tmpdir) / "backup.db"
        dst_conn = sqlite3.connect(str(backup_path))
        try:
            _backup_with_deadline(conn, dst_conn, timeout_sec=15.0)
            dst_conn.commit()
        finally:
            dst_conn.close()
        return backup_path.read_bytes()


def restore_sqlite_backup_bytes(
    conn: sqlite3.Connection,
    raw_bytes: bytes,
    lang: str = "en",
) -> dict[str, Any]:
    """Validate and atomically restore a SQLite backup into the live connection."""
    if not raw_bytes or not isinstance(raw_bytes, (bytes, bytearray)):
        raise ValueError(i18n.t("errors.invalid_backup_file", lang))
    data = bytes(raw_bytes)
    if len(data) > MAX_BACKUP_BYTES:
        raise PayloadTooLargeError(i18n.t("errors.backup_too_large", lang))
    if len(data) < 16 or data[:16] != _SQLITE_MAGIC:
        raise ValueError(i18n.t("errors.invalid_backup_file", lang))

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / "restore.db"
        tmp_path.write_bytes(data)
        src_conn = sqlite3.connect(str(tmp_path))
        src_conn.row_factory = sqlite3.Row
        try:
            try:
                src_conn.execute("PRAGMA trusted_schema = OFF")
                unsafe_row = src_conn.execute(
                    """
                    SELECT type, name FROM sqlite_master
                    WHERE type IN ('trigger', 'view')
                       OR UPPER(COALESCE(sql, '')) LIKE '%VIRTUAL TABLE%'
                    LIMIT 1
                    """
                ).fetchone()
                if unsafe_row is not None:
                    raise ValueError(i18n.t("errors.backup_corrupt", lang))

                integrity_rows = src_conn.execute("PRAGMA integrity_check").fetchall()
                if (
                    len(integrity_rows) != 1
                    or str(integrity_rows[0][0] or "").strip().lower() != "ok"
                ):
                    raise ValueError(i18n.t("errors.backup_corrupt", lang))

                table_rows = src_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
                table_names = {str(r[0]) for r in table_rows}
            except sqlite3.DatabaseError as exc:
                raise ValueError(i18n.t("errors.backup_corrupt", lang)) from exc

            if not _REQUIRED_BACKUP_TABLES.issubset(table_names):
                raise ValueError(i18n.t("errors.backup_missing_tables", lang))

            try:
                init_db(src_conn)
                src_conn.commit()
                src_conn.execute("PRAGMA journal_mode = DELETE")
                src_conn.commit()
            except sqlite3.DatabaseError as exc:
                raise ValueError(i18n.t("errors.backup_corrupt", lang)) from exc

            if conn.in_transaction:
                conn.commit()
            _backup_with_deadline(src_conn, conn, timeout_sec=15.0)
            conn.row_factory = sqlite3.Row
            conn.commit()
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.DatabaseError:
                pass
        finally:
            src_conn.close()

    return get_admin_overview(conn)
