"""Photo storage and reference-counted cleanup repository."""

from __future__ import annotations

import datetime
import sqlite3
import uuid
from typing import Any, Optional

from backend.db_core import DEFAULT_WAREHOUSE_ID


def save_photo(
    conn: sqlite3.Connection,
    photo_bytes: bytes,
    mime_type: str,
    width: int | None = None,
    height: int | None = None,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any]:
    fid = uuid.uuid4().hex[:16]
    byte_size = len(photo_bytes)
    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO photos (id, warehouse_id, mime_type, data, byte_size, width, height, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (fid, int(warehouse_id), mime_type, sqlite3.Binary(photo_bytes), byte_size, width, height, created_at),
    )
    return {
        "photo_id": fid,
        "photo_url": f"/api/photos/{fid}",
        "mime_type": mime_type,
        "byte_size": byte_size,
        "width": width,
        "height": height,
    }


def get_photo(
    conn: sqlite3.Connection, photo_id: str, warehouse_id: int | None = None
) -> Optional[dict[str, Any]]:
    if warehouse_id is None:
        row = conn.execute(
            "SELECT id, warehouse_id, mime_type, data, byte_size, width, height, created_at FROM photos WHERE id = ?",
            (photo_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id, warehouse_id, mime_type, data, byte_size, width, height, created_at FROM photos WHERE id = ? AND warehouse_id = ?",
            (photo_id, int(warehouse_id)),
        ).fetchone()
    return dict(row) if row else None


def photo_exists(
    conn: sqlite3.Connection, photo_id: str, warehouse_id: int | None = None
) -> bool:
    if warehouse_id is None:
        row = conn.execute("SELECT 1 FROM photos WHERE id = ?", (photo_id,)).fetchone()
    else:
        row = conn.execute(
            "SELECT 1 FROM photos WHERE id = ? AND warehouse_id = ?",
            (photo_id, int(warehouse_id)),
        ).fetchone()
    return row is not None


def delete_photo_if_unused(
    conn: sqlite3.Connection, photo_id: str, warehouse_id: int | None = None
) -> None:
    fid = (photo_id or "").strip()
    if not fid:
        return
    if warehouse_id is not None:
        wid = int(warehouse_id)
        part_refs = conn.execute(
            "SELECT COUNT(*) FROM parts WHERE warehouse_id = ? AND (photo_id = ? OR receipt_photo_id = ?)",
            (wid, fid, fid),
        ).fetchone()[0]
        set_refs = conn.execute(
            "SELECT COUNT(*) FROM sets WHERE warehouse_id = ? AND (photo_id = ? OR receipt_photo_id = ?)",
            (wid, fid, fid),
        ).fetchone()[0]
    else:
        part_refs = conn.execute(
            "SELECT COUNT(*) FROM parts WHERE photo_id = ? OR receipt_photo_id = ?", (fid, fid)
        ).fetchone()[0]
        set_refs = conn.execute(
            "SELECT COUNT(*) FROM sets WHERE photo_id = ? OR receipt_photo_id = ?", (fid, fid)
        ).fetchone()[0]
    brand_refs = conn.execute(
        "SELECT COUNT(*) FROM app_settings WHERE key = 'brand_logo_photo_id' AND value = ?",
        (fid,),
    ).fetchone()[0]
    if part_refs == 0 and set_refs == 0 and brand_refs == 0:
        if warehouse_id is not None:
            conn.execute("DELETE FROM photos WHERE id = ? AND warehouse_id = ?", (fid, int(warehouse_id)))
        else:
            conn.execute("DELETE FROM photos WHERE id = ?", (fid,))


def save_manual(
    conn: sqlite3.Connection,
    pdf_bytes: bytes,
    filename: str = "manual.pdf",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any]:
    mid = uuid.uuid4().hex[:16]
    byte_size = len(pdf_bytes)
    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    clean_name = (filename or "manual.pdf").strip() or "manual.pdf"
    conn.execute(
        """
        INSERT INTO manuals (id, warehouse_id, filename, mime_type, data, byte_size, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (mid, int(warehouse_id), clean_name, "application/pdf", sqlite3.Binary(pdf_bytes), byte_size, created_at),
    )
    return {
        "manual_pdf_id": mid,
        "manual_pdf_url": f"/api/manuals/{mid}",
        "filename": clean_name,
        "mime_type": "application/pdf",
        "byte_size": byte_size,
    }


def get_manual(
    conn: sqlite3.Connection, manual_id: str, warehouse_id: int | None = None
) -> Optional[dict[str, Any]]:
    if warehouse_id is None:
        row = conn.execute(
            "SELECT id, warehouse_id, filename, mime_type, data, byte_size, created_at FROM manuals WHERE id = ?",
            (manual_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id, warehouse_id, filename, mime_type, data, byte_size, created_at FROM manuals WHERE id = ? AND warehouse_id = ?",
            (manual_id, int(warehouse_id)),
        ).fetchone()
    return dict(row) if row else None


def get_manual_meta(
    conn: sqlite3.Connection, manual_id: str, warehouse_id: int | None = None
) -> Optional[dict[str, Any]]:
    if warehouse_id is None:
        row = conn.execute(
            "SELECT id, warehouse_id, filename, mime_type, byte_size, created_at FROM manuals WHERE id = ?",
            (manual_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id, warehouse_id, filename, mime_type, byte_size, created_at FROM manuals WHERE id = ? AND warehouse_id = ?",
            (manual_id, int(warehouse_id)),
        ).fetchone()
    return dict(row) if row else None


def get_manual_meta_map(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, filename, mime_type, byte_size, created_at FROM manuals WHERE warehouse_id = ?",
        (int(warehouse_id),),
    ).fetchall()
    return {r["id"]: dict(r) for r in rows}


def manual_exists(
    conn: sqlite3.Connection, manual_id: str, warehouse_id: int | None = None
) -> bool:
    if warehouse_id is None:
        row = conn.execute("SELECT 1 FROM manuals WHERE id = ?", (manual_id,)).fetchone()
    else:
        row = conn.execute(
            "SELECT 1 FROM manuals WHERE id = ? AND warehouse_id = ?",
            (manual_id, int(warehouse_id)),
        ).fetchone()
    return row is not None


def delete_manual_if_unused(
    conn: sqlite3.Connection, manual_id: str, warehouse_id: int | None = None
) -> None:
    mid = (manual_id or "").strip()
    if not mid:
        return
    if warehouse_id is not None:
        wid = int(warehouse_id)
        set_refs = conn.execute(
            "SELECT COUNT(*) FROM sets WHERE warehouse_id = ? AND manual_pdf_id = ?",
            (wid, mid),
        ).fetchone()[0]
        if set_refs == 0:
            conn.execute("DELETE FROM manuals WHERE id = ? AND warehouse_id = ?", (mid, wid))
    else:
        set_refs = conn.execute(
            "SELECT COUNT(*) FROM sets WHERE manual_pdf_id = ?", (mid,)
        ).fetchone()[0]
        if set_refs == 0:
            conn.execute("DELETE FROM manuals WHERE id = ?", (mid,))
