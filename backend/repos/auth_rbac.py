"""Authentication, session management, multi-warehouse scoping, and RBAC helpers."""

from __future__ import annotations

from dataclasses import dataclass
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from typing import Any

import i18n
from backend.db_core import (
    DEFAULT_VISIBILITY_MATRIX,
    DEFAULT_WAREHOUSE_ID,
    RBAC_FEATURES,
    VALID_WAREHOUSE_ROLES,
    ensure_default_lookups,
    immediate_transaction,
)
from backend.http_utils import AuthRequiredError, ForbiddenError

SESSION_COOKIE_NAME = "app_session"
WAREHOUSE_COOKIE_NAME = "app_warehouse"
SESSION_TTL_DAYS = 30
MAX_PASSWORD_LENGTH = 128

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,40}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SLUG_TRANS = str.maketrans(
    {
        "ç": "c",
        "Ç": "c",
        "ğ": "g",
        "Ğ": "g",
        "ı": "i",
        "İ": "i",
        "ö": "o",
        "Ö": "o",
        "ş": "s",
        "Ş": "s",
        "ü": "u",
        "Ü": "u",
    }
)


@dataclass
class RequestContext:
    """Resolved authentication, active warehouse, and RBAC permissions for a request."""

    auth_mode: str
    needs_setup: bool
    authenticated: bool
    allow_public_registration: bool
    user: dict[str, Any] | None
    warehouse_id: int
    warehouse: dict[str, Any] | None
    role: str | None
    permissions: dict[str, bool]
    warehouses: list[dict[str, Any]]
    is_loopback: bool = False
    is_secure: bool = False


def hash_password(password: str) -> str:
    """Hash a password using scrypt with a random 16-byte salt."""
    salt = os.urandom(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt$16384$8$1${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash in constant time."""
    if not stored_hash or not isinstance(stored_hash, str) or not isinstance(password, str):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except ValueError:
        return False
    if n <= 1 or r <= 0 or p <= 0 or not salt or not expected:
        return False
    try:
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(derived, expected)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _parse_iso_utc(raw: str | None) -> datetime.datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _parse_positive_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return val if val > 0 else None


def _slugify_warehouse_name(conn: sqlite3.Connection, name: str) -> str:
    ascii_text = str(name or "").translate(_SLUG_TRANS).lower()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")[:48].strip("-") or "warehouse"
    candidate = base
    suffix = 2
    while conn.execute("SELECT 1 FROM warehouses WHERE slug = ?", (candidate,)).fetchone():
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def _validate_username(username: Any, lang: str = "en") -> str:
    clean = str(username or "").strip()
    if not _USERNAME_RE.match(clean):
        raise ValueError(i18n.t("errors.invalid_username", lang))
    return clean.lower()


def _validate_password(password: Any, lang: str = "en") -> str:
    if not isinstance(password, str) or len(password) < 6:
        raise ValueError(i18n.t("errors.password_too_short", lang))
    if len(password) > MAX_PASSWORD_LENGTH:
        msg = (
            f"Parola en fazla {MAX_PASSWORD_LENGTH} karakter olabilir."
            if str(lang).lower().startswith("tr")
            else f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
        )
        raise ValueError(msg)
    return password


def _validate_email(email: Any, lang: str = "en") -> str:
    clean = str(email or "").strip()[:160]
    if clean and not _EMAIL_RE.match(clean):
        raise ValueError(i18n.t("errors.invalid_email", lang))
    return clean


def _validate_role(role: Any, lang: str = "en") -> str:
    clean = str(role or "").strip().lower()
    if clean not in VALID_WAREHOUSE_ROLES:
        raise ValueError(i18n.t("errors.invalid_role", lang))
    return clean


def normalize_visibility_matrix(raw_json: Any) -> dict[str, dict[str, bool]]:
    """Normalize a warehouse RBAC visibility matrix while forcing owner features all True."""
    parsed = raw_json
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json or "{}")
        except json.JSONDecodeError:
            parsed = {}
    matrix: dict[str, dict[str, bool]] = {
        role: dict(perms) for role, perms in DEFAULT_VISIBILITY_MATRIX.items()
    }
    if isinstance(parsed, dict):
        for role in ("editor", "viewer"):
            role_map = parsed.get(role)
            if isinstance(role_map, dict):
                for feat in RBAC_FEATURES:
                    if feat in role_map:
                        matrix[role][feat] = bool(role_map[feat])
    matrix["owner"] = {feat: True for feat in RBAC_FEATURES}
    return matrix


def _public_user(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "display_name": str(row["display_name"] or ""),
        "email": str(row["email"] or ""),
        "is_platform_admin": bool(row["is_platform_admin"]),
        "is_active": bool(row["is_active"]),
        "created_at": str(row["created_at"]),
    }


def _warehouse_dict(
    row: sqlite3.Row,
    role: str | None = None,
) -> dict[str, Any]:
    matrix = normalize_visibility_matrix(row["visibility_matrix_json"])
    owner_uid = row["owner_user_id"]
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "slug": str(row["slug"]),
        "description": str(row["description"] or ""),
        "owner_user_id": int(owner_uid) if owner_uid is not None else None,
        "visibility_matrix": matrix,
        "created_at": str(row["created_at"]),
    }
    if role is not None:
        out["role"] = role
    return out


def get_auth_status_row(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return global authentication bootstrap status derived from users and app_settings."""
    users_count = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] or 0)
    mode_row = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'auth_mode'"
    ).fetchone()
    raw_mode = str(mode_row["value"]).strip() if mode_row else ""
    if raw_mode not in ("", "local", "auth"):
        raw_mode = ""
    auth_mode = "auth" if users_count >= 1 else ("local" if raw_mode == "local" else "")
    needs_setup = users_count == 0 and auth_mode == ""

    reg_row = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'allow_public_registration'"
    ).fetchone()
    allow_public_registration = (
        False if reg_row is None else str(reg_row["value"]).strip().lower() == "true"
    )
    return {
        "users_count": users_count,
        "auth_mode": auth_mode,
        "needs_setup": needs_setup,
        "allow_public_registration": allow_public_registration,
    }


