**English** | [Türkçe](tr/YONETIM_VE_YEDEKLEME.md)

# Administration, RBAC & Backup Guide

This guide covers Brickin's authentication modes, Role-Based Access Control (RBAC), multi-warehouse ownership rules, the Admin Console, SQLite backup and restore workflows, health monitoring, and data portability.

---

## 1. Operating Modes: Single-User vs. Multi-User

Brickin supports two authentication modes, stored in `app_settings` (`auth_mode`):

| Mode | `auth_mode` | Behavior |
|---|---|---|
| **Local Mode (Single User)** | `local` | No login screen or session cookie required. Every request runs with `role = "owner"` and all RBAC features enabled. |
| **Multi-User Mode** | `auth` | Requires authentication via `app_session` (`HttpOnly; SameSite=Lax`, 30-day TTL) and `app_warehouse` cookies. Passwords are hashed with `scrypt`. Supports multiple users, multiple warehouses, and per-warehouse RBAC. |

> **Upgrading from Local to Multi-User:** In Local Mode, open **Settings → Account** and use **Create Account & Enable Login**. Existing inventory records are automatically assigned to Warehouse #1 and your new owner account (which also becomes Platform Administrator).

---

## 2. Roles, Permissions & RBAC Matrix

In Multi-User Mode, permissions are scoped **per warehouse**. Each warehouse defines three roles (`VALID_WAREHOUSE_ROLES`):

- `owner`: Full control over the warehouse, its members, and its RBAC visibility matrix. All 8 permission flags are permanently `true` for `owner`.
- `editor`: Operational contributor. Permissions are configurable per warehouse.
- `viewer`: Read-only member by default. Financial fields and invoice photos are hidden whenever `view_prices_invoices` is `false`.

### Permission Keys & Default Matrix

The table below shows all 8 `RBAC_FEATURES` and their default values (`DEFAULT_VISIBILITY_MATRIX`):

| Permission Key | Description | `owner` | `editor` (default) | `viewer` (default) |
|---|---|---|---|---|
| `view_prices_invoices` | View purchase/sale prices, valuation metrics, and invoice photos | `true` | `true` | `false` |
| `manage_inventory` | Create, edit, and delete parts, sets, missing parts, and photos | `true` | `true` | `false` |
| `manage_loans` | Create, return, and delete loans | `true` | `true` | `false` |
| `export_data` | Export CSV files, BrickLink XML, and CSV reports | `true` | `true` | `false` |
| `import_data` | Import Excel (`.xlsx`) and external catalog files | `true` | `false` | `false` |
| `print_labels` | Use the Label Printing Studio | `true` | `true` | `false` |
| `manage_lookups` | Manage lookup options and custom color shades | `true` | `true` | `false` |
| `manage_integrations` | Configure integrations, RSS feeds, and label templates | `true` | `false` | `false` |

Warehouse owners can customize the `editor` and `viewer` columns per warehouse under **Settings → Warehouses** (`GET/PUT /api/warehouses/<id>/permissions`).

> **Price & Invoice Masking:** When `view_prices_invoices` is `false`, the backend strips purchase prices, exchange rates, currencies, valuation/profit metrics, sale prices, and invoice photo references from API responses and summary totals.

---

## 3. Warehouse Ownership & Membership Rules

- **Primary Owner (`owner_user_id`):** Every warehouse has a primary owner recorded on `warehouses.owner_user_id` (and in `warehouse_members`). The primary owner cannot be demoted or removed via member management.
- **Platform Administrators (`is_platform_admin = 1`):** Platform admins have effective `owner` access across all warehouses.
- **Creating & Switching Warehouses:** Authenticated users can create new warehouses (`POST /api/warehouses`) and switch their active warehouse (`POST /api/warehouses/<id>/switch`).
- **Managing Members:** Warehouse owners can add existing users or create new user accounts inline (`POST /api/warehouses/<id>/members`), change member roles (`PUT /api/warehouses/<id>/members/<user_id>`), or remove members (`DELETE /api/warehouses/<id>/members/<user_id>`).
- **Deleting Warehouses:** Only an `owner` (or platform admin) can delete a warehouse (`DELETE /api/warehouses/<id>`). Deleting a warehouse permanently removes its scoped parts, sets, missing parts, loans, removals, lookups, warehouse settings, manuals, and photos (excluding any photo currently used as the platform brand logo). **The last remaining warehouse cannot be deleted**, and a non-admin owner cannot delete their only accessible warehouse.

