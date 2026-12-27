"""Zero-dependency one-way external importer for BrickLink XML/BSX, Rebrickable CSV, Brickset CSV, and Brickfact CSV."""

from __future__ import annotations

import csv
import io
import math
import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from typing import Any

import db
import i18n
from backend.db_core import (
    DEFAULT_COMPATIBILITY_SYSTEM,
    DEFAULT_WAREHOUSE_ID,
    FREE_SET_CONNECTION,
    VALID_EOL_STATUSES,
    VALID_ISO_CURRENCIES,
)

MAX_IMPORT_BYTES: int = 5 * 1024 * 1024  # 5 MB
MAX_ZIP_UNCOMPRESSED_BYTES: int = 10 * 1024 * 1024  # 10 MB
VALID_SOURCES: tuple[str, ...] = (
    "auto",
    "bricklink_xml",
    "rebrickable_csv",
    "brickset_csv",
    "brickfact_csv",
)
VALID_STRATEGIES: tuple[str, ...] = ("skip", "merge")

_UNSAFE_XML_BYTES_RE = re.compile(rb"<!\s*(?:doctype|entity)", re.IGNORECASE)
_UNSAFE_XML_TEXT_RE = re.compile(r"<!\s*(?:doctype|entity)", re.IGNORECASE)
_HEADER_COLLAPSE_RE = re.compile(r"[\s_\-]+")
_CURRENCY_STRIP_RE = re.compile(r"(?:USD|EUR|GBP|TRY|CAD|AUD|CHF|TL|[\$€£₺])", re.IGNORECASE)
_THOUSANDS_COMMA_RE = re.compile(r"^-?\d{1,3}(?:,\d{3})+$")
_THOUSANDS_DOT_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
_TRUTHY_VALUES = frozenset({"true", "t", "1", "yes", "y", "evet"})


def _validate_raw_bytes(raw_bytes: bytes, lang: str = "tr") -> bytes:
    if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) == 0:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))
    data = bytes(raw_bytes)
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError(i18n.t("errors.import_file_too_large", lang))
    return data


def _is_zip_bytes(raw_bytes: bytes) -> bool:
    return raw_bytes.startswith(b"PK\x03\x04")


def _decode_text(raw_bytes: bytes) -> str:
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw_bytes.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin-1", errors="replace")


def _check_xml_safe(xml_bytes: bytes, lang: str = "tr") -> None:
    if _UNSAFE_XML_BYTES_RE.search(xml_bytes):
        raise ValueError(i18n.t("errors.import_xml_unsafe", lang))
    # Defend against UTF-16/UTF-32 null-interleaved <!DOCTYPE / <!ENTITY declarations.
    no_nulls = xml_bytes.replace(b"\x00", b"")
    if _UNSAFE_XML_BYTES_RE.search(no_nulls):
        raise ValueError(i18n.t("errors.import_xml_unsafe", lang))
    decoded = _decode_text(xml_bytes)
    if _UNSAFE_XML_TEXT_RE.search(decoded):
        raise ValueError(i18n.t("errors.import_xml_unsafe", lang))


def _is_safe_zip_member(name: str) -> bool:
    if not name or name.startswith(("/", "\\")) or ":" in name:
        return False
    parts = re.split(r"[/\\]+", name)
    return ".." not in parts


def _extract_bsx_or_xml_bytes(raw_bytes: bytes, lang: str = "tr") -> bytes:
    if _is_zip_bytes(raw_bytes):
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                target_info: zipfile.ZipInfo | None = None
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    if not _is_safe_zip_member(info.filename):
                        raise ValueError(i18n.t("errors.unsupported_import_format", lang))
                    low_name = info.filename.lower()
                    if low_name.endswith(".xml") or low_name.endswith(".bsx"):
                        target_info = info
                        break
                if target_info is None:
                    raise ValueError(i18n.t("errors.unsupported_import_format", lang))
                if target_info.file_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise ValueError(i18n.t("errors.import_file_too_large", lang))
                with zf.open(target_info, "r") as fp:
                    extracted = fp.read(MAX_ZIP_UNCOMPRESSED_BYTES + 1)
                if len(extracted) > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise ValueError(i18n.t("errors.import_file_too_large", lang))
        except ValueError:
            raise
        except (zipfile.BadZipFile, RuntimeError, KeyError, OSError) as exc:
            raise ValueError(i18n.t("errors.unsupported_import_format", lang)) from exc
        _check_xml_safe(extracted, lang=lang)
        return extracted

    _check_xml_safe(raw_bytes, lang=lang)
    return raw_bytes


