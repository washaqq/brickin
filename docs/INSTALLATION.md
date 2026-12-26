**English** | [Türkçe](tr/KURULUM.md)

# Installation & Deployment Guide

Brickin is a zero-dependency Python web application backed by SQLite (WAL mode) and a vanilla JavaScript frontend. You can run it directly with Python or deploy it with Docker and Docker Compose.

---

## 1. Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.10+** | Required for local execution. Uses only the Python standard library (`sqlite3`, `http.server`, `ssl`, `json`, etc.) — no `pip install` needed. |
| **Docker & Docker Compose** | Optional; recommended for containerized self-hosting (`Dockerfile` uses `python:3.13-slim`). |
| **Node.js v18+** | Optional; only required if you want to run the frontend i18n verification script (`node tests/test_i18n_frontend.mjs`). |

> **No Artificial Limits:** This self-hosted solution imposes **no application-level quotas** on parts, sets, warehouses, or users. Because it runs on single-file SQLite (WAL), the only practical boundaries are your own hardware and SQLite's storage/concurrency limits.

---

## 2. Local Python Setup

Clone or download the repository, then start the server directly from the project root.

### Windows (PowerShell)

```powershell
# Start with defaults (http://0.0.0.0:8080, DB in current directory)
python server.py
```

With custom host, port, and data directory:

```powershell
$env:HOST = "127.0.0.1"
$env:PORT = "8080"
$env:DATA_DIR = "C:\brickin-data"
python server.py
```

### macOS / Linux

```bash
# Start with defaults (http://0.0.0.0:8080, DB in current directory)
python3 server.py
```

With custom host, port, and data directory:

```bash
HOST=127.0.0.1 PORT=8080 DATA_DIR=/var/lib/brickin python3 server.py
```

### Optional: Verify Your Installation

```bash
python -m unittest discover -s tests
node tests/test_i18n_frontend.mjs   # Optional, requires Node.js v18+
```

---

## 3. Docker & Docker Compose Setup

The repository includes a production-ready `Dockerfile` and `docker-compose.yml`:

- Runs as a non-root user (`appuser`).
- Stores the SQLite database and `.db_config.json` in `/data` (`DATA_DIR=/data`), backed by the `inventory_data` named volume.
- Exposes port `8080` (configurable via `PORT` in your shell or `.env` file).
- Includes a built-in `HEALTHCHECK` polling `GET /api/health` every `30s` (`timeout: 5s`, `retries: 3`, `start_period: 10s`).
- Configured with `restart: unless-stopped`.

Start the container:

```bash
docker compose up -d --build
```

Check container status and health:

```bash
docker compose ps
docker compose logs -f app
```

Stop the container:

```bash
docker compose down
```

> **Note:** `docker compose down` preserves the `inventory_data` volume. Never pass `-v` unless you intend to delete your database volume.

---

## 4. First-Setup Wizard

When you open Brickin in a browser for the first time (when no users exist and `auth_mode` is not yet configured), the **Initial Setup** wizard is displayed automatically.

### Optional Database File Name

At the top of the setup screen, you may enter an optional **Database File Name** (`db_name`):

- Allowed characters: `1–48` ASCII letters, digits, underscores, or hyphens (`^[a-zA-Z0-9_-]{1,48}$`, with an optional `.db` suffix).
- If left blank, Brickin automatically generates a random filename in the format `inv_<8hex>.db` (for example, `inv_a3f9c1b2.db`).
- The chosen filename is persisted in `.db_config.json` inside `DATA_DIR` (or the application root if `DATA_DIR` is not set).
- If the `DB_PATH` environment variable is explicitly set, renaming during first setup is disabled and `DB_PATH` is always used directly.

### Choosing an Operating Mode

1. **Local Mode (Single User)** (`POST /api/auth/setup-local`):
   - Jumps straight into the inventory without a login screen.
   - Grants full `owner` permissions across all features.
   - You can upgrade to Multi-User Mode later at any time under **Settings → Account** (*Create Account & Enable Login*), which transfers existing inventory to the new owner account and Warehouse #1.
2. **Multi-User & Warehouse Mode** (`POST /api/auth/register`):
   - Creates the first user account, automatically promoting it to **Platform Administrator** (`is_platform_admin = 1`) and **Owner** of Warehouse #1.
   - Requires a **Username** (3–40 characters: letters, digits, `.`, `_`, `-`) and **Password** (minimum 6 characters, hashed with `scrypt`).
   - Optionally accepts **Display Name**, **Email**, and **Initial Warehouse Name**.

---

## 5. Environment Variables Reference

All configuration can be supplied via environment variables. See [`.env.example`](../.env.example) and [`README.md`](../README.md) for a quick-start template and project overview.

