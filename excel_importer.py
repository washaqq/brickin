"""Zero-dependency generic XLSX reader, template builder, and importer using zipfile + ElementTree."""

from __future__ import annotations

import datetime
import io
import re
import sqlite3
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
import zipfile
from pathlib import Path
from typing import Any

import db
import i18n

MAX_XLSX_BYTES: int = 15 * 1024 * 1024  # 15 MB
MAX_XLSX_ZIP_ENTRIES: int = 500
MAX_XLSX_UNCOMPRESSED_BYTES: int = 50 * 1024 * 1024  # 50 MB
_ZIP_CHUNK_SIZE: int = 64 * 1024

_UNSAFE_XML_BYTES_RE = re.compile(rb"<!\s*(?:doctype|entity)", re.IGNORECASE)
_UNSAFE_XML_TEXT_RE = re.compile(r"<!\s*(?:doctype|entity)", re.IGNORECASE)


class _UnsafeXmlError(ValueError):
    """Internal marker so XML entity/DOCTYPE rejections preserve their specific error message."""


def _check_xml_safe(xml_bytes: bytes | bytearray, lang: str = "en") -> None:
    """Reject XML payloads containing <!DOCTYPE or <!ENTITY declarations before parsing."""
    raw = bytes(xml_bytes)
    if _UNSAFE_XML_BYTES_RE.search(raw):
        raise _UnsafeXmlError(i18n.t("errors.import_xml_unsafe", lang))
    no_nulls = raw.replace(b"\x00", b"")
    if _UNSAFE_XML_BYTES_RE.search(no_nulls):
        raise _UnsafeXmlError(i18n.t("errors.import_xml_unsafe", lang))
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            decoded = raw.decode("utf-16")
            if _UNSAFE_XML_TEXT_RE.search(decoded):
                raise _UnsafeXmlError(i18n.t("errors.import_xml_unsafe", lang))
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            decoded = raw.decode(enc)
            if _UNSAFE_XML_TEXT_RE.search(decoded):
                raise _UnsafeXmlError(i18n.t("errors.import_xml_unsafe", lang))
            break
        except UnicodeDecodeError:
            continue

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"main": MAIN_NS}

EXPECTED_SHEETS: set[str] = {
    "Listeler",
    "Setler",
    "Parça Envanteri",
    "Eksik Parçalar",
    "Lists",
    "Sets",
    "Parts Inventory",
    "Missing Parts",
}


def _col_to_index(col_letters: str) -> int:
    if not col_letters:
        raise ValueError("Empty column reference")
    idx = 0
    for ch in col_letters:
        up = ch.upper()
        if not ("A" <= up <= "Z"):
            raise ValueError(f"Invalid column character: {ch!r}")
        idx = idx * 26 + (ord(up) - ord("A") + 1)
    return idx - 1


def _index_to_col(idx: int) -> str:
    letters: list[str] = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(ord("A") + rem))
    return "".join(reversed(letters))


def _excel_serial_to_iso(value: str | None) -> str:
    if value is None:
        return ""
    raw = str(value).strip()
    if not raw:
        return ""
    # Already ISO-like date
    if "-" in raw and len(raw) >= 8:
        return raw[:10]
    try:
        days = int(float(raw))
        dt = datetime.date(1899, 12, 30) + datetime.timedelta(days=days)
        return dt.isoformat()
    except ValueError:
        return raw