def _effective_warehouse_role(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    wh_row: sqlite3.Row,
) -> str | None:
    uid = int(user["id"])
    owner_uid = wh_row["owner_user_id"]
    if owner_uid is not None and int(owner_uid) == uid:
        return "owner"
    member_row = conn.execute(
        "SELECT role FROM warehouse_members WHERE warehouse_id = ? AND user_id = ?",
        (int(wh_row["id"]), uid),
    ).fetchone()
    if member_row is not None:
        return str(member_row["role"])
    if user.get("is_platform_admin"):
        return "owner"
    return None


def _accessible_warehouses_for_user(
    conn: sqlite3.Connection, user: dict[str, Any]
) -> list[dict[str, Any]]:
    uid = int(user["id"])
    is_admin = bool(user.get("is_platform_admin"))
    member_roles = {
        int(r["warehouse_id"]): str(r["role"])
        for r in conn.execute(
            "SELECT warehouse_id, role FROM warehouse_members WHERE user_id = ?",
            (uid,),
        ).fetchall()
    }
    rows = conn.execute("SELECT * FROM warehouses ORDER BY id ASC").fetchall()
    accessible: list[dict[str, Any]] = []
    for row in rows:
        wid = int(row["id"])
        owner_uid = row["owner_user_id"]
        if owner_uid is not None and int(owner_uid) == uid:
            role = "owner"
        elif wid in member_roles:
            role = member_roles[wid]
        elif is_admin:
            role = "owner"
        else:
            continue
        accessible.append(_warehouse_dict(row, role=role))
    return accessible


def _first_accessible_warehouse_id(
    conn: sqlite3.Connection, user_id: int, exclude_id: int | None = None
) -> int | None:
    u_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not u_row:
        return None
    accessible = _accessible_warehouses_for_user(conn, _public_user(u_row))
    candidates = [w for w in accessible if w["id"] != exclude_id]
    if not candidates:
        return None
    for w in candidates:
        if w["id"] == DEFAULT_WAREHOUSE_ID:
            return DEFAULT_WAREHOUSE_ID
    return int(candidates[0]["id"])