| Variable | Default | Description |
|---|---|---|
| `HOST` | `0.0.0.0` | Network interface to bind. Use `127.0.0.1` to restrict to localhost (for example behind a reverse proxy). |
| `PORT` | `8080` | TCP port the HTTP/HTTPS server listens on. |
| `DATA_DIR` | App root | Base directory where `.db_config.json` and the default SQLite database file are stored. Set to `/data` in Docker. |
| `DB_PATH` | *(unset)* | Explicit path to the SQLite database file. When set, overrides `DATA_DIR` and `.db_config.json` and disables first-setup DB renaming. |
| `SSL_CERT` | *(unset)* | Path to a PEM-encoded TLS certificate chain file. Must be paired with `SSL_KEY` to enable built-in HTTPS. |
| `SSL_KEY` | *(unset)* | Path to the PEM-encoded private key file matching `SSL_CERT`. |
| `APP_QUIET` | `0` | Set to `1` to suppress per-request HTTP access log lines. |
| `ALLOW_PRIVATE_RSS` | `0` | Set to `1` to allow RSS feed URLs pointing to private/LAN IP addresses. |

---

## 6. LAN Access & Built-In HTTPS

### LAN Access

By default, `HOST=0.0.0.0` binds all network interfaces. On startup, Brickin prints both the local URL and the detected LAN IP address:

```text
Inventory web server running:
  Local:   http://127.0.0.1:8080
  Network: http://192.168.1.50:8080
```

Ensure your OS firewall allows incoming TCP traffic on `PORT` (default `8080`) if you want to access Brickin from phones, tablets, or other computers on your local network.

### Built-In HTTPS

If you want direct TLS termination without a reverse proxy, provide both `SSL_CERT` and `SSL_KEY`:

```bash
SSL_CERT=/path/to/fullchain.pem SSL_KEY=/path/to/privkey.pem python3 server.py
```

Brickin loads the certificate and key into `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)` and serves over `https://`.

---

## 7. Reverse Proxy Examples (Nginx & Caddy)

For internet-facing or custom-domain deployments, bind Brickin to `HOST=127.0.0.1` and place Nginx or Caddy in front of it.

> **Upload Size Limit:** Brickin accepts request bodies up to `10 MB` (`MAX_BODY_BYTES`), including base64-encoded `.xlsx` imports, PDF manuals (up to `7 MB` raw), and `.db` backup restores (up to `7 MB` raw). Configure your proxy to allow at least `15M` so base64 payloads are not rejected with `413`.

### Nginx

```nginx
server {
    listen 80;
    server_name brickin.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name brickin.example.com;

    ssl_certificate     /etc/letsencrypt/live/brickin.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/brickin.example.com/privkey.pem;

    client_max_body_size 15M;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### Caddy

Caddy automatically provisions and renews TLS certificates and forwards standard `Host` and `X-Forwarded-*` headers:

```caddyfile
brickin.example.com {
    request_body {
        max_size 15MB
    }
    reverse_proxy 127.0.0.1:8080
}
```

---

## 8. Safe Upgrades & Migrations

Brickin runs idempotent schema initialization and migrations (`init_db()`) automatically on every startup. To upgrade safely:

1. **Create a backup first** (via **Settings → Admin → SQLite Backup** or `scripts/backup_sqlite.py`).
2. **Pull the new code** (`git pull`) or update your release archive.
3. **Restart the service**:
   - **Local Python:** Stop `server.py` (`Ctrl+C`) and start it again (`python server.py` / `python3 server.py`).
   - **Docker Compose:**
     ```bash
     docker compose up -d --build
     ```
4. **Verify health** by checking `GET /api/health` returns `200 {"status": "ok", "database": "ok"}`.

---

## 9. Troubleshooting FAQ

**Port 8080 is already in use**
- Start with a different port: `PORT=8090 python3 server.py` (or set `PORT=8090` in Docker Compose).

**Where is my database stored?**
- If `DB_PATH` is set, that exact path is used.
- Otherwise, Brickin checks `DATA_DIR/.db_config.json` (or `./.db_config.json` if `DATA_DIR` is unset) for `{"db_filename": "..."}`. If absent, it defaults to `inventory.db` in `DATA_DIR` (or the app root).

**Why do I see `.db-wal` and `.db-shm` files next to my `.db` file?**
- Brickin opens SQLite in WAL (`PRAGMA journal_mode = WAL`) mode for safe concurrent reads and writes. Do not delete `-wal` or `-shm` files while the server is running; always use the Admin Console backup or `scripts/backup_sqlite.py` rather than copying raw `.db` files on a live server.

**Web UI restore fails with a file size error**
- The Web UI restore endpoint (`POST /api/admin/restore`) enforces a `7 MB` raw backup limit (`MAX_BACKUP_BYTES`). For databases larger than `7 MB`, use the CLI tool: `python scripts/backup_sqlite.py restore <backup_file> --yes`.

**Cannot access from another device on my LAN**
- Confirm `HOST` is `0.0.0.0` (not `127.0.0.1`) and allow TCP port `8080` (or your custom `PORT`) through your host firewall.