def _to_int(value: Any, default: int | None = None) -> int | None:
    if value is None:
        return default
    raw = str(value).strip()
    if raw == "":
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _to_float(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    raw = str(value).strip().replace(",", ".")
    if raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _get_col(row: dict[str, str | None], *names: str) -> str | None:
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return None


def _build_worksheet_xml(rows: list[list[Any]]) -> str:
    row_xml_parts: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cell_parts: list[str] = []
        for c_idx, val in enumerate(row):
            if val is None or val == "":
                continue
            ref = f"{_index_to_col(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cell_parts.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                text = xml_escape(str(val))
                cell_parts.append(f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>')
        row_xml_parts.append(f'<row r="{r_idx}">{"".join(cell_parts)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{MAIN_NS}"><sheetData>{"".join(row_xml_parts)}</sheetData></worksheet>'
    )


def build_import_template_xlsx(lang: str = "en") -> bytes:
    """Build a minimal, formula-free, macro-free 3-sheet .xlsx import template in the requested language."""
    sets_headers = i18n.get_entry("template.sets_headers", lang) or []
    parts_headers = i18n.get_entry("template.parts_headers", lang) or []
    missing_headers = i18n.get_entry("template.missing_headers", lang) or []

    sheets: list[tuple[str, list[list[Any]]]] = [
        (
            i18n.t("template.sheet_sets", lang),
            [
                sets_headers,
                [
                    "10698",
                    "LEGO",
                    i18n.t("template.sample_set_name", lang),
                    "Classic",
                    2015,
                    790,
                    i18n.translate_value("Complete", lang),
                    i18n.t("template.sample_set_box", lang),
                    i18n.t("template.sample_set_storage", lang),
                    i18n.translate_value("Purchase", lang),
                    "2024-05-15",
                    "LEGO Store",
                    1499.90,
                    "USD",
                    i18n.t("template.sample_set_note", lang),
                ],
            ],
        ),
        (
            i18n.t("template.sheet_parts", lang),
            [
                parts_headers,
                [
                    "P-001",
                    "LEGO",
                    "3001",
                    i18n.t("template.sample_part_name", lang),
                    i18n.t("colorFamilies.red", lang),
                    i18n.t("colorShades.bright_red", lang),
                    "Brick",
                    i18n.translate_value("Belongs to Set", lang),
                    "10698",
                    12,
                    12,
                    i18n.t("template.sample_part_storage", lang),
                    i18n.translate_value("Good", lang),
                    i18n.translate_value("Purchase", lang),
                    "2024-05-15",
                    "LEGO Store",
                    "",
                    "USD",
                    i18n.t("template.sample_part_note", lang),
                ],
            ],
        ),
        (
            i18n.t("template.sheet_missing", lang),
            [
                missing_headers,
                [
                    "M-001",
                    "10698",
                    "LEGO",
                    "3004",
                    i18n.t("template.sample_missing_name", lang),
                    i18n.t("colorFamilies.yellow", lang),
                    i18n.t("colorShades.bright_yellow", lang),
                    2,
                    i18n.translate_value("Missing / Searching", lang),
                    i18n.translate_value("Medium", lang),
                    "2025-01-10",
                    i18n.t("template.sample_missing_note", lang),
                ],
            ],
        ),
    ]

    content_types_overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    ]
    workbook_sheets_xml: list[str] = []
    workbook_rels_xml: list[str] = []
    worksheet_files: list[tuple[str, str]] = []

    for idx, (sheet_name, rows) in enumerate(sheets, start=1):
        rid = f"rId{idx}"
        target = f"worksheets/sheet{idx}.xml"
        content_types_overrides.append(
            f'<Override PartName="/xl/{target}" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        workbook_sheets_xml.append(
            f'<sheet name="{xml_escape(sheet_name)}" sheetId="{idx}" r:id="{rid}"/>'
        )
        workbook_rels_xml.append(
            f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="{target}"/>'
        )
        worksheet_files.append((f"xl/{target}", _build_worksheet_xml(rows)))

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'{"".join(content_types_overrides)}'
        "</Types>"
    )
    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        f'<sheets>{"".join(workbook_sheets_xml)}</sheets>'
        "</workbook>"
    )
    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{"".join(workbook_rels_xml)}'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        for path, xml_content in worksheet_files:
            zf.writestr(path, xml_content)
    return buf.getvalue()


def _read_zip_xml_bounded(
    zf: zipfile.ZipFile,
    member_name: str,
    read_budget: list[int],
    lang: str,
) -> ET.Element:
    info = zf.getinfo(member_name)
    if info.file_size < 0 or info.file_size > MAX_XLSX_UNCOMPRESSED_BYTES:
        raise ValueError(i18n.t("errors.invalid_xlsx", lang))
    buf = bytearray()
    with zf.open(info, "r") as fp:
        while True:
            chunk = fp.read(_ZIP_CHUNK_SIZE)
            if not chunk:
                break
            read_budget[0] += len(chunk)
            if read_budget[0] > MAX_XLSX_UNCOMPRESSED_BYTES:
                raise ValueError(i18n.t("errors.invalid_xlsx", lang))
            buf.extend(chunk)
    raw_xml = bytes(buf)
    _check_xml_safe(raw_xml, lang=lang)
    cleaned = raw_xml[3:] if raw_xml.startswith(b"\xef\xbb\xbf") else raw_xml
    return ET.fromstring(cleaned)