def resolve_request_context(
    conn: sqlite3.Connection,
    session_token: str | None = None,
    warehouse_cookie: str | None = None,
) -> RequestContext:
    """Resolve user session, active warehouse, role, and RBAC permissions."""
    status = get_auth_status_row(conn)
    cookie_wid = _parse_positive_int(warehouse_cookie)

    if status["auth_mode"] != "auth":
        wh_rows = conn.execute("SELECT * FROM warehouses ORDER BY id ASC").fetchall()
        warehouses = [_warehouse_dict(r, role="owner") for r in wh_rows]
        by_id = {w["id"]: w for w in warehouses}
        active_wh: dict[str, Any] | None = None
        if cookie_wid and cookie_wid in by_id:
            active_wh = by_id[cookie_wid]
        elif DEFAULT_WAREHOUSE_ID in by_id:
            active_wh = by_id[DEFAULT_WAREHOUSE_ID]
        elif warehouses:
            active_wh = warehouses[0]
        return RequestContext(
            auth_mode=status["auth_mode"],
            needs_setup=status["needs_setup"],
            authenticated=False,
            allow_public_registration=status["allow_public_registration"],
            user=None,
            warehouse_id=active_wh["id"] if active_wh else DEFAULT_WAREHOUSE_ID,
            warehouse=active_wh,
            role="owner",
            permissions={feat: True for feat in RBAC_FEATURES},
            warehouses=warehouses,
        )

    session_row: sqlite3.Row | None = None
    if session_token and isinstance(session_token, str):
        token_hash = _hash_token(session_token.strip())
        candidate = conn.execute(
            """
            SELECT s.token_hash, s.user_id, s.active_warehouse_id, s.expires_at,
                   u.id, u.username, u.display_name, u.email, u.is_platform_admin, u.is_active, u.created_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if candidate is not None and bool(candidate["is_active"]):
            exp_dt = _parse_iso_utc(candidate["expires_at"])
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            if exp_dt is not None and exp_dt > now_utc:
                session_row = candidate

    if session_row is None:
        return RequestContext(
            auth_mode="auth",
            needs_setup=False,
            authenticated=False,
            allow_public_registration=status["allow_public_registration"],
            user=None,
            warehouse_id=0,
            warehouse=None,
            role=None,
            permissions={feat: False for feat in RBAC_FEATURES},
            warehouses=[],
        )

    user = _public_user(session_row)
    warehouses = _accessible_warehouses_for_user(conn, user)
    by_id = {w["id"]: w for w in warehouses}

    session_wid = _parse_positive_int(session_row["active_warehouse_id"])
    active_wh = None
    if session_wid and session_wid in by_id:
        active_wh = by_id[session_wid]
    elif cookie_wid and cookie_wid in by_id:
        active_wh = by_id[cookie_wid]
    elif warehouses:
        active_wh = warehouses[0]

    if active_wh is not None:
        role = active_wh["role"]
        matrix = active_wh["visibility_matrix"]
        permissions = dict(matrix.get(role, {feat: False for feat in RBAC_FEATURES}))
        active_wid = active_wh["id"]
    else:
        role = None
        permissions = {feat: False for feat in RBAC_FEATURES}
        active_wid = 0

    return RequestContext(
        auth_mode="auth",
        needs_setup=False,
        authenticated=True,
        allow_public_registration=status["allow_public_registration"],
        user=user,
        warehouse_id=active_wid,
        warehouse=active_wh,
        role=role,
        permissions=permissions,
        warehouses=warehouses,
    )


def _create_session(conn: sqlite3.Connection, user_id: int, active_warehouse_id: int) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.datetime.now(datetime.timezone.utc)
    expires_at = (now + datetime.timedelta(days=SESSION_TTL_DAYS)).isoformat()
    conn.execute(
        """
        INSERT INTO sessions (token_hash, user_id, active_warehouse_id, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (_hash_token(raw_token), user_id, int(active_warehouse_id or 0), expires_at, now.isoformat()),
    )
    return raw_token


def create_user_session(
    conn: sqlite3.Connection, user_id: int, active_warehouse_id: int
) -> str:
    """Create and persist a new session token for an authenticated user."""
    return _create_session(conn, int(user_id), int(active_warehouse_id or 0))


def setup_local_mode(conn: sqlite3.Connection, lang: str = "en") -> dict[str, Any]:
    """Configure single-user local mode when no user accounts exist yet."""
    with immediate_transaction(conn):
        users_count = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] or 0)
        if users_count > 0:
            raise ValueError(i18n.t("errors.users_already_exist", lang))
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at) VALUES ('auth_mode', 'local', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (now_iso,),
        )
    return get_auth_status_row(conn)


