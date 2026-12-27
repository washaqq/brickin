"""Comprehensive i18n, anti-stale-cache, and zero-hardcoded-text QA audit tests."""

from __future__ import annotations

import base64
import csv
import html as html_mod
import http.client
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import excel_importer
import i18n
import server

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"
LOCALES_DIR = PUBLIC_DIR / "locales"

TR_ACCENT_RE = re.compile(r"[çğışöüÇĞİÖŞÜ]")
PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def _iter_frontend_js_files() -> list[Path]:
    files = [PUBLIC_DIR / "i18n.js"]
    js_dir = PUBLIC_DIR / "js"
    if js_dir.exists():
        files.extend(sorted(js_dir.rglob("*.js")))
    return files


def _iter_modular_css_files() -> list[Path]:
    styles_dir = PUBLIC_DIR / "styles"
    if not styles_dir.exists():
        return []
    return sorted(styles_dir.rglob("*.css"))


def _iter_backend_py_files() -> list[Path]:
    files: list[Path] = []
    for name in ("server.py", "db.py", "excel_importer.py", "integrations.py", "i18n.py"):
        p = ROOT_DIR / name
        if p.exists():
            files.append(p)
    backend_dir = ROOT_DIR / "backend"
    if backend_dir.exists():
        files.extend(sorted(backend_dir.rglob("*.py")))
    return files


def _flatten_locale(obj: Any, prefix: str = "") -> dict[str, str]:
    """Recursively flatten a locale JSON object into dotted key -> leaf string pairs."""
    out: dict[str, str] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            full_key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.update(_flatten_locale(v, full_key))
            elif isinstance(v, list):
                for idx, item in enumerate(v):
                    out[f"{full_key}[{idx}]"] = str(item) if item is not None else ""
            else:
                out[full_key] = "" if v is None else str(v)
    return out


def _key_exists(data: dict[str, Any], dotted_key: str) -> bool:
    if dotted_key in data:
        return True
    cur: Any = data
    for seg in dotted_key.split("."):
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        else:
            return False
    return cur is not None