def _is_xml_like(raw_bytes: bytes) -> bool:
    stripped = raw_bytes.lstrip()
    if stripped.startswith(b"\xef\xbb\xbf"):
        stripped = stripped[3:].lstrip()
    if stripped.startswith(b"<"):
        return True
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return _decode_text(raw_bytes).lstrip().startswith("<")
    return False


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        tag = tag.rsplit("}", 1)[1]
    return tag.strip().lower()


def _parse_xml_root(xml_bytes: bytes, lang: str = "tr") -> ET.Element:
    _check_xml_safe(xml_bytes, lang=lang)
    cleaned = xml_bytes[3:] if xml_bytes.startswith(b"\xef\xbb\xbf") else xml_bytes
    try:
        return ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang)) from exc


def _collapse_header(header: str) -> str:
    return _HEADER_COLLAPSE_RE.sub("", header.replace("\ufeff", "").strip().lower())


def _detect_csv_delimiter(text: str) -> str:
    first_line = ""
    for line in text.splitlines():
        if line.strip():
            first_line = line
            break
    if not first_line:
        return ","
    comma_count = first_line.count(",")
    semi_count = first_line.count(";")
    tab_count = first_line.count("\t")
    if semi_count > comma_count and semi_count >= tab_count:
        return ";"
    if tab_count > comma_count and tab_count > semi_count:
        return "\t"
    try:
        sample = "\n".join(text.splitlines()[:10])
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        if dialect.delimiter in (",", ";", "\t"):
            return dialect.delimiter
    except csv.Error:
        pass
    return ","


def _parse_csv_rows(raw_bytes: bytes) -> tuple[list[str], list[dict[str, str]]]:
    text = _decode_text(raw_bytes).lstrip("\ufeff")
    if not text.strip():
        return [], []
    delimiter = _detect_csv_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)

    headers: list[str] = []
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        if not any(cell.strip() for cell in raw_row):
            continue
        if not headers:
            headers = [cell.replace("\ufeff", "").strip().lower() for cell in raw_row]
            continue
        rec: dict[str, str] = {}
        for idx, key in enumerate(headers):
            if not key:
                continue
            val = raw_row[idx].strip() if idx < len(raw_row) else ""
            if key not in rec or (not rec[key] and val):
                rec[key] = val
        if any(rec.values()):
            rows.append(rec)
    return headers, rows


def _csv_val(row: dict[str, str], collapsed_map: dict[str, str], *keys: str) -> str:
    for key in keys:
        low = key.strip().lower()
        if low in row and row[low] != "":
            return row[low].strip()
    for key in keys:
        coll = _collapse_header(key)
        if coll in collapsed_map and collapsed_map[coll] != "":
            return collapsed_map[coll].strip()
    return ""


def _has_csv_col(headers: list[str], *keys: str) -> bool:
    norm_set = {h.strip().lower() for h in headers if h.strip()}
    coll_set = {_collapse_header(h) for h in headers if h.strip()}
    for key in keys:
        low = key.strip().lower()
        if low in norm_set or _collapse_header(key) in coll_set:
            return True
    return False


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    raw = str(val).strip()
    if not raw:
        return default
    raw = _CURRENCY_STRIP_RE.sub("", raw).strip().replace(" ", "")
    if not raw:
        return default
    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "," in raw:
        if _THOUSANDS_COMMA_RE.match(raw):
            raw = raw.replace(",", "")
        else:
            raw = raw.replace(",", ".")
    elif "." in raw and _THOUSANDS_DOT_RE.match(raw) and raw.count(".") > 1:
        raw = raw.replace(".", "")
    try:
        parsed = float(raw)
    except ValueError:
        return default
    if not math.isfinite(parsed):
        return default
    return parsed


def _safe_int(val: Any, default: int | None = None) -> int | None:
    if val is None or isinstance(val, bool):
        return default
    raw = str(val).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        num = _safe_float(raw, default=None)
        if num is None:
            return default
        return int(round(num))