def register_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    display_name: str = "",
    email: str = "",
    lang: str = "en",
    create_session: bool = True,
    allow_bypass_public: bool = False,
    warehouse_name: str = "",
    create_warehouse_for_user: bool = True,
    allow_local_upgrade: bool = True,
) -> tuple[str | None, dict[str, Any], RequestContext]:
    """Register a user account, promote first user as platform admin, and optionally start a session."""
    clean_username = _validate_username(username, lang=lang)
    _validate_password(password, lang=lang)
    clean_email = _validate_email(email, lang=lang)
    clean_display = str(display_name or "").strip()[:80] or clean_username

    with immediate_transaction(conn):
        status = get_auth_status_row(conn)
        users_count = int(status["users_count"])
        is_first_user = users_count == 0
        if is_first_user and status["auth_mode"] == "local" and not allow_local_upgrade:
            raise ForbiddenError(i18n.t("errors.forbidden", lang))
        if not is_first_user and not allow_bypass_public:
            if not status["allow_public_registration"]:
                raise ForbiddenError(i18n.t("errors.public_registration_disabled", lang))

        if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = ?", (clean_username,)).fetchone():
            raise ValueError(i18n.t("errors.username_taken", lang))

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        pw_hash = hash_password(password)
        is_admin = 1 if is_first_user else 0
        cur = conn.execute(
            """
            INSERT INTO users (username, display_name, email, password_hash, is_platform_admin, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (clean_username, clean_display, clean_email, pw_hash, is_admin, now_iso),
        )
        user_id = int(cur.lastrowid)

        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at) VALUES ('auth_mode', 'auth', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (now_iso,),
        )

        active_wid = 0
        if is_first_user:
            conn.execute(
                "UPDATE warehouses SET owner_user_id = ? WHERE id = ? AND owner_user_id IS NULL",
                (user_id, DEFAULT_WAREHOUSE_ID),
            )
            clean_wh_name = str(warehouse_name or "").strip()[:80]
            if clean_wh_name:
                conn.execute(
                    "UPDATE warehouses SET name = ? WHERE id = ?",
                    (clean_wh_name, DEFAULT_WAREHOUSE_ID),
                )
            conn.execute(
                """
                INSERT OR IGNORE INTO warehouse_members (warehouse_id, user_id, role, created_at)
                VALUES (?, ?, 'owner', ?)
                """,
                (DEFAULT_WAREHOUSE_ID, user_id, now_iso),
            )
            active_wid = DEFAULT_WAREHOUSE_ID
        elif create_warehouse_for_user:
            clean_wh_name = str(warehouse_name or "").strip()[:80]
            if not clean_wh_name:
                clean_wh_name = i18n.t("warehouses.defaultPersonalName", lang, name=clean_display)
            slug = _slugify_warehouse_name(conn, clean_wh_name)
            wh_cur = conn.execute(
                """
                INSERT INTO warehouses (name, slug, description, owner_user_id, visibility_matrix_json, created_at)
                VALUES (?, ?, '', ?, ?, ?)
                """,
                (clean_wh_name, slug, user_id, json.dumps(DEFAULT_VISIBILITY_MATRIX), now_iso),
            )
            active_wid = int(wh_cur.lastrowid)
            conn.execute(
                """
                INSERT OR IGNORE INTO warehouse_members (warehouse_id, user_id, role, created_at)
                VALUES (?, ?, 'owner', ?)
                """,
                (active_wid, user_id, now_iso),
            )
            ensure_default_lookups(conn, warehouse_id=active_wid)

        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        public_user = _public_user(user_row)
        raw_token: str | None = None
        if create_session:
            raw_token = _create_session(conn, user_id, active_wid)
    ctx = resolve_request_context(conn, session_token=raw_token)
    return raw_token, public_user, ctx


def login_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    lang: str = "en",
) -> tuple[str, dict[str, Any], RequestContext]:
    """Authenticate credentials and issue a new session token."""
    clean_username = str(username or "").strip().lower()
    if (
        not clean_username
        or not isinstance(password, str)
        or not password
        or len(password) > MAX_PASSWORD_LENGTH
    ):
        raise AuthRequiredError(i18n.t("errors.invalid_credentials", lang))

    row = conn.execute(
        "SELECT * FROM users WHERE LOWER(username) = ?", (clean_username,)
    ).fetchone()
    if row is None or not verify_password(password, str(row["password_hash"])):
        raise AuthRequiredError(i18n.t("errors.invalid_credentials", lang))
    if not bool(row["is_active"]):
        raise ForbiddenError(i18n.t("errors.account_disabled", lang))

    user_id = int(row["id"])
    default_wid = _first_accessible_warehouse_id(conn, user_id) or 0
    raw_token = _create_session(conn, user_id, default_wid)
    ctx = resolve_request_context(conn, session_token=raw_token)
    return raw_token, _public_user(row), ctx


def logout_session(conn: sqlite3.Connection, session_token: str | None) -> None:
    """Invalidate a session by token if present."""
    if session_token and isinstance(session_token, str):
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(session_token.strip()),))


def update_profile(
    conn: sqlite3.Connection,
    user_id: int,
    display_name: str | None = None,
    email: str | None = None,
    current_password: str | None = None,
    new_password: str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Update a user's display name, email, or password."""
    row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
    if row is None:
        raise AuthRequiredError(i18n.t("errors.auth_required", lang))

    next_display = (
        str(display_name).strip()[:80] or str(row["username"])
        if display_name is not None
        else str(row["display_name"])
    )
    next_email = _validate_email(email, lang=lang) if email is not None else str(row["email"] or "")
    next_hash = str(row["password_hash"])
    password_changed = False

    if new_password is not None and new_password != "":
        if not verify_password(str(current_password or ""), next_hash):
            raise ValueError(i18n.t("errors.current_password_incorrect", lang))
        _validate_password(new_password, lang=lang)
        next_hash = hash_password(new_password)
        password_changed = True

    conn.execute(
        """
        UPDATE users
        SET display_name = ?, email = ?, password_hash = ?
        WHERE id = ?
        """,
        (next_display, next_email, next_hash, int(user_id)),
    )
    if password_changed:
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))
    updated = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
    return _public_user(updated)