class _IndexHtmlAuditParser(HTMLParser):
    """HTMLParser that audits visible text nodes and translatable attributes for data-i18n*."""

    IGNORED_TEXT = {"0", "×", "TR", "EN", "-", "—", "/", "•", "|"}
    SKIP_TAGS = {"script", "style"}
    ATTR_PAIRS = (
        ("placeholder", "data-i18n-placeholder"),
        ("title", "data-i18n-title"),
        ("aria-label", "data-i18n-aria-label"),
    )

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, dict[str, str | None], int]] = []
        self.used_keys: list[tuple[int, str, str]] = []
        self.missing_text_i18n: list[tuple[int, str, str]] = []
        self.missing_attr_i18n: list[tuple[int, str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line, _ = self.getpos()
        attr_map = dict(attrs)
        for key_attr in (
            "data-i18n",
            "data-i18n-placeholder",
            "data-i18n-title",
            "data-i18n-aria-label",
        ):
            val = attr_map.get(key_attr)
            if val:
                self.used_keys.append((line, key_attr, val))

        for raw_attr, i18n_attr in self.ATTR_PAIRS:
            raw_val = (attr_map.get(raw_attr) or "").strip()
            if raw_val and raw_val not in self.IGNORED_TEXT:
                if not attr_map.get(i18n_attr):
                    self.missing_attr_i18n.append((line, tag, raw_attr, raw_val))

        self.stack.append((tag.lower(), attr_map, line))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx][0] == t:
                del self.stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if not text or text in self.IGNORED_TEXT:
            return
        if any(t in self.SKIP_TAGS for t, _, _ in self.stack):
            return
        # Title tag is dynamically translated via document.title = t("app.title")
        if self.stack and self.stack[-1][0] == "title":
            return
        has_i18n = any(bool(attrs.get("data-i18n")) for _, attrs, _ in self.stack)
        if not has_i18n:
            line, _ = self.getpos()
            tag = self.stack[-1][0] if self.stack else "root"
            self.missing_text_i18n.append((line, tag, text))


class I18nStaticAuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tr_data = json.loads((LOCALES_DIR / "tr.json").read_text(encoding="utf-8"))
        cls.en_data = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
        cls.tr_flat = _flatten_locale(cls.tr_data)
        cls.en_flat = _flatten_locale(cls.en_data)

    def test_locale_key_parity_placeholders_and_no_turkish_in_en(self) -> None:
        tr_keys = set(self.tr_flat.keys())
        en_keys = set(self.en_flat.keys())
        missing_in_en = sorted(tr_keys - en_keys)
        missing_in_tr = sorted(en_keys - tr_keys)
        self.assertEqual(missing_in_en, [], f"Keys missing in en.json: {missing_in_en}")
        self.assertEqual(missing_in_tr, [], f"Keys missing in tr.json: {missing_in_tr}")

        # Zero empty strings in both locales
        empty_tr = [k for k, v in self.tr_flat.items() if not v.strip()]
        empty_en = [k for k, v in self.en_flat.items() if not v.strip()]
        self.assertEqual(empty_tr, [], f"Empty values in tr.json: {empty_tr}")
        self.assertEqual(empty_en, [], f"Empty values in en.json: {empty_en}")

        # Identical {placeholder} sets for every key
        placeholder_mismatches = []
        for k in sorted(tr_keys):
            tr_ph = set(PLACEHOLDER_RE.findall(self.tr_flat[k]))
            en_ph = set(PLACEHOLDER_RE.findall(self.en_flat[k]))
            if tr_ph != en_ph:
                placeholder_mismatches.append((k, sorted(tr_ph), sorted(en_ph)))
        self.assertEqual(
            placeholder_mismatches,
            [],
            f"Placeholder mismatches between tr.json and en.json: {placeholder_mismatches}",
        )

        # Zero Turkish accented characters in en.json values
        tr_leaks_in_en = [
            (k, v) for k, v in self.en_flat.items() if TR_ACCENT_RE.search(v)
        ]
        self.assertEqual(
            tr_leaks_in_en,
            [],
            f"Turkish accented characters leaked into en.json: {tr_leaks_in_en}",
        )

    def test_all_lookup_categories_and_values_covered(self) -> None:
        expected_extra_values = {
            "On Loan",
            "Returned",
            "Active",
            "Removed",
            "Erroneous Entry (Delete Permanently)",
        }
        expected_categories = set(db.DEFAULT_LOOKUPS.keys())
        expected_values = set(expected_extra_values)
        for vals in db.DEFAULT_LOOKUPS.values():
            expected_values.update(vals)

        for lang_name, data in (("tr.json", self.tr_data), ("en.json", self.en_data)):
            cats = data.get("lookupCategories", {})
            vals = data.get("lookupValues", {})
            missing_cats = sorted(expected_categories - set(cats.keys()))
            missing_vals = sorted(expected_values - set(vals.keys()))
            self.assertEqual(
                missing_cats, [], f"Missing lookupCategories in {lang_name}: {missing_cats}"
            )
            self.assertEqual(
                missing_vals, [], f"Missing lookupValues in {lang_name}: {missing_vals}"
            )

    def test_all_color_families_and_shades_covered(self) -> None:
        expected_families = set(db.COLOR_FAMILIES)
        self.assertEqual(len(expected_families), 14)
        expected_shades: set[str] = set()
        for shades in db.COLOR_FAMILY_SHADES.values():
            expected_shades.update(shades)

        for lang_name, data in (("tr.json", self.tr_data), ("en.json", self.en_data)):
            fams = data.get("colorFamilies", {})
            shades = data.get("colorShades", {})
            self.assertEqual(
                sorted(expected_families - set(fams.keys())),
                [],
                f"Missing colorFamilies in {lang_name}",
            )
            self.assertEqual(
                sorted(expected_shades - set(shades.keys())),
                [],
                f"Missing colorShades in {lang_name}",
            )
            for k, v in fams.items():
                self.assertTrue(isinstance(v, str) and v.strip(), f"Empty colorFamilies.{k} in {lang_name}")
                if lang_name == "en.json":
                    self.assertIsNone(TR_ACCENT_RE.search(v), f"Turkish char in en colorFamilies.{k}: {v}")
            for k, v in shades.items():
                self.assertTrue(isinstance(v, str) and v.strip(), f"Empty colorShades.{k} in {lang_name}")
                if lang_name == "en.json":
                    self.assertIsNone(TR_ACCENT_RE.search(v), f"Turkish char in en colorShades.{k}: {v}")

    def test_all_used_keys_exist_in_both_locales(self) -> None:
        # 1. public/index.html data-i18n* keys
        html_text = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
        parser = _IndexHtmlAuditParser()
        parser.feed(html_text)
        missing_html = []
        for line, attr, key in parser.used_keys:
            if not _key_exists(self.tr_data, key) or not _key_exists(self.en_data, key):
                missing_html.append((line, attr, key))
        self.assertEqual(missing_html, [], f"Missing HTML i18n keys: {missing_html}")

        # 2. All frontend JS files (public/i18n.js + public/js/**/*.js) t("...") / I18n.t("...") calls
        js_key_re = re.compile(r"""(?:\bI18n\.t|\bt)\(\s*(['"])([a-zA-Z0-9_.-]+)\1""")
        missing_js = []
        js_files = _iter_frontend_js_files()
        self.assertGreater(len(js_files), 1, "Expected modular JS files under public/js/")
        for js_file in js_files:
            rel = js_file.relative_to(ROOT_DIR).as_posix()
            for lineno, line in enumerate(
                js_file.read_text(encoding="utf-8").splitlines(), start=1
            ):
                for m in js_key_re.finditer(line):
                    key = m.group(2)
                    if not _key_exists(self.tr_data, key) or not _key_exists(self.en_data, key):
                        missing_js.append((rel, lineno, key))
        self.assertEqual(missing_js, [], f"Missing JS i18n keys: {missing_js}")

        # 3. All backend Python files (root + backend/**/*.py) i18n.t("...") / i18n.get_entry("...") calls
        py_key_re = re.compile(r"""\bi18n\.(?:t|get_entry)\(\s*(['"])([a-zA-Z0-9_.-]+)\1""")
        missing_py = []
        for py_file in _iter_backend_py_files():
            rel = py_file.relative_to(ROOT_DIR).as_posix()
            for lineno, line in enumerate(
                py_file.read_text(encoding="utf-8").splitlines(), start=1
            ):
                for m in py_key_re.finditer(line):
                    key = m.group(2)
                    if not _key_exists(self.tr_data, key) or not _key_exists(self.en_data, key):
                        missing_py.append((rel, lineno, key))
        self.assertEqual(missing_py, [], f"Missing Python i18n keys: {missing_py}")

    def test_zero_hardcoded_text_in_index_html(self) -> None:
        html_text = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
        parser = _IndexHtmlAuditParser()
        parser.feed(html_text)
        self.assertEqual(
            parser.missing_text_i18n,
            [],
            f"Hardcoded visible text without data-i18n in public/index.html: {parser.missing_text_i18n}",
        )
        self.assertEqual(
            parser.missing_attr_i18n,
            [],
            f"Hardcoded attributes without data-i18n-* in public/index.html: {parser.missing_attr_i18n}",
        )

    def test_zero_hardcoded_turkish_ui_strings_in_app_js(self) -> None:
        # Allowed canonical DB enum / color / lookup strings across public/js/**/*.js
        canonical_values: set[str] = {
            "UNKNOWN",
            "reset",
            "DELETE",
            "delete",
            "Active",
            "Removed",
            "On Loan",
            "Returned",
            "Erroneous Entry (Delete Permanently)",
            "Unknown Set",
            "Loose Part",
            "Unknown Set / General",
            "Not in Sets",
            "Color Shades",
        }
        canonical_values.update(db.DEFAULT_LOOKUPS.keys())
        for vals in db.DEFAULT_LOOKUPS.values():
            canonical_values.update(vals)

        leaks: list[tuple[str, int, str]] = []
        string_lit_re = re.compile(r"""(['"`])((?:\\.|(?!\1).)*)\1""")
        modular_js_files = sorted((PUBLIC_DIR / "js").rglob("*.js"))
        self.assertGreater(len(modular_js_files), 0, "Expected modular JS files under public/js/")
        for js_file in modular_js_files:
            rel = js_file.relative_to(ROOT_DIR).as_posix()
            js_lines = js_file.read_text(encoding="utf-8").splitlines()
            in_color_map = False
            for lineno, line in enumerate(js_lines, start=1):
                stripped = line.strip()
                if stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*"):
                    continue
                if "COLOR_MAP" in line and "{" in line:
                    in_color_map = True
                    continue
                if in_color_map:
                    if stripped == "};":
                        in_color_map = False
                    continue
                if "trLower" in line and ".replace(" in line:
                    continue

                for m in string_lit_re.finditer(line):
                    lit = m.group(2)
                    if not TR_ACCENT_RE.search(lit):
                        continue
                    if lit in canonical_values:
                        continue
                    cleaned = re.sub(r"\$\{[^}]*\}", "", lit)
                    cleaned = re.sub(r'\bvalue="BİLİNMİYOR"', "", cleaned)
                    if not TR_ACCENT_RE.search(cleaned):
                        continue
                    leaks.append((rel, lineno, lit))

        self.assertEqual(
            leaks,
            [],
            f"Hardcoded Turkish UI strings found in public/js/**/*.js: {leaks}",
        )

    def test_zero_hardcoded_turkish_errors_in_backend(self) -> None:
        error_call_re = re.compile(
            r"""(?:raise\s+(?:ValueError|PayloadTooLargeError)\s*\(|"error"\s*:\s*)([^\n)]*)"""
        )
        leaks: list[tuple[str, int, str]] = []
        for py_file in _iter_backend_py_files():
            rel = py_file.relative_to(ROOT_DIR).as_posix()
            lines = py_file.read_text(encoding="utf-8").splitlines()
            for lineno, line in enumerate(lines, start=1):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                if error_call_re.search(line):
                    snippet = line
                    if lineno < len(lines) and "(" in line and ")" not in line:
                        snippet += " " + lines[lineno]
                    if TR_ACCENT_RE.search(snippet):
                        leaks.append((rel, lineno, snippet.strip()))
        self.assertEqual(
            leaks,
            [],
            f"Hardcoded Turkish error text found in backend: {leaks}",
        )

    def test_sw_js_anti_stale_cache_and_bilingual_rules(self) -> None:
        sw_text = (PUBLIC_DIR / "sw.js").read_text(encoding="utf-8")
        self.assertNotIn("stale-while-revalidate", sw_text.lower())
        self.assertIn("handleStaticNetworkFirst", sw_text)
        self.assertIn("handleApiNetworkFirst", sw_text)
        self.assertIn("'/i18n.js'", sw_text)
        self.assertIn("'/locales/tr.json'", sw_text)
        self.assertIn("'/locales/en.json'", sw_text)
        self.assertIn("Accept-Language", sw_text)
        self.assertIn("error_code", sw_text)
        self.assertIn("OFFLINE_MUTATION", sw_text)
        self.assertIn("OFFLINE_NO_CACHE", sw_text)

        # Legacy monolith public/app.js must be removed and not precached
        self.assertFalse((PUBLIC_DIR / "app.js").exists(), "Legacy public/app.js should be removed")
        self.assertNotIn("'/app.js'", sw_text)
        self.assertNotIn('"/app.js"', sw_text)

        # Every modular JS and CSS file on disk must be in APP_SHELL_URLS
        for asset in [*_iter_frontend_js_files(), *_iter_modular_css_files()]:
            web_path = "/" + asset.relative_to(PUBLIC_DIR).as_posix()
            self.assertTrue(
                f"'{web_path}'" in sw_text or f'"{web_path}"' in sw_text,
                f"Asset {web_path} is missing from public/sw.js APP_SHELL_URLS",
            )

    def test_zero_onclick_and_zero_raw_visible_file_inputs(self) -> None:
        # 1. Zero inline onclick= across index.html and all frontend JS files
        html_and_js = [PUBLIC_DIR / "index.html", *_iter_frontend_js_files()]
        for fpath in html_and_js:
            rel = fpath.relative_to(ROOT_DIR).as_posix()
            content = fpath.read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"\bonclick\s*=", content, re.IGNORECASE),
                f"Inline onclick= found in {rel}",
            )

        # 2. Every <input type="file"> must be hidden (.sr-only or hidden)
        file_input_re = re.compile(r"<input\b[^>]*\btype\s*=\s*['\"]file['\"][^>]*>", re.IGNORECASE)
        visible_file_inputs: list[tuple[str, str]] = []
        for fpath in html_and_js:
            rel = fpath.relative_to(ROOT_DIR).as_posix()
            content = fpath.read_text(encoding="utf-8")
            for m in file_input_re.finditer(content):
                tag = m.group(0)
                if not re.search(r"\b(sr-only|hidden)\b", tag):
                    visible_file_inputs.append((rel, tag))
        self.assertEqual(
            visible_file_inputs,
            [],
            f"Visible raw <input type='file'> found: {visible_file_inputs}",
        )

    def test_all_frontend_js_syntax_valid_with_node_check(self) -> None:
        for js_file in _iter_frontend_js_files():
            proc = subprocess.run(
                ["node", "--check", str(js_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"node --check failed for {js_file.relative_to(ROOT_DIR).as_posix()}: {proc.stderr}",
            )

    def test_external_ecosystem_links_and_label_studio_assets(self) -> None:
        # 1. Zero bukabricks references across public JS, locales, and index.html
        scan_files = [
            PUBLIC_DIR / "index.html",
            *sorted(LOCALES_DIR.glob("*.json")),
            *_iter_frontend_js_files(),
        ]
        buka_hits = [
            f.relative_to(ROOT_DIR).as_posix()
            for f in scan_files
            if "bukabricks" in f.read_text(encoding="utf-8").lower()
        ]
        self.assertEqual(buka_hits, [], f"Found forbidden bukabricks references in: {buka_hits}")

        # 2. BricksDirect TR/EN and WeBuyBricks UK URLs in backend/db_core.py (unified DEFAULT_SEARCH_PROVIDERS)
        db_core_text = (ROOT_DIR / "backend" / "db_core.py").read_text(encoding="utf-8")
        self.assertIn("bricksdirect.com.tr/tr/arama?s=", db_core_text)
        self.assertIn("bricksdirect.com.tr/en/search?s=", db_core_text)
        self.assertIn("https://www.webuybricks.co.uk/", db_core_text)
        self.assertNotIn("bricksdirect.com/tr/search", db_core_text)
        self.assertNotIn("webuybricks.com/search", db_core_text)

        # 3. Label studio, QR, barcode, calendar, auth, reports & LDraw 3D modules exist & precached in sw.js (app-shell-v55)
        labels_js = PUBLIC_DIR / "js" / "modals" / "labels.js"
        barcode_js = PUBLIC_DIR / "js" / "barcode.js"
        calendar_js = PUBLIC_DIR / "js" / "calendar.js"
        qr_js = PUBLIC_DIR / "js" / "qrcode.js"
        ldraw_3d_js = PUBLIC_DIR / "js" / "ldraw_3d.js"
        settings_js = PUBLIC_DIR / "js" / "views" / "settings.js"
        auth_js = PUBLIC_DIR / "js" / "views" / "auth.js"
        reports_js = PUBLIC_DIR / "js" / "views" / "reports.js"
        reports_css = PUBLIC_DIR / "styles" / "reports.css"
        self.assertTrue(labels_js.exists(), "Expected public/js/modals/labels.js to exist")
        self.assertTrue(barcode_js.exists(), "Expected public/js/barcode.js to exist")
        self.assertTrue(calendar_js.exists(), "Expected public/js/calendar.js to exist")
        self.assertTrue(qr_js.exists(), "Expected public/js/qrcode.js to exist")
        self.assertTrue(ldraw_3d_js.exists(), "Expected public/js/ldraw_3d.js to exist")
        self.assertTrue(settings_js.exists(), "Expected public/js/views/settings.js to exist")
        self.assertTrue(auth_js.exists(), "Expected public/js/views/auth.js to exist")
        self.assertTrue(reports_js.exists(), "Expected public/js/views/reports.js to exist")
        self.assertTrue(reports_css.exists(), "Expected public/styles/reports.css to exist")
        sw_text = (PUBLIC_DIR / "sw.js").read_text(encoding="utf-8")
        self.assertIn("app-shell-v55", sw_text)
        self.assertIn("'/js/tab_init.js'", sw_text)
        self.assertIn("app-api-v2", sw_text)
        self.assertIn("app-photos-v1", sw_text)
        self.assertIn("'/api/admin/'", sw_text)
        self.assertIn("'/api/reports/'", sw_text)
        self.assertIn("'/js/modals/labels.js'", sw_text)
        self.assertIn("'/js/barcode.js'", sw_text)
        self.assertIn("'/js/calendar.js'", sw_text)
        self.assertIn("'/js/qrcode.js'", sw_text)
        self.assertIn("'/js/ldraw_3d.js'", sw_text)
        self.assertIn("'/js/views/settings.js'", sw_text)
        self.assertIn("'/js/views/auth.js'", sw_text)
        self.assertIn("'/js/views/reports.js'", sw_text)
        self.assertIn("'/styles/reports.css'", sw_text)

    def test_zero_hardcoded_brickcraft_in_ui_and_locales(self) -> None:
        scan_files = [
            PUBLIC_DIR / "index.html",
            PUBLIC_DIR / "manifest.webmanifest",
            PUBLIC_DIR / "icons" / "icon.svg",
            *sorted(LOCALES_DIR.glob("*.json")),
            *sorted((PUBLIC_DIR / "js").rglob("*.js")),
        ]
        hits = [
            f.relative_to(ROOT_DIR).as_posix()
            for f in scan_files
            if "brickcraft" in f.read_text(encoding="utf-8").lower()
        ]
        self.assertEqual(
            hits,
            [],
            f"Hardcoded 'brickcraft' string found in UI/locales (must use dynamic branding): {hits}",
        )

    def test_all_frontend_js_imports_and_exports_valid(self) -> None:
        js_files = sorted((PUBLIC_DIR / "js").rglob("*.js"))
        export_re = re.compile(
            r"export\s+(?:async\s+)?(?:function|const|let|var|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)"
        )
        export_list_re = re.compile(r"export\s*\{([^}]*)\}")
        import_re = re.compile(
            r"import\s*\{([^}]*)\}\s*from\s*[\"'](\.[^\"']+)[\"']",
            re.DOTALL,
        )
        local_def_re = re.compile(
            r"\b(?:function|const|let|var|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)"
        )
        fn_params_re = re.compile(r"function(?:\s+\w+)?\s*\(([^)]*)\)")
        comment_re = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)

        exports_by_file: dict[Path, set[str]] = {}
        sources_by_file: dict[Path, str] = {}
        for path in js_files:
            raw = path.read_text(encoding="utf-8")
            stripped = comment_re.sub("", raw)
            sources_by_file[path] = stripped
            exps = set(export_re.findall(stripped))
            for block in export_list_re.findall(stripped):
                for part in block.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    alias = part.split(" as ")[-1].strip()
                    if alias:
                        exps.add(alias)
            exports_by_file[path.resolve()] = exps

        all_exported = set().union(*exports_by_file.values()) if exports_by_file else set()
        broken_imports: list[tuple[str, str, str]] = []
        missing_imports: list[tuple[str, str, list[int]]] = []

        for path in js_files:
            rel_name = path.relative_to(ROOT_DIR).as_posix()
            text = sources_by_file[path]
            imported_names: set[str] = set()
            for block, mod_rel in import_re.findall(text):
                target = (path.parent / mod_rel).resolve()
                target_exports = exports_by_file.get(target)
                for part in block.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    pieces = part.split(" as ")
                    orig = pieces[0].strip()
                    alias = pieces[-1].strip()
                    if alias:
                        imported_names.add(alias)
                    if target_exports is None or orig not in target_exports:
                        broken_imports.append((rel_name, mod_rel, orig))

            local_defs = set(local_def_re.findall(text))
            param_names: set[str] = set()
            for params_str in fn_params_re.findall(text):
                for ident in re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*", params_str):
                    param_names.add(ident)
            known = imported_names | local_defs | param_names

            lines = text.splitlines()
            for sym in sorted(all_exported):
                if sym in known or len(sym) <= 2:
                    continue
                call_re = re.compile(rf"(?<![.\w$]){re.escape(sym)}\s*\(")
                line_hits = [idx + 1 for idx, ln in enumerate(lines) if call_re.search(ln)]
                if line_hits:
                    missing_imports.append((rel_name, sym, line_hits[:5]))

        self.assertEqual(broken_imports, [], f"Broken relative JS imports: {broken_imports}")
        self.assertEqual(
            missing_imports,
            [],
            f"Frontend JS calls exported symbol without importing it: {missing_imports}",
        )


class I18nLiveApiAndCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "i18n_test.db"
        self.cfg = server.AppConfig(
            db_path=self.db_path,
            public_dir=PUBLIC_DIR,
        )
        server.ensure_initialized(self.cfg)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp_dir.cleanup()

    def _raw(
        self,
        method: str,
        path: str,
        body: bytes | dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        headers = {"Connection": "close"}
        payload: bytes | None = None
        if isinstance(body, dict):
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif isinstance(body, bytes):
            payload = body
        if extra_headers:
            headers.update(extra_headers)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    def test_bilingual_error_responses(self) -> None:
        # Seed one set for 409 conflict test
        st, _, _ = self._raw("POST", "/api/sets", {"set_code": "10698", "set_name": "Classic"})
        self.assertEqual(st, 201)

        # 400 Bad Request (empty required part_name)
        st_tr, _, raw_tr = self._raw("POST", "/api/parts", {"part_name": ""}, {"Accept-Language": "tr"})
        st_en, _, raw_en = self._raw("POST", "/api/parts", {"part_name": ""}, {"Accept-Language": "en"})
        self.assertEqual((st_tr, st_en), (400, 400))
        err_tr, err_en = json.loads(raw_tr)["error"], json.loads(raw_en)["error"]
        self.assertNotEqual(err_tr, err_en)
        self.assertIsNone(TR_ACCENT_RE.search(err_en), f"Turkish char in EN 400: {err_en}")

        # 403 Forbidden (path traversal)
        st_tr, _, raw_tr = self._raw("GET", "/../server.py", extra_headers={"Accept-Language": "tr"})
        st_en, _, raw_en = self._raw("GET", "/../server.py", extra_headers={"Accept-Language": "en"})
        self.assertEqual((st_tr, st_en), (403, 403))
        err_tr, err_en = json.loads(raw_tr)["error"], json.loads(raw_en)["error"]
        self.assertNotEqual(err_tr, err_en)
        self.assertIsNone(TR_ACCENT_RE.search(err_en), f"Turkish char in EN 403: {err_en}")

        # 404 Not Found
        st_tr, _, raw_tr = self._raw("GET", "/api/sets/NOPE", extra_headers={"Accept-Language": "tr"})
        st_en, _, raw_en = self._raw("GET", "/api/sets/NOPE", extra_headers={"Accept-Language": "en"})
        self.assertEqual((st_tr, st_en), (404, 404))
        err_tr, err_en = json.loads(raw_tr)["error"], json.loads(raw_en)["error"]
        self.assertNotEqual(err_tr, err_en)
        self.assertIsNone(TR_ACCENT_RE.search(err_en), f"Turkish char in EN 404: {err_en}")

        # 409 Conflict (duplicate set_code)
        st_tr, _, raw_tr = self._raw(
            "POST", "/api/sets", {"set_code": "10698", "set_name": "Dup"}, {"Accept-Language": "tr"}
        )
        st_en, _, raw_en = self._raw(
            "POST", "/api/sets", {"set_code": "10698", "set_name": "Dup"}, {"Accept-Language": "en"}
        )
        self.assertEqual((st_tr, st_en), (409, 409))
        err_tr, err_en = json.loads(raw_tr)["error"], json.loads(raw_en)["error"]
        self.assertNotEqual(err_tr, err_en)
        self.assertIsNone(TR_ACCENT_RE.search(err_en), f"Turkish char in EN 409: {err_en}")

        # 413 Payload Too Large (> 512 KB photo)
        oversized = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (server.MAX_PHOTO_BYTES - 7)).decode(
            "ascii"
        )
        st_tr, _, raw_tr = self._raw(
            "POST", "/api/photos", {"data": oversized}, {"Accept-Language": "tr"}
        )
        st_en, _, raw_en = self._raw(
            "POST", "/api/photos", {"data": oversized}, {"Accept-Language": "en"}
        )
        self.assertEqual((st_tr, st_en), (413, 413))
        err_tr, err_en = json.loads(raw_tr)["error"], json.loads(raw_en)["error"]
        self.assertNotEqual(err_tr, err_en)
        self.assertIsNone(TR_ACCENT_RE.search(err_en), f"Turkish char in EN 413: {err_en}")

    def test_bilingual_csv_exports(self) -> None:
        for endpoint in ("/api/export/parts.csv", "/api/export/sets.csv", "/api/export/missing.csv"):
            st_tr, hdr_tr, raw_tr = self._raw("GET", f"{endpoint}?lang=tr")
            st_en, hdr_en, raw_en = self._raw("GET", f"{endpoint}?lang=en")
            self.assertEqual((st_tr, st_en), (200, 200))

            disp_tr = hdr_tr.get("content-disposition", "")
            disp_en = hdr_en.get("content-disposition", "")
            self.assertNotEqual(disp_tr, disp_en, f"Filename should differ for {endpoint}")

            row_tr = next(csv.reader(io.StringIO(raw_tr.decode("utf-8").lstrip("\ufeff")), delimiter=";"))
            row_en = next(csv.reader(io.StringIO(raw_en.decode("utf-8").lstrip("\ufeff")), delimiter=";"))
            self.assertEqual(len(row_tr), len(row_en))
            self.assertNotEqual(row_tr, row_en)
            for col in row_en:
                self.assertIsNone(
                    TR_ACCENT_RE.search(col), f"Turkish char in EN CSV header ({endpoint}): {col}"
                )

    def test_bilingual_excel_template_roundtrip(self) -> None:
        # EN template download + import round-trip
        st_en, hdr_en, xlsx_en = self._raw("GET", "/api/templates/import.xlsx?lang=en")
        self.assertEqual(st_en, 200)
        self.assertIn("spreadsheetml.sheet", hdr_en.get("content-type", ""))
        sheets_en = excel_importer.parse_xlsx_bytes(xlsx_en)
        self.assertEqual(len(sheets_en), 3)
        for sname in sheets_en:
            self.assertIsNone(TR_ACCENT_RE.search(sname), f"Turkish char in EN sheet name: {sname}")

        st_imp_en, _, raw_imp_en = self._raw(
            "POST",
            "/api/import/xlsx",
            {"data": base64.b64encode(xlsx_en).decode("ascii"), "replace": True},
            {"Accept-Language": "en"},
        )
        self.assertEqual(st_imp_en, 200)
        counts_en = json.loads(raw_imp_en)["imported"]
        self.assertGreaterEqual(counts_en["sets"], 1)
        self.assertGreaterEqual(counts_en["parts"], 1)
        self.assertGreaterEqual(counts_en["missing_parts"], 1)

        # TR template download + import round-trip
        st_tr, _, xlsx_tr = self._raw("GET", "/api/templates/import.xlsx?lang=tr")
        self.assertEqual(st_tr, 200)
        sheets_tr = excel_importer.parse_xlsx_bytes(xlsx_tr)
        self.assertEqual(set(sheets_tr.keys()), {"Setler", "Parça Envanteri", "Eksik Parçalar"})

        st_imp_tr, _, raw_imp_tr = self._raw(
            "POST",
            "/api/import/xlsx",
            {"data": base64.b64encode(xlsx_tr).decode("ascii"), "replace": True},
            {"Accept-Language": "tr"},
        )
        self.assertEqual(st_imp_tr, 200)
        counts_tr = json.loads(raw_imp_tr)["imported"]
        self.assertGreaterEqual(counts_tr["sets"], 1)
        self.assertGreaterEqual(counts_tr["parts"], 1)
        self.assertGreaterEqual(counts_tr["missing_parts"], 1)

    def test_derived_labels_in_english(self) -> None:
        # Create parts covering Unknown Set, Loose Part, and Not in Sets
        self._raw(
            "POST",
            "/api/parts",
            {"part_name": "U1", "set_connection": "Unknown (Unspecified Set)", "quantity": 1},
        )
        self._raw(
            "POST",
            "/api/parts",
            {"part_name": "L1", "set_connection": "Loose / Single Part", "quantity": 1},
        )
        self._raw(
            "POST",
            "/api/parts",
            {
                "part_name": "N1",
                "set_connection": "Belongs to Set",
                "linked_set_code": "MISSING-SET-CODE",
                "quantity": 1,
            },
        )
        self._raw(
            "POST",
            "/api/missing",
            {"part_name": "M1", "related_set_code": "UNKNOWN", "missing_quantity": 1},
        )
        self._raw(
            "POST",
            "/api/missing",
            {"part_name": "M2", "related_set_code": "MISSING-SET-CODE", "missing_quantity": 1},
        )

        st, _, raw_parts = self._raw("GET", "/api/parts", extra_headers={"Accept-Language": "en"})
        self.assertEqual(st, 200)
        parts_by_name = {p["part_name"]: p for p in json.loads(raw_parts)["items"]}
        self.assertEqual(parts_by_name["U1"]["linked_set_name"], "Unknown Set")
        self.assertEqual(parts_by_name["L1"]["linked_set_name"], "Loose Part")
        self.assertEqual(parts_by_name["N1"]["linked_set_name"], "Not in Sets")

        st, _, raw_missing = self._raw("GET", "/api/missing", extra_headers={"Accept-Language": "en"})
        self.assertEqual(st, 200)
        missing_by_name = {m["part_name"]: m for m in json.loads(raw_missing)["items"]}
        self.assertEqual(missing_by_name["M1"]["related_set_name"], "Unknown Set / General")
        self.assertEqual(missing_by_name["M2"]["related_set_name"], "Not in Sets")

    def test_anti_stale_cache_headers_and_photo_immutable(self) -> None:
        no_cache_paths = [
            "/",
            "/index.html",
            "/i18n.js",
            "/styles.css",
            "/sw.js",
            "/manifest.webmanifest",
            "/locales/tr.json",
            "/locales/en.json",
            *["/" + p.relative_to(PUBLIC_DIR).as_posix() for p in _iter_frontend_js_files()],
            *["/" + p.relative_to(PUBLIC_DIR).as_posix() for p in _iter_modular_css_files()],
        ]
        for path in dict.fromkeys(no_cache_paths):
            st, headers, _ = self._raw("GET", path)
            self.assertEqual(st, 200, msg=f"Failed GET {path}")
            cc = headers.get("cache-control", "").lower()
            self.assertIn(
                "no-cache",
                cc,
                msg=f"Expected Cache-Control containing 'no-cache' for {path}, got {cc!r}",
            )

        # Uploaded photo uses private authenticated caching (MEDIUM-07)
        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"CACHE".ljust(32, b"\x00")).decode("ascii")
        st, _, raw = self._raw("POST", "/api/photos", {"data": png_b64})
        self.assertEqual(st, 201)
        photo_url = json.loads(raw)["photo_url"]
        st_p, hdr_p, _ = self._raw("GET", photo_url)
        self.assertEqual(st_p, 200)
        self.assertIn("private", hdr_p.get("cache-control", "").lower())
        self.assertIn("max-age=3600", hdr_p.get("cache-control", "").lower())
        self.assertEqual(hdr_p.get("vary"), "Cookie")

    def test_bilingual_color_columns_in_csv_and_excel_roundtrip(self) -> None:
        # Check CSV headers for parts.csv and missing.csv in TR and EN
        for ep in ("/api/export/parts.csv", "/api/export/missing.csv"):
            st_tr, _, raw_tr = self._raw("GET", f"{ep}?lang=tr")
            st_en, _, raw_en = self._raw("GET", f"{ep}?lang=en")
            self.assertEqual((st_tr, st_en), (200, 200))
            hdr_tr = next(csv.reader(io.StringIO(raw_tr.decode("utf-8").lstrip("\ufeff")), delimiter=";"))
            hdr_en = next(csv.reader(io.StringIO(raw_en.decode("utf-8").lstrip("\ufeff")), delimiter=";"))
            self.assertIn("Renk Ailesi", hdr_tr)
            self.assertIn("Renk Detayı", hdr_tr)
            self.assertIn("Color Family", hdr_en)
            self.assertIn("Color Detail", hdr_en)

        # Check Excel template round-trip in EN and TR preserves renk_ailesi and renk
        for lang, part_sheet, miss_sheet, fam_col, det_col in (
            ("en", "Parts Inventory", "Missing Parts", "Color Family", "Color Detail"),
            ("tr", "Parça Envanteri", "Eksik Parçalar", "Renk Ailesi", "Renk Detayı"),
        ):
            st_tpl, _, tpl_bytes = self._raw("GET", f"/api/templates/import.xlsx?lang={lang}")
            self.assertEqual(st_tpl, 200)
            sheets = excel_importer.parse_xlsx_bytes(tpl_bytes)
            self.assertIn(part_sheet, sheets)
            self.assertIn(miss_sheet, sheets)
            self.assertIn(fam_col, sheets[part_sheet][0])
            self.assertIn(det_col, sheets[part_sheet][0])
            self.assertIn(fam_col, sheets[miss_sheet][0])
            self.assertIn(det_col, sheets[miss_sheet][0])

            st_imp, _, _ = self._raw(
                "POST",
                "/api/import/xlsx",
                {"data": base64.b64encode(tpl_bytes).decode("ascii"), "replace": True},
                {"Accept-Language": lang},
            )
            self.assertEqual(st_imp, 200)

            _, _, raw_parts = self._raw("GET", "/api/parts", extra_headers={"Accept-Language": lang})
            _, _, raw_missing = self._raw("GET", "/api/missing", extra_headers={"Accept-Language": lang})
            parts = json.loads(raw_parts)["items"]
            missing = json.loads(raw_missing)["items"]
            self.assertGreaterEqual(len(parts), 1)
            self.assertGreaterEqual(len(missing), 1)
            self.assertIn(parts[0]["color_family"], db.COLOR_FAMILIES)
            self.assertIn(missing[0]["color_family"], db.COLOR_FAMILIES)

    def test_ssr_index_shell_hydrates_language_cookie_and_branding(self) -> None:
        raw_tpl = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("BRICK ENVANTERİ", raw_tpl)
        self.assertNotIn('id="brand-heading" data-i18n', raw_tpl)

        # Cookie: app_lang=en renders English shell + live badge counts directly on GET /
        st_en, hdr_en, body_en = self._raw("GET", "/", extra_headers={"Cookie": "app_lang=en"})
        self.assertEqual(st_en, 200)
        html_en = body_en.decode("utf-8")
        self.assertIn('<html lang="en">', html_en)
        self.assertIn(">Parts<", html_en)
        self.assertIn(">Settings<", html_en)
        self.assertIn("Cookie", hdr_en.get("vary", ""))

        # Custom branding + footer + badge counts render directly into SSR HTML shell
        st_part, _ = (
            self._raw("POST", "/api/parts", {"part_name": "SSR Part", "quantity": 1})[0],
            None,
        )
        self.assertEqual(st_part, 201)
        st_b, _, _ = self._raw(
            "PUT",
            "/api/branding",
            {
                "brand_name": "Custom Studio",
                "theme_color": "#0284c7",
                "operator_name": "Studio Ops",
            },
        )
        self.assertEqual(st_b, 200)
        st_ssr, _, body_ssr = self._raw("GET", "/index.html", extra_headers={"Cookie": "app_lang=en"})
        self.assertEqual(st_ssr, 200)
        html_ssr = body_ssr.decode("utf-8")
        self.assertIn(">CUSTOM STUDIO<", html_ssr)
        self.assertIn("--primary:#0284c7;", html_ssr)
        self.assertIn('<footer id="app-footer" class="app-footer">', html_ssr)
        self.assertIn("Studio Ops", html_ssr)
        self.assertIn('id="badge-parts">1<', html_ssr)
        m_boot = re.search(
            r'<script id="ssr-initial-data" type="application/json">(.*?)</script>',
            html_ssr,
            re.DOTALL,
        )
        self.assertIsNotNone(m_boot)
        boot = json.loads(m_boot.group(1))
        self.assertEqual(boot["lang"], "en")
        self.assertIn("locale", boot)
        self.assertEqual([p["part_name"] for p in boot["parts"]], ["SSR Part"])

    def test_configurable_primary_default_language(self) -> None:
        # 1. Invalid language rejected -> 400
        st_bad, _, _ = self._raw("PUT", "/api/settings", {"default_language": "zz"})
        self.assertEqual(st_bad, 400)

        # 2. Configure default_language = "en"
        st_put, _, raw_put = self._raw("PUT", "/api/settings", {"default_language": "en"})
        self.assertEqual(st_put, 200)
        self.assertEqual(json.loads(raw_put)["default_language"], "en")

        _, _, raw_get = self._raw("GET", "/api/settings")
        self.assertEqual(json.loads(raw_get)["default_language"], "en")

        # 3. GET / with NO cookie (even with Accept-Language: tr-TR) uses configured primary "en"
        st_home, _, body_home = self._raw("GET", "/", extra_headers={"Accept-Language": "tr-TR"})
        self.assertEqual(st_home, 200)
        html_home = body_home.decode("utf-8")
        self.assertIn('<html lang="en">', html_home)
        m_boot = re.search(
            r'<script id="ssr-initial-data" type="application/json">(.*?)</script>',
            html_home,
            re.DOTALL,
        )
        self.assertIsNotNone(m_boot)
        boot = json.loads(m_boot.group(1))
        self.assertEqual(boot["lang"], "en")
        self.assertEqual(boot["settings"]["default_language"], "en")

        # 4. /manifest.webmanifest without ?lang= or cookie uses configured primary "en"
        st_mf, _, raw_mf = self._raw("GET", "/manifest.webmanifest")
        self.assertEqual(st_mf, 200)
        self.assertEqual(json.loads(raw_mf)["lang"], "en")

        # 5. Explicit Cookie: app_lang=tr or ?lang=tr still overrides for that session
        st_ck, _, body_ck = self._raw("GET", "/", extra_headers={"Cookie": "app_lang=tr"})
        self.assertEqual(st_ck, 200)
        self.assertIn('<html lang="tr">', body_ck.decode("utf-8"))

        st_qs, _, body_qs = self._raw("GET", "/?lang=tr")
        self.assertEqual(st_qs, 200)
        self.assertIn('<html lang="tr">', body_qs.decode("utf-8"))

    def test_license_notices_and_ssr_about_footer_link(self) -> None:
        # 1. LICENSE exists at repo root with AGPLv3 header
        license_path = ROOT_DIR / "LICENSE"
        self.assertTrue(license_path.exists(), "Expected LICENSE at repo root")
        license_text = license_path.read_text(encoding="utf-8")
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", license_text)
        self.assertIn("Version 3", license_text)

        # 2. THIRD_PARTY_NOTICES.md exists with required attributions and trademark disclaimer
        notices_path = ROOT_DIR / "THIRD_PARTY_NOTICES.md"
        self.assertTrue(notices_path.exists(), "Expected THIRD_PARTY_NOTICES.md at repo root")
        notices_text = notices_path.read_text(encoding="utf-8")
        for provider in ("Rebrickable", "Brickset", "Brickognize"):
            self.assertIn(provider, notices_text)
        self.assertIn("trademark", notices_text.lower())

        # 3. SSR HTML footer includes href="#settings/about" with localized TR and EN labels
        for lang in ("tr", "en"):
            st, _, body = self._raw("GET", "/", extra_headers={"Cookie": f"app_lang={lang}"})
            self.assertEqual(st, 200)
            rendered = body.decode("utf-8")
            self.assertIn('href="#settings/about"', rendered)
            expected_label = html_mod.escape(i18n.t("about.footerLink", lang))
            self.assertIn(f">{expected_label}<", rendered)

        # 4. Legal document endpoints serve allowlisted files as plain text and reject unknown paths
        st_lic, hdr_lic, body_lic = self._raw("GET", "/api/legal/license")
        self.assertEqual(st_lic, 200)
        ct_lic = {k.lower(): v for k, v in hdr_lic.items()}.get("content-type", "")
        self.assertIn("text/plain", ct_lic)
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", body_lic.decode("utf-8"))

        st_not, hdr_not, body_not = self._raw("GET", "/api/legal/notices")
        self.assertEqual(st_not, 200)
        ct_not = {k.lower(): v for k, v in hdr_not.items()}.get("content-type", "")
        self.assertIn("text/plain", ct_not)
        decoded_not = body_not.decode("utf-8")
        self.assertIn("Rebrickable", decoded_not)
        self.assertIn("Brickset", decoded_not)

        st_bad, _, _ = self._raw("GET", "/api/legal/unknown")
        self.assertEqual(st_bad, 404)


if __name__ == "__main__":
    unittest.main()