def _normalize_currency(raw: str | None, default: str = "USD") -> str:
    clean = (raw or "").strip().upper()
    if clean in VALID_ISO_CURRENCIES:
        return clean
    return default


def _map_eol_status(raw: str | None) -> str:
    clean = re.sub(r"[\s_\-]+", " ", (raw or "").strip().lower())
    if not clean:
        return ""
    if clean in ("retired", "eol", "discontinued", "retired product", "retired set"):
        return "retired"
    if clean in ("retiring", "retiring soon", "soon", "ending soon"):
        return "retiring_soon"
    if clean in ("active", "available", "in production", "current", "on sale"):
        return "active"
    if clean in ("rumored", "rumour", "rumor", "upcoming"):
        return "rumored"
    if clean == "unknown":
        return "unknown"
    return clean if clean in VALID_EOL_STATUSES else ""


def _is_truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in _TRUTHY_VALUES


def detect_external_source(raw_bytes: bytes, filename: str = "", lang: str = "en") -> str:
    """Detect competitor import format from raw file bytes and optional filename."""
    data = _validate_raw_bytes(raw_bytes, lang=lang)
    fname = (filename or "").strip().lower()

    if _is_zip_bytes(data):
        xml_bytes = _extract_bsx_or_xml_bytes(data, lang=lang)
        root = _parse_xml_root(xml_bytes, lang=lang)
        tags = {_strip_ns(el.tag) for el in root.iter()}
        if tags.intersection({"inventory", "brickstorexml", "item"}):
            return "bricklink_xml"
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    if fname.endswith((".xml", ".bsx")) or _is_xml_like(data):
        root = _parse_xml_root(data, lang=lang)
        tags = {_strip_ns(el.tag) for el in root.iter()}
        if tags.intersection({"inventory", "brickstorexml", "item"}):
            return "bricklink_xml"
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    headers, _ = _parse_csv_rows(data)
    if not headers:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    # 1. Brickset CSV clues
    if _has_csv_col(headers, "setid", "qtyowned", "userrating", "yearfrom") or (
        _has_csv_col(headers, "owned") and _has_csv_col(headers, "number", "variant", "setname")
    ):
        return "brickset_csv"

    # 2. Brickfact CSV clues (check before generic Rebrickable `set number` + `quantity`)
    if _has_csv_col(
        headers,
        "buying price",
        "market value",
        "purchase price",
        "current value",
        "eol",
        "eol status",
        "purchase date",
        "brickfact",
    ) or (_has_csv_col(headers, "status") and _has_csv_col(headers, "set number", "set")):
        return "brickfact_csv"

    # 3. Rebrickable CSV clues
    if (
        _has_csv_col(headers, "part num", "part_num", "part")
        and _has_csv_col(headers, "color id", "color_id", "color", "color name", "color_name")
    ) or (
        _has_csv_col(headers, "set num", "set_num")
        and _has_csv_col(headers, "quantity", "num_parts", "num parts", "parts")
    ) or (_has_csv_col(headers, "set number") and _has_csv_col(headers, "quantity")):
        return "rebrickable_csv"

    raise ValueError(i18n.t("errors.unsupported_import_format", lang))


def _make_set_record(
    set_code: str,
    *,
    set_name: str = "",
    brand: str = "LEGO",
    theme_series: str = "",
    year: int | None = None,
    catalog_part_count: int | None = None,
    completeness_status: str = "Missing Parts",
    box_manual: str = "None",
    purchase_price: float | None = None,
    current_value: float | None = None,
    currency: str = "USD",
    source_date: str = "",
    eol_status: str = "",
    notes: str = "",
    qty: int = 1,
) -> dict[str, Any]:
    code = set_code.strip()
    return {
        "set_code": code,
        "set_name": (set_name or code).strip() or code,
        "brand": (brand or "LEGO").strip() or "LEGO",
        "theme_series": (theme_series or "").strip(),
        "year": year,
        "catalog_part_count": catalog_part_count,
        "completeness_status": (completeness_status or "Missing Parts").strip() or "Missing Parts",
        "box_manual": (box_manual or "None").strip() or "None",
        "purchase_price": purchase_price,
        "current_value": current_value,
        "currency": _normalize_currency(currency, default="USD"),
        "source_date": (source_date or "").strip(),
        "eol_status": eol_status if eol_status in VALID_EOL_STATUSES else "",
        "notes": (notes or "").strip(),
        "qty": max(1, int(qty or 1)),
    }