def _require_warehouse_row(
    conn: sqlite3.Connection, warehouse_id: int, lang: str = "en"
) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM warehouses WHERE id = ?", (int(warehouse_id),)).fetchone()
    if row is None:
        raise LookupError(i18n.t("errors.warehouse_not_found", lang))
    return row


def _require_warehouse_owner(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    lang: str = "en",
) -> sqlite3.Row:
    wh_row = _require_warehouse_row(conn, warehouse_id, lang=lang)
    if ctx.auth_mode != "auth":
        return wh_row
    require_auth(ctx, lang=lang)
    assert ctx.user is not None
    eff_role = _effective_warehouse_role(conn, ctx.user, wh_row)
    if eff_role is None:
        raise ForbiddenError(i18n.t("errors.warehouse_access_denied", lang))
    if eff_role != "owner":
        raise ForbiddenError(i18n.t("errors.forbidden", lang))
    return wh_row


def create_warehouse(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    name: str,
    description: str = "",
    lang: str = "en",
) -> dict[str, Any]:
    """Create a new warehouse with default lookups and RBAC visibility matrix."""
    if ctx.auth_mode == "auth":
        require_auth(ctx, lang=lang)
    clean_name = str(name or "").strip()[:80]
    if not clean_name:
        raise ValueError(i18n.t("errors.warehouse_name_required", lang))
    clean_desc = str(description or "").strip()[:400]
    slug = _slugify_warehouse_name(conn, clean_name)
    owner_uid = int(ctx.user["id"]) if ctx.user else None
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    cur = conn.execute(
        """
        INSERT INTO warehouses (name, slug, description, owner_user_id, visibility_matrix_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (clean_name, slug, clean_desc, owner_uid, json.dumps(DEFAULT_VISIBILITY_MATRIX), now_iso),
    )
    new_id = int(cur.lastrowid)
    if owner_uid is not None:
        conn.execute(
            """
            INSERT OR IGNORE INTO warehouse_members (warehouse_id, user_id, role, created_at)
            VALUES (?, ?, 'owner', ?)
            """,
            (new_id, owner_uid, now_iso),
        )
    ensure_default_lookups(conn, warehouse_id=new_id)
    row = _require_warehouse_row(conn, new_id, lang=lang)
    return _warehouse_dict(row, role="owner")


def update_warehouse(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    name: str | None = None,
    description: str | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Rename or update description of a warehouse (owner only)."""
    wh_row = _require_warehouse_owner(conn, ctx, warehouse_id, lang=lang)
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
    conn.execute(
        "UPDATE warehouses SET name = ?, description = ? WHERE id = ?",
        (next_name, next_desc, int(warehouse_id)),
    )
    updated = _require_warehouse_row(conn, warehouse_id, lang=lang)
    return _warehouse_dict(updated, role="owner")


def delete_warehouse(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    lang: str = "en",
) -> int:
    """Delete a warehouse and all scoped records (owner only; cannot delete last warehouse)."""
    wid = int(warehouse_id)
    _require_warehouse_owner(conn, ctx, wid, lang=lang)

    total_wh = int(conn.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0] or 0)
    if total_wh <= 1:
        raise ValueError(i18n.t("errors.warehouse_cannot_delete_last", lang))
    if ctx.auth_mode == "auth" and ctx.user and not ctx.user.get("is_platform_admin"):
        other_accessible = _first_accessible_warehouse_id(
            conn, int(ctx.user["id"]), exclude_id=wid
        )
        if not other_accessible:
            raise ValueError(i18n.t("errors.warehouse_cannot_delete_last", lang))

    affected_sessions = conn.execute(
        "SELECT token_hash, user_id FROM sessions WHERE active_warehouse_id = ?",
        (wid,),
    ).fetchall()

    conn.execute("DELETE FROM loans WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM inventory_removals WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM missing_parts WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM parts WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM sets WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM lookup_options WHERE warehouse_id = ?", (wid,))
    conn.execute(
        """
        DELETE FROM photos
        WHERE warehouse_id = ?
          AND id NOT IN (
              SELECT value FROM app_settings
              WHERE key = 'brand_logo_photo_id' AND value != ''
          )
        """,
        (wid,),
    )
    conn.execute("DELETE FROM manuals WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM warehouse_settings WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM warehouse_members WHERE warehouse_id = ?", (wid,))
    conn.execute("DELETE FROM warehouses WHERE id = ?", (wid,))

    for sess in affected_sessions:
        next_wid = _first_accessible_warehouse_id(conn, int(sess["user_id"])) or 0
        conn.execute(
            "UPDATE sessions SET active_warehouse_id = ? WHERE token_hash = ?",
            (next_wid, sess["token_hash"]),
        )

    if ctx.user:
        return _first_accessible_warehouse_id(conn, int(ctx.user["id"])) or 0
    row = conn.execute("SELECT id FROM warehouses ORDER BY id ASC LIMIT 1").fetchone()
    return int(row["id"]) if row else 0


