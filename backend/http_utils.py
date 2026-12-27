"""HTTP utilities, payload validation, CSV sanitization, and static file serving."""

from __future__ import annotations

from collections import deque
import csv
from dataclasses import dataclass
import io
import ipaddress
import math
import mimetypes
import re
import ssl
import threading
import time
import urllib.parse
import weakref
from http import HTTPStatus
from pathlib import Path
from typing import Any

import i18n

MAX_BODY_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_PHOTO_BYTES = 512 * 1024  # 512 KB
MAX_MANUAL_BYTES = 7 * 1024 * 1024  # 7 MB (~9.33 MB base64, within 10 MB body limit)
MAX_BACKUP_BYTES = 7 * 1024 * 1024  # 7 MB (~9.33 MB base64, within 10 MB body limit)
PHOTO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MANUAL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NO_CACHE_EXTENSIONS = frozenset({".html", ".js", ".css", ".json", ".webmanifest"})

AUTH_RATE_LIMIT_MAX_ATTEMPTS = 15
AUTH_RATE_LIMIT_WINDOW_SEC = 60.0

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-src 'self' blob: data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "camera=(self), microphone=(), geolocation=()"),
    ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
)

HSTS_HEADER: tuple[str, str] = (
    "Strict-Transport-Security",
    "max-age=31536000; includeSubDomains",
)

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
_STRICT_NEGATIVE_NUMBER_RE = re.compile(r"^-\d+(?:\.\d+)?$")


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(
        self,
        max_attempts: int = AUTH_RATE_LIMIT_MAX_ATTEMPTS,
        window_sec: float = AUTH_RATE_LIMIT_WINDOW_SEC,
    ) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_sec = max(1.0, float(window_sec))
        self._lock = threading.Lock()
        self._events: dict[tuple[str, ...], deque[float]] = {}

    def check_and_record(self, key: tuple[str, ...]) -> tuple[bool, int]:
        """Record an attempt for key and return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_sec
        with self._lock:
            bucket = self._events.get(key)
            if bucket is None:
                bucket = deque()
                self._events[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_attempts:
                retry_after = max(1, math.ceil(bucket[0] + self.window_sec - now))
                return False, retry_after
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


_RATE_LIMITERS_LOCK = threading.Lock()
_REGISTERED_RATE_LIMITERS: weakref.WeakSet[SlidingWindowRateLimiter] = weakref.WeakSet()


def create_auth_rate_limiter(
    max_attempts: int = AUTH_RATE_LIMIT_MAX_ATTEMPTS,
    window_sec: float = AUTH_RATE_LIMIT_WINDOW_SEC,
) -> SlidingWindowRateLimiter:
    """Create and register a SlidingWindowRateLimiter so tests can reset it globally."""
    limiter = SlidingWindowRateLimiter(max_attempts=max_attempts, window_sec=window_sec)
    with _RATE_LIMITERS_LOCK:
        _REGISTERED_RATE_LIMITERS.add(limiter)
    return limiter


DEFAULT_AUTH_RATE_LIMITER = create_auth_rate_limiter()


def reset_auth_rate_limits() -> None:
    """Reset all registered in-memory auth rate limiters (intended for tests)."""
    with _RATE_LIMITERS_LOCK:
        limiters = list(_REGISTERED_RATE_LIMITERS)
    for limiter in limiters:
        limiter.reset()


def is_loopback_address(addr: str | None) -> bool:
    """Return True if socket peer address is a loopback IP (ignores proxy headers)."""
    if not addr or not isinstance(addr, str):
        return False
    clean = addr.strip().split("%", 1)[0].lower()
    if clean in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return True
    try:
        ip = ipaddress.ip_address(clean)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            return ip.ipv4_mapped.is_loopback
        return ip.is_loopback
    except ValueError:
        return False


def is_https_request(handler: Any) -> bool:
    """Detect HTTPS either via TLS socket or X-Forwarded-Proto: https."""
    if isinstance(getattr(handler, "connection", None), ssl.SSLSocket):
        return True
    srv = getattr(handler, "server", None)
    if srv is not None and isinstance(getattr(srv, "socket", None), ssl.SSLSocket):
        return True
    headers = getattr(handler, "headers", None)
    if headers is not None:
        xfp = str(headers.get("X-Forwarded-Proto") or "")
        if xfp.split(",", 1)[0].strip().lower() == "https":
            return True
    return False


def is_same_origin_url(
    raw_url: str, host_header: str | None, is_https: bool = False
) -> bool:
    """Verify Origin/Referer URL host and port match the request Host header."""
    if not raw_url or not host_header:
        return False
    try:
        parsed_url = urllib.parse.urlsplit(raw_url.strip())
        parsed_host = urllib.parse.urlsplit(f"//{host_header.strip()}")
    except ValueError:
        return False
    scheme = (parsed_url.scheme or "").lower()
    if scheme not in ("http", "https"):
        return False
    url_host = (parsed_url.hostname or "").lower()
    host_name = (parsed_host.hostname or "").lower()
    if (
        not url_host
        or not host_name
        or parsed_host.username is not None
        or parsed_host.password is not None
        or parsed_host.path
        or parsed_host.query
        or parsed_host.fragment
    ):
        return False
    if url_host != host_name:
        return False
    url_port = parsed_url.port
    host_port = parsed_host.port
    if url_port is not None and host_port is not None:
        return url_port == host_port
    if url_port is None and host_port is None:
        return True
    if url_port is None and host_port is not None:
        default_url_port = 443 if scheme == "https" else 80
        return host_port == default_url_port
    default_host_port = 443 if is_https else 80
    return url_port == default_host_port


class PayloadTooLargeError(Exception):
    """Raised when incoming HTTP payload exceeds allowed size."""


class AuthRequiredError(Exception):
    """Raised when an operation requires an authenticated user."""


class ForbiddenError(Exception):
    """Raised when the current user lacks permission for an operation."""


@dataclass
class RouteResult:
    """Unified return object for route handlers (sent after DB transaction commits)."""

    status: int
    json_body: Any = None
    raw_bytes: bytes | None = None
    content_type: str = ""
    filename: str | None = None
    extra_headers: dict[str, str | list[str]] | None = None


def json_result(
    status: int,
    payload: Any,
    extra_headers: dict[str, str | list[str]] | None = None,
) -> RouteResult:
    return RouteResult(status=int(status), json_body=payload, extra_headers=extra_headers)


def bytes_result(
    status: int,
    content_type: str,
    body: bytes,
    filename: str | None = None,
    extra_headers: dict[str, str | list[str]] | None = None,
) -> RouteResult:
    return RouteResult(
        status=int(status),
        raw_bytes=body,
        content_type=content_type,
        filename=filename,
        extra_headers=extra_headers,
    )


def _detect_image_mime(raw: bytes) -> str | None:
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if len(raw) >= 3 and raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(raw) >= 8 and raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def _is_pdf_bytes(raw: bytes) -> bool:
    return len(raw) >= 5 and raw[:5] == b"%PDF-"


def _sanitize_manual_filename(raw_name: str | None) -> str:
    name = str(raw_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[\x00-\x1f\x7f"<>:|?*]+', "_", name).strip().strip(".")
    if not name:
        name = "manual.pdf"
    if not name.lower().endswith(".pdf"):
        name = f"{name}.pdf"
    if len(name) > 120:
        stem = name[:-4][:116].rstrip(".") or "manual"
        name = f"{stem}.pdf"
    return name


def _clean_int(val: Any, default: int | None = None, lang: str = "tr") -> int | None:
    if val is None:
        return default
    if isinstance(val, str):
        val = val.strip()
        if val == "":
            return default
    if isinstance(val, bool):
        raise ValueError(i18n.t("errors.invalid_int", lang, val=val))
    try:
        return int(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(i18n.t("errors.invalid_int", lang, val=val)) from exc


def _clean_float(val: Any, default: float | None = None, lang: str = "tr") -> float | None:
    if val is None:
        return default
    if isinstance(val, bool):
        raise ValueError(i18n.t("errors.invalid_float", lang, val=val))
    try:
        if isinstance(val, str):
            val = val.strip().replace(",", ".")
            if not val:
                return default
        return float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(i18n.t("errors.invalid_float", lang, val=val)) from exc


def csv_safe_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula injection while preserving plain '-' and negative numbers."""
    if not isinstance(val, str) or not val:
        return val
    if val == "-":
        return val
    if val[0] in ("\t", "\r", "\n"):
        return "'" + val
    stripped = val.lstrip()
    if not stripped:
        return val
    if stripped[0] in _CSV_FORMULA_PREFIXES:
        if stripped[0] == "-" and _STRICT_NEGATIVE_NUMBER_RE.fullmatch(stripped):
            return val
        return "'" + val
    return val