def _make_part_record(
    part_code: str,
    *,
    part_name: str = "",
    brand: str = "LEGO",
    color: str = "",
    category: str = "Other",
    quantity: int = 1,
    condition: str = "Good",
    purchase_price: float | None = None,
    currency: str = "USD",
    notes: str = "",
    is_spare: bool = False,
) -> dict[str, Any]:
    code = part_code.strip()
    return {
        "part_code": code,
        "part_name": (part_name or code).strip() or code,
        "brand": (brand or "LEGO").strip() or "LEGO",
        "color": (color or "").strip(),
        "category": (category or "Other").strip() or "Other",
        "quantity": max(0, int(quantity)),
        "condition": (condition or "Good").strip() or "Good",
        "purchase_price": purchase_price,
        "currency": _normalize_currency(currency, default="USD"),
        "notes": (notes or "").strip(),
        "is_spare": bool(is_spare),
    }


def _parse_bricklink_xml(raw_bytes: bytes, lang: str = "en") -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    xml_bytes = _extract_bsx_or_xml_bytes(raw_bytes, lang=lang)
    root = _parse_xml_root(xml_bytes, lang=lang)

    sets: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    warnings: list[str] = []

    for el in root.iter():
        if _strip_ns(el.tag) != "item":
            continue
        fields: dict[str, str] = {}
        for child in el:
            key = _strip_ns(child.tag)
            val = (child.text or "").strip()
            if key not in fields or (not fields[key] and val):
                fields[key] = val

        item_type = fields.get("itemtype", "").upper()
        item_id = fields.get("itemid", "").strip()
        if not item_id:
            warnings.append("Skipped XML <ITEM> with missing ITEMID.")
            continue

        item_name = fields.get("itemname") or fields.get("partname") or item_id
        qty_raw = fields.get("qty") or fields.get("minqty")
        qty = _safe_int(qty_raw, 1)
        if qty is None or qty < 0:
            qty = 1
        price = _safe_float(fields.get("price"))
        remarks = fields.get("remarks") or fields.get("comments") or ""
        cond_code = fields.get("condition", "").upper()
        condition = "Very Good" if cond_code == "N" else "Good"
        color = fields.get("colorname") or fields.get("color") or ""

        if item_type == "S":
            sets.append(
                _make_set_record(
                    item_id,
                    set_name=item_name,
                    purchase_price=price,
                    notes=remarks,
                    qty=max(1, qty),
                )
            )
        elif item_type in ("P", "M", "G"):
            parts.append(
                _make_part_record(
                    item_id,
                    part_name=item_name,
                    color=color,
                    category="Minifigure" if item_type == "M" else "Other",
                    quantity=qty,
                    condition=condition,
                    purchase_price=price,
                    notes=remarks,
                )
            )
        else:
            warnings.append(f"Skipped unsupported ITEMTYPE '{item_type or '?'}' for {item_id}.")

    return sets, parts, warnings


