# Security Policy & Architecture

This document describes the security controls implemented in **Brickin** and how to report vulnerabilities responsibly.

---

## Implemented Security Controls

### 1. Password Hashing & Authentication (`backend/repos/auth_rbac.py`)

- **Password Storage**: Passwords are hashed using Python's `hashlib.scrypt` with a 16-byte random salt (`os.urandom(16)`), parameters `n=16384`, `r=8`, `p=1`, `dklen=32`, stored in the format `scrypt$16384$8$1$<salt_hex>$<derived_hex>`.
- **Constant-Time Verification**: `verify_password()` compares derived keys using `hmac.compare_digest()`.
- **Password Length**: User passwords must be between 6 and 128 characters.
- **Session Lifecycle & Revocation**: Random session tokens are hashed with SHA-256 (`_hash_token()`) before storage in the `sessions` table; plaintext tokens are never stored in the database. Sessions expire after `SESSION_TTL_DAYS = 30`, and password changes or admin password resets revoke existing sessions for the affected user.
- **Registration & Rate Limiting**: Public registration (`allow_public_registration`) defaults to `"false"`. In local mode, `/api/auth/register` is restricted to loopback clients (ignoring spoofed `X-Forwarded-For` headers) or authenticated admins, and first-admin registration uses `BEGIN IMMEDIATE` to prevent race conditions. Authentication endpoints enforce per-IP rate limiting.

### 2. Session Cookies, CSRF & Security Headers (`backend/routes/auth_warehouses.py`, `server.py`)