def switch_warehouse(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    session_token: str | None = None,
    lang: str = "en",
) -> RequestContext:
    """Switch active warehouse after checking existence and user access."""
    wid = int(warehouse_id)
    wh_row = _require_warehouse_row(conn, wid, lang=lang)
    if ctx.auth_mode == "auth":
        require_auth(ctx, lang=lang)
        assert ctx.user is not None
        if _effective_warehouse_role(conn, ctx.user, wh_row) is None:
            raise ForbiddenError(i18n.t("errors.warehouse_access_denied", lang))
    if session_token and isinstance(session_token, str):
        conn.execute(
            "UPDATE sessions SET active_warehouse_id = ? WHERE token_hash = ?",
            (wid, _hash_token(session_token.strip())),
        )
    return resolve_request_context(
        conn, session_token=session_token, warehouse_cookie=str(wid)
    )


def _format_member_row(
    row: sqlite3.Row, owner_uid: int | None
) -> dict[str, Any]:
    uid = int(row["user_id"])
    is_owner = owner_uid is not None and uid == int(owner_uid)
    return {
        "user_id": uid,
        "username": str(row["username"]),
        "display_name": str(row["display_name"] or ""),
        "email": str(row["email"] or ""),
        "role": "owner" if is_owner else str(row["role"]),
        "is_owner": is_owner,
        "is_active": bool(row["is_active"]),
        "created_at": str(row["created_at"]),
    }


def list_warehouse_members(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    lang: str = "en",
) -> list[dict[str, Any]]:
    """List members of a warehouse (accessible to warehouse members and owners)."""
    wid = int(warehouse_id)
    wh_row = _require_warehouse_row(conn, wid, lang=lang)
    if ctx.auth_mode == "auth":
        require_auth(ctx, lang=lang)
        assert ctx.user is not None
        if _effective_warehouse_role(conn, ctx.user, wh_row) is None:
            raise ForbiddenError(i18n.t("errors.warehouse_access_denied", lang))

    owner_uid = wh_row["owner_user_id"]
    rows = conn.execute(
        """
        SELECT wm.user_id, wm.role, wm.created_at,
               u.username, u.display_name, u.email, u.is_active
        FROM warehouse_members wm
        JOIN users u ON u.id = wm.user_id
        WHERE wm.warehouse_id = ?
        ORDER BY CASE WHEN wm.user_id = ? THEN 0 ELSE 1 END, LOWER(u.username) ASC
        """,
        (wid, int(owner_uid) if owner_uid is not None else -1),
    ).fetchall()
    members = [_format_member_row(r, owner_uid) for r in rows]
    seen_ids = {m["user_id"] for m in members}
    if owner_uid is not None and int(owner_uid) not in seen_ids:
        owner_row = conn.execute(
            "SELECT id AS user_id, username, display_name, email, is_active, created_at FROM users WHERE id = ?",
            (int(owner_uid),),
        ).fetchone()
        if owner_row is not None:
            members.insert(
                0,
                {
                    "user_id": int(owner_row["user_id"]),
                    "username": str(owner_row["username"]),
                    "display_name": str(owner_row["display_name"] or ""),
                    "email": str(owner_row["email"] or ""),
                    "role": "owner",
                    "is_owner": True,
                    "is_active": bool(owner_row["is_active"]),
                    "created_at": str(owner_row["created_at"]),
                },
            )
    return members