def _parse_rebrickable_csv(raw_bytes: bytes, lang: str = "en") -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    headers, rows = _parse_csv_rows(raw_bytes)
    if not headers:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    is_parts = _has_csv_col(headers, "part", "part_num", "part num")
    sets: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    warnings: list[str] = []

    for idx, row in enumerate(rows, start=2):
        cmap = {_collapse_header(k): v for k, v in row.items()}
        if is_parts:
            code = _csv_val(row, cmap, "part", "part_num", "part num")
            if not code:
                warnings.append(f"Row {idx}: skipped part row with empty part code.")
                continue
            name = _csv_val(row, cmap, "name", "part_name", "part name") or code
            color = _csv_val(row, cmap, "color_name", "color name", "color", "color_id", "color id")
            qty = _safe_int(_csv_val(row, cmap, "quantity", "qty"), 1)
            if qty is None or qty < 0:
                qty = 1
            spare = _is_truthy(_csv_val(row, cmap, "is_spare", "is spare"))
            note = ("Yedek" if lang == "tr" else "Spare") if spare else ""
            parts.append(
                _make_part_record(
                    code,
                    part_name=name,
                    color=color,
                    quantity=qty,
                    notes=note,
                    is_spare=spare,
                )
            )
        else:
            code = _csv_val(row, cmap, "set_num", "set number", "set num", "set")
            if not code:
                warnings.append(f"Row {idx}: skipped set row with empty set code.")
                continue
            qty = _safe_int(_csv_val(row, cmap, "quantity", "qty"), 1)
            if qty is None or qty < 1:
                qty = 1
            sets.append(
                _make_set_record(
                    code,
                    set_name=_csv_val(row, cmap, "name", "set name", "set_name") or code,
                    theme_series=_csv_val(row, cmap, "theme_name", "theme name", "theme"),
                    year=_safe_int(_csv_val(row, cmap, "year")),
                    catalog_part_count=_safe_int(
                        _csv_val(row, cmap, "num_parts", "num parts", "parts", "pieces")
                    ),
                    qty=qty,
                )
            )

    return sets, parts, warnings


def _parse_brickset_csv(raw_bytes: bytes, lang: str = "en") -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    headers, rows = _parse_csv_rows(raw_bytes)
    if not headers:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    has_qty_owned = _has_csv_col(headers, "qtyowned")
    has_owned = _has_csv_col(headers, "owned")
    sets: list[dict[str, Any]] = []
    warnings: list[str] = []

    for idx, row in enumerate(rows, start=2):
        cmap = {_collapse_header(k): v for k, v in row.items()}

        qty_owned_val: int | None = None
        if has_qty_owned:
            raw_qo = _csv_val(row, cmap, "qtyowned")
            qty_owned_val = _safe_int(raw_qo, 0) if raw_qo != "" else 0
            if qty_owned_val is not None and qty_owned_val <= 0:
                continue
        elif has_owned:
            raw_owned = _csv_val(row, cmap, "owned")
            if raw_owned != "":
                low_owned = raw_owned.lower()
                if low_owned in ("0", "false", "no", "n", "f"):
                    continue
                parsed_owned = _safe_int(raw_owned, None)
                if parsed_owned is not None:
                    if parsed_owned <= 0:
                        continue
                    qty_owned_val = parsed_owned

        number = _csv_val(row, cmap, "number")
        variant = _csv_val(row, cmap, "variant")
        set_id = _csv_val(row, cmap, "setid")
        if number:
            if variant and not number.endswith(f"-{variant}") and "-" not in number:
                code = f"{number}-{variant}"
            else:
                code = number
        else:
            code = set_id
        if not code:
            warnings.append(f"Row {idx}: skipped Brickset row with missing Number/SetID.")
            continue

        price: float | None = None
        currency = "USD"
        for col, curr in (
            ("usretailprice", "USD"),
            ("ukretailprice", "GBP"),
            ("euretailprice", "EUR"),
        ):
            candidate = _safe_float(_csv_val(row, cmap, col))
            if candidate is not None:
                price = candidate
                currency = curr
                break

        sets.append(
            _make_set_record(
                code,
                set_name=_csv_val(row, cmap, "setname", "name") or code,
                theme_series=_csv_val(row, cmap, "theme"),
                year=_safe_int(_csv_val(row, cmap, "yearfrom", "year")),
                catalog_part_count=_safe_int(_csv_val(row, cmap, "pieces", "parts")),
                purchase_price=price,
                currency=currency,
                notes=_csv_val(row, cmap, "usernotes", "notes"),
                qty=qty_owned_val if qty_owned_val and qty_owned_val > 0 else 1,
            )
        )

    return sets, [], warnings