def parse_xlsx_bytes(data: bytes, lang: str = "en") -> dict[str, list[dict[str, str | None]]]:
    """Parse all worksheets into a dict of {sheet_name: [row_dict_by_header]}."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_XLSX_BYTES:
        raise ValueError(i18n.t("errors.invalid_xlsx", lang))
    try:
        sheets_out: dict[str, list[dict[str, str | None]]] = {}
        read_budget = [0]
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_XLSX_ZIP_ENTRIES:
                raise ValueError(i18n.t("errors.invalid_xlsx", lang))

            names = {info.filename for info in infos}
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in names:
                sroot = _read_zip_xml_bounded(zf, "xl/sharedStrings.xml", read_budget, lang)
                for si in sroot.findall("main:si", NS):
                    parts = [t.text or "" for t in si.iter(f"{{{MAIN_NS}}}t")]
                    shared_strings.append("".join(parts))

            wb = _read_zip_xml_bounded(zf, "xl/workbook.xml", read_budget, lang)
            rels = _read_zip_xml_bounded(zf, "xl/_rels/workbook.xml.rels", read_budget, lang)
            rel_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels}

            for sheet_el in wb.findall(".//main:sheet", NS):
                name = sheet_el.attrib["name"]
                rid = sheet_el.attrib[f"{{{REL_NS}}}id"]
                target = rel_map[rid].lstrip("/")
                if not target.startswith("xl/"):
                    target = f"xl/{target}"
                sroot = _read_zip_xml_bounded(zf, target, read_budget, lang)

                raw_rows: list[dict[int, str | None]] = []
                for row_el in sroot.findall(".//main:row", NS):
                    row_map: dict[int, str | None] = {}
                    for cell in row_el.findall("main:c", NS):
                        ref = cell.attrib.get("r", "")
                        col_str = "".join(ch for ch in ref if ch.isalpha())
                        if not col_str:
                            continue
                        col_idx = _col_to_index(col_str)
                        cell_type = cell.attrib.get("t", "")
                        v_el = cell.find("main:v", NS)
                        is_el = cell.find("main:is", NS)

                        val: str | None = None
                        if cell_type == "s" and v_el is not None and v_el.text is not None:
                            ss_idx = int(v_el.text)
                            if ss_idx < 0 or ss_idx >= len(shared_strings):
                                raise IndexError("Shared string index out of range")
                            val = shared_strings[ss_idx]
                        elif cell_type == "inlineStr" and is_el is not None:
                            val = "".join(t.text or "" for t in is_el.iter(f"{{{MAIN_NS}}}t"))
                        elif cell_type == "str" and v_el is not None:
                            val = v_el.text
                        elif v_el is not None:
                            val = v_el.text

                        row_map[col_idx] = val
                    if any(v is not None and str(v).strip() != "" for v in row_map.values()):
                        raw_rows.append(row_map)

                if not raw_rows:
                    sheets_out[name] = []
                    continue

                header_row = raw_rows[0]
                max_col = max(header_row.keys())
                headers = {
                    idx: (header_row.get(idx) or "").strip()
                    for idx in range(max_col + 1)
                    if (header_row.get(idx) or "").strip()
                }
                records: list[dict[str, str | None]] = []
                for r in raw_rows[1:]:
                    rec = {h: r.get(idx) for idx, h in headers.items()}
                    if any(v is not None and str(v).strip() != "" for v in rec.values()):
                        records.append(rec)
                sheets_out[name] = records

        return sheets_out
    except _UnsafeXmlError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ET.ParseError, KeyError, IndexError, ValueError, RuntimeError) as exc:
        raise ValueError(i18n.t("errors.invalid_xlsx", lang)) from exc


def import_xlsx_into_db(
    conn: sqlite3.Connection,
    xlsx_bytes: bytes,
    replace: bool = True,
    lang: str = "en",
    warehouse_id: int = 1,
    can_view_prices: bool = True,
) -> dict[str, int]:
    """Load parsed XLSX sheets (TR or EN headers) into SQLite tables for the target warehouse."""
    wid = int(warehouse_id)
    sheets = parse_xlsx_bytes(xlsx_bytes, lang=lang)

    if not EXPECTED_SHEETS.intersection(sheets.keys()):
        raise ValueError(i18n.t("errors.missing_xlsx_sheets", lang))

    if replace:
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

    counts = {"lookups": 0, "sets": 0, "parts": 0, "missing_parts": 0}

    # 1. Lists / Listeler
    list_rows = sheets.get("Listeler", []) + sheets.get("Lists", [])
    order_tracker: dict[str, int] = {}
    for row in list_rows:
        for category, val in row.items():
            clean = (val or "").strip()
            if not clean:
                continue
            canon_cat = i18n.canonicalize_category(category)
            canon_val = i18n.canonicalize_value(clean)
            order_tracker[canon_cat] = order_tracker.get(canon_cat, 0) + 1
            conn.execute(
                """
                INSERT OR IGNORE INTO lookup_options (warehouse_id, category, value, sort_order)
                VALUES (?, ?, ?, ?)
                """,
                (wid, canon_cat, canon_val, order_tracker[canon_cat]),
            )
            counts["lookups"] += 1

    # 2. Sets / Setler
    set_rows = sheets.get("Setler", []) + sheets.get("Sets", [])
    for row in set_rows:
        set_code = (_get_col(row, "Set Code", "Set Kodu") or "").strip()
        if not set_code:
            continue
        inv_status = (
            i18n.canonicalize_value(
                (_get_col(row, "Inventory Status", "Envanter Durumu") or "Active").strip()
            )
            or "Active"
        )
        compat = (
            i18n.canonicalize_value(
                (_get_col(row, "Compatibility System", "Uyumluluk Sistemi") or "Standard / System").strip()
            )
            or "Standard / System"
        )
        set_purchase_price = _to_float(_get_col(row, "Purchase Price", "Satın Alma Fiyatı")) if can_view_prices else None
        set_currency = ((_get_col(row, "Currency", "Para Birimi") or "USD").strip() or "USD") if can_view_prices else "USD"
        set_current_value = _to_float(_get_col(row, "Current Value", "Güncel Değer")) if can_view_prices else None
        set_price_update_sql = (
            "purchase_price = excluded.purchase_price, currency = excluded.currency, current_value = excluded.current_value,"
            if can_view_prices
            else ""
        )
        conn.execute(
            f"""
            INSERT INTO sets (
                warehouse_id, set_code, brand, set_name, theme_series, year,
                catalog_part_count, completeness_status, box_manual,
                storage_location, notes,
                source_type, source_date, source_person_place,
                purchase_price, currency, compatibility_system,
                barcode, current_value, eol_status, inventory_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(warehouse_id, set_code) DO UPDATE SET
                brand = excluded.brand,
                set_name = excluded.set_name,
                theme_series = excluded.theme_series,
                year = excluded.year,
                catalog_part_count = excluded.catalog_part_count,
                completeness_status = excluded.completeness_status,
                box_manual = excluded.box_manual,
                storage_location = excluded.storage_location,
                notes = excluded.notes,
                source_type = excluded.source_type,
                source_date = excluded.source_date,
                source_person_place = excluded.source_person_place,
                {set_price_update_sql}
                compatibility_system = excluded.compatibility_system,
                barcode = excluded.barcode,
                eol_status = excluded.eol_status,
                inventory_status = excluded.inventory_status
            """,
            (
                wid,
                set_code,
                i18n.canonicalize_value((_get_col(row, "Brand", "Marka") or "Other").strip()),
                (_get_col(row, "Set Name", "Set Adı") or "").strip(),
                (_get_col(row, "Theme / Series", "Tema / Seri") or "").strip(),
                _to_int(_get_col(row, "Year", "Yıl")),
                _to_int(_get_col(row, "Catalog Part Count", "Katalog Parça Sayısı")),
                i18n.canonicalize_value(
                    (_get_col(row, "Completeness", "Completeness Status", "Tamlık Durumu") or "Complete").strip()
                ),
                i18n.canonicalize_value((_get_col(row, "Box / Manual", "Kutu / Kitapçık") or "None").strip()),
                (_get_col(row, "Storage Location", "Saklama Yeri") or "").strip(),
                (_get_col(row, "Notes", "Notlar") or "").strip(),
                i18n.canonicalize_value((_get_col(row, "Source Type", "Kaynak Türü") or "").strip()),
                _excel_serial_to_iso(_get_col(row, "Source Date", "Kaynak Tarihi")),
                (_get_col(row, "Source Person / Place", "Kaynak Kişi / Yer") or "").strip(),
                set_purchase_price,
                set_currency,
                compat,
                (_get_col(row, "Barcode", "Barkod") or "").strip(),
                set_current_value,
                (_get_col(row, "EOL Status", "EOL Durumu") or "").strip(),
                inv_status,
            ),
        )
        counts["sets"] += 1

    # 3. Parts Inventory / Parça Envanteri
    part_rows = sheets.get("Parça Envanteri", []) + sheets.get("Parts Inventory", [])
    for row in part_rows:
        part_id = (_get_col(row, "Part ID", "Record ID", "Kayıt ID") or "").strip()
        part_name = (_get_col(row, "Part Name / Description", "Part Name", "Parça Adı / Açıklama", "Parça Adı") or "").strip()
        part_code = (_get_col(row, "Part Code", "Parça Kodu") or "").strip()
        if not part_id and not part_name and not part_code:
            continue
        if not part_id:
            part_id = db.next_prefixed_id(
                conn, "parts", "part_id", "P-", lang=lang, warehouse_id=wid
            )
        color = (_get_col(row, "Color Detail", "Color", "Renk Detayı", "Renk") or "").strip()
        raw_fam = (_get_col(row, "Color Family", "Renk Ailesi") or "").strip()
        color_family = db.normalize_color_family(raw_fam) if raw_fam else db.infer_color_family(color)
        inv_status = (
            i18n.canonicalize_value(
                (_get_col(row, "Inventory Status", "Envanter Durumu") or "Active").strip()
            )
            or "Active"
        )
        compat = (
            i18n.canonicalize_value(
                (_get_col(row, "Compatibility System", "Uyumluluk Sistemi") or "Standard / System").strip()
            )
            or "Standard / System"
        )
        part_purchase_price = _to_float(_get_col(row, "Purchase Price", "Satın Alma Fiyatı")) if can_view_prices else None
        part_currency = ((_get_col(row, "Currency", "Para Birimi") or "USD").strip() or "USD") if can_view_prices else "USD"
        part_price_update_sql = (
            "purchase_price = excluded.purchase_price, currency = excluded.currency,"
            if can_view_prices
            else ""
        )
        conn.execute(
            f"""
            INSERT INTO parts (
                warehouse_id, part_id, brand, part_code, part_name, color, color_family, category,
                set_connection, linked_set_code, quantity, target_quantity,
                storage_location, condition, notes,
                source_type, source_date, source_person_place,
                purchase_price, currency, compatibility_system, barcode, inventory_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(warehouse_id, part_id) DO UPDATE SET
                brand = excluded.brand,
                part_code = excluded.part_code,
                part_name = excluded.part_name,
                color = excluded.color,
                color_family = excluded.color_family,
                category = excluded.category,
                set_connection = excluded.set_connection,
                linked_set_code = excluded.linked_set_code,
                quantity = excluded.quantity,
                target_quantity = excluded.target_quantity,
                storage_location = excluded.storage_location,
                condition = excluded.condition,
                notes = excluded.notes,
                source_type = excluded.source_type,
                source_date = excluded.source_date,
                source_person_place = excluded.source_person_place,
                {part_price_update_sql}
                compatibility_system = excluded.compatibility_system,
                barcode = excluded.barcode,
                inventory_status = excluded.inventory_status
            """,
            (
                wid,
                part_id,
                i18n.canonicalize_value((_get_col(row, "Brand", "Marka") or "Other").strip()),
                part_code,
                part_name,
                color,
                color_family,
                i18n.canonicalize_value((_get_col(row, "Category", "Kategori") or "Other").strip()),
                i18n.canonicalize_value(
                    (_get_col(row, "Set Connection", "Set Bağlantısı") or "Loose / Single Part").strip()
                ),
                (_get_col(row, "Linked Set Code", "Bağlı Set Kodu") or "-").strip(),
                _to_int(_get_col(row, "Current Qty", "Quantity", "Mevcut Adet"), 0) or 0,
                _to_int(_get_col(row, "Target Qty", "Target Quantity", "Hedef Adet")),
                (_get_col(row, "Storage Location", "Saklama Yeri") or "").strip(),
                i18n.canonicalize_value((_get_col(row, "Condition", "Kondisyon") or "Good").strip()),
                (_get_col(row, "Notes", "Notlar") or "").strip(),
                i18n.canonicalize_value((_get_col(row, "Source Type", "Kaynak Türü") or "").strip()),
                _excel_serial_to_iso(_get_col(row, "Source Date", "Kaynak Tarihi")),
                (_get_col(row, "Source Person / Place", "Kaynak Kişi / Yer") or "").strip(),
                part_purchase_price,
                part_currency,
                compat,
                (_get_col(row, "Barcode", "Barkod") or "").strip(),
                inv_status,
            ),
        )
        counts["parts"] += 1

    # 4. Missing Parts / Eksik Parçalar
    missing_rows = sheets.get("Eksik Parçalar", []) + sheets.get("Missing Parts", [])
    for row in missing_rows:
        missing_id = (_get_col(row, "Missing ID", "Eksik ID") or "").strip()
        part_name = (_get_col(row, "Part Name / Description", "Part Name", "Parça Adı / Açıklama", "Parça Adı") or "").strip()
        part_code = (_get_col(row, "Part Code", "Parça Kodu") or "").strip()
        if not missing_id and not part_name and not part_code:
            continue
        if not missing_id:
            missing_id = db.next_prefixed_id(
                conn, "missing_parts", "missing_id", "M-", lang=lang, warehouse_id=wid
            )
        related_set_code = (_get_col(row, "Related Set Code", "İlgili Set Kodu") or "UNKNOWN").strip() or "UNKNOWN"
        if related_set_code.upper() in ("BİLİNMİYOR", "BILINMIYOR"):
            related_set_code = "UNKNOWN"
        color = (_get_col(row, "Color Detail", "Color", "Renk Detayı", "Renk") or "").strip()
        raw_fam = (_get_col(row, "Color Family", "Renk Ailesi") or "").strip()
        color_family = db.normalize_color_family(raw_fam) if raw_fam else db.infer_color_family(color)
        compat = (
            i18n.canonicalize_value(
                (_get_col(row, "Compatibility System", "Uyumluluk Sistemi") or "Standard / System").strip()
            )
            or "Standard / System"
        )
        conn.execute(
            """
            INSERT INTO missing_parts (
                warehouse_id, missing_id, related_set_code, brand, part_code, part_name,
                color, color_family, missing_quantity, procurement_status, priority,
                detected_date, notes, compatibility_system
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(warehouse_id, missing_id) DO UPDATE SET
                related_set_code = excluded.related_set_code,
                brand = excluded.brand,
                part_code = excluded.part_code,
                part_name = excluded.part_name,
                color = excluded.color,
                color_family = excluded.color_family,
                missing_quantity = excluded.missing_quantity,
                procurement_status = excluded.procurement_status,
                priority = excluded.priority,
                detected_date = excluded.detected_date,
                notes = excluded.notes,
                compatibility_system = excluded.compatibility_system
            """,
            (
                wid,
                missing_id,
                related_set_code,
                i18n.canonicalize_value((_get_col(row, "Brand", "Marka") or "Other").strip()),
                part_code,
                part_name,
                color,
                color_family,
                _to_int(_get_col(row, "Missing Qty", "Missing Quantity", "Eksik Adet"), 1) or 1,
                i18n.canonicalize_value(
                    (_get_col(row, "Procurement Status", "Temin Durumu") or "Missing / Searching").strip()
                ),
                i18n.canonicalize_value((_get_col(row, "Priority", "Öncelik") or "Medium").strip()),
                _excel_serial_to_iso(_get_col(row, "Detected Date", "Found Date", "Tespit Tarihi")),
                (_get_col(row, "Notes", "Notlar") or "").strip(),
                compat,
            ),
        )
        counts["missing_parts"] += 1

    db.ensure_default_lookups(conn, warehouse_id=wid)
    conn.commit()
    return counts


def seed_from_file(
    conn: sqlite3.Connection,
    xlsx_path: Path,
    replace: bool = True,
    lang: str = "en",
    warehouse_id: int = 1,
) -> dict[str, int]:
    return import_xlsx_into_db(
        conn, xlsx_path.read_bytes(), replace=replace, lang=lang, warehouse_id=warehouse_id
    )