def add_or_create_warehouse_member(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    username: str,
    role: str = "viewer",
    password: str = "",
    display_name: str = "",
    email: str = "",
    lang: str = "en",
) -> dict[str, Any]:
    """Add an existing user or create a new user and assign their warehouse role (owner only)."""
    wid = int(warehouse_id)
    wh_row = _require_warehouse_owner(conn, ctx, wid, lang=lang)
    clean_username = _validate_username(username, lang=lang)
    clean_role = _validate_role(role, lang=lang)

    existing_user = conn.execute(
        "SELECT * FROM users WHERE LOWER(username) = ?", (clean_username,)
    ).fetchone()
    if existing_user is None:
        if not password:
            raise ValueError(i18n.t("errors.user_not_found_provide_password", lang))
        _, created_user, _ = register_user(
            conn,
            clean_username,
            password,
            display_name=display_name,
            email=email,
            lang=lang,
            create_session=False,
            allow_bypass_public=True,
            create_warehouse_for_user=False,
        )
        target_uid = int(created_user["id"])
    else:
        target_uid = int(existing_user["id"])
        owner_uid = wh_row["owner_user_id"]
        if owner_uid is not None and target_uid == int(owner_uid) and clean_role != "owner":
            raise ValueError(i18n.t("errors.cannot_demote_or_remove_owner", lang))

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO warehouse_members (warehouse_id, user_id, role, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(warehouse_id, user_id) DO UPDATE SET role = excluded.role
        """,
        (wid, target_uid, clean_role, now_iso),
    )
    row = conn.execute(
        """
        SELECT wm.user_id, wm.role, wm.created_at,
               u.username, u.display_name, u.email, u.is_active
        FROM warehouse_members wm
        JOIN users u ON u.id = wm.user_id
        WHERE wm.warehouse_id = ? AND wm.user_id = ?
        """,
        (wid, target_uid),
    ).fetchone()
    return _format_member_row(row, wh_row["owner_user_id"])


def update_warehouse_member_role(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    target_user_id: int,
    role: str,
    lang: str = "en",
) -> dict[str, Any]:
    """Update a warehouse member's role (owner only; primary owner cannot be demoted)."""
    wid = int(warehouse_id)
    uid = int(target_user_id)
    wh_row = _require_warehouse_owner(conn, ctx, wid, lang=lang)
    clean_role = _validate_role(role, lang=lang)

    owner_uid = wh_row["owner_user_id"]
    if owner_uid is not None and uid == int(owner_uid) and clean_role != "owner":
        raise ValueError(i18n.t("errors.cannot_demote_or_remove_owner", lang))

    existing = conn.execute(
        "SELECT 1 FROM warehouse_members WHERE warehouse_id = ? AND user_id = ?",
        (wid, uid),
    ).fetchone()
    if existing is None:
        raise LookupError(i18n.t("errors.member_not_found", lang))

    conn.execute(
        "UPDATE warehouse_members SET role = ? WHERE warehouse_id = ? AND user_id = ?",
        (clean_role, wid, uid),
    )
    row = conn.execute(
        """
        SELECT wm.user_id, wm.role, wm.created_at,
               u.username, u.display_name, u.email, u.is_active
        FROM warehouse_members wm
        JOIN users u ON u.id = wm.user_id
        WHERE wm.warehouse_id = ? AND wm.user_id = ?
        """,
        (wid, uid),
    ).fetchone()
    return _format_member_row(row, owner_uid)


def remove_warehouse_member(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    target_user_id: int,
    lang: str = "en",
) -> bool:
    """Remove a member from a warehouse (owner only; primary owner cannot be removed)."""
    wid = int(warehouse_id)
    uid = int(target_user_id)
    wh_row = _require_warehouse_owner(conn, ctx, wid, lang=lang)

    owner_uid = wh_row["owner_user_id"]
    if owner_uid is not None and uid == int(owner_uid):
        raise ValueError(i18n.t("errors.cannot_demote_or_remove_owner", lang))

    existing = conn.execute(
        "SELECT 1 FROM warehouse_members WHERE warehouse_id = ? AND user_id = ?",
        (wid, uid),
    ).fetchone()
    if existing is None:
        raise LookupError(i18n.t("errors.member_not_found", lang))

    conn.execute(
        "DELETE FROM warehouse_members WHERE warehouse_id = ? AND user_id = ?",
        (wid, uid),
    )
    affected = conn.execute(
        "SELECT token_hash FROM sessions WHERE user_id = ? AND active_warehouse_id = ?",
        (uid, wid),
    ).fetchall()
    if affected:
        fallback_wid = _first_accessible_warehouse_id(conn, uid) or 0
        for sess in affected:
            conn.execute(
                "UPDATE sessions SET active_warehouse_id = ? WHERE token_hash = ?",
                (fallback_wid, sess["token_hash"]),
            )
    return True


def update_warehouse_permissions(
    conn: sqlite3.Connection,
    ctx: RequestContext,
    warehouse_id: int,
    matrix_updates: Any,
    lang: str = "en",
) -> dict[str, dict[str, bool]]:
    """Update and return a warehouse's normalized RBAC visibility matrix (owner only)."""
    wid = int(warehouse_id)
    wh_row = _require_warehouse_owner(conn, ctx, wid, lang=lang)
    if not isinstance(matrix_updates, dict):
        raise ValueError(i18n.t("errors.invalid_visibility_matrix", lang))

    current = normalize_visibility_matrix(wh_row["visibility_matrix_json"])
    for role_key, feat_map in matrix_updates.items():
        if role_key not in VALID_WAREHOUSE_ROLES or not isinstance(feat_map, dict):
            raise ValueError(i18n.t("errors.invalid_visibility_matrix", lang))
        for feat_key, feat_val in feat_map.items():
            if feat_key not in RBAC_FEATURES or not isinstance(feat_val, bool):
                raise ValueError(i18n.t("errors.invalid_visibility_matrix", lang))
            if role_key != "owner":
                current[role_key][feat_key] = feat_val

    normalized = normalize_visibility_matrix(current)
    conn.execute(
        "UPDATE warehouses SET visibility_matrix_json = ? WHERE id = ?",
        (json.dumps(normalized), wid),
    )
    return normalized


def require_auth(ctx: RequestContext, lang: str = "en") -> None:
    """Require an authenticated session."""
    if not ctx.authenticated or ctx.user is None:
        raise AuthRequiredError(i18n.t("errors.auth_required", lang))


def require_permission(ctx: RequestContext, feature: str, lang: str = "en") -> None:
    """Require authentication (when auth_mode == 'auth') and an enabled RBAC feature."""
    if ctx.auth_mode == "auth" and not ctx.authenticated:
        raise AuthRequiredError(i18n.t("errors.auth_required", lang))
    if not ctx.permissions.get(feature, False):
        raise ForbiddenError(i18n.t("errors.forbidden", lang))


def require_owner(ctx: RequestContext, lang: str = "en") -> None:
    """Require authentication (when auth_mode == 'auth') and the 'owner' role."""
    if ctx.auth_mode == "auth" and not ctx.authenticated:
        raise AuthRequiredError(i18n.t("errors.auth_required", lang))
    if ctx.role != "owner":
        raise ForbiddenError(i18n.t("errors.forbidden", lang))


def is_platform_admin_ctx(ctx: RequestContext) -> bool:
    """Return True in non-auth mode or when the authenticated user is a platform admin."""
    return ctx.auth_mode != "auth" or bool(ctx.user and ctx.user.get("is_platform_admin"))


def require_platform_admin(ctx: RequestContext, lang: str = "en") -> None:
    """Require platform admin access (no-op when auth_mode != 'auth')."""
    if ctx.auth_mode != "auth":
        return
    require_auth(ctx, lang=lang)
    if not (ctx.user and ctx.user.get("is_platform_admin")):
        raise ForbiddenError(i18n.t("errors.admin_required", lang))


def auth_context_payload(ctx: RequestContext) -> dict[str, Any]:
    """Serialize RequestContext to a JSON-safe response dict."""
    return {
        "auth_mode": ctx.auth_mode,
        "needs_setup": ctx.needs_setup,
        "authenticated": ctx.authenticated,
        "allow_public_registration": ctx.allow_public_registration,
        "user": ctx.user,
        "warehouse_id": ctx.warehouse_id,
        "warehouse": ctx.warehouse,
        "role": ctx.role,
        "permissions": dict(ctx.permissions),
        "warehouses": list(ctx.warehouses),
    }


def mask_prices_in_item(item: dict[str, Any]) -> dict[str, Any]:
    """Mask purchase price, currency, valuation metrics, and receipt photo fields on a part or set dict."""
    if not isinstance(item, dict):
        return item
    item["purchase_price"] = None
    item["purchase_exchange_rate"] = None
    item["purchase_rate_base"] = ""
    item["currency"] = ""
    item["receipt_photo_id"] = ""
    item["receipt_photo_url"] = ""
    item["current_value"] = None
    item["cost_per_piece"] = None
    item["profit_loss"] = None
    item["profit_loss_pct"] = None
    return item


def mask_prices_in_removal(item: dict[str, Any]) -> dict[str, Any]:
    """Mask sale price and currency fields on a removal record dict."""
    item["sale_price"] = None
    item["currency"] = ""
    return item


def mask_prices_in_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Mask financial totals inside a summary payload."""
    kpis = summary.get("kpis")
    if isinstance(kpis, dict):
        kpis["sales_totals"] = {}
    if "sales_totals" in summary:
        summary["sales_totals"] = {}
    return summary


def is_invoice_photo(
    conn: sqlite3.Connection,
    photo_id: str,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> bool:
    """Return True if photo_id is attached as a receipt/invoice photo in the given warehouse."""
    fid = (photo_id or "").strip()
    if not fid:
        return False
    part_ref = conn.execute(
        "SELECT 1 FROM parts WHERE warehouse_id = ? AND receipt_photo_id = ? LIMIT 1",
        (int(warehouse_id), fid),
    ).fetchone()
    if part_ref is not None:
        return True
    set_ref = conn.execute(
        "SELECT 1 FROM sets WHERE warehouse_id = ? AND receipt_photo_id = ? LIMIT 1",
        (int(warehouse_id), fid),
    ).fetchone()
    return set_ref is not None
