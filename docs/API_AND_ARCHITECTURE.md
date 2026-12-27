**English** | [Türkçe](tr/MIMARI_VE_API.md)

# Brickin — Architecture & REST API Reference

This document describes the internal architecture, SQLite database schema, server-side rendering (SSR), internationalization (i18n), Service Worker caching strategy, REST API endpoints, and automated test suite of **Brickin**.

---

## 1. Zero-Dependency Philosophy

Brickin is built to run anywhere with minimal operational overhead:

- **Backend Runtime:** Python **3.10+** standard library only (`http.server.ThreadingHTTPServer`, `sqlite3`, `urllib.request`, `xml.etree.ElementTree`, `html.parser`, `hashlib.scrypt`, `zipfile`, `zlib`, `struct`, `csv`, `json`). There are **zero runtime PyPI dependencies**.
- **Database:** Embedded **SQLite** in WAL (Write-Ahead Logging) mode, with consistent online backup/restore via `sqlite3.Connection.backup()` (`scripts/backup_sqlite.py` and `/api/admin/backup`).
- **Frontend:** Vanilla **ES Modules** (`public/js/*.js`) and `public/i18n.js` with plain CSS (`public/styles/*.css`). There is no npm runtime dependency, no bundler, and no transpilation step.
- **PWA & Asset Tooling:** `scripts/generate_icons.py` generates PNG/SVG app icons using pure Python `struct` + `zlib`.
- **Optional Test Tooling:** **Node.js v18+** is only required if you want to run frontend JS syntax validation (`node --check`) and frontend unit tests (`node --test tests/test_i18n_frontend.mjs`) via `python scripts/run_tests.py --js`.

---

## 2. Directory Map

### Root Entrypoints & Config
- `server.py` — `ThreadingHTTPServer` HTTP/HTTPS entrypoint, `AppConfig`, `.db_config.json` DB filename resolution, `/api/health`, `/manifest.webmanifest`, `/` & `/index.html` SSR shell hydration, static file dispatch, and `/api/*` routing.
- `db.py` — Backward-compatible facade re-exporting symbols from `backend/db_core.py` and `backend/repos/*`.
- `i18n.py` — Backend i18n loader (`public/locales/{lang}.json`), `Accept-Language` / `?lang=` negotiation, `t()`, `translate_value()`, `canonicalize_value()`.
- `integrations.py` — External HTTP integrations (Brickognize, Rebrickable v3, Brickset v3, Frankfurter & TCMB exchange rates, RSS/Atom feeds with SSRF protection, BrickLink Wanted XML builder, and webhook dispatchers).
- `excel_importer.py` — Zero-dependency `.xlsx` template generator and workbook importer.
- `Dockerfile`, `docker-compose.yml` — Containerized self-hosted deployment definitions.

### `backend/`
- `backend/__init__.py`
- `backend/db_core.py` — SQLite connection factory (`PRAGMA journal_mode = WAL`, `PRAGMA busy_timeout = 5000`), schema DDL, idempotent column/table migrations, default lookups, label templates, search providers, and RBAC matrix defaults.
- `backend/html_ssr.py` — `HTMLParser`-based server-side shell hydration (`hydrate_index_html`) injecting `lang`, branding CSS variables (`--primary`, `--primary-hover`, `--primary-light`), footer, counts, `data-i18n*` attributes, and `#ssr-initial-data` JSON payload.
- `backend/http_utils.py` — Payload size limits (`MAX_BODY_BYTES = 10 MB`, `MAX_PHOTO_BYTES = 512 KB`, `MAX_MANUAL_BYTES = 7 MB`, `MAX_BACKUP_BYTES = 7 MB`), `RouteResult`, CSV formula-injection sanitization (`_csv_response`), magic-byte image/PDF detection, and path-traversal-safe static file serving (`resolve_static_file`).
- `backend/importers.py` — One-way external importer (`MAX_IMPORT_BYTES = 5 MB`, `MAX_ZIP_UNCOMPRESSED_BYTES = 10 MB`) for BrickLink XML/BSX, Rebrickable CSV, Brickset CSV, and Brickfact CSV with `preview` / `commit` (`skip` or `merge`) modes.
- `backend/ldraw.py` — LDraw (`.ldr`/`.mpd`) and Studio (`.io`) BOM parser, buildability analyzer (`exact`, `color_family`, `any_color`), 3D scene extractor, and `.ldr` tray exporter (`MAX_LDRAW_BYTES = 5 MB`).
- `backend/repos/` — Domain data-access repositories:
  - `backend/repos/__init__.py`
  - `backend/repos/admin.py` — Platform admin overview, user/warehouse CRUD, WAL-safe SQLite backup & restore.
  - `backend/repos/auth_rbac.py` — `scrypt` password hashing, session tokens (`app_session`), warehouse cookie (`app_warehouse`), `RequestContext`, RBAC permission checks, and price/invoice masking.
  - `backend/repos/inventory.py` — Parts, sets, missing parts, storage locations, EAN-13 generation/validation, color family inference, exchange rate caching, and multi-currency portfolio valuation.
  - `backend/repos/lifecycle.py` — Inventory removals, restores, bidirectional trades, and loans.
  - `backend/repos/photos.py` — Binary photo and PDF manual storage/cleanup.
  - `backend/repos/reports.py` — Preset report queries (`purchases`, `valuation`, `inventory`, `loans`) and CSV serialization.
  - `backend/repos/settings_lookups.py` — Global/warehouse settings, branding, lookups, RSS feeds, search providers, and label templates.
