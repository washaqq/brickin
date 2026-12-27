"""Thin HTTP server entrypoint for Inventory Management."""

from __future__ import annotations

import binascii
import json
import logging
import os
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import tempfile
import threading
import urllib.parse
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import i18n
from backend.html_ssr import hydrate_index_html
from backend.http_utils import (
    HSTS_HEADER,
    MAX_BODY_BYTES,
    MAX_PHOTO_BYTES,
    SECURITY_HEADERS,
    AuthRequiredError,
    ForbiddenError,
    PayloadTooLargeError,
    RouteResult,
    bytes_result,
    create_auth_rate_limiter,
    is_https_request,
    is_loopback_address,
    is_same_origin_url,
    reset_auth_rate_limits,
    resolve_static_file,
)
from backend.routes import dispatch_api

logger = logging.getLogger("brickcraft.server")

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "inventory.db"
PUBLIC_DIR = BASE_DIR / "public"
_DB_CONFIG_FILENAME = ".db_config.json"
_DB_NAME_STEM_RE = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")
_DB_FILENAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,48}\.db$")
_FIRST_SETUP_PATHS = frozenset({"/api/auth/setup-local", "/api/auth/register"})
_INVALID_DB_NAME_FALLBACK = (
    "Invalid database name. Use 1-48 letters, digits, underscores, or hyphens."
)


def _localize_error(key: str, lang: str, fallback: str) -> str:
    translated = i18n.t(key, lang)
    return fallback if translated == key else translated


def resolve_default_db_path() -> Path:
    db_path_env = os.environ.get("DB_PATH", "").strip()
    if db_path_env:
        return Path(db_path_env)
    data_dir_env = os.environ.get("DATA_DIR", "").strip()
    base_dir = Path(data_dir_env) if data_dir_env else BASE_DIR
    cfg_path = base_dir / _DB_CONFIG_FILENAME
    if cfg_path.is_file():
        try:
            cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
            db_filename = cfg_data.get("db_filename") if isinstance(cfg_data, dict) else None
            if (
                isinstance(db_filename, str)
                and _DB_FILENAME_RE.fullmatch(db_filename)
                and "/" not in db_filename
                and "\\" not in db_filename
            ):
                return base_dir / db_filename
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    return base_dir / "inventory.db"


def sanitize_db_filename(raw_name: str | None) -> str:
    if raw_name is None:
        return f"inv_{secrets.token_hex(4)}.db"
    if not isinstance(raw_name, str):
        raise ValueError("errors.invalid_db_name")
    clean = raw_name.strip()
    if not clean:
        return f"inv_{secrets.token_hex(4)}.db"
    if clean.lower().endswith(".db"):
        clean = clean[:-3]
    if not _DB_NAME_STEM_RE.fullmatch(clean):
        raise ValueError("errors.invalid_db_name")
    return f"{clean}.db"