def _parse_brickfact_csv(raw_bytes: bytes, lang: str = "en") -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    headers, rows = _parse_csv_rows(raw_bytes)
    if not headers:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    sets: list[dict[str, Any]] = []
    warnings: list[str] = []

    for idx, row in enumerate(rows, start=2):
        cmap = {_collapse_header(k): v for k, v in row.items()}
        code = _csv_val(row, cmap, "set", "set number", "id", "number")
        if not code:
            warnings.append(f"Row {idx}: skipped Brickfact row with missing set code.")
            continue

        raw_currency = _csv_val(row, cmap, "currency")
        currency = _normalize_currency(raw_currency, default="USD")

        sets.append(
            _make_set_record(
                code,
                set_name=_csv_val(row, cmap, "name", "set name", "title") or code,
                brand=_csv_val(row, cmap, "brand") or "LEGO",
                theme_series=_csv_val(row, cmap, "theme"),
                year=_safe_int(_csv_val(row, cmap, "year")),
                catalog_part_count=_safe_int(_csv_val(row, cmap, "pieces", "parts", "num parts")),
                purchase_price=_safe_float(
                    _csv_val(row, cmap, "purchase price", "buying price", "price")
                ),
                current_value=_safe_float(_csv_val(row, cmap, "current value", "market value")),
                currency=currency,
                source_date=_csv_val(row, cmap, "purchase date", "date"),
                eol_status=_map_eol_status(_csv_val(row, cmap, "eol status", "eol", "status")),
                notes=_csv_val(row, cmap, "notes"),
            )
        )

    return sets, [], warnings


def parse_external_import(
    raw_bytes: bytes,
    source: str = "auto",
    filename: str = "",
    lang: str = "en",
) -> dict[str, Any]:
    """Validate, detect (if auto), and normalize an external competitor import file."""
    data = _validate_raw_bytes(raw_bytes, lang=lang)
    norm_source = (source or "auto").strip().lower()
    if norm_source not in VALID_SOURCES:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    detected = (
        detect_external_source(data, filename=filename, lang=lang)
        if norm_source == "auto"
        else norm_source
    )

    if detected == "bricklink_xml":
        sets, parts, warnings = _parse_bricklink_xml(data, lang=lang)
    elif detected == "rebrickable_csv":
        sets, parts, warnings = _parse_rebrickable_csv(data, lang=lang)
    elif detected == "brickset_csv":
        sets, parts, warnings = _parse_brickset_csv(data, lang=lang)
    elif detected == "brickfact_csv":
        sets, parts, warnings = _parse_brickfact_csv(data, lang=lang)
    else:
        raise ValueError(i18n.t("errors.unsupported_import_format", lang))

    return {
        "detected_source": detected,
        "sets": sets,
        "parts": parts,
        "warnings": warnings,
    }


def _existing_sets_map(conn: sqlite3.Connection, warehouse_id: int) -> dict[str, str]:
    rows = conn.execute(
        "SELECT set_code FROM sets WHERE warehouse_id = ?",
        (warehouse_id,),
    ).fetchall()
    return {str(r[0]).strip().lower(): str(r[0]) for r in rows}


def _existing_parts_map(conn: sqlite3.Connection, warehouse_id: int) -> dict[tuple[str, str], str]:
    rows = conn.execute(
        "SELECT part_id, part_code, color FROM parts WHERE warehouse_id = ?",
        (warehouse_id,),
    ).fetchall()
    return {
        (str(r[1]).strip().lower(), str(r[2] or "").strip().lower()): str(r[0])
        for r in rows
    }


def _mask_import_prices(
    sets: list[dict[str, Any]],
    parts: list[dict[str, Any]],
) -> None:
    """Strip price and valuation fields from normalized import records when price viewing is forbidden."""
    for item in sets:
        item["purchase_price"] = None
        item["current_value"] = None
        item["currency"] = "USD"
    for item in parts:
        item["purchase_price"] = None
        item["currency"] = "USD"