---

## 4. Admin Console Overview

Platform administrators (and Local Mode users) can open **Settings → Admin** to manage the entire instance.

| Capability | Endpoint(s) | Details |
|---|---|---|
| **System Overview** | `GET /api/admin/overview` | Displays total/active/admin users, warehouse count, parts/sets/missing counts, photos/manuals counts, SQLite database size (`db_size_bytes`), `auth_mode`, `allow_public_registration`, and `default_language`. |
| **Access & Branding** | Settings API | Toggle **Allow Public Registration** (self-registration on the sign-in screen) and jump to **Branding & Appearance**. |
| **User Management** | `GET/POST /api/admin/users`, `PUT/DELETE /api/admin/users/<id>` | Create users (optionally granting platform admin or creating a personal warehouse), edit display name/email, reset passwords, activate/deactivate accounts, grant/revoke admin role, and delete users. Deleting a user reassigns any owned warehouses to the acting administrator. Safety guards prevent deactivating, demoting, or deleting yourself or the last active platform administrator. |
| **Warehouse Management** | `GET /api/admin/warehouses`, `PUT/DELETE /api/admin/warehouses/<id>` | Inspect all warehouses with owner and record counts, transfer warehouse ownership to another active user, or delete unused warehouses (last warehouse protected). |
| **SQLite Backup & Restore** | `GET /api/admin/backup`, `POST /api/admin/restore` | Download a live SQLite snapshot or restore from a `.db` backup (desktop view only). |

---

## 5. Web UI SQLite Backup & Restore

In **Settings → Admin → SQLite Backup**:

> **Desktop-Only UX:** Database (`.db`) download and restore controls are available on **desktop viewports only**. On mobile viewports, the UI displays a notice directing you to use a desktop browser (or the CLI tool).

- **Download Backup (`.db`):** Calls `GET /api/admin/backup`, which uses SQLite's online `sqlite3.Connection.backup()` API (with a 15-second deadline) to produce a consistent snapshot without stopping the server. The file downloads as `<brand-slug>-backup-YYYYMMDD-HHMMSS.db` with `Cache-Control: no-store`.
- **Restore from Backup:** Calls `POST /api/admin/restore` with a base64-encoded `.db`, `.sqlite`, or `.sqlite3` file (maximum `7 MB` raw via the Web UI). Before overwriting the live database, the backend:
  1. Verifies the SQLite header (`SQLite format 3\0`).
  2. Runs `PRAGMA integrity_check`.
  3. Confirms required core tables exist (`warehouses`, `parts`, `sets`, `app_settings`).
  4. Runs `init_db()` migrations on the staged copy, atomically replaces the live database via `sqlite3.Connection.backup()`, and checkpoints the WAL (`PRAGMA wal_checkpoint(TRUNCATE)`).

---

## 6. CLI Backup & Restore (`scripts/backup_sqlite.py`)

For automated backups, large databases (over `7 MB`), or headless servers, use the zero-dependency CLI script `scripts/backup_sqlite.py`. It uses the same WAL-safe online `sqlite3.Connection.backup()` mechanism and automatically resolves the active database path via `DB_PATH`, `DATA_DIR/.db_config.json`, or the default path.

### Backup with Rotation

Create timestamped `backup-YYYYMMDD-HHMMSS.db` files in `./backups` and keep only the newest 7:

```bash
python scripts/backup_sqlite.py backup --dir ./backups --keep 7
```

Specify an explicit database path if needed:

```bash
python scripts/backup_sqlite.py backup --dir ./backups --keep 7 --db /path/to/inventory.db
```

### Backup to an Explicit File

```bash
python scripts/backup_sqlite.py backup --output ./backup.db
python scripts/backup_sqlite.py backup --output ./backup.db --db /path/to/inventory.db
```

### Restore from a Backup File

Restoring overwrites the target database, so `--yes` is required for non-interactive confirmation:

```bash
python scripts/backup_sqlite.py restore ./backups/backup-20260101-020000.db --yes
python scripts/backup_sqlite.py restore ./backup.db --db /path/to/inventory.db --yes
```

### Docker Compose Backup

Run the CLI inside the running `app` container so it backs up `/data`:

```bash
docker compose exec app python scripts/backup_sqlite.py backup --dir /data/backups --keep 7
```

### Automated Scheduling

#### Linux / macOS (`cron`)

Run a daily backup at 03:00 UTC keeping 7 days of snapshots:

```cron
0 3 * * * cd /opt/brickin && /usr/bin/python3 scripts/backup_sqlite.py backup --dir /var/backups/brickin --keep 7 >> /var/log/brickin-backup.log 2>&1
```

For Docker Compose:

```cron
0 3 * * * cd /opt/brickin && docker compose exec -T app python scripts/backup_sqlite.py backup --dir /data/backups --keep 7 >> /var/log/brickin-backup.log 2>&1
```

#### Windows (Task Scheduler)

Create a daily scheduled task via PowerShell (runs at `03:00`):

```powershell
$action = New-ScheduledTaskAction -Execute "python.exe" -Argument "scripts\backup_sqlite.py backup --dir C:\brickin-backups --keep 7" -WorkingDirectory "C:\path\to\brickin"
$trigger = New-ScheduledTaskTrigger -Daily -At 3am
Register-ScheduledTask -TaskName "BrickinSQLiteBackup" -Action $action -Trigger $trigger -Description "Daily WAL-safe SQLite backup for Brickin"
```

---

## 7. Health Monitoring (`GET /api/health`)

Brickin exposes an unauthenticated health endpoint supporting both `GET` and `HEAD`:

- **Healthy (`200 OK`):** Executes `SELECT 1` on SQLite and returns:
  ```json
  {"status": "ok", "database": "ok"}
  ```
  with header `Cache-Control: no-store`.
- **Unhealthy (`503 Service Unavailable`):** On `sqlite3.Error` or `OSError`, returns:
  ```json
  {"status": "error", "database": "error"}
  ```

This endpoint is used by both `Dockerfile` and `docker-compose.yml` healthchecks and is suitable for Uptime Kuma, Prometheus blackbox exporters, or reverse-proxy health probes.

---

## 8. Maintenance & Data Portability

In addition to full SQLite `.db` snapshots (which preserve all warehouses, users, settings, photos, manuals, and history), Brickin provides portable exports scoped to the active warehouse:

- **CSV Exports** (requires `export_data`):
  - `GET /api/export/parts.csv`
  - `GET /api/export/sets.csv`
  - `GET /api/export/missing.csv`
- **BrickLink Wanted List XML** (requires `export_data` and `bricklink_xml_export_enabled`):
  - `GET /api/export/missing_bricklink.xml`
- **Preset Reports in JSON or CSV** (`format=json` or `format=csv`; CSV requires `export_data`):
  - `GET /api/reports/purchases?format=json|csv`
  - `GET /api/reports/valuation?format=json|csv`
  - `GET /api/reports/inventory?format=json|csv`
  - `GET /api/reports/loans?format=json|csv`
- **Excel Import Template** (requires `import_data` or `export_data`):
  - `GET /api/templates/import.xlsx`
