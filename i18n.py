"""Zero-dependency backend internationalization (i18n) loader and translator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SUPPORTED_LANGS: tuple[str, ...] = ("en", "tr")
DEFAULT_LANG: str = "en"

_LEGACY_VALUE_ALIASES: dict[str, str] = {
    "yeni / sıfır": "Very Good",
    "yeni / sifir": "Very Good",
    "new / mint": "Very Good",
    "bilinmiyor": "UNKNOWN",
    "bılınmıyor": "UNKNOWN",
}


def _tr_lower(text: str) -> str:
    """Turkish-aware lowercase conversion handling İ -> i and I -> ı."""
    return text.replace("İ", "i").replace("I", "ı").lower()

LOCALES_DIR: Path = Path(__file__).resolve().parent / "public" / "locales"

_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _normalize_lang(code: str | None) -> str | None:
    if not code:
        return None
    primary = code.strip().lower().split("-", 1)[0].split("_", 1)[0]
    if primary in SUPPORTED_LANGS:
        return primary
    return None


def negotiate_lang(
    query_lang: str | list[str] | None = None,
    accept_language: str | None = None,
    default_lang: str = DEFAULT_LANG,
) -> str:
    """Determine request language from ?lang= query param, Accept-Language header, or default."""
    fallback = _normalize_lang(default_lang) or DEFAULT_LANG
    if isinstance(query_lang, list):
        q_val = query_lang[0] if query_lang else None
    else:
        q_val = query_lang
    resolved = _normalize_lang(q_val)
    if resolved:
        return resolved

    if accept_language:
        candidates: list[tuple[float, int, str]] = []
        for idx, part in enumerate(accept_language.split(",")):
            item = part.strip()
            if not item:
                continue
            pieces = item.split(";")
            lang_code = _normalize_lang(pieces[0])
            if not lang_code:
                continue
            q = 1.0
            for param in pieces[1:]:
                p = param.strip().lower()
                if p.startswith("q="):
                    try:
                        q = float(p[2:])
                    except ValueError:
                        q = 0.0
            if q > 0:
                candidates.append((-q, idx, lang_code))
        if candidates:
            candidates.sort()
            return candidates[0][2]

    return fallback


def load_locale(lang: str = DEFAULT_LANG) -> dict[str, Any]:
    """Load locale JSON from public/locales/{lang}.json with mtime-based cache."""
    resolved = _normalize_lang(lang) or DEFAULT_LANG
    path = LOCALES_DIR / f"{resolved}.json"
    if not path.exists():
        resolved = DEFAULT_LANG
        path = LOCALES_DIR / f"{resolved}.json"
    mtime = path.stat().st_mtime
    cached = _CACHE.get(resolved)
    if cached and cached[0] == mtime:
        return cached[1]
    data = json.loads(path.read_text(encoding="utf-8"))
    _CACHE[resolved] = (mtime, data)
    return data


def _lookup_path(data: dict[str, Any], key: str) -> Any:
    curr: Any = data
    for segment in key.split("."):
        if isinstance(curr, dict) and segment in curr:
            curr = curr[segment]
        else:
            return None
    return curr


def get_entry(key: str, lang: str = DEFAULT_LANG) -> Any:
    """Return raw locale entry (str, list, or dict) by dotted key."""
    val = _lookup_path(load_locale(lang), key)
    if val is None and lang != DEFAULT_LANG:
        val = _lookup_path(load_locale(DEFAULT_LANG), key)
    return val


def t(key: str, lang: str = DEFAULT_LANG, **kwargs: Any) -> str:
    """Translate a dotted key with optional {placeholder} formatting."""
    val = get_entry(key, lang)
    if not isinstance(val, str):
        return key
    if kwargs:
        try:
            return val.format(**kwargs)
        except (KeyError, ValueError):
            return val
    return val


def translate_value(value: str, lang: str = DEFAULT_LANG) -> str:
    """Translate a canonical lookup/status value into the target language."""
    if not value:
        return value
    mapping = load_locale(lang).get("lookupValues", {})
    if isinstance(mapping, dict):
        if value in mapping:
            return str(mapping[value])
        canonical = canonicalize_value(value)
        if canonical in mapping:
            return str(mapping[canonical])
    return value


def translate_category(category: str, lang: str = DEFAULT_LANG) -> str:
    """Translate a canonical lookup category name into the target language."""
    if not category:
        return category
    mapping = load_locale(lang).get("lookupCategories", {})
    if isinstance(mapping, dict):
        if category in mapping:
            return str(mapping[category])
        canonical = canonicalize_category(category)
        if canonical in mapping:
            return str(mapping[canonical])
    return category


def canonicalize_value(value: str) -> str:
    """Map an English or localized (e.g. TR) lookup value back to its canonical English DB value."""
    clean = (value or "").strip()
    if not clean:
        return clean
    en_values = load_locale("en").get("lookupValues", {})
    clean_low = clean.lower()
    clean_tr_low = _tr_lower(clean)
    if isinstance(en_values, dict):
        if clean in en_values:
            return clean
        for canonical, localized in en_values.items():
            if canonical.lower() == clean_low or (
                isinstance(localized, str) and localized.lower() == clean_low
            ):
                return canonical
    alias = _LEGACY_VALUE_ALIASES.get(clean_tr_low) or _LEGACY_VALUE_ALIASES.get(clean_low)
    if alias:
        return alias
    for lang in SUPPORTED_LANGS:
        mapping = load_locale(lang).get("lookupValues", {})
        if isinstance(mapping, dict):
            for canonical, localized in mapping.items():
                if isinstance(localized, str) and (
                    localized.lower() == clean_low or _tr_lower(localized) == clean_tr_low
                ):
                    return canonical
    return clean


def canonicalize_category(category: str) -> str:
    """Map an English or localized (e.g. TR) lookup category back to its canonical English DB category."""
    clean = (category or "").strip()
    if not clean:
        return clean
    en_cats = load_locale("en").get("lookupCategories", {})
    clean_low = clean.lower()
    clean_tr_low = _tr_lower(clean)
    if isinstance(en_cats, dict):
        if clean in en_cats:
            return clean
        for canonical, localized in en_cats.items():
            if canonical.lower() == clean_low or (
                isinstance(localized, str) and localized.lower() == clean_low
            ):
                return canonical
    for lang in SUPPORTED_LANGS:
        mapping = load_locale(lang).get("lookupCategories", {})
        if isinstance(mapping, dict):
            for canonical, localized in mapping.items():
                if isinstance(localized, str) and (
                    localized.lower() == clean_low or _tr_lower(localized) == clean_tr_low
                ):
                    return canonical
    return clean