def _write_db_config_atomic(config_path: Path, db_filename: str) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"db_filename": db_filename}, ensure_ascii=False).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(
        prefix=".db_config-", suffix=".tmp", dir=config_path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, config_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class AppConfig:
    def __init__(
        self,
        db_path: Path | None = None,
        public_dir: Path = PUBLIC_DIR,
        allow_db_rename: bool | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else resolve_default_db_path()
        self.public_dir = public_dir
        self.allow_db_rename = (
            (db_path is None and not os.environ.get("DB_PATH", "").strip())
            if allow_db_rename is None
            else bool(allow_db_rename)
        )
        self._db_lock = threading.Lock()
        self.rate_limiter = create_auth_rate_limiter()


def finalize_first_setup_db(config: AppConfig, raw_db_name: str | None) -> str:
    target_name = sanitize_db_filename(raw_db_name)
    if not config.allow_db_rename:
        return config.db_path.name
    with config._db_lock:
        old_path = config.db_path
        target_path = old_path.parent / target_name
        if target_path.resolve() != old_path.resolve():
            base_stem = target_path.stem
            while target_path.exists():
                target_path = old_path.parent / f"{base_stem}_{secrets.token_hex(2)}.db"
            conn = sqlite3.connect(str(old_path), timeout=10.0)
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            finally:
                conn.close()
            shutil.move(str(old_path), str(target_path))
            for suffix in ("-wal", "-shm"):
                sidecar = Path(f"{old_path}{suffix}")
                try:
                    sidecar.unlink(missing_ok=True)
                except OSError:
                    pass
            config.db_path = target_path
            _write_db_config_atomic(
                target_path.parent / _DB_CONFIG_FILENAME, target_path.name
            )
    return config.db_path.name


def ensure_initialized(config: AppConfig) -> None:
    config.db_path.parent.mkdir(parents=True, exist_ok=True)
    with db.connection_scope(config.db_path) as conn:
        db.init_db(conn)
        db.ensure_default_lookups(conn)


def _build_dynamic_manifest(
    db_path: Path, lang: str = i18n.DEFAULT_LANG
) -> RouteResult:
    with db.connection_scope(db_path) as conn:
        branding = db.get_branding(conn)
        logo_photo = (
            db.get_photo(conn, branding["logo_photo_id"])
            if branding.get("logo_photo_id")
            else None
        )

    icons: list[dict[str, str]] = []
    if branding.get("logo_url"):
        w = logo_photo.get("width") if logo_photo else None
        h = logo_photo.get("height") if logo_photo else None
        icons.append(
            {
                "src": branding["logo_url"],
                "sizes": f"{w}x{h}" if w and h else "any",
                "type": logo_photo["mime_type"] if logo_photo else "image/png",
                "purpose": "any",
            }
        )
    icons.extend(
        [
            {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {
                "src": "/icons/icon-maskable-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ]
    )

    brand_name = branding["brand_name"]
    manifest = {
        "name": f"{brand_name} - {i18n.t('app.manifest_suffix', lang)}",
        "short_name": brand_name[:24],
        "lang": lang,
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#f4f6f9",
        "theme_color": branding["theme_color"],
        "icons": icons,
    }
    return bytes_result(
        HTTPStatus.OK,
        "application/manifest+json; charset=utf-8",
        json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        extra_headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


def make_handler(config: AppConfig) -> type[BaseHTTPRequestHandler]:
    class AppHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            if os.environ.get("APP_QUIET") != "1":
                super().log_message(format, *args)

        def _get_cookie_value(self, name: str) -> str | None:
            cookie_hdr = self.headers.get("Cookie")
            if not cookie_hdr:
                return None
            jar = SimpleCookie()
            try:
                jar.load(cookie_hdr)
            except Exception:
                return None
            if name not in jar:
                return None
            val = urllib.parse.unquote(jar[name].value).strip()
            return val or None

        def _get_lang(
            self, parsed: urllib.parse.ParseResult | None = None, is_html_shell: bool = False
        ) -> str:
            p = parsed or urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(p.query)
            if qs.get("lang"):
                q_norm = i18n._normalize_lang(qs.get("lang")[0])
                if q_norm:
                    return q_norm
            raw_cookie_lang = self._get_cookie_value("app_lang")
            if raw_cookie_lang:
                low_lang = raw_cookie_lang.lower()
                if low_lang in i18n.SUPPORTED_LANGS:
                    return low_lang
            configured_default: str | None = None
            try:
                with db.connection_scope(config.db_path) as conn:
                    configured_default = db.get_configured_default_language(conn)
            except Exception:
                configured_default = None
            if is_html_shell and configured_default:
                return configured_default
            return i18n.negotiate_lang(
                None,
                self.headers.get("Accept-Language"),
                default_lang=configured_default or i18n.DEFAULT_LANG,
            )

        def _emit_extra_headers(
            self, extra_headers: dict[str, str | list[str]] | None
        ) -> None:
            if not extra_headers:
                return
            for k, v in extra_headers.items():
                if isinstance(v, (list, tuple)):
                    for item in v:
                        self.send_header(k, str(item))
                else:
                    self.send_header(k, str(v))

        def _send_security_headers(
            self, extra_headers: dict[str, str | list[str]] | None = None
        ) -> None:
            existing = {k.lower() for k in (extra_headers or {})}
            for hdr_name, hdr_val in SECURITY_HEADERS:
                if hdr_name.lower() not in existing:
                    self.send_header(hdr_name, hdr_val)
            if HSTS_HEADER[0].lower() not in existing and is_https_request(self):
                self.send_header(HSTS_HEADER[0], HSTS_HEADER[1])

        def _send_json(
            self,
            status: int,
            payload: Any,
            extra_headers: dict[str, str | list[str]] | None = None,
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers(extra_headers)
            self._emit_extra_headers(extra_headers)
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(
            self,
            status: int,
            content_type: str,
            body: bytes,
            filename: str | None = None,
            extra_headers: dict[str, str | list[str]] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self._send_security_headers(extra_headers)
            self._emit_extra_headers(extra_headers)
            self.end_headers()
            self.wfile.write(body)

        def _send_result(self, res: RouteResult) -> None:
            if res.raw_bytes is not None:
                self._send_bytes(
                    res.status, res.content_type, res.raw_bytes, res.filename, res.extra_headers
                )
            else:
                self._send_json(res.status, res.json_body, extra_headers=res.extra_headers)

        def _parse_content_length(self, lang: str = i18n.DEFAULT_LANG) -> int:
            cl_header = self.headers.get("Content-Length")
            if cl_header is None:
                return 0
            cl_str = cl_header.strip()
            if not cl_str:
                return 0
            try:
                length = int(cl_str)
            except ValueError as exc:
                raise ValueError(i18n.t("errors.invalid_content_length", lang)) from exc
            if length < 0:
                raise ValueError(i18n.t("errors.invalid_content_length", lang))
            if length > MAX_BODY_BYTES:
                raise PayloadTooLargeError(i18n.t("errors.payload_too_large", lang))
            return length

        def _read_json_body(self, lang: str = i18n.DEFAULT_LANG) -> dict[str, Any]:
            length = self._parse_content_length(lang=lang)
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(i18n.t("errors.invalid_json", lang)) from exc
            if not isinstance(data, dict):
                raise ValueError(i18n.t("errors.json_must_be_object", lang))
            return data

        def _handle_request(self, method: str) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = urllib.parse.unquote(parsed.path)

            if method in ("GET", "HEAD") and path == "/api/health":
                try:
                    with db.connection_scope(config.db_path) as conn:
                        conn.execute("SELECT 1").fetchone()
                    status = HTTPStatus.OK
                    payload = {"status": "ok", "database": "ok"}
                except (sqlite3.Error, OSError):
                    status = HTTPStatus.SERVICE_UNAVAILABLE
                    payload = {"status": "error", "database": "error"}
                if method == "HEAD":
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self._send_security_headers()
                    self.end_headers()
                else:
                    self._send_json(status, payload)
                return

            lang = self._get_lang(
                parsed,
                is_html_shell=path in ("/", "/index.html", "/manifest.webmanifest"),
            )

            session_token = self._get_cookie_value(db.SESSION_COOKIE_NAME)
            warehouse_cookie = self._get_cookie_value(db.WAREHOUSE_COOKIE_NAME)

            if method == "GET" and path == "/manifest.webmanifest":
                self._send_result(_build_dynamic_manifest(config.db_path, lang=lang))
                return

            if method == "GET" and path in ("/", "/index.html"):
                tpl_path = config.public_dir / "index.html"
                if tpl_path.is_file():
                    with db.connection_scope(config.db_path) as conn:
                        ctx = db.resolve_request_context(
                            conn,
                            session_token=session_token,
                            warehouse_cookie=warehouse_cookie,
                        )
                        branding = db.get_branding(conn)
                        if ctx.auth_mode == "auth" and (
                            not ctx.authenticated or ctx.warehouse_id <= 0
                        ):
                            summary: dict[str, Any] = {
                                "kpis": {},
                                "brand_breakdown": [],
                                "brand_totals": {},
                            }
                            lookups: dict[str, Any] = {}
                            parts: list[dict[str, Any]] = []
                            sets: list[dict[str, Any]] = []
                            missing: list[dict[str, Any]] = []
                            loans: list[dict[str, Any]] = []
                            removals: list[dict[str, Any]] = []
                            settings: dict[str, Any] = {
                                "default_language": db.get_default_language(conn),
                                "auth_mode": "auth",
                                "allow_public_registration": ctx.allow_public_registration,
                            }
                            counts = {
                                "badge-parts": 0,
                                "badge-sets": 0,
                                "badge-missing": 0,
                                "badge-loans": 0,
                                "subbadge-loans": 0,
                                "subbadge-calendar": 0,
                                "subbadge-removals": 0,
                            }
                        else:
                            wid = ctx.warehouse_id
                            summary = db.get_summary(conn, warehouse_id=wid)
                            lookups = db.get_lookups(conn, warehouse_id=wid)
                            parts = db.list_parts(conn, lang=lang, warehouse_id=wid)
                            sets = db.list_sets(conn, lang=lang, warehouse_id=wid)
                            missing = db.list_missing_parts(conn, lang=lang, warehouse_id=wid)
                            loans = db.list_loans(conn, warehouse_id=wid)
                            removals = db.list_removals(conn, warehouse_id=wid)
                            settings = db.get_public_settings(conn, warehouse_id=wid)
                            if not ctx.permissions.get("view_prices_invoices", False):
                                db.mask_prices_in_summary(summary)
                                parts = [db.mask_prices_in_item(p) for p in parts]
                                sets = [db.mask_prices_in_item(s) for s in sets]
                                removals = [db.mask_prices_in_removal(r) for r in removals]
                            active_loans = sum(
                                1 for l in loans if (l.get("status") or "") == "On Loan"
                            )
                            dated_active_loans = sum(
                                1
                                for l in loans
                                if (l.get("status") or "") == "On Loan"
                                and (l.get("expected_return_date") or "").strip()
                            )
                            open_missing_qty = sum(
                                int(m.get("missing_quantity") or 0)
                                for m in missing
                                if m.get("procurement_status") in db.OPEN_MISSING_STATUSES
                            )
                            counts = {
                                "badge-parts": len(parts),
                                "badge-sets": len(sets),
                                "badge-missing": open_missing_qty,
                                "badge-loans": active_loans,
                                "subbadge-loans": active_loans,
                                "subbadge-calendar": dated_active_loans,
                                "subbadge-removals": len(removals),
                            }
                    initial_data = {
                        "lang": lang,
                        "locale": i18n.load_locale(lang),
                        "auth": db.auth_context_payload(ctx),
                        "summary": summary,
                        "lookups": lookups,
                        "parts": parts,
                        "sets": sets,
                        "missing": missing,
                        "loans": loans,
                        "removals": removals,
                        "settings": settings,
                        "branding": branding,
                    }
                    rendered = hydrate_index_html(
                        tpl_path.read_text(encoding="utf-8"),
                        lang,
                        branding,
                        settings=settings,
                        counts=counts,
                        initial_data=initial_data,
                    )
                    self._send_result(
                        bytes_result(
                            HTTPStatus.OK,
                            "text/html; charset=utf-8",
                            rendered.encode("utf-8"),
                            extra_headers={
                                "Cache-Control": "no-cache, no-store, must-revalidate",
                                "Pragma": "no-cache",
                                "Expires": "0",
                                "Vary": "Cookie, Accept-Language",
                            },
                        )
                    )
                    return

            if method == "GET" and not path.startswith("/api/"):
                self._send_result(resolve_static_file(config.public_dir, path, lang=lang))
                return

            try:
                if method in ("POST", "PUT", "PATCH", "DELETE") and path.startswith("/api/"):
                    origin = self.headers.get("Origin")
                    referer = self.headers.get("Referer")
                    host_hdr = self.headers.get("Host")
                    req_https = is_https_request(self)
                    if origin is not None:
                        if not is_same_origin_url(origin, host_hdr, is_https=req_https):
                            self._send_json(
                                HTTPStatus.FORBIDDEN,
                                {"error": i18n.t("errors.forbidden", lang)},
                            )
                            return
                    elif referer is not None:
                        if not is_same_origin_url(referer, host_hdr, is_https=req_https):
                            self._send_json(
                                HTTPStatus.FORBIDDEN,
                                {"error": i18n.t("errors.forbidden", lang)},
                            )
                            return

                    content_length = self._parse_content_length(lang=lang)
                    te_hdr = (self.headers.get("Transfer-Encoding") or "").strip()
                    if content_length > 0 or bool(te_hdr):
                        ct_hdr = self.headers.get("Content-Type") or ""
                        media_type = ct_hdr.split(";", 1)[0].strip().lower()
                        if media_type != "application/json":
                            ct_msg = (
                                "Content-Type application/json olmalıdır."
                                if str(lang).lower().startswith("tr")
                                else "Content-Type must be application/json."
                            )
                            self._send_json(
                                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                                {"error": ct_msg},
                            )
                            return

                body = (
                    self._read_json_body(lang=lang)
                    if method in ("POST", "PUT", "PATCH")
                    else {}
                )

                rate_action: str | None = None
                if method == "POST" and path == "/api/auth/login":
                    rate_action = "login"
                elif method == "POST" and path == "/api/auth/register":
                    rate_action = "register"
                elif (
                    method == "PUT"
                    and path == "/api/auth/profile"
                    and body.get("new_password") not in (None, "")
                ):
                    rate_action = "password_change"

                if rate_action is not None:
                    client_ip = (
                        str(self.client_address[0])
                        if self.client_address
                        else "unknown"
                    )
                    allowed, retry_after = config.rate_limiter.check_and_record(
                        (rate_action, client_ip)
                    )
                    if not allowed:
                        rate_msg = (
                            "Çok fazla kimlik doğrulama denemesi. Lütfen daha sonra tekrar deneyin."
                            if str(lang).lower().startswith("tr")
                            else "Too many authentication attempts. Please try again later."
                        )
                        self._send_json(
                            HTTPStatus.TOO_MANY_REQUESTS,
                            {"error": rate_msg},
                            extra_headers={"Retry-After": str(retry_after)},
                        )
                        return

                is_first_setup = False
                raw_db_name: str | None = None
                with db.connection_scope(config.db_path) as conn:
                    ctx = db.resolve_request_context(
                        conn,
                        session_token=session_token,
                        warehouse_cookie=warehouse_cookie,
                    )
                    ctx.is_loopback = is_loopback_address(
                        self.client_address[0] if self.client_address else None
                    )
                    ctx.is_secure = is_https_request(self)
                    if method == "POST" and path in _FIRST_SETUP_PATHS and ctx.needs_setup:
                        is_first_setup = True
                        raw_db_name = body.get("db_name")
                        try:
                            sanitize_db_filename(raw_db_name)
                        except ValueError:
                            self._send_json(
                                HTTPStatus.BAD_REQUEST,
                                {
                                    "error": _localize_error(
                                        "errors.invalid_db_name",
                                        lang,
                                        _INVALID_DB_NAME_FALLBACK,
                                    )
                                },
                            )
                            return
                    res = dispatch_api(
                        method,
                        path,
                        parsed,
                        body,
                        conn,
                        lang,
                        ctx=ctx,
                        session_token=session_token,
                    )
                if is_first_setup and res is not None and 200 <= int(res.status) < 300:
                    db_filename = finalize_first_setup_db(config, raw_db_name)
                    if isinstance(res.json_body, dict):
                        res.json_body["db_filename"] = db_filename
                if res is None:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.endpoint_not_found", lang)}
                    )
                else:
                    self._send_result(res)
            except AuthRequiredError as exc:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": str(exc)})
            except ForbiddenError as exc:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
            except LookupError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except sqlite3.IntegrityError as exc:
                logger.warning("Integrity error on %s %s: %s", method, path, exc)
                safe_conflict = i18n.t("errors.record_conflict", lang, detail="").rstrip(": ").strip()
                self._send_json(HTTPStatus.CONFLICT, {"error": safe_conflict})
            except PayloadTooLargeError as exc:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": str(exc)})
            except (ValueError, binascii.Error) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                logger.exception("Unhandled error on %s %s: %s", method, path, exc)
                safe_internal = i18n.t("errors.internal_error", lang, detail="").rstrip(": ").strip()
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": safe_internal})

        def do_HEAD(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = urllib.parse.unquote(parsed.path)
            if path == "/api/health":
                self._handle_request("HEAD")
            else:
                self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)

        def do_GET(self) -> None:
            self._handle_request("GET")

        def do_POST(self) -> None:
            self._handle_request("POST")

        def do_PUT(self) -> None:
            self._handle_request("PUT")

        def do_PATCH(self) -> None:
            self._handle_request("PATCH")

        def do_DELETE(self) -> None:
            self._handle_request("DELETE")

    return AppHandler


def _detect_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return None


def run_server(
    host: str | None = None,
    port: int | None = None,
    config: AppConfig | None = None,
    ssl_cert: str | None = None,
    ssl_key: str | None = None,
) -> None:
    bind_host = host if host is not None else os.environ.get("HOST", "0.0.0.0")
    bind_port = port if port is not None else int(os.environ.get("PORT", "8080"))
    cert_path = ssl_cert if ssl_cert is not None else os.environ.get("SSL_CERT", "").strip()
    key_path = ssl_key if ssl_key is not None else os.environ.get("SSL_KEY", "").strip()

    cfg = config or AppConfig()
    ensure_initialized(cfg)
    httpd = ThreadingHTTPServer((bind_host, bind_port), make_handler(cfg))

    scheme = "http"
    if cert_path and key_path:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"

    print(f"Inventory web server running:")
    print(f"  Local:   {scheme}://127.0.0.1:{bind_port}")
    if bind_host in ("0.0.0.0", "::"):
        print(
            f"  Notice:  Bound to {bind_host} (LAN/mobile access enabled). "
            "Set HOST=127.0.0.1 to restrict to localhost only."
        )
    lan_ip = _detect_lan_ip()
    if lan_ip and bind_host in ("0.0.0.0", "::", lan_ip):
        print(f"  Network: {scheme}://{lan_ip}:{bind_port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        httpd.server_close()


def main() -> None:
    run_server()


if __name__ == "__main__":
    main()
