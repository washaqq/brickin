"""Lookup options and modular app settings repository."""

from __future__ import annotations

import datetime
import json
import math
import re
import sqlite3
import urllib.parse
import uuid
from typing import Any

import i18n
from backend.db_core import (
    BOOL_SETTING_KEYS,
    BRANDING_DB_KEYS,
    DEFAULT_BRANDING,
    DEFAULT_LABEL_TEMPLATES,
    DEFAULT_RSS_FEEDS,
    DEFAULT_SEARCH_PROVIDERS,
    DEFAULT_SETTINGS,
    DEFAULT_WAREHOUSE_ID,
    EXCHANGE_RATE_PROVIDERS,
    LABEL_FIELD_KEYS,
    SECRET_SETTING_KEYS,
    SUPPORTED_CURRENCIES,
    VALID_BARCODE_TYPES,
    VALID_ISO_CURRENCIES,
    VALID_LABEL_PAPER_MODES,
    VALID_RSS_SOURCES,
    VALID_SEARCH_PROVIDER_SCOPES,
    WAREHOUSE_SETTING_KEYS,
    is_protected_lookup,
)
from backend.http_utils import PHOTO_ID_RE, ForbiddenError
from backend.repos.photos import delete_photo_if_unused, photo_exists

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LANG_CODE_RE = re.compile(r"^[a-z]{2,5}(?:-[a-z]{2,4})?$")
_TELEGRAM_CHAT_ID_RE = re.compile(r"^[@A-Za-z0-9_-]*$")
_LEGACY_NEWELEMENTARY_URL = "https://www.newelementary.com/feeds/posts/default?alt=rss"
_BRAND_SLUG_TRANS = str.maketrans(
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


def normalize_lookup_labels(
    labels_raw: Any,
    label_tr: str | None = None,
    label_en: str | None = None,
) -> dict[str, str]:
    """Normalize multilingual labels dict while keeping tr/en fields synced."""
    labels: dict[str, str] = {}
    parsed = labels_raw
    if isinstance(labels_raw, str):
        try:
            parsed = json.loads(labels_raw or "{}")
        except json.JSONDecodeError:
            parsed = {}
    if isinstance(parsed, dict):
        for raw_k, raw_v in parsed.items():
            k = str(raw_k or "").strip().lower()
            v = str(raw_v or "").strip()[:120]
            if k and v and _LANG_CODE_RE.match(k):
                labels[k] = v
    if label_tr is not None:
        tr_clean = str(label_tr).strip()[:120]
        if tr_clean:
            labels["tr"] = tr_clean
        elif "tr" in labels and not isinstance(labels_raw, dict):
            labels.pop("tr", None)
    if label_en is not None:
        en_clean = str(label_en).strip()[:120]
        if en_clean:
            labels["en"] = en_clean
        elif "en" in labels and not isinstance(labels_raw, dict):
            labels.pop("en", None)
    return labels


def get_lookups(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> dict[str, list[dict[str, Any]]]:
    rows = conn.execute(
        """
        SELECT id, category, value, sort_order,
               COALESCE(parent_key, '') AS parent_key,
               COALESCE(label_tr, '') AS label_tr,
               COALESCE(label_en, '') AS label_en,
               COALESCE(labels_json, '{}') AS labels_json
        FROM lookup_options
        WHERE warehouse_id = ?
        ORDER BY category, sort_order, id
        """,
        (int(warehouse_id),),
    ).fetchall()
    builtin_dicts = {
        lc: (i18n.get_entry("lookupValues", lc) or {}) for lc in i18n.SUPPORTED_LANGS
    }
    grouped: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        item = dict(r)
        item["category"] = i18n.canonicalize_category(item["category"])
        item["value"] = i18n.canonicalize_value(item["value"])
        labels = normalize_lookup_labels(
            item.pop("labels_json", "{}"),
            label_tr=item.get("label_tr", "") or None,
            label_en=item.get("label_en", "") or None,
        )
        builtin_labels: dict[str, str] = {}
        val_key = item["value"]
        for lc, lmap in builtin_dicts.items():
            if isinstance(lmap, dict) and val_key in lmap and str(lmap[val_key]).strip():
                builtin_labels[lc] = str(lmap[val_key]).strip()
        item["labels"] = labels
        item["builtin_labels"] = builtin_labels
        item["label_tr"] = labels.get("tr", "")
        item["label_en"] = labels.get("en", "")
        item["protected"] = is_protected_lookup(item["category"], item["value"])
        grouped.setdefault(item["category"], []).append(item)
    return grouped


def get_raw_settings(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> dict[str, str]:
    settings = dict(DEFAULT_SETTINGS)
    wh_keys = set(WAREHOUSE_SETTING_KEYS)
    global_rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    for r in global_rows:
        if r["key"] not in wh_keys:
            settings[r["key"]] = r["value"]
    wh_rows = conn.execute(
        "SELECT key, value FROM warehouse_settings WHERE warehouse_id = ?",
        (int(warehouse_id),),
    ).fetchall()
    for r in wh_rows:
        settings[r["key"]] = r["value"]
    return settings


def get_rss_feeds(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> list[dict[str, Any]]:
    wid = int(warehouse_id)
    row = conn.execute(
        "SELECT value FROM warehouse_settings WHERE warehouse_id = ? AND key = 'rss_feeds'",
        (wid,),
    ).fetchone()
    if row is not None:
        try:
            parsed = json.loads(row["value"] or "[]")
            if isinstance(parsed, list):
                out: list[dict[str, Any]] = []
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    fid = str(item.get("id") or "").strip()
                    name = str(item.get("name") or "").strip()
                    url = str(item.get("url") or "").strip()
                    if fid and name and url:
                        if fid == "newelementary" and url == _LEGACY_NEWELEMENTARY_URL:
                            url = "https://follow.it/newelementary/rss"
                        out.append(
                            {
                                "id": fid,
                                "name": name,
                                "url": url,
                                "enabled": bool(item.get("enabled", True)),
                            }
                        )
                return out
        except json.JSONDecodeError:
            pass

    raw = get_raw_settings(conn, warehouse_id=wid)
    try:
        legacy_ids = json.loads(raw.get("rss_sources", "[]"))
        enabled_set = {str(s) for s in legacy_ids} if isinstance(legacy_ids, list) else set()
    except json.JSONDecodeError:
        enabled_set = set(VALID_RSS_SOURCES)

    return [
        {
            "id": str(f["id"]),
            "name": str(f["name"]),
            "url": str(f["url"]),
            "enabled": str(f["id"]) in enabled_set,
        }
        for f in DEFAULT_RSS_FEEDS
    ]


def _save_rss_feeds(
    conn: sqlite3.Connection,
    feeds: list[dict[str, Any]],
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> None:
    wid = int(warehouse_id)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'rss_feeds', ?, ?)
        ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (wid, json.dumps(feeds, ensure_ascii=False), now_iso),
    )
    enabled_ids = [f["id"] for f in feeds if f.get("enabled")]
    conn.execute(
        """
        INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'rss_sources', ?, ?)
        ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (wid, json.dumps(enabled_ids), now_iso),
    )
    import integrations

    integrations.clear_rss_cache()


def add_rss_feed(
    conn: sqlite3.Connection,
    data: dict[str, Any],
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any]:
    import integrations

    name = str(data.get("name") or "").strip()[:80]
    if not name:
        raise ValueError(i18n.t("errors.rss_name_required", lang))
    url = integrations.validate_rss_url(str(data.get("url") or ""), lang=lang, check_dns=False)
    enabled = bool(data.get("enabled", True))
    feeds = get_rss_feeds(conn, warehouse_id=warehouse_id)
    existing_ids = {f["id"] for f in feeds}
    feed_id = f"feed_{uuid.uuid4().hex[:8]}"
    while feed_id in existing_ids:
        feed_id = f"feed_{uuid.uuid4().hex[:8]}"
    created = {"id": feed_id, "name": name, "url": url, "enabled": enabled}
    feeds.append(created)
    _save_rss_feeds(conn, feeds, warehouse_id=warehouse_id)
    return created


def update_rss_feed(
    conn: sqlite3.Connection,
    feed_id: str,
    data: dict[str, Any],
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any] | None:
    import integrations

    feeds = get_rss_feeds(conn, warehouse_id=warehouse_id)
    target = next((f for f in feeds if f["id"] == feed_id), None)
    if target is None:
        return None
    if "name" in data:
        name = str(data.get("name") or "").strip()[:80]
        if not name:
            raise ValueError(i18n.t("errors.rss_name_required", lang))
        target["name"] = name
    if "url" in data:
        target["url"] = integrations.validate_rss_url(
            str(data.get("url") or ""), lang=lang, check_dns=False
        )
    if "enabled" in data:
        target["enabled"] = bool(data.get("enabled"))
    _save_rss_feeds(conn, feeds, warehouse_id=warehouse_id)
    return target


def delete_rss_feed(
    conn: sqlite3.Connection,
    feed_id: str,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> bool:
    feeds = get_rss_feeds(conn, warehouse_id=warehouse_id)
    filtered = [f for f in feeds if f["id"] != feed_id]
    if len(filtered) == len(feeds):
        return False
    _save_rss_feeds(conn, filtered, warehouse_id=warehouse_id)
    return True


def get_search_providers(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> list[dict[str, Any]]:
    row = conn.execute(
        "SELECT value FROM warehouse_settings WHERE warehouse_id = ? AND key = 'custom_search_providers'",
        (int(warehouse_id),),
    ).fetchone()
    if row is None:
        return [dict(item) for item in DEFAULT_SEARCH_PROVIDERS]
    try:
        parsed = json.loads(row["value"] or "[]")
        if not isinstance(parsed, list):
            return []
    except json.JSONDecodeError:
        return []
    out: list[dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        tpl = str(item.get("url_template") or "").strip()
        tpl_en = str(item.get("url_template_en") or "").strip()
        scope = str(item.get("scope") or "both").strip()
        if scope not in VALID_SEARCH_PROVIDER_SCOPES:
            scope = "both"
        if pid and name and tpl:
            entry: dict[str, Any] = {
                "id": pid,
                "name": name,
                "url_template": tpl,
                "scope": scope,
                "builtin": bool(item.get("builtin", False)),
                "enabled": bool(item.get("enabled", True)),
            }
            if tpl_en:
                entry["url_template_en"] = tpl_en
            out.append(entry)
    return out


def _save_search_providers(
    conn: sqlite3.Connection,
    providers: list[dict[str, Any]],
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> None:
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'custom_search_providers', ?, ?)
        ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (int(warehouse_id), json.dumps(providers, ensure_ascii=False), now_iso),
    )


def _validate_search_url_template(
    raw_url: Any, lang: str = "en", *, allow_empty: bool = False
) -> str:
    clean_tpl = str(raw_url or "").strip()[:500]
    if not clean_tpl and allow_empty:
        return ""
    try:
        parsed = urllib.parse.urlparse(clean_tpl)
    except ValueError as exc:
        raise ValueError(i18n.t("errors.invalid_search_url_template", lang)) from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(i18n.t("errors.invalid_search_url_template", lang))
    return clean_tpl


def _validate_search_provider_fields(
    name: str, url_template: str, scope: str, lang: str = "en"
) -> tuple[str, str, str]:
    clean_name = str(name or "").strip()[:60]
    if not clean_name:
        raise ValueError(i18n.t("errors.search_provider_name_required", lang))
    clean_tpl = _validate_search_url_template(url_template, lang=lang)
    clean_scope = str(scope or "both").strip().lower()
    if clean_scope not in VALID_SEARCH_PROVIDER_SCOPES:
        raise ValueError(i18n.t("errors.invalid_search_scope", lang))
    return clean_name, clean_tpl, clean_scope


def add_search_provider(
    conn: sqlite3.Connection,
    data: dict[str, Any],
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any]:
    name, url_template, scope = _validate_search_provider_fields(
        data.get("name") or "",
        data.get("url_template") or "",
        data.get("scope") or "both",
        lang=lang,
    )
    providers = get_search_providers(conn, warehouse_id=warehouse_id)
    existing_ids = {p["id"] for p in providers}
    pid = f"sp_{uuid.uuid4().hex[:8]}"
    while pid in existing_ids:
        pid = f"sp_{uuid.uuid4().hex[:8]}"
    created: dict[str, Any] = {
        "id": pid,
        "name": name,
        "url_template": url_template,
        "scope": scope,
        "builtin": False,
        "enabled": bool(data.get("enabled", True)),
    }
    tpl_en = _validate_search_url_template(
        data.get("url_template_en"), lang=lang, allow_empty=True
    )
    if tpl_en:
        created["url_template_en"] = tpl_en
    providers.append(created)
    _save_search_providers(conn, providers, warehouse_id=warehouse_id)
    return created


def update_search_provider(
    conn: sqlite3.Connection,
    provider_id: str,
    data: dict[str, Any],
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any] | None:
    providers = get_search_providers(conn, warehouse_id=warehouse_id)
    target = next((p for p in providers if p["id"] == provider_id), None)
    if target is None:
        return None
    name, url_template, scope = _validate_search_provider_fields(
        data.get("name", target["name"]),
        data.get("url_template", target["url_template"]),
        data.get("scope", target["scope"]),
        lang=lang,
    )
    target["name"] = name
    target["url_template"] = url_template
    target["scope"] = scope
    if "url_template_en" in data:
        tpl_en = _validate_search_url_template(
            data.get("url_template_en"), lang=lang, allow_empty=True
        )
        if tpl_en:
            target["url_template_en"] = tpl_en
        else:
            target.pop("url_template_en", None)
    if "enabled" in data:
        target["enabled"] = bool(data.get("enabled"))
    _save_search_providers(conn, providers, warehouse_id=warehouse_id)
    return target


def delete_search_provider(
    conn: sqlite3.Connection,
    provider_id: str,
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> bool:
    providers = get_search_providers(conn, warehouse_id=warehouse_id)
    filtered = [p for p in providers if p["id"] != provider_id]
    if len(filtered) == len(providers):
        return False
    _save_search_providers(conn, filtered, warehouse_id=warehouse_id)
    return True


def _clone_default_label_templates() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in DEFAULT_LABEL_TEMPLATES:
        copied = dict(item)
        raw_fields = item.get("fields")
        copied["fields"] = dict(raw_fields) if isinstance(raw_fields, dict) else {}
        out.append(copied)
    return out


def _coerce_float_range(
    raw: Any, min_val: float, max_val: float, lang: str = "en"
) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(i18n.t("errors.label_template_invalid_dimensions", lang)) from exc
    if not (min_val <= val <= max_val):
        raise ValueError(i18n.t("errors.label_template_invalid_dimensions", lang))
    return round(val, 2)


def _coerce_int_range(raw: Any, min_val: int, max_val: int, lang: str = "en") -> int:
    try:
        if isinstance(raw, bool):
            raise ValueError("bool")
        val = int(round(float(raw)))
    except (TypeError, ValueError) as exc:
        raise ValueError(i18n.t("errors.label_template_invalid_dimensions", lang)) from exc
    if not (min_val <= val <= max_val):
        raise ValueError(i18n.t("errors.label_template_invalid_dimensions", lang))
    return val


def _normalize_label_fields(raw_fields: Any, fallback_fields: dict[str, Any] | None = None) -> dict[str, bool]:
    base = fallback_fields if isinstance(fallback_fields, dict) else {}
    src = raw_fields if isinstance(raw_fields, dict) else base
    default_on = {"photo", "brand_code", "name", "color", "qty", "storage"}
    return {
        k: bool(src.get(k, base.get(k, k in default_on)))
        for k in LABEL_FIELD_KEYS
    }


def _normalize_label_template(
    raw: dict[str, Any],
    fallback: dict[str, Any] | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    fb = fallback or {}
    name = str(raw.get("name", fb.get("name", "")) or "").strip()[:80]
    if not name:
        raise ValueError(i18n.t("errors.label_template_name_required", lang))

    paper_mode = str(raw.get("paper_mode", fb.get("paper_mode", "sheet")) or "sheet").strip().lower()
    if paper_mode not in VALID_LABEL_PAPER_MODES:
        raise ValueError(i18n.t("errors.label_template_invalid_paper_mode", lang))

    lbl_w = _coerce_float_range(raw.get("label_width_mm", fb.get("label_width_mm", 70.0)), 15.0, 300.0, lang)
    lbl_h = _coerce_float_range(raw.get("label_height_mm", fb.get("label_height_mm", 37.0)), 10.0, 300.0, lang)

    if paper_mode == "roll":
        raw_pw = raw.get("page_width_mm") if "page_width_mm" in raw else lbl_w
        raw_ph = raw.get("page_height_mm") if "page_height_mm" in raw else lbl_h
        page_w = _coerce_float_range(raw_pw, 15.0, 500.0, lang)
        page_h = _coerce_float_range(raw_ph, 10.0, 600.0, lang)
        cols = 1
        rows = 1
        gap_x = 0.0
        gap_y = 0.0
    else:
        page_w = _coerce_float_range(raw.get("page_width_mm", fb.get("page_width_mm", 210.0)), 15.0, 500.0, lang)
        page_h = _coerce_float_range(raw.get("page_height_mm", fb.get("page_height_mm", 297.0)), 10.0, 600.0, lang)
        cols = _coerce_int_range(raw.get("columns", fb.get("columns", 3)), 1, 12, lang)
        rows = _coerce_int_range(raw.get("rows", fb.get("rows", 8)), 1, 30, lang)
        gap_x = _coerce_float_range(raw.get("gap_x_mm", fb.get("gap_x_mm", 0.0)), 0.0, 50.0, lang)
        gap_y = _coerce_float_range(raw.get("gap_y_mm", fb.get("gap_y_mm", 0.0)), 0.0, 50.0, lang)

    margin_top = _coerce_float_range(raw.get("margin_top_mm", fb.get("margin_top_mm", 0.0)), 0.0, 100.0, lang)
    margin_left = _coerce_float_range(raw.get("margin_left_mm", fb.get("margin_left_mm", 0.0)), 0.0, 100.0, lang)
    font_size = _coerce_float_range(raw.get("font_size_pt", fb.get("font_size_pt", 8.5)), 5.0, 24.0, lang)
    qr_size = _coerce_float_range(raw.get("qr_size_mm", fb.get("qr_size_mm", 16.0)), 8.0, 60.0, lang)

    show_border = bool(raw.get("show_border", fb.get("show_border", True)))
    if "barcode_type" in raw:
        barcode_type = str(raw.get("barcode_type") or "").strip().lower()
        if barcode_type not in VALID_BARCODE_TYPES:
            raise ValueError(i18n.t("errors.label_template_invalid_barcode_type", lang))
    elif "show_qr" in raw:
        barcode_type = "qr" if bool(raw.get("show_qr")) else "none"
    else:
        fb_bt = str(fb.get("barcode_type") or "").strip().lower()
        if fb_bt in VALID_BARCODE_TYPES:
            barcode_type = fb_bt
        else:
            barcode_type = "qr" if bool(fb.get("show_qr", True)) else "none"
    show_qr = barcode_type != "none"
    is_default = bool(raw.get("is_default", fb.get("is_default", False)))
    fields = _normalize_label_fields(raw.get("fields"), fb.get("fields") if isinstance(fb.get("fields"), dict) else None)
    custom_text = str(raw.get("custom_text", fb.get("custom_text", "")) or "").strip()[:120]

    tid = str(raw.get("id") or fb.get("id") or "").strip()
    return {
        "id": tid,
        "name": name,
        "paper_mode": paper_mode,
        "page_width_mm": page_w,
        "page_height_mm": page_h,
        "label_width_mm": lbl_w,
        "label_height_mm": lbl_h,
        "columns": cols,
        "rows": rows,
        "margin_top_mm": margin_top,
        "margin_left_mm": margin_left,
        "gap_x_mm": gap_x,
        "gap_y_mm": gap_y,
        "font_size_pt": font_size,
        "show_border": show_border,
        "barcode_type": barcode_type,
        "show_qr": show_qr,
        "qr_size_mm": qr_size,
        "fields": fields,
        "custom_text": custom_text,
        "is_default": is_default,
    }


def _ensure_single_default_template(templates: list[dict[str, Any]], preferred_id: str | None = None) -> None:
    if not templates:
        return
    if preferred_id:
        for item in templates:
            item["is_default"] = item["id"] == preferred_id
        if any(item["is_default"] for item in templates):
            return
    found_default = False
    for item in templates:
        if item.get("is_default") and not found_default:
            item["is_default"] = True
            found_default = True
        else:
            item["is_default"] = False
    if not found_default:
        templates[0]["is_default"] = True


def _save_label_templates(
    conn: sqlite3.Connection,
    templates: list[dict[str, Any]],
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> None:
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'label_templates', ?, ?)
        ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (int(warehouse_id), json.dumps(templates, ensure_ascii=False), now_iso),
    )


def get_label_templates(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> list[dict[str, Any]]:
    row = conn.execute(
        "SELECT value FROM warehouse_settings WHERE warehouse_id = ? AND key = 'label_templates'",
        (int(warehouse_id),),
    ).fetchone()
    if row is None:
        return _clone_default_label_templates()
    try:
        parsed = json.loads(row["value"] or "[]")
    except json.JSONDecodeError:
        return _clone_default_label_templates()
    if not isinstance(parsed, list) or not parsed:
        return _clone_default_label_templates()
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        try:
            norm = _normalize_label_template(item)
        except ValueError:
            continue
        if not norm["id"]:
            norm["id"] = f"tpl_{idx + 1}"
        out.append(norm)
    if not out:
        return _clone_default_label_templates()
    _ensure_single_default_template(out)
    return out


def add_label_template(
    conn: sqlite3.Connection,
    data: dict[str, Any],
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any]:
    templates = get_label_templates(conn, warehouse_id=warehouse_id)
    norm = _normalize_label_template(data, lang=lang)
    existing_ids = {t["id"] for t in templates}
    tid = f"tpl_{uuid.uuid4().hex[:8]}"
    while tid in existing_ids:
        tid = f"tpl_{uuid.uuid4().hex[:8]}"
    norm["id"] = tid
    templates.append(norm)
    if norm["is_default"]:
        _ensure_single_default_template(templates, preferred_id=tid)
    else:
        _ensure_single_default_template(templates)
    _save_label_templates(conn, templates, warehouse_id=warehouse_id)
    return norm


def update_label_template(
    conn: sqlite3.Connection,
    template_id: str,
    data: dict[str, Any],
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> dict[str, Any] | None:
    templates = get_label_templates(conn, warehouse_id=warehouse_id)
    idx = next((i for i, t in enumerate(templates) if t["id"] == template_id), None)
    if idx is None:
        return None
    existing = templates[idx]
    norm = _normalize_label_template(data, fallback=existing, lang=lang)
    norm["id"] = existing["id"]
    templates[idx] = norm
    if data.get("is_default"):
        _ensure_single_default_template(templates, preferred_id=norm["id"])
    else:
        _ensure_single_default_template(templates)
    _save_label_templates(conn, templates, warehouse_id=warehouse_id)
    return templates[idx]


def delete_label_template(
    conn: sqlite3.Connection,
    template_id: str,
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
) -> bool:
    templates = get_label_templates(conn, warehouse_id=warehouse_id)
    if not any(t["id"] == template_id for t in templates):
        return False
    if len(templates) <= 1:
        raise ValueError(i18n.t("errors.label_template_last_cannot_delete", lang))
    filtered = [t for t in templates if t["id"] != template_id]
    _ensure_single_default_template(filtered)
    _save_label_templates(conn, filtered, warehouse_id=warehouse_id)
    return True


def reset_label_templates(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> list[dict[str, Any]]:
    wid = int(warehouse_id)
    conn.execute(
        "DELETE FROM warehouse_settings WHERE warehouse_id = ? AND key = 'label_templates'",
        (wid,),
    )
    return get_label_templates(conn, warehouse_id=wid)


def get_configured_default_language(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'default_language'"
    ).fetchone()
    if row is None:
        return None
    norm = i18n._normalize_lang(str(row["value"] or ""))
    return norm


def get_default_language(conn: sqlite3.Connection) -> str:
    return get_configured_default_language(conn) or i18n.DEFAULT_LANG


def _parse_active_currencies(raw_val: Any, base_currency: str = "USD") -> list[str]:
    """Parse active currencies JSON list, filter to valid ISO 4217 codes, deduplicate, and ensure base_currency is included."""
    parsed = raw_val
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val or "[]")
        except json.JSONDecodeError:
            parsed = []
    out: list[str] = []
    seen: set[str] = set()
    if isinstance(parsed, list):
        for item in parsed:
            if not isinstance(item, str):
                continue
            cur = item.strip().upper()
            if cur in VALID_ISO_CURRENCIES and cur not in seen:
                seen.add(cur)
                out.append(cur)
    if not out:
        out = list(SUPPORTED_CURRENCIES)
        seen = set(out)
    base = str(base_currency or "").strip().upper()
    if base in VALID_ISO_CURRENCIES and base not in seen:
        out.append(base)
    return out


def _parse_manual_exchange_rates(raw_val: Any) -> dict[str, float]:
    """Safely parse manual exchange rates JSON into {CUR: positive finite float}."""
    parsed = raw_val
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val or "{}")
        except json.JSONDecodeError:
            return {}
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, float] = {}
    for raw_k, raw_v in parsed.items():
        cur = str(raw_k or "").strip().upper()
        if cur not in VALID_ISO_CURRENCIES or raw_v is None or isinstance(raw_v, bool):
            continue
        try:
            val = float(raw_v.strip().replace(",", ".")) if isinstance(raw_v, str) else float(raw_v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(val) and val > 0:
            out[cur] = val
    return out


def get_public_settings(
    conn: sqlite3.Connection, warehouse_id: int = DEFAULT_WAREHOUSE_ID
) -> dict[str, Any]:
    wid = int(warehouse_id)
    raw = get_raw_settings(conn, warehouse_id=wid)
    out: dict[str, Any] = {}
    out["default_language"] = get_default_language(conn)
    raw_cur = (raw.get("base_currency") or DEFAULT_SETTINGS.get("base_currency", "USD")).strip().upper()
    out["base_currency"] = raw_cur if raw_cur in VALID_ISO_CURRENCIES else "USD"
    out["active_currencies"] = _parse_active_currencies(
        raw.get("active_currencies_json"), out["base_currency"]
    )
    raw_provider = (raw.get("exchange_rate_provider") or "frankfurter").strip().lower()
    out["exchange_rate_provider"] = (
        raw_provider if raw_provider in EXCHANGE_RATE_PROVIDERS else "frankfurter"
    )
    out["manual_exchange_rates"] = _parse_manual_exchange_rates(
        raw.get("manual_exchange_rates_json", "{}")
    )
    out["allow_public_registration"] = (
        raw.get("allow_public_registration", "true").strip().lower() == "true"
    )
    for key in BOOL_SETTING_KEYS:
        out[key] = raw.get(key, "false").strip().lower() == "true"
    feeds = get_rss_feeds(conn, warehouse_id=wid)
    out["rss_feeds"] = feeds
    out["rss_sources"] = [f["id"] for f in feeds if f.get("enabled")]
    out["custom_search_providers"] = get_search_providers(conn, warehouse_id=wid)
    out["label_templates"] = get_label_templates(conn, warehouse_id=wid)
    out["has_rebrickable_key"] = bool((raw.get("rebrickable_api_key") or "").strip())
    out["has_brickset_key"] = bool((raw.get("brickset_api_key") or "").strip())
    out["telegram_chat_id"] = str(raw.get("telegram_chat_id") or "").strip()
    out["has_discord_webhook"] = bool((raw.get("discord_webhook_url") or "").strip())
    out["has_telegram_bot_token"] = bool((raw.get("telegram_bot_token") or "").strip())
    return out


def update_settings(
    conn: sqlite3.Connection,
    updates: dict[str, Any],
    lang: str = "en",
    warehouse_id: int = DEFAULT_WAREHOUSE_ID,
    allow_global: bool = True,
) -> dict[str, Any]:
    if not allow_global and (
        "default_language" in updates or "allow_public_registration" in updates
    ):
        raise ForbiddenError(i18n.t("errors.forbidden", lang))

    wid = int(warehouse_id)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if "default_language" in updates:
        raw_lang = str(updates.get("default_language") or "").strip().lower()
        if raw_lang not in i18n.SUPPORTED_LANGS:
            raise ValueError(i18n.t("errors.invalid_language", lang))
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at) VALUES ('default_language', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (raw_lang, now_iso),
        )
    updated_active: list[str] | None = None
    if "active_currencies" in updates:
        raw_active = updates.get("active_currencies")
        if not isinstance(raw_active, list) or len(raw_active) == 0 or len(raw_active) > 30:
            raise ValueError(i18n.t("errors.invalid_currency", lang))
        normalized_active: list[str] = []
        seen_active: set[str] = set()
        for item in raw_active:
            if not isinstance(item, str):
                raise ValueError(i18n.t("errors.invalid_currency", lang))
            cur = item.strip().upper()
            if cur not in VALID_ISO_CURRENCIES:
                raise ValueError(i18n.t("errors.invalid_currency", lang))
            if cur not in seen_active:
                seen_active.add(cur)
                normalized_active.append(cur)
        conn.execute(
            """
            INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'active_currencies_json', ?, ?)
            ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (wid, json.dumps(normalized_active), now_iso),
        )
        updated_active = normalized_active
        if "base_currency" not in updates:
            cur_base_raw = (get_raw_settings(conn, warehouse_id=wid).get("base_currency") or DEFAULT_SETTINGS.get("base_currency", "USD")).strip().upper()
            if cur_base_raw not in seen_active:
                conn.execute(
                    """
                    INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'base_currency', ?, ?)
                    ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                    """,
                    (wid, normalized_active[0], now_iso),
                )
    if "base_currency" in updates:
        raw_cur = str(updates.get("base_currency") or "").strip().upper()
        if raw_cur not in VALID_ISO_CURRENCIES:
            raise ValueError(i18n.t("errors.invalid_currency", lang))
        conn.execute(
            """
            INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'base_currency', ?, ?)
            ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (wid, raw_cur, now_iso),
        )
        if updated_active is not None:
            current_active = list(updated_active)
        else:
            raw_ws = get_raw_settings(conn, warehouse_id=wid)
            current_active = _parse_active_currencies(raw_ws.get("active_currencies_json"), "")
        if raw_cur not in current_active:
            current_active.append(raw_cur)
            conn.execute(
                """
                INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'active_currencies_json', ?, ?)
                ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (wid, json.dumps(current_active), now_iso),
            )
    if "exchange_rate_provider" in updates:
        raw_provider = str(updates.get("exchange_rate_provider") or "").strip().lower()
        if raw_provider not in EXCHANGE_RATE_PROVIDERS:
            raise ValueError(i18n.t("errors.invalid_rate_provider", lang))
        conn.execute(
            """
            INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'exchange_rate_provider', ?, ?)
            ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (wid, raw_provider, now_iso),
        )
    if "manual_exchange_rates" in updates:
        raw_manual = updates.get("manual_exchange_rates")
        if not isinstance(raw_manual, dict):
            raise ValueError(i18n.t("errors.invalid_manual_rate", lang))
        normalized_rates: dict[str, float] = {}
        for raw_k, raw_v in raw_manual.items():
            cur = str(raw_k or "").strip().upper()
            if cur not in VALID_ISO_CURRENCIES:
                raise ValueError(i18n.t("errors.invalid_manual_rate", lang))
            if raw_v is None:
                continue
            if isinstance(raw_v, bool):
                raise ValueError(i18n.t("errors.invalid_manual_rate", lang))
            if isinstance(raw_v, str):
                cleaned = raw_v.strip().replace(",", ".")
                if not cleaned:
                    continue
                try:
                    rate_val = float(cleaned)
                except ValueError as exc:
                    raise ValueError(i18n.t("errors.invalid_manual_rate", lang)) from exc
            else:
                try:
                    rate_val = float(raw_v)
                except (TypeError, ValueError) as exc:
                    raise ValueError(i18n.t("errors.invalid_manual_rate", lang)) from exc
            if not math.isfinite(rate_val) or rate_val <= 0:
                raise ValueError(i18n.t("errors.invalid_manual_rate", lang))
            normalized_rates[cur] = rate_val
        conn.execute(
            """
            INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'manual_exchange_rates_json', ?, ?)
            ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (wid, json.dumps(normalized_rates, sort_keys=True), now_iso),
        )
    if "allow_public_registration" in updates:
        reg_str = "true" if bool(updates["allow_public_registration"]) else "false"
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at) VALUES ('allow_public_registration', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (reg_str, now_iso),
        )
    for key in BOOL_SETTING_KEYS:
        if key in updates:
            val_str = "true" if bool(updates[key]) else "false"
            conn.execute(
                """
                INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, ?, ?, ?)
                ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (wid, key, val_str, now_iso),
            )
    if "rss_sources" in updates:
        raw_sources = updates["rss_sources"]
        if isinstance(raw_sources, list):
            enabled_set = {str(s).strip() for s in raw_sources if str(s).strip()}
        elif isinstance(raw_sources, str):
            try:
                parsed = json.loads(raw_sources)
                enabled_set = (
                    {str(s).strip() for s in parsed if str(s).strip()}
                    if isinstance(parsed, list)
                    else set()
                )
            except json.JSONDecodeError:
                enabled_set = set()
        else:
            enabled_set = set()
        feeds = get_rss_feeds(conn, warehouse_id=wid)
        for feed in feeds:
            feed["enabled"] = feed["id"] in enabled_set
        _save_rss_feeds(conn, feeds, warehouse_id=wid)
    if "telegram_chat_id" in updates:
        raw_chat_id = updates.get("telegram_chat_id")
        chat_id_str = "" if raw_chat_id is None else str(raw_chat_id).strip()
        if len(chat_id_str) > 64 or not _TELEGRAM_CHAT_ID_RE.match(chat_id_str):
            raise ValueError(i18n.t("errors.invalid_webhook_url", lang))
        conn.execute(
            """
            INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, 'telegram_chat_id', ?, ?)
            ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (wid, chat_id_str, now_iso),
        )
    for key in SECRET_SETTING_KEYS:
        if key not in updates:
            continue
        raw_val = updates[key]
        if raw_val == "__KEEP__":
            continue
        val_str = "" if raw_val is None else str(raw_val).strip()
        if val_str == "__CLEAR__":
            val_str = ""
        elif key == "discord_webhook_url" and val_str:
            import integrations

            try:
                val_str = integrations.validate_discord_webhook_url(val_str)
            except ValueError as exc:
                raise ValueError(i18n.t("errors.invalid_webhook_url", lang)) from exc
        elif key == "telegram_bot_token" and val_str:
            if len(val_str) > 128:
                raise ValueError(i18n.t("errors.invalid_webhook_url", lang))
        conn.execute(
            """
            INSERT INTO warehouse_settings (warehouse_id, key, value, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(warehouse_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (wid, key, val_str, now_iso),
        )
    return get_public_settings(conn, warehouse_id=wid)


def slugify_brand_name(name: str) -> str:
    """Convert a brand name into an ASCII lowercase filename slug."""
    ascii_text = str(name or "").translate(_BRAND_SLUG_TRANS).lower()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")
    return slug[:40].strip("_") or "inventory"


def _normalize_localized_texts(raw_val: Any, max_len: int) -> dict[str, str]:
    parsed = raw_val
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val or "{}")
        except json.JSONDecodeError:
            parsed = {}
    out: dict[str, str] = {}
    if isinstance(parsed, dict):
        for raw_k, raw_v in parsed.items():
            k = str(raw_k or "").strip().lower()
            if k and _LANG_CODE_RE.match(k):
                v = str(raw_v or "").strip()[:max_len]
                if v:
                    out[k] = v
    return out


def get_branding(conn: sqlite3.Connection) -> dict[str, Any]:
    raw = get_raw_settings(conn)
    out: dict[str, Any] = {}
    for field, db_key in BRANDING_DB_KEYS.items():
        val = raw.get(db_key)
        out[field] = DEFAULT_BRANDING[field] if val is None else str(val)
    if not out["brand_name"].strip():
        out["brand_name"] = DEFAULT_BRANDING["brand_name"]
    if not _HEX_COLOR_RE.match(out["theme_color"]):
        out["theme_color"] = DEFAULT_BRANDING["theme_color"]
    else:
        out["theme_color"] = out["theme_color"].lower()
    logo_id = out["logo_photo_id"].strip()
    if logo_id and not (PHOTO_ID_RE.match(logo_id) and photo_exists(conn, logo_id)):
        logo_id = ""
    out["logo_photo_id"] = logo_id
    out["logo_url"] = f"/api/photos/{logo_id}" if logo_id else ""
    out["file_slug"] = slugify_brand_name(out["brand_name"])

    if "brand_taglines_json" in raw:
        taglines = _normalize_localized_texts(raw["brand_taglines_json"], 240)
    else:
        taglines = {"tr": DEFAULT_BRANDING["tagline_tr"], "en": DEFAULT_BRANDING["tagline_en"]}
        for lc, dbk in (("tr", "brand_tagline_tr"), ("en", "brand_tagline_en")):
            if dbk in raw:
                v = str(raw[dbk] or "").strip()[:240]
                if v:
                    taglines[lc] = v
                else:
                    taglines.pop(lc, None)

    if "brand_disclaimers_json" in raw:
        disclaimers = _normalize_localized_texts(raw["brand_disclaimers_json"], 600)
    else:
        disclaimers = {"tr": DEFAULT_BRANDING["disclaimer_tr"], "en": DEFAULT_BRANDING["disclaimer_en"]}
        for lc, dbk in (("tr", "brand_disclaimer_tr"), ("en", "brand_disclaimer_en")):
            if dbk in raw:
                v = str(raw[dbk] or "").strip()[:600]
                if v:
                    disclaimers[lc] = v
                else:
                    disclaimers.pop(lc, None)

    out.pop("taglines_json", None)
    out.pop("disclaimers_json", None)
    out["taglines"] = taglines
    out["disclaimers"] = disclaimers
    out["tagline_tr"] = taglines.get("tr", "")
    out["tagline_en"] = taglines.get("en", "")
    out["disclaimer_tr"] = disclaimers.get("tr", "")
    out["disclaimer_en"] = disclaimers.get("en", "")
    return out


def update_branding(
    conn: sqlite3.Connection, updates: dict[str, Any], lang: str = "en"
) -> dict[str, Any]:
    current = get_branding(conn)
    old_logo_id = current["logo_photo_id"]
    validated: dict[str, str] = {}

    if "brand_name" in updates:
        brand_name = str(updates.get("brand_name") or "").strip()[:80]
        if not brand_name:
            raise ValueError(i18n.t("errors.brand_name_required", lang))
        validated["brand_name"] = brand_name

    taglines_touched = any(k in updates for k in ("taglines", "tagline_tr", "tagline_en"))
    if taglines_touched:
        if isinstance(updates.get("taglines"), dict):
            next_taglines = _normalize_localized_texts(updates["taglines"], 240)
        else:
            next_taglines = dict(current.get("taglines") or {})
            for lc, key in (("tr", "tagline_tr"), ("en", "tagline_en")):
                if key in updates:
                    v = str(updates.get(key) or "").strip()[:240]
                    if v:
                        next_taglines[lc] = v
                    else:
                        next_taglines.pop(lc, None)
        validated["taglines_json"] = json.dumps(next_taglines, ensure_ascii=False)
        validated["tagline_tr"] = next_taglines.get("tr", "")
        validated["tagline_en"] = next_taglines.get("en", "")

    if "theme_color" in updates:
        raw_color = str(updates.get("theme_color") or "").strip()
        if not raw_color:
            validated["theme_color"] = DEFAULT_BRANDING["theme_color"]
        elif not _HEX_COLOR_RE.match(raw_color):
            raise ValueError(i18n.t("errors.invalid_theme_color", lang))
        else:
            validated["theme_color"] = raw_color.lower()

    if "logo_photo_id" in updates:
        logo_id = str(updates.get("logo_photo_id") or "").strip()
        if logo_id:
            if not PHOTO_ID_RE.match(logo_id):
                raise ValueError(i18n.t("errors.invalid_photo_id", lang))
            if not photo_exists(conn, logo_id):
                raise ValueError(i18n.t("errors.photo_not_found", lang))
        validated["logo_photo_id"] = logo_id

    if "operator_name" in updates:
        validated["operator_name"] = str(updates.get("operator_name") or "").strip()[:120]

    if "contact_email" in updates:
        email = str(updates.get("contact_email") or "").strip()[:160]
        if email and not _EMAIL_RE.match(email):
            raise ValueError(i18n.t("errors.invalid_contact_email", lang))
        validated["contact_email"] = email

    if "social_url" in updates:
        social_url = str(updates.get("social_url") or "").strip()[:300]
        if social_url:
            parsed = urllib.parse.urlparse(social_url)
            if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                raise ValueError(i18n.t("errors.invalid_social_url", lang))
        validated["social_url"] = social_url

    disclaimers_touched = any(k in updates for k in ("disclaimers", "disclaimer_tr", "disclaimer_en"))
    if disclaimers_touched:
        if isinstance(updates.get("disclaimers"), dict):
            next_disclaimers = _normalize_localized_texts(updates["disclaimers"], 600)
        else:
            next_disclaimers = dict(current.get("disclaimers") or {})
            for lc, key in (("tr", "disclaimer_tr"), ("en", "disclaimer_en")):
                if key in updates:
                    v = str(updates.get(key) or "").strip()[:600]
                    if v:
                        next_disclaimers[lc] = v
                    else:
                        next_disclaimers.pop(lc, None)
        validated["disclaimers_json"] = json.dumps(next_disclaimers, ensure_ascii=False)
        validated["disclaimer_tr"] = next_disclaimers.get("tr", "")
        validated["disclaimer_en"] = next_disclaimers.get("en", "")

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for field, val_str in validated.items():
        db_key = BRANDING_DB_KEYS[field]
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (db_key, val_str, now_iso),
        )

    if (
        "logo_photo_id" in validated
        and old_logo_id
        and validated["logo_photo_id"] != old_logo_id
    ):
        delete_photo_if_unused(conn, old_logo_id)

    return get_branding(conn)


def reset_branding(conn: sqlite3.Connection) -> dict[str, Any]:
    old_logo_id = get_branding(conn)["logo_photo_id"]
    placeholders = ",".join("?" for _ in BRANDING_DB_KEYS)
    conn.execute(
        f"DELETE FROM app_settings WHERE key IN ({placeholders})",
        tuple(BRANDING_DB_KEYS.values()),
    )
    if old_logo_id:
        delete_photo_if_unused(conn, old_logo_id)
    return get_branding(conn)