- `backend/routes/` — Domain REST API handlers dispatched by `backend/routes/__init__.py`:
  - `backend/routes/__init__.py` (`dispatch_api`)
  - `backend/routes/auth_warehouses.py`
  - `backend/routes/admin.py`
  - `backend/routes/inventory.py`
  - `backend/routes/lifecycle.py`
  - `backend/routes/photos.py`
  - `backend/routes/lookups_settings.py`
  - `backend/routes/import_export.py`
  - `backend/routes/reports.py`
  - `backend/routes/integrations.py`

### `public/`
- `public/index.html`, `public/manifest.webmanifest`
- `public/i18n.js` — Frontend `I18n` helper (also UMD-compatible for Node.js tests).
- `public/sw.js` — Service Worker (`app-shell-v55`, `app-api-v2`, `app-photos-v1`).
- `public/locales/tr.json`, `public/locales/en.json` — Translation dictionaries.
- `public/icons/` — `icon.svg`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`.
- `public/styles.css` + `public/styles/` (`base.css`, `components.css`, `modals.css`, `reports.css`, `responsive.css`).
- `public/js/` — Vanilla ES modules:
  - `main.js`, `api.js`, `state.js`, `utils.js`, `photos.js`, `qrcode.js`, `barcode.js`, `calendar.js`, `ldraw_3d.js`
  - `public/js/views/`: `auth.js`, `inventory.js`, `reports.js`, `settings.js`, `summary.js`, `tracking.js`
  - `public/js/modals/`: `actions.js`, `labels.js`, `ldraw.js`, `records.js`

### `scripts/` & `tests/`
- `scripts/run_tests.py` — Zero-dependency watchdog test runner (`--timeout`, `--idle-timeout`, `--js`, `--cmd`).
- `scripts/backup_sqlite.py` — WAL-safe SQLite CLI `backup` (with `--dir` + `--keep` rotation or `--output`) and `restore` (requires `--yes`).
- `scripts/generate_icons.py` — Pure-Python RGBA PNG & SVG icon generator.
- `tests/` — 14 Python `unittest` modules (`test_app.py`, `test_c1_portfolio_currency.py`, `test_c2_external_importers.py`, `test_c3a_ldraw_bom.py`, `test_c3b_ldraw_3d.py`, `test_c4_storage_locations.py`, `test_c5_reports.py`, `test_d1_auth_rbac.py`, `test_d2_admin_backup.py`, `test_d4_docker_health.py`, `test_f1_webhooks.py`, `test_i18n.py`, `test_schema_migration_en.py`, `test_security_hardening.py`) and 1 Node.js test file (`test_i18n_frontend.mjs`).

---

## 3. SQLite WAL Mode & Database Schema

Every connection opened by `backend/db_core.get_connection()` sets:
- `timeout=10.0`
- `conn.row_factory = sqlite3.Row`
- `PRAGMA busy_timeout = 5000`
- `PRAGMA journal_mode = WAL`

All write-heavy endpoints run inside `db.connection_scope(db_path)` (which commits on success and rolls back on exception) and use `BEGIN IMMEDIATE` where ID generation or stock checks require write serialization.

### Tables (`backend/db_core.py`)

| Table | Primary Key / Unique Constraints | Purpose & Key Columns |
|---|---|---|
| `users` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `username TEXT NOT NULL UNIQUE` | User accounts (`display_name`, `email`, `password_hash`, `is_platform_admin`, `is_active`, `created_at`). |
| `sessions` | `token_hash TEXT PRIMARY KEY` | Active login sessions (`user_id`, `active_warehouse_id`, `expires_at`, `created_at`). |
| `warehouses` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `slug TEXT NOT NULL UNIQUE` | Multi-warehouse tenants (`name`, `description`, `owner_user_id`, `visibility_matrix_json`, `created_at`). Default warehouse `id = 1` (`Main Warehouse`, `slug: "main-warehouse"`). |
| `warehouse_members` | `PRIMARY KEY (warehouse_id, user_id)` | Warehouse membership & role (`owner`, `editor`, `viewer`, `created_at`). |
| `warehouse_settings` | `PRIMARY KEY (warehouse_id, key)` | Per-warehouse settings (`value`, `updated_at`), including feature flags, API keys, currency config, RSS feeds, search providers, and label templates. |
| `storage_locations` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `UNIQUE(warehouse_id, code)` | Structured storage bins/drawers (`warehouse_id`, `code`, `name`, `notes`, `created_at`). |
| `lookup_options` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `UNIQUE(warehouse_id, category, value)` | Dynamic dropdown options (`sort_order`, `parent_key`, `label_tr`, `label_en`, `labels_json`). |
| `sets` | `PRIMARY KEY (warehouse_id, set_code)` | Set inventory (`brand`, `set_name`, `theme_series`, `year`, `catalog_part_count`, `completeness_status`, `box_manual`, `storage_location`, `location_id`, `photo_id`, `manual_pdf_id`, `manual_url`, `purchase_price`, `currency`, `purchase_exchange_rate`, `purchase_rate_base`, `receipt_photo_id`, `current_value`, `eol_status`, `inventory_status`, `barcode`, `compatibility_system`, `trade_removal_id`). |
| `parts` | `PRIMARY KEY (warehouse_id, part_id)` | Part inventory (`brand`, `part_code`, `part_name`, `color`, `color_family`, `category`, `set_connection`, `linked_set_code`, `quantity`, `target_quantity`, `storage_location`, `location_id`, `condition`, `photo_id`, `purchase_price`, `currency`, `purchase_exchange_rate`, `purchase_rate_base`, `receipt_photo_id`, `inventory_status`, `barcode`, `compatibility_system`, `trade_removal_id`). |
| `missing_parts` | `PRIMARY KEY (warehouse_id, missing_id)` | Missing parts tracker (`related_set_code` default `'UNKNOWN'`, `brand`, `part_code`, `part_name`, `color`, `color_family`, `missing_quantity`, `procurement_status`, `priority`, `detected_date`, `notes`, `compatibility_system`). |
| `photos` | `id TEXT PRIMARY KEY` | Binary image blobs (`warehouse_id`, `mime_type`, `data BLOB`, `byte_size`, `width`, `height`, `created_at`). |
| `manuals` | `id TEXT PRIMARY KEY` | Binary PDF instruction manuals (`warehouse_id`, `filename`, `mime_type`, `data BLOB`, `byte_size`, `created_at`). |
| `inventory_removals` | `id INTEGER PRIMARY KEY AUTOINCREMENT` | Removal & trade history (`warehouse_id`, `item_type`, `item_id`, `item_name`, `quantity`, `reason`, `related_person_place`, `removal_date`, `is_full_removal`, `is_restored`, `sale_price`, `currency`, `trade_received_description`, `linked_item_type`, `linked_item_id`). |
| `loans` | `id INTEGER PRIMARY KEY AUTOINCREMENT` | Loan tracking (`warehouse_id`, `item_type`, `item_id`, `loan_type`, `recipient_or_location`, `contact`, `quantity`, `loan_date`, `expected_return_date`, `return_date`, `status`, `notes`). |
| `app_settings` | `key TEXT PRIMARY KEY` | Global instance settings (`default_language`, `auth_mode`, `allow_public_registration`, `brand_*` keys). |
| `exchange_rates_cache` | `base_currency TEXT PRIMARY KEY` | Cached latest FX rates (`rates_json`, `fetched_at`, `source`). |
| `historical_rates_cache` | `cache_key TEXT PRIMARY KEY` | Cached historical FX rates (`rates_json`, `effective_date`, `fetched_at`, `source`). |

### Idempotent Migrations (`init_db`)
`init_db(conn)` safely upgrades legacy databases on startup:
- Adds missing columns in `parts` and `sets` (`_MIGRATION_COLUMNS` plus `manual_pdf_id`, `manual_url`, `current_value`, `eol_status` on `sets`).
- Adds `compatibility_system` and `color_family` to `missing_parts` (and backfills `color_family` via `infer_color_family`).
- Losslessly migrates legacy Turkish SQLite column names and lookup/status values to canonical English.
- Adds `parent_key`, `label_tr`, `label_en`, `labels_json` to `lookup_options` and trade columns to `inventory_removals`.
- Adds `warehouse_id` to `photos`, `manuals`, `inventory_removals`, `loans`, and rebuilds legacy single-tenant `lookup_options`, `sets`, `parts`, and `missing_parts` (`_D1_REBUILD_TABLES`) with composite `(warehouse_id, ...)` primary/unique keys.
- Migrates warehouse-scoped keys (`WAREHOUSE_SETTING_KEYS`) from `app_settings` to `warehouse_settings` for `warehouse_id = 1`.

---

## 4. SSR, i18n, and Service Worker Architecture

### Server-Side Rendering (`backend/html_ssr.py` & `server.py`)
When serving `GET /` or `GET /index.html`:
1. `server.py` resolves the active language (`?lang=` query param -> `app_lang` cookie -> configured `default_language` -> `Accept-Language` header -> `"en"`).
2. It resolves `RequestContext` (`auth_mode`, `authenticated`, `warehouse_id`, `role`, `permissions`).
3. If `auth_mode == "auth"` and the user is unauthenticated (or has no active warehouse), empty data arrays and `auth-gate-active` class are injected so private inventory never leaks into HTML.
4. Otherwise, `hydrate_index_html()` parses `public/index.html` with `_SsrShellParser`, sets `<html lang>`, injects `--primary` / `--primary-hover` / `--primary-light` CSS variables, hydrates `[data-i18n*]`, branding title/logo/footer, badge counts, and embeds a safe XSS-escaped JSON bootstrap block `<script id="ssr-initial-data" type="application/json">`.
5. On the client, `public/js/main.js` calls `hydrateFromBootstrap()` for instant first paint without extra round-trips.

### Internationalization (`i18n.py`, `public/i18n.js`, `public/locales/`)
- **Supported languages:** `en` (default) and `tr`, stored in `public/locales/en.json` and `public/locales/tr.json`.
- **Canonical DB values:** Built-in lookup values and categories are stored in canonical English in SQLite (`DEFAULT_LOOKUPS`, `PROTECTED_LOOKUPS`) and translated at presentation/export time via `i18n.translate_value()` / `I18n.tValue()` and `I18n.tCategory()`.
- **Custom dynamic lookups:** User-created `lookup_options` store `label_tr`, `label_en`, and `labels_json`, registered on the frontend via `I18n.setDynamicLookups(lookups)`.
- **Color families & shades:** `COLOR_FAMILIES` and `COLOR_FAMILY_SHADES` in `backend/db_core.py` map to `colorFamilies` and `colorShades` in locale JSONs, with TR/EN alias resolution in `I18n.tColorShade()`.

### Service Worker (`public/sw.js`)
- **Caches:**
  - `SHELL_CACHE = 'app-shell-v55'` (pre-caches all static HTML, CSS, JS modules, locales, manifest, and icons on `install`; deletes old caches on `activate`).
  - `API_CACHE = 'app-api-v2'` (stores GET responses keyed with `__sw_lang` via `buildApiCacheKey()`).
  - `PHOTOS_CACHE = 'app-photos-v1'` (immutable photo responses).
- **Fetch Strategies (`fetch` listener):**
  1. **Cross-origin requests:** Ignored (browser default).
  2. **Non-GET mutations (`POST`, `PUT`, `DELETE`):** Network-only; if offline, returns HTTP `503` JSON with `error_code: "OFFLINE_MUTATION"`.
  3. **Network-only API bypass (never cached in SW):** `/api/export/*`, `/api/ldraw/*`, `/api/templates/*`, `/api/integrations/*`, `/api/auth/*`, `/api/warehouses`, `/api/warehouses/*`, `/api/locations`, `/api/locations/*`, `/api/admin`, `/api/admin/*`, `/api/portfolio`, `/api/currency/*`, `/api/reports/*`.
  4. **`/api/photos/*`:** Cache-first (`handlePhotoCacheFirst`).
  5. **Other `/api/*` GETs:** Network-first with `API_CACHE` fallback (`handleApiNetworkFirst`); returns `503` `OFFLINE_NO_CACHE` if neither network nor cache is available.
  6. **Static assets & navigations:** Network-first with `SHELL_CACHE` fallback (`handleStaticNetworkFirst`), falling back to `/index.html` or `/` for navigation requests.

---

## 5. Authentication & RBAC Model

`backend/repos/auth_rbac.py` supports three modes via `app_settings.auth_mode`:
- `""` (empty): First-run setup required (`needs_setup = True`). User chooses either local single-user mode (`POST /api/auth/setup-local`) or multi-user account mode (`POST /api/auth/register`).
- `"local"`: Single-user local mode without login gate; requests resolve to `owner` on `DEFAULT_WAREHOUSE_ID = 1`.
- `"auth"`: Multi-user session mode using `app_session` (`HttpOnly; SameSite=Lax`) and `app_warehouse` (`SameSite=Lax`) cookies.

**Warehouse Roles (`VALID_WAREHOUSE_ROLES`):** `owner`, `editor`, `viewer`.
**RBAC Permission Keys (`RBAC_FEATURES`):**
- `view_prices_invoices`
- `manage_inventory`
- `manage_loans`
- `export_data`
- `import_data`
- `print_labels`
- `manage_lookups`
- `manage_integrations`

When `view_prices_invoices` is `False`, price, exchange rate, valuation, and receipt photo fields (`receipt_photo_id`) are masked server-side, and `GET /api/photos/<id>` returns `403` for invoice photos.

---

## 6. REST API Endpoint Reference

> **Note:** In `auth_mode == "auth"`, endpoints marked **Auth** require a valid `app_session` cookie and active `warehouse_id > 0` (`401` / `403` otherwise). Endpoints marked **Perm: `<key>`** additionally require that RBAC permission. Endpoints marked **Platform Admin** require `is_platform_admin = 1` in `"auth"` mode.

### 6.1 Core Shell, Health & Static (`server.py`)

| Method | Path | Auth / RBAC | Query Params | Notes |
|---|---|---|---|---|
| `GET`, `HEAD` | `/api/health` | Public | — | Executes `SELECT 1`; returns `200 {"status":"ok","database":"ok"}` or `503`. |
| `GET` | `/`, `/index.html` | Public (SSR-gated) | `lang` | Returns SSR-hydrated `index.html`; omits private inventory when `auth_mode="auth"` and unauthenticated. |
| `GET` | `/manifest.webmanifest` | Public | `lang` | Returns dynamic PWA manifest with active branding `brand_name`, `theme_color`, and icons. |
| `GET` | `/*` (non-`/api/`) | Public | — | Serves static files from `public/` with path-traversal protection and `no-cache` headers for `.html/.js/.css/.json/.webmanifest`. |

### 6.2 Authentication & Warehouses (`backend/routes/auth_warehouses.py`)

| Method | Path | Auth / RBAC | Request / Response Notes |
|---|---|---|---|
| `GET` | `/api/auth/status` | Public | Returns current `RequestContext` payload (`auth_mode`, `needs_setup`, `authenticated`, `user`, `warehouse_id`, `role`, `permissions`, `warehouses`). |
| `GET` | `/api/auth/me` | Auth (in `auth` mode) | Returns current `RequestContext` payload; `401` if unauthenticated in `auth` mode. |
| `POST` | `/api/auth/setup-local` | First setup | Activates `"local"` mode; optionally renames DB via `db_name` during first setup. |
| `POST` | `/api/auth/register` | Public (if `allow_public_registration` or first setup) | Body: `username`, `password`, optional `display_name`, `email`, `warehouse_name`, `db_name`. Returns `201` + sets session/warehouse cookies. |
| `POST` | `/api/auth/login` | Public | Body: `username`, `password`. Returns `200` + sets `app_session` & `app_warehouse` cookies. |
| `POST` | `/api/auth/logout` | Public | Invalidates session token and clears `app_session` & `app_warehouse` cookies. |
| `PUT` | `/api/auth/profile` | Auth | Updates `display_name`, `email`, or password (`current_password`, `new_password`). |
| `GET` | `/api/warehouses` | Auth (in `auth` mode) | Lists accessible warehouses (`items`) and active `warehouse_id`. |
| `POST` | `/api/warehouses` | Auth | Creates a new warehouse (`name`, optional `description`); caller becomes `owner`. Returns `201`. |
| `PUT` | `/api/warehouses/<id>` | Auth + Owner | Updates warehouse `name` / `description`. |
| `DELETE` | `/api/warehouses/<id>` | Auth + Owner | Deletes warehouse and updates `app_warehouse` cookie to fallback warehouse. |
| `POST` | `/api/warehouses/<id>/switch` | Auth | Switches active warehouse; updates session and `app_warehouse` cookie. |
| `GET` | `/api/warehouses/<id>/members` | Auth + Owner (or Admin) | Lists warehouse members and roles. |
| `POST` | `/api/warehouses/<id>/members` | Auth + Owner (or Admin) | Adds existing user or creates new user (`username`, `role`, optional `password`, `display_name`, `email`). Returns `201`. |
| `PUT` | `/api/warehouses/<id>/members/<user_id>` | Auth + Owner (or Admin) | Updates member `role` (`owner`, `editor`, `viewer`). |
| `DELETE` | `/api/warehouses/<id>/members/<user_id>` | Auth + Owner (or Admin) | Removes member from warehouse. |
| `GET` | `/api/warehouses/<id>/permissions` | Auth + Owner (or Admin) | Returns warehouse `visibility_matrix`. |
| `PUT` | `/api/warehouses/<id>/permissions` | Auth + Owner (or Admin) | Updates `visibility_matrix` for `editor` and `viewer` roles. |

### 6.3 Platform Administration (`backend/routes/admin.py`)

All `/api/admin/*` routes require **Platform Admin** (`db.require_platform_admin`).

| Method | Path | Notes |
|---|---|---|
| `GET` | `/api/admin/overview` | Returns platform-wide user, warehouse, and storage statistics. |
| `GET` | `/api/admin/users` | Lists all users (`items`). |
| `POST` | `/api/admin/users` | Creates user (`username`, `password`, `display_name`, `email`, `is_platform_admin`, `warehouse_name`, `create_warehouse_for_user`). Returns `201`. |
| `PUT` | `/api/admin/users/<id>` | Updates `display_name`, `email`, `is_active`, `is_platform_admin`, `new_password`. |
| `DELETE` | `/api/admin/users/<id>` | Deletes user by ID. |
| `GET` | `/api/admin/warehouses` | Lists all warehouses across the instance (`items`). |
| `PUT` | `/api/admin/warehouses/<id>` | Updates `name`, `description`, `owner_user_id`. |
| `DELETE` | `/api/admin/warehouses/<id>` | Deletes warehouse by ID. |
| `GET` | `/api/admin/backup` | Streams WAL-consistent SQLite backup binary (`<slug>-backup-YYYYMMDD-HHMMSS.db`). |
| `POST` | `/api/admin/restore` | Body: `data_base64` (max 7 MB decoded). Validates and restores SQLite backup. |

### 6.4 Inventory, Portfolio & Storage Locations (`backend/routes/inventory.py`)

| Method | Path | Auth / RBAC | Query Params | Notes |
|---|---|---|---|---|
| `GET` | `/api/health` | Public | — | Fallback health check (`{"status":"ok"}`). |
| `GET` | `/api/summary` | Auth | — | Returns `kpis` (`part_entries`, `total_parts_in_stock`, `on_hand_parts`, `loaned_parts`, `total_sets`, `complete_sets`, `incomplete_sets`, `unknown_set_entries`, `unknown_set_part_qty`, `open_missing_parts`, `active_loans`, `total_loaned_quantity`, `overdue_loans`, `removed_records`, `sold_records`, `sales_totals`), `brand_breakdown` (`brand`, `part_quantity`, `set_count`, `open_missing_count`), and `brand_totals` (prices masked if no `view_prices_invoices`). |
| `GET` | `/api/portfolio` | Auth + `view_prices_invoices` | `refresh` (`1`/`true`/`yes`) | Multi-currency portfolio valuation, ROI, and per-set breakdown. |
| `GET` | `/api/parts` | Auth | — | Lists active/removed parts in active warehouse. |
| `GET` | `/api/parts/<part_id>` | Auth | — | Part detail including removals and active loans. |
| `POST` | `/api/parts` | Auth + `manage_inventory` | — | Creates part (auto-generates `P-NNN` if `part_id` omitted). Returns `201`. |
| `PUT` | `/api/parts/<part_id>` | Auth + `manage_inventory` | — | Updates part; enforces `quantity >= active_loan_qty` and cleans up replaced photos. |
| `DELETE` | `/api/parts/<part_id>` | Auth + `manage_inventory` | — | Permanently deletes part (blocked if active loans exist). |
| `GET` | `/api/sets` | Auth | — | Lists sets in active warehouse. |
| `GET` | `/api/sets/<set_code>` | Auth | — | Set detail including linked parts, missing parts, removals, and loans. |
| `POST` | `/api/sets` | Auth + `manage_inventory` | — | Creates set (`set_code`, `set_name`, optional `eol_status`, `current_value`, `manual_pdf_id`, `manual_url`, etc.). Returns `201`. |
| `PUT` | `/api/sets/<set_code>` | Auth + `manage_inventory` | — | Updates set and cleans up replaced photos/manuals. |
| `DELETE` | `/api/sets/<set_code>` | Auth + `manage_inventory` | — | Permanently deletes set (blocked if active loans exist). |
| `GET` | `/api/missing` | Auth | — | Lists missing parts (`items`). |
| `POST` | `/api/missing` | Auth + `manage_inventory` | — | Creates missing part (`M-NNN` if `missing_id` omitted). Triggers async webhook if enabled. Returns `201`. |
| `PUT` | `/api/missing/<missing_id>` | Auth + `manage_inventory` | — | Updates missing part record. |
| `DELETE` | `/api/missing/<missing_id>` | Auth + `manage_inventory` | — | Deletes missing part record. |
| `GET` | `/api/locations` | Auth | — | Lists structured storage locations (`items`). |
| `POST` | `/api/locations` | Auth + `manage_lookups` | — | Creates storage location (`code`, `name`, `notes`). Returns `201` or `409` on duplicate code. |
| `PUT` | `/api/locations/<id>` | Auth + `manage_lookups` | — | Updates storage location. |
| `DELETE` | `/api/locations/<id>` | Auth + `manage_lookups` | — | Deletes storage location. |
| `POST` | `/api/barcodes/generate` | Auth + `manage_inventory` | — | Body: `scope` (`"parts"` or `"sets"`), `ids` (array). Generates unique EAN-13 barcodes. |

### 6.5 Lifecycle: Removals, Trades & Loans (`backend/routes/lifecycle.py`)

| Method | Path | Auth / RBAC | Notes |
|---|---|---|---|
| `GET` | `/api/removals` | Auth | Lists removal/trade records (`items`); prices masked if no `view_prices_invoices`. |
| `POST` | `/api/parts/<part_id>/remove` | Auth + `manage_inventory` | Removes partial/full quantity (`reason`, `quantity`, `permanent_delete`, `add_to_missing`, or `Traded` with `incoming_record` / `linked_item_*`). |
| `POST` | `/api/sets/<set_code>/remove` | Auth + `manage_inventory` | Removes set (`inventory_status = 'Removed'`), permanently deletes (`permanent_delete: true`), or creates trade item. |
| `POST` | `/api/removals/<id>/restore` | Auth + `manage_inventory` | Restores a non-restored removal back into active inventory. |
| `GET` | `/api/loans` | Auth | Lists loans (`items`). |
| `POST` | `/api/loans` | Auth + `manage_loans` | Creates loan (`item_type`: `"part"`/`"set"`, `item_id`, `recipient_or_location`, `quantity`, `loan_date`, `expected_return_date`). Returns `201`. |
| `POST` | `/api/loans/<id>/return` | Auth + `manage_loans` | Marks loan as `'Returned'` with `return_date`. |
| `DELETE` | `/api/loans/<id>` | Auth + `manage_loans` | Deletes loan record. |

### 6.6 Photos & PDF Manuals (`backend/routes/photos.py`)

| Method | Path | Auth / RBAC | Notes |
|---|---|---|---|
| `GET` | `/api/photos/<id>` | Auth (except active `brand_logo_photo_id`) | Serves JPEG/PNG/WebP bytes with `Cache-Control: public, max-age=31536000, immutable`. Invoice photos require `view_prices_invoices`. |
| `POST` | `/api/photos` | Auth + `manage_inventory` | Body: `data` (base64, max 512 KB decoded), optional `width`, `height`. Returns `201`. |
| `DELETE` | `/api/photos/<id>` | Auth + `manage_inventory` | Deletes photo and clears references; brand logo requires `owner`; invoice photo requires `view_prices_invoices`. |
| `GET` | `/api/manuals/<id>` | Auth | Serves PDF manual inline (`Content-Disposition: inline`). |
| `POST` | `/api/manuals` | Auth + `manage_inventory` | Body: `data` (base64 PDF, max 7 MB decoded), `filename`. Returns `201`. |
| `DELETE` | `/api/manuals/<id>` | Auth + `manage_inventory` | Deletes PDF manual and clears `sets.manual_pdf_id`. |

### 6.7 Lookups, Settings, Branding & Legal (`backend/routes/lookups_settings.py`)

| Method | Path | Auth / RBAC | Notes |
|---|---|---|---|
| `GET` | `/api/legal/license`, `/api/legal/notices` | Public | Serves `LICENSE` and `THIRD_PARTY_NOTICES.md` as `text/plain`. |
| `GET` | `/api/lookups` | Auth | Returns grouped `lookup_options` with localized labels. |
| `POST` | `/api/lookups` | Auth + `manage_lookups` | Creates lookup option (`category`, `value`, `labels`/`label_tr`/`label_en`, `parent_key` for `Color Shades`). Returns `201`. |
| `PUT` | `/api/lookups/<id>` | Auth + `manage_lookups` | Updates labels / `parent_key` (rejects protected lookups with `400`). |
| `DELETE` | `/api/lookups/<id>` | Auth + `manage_lookups` | Deletes non-protected lookup option. |
| `GET` | `/api/settings` | Auth | Returns public warehouse/global settings (secrets masked/omitted). |
| `PUT` | `/api/settings` | Auth + `manage_integrations` (global keys require Platform Admin) | Updates warehouse settings; `default_language` and `allow_public_registration` require Platform Admin. |
| `GET` | `/api/branding` | Public | Returns branding config (`brand_name`, `theme_color`, `logo_url`, taglines, disclaimers). |
| `PUT` | `/api/branding` | Platform Admin | Updates branding settings. |
| `POST` | `/api/branding/reset` | Platform Admin | Resets branding to `DEFAULT_BRANDING`. |
| `GET` | `/api/rss-feeds` | Auth | Lists configured RSS feeds. |
| `POST` | `/api/rss-feeds` | Auth + `manage_integrations` | Adds RSS feed (SSRF-validated). Returns `201`. |
| `PUT` | `/api/rss-feeds/<id>` | Auth + `manage_integrations` | Updates RSS feed. |
| `DELETE` | `/api/rss-feeds/<id>` | Auth + `manage_integrations` | Deletes RSS feed. |
| `GET` | `/api/search-providers` | Auth | Lists external search providers. |
| `POST` | `/api/search-providers` | Auth + `manage_integrations` | Adds custom search provider. Returns `201`. |
| `PUT` | `/api/search-providers/<id>` | Auth + `manage_integrations` | Updates search provider. |
| `DELETE` | `/api/search-providers/<id>` | Auth + `manage_integrations` | Deletes search provider. |
| `GET` | `/api/label-templates` | Auth | Lists label printing templates. |
| `POST` | `/api/label-templates` | Auth + (`print_labels` or `manage_integrations`) | Creates custom label template. Returns `201`. |
| `PUT` | `/api/label-templates/<id>` | Auth + (`print_labels` or `manage_integrations`) | Updates label template. |
| `DELETE` | `/api/label-templates/<id>` | Auth + (`print_labels` or `manage_integrations`) | Deletes custom label template. |
| `POST` | `/api/label-templates/reset` | Auth + (`print_labels` or `manage_integrations`) | Resets label templates to `DEFAULT_LABEL_TEMPLATES`. |

### 6.8 Import, Export & LDraw (`backend/routes/import_export.py`)

| Method | Path | Auth / RBAC | Notes |
|---|---|---|---|
| `GET` | `/api/templates/import.xlsx` | Auth + (`import_data` or `export_data`) | Downloads localized `.xlsx` import template. |
| `GET` | `/api/export/missing_bricklink.xml` | Auth + `export_data` | Exports open missing parts as BrickLink Wanted XML (requires `bricklink_xml_export_enabled`). |
| `GET` | `/api/export/parts.csv` | Auth + `export_data` | Exports parts as UTF-8 BOM semicolon-delimited CSV (formula-sanitized). |
| `GET` | `/api/export/sets.csv` | Auth + `export_data` | Exports sets as UTF-8 BOM semicolon-delimited CSV. |
| `GET` | `/api/export/missing.csv` | Auth + `export_data` | Exports missing parts as UTF-8 BOM semicolon-delimited CSV. |
| `POST` | `/api/import/xlsx` | Auth + `import_data` | Body: `data` (base64 `.xlsx`), `replace` (bool, default `true`). |
| `POST` | `/api/import/external` | Auth + `import_data` | Body: `data` (base64, max 5 MB), `filename`, `source` (`auto`/`bricklink_xml`/`rebrickable_csv`/`brickset_csv`/`brickfact_csv`), `mode` (`preview`/`commit`), `strategy` (`skip`/`merge`). |
| `POST` | `/api/ldraw/analyze` | Auth | Body: `data` (base64 `.ldr`/`.mpd`/`.io`, max 5 MB), `filename`, `match_mode` (`exact`/`color_family`/`any_color`). Returns BOM buildability report + 3D `scene`. |
| `POST` | `/api/ldraw/add-missing` | Auth + `manage_inventory` | Body: `items` (with `missing > 0`), optional `related_set_code` (defaults to `'UNKNOWN'`), `notes`. Creates `M-NNN` missing records. Returns `201`. |
| `POST` | `/api/ldraw/export-tray` | Auth + `export_data` | Body: optional `part_codes` (array), `title`. Downloads `parts_tray.ldr`. |

### 6.9 Preset Reports (`backend/routes/reports.py`)

All `/api/reports/*` endpoints are `GET` only and support `format=json|csv` (`format=csv` additionally requires `export_data`).

| Path | Auth / RBAC | Query Params | Notes |
|---|---|---|---|
| `/api/reports/purchases` | Auth + `view_prices_invoices` (+ `export_data` for CSV) | `format`, `date_from`, `date_to`, `brand`, `item_type` (`set`/`part`), `currency` | Purchase history & spend summary (`YYYY-MM-DD` dates). |
| `/api/reports/valuation` | Auth + `view_prices_invoices` (+ `export_data` for CSV) | `format`, `brand`, `eol_status` (`active`/`retiring_soon`/`retired`/`rumored`/`unknown`) | Set purchase cost vs. `current_value` valuation & ROI (`set_code`, `set_name`, `brand`, `part_count`, `eol_status`). |
| `/api/reports/inventory` | Auth (+ `export_data` for CSV) | `format`, `brand`, `location_id` (positive int or `"unassigned"`) | Inventory stock & storage location breakdown. |
| `/api/reports/loans` | Auth (+ `export_data` for CSV) | `format`, `status`, `date_from`, `date_to` | Loan history & active/overdue breakdown. |

### 6.10 External Integrations & Currency (`backend/routes/integrations.py`)

| Method | Path | Auth / RBAC | Query / Body Params | Notes |
|---|---|---|---|---|
| `POST` | `/api/integrations/brickognize` | Auth + `manage_inventory` | Body: `data` (base64 image) or `photo_id` | Requires `brickognize_enabled`. Returns part recognition candidates. |
| `POST` | `/api/integrations/webhooks/test` | Auth + `manage_integrations` | — | Sends test notification to configured webhook channels. |
| `POST` | `/api/integrations/webhooks/check-overdue` | Auth + `manage_integrations` | — | Queries overdue loans and dispatches digest notification. |
| `GET` | `/api/currency/rates` | Auth | `base`, `provider` (`frankfurter`/`tcmb`/`manual`), `refresh` (`1`/`true`/`yes`) | Returns cached or freshly fetched exchange rates. |
| `GET` | `/api/currency/verify-historical` | Auth | `date` (`YYYY-MM-DD`), `currency`, `base`, `recorded_rate`, `provider` | Compares recorded purchase rate against historical Frankfurter rate. |
| `GET` | `/api/integrations/lookup` | Auth + `manage_inventory` | `type` (`set`/`part`), `code`, `provider` (`rebrickable`/`brickset`) | Fetches set/part metadata from enabled external catalog API. |
| `GET` | `/api/integrations/rss` | Auth | `refresh` (`1`/`true`) | Returns 15-min cached RSS/Atom feed items if `rss_news_enabled` is true. |

---

## 7. Automated Test Suite (`scripts/run_tests.py`)

`scripts/run_tests.py` wraps `unittest` and Node.js checks with a watchdog enforcing both wall-clock and idle timeouts (default: `--timeout 180 --idle-timeout 45`).

### Common Commands
```bash
# Run all Python tests (default: --timeout 180 --idle-timeout 45)
python scripts/run_tests.py

# Run specific Python test module(s)
python scripts/run_tests.py tests/test_app.py tests/test_d1_auth_rbac.py

# Run frontend JS syntax checks (node --check) + Node.js unit tests
python scripts/run_tests.py --js

# Run an arbitrary command under the watchdog
python scripts/run_tests.py --timeout 60 --idle-timeout 20 --cmd python scripts/backup_sqlite.py --help
```

### Verified Test Inventory (225 Total Tests)

| File | Runner | Tests | Coverage Area |
|---|---|---|---|
| `tests/test_app.py` | `unittest` | 40 | Core CRUD, removals, trades, loans, photos, manuals, CSV export, XLSX import, SSR |
| `tests/test_c1_portfolio_currency.py` | `unittest` | 29 | Multi-currency rates, TCMB/Frankfurter, historical verification, portfolio ROI |
| `tests/test_c2_external_importers.py` | `unittest` | 12 | BrickLink XML/BSX, Rebrickable/Brickset/Brickfact CSV, XXE/ZIP-bomb guards |
| `tests/test_c3a_ldraw_bom.py` | `unittest` | 11 | `.ldr`/`.mpd`/`.io` BOM parsing, buildability matching, missing-part add, tray export |
| `tests/test_c3b_ldraw_3d.py` | `unittest` | 9 | LDraw 3D scene extraction, submodel transforms, depth & size guards |
| `tests/test_c4_storage_locations.py` | `unittest` | 7 | Structured `storage_locations` CRUD, linking, and deletion fallback |
| `tests/test_c5_reports.py` | `unittest` | 10 | Preset `purchases`, `valuation`, `inventory`, `loans` JSON/CSV reports & RBAC |
| `tests/test_d1_auth_rbac.py` | `unittest` | 10 | Auth modes, sessions, warehouses, RBAC matrix, price/invoice masking |
| `tests/test_d2_admin_backup.py` | `unittest` | 7 | Platform admin overview/users/warehouses, backup/restore API & CLI |
| `tests/test_d4_docker_health.py` | `unittest` | 22 | `/api/health`, `DATA_DIR` / `DB_PATH`, `.db_config.json`, first-setup DB rename |
| `tests/test_f1_webhooks.py` | `unittest` | 8 | Webhook dispatch, secret masking, missing-part & overdue-loan triggers |
| `tests/test_i18n.py` | `unittest` | 22 | Backend `i18n.py`, locale parity (`tr.json` vs `en.json`), SSR language hydration |
| `tests/test_schema_migration_en.py` | `unittest` | 3 | English SQLite schema defaults & lossless legacy Turkish column/value migration |
| `tests/test_security_hardening.py` | `unittest` | 24 | CSRF, CSP/headers, cookie flags, rate limiting, SSRF, ZIP-bomb/XXE, restore & RBAC guards |
| `tests/test_i18n_frontend.mjs` | `node --test` | 11 | `public/i18n.js`, `qrcode.js`, `calendar.js`, `barcode.js`, `ldraw_3d.js` |

---

## Related Documentation
- [Brickin English README](../README.md)
- [User Guide](USER_GUIDE.md)
- [Installation Guide](INSTALLATION.md)
- [Administration & Backup Guide](ADMIN_AND_BACKUP.md)
- [Contributing Guide](../CONTRIBUTING.md)
- [Security Policy](../SECURITY.md)