- `app_session`: Set with `HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000`, and automatically includes `Secure` when served over TLS or behind a trusted HTTPS proxy (`X-Forwarded-Proto: https`).
- `app_warehouse`: Set with `SameSite=Lax; Path=/; Max-Age=2592000`.
- **CSRF Protection**: State-changing API requests validate `Origin`/`Referer` against the request `Host` and require `application/json` `Content-Type` where applicable.
- **HTTP Security Headers & Error Sanitization**: Responses include `Content-Security-Policy` (with zero inline `<script>` tags in `public/index.html`, initialized via `public/js/tab_init.js`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: same-origin`. Unhandled `409`/`500` JSON responses are sanitized so SQLite internals and filesystem paths are never exposed.
- **Media & Service Worker Caching**: Photos, invoices, manuals, and brand logos enforce tiered `Cache-Control` headers, and the Service Worker (`public/sw.js`, `app-shell-v55`) purges API and photo caches on logout or auth transitions.

### 3. Role-Based Access Control (`backend/db_core.py`, `backend/repos/auth_rbac.py`)

- **Warehouse Roles** (`VALID_WAREHOUSE_ROLES`): `owner`, `editor`, `viewer`.
- **Granular Feature Permissions** (`RBAC_FEATURES`):
  - `view_prices_invoices`
  - `manage_inventory`
  - `manage_loans`
  - `export_data`
  - `import_data`
  - `print_labels`
  - `manage_lookups`
  - `manage_integrations`
- `owner` always retains all permissions (`True`). `editor` and `viewer` permissions are enforced server-side via `require_auth()`, `require_permission()`, `require_owner()`, and `require_platform_admin()`. Price and invoice fields are stripped/masked when `view_prices_invoices` is disabled.

### 4. SSRF Protection & Upstream HTTP (`integrations.py`, `backend/http_utils.py`)

- `validate_rss_url()` restricts outbound requests (`_http_get()`, `_http_post_multipart()`, and HTTP redirects via `_SafeRedirectHandler`) to `http` and `https` schemes without embedded credentials.
- Hostnames matching `localhost` or `.localhost`, `.local`, `.internal`, `.lan`, `.home.arpa` are blocked.
- Literal IP addresses and DNS-resolved IP addresses (`_resolve_host_ips()`) are checked against `_is_blocked_ip()`, rejecting private, loopback, link-local, multicast, reserved, and unspecified ranges.
- Upstream HTTP reads are size-bounded, Rebrickable path segments are URL-quoted, and API keys are scrubbed from error messages.
- For self-hosted local-network RSS feeds, this check can be explicitly relaxed only by setting `ALLOW_PRIVATE_RSS=1`.

### 5. Path Traversal, File Validation, Parser Guards & Upload Limits (`backend/http_utils.py`, `backend/importers.py`, `backend/ldraw.py`, `excel_importer.py`)

- **Static File Serving**: `resolve_static_file()` resolves requested paths and verifies `candidate.is_relative_to(public_dir.resolve())` before reading files.
- **Identifier Validation**: Photo and manual IDs are validated against `^[A-Za-z0-9_-]{1,64}$` (`PHOTO_ID_RE`, `MANUAL_ID_RE`), and manual filenames are sanitized via `_sanitize_manual_filename()`. Frontend views also sanitize manual URLs (`sanitizeManualUrl()`) and escape rendered HTML.
- **Magic-Byte Inspection & Pre-Decode Caps**: Base64 payloads for photos, manuals, Brickognize, and XLSX imports are size-capped before decoding; uploaded photos are checked for `WEBP`, `JPEG`, or `PNG` signatures (`_detect_image_mime()`) and uploaded manuals for `%PDF-` (`_is_pdf_bytes()`).
- **Parser Hardening**:
  - **XLSX**: Rejects ZIP bombs with bounded entry/total decompression limits and guards against malformed cell references and out-of-bounds `sharedStrings` indices.
  - **XML (BrickLink/BSX)**: Rejects `DOCTYPE` and `ENTITY` declarations before `xml.etree.ElementTree.fromstring()` to prevent XXE/entity expansion.
  - **LDraw (`.mpd`/`.ldr`)**: Uses DAG memoization and a visit budget to prevent exponential submodel expansion.
- **Enforced Payload Limits**:
  - `MAX_BODY_BYTES`: 10 MB (`10 * 1024 * 1024`)
  - `MAX_PHOTO_BYTES`: 512 KB (`512 * 1024`)
  - `MAX_MANUAL_BYTES`: 7 MB (`7 * 1024 * 1024`)
  - `MAX_BACKUP_BYTES`: 7 MB (`7 * 1024 * 1024`)

### 6. Formula-Safe CSV Export (`backend/http_utils.py`)

- `_sanitize_csv_cell()` neutralizes CSV/spreadsheet formula injection by prefixing leading `=`, `+`, `@`, `	`, `
` (and non-numeric leading `-`) characters with a single quote (`'`).

### 7. HTTPS & Reverse Proxy Guidance (`server.py`)

- **Built-in TLS**: Set `SSL_CERT` and `SSL_KEY` to PEM certificate and private key paths; `server.py` wraps the socket using `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)`.
- **Reverse Proxy**: When deploying behind Nginx, Caddy, or Traefik on a public or shared network, terminate TLS at the proxy, forward traffic to `http://127.0.0.1:8080` (or the container port), and restrict direct access to the application port.

### 8. SQLite Backup & Restore Security (`backend/repos/admin.py`, `scripts/backup_sqlite.py`)

- Backups use SQLite's online `Connection.backup()` API with a 15-second deadline.
- Restores validate `MAX_BACKUP_BYTES`, the 16-byte SQLite file header magic, `PRAGMA integrity_check`, and required schema tables (`_REQUIRED_BACKUP_TABLES`), and reject databases containing `TRIGGER`, `VIEW`, or `VIRTUAL TABLE` definitions before atomically replacing the live database.
- The CLI tool (`scripts/backup_sqlite.py restore`) requires `--yes` to prevent accidental non-interactive overwrites.
- Store backup `.db` files in restricted directories: they contain inventory data, API keys configured in settings, and hashed credentials.

---

## Reporting a Vulnerability

If you discover a security vulnerability in Brickin:

1. **Do not open a public GitHub issue** with exploit details or proof-of-concept payloads.
2. Report the issue privately to the repository maintainers (via GitHub Private Vulnerability Reporting / Security Advisories, or the maintainer contact listed on the repository).
3. Include:
   - Affected file(s), endpoint(s), or component(s)
   - Steps to reproduce or a minimal proof-of-concept
   - Potential impact and any suggested remediation

Maintainers will acknowledge receipt, investigate, and coordinate a fix before public disclosure.
