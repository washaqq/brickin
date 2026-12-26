"""HTTP utilities, payload validation, CSV sanitization, and static file serving."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import mimetypes
import re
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


def _sanitize_csv_cell(val: Any) -> Any:
    if not isinstance(val, str):
        return val
    s = val
    if not s:
        return s
    if s[0] in ("=", "+", "@", "\t", "\r"):
        return "'" + s
    if s.startswith("-") and len(s) > 1:
        try:
            float(s)
        except ValueError:
            return "'" + s
    return s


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