_sanitize_csv_cell = csv_safe_cell


def _csv_response(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow([_sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([_sanitize_csv_cell(cell) for cell in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def resolve_static_file(public_dir: Path, path: str, lang: str = "tr") -> RouteResult:
    """Resolve a static file safely under public_dir with anti-stale-cache headers."""
    rel = "index.html" if path in ("", "/") else path.lstrip("/")
    candidate = (public_dir / rel).resolve()
    try:
        if not candidate.is_relative_to(public_dir.resolve()):
            return json_result(HTTPStatus.FORBIDDEN, {"error": i18n.t("errors.access_denied", lang)})
    except ValueError:
        return json_result(HTTPStatus.FORBIDDEN, {"error": i18n.t("errors.access_denied", lang)})

    if not candidate.exists() or not candidate.is_file():
        return json_result(HTTPStatus.NOT_FOUND, {"error": i18n.t("errors.file_not_found", lang)})

    suffix = candidate.suffix.lower()
    mime, _ = mimetypes.guess_type(str(candidate))
    if suffix == ".js":
        mime = "application/javascript; charset=utf-8"
    elif suffix == ".css":
        mime = "text/css; charset=utf-8"
    elif suffix == ".html":
        mime = "text/html; charset=utf-8"
    elif suffix == ".json":
        mime = "application/json; charset=utf-8"
    elif suffix == ".webmanifest":
        mime = "application/manifest+json; charset=utf-8"
    elif suffix == ".svg":
        mime = "image/svg+xml"
    elif suffix == ".png":
        mime = "image/png"

    extra_headers: dict[str, str | list[str]] = {}
    if suffix in NO_CACHE_EXTENSIONS:
        extra_headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        extra_headers["Pragma"] = "no-cache"

    return bytes_result(
        HTTPStatus.OK,
        mime or "application/octet-stream",
        candidate.read_bytes(),
        extra_headers=extra_headers,
    )
