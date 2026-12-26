# Contributing to Brickin

Thank you for your interest in contributing to **Brickin**! Please review the architectural invariants and quality gates below before opening a pull request.

---

## 1. Zero-Dependency Rule

Brickin is strictly a **zero third-party runtime dependency** project:

- **Backend**: Python 3.10+ standard library only (`http.server`, `sqlite3`, `json`, `csv`, `xml.etree.ElementTree`, `urllib.request`, `hashlib`, `ssl`, etc.). Do **not** add `requirements.txt`, `pyproject.toml` runtime dependencies, or third-party Python packages.
- **Frontend**: Vanilla HTML, modular CSS (`public/styles/`), and native browser ES modules (`public/js/`). Do **not** introduce npm runtime dependencies, bundlers, or frontend frameworks.
- **Node.js**: Optional (`v18+`) and used **only** for running development checks (`node --check` and `tests/test_i18n_frontend.mjs`).

---

## 2. Repository Map

| Path | Purpose |
|---|---|
| `server.py` | HTTP/HTTPS server entrypoint, SSR shell hydration, static serving, env config |
| `db.py` | Backward-compatible facade re-exporting `backend/db_core.py` and `backend/repos/*` |
| `i18n.py` | Server-side localization loader (`public/locales/en.json`, `public/locales/tr.json`) |
| `excel_importer.py` | Pure-Python `.xlsx` template generator and workbook parser |
| `integrations.py` | BrickLink XML, Rebrickable, Brickset, Brickognize, FX rates, RSS/Atom with SSRF checks |
| `backend/db_core.py` | SQLite schema, WAL setup, migrations, RBAC constants, default lookups |
| `backend/http_utils.py` | Request/response helpers, size limits, CSV sanitization, static path safety |
| `backend/html_ssr.py` | Server-side HTML shell hydration (`#ssr-initial-data`) |
| `backend/repos/` | Domain repositories (`auth_rbac.py`, `inventory.py`, `lifecycle.py`, `photos.py`, `settings_lookups.py`, `admin.py`) |
| `backend/routes/` | Modular API route handlers dispatched via `backend/routes/__init__.py` |
| `public/` | Static web UI (`index.html`, `i18n.js`, `sw.js`, `locales/`, `styles/`, `js/views/`, `js/modals/`) |
| `scripts/` | Watchdog test runner (`run_tests.py`) and WAL-safe SQLite backup CLI (`backup_sqlite.py`) |
| `tests/` | Python `unittest` suite and frontend `node --test` suite (`tests/test_i18n_frontend.mjs`) |

---

## 3. i18n Parity & Static Audit Rules

Every pull request must pass the static and runtime audits in `tests/test_i18n.py` and `tests/test_i18n_frontend.mjs`:

1. **Full Locale Parity (`tr.json` ↔ `en.json`)**:
   - Both `public/locales/tr.json` and `public/locales/en.json` must have identical flattened key sets.
   - No empty string values are allowed in either locale.
   - `{placeholder}` variable sets must match identically between `tr.json` and `en.json`.
   - Zero Turkish accented characters (`çğışöüÇĞİÖŞÜ`) are allowed in `en.json`.
2. **Zero Hardcoded UI Text**:
   - Visible text and `placeholder`, `title`, and `aria-label` attributes in `public/index.html` must use `data-i18n*` attributes.
   - Frontend JS (`public/js/`, `public/i18n.js`) must use `t()`, `tCategory()`, `tValue()`, `tColorFamily()`, `tColorShade()`—no hardcoded Turkish UI strings.
   - Backend Python files must return localized error messages via `i18n.t(...)`—no hardcoded Turkish error strings.
3. **DOM & Module Hygiene**:
   - Zero inline `onclick=` attributes and zero raw visible `<input type="file">` elements in `public/index.html`.
   - All ES module `import` / `export` statements under `public/js/` must resolve cleanly.

---

## 4. Service Worker Cache Version Bump Rule

Whenever you add, remove, or modify precached frontend assets (`public/index.html`, `public/styles/*.css`, `public/js/**/*.js`, `public/i18n.js`, `public/locales/*.json`, or `APP_SHELL_URLS`):

1. Increment `SHELL_CACHE` in `public/sw.js` (currently `'app-shell-v54'`).
2. Update any matching version assertion in `tests/test_i18n.py` (such as `test_external_ecosystem_links_and_label_studio_assets`).
3. Ensure `tests/test_i18n.py` (`test_sw_js_anti_stale_cache_and_bilingual_rules`) passes.

---

## 5. Running Tests

Always run tests through the watchdog runner (`scripts/run_tests.py`):

```bash
# Full Python test suite (default timeout: 180s, idle timeout: 45s)
python scripts/run_tests.py

# Frontend JS syntax check (node --check) and i18n unit tests (node --test)
python scripts/run_tests.py --js

# Specific Python test module
python scripts/run_tests.py tests.test_i18n
```

---

## 6. Pull Request Checklist

- [ ] No third-party runtime dependencies added (Python stdlib + vanilla ES modules only).
- [ ] Both `public/locales/tr.json` and `public/locales/en.json` updated with matching keys and placeholders.
- [ ] `SHELL_CACHE` in `public/sw.js` bumped if frontend assets or `APP_SHELL_URLS` changed.
- [ ] `python scripts/run_tests.py` passes with zero failures.
- [ ] `python scripts/run_tests.py --js` passes with zero errors.
- [ ] Documentation updated if environment variables, routes, or user workflows changed.

---

## 7. License

By contributing to Brickin, you agree that your contributions will be licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