def preview_external_import(
    conn: sqlite3.Connection,
    raw_bytes: bytes,
    source: str = "auto",
    filename: str = "",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
    lang: str = "en",
    can_view_prices: bool = True,
) -> dict[str, Any]:
    """Read-only preview of an external import against existing warehouse inventory."""
    wid = int(warehouse_id)
    parsed = parse_external_import(raw_bytes, source=source, filename=filename, lang=lang)
    sets: list[dict[str, Any]] = parsed["sets"]
    parts: list[dict[str, Any]] = parsed["parts"]
    if not can_view_prices:
        _mask_import_prices(sets, parts)

    existing_sets = _existing_sets_map(conn, wid)
    existing_parts = _existing_parts_map(conn, wid)

    seen_sets: set[str] = set()
    sets_to_add = 0
    sets_existing = 0
    sample_sets: list[dict[str, Any]] = []
    for item in sets:
        key = item["set_code"].strip().lower()
        exists = key in existing_sets or key in seen_sets
        if exists:
            sets_existing += 1
        else:
            sets_to_add += 1
            seen_sets.add(key)
        if len(sample_sets) < 10:
            sample_sets.append({**item, "exists": exists})

    seen_parts: set[tuple[str, str]] = set()
    parts_to_add = 0
    parts_existing = 0
    sample_parts: list[dict[str, Any]] = []
    for item in parts:
        key = (item["part_code"].strip().lower(), item["color"].strip().lower())
        exists = key in existing_parts or key in seen_parts
        if exists:
            parts_existing += 1
        else:
            parts_to_add += 1
            seen_parts.add(key)
        if len(sample_parts) < 10:
            sample_parts.append({**item, "exists": exists})

    return {
        "detected_source": parsed["detected_source"],
        "total_rows": len(sets) + len(parts),
        "sets_to_add": sets_to_add,
        "sets_existing": sets_existing,
        "parts_to_add": parts_to_add,
        "parts_existing": parts_existing,
        "warnings": parsed["warnings"],
        "sample_sets": sample_sets,
        "sample_parts": sample_parts,
    }


def _next_part_id_counter(
    conn: sqlite3.Connection, warehouse_id: int, lang: str
) -> int:
    first_id = db.next_prefixed_id(
        conn, "parts", "part_id", "P-", lang=lang, warehouse_id=warehouse_id
    )
    suffix = first_id[2:] if first_id.startswith("P-") else ""
    return int(suffix) if suffix.isdigit() else 1


def _is_empty_str(val: Any) -> bool:
    return val is None or str(val).strip() == ""


