"""Lifecycle repository for loans, removals, archive history, and trade links."""

from __future__ import annotations

import datetime
import sqlite3
from typing import Any, Optional

from backend.db_core import DEFAULT_WAREHOUSE_ID


def get_active_loan_qty(
    conn: sqlite3.Connection,
    item_type: str,
    item_id: str,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> int:
    val = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM loans WHERE warehouse_id = ? AND item_type = ? AND item_id = ? AND status = 'On Loan'",
        (int(warehouse_id), item_type, item_id),
    ).fetchone()[0]
    return int(val or 0)


def get_active_loan_summaries(
    conn: sqlite3.Connection,
    item_type: str | None = None,
    item_id: str | None = None,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[tuple[str, str], dict[str, Any]]:
    sql = "SELECT item_type, item_id, recipient_or_location, quantity, expected_return_date FROM loans WHERE warehouse_id = ? AND status = 'On Loan'"
    params: list[Any] = [int(warehouse_id)]
    if item_type is not None:
        sql += " AND item_type = ?"
        params.append(item_type)
    if item_id is not None:
        sql += " AND item_id = ?"
        params.append(item_id)
    sql += " ORDER BY id ASC"
    rows = conn.execute(sql, params).fetchall()
    today = datetime.date.today().isoformat()
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        key = (r["item_type"], r["item_id"])
        entry = grouped.setdefault(
            key, {"loaned_quantity": 0, "_parts": [], "has_overdue_loan": False}
        )
        qty = int(r["quantity"] or 1)
        entry["loaned_quantity"] += qty
        recipient = (r["recipient_or_location"] or "").strip()
        if r["item_type"] == "part" or qty > 1:
            entry["_parts"].append(f"{recipient} ({qty})")
        else:
            entry["_parts"].append(recipient)
        expected = (r["expected_return_date"] or "").strip()
        if expected and expected < today:
            entry["has_overdue_loan"] = True
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for key, entry in grouped.items():
        out[key] = {
            "loaned_quantity": entry["loaned_quantity"],
            "loan_summary": ", ".join(entry["_parts"]),
            "has_overdue_loan": entry["has_overdue_loan"],
        }
    return out


def attach_loan_summary(
    item: dict[str, Any],
    item_type: str,
    item_id: str,
    loan_summaries: dict[tuple[str, str], dict[str, Any]],
) -> None:
    summary = loan_summaries.get((item_type, item_id))
    if summary:
        item["loaned_quantity"] = summary["loaned_quantity"]
        item["loan_summary"] = summary["loan_summary"]
        item["has_overdue_loan"] = summary["has_overdue_loan"]
    else:
        item["loaned_quantity"] = 0
        item["loan_summary"] = ""
        item["has_overdue_loan"] = False


def list_removals(
    conn: sqlite3.Connection,
    item_type: str | None = None,
    item_id: str | None = None,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM inventory_removals"
    clauses: list[str] = ["warehouse_id = ?"]
    params: list[Any] = [int(warehouse_id)]
    if item_type is not None:
        clauses.append("item_type = ?")
        params.append(item_type)
    if item_id is not None:
        clauses.append("item_id = ?")
        params.append(item_id)
    sql += " WHERE " + " AND ".join(clauses) + " ORDER BY id DESC"
    rows = conn.execute(sql, params).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_full_removal"] = bool(item["is_full_removal"])
        item["is_restored"] = bool(item["is_restored"])
        result.append(item)
    return result


def get_item_removals(
    conn: sqlite3.Connection,
    item_type: str,
    item_id: str,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    return list_removals(conn, item_type=item_type, item_id=item_id, warehouse_id=warehouse_id)


def get_removal(
    conn: sqlite3.Connection,
    removal_id: int,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> Optional[dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM inventory_removals WHERE id = ? AND warehouse_id = ?",
        (removal_id, int(warehouse_id)),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_full_removal"] = bool(item["is_full_removal"])
    item["is_restored"] = bool(item["is_restored"])
    return item


def _enrich_loan_rows(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    if not rows:
        return []
    wid = int(warehouse_id)
    parts_meta = {
        r["part_id"]: (r["part_name"], r["brand"], (r["photo_id"] or "").strip())
        for r in conn.execute(
            "SELECT part_id, part_name, brand, photo_id FROM parts WHERE warehouse_id = ?",
            (wid,),
        ).fetchall()
    }
    sets_meta = {
        r["set_code"]: (r["set_name"], r["brand"], (r["photo_id"] or "").strip())
        for r in conn.execute(
            "SELECT set_code, set_name, brand, photo_id FROM sets WHERE warehouse_id = ?",
            (wid,),
        ).fetchall()
    }
    today = datetime.date.today().isoformat()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        itype = item["item_type"]
        iid = item["item_id"]
        if itype == "part":
            name, brand, fid = parts_meta.get(iid, ("", "", ""))
        else:
            name, brand, fid = sets_meta.get(iid, ("", "", ""))
        item["item_name"] = name
        item["brand"] = brand
        item["photo_url"] = f"/api/photos/{fid}" if fid else ""
        expected = (item.get("expected_return_date") or "").strip()
        item["is_overdue"] = bool(item["status"] == "On Loan" and expected and expected < today)
        result.append(item)
    return result


def list_loans(
    conn: sqlite3.Connection,
    item_type: str | None = None,
    item_id: str | None = None,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    wid = int(warehouse_id)
    sql = "SELECT * FROM loans"
    clauses: list[str] = ["warehouse_id = ?"]
    params: list[Any] = [wid]
    if item_type is not None:
        clauses.append("item_type = ?")
        params.append(item_type)
    if item_id is not None:
        clauses.append("item_id = ?")
        params.append(item_id)
    sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY CASE WHEN status = 'On Loan' THEN 0 ELSE 1 END, id DESC"
    rows = conn.execute(sql, params).fetchall()
    return _enrich_loan_rows(conn, rows, warehouse_id=wid)


def get_item_loans(
    conn: sqlite3.Connection,
    item_type: str,
    item_id: str,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> list[dict[str, Any]]:
    return list_loans(conn, item_type=item_type, item_id=item_id, warehouse_id=warehouse_id)


def get_loan(
    conn: sqlite3.Connection,
    loan_id: int,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> Optional[dict[str, Any]]:
    wid = int(warehouse_id)
    row = conn.execute(
        "SELECT * FROM loans WHERE id = ? AND warehouse_id = ?",
        (loan_id, wid),
    ).fetchone()
    if not row:
        return None
    return _enrich_loan_rows(conn, [row], warehouse_id=wid)[0]