def commit_external_import(
    conn: sqlite3.Connection,
    raw_bytes: bytes,
    source: str = "auto",
    filename: str = "",
    strategy: str = "skip",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
    lang: str = "en",
    can_view_prices: bool = True,
) -> dict[str, Any]:
    """Atomically import normalized external sets/parts into the target warehouse."""
    norm_strategy = (strategy or "skip").strip().lower()
    if norm_strategy not in VALID_STRATEGIES:
        raise ValueError(i18n.t("errors.invalid_import_strategy", lang))

    wid = int(warehouse_id)
    parsed = parse_external_import(raw_bytes, source=source, filename=filename, lang=lang)
    sets: list[dict[str, Any]] = parsed["sets"]
    parts: list[dict[str, Any]] = parsed["parts"]
    if not can_view_prices:
        _mask_import_prices(sets, parts)

    sets_added = 0
    sets_updated = 0
    sets_skipped = 0
    parts_added = 0
    parts_updated = 0
    parts_skipped = 0

    conn.execute("SAVEPOINT c2_ext_import")
    try:
        existing_sets = _existing_sets_map(conn, wid)
        existing_parts = _existing_parts_map(conn, wid)
        next_part_num: int | None = None

        for item in sets:
            key = item["set_code"].strip().lower()
            existing_code = existing_sets.get(key)
            if existing_code is None:
                conn.execute(
                    """
                    INSERT INTO sets (
                        warehouse_id, set_code, brand, set_name, theme_series, year,
                        catalog_part_count, completeness_status, box_manual,
                        notes, source_date, purchase_price, current_value,
                        currency, eol_status, inventory_status, compatibility_system
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', ?)
                    """,
                    (
                        wid,
                        item["set_code"],
                        item["brand"],
                        item["set_name"],
                        item["theme_series"],
                        item["year"],
                        item["catalog_part_count"],
                        item["completeness_status"],
                        item["box_manual"],
                        item["notes"],
                        item["source_date"],
                        item["purchase_price"],
                        item["current_value"],
                        item["currency"],
                        item["eol_status"],
                        DEFAULT_COMPATIBILITY_SYSTEM,
                    ),
                )
                existing_sets[key] = item["set_code"]
                sets_added += 1
            elif norm_strategy == "skip":
                sets_skipped += 1
            else:
                row = conn.execute(
                    """
                    SELECT set_code, set_name, theme_series, year, catalog_part_count,
                           purchase_price, current_value, currency,
                           source_date, eol_status, notes
                    FROM sets
                    WHERE warehouse_id = ? AND set_code = ?
                    """,
                    (wid, existing_code),
                ).fetchone()
                if row is None:
                    sets_skipped += 1
                    continue
                updates: dict[str, Any] = {}
                if (
                    (_is_empty_str(row["set_name"]) or str(row["set_name"]).strip() == existing_code)
                    and not _is_empty_str(item["set_name"])
                    and item["set_name"] != existing_code
                ):
                    updates["set_name"] = item["set_name"]
                for text_col in ("theme_series", "source_date", "eol_status", "notes"):
                    if _is_empty_str(row[text_col]) and not _is_empty_str(item[text_col]):
                        updates[text_col] = item[text_col]
                for num_col in ("year", "catalog_part_count", "purchase_price", "current_value"):
                    if row[num_col] is None and item[num_col] is not None:
                        updates[num_col] = item[num_col]
                if (
                    "purchase_price" in updates
                    and not _is_empty_str(item["currency"])
                ):
                    updates["currency"] = item["currency"]
                if updates:
                    set_clause = ", ".join(f"{col} = ?" for col in updates)
                    conn.execute(
                        f"UPDATE sets SET {set_clause} WHERE warehouse_id = ? AND set_code = ?",
                        (*updates.values(), wid, existing_code),
                    )
                    sets_updated += 1
                else:
                    sets_skipped += 1

        for item in parts:
            key = (item["part_code"].strip().lower(), item["color"].strip().lower())
            existing_id = existing_parts.get(key)
            if existing_id is None:
                if next_part_num is None:
                    next_part_num = _next_part_id_counter(conn, wid, lang)
                part_id = f"P-{next_part_num:03d}"
                next_part_num += 1
                color_family = db.infer_color_family(item["color"])
                conn.execute(
                    """
                    INSERT INTO parts (
                        warehouse_id, part_id, brand, part_code, part_name, color,
                        color_family, category, set_connection, linked_set_code,
                        quantity, condition, purchase_price, currency,
                        notes, inventory_status, compatibility_system
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '-', ?, ?, ?, ?, ?, 'Active', ?)
                    """,
                    (
                        wid,
                        part_id,
                        item["brand"],
                        item["part_code"],
                        item["part_name"],
                        item["color"],
                        color_family,
                        item["category"],
                        FREE_SET_CONNECTION,
                        item["quantity"],
                        item["condition"],
                        item["purchase_price"],
                        item["currency"],
                        item["notes"],
                        DEFAULT_COMPATIBILITY_SYSTEM,
                    ),
                )
                existing_parts[key] = part_id
                parts_added += 1
            elif norm_strategy == "skip":
                parts_skipped += 1
            else:
                row = conn.execute(
                    """
                    SELECT quantity, purchase_price, currency
                    FROM parts
                    WHERE warehouse_id = ? AND part_id = ?
                    """,
                    (wid, existing_id),
                ).fetchone()
                if row is None:
                    parts_skipped += 1
                    continue
                add_qty = max(0, int(item["quantity"]))
                new_qty = int(row["quantity"] or 0) + add_qty
                updates = {}
                if new_qty != int(row["quantity"] or 0):
                    updates["quantity"] = new_qty
                if row["purchase_price"] is None and item["purchase_price"] is not None:
                    updates["purchase_price"] = item["purchase_price"]
                    if not _is_empty_str(item["currency"]):
                        updates["currency"] = item["currency"]
                if updates:
                    set_clause = ", ".join(f"{col} = ?" for col in updates)
                    conn.execute(
                        f"UPDATE parts SET {set_clause} WHERE warehouse_id = ? AND part_id = ?",
                        (*updates.values(), wid, existing_id),
                    )
                    parts_updated += 1
                else:
                    parts_skipped += 1

        conn.execute("RELEASE SAVEPOINT c2_ext_import")
        conn.commit()
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT c2_ext_import")
        conn.execute("RELEASE SAVEPOINT c2_ext_import")
        raise

    return {
        "detected_source": parsed["detected_source"],
        "sets_added": sets_added,
        "sets_updated": sets_updated,
        "sets_skipped": sets_skipped,
        "parts_added": parts_added,
        "parts_updated": parts_updated,
        "parts_skipped": parts_skipped,
        "warnings": parsed["warnings"],
    }
