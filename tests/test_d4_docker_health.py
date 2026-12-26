"""Phase D4 automated tests for /api/health, DB path resolution, backup CLI, and Docker artifacts."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import db
import server

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"
BACKUP_SCRIPT = ROOT_DIR / "scripts" / "backup_sqlite.py"
EXPECTED_HEALTH_OK = {"status": "ok", "database": "ok"}
EXPECTED_HEALTH_ERROR = {"status": "error", "database": "error"}


def _http_request(
    port: int,
    method: str,
    path: str,
    body: dict | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers: dict[str, str] = {"Connection": "close"}
    payload: bytes | None = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()


class _BaseD4ServerTestCase(unittest.TestCase):
    """Isolated temp SQLite DB + ThreadingHTTPServer per test."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "d4_test.db"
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
        self.thread.join(timeout=2)
        self.tmp_dir.cleanup()


class HealthEndpointTest(_BaseD4ServerTestCase):
    """Tests for unauthenticated GET/HEAD /api/health endpoint."""

    def test_health_get_and_head_in_local_mode(self) -> None:
        status, _, setup_raw = _http_request(self.port, "POST", "/api/auth/setup-local", {})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(setup_raw.decode("utf-8"))["auth_mode"], "local")

        status, headers, raw = _http_request(self.port, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload, EXPECTED_HEALTH_OK)
        self.assertEqual(set(payload.keys()), {"status", "database"})

        head_status, head_headers, head_raw = _http_request(self.port, "HEAD", "/api/health")
        self.assertEqual(head_status, 200)
        self.assertEqual(head_headers.get("cache-control"), "no-store")
        self.assertEqual(head_raw, b"")

    def test_health_get_unauthenticated_in_auth_mode(self) -> None:
        # Registering the first user switches the instance into auth mode.
        status, _, reg_raw = _http_request(
            self.port,
            "POST",
            "/api/auth/register",
            {"username": "healthadmin", "password": "StrongPassword1!"},
        )
        self.assertEqual(status, 201, reg_raw.decode("utf-8", errors="replace"))

        # Fresh unauthenticated request (no cookies sent).
        status, headers, raw = _http_request(self.port, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload, EXPECTED_HEALTH_OK)
        self.assertEqual(set(payload.keys()), {"status", "database"})

    def test_health_returns_503_when_sqlite_errors(self) -> None:
        with mock.patch.object(
            db,
            "connection_scope",
            side_effect=sqlite3.OperationalError("simulated database failure"),
        ):
            status, headers, raw = _http_request(self.port, "GET", "/api/health")
            self.assertEqual(status, 503)
            self.assertEqual(headers.get("cache-control"), "no-store")
            payload = json.loads(raw.decode("utf-8"))
            self.assertEqual(payload, EXPECTED_HEALTH_ERROR)

            head_status, head_headers, head_raw = _http_request(self.port, "HEAD", "/api/health")
            self.assertEqual(head_status, 503)
            self.assertEqual(head_headers.get("cache-control"), "no-store")
            self.assertEqual(head_raw, b"")


class ServerConfigAndInitTest(unittest.TestCase):
    """Tests for server constants, DB path precedence, and nested dir init."""

    def test_max_photo_bytes_exported_positive_int(self) -> None:
        self.assertTrue(hasattr(server, "MAX_PHOTO_BYTES"))
        self.assertIsInstance(server.MAX_PHOTO_BYTES, int)
        self.assertNotIsInstance(server.MAX_PHOTO_BYTES, bool)
        self.assertGreater(server.MAX_PHOTO_BYTES, 0)

    def test_resolve_default_db_path_precedence(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(server.resolve_default_db_path(), server.DEFAULT_DB_PATH)

        with mock.patch.dict(os.environ, {"DATA_DIR": "/custom/data"}, clear=True):
            self.assertEqual(
                server.resolve_default_db_path(),
                Path("/custom/data") / "inventory.db",
            )

        with mock.patch.dict(os.environ, {"DB_PATH": "", "DATA_DIR": "/custom/data"}, clear=True):
            self.assertEqual(
                server.resolve_default_db_path(),
                Path("/custom/data") / "inventory.db",
            )

        with mock.patch.dict(
            os.environ,
            {"DB_PATH": "/explicit/path.db", "DATA_DIR": "/custom/data"},
            clear=True,
        ):
            self.assertEqual(server.resolve_default_db_path(), Path("/explicit/path.db"))

        with mock.patch.dict(os.environ, {"DB_PATH": "   ", "DATA_DIR": "  \t  "}, clear=True):
            self.assertEqual(server.resolve_default_db_path(), server.DEFAULT_DB_PATH)

        with mock.patch.dict(
            os.environ,
            {"DB_PATH": "   ", "DATA_DIR": "  /trimmed/data  "},
            clear=True,
        ):
            self.assertEqual(
                server.resolve_default_db_path(),
                Path("/trimmed/data") / "inventory.db",
            )

    def test_ensure_initialized_creates_nested_parent_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            nested_db = Path(tmp) / "a" / "b" / "c" / "inventory.db"
            self.assertFalse(nested_db.parent.exists())
            cfg = server.AppConfig(db_path=nested_db, public_dir=PUBLIC_DIR)
            server.ensure_initialized(cfg)
            self.assertTrue(nested_db.is_file())
            with db.connection_scope(nested_db) as conn:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
            self.assertIn("app_settings", tables)
            self.assertIn("parts", tables)


class BackupSqliteCliTest(unittest.TestCase):
    """CLI integration tests for scripts/backup_sqlite.py."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.src_db = self.root / "source.db"
        cfg = server.AppConfig(db_path=self.src_db, public_dir=PUBLIC_DIR)
        server.ensure_initialized(cfg)
        with db.connection_scope(self.src_db) as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(str(mode).lower(), "wal")
            conn.execute(
                """
                INSERT INTO parts (
                    part_id, brand, part_code, part_name, category, set_connection,
                    color, quantity, notes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("P-D4-001", "LEGO", "3001", "Brick 2x4", "Brick", "Loose / Single Part", "Red", 42, "D4 backup test brick"),
            )
            conn.commit()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(BACKUP_SCRIPT), *args],
            cwd=str(ROOT_DIR),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )

    def test_backup_dir_rotation_keeps_newest_two(self) -> None:
        backup_dir = self.root / "backups"
        for _ in range(3):
            res = self._run_cli("backup", "--db", str(self.src_db), "--dir", str(backup_dir), "--keep", "2")
            self.assertEqual(res.returncode, 0, res.stderr)

        kept = sorted(backup_dir.glob("backup-*.db"))
        self.assertEqual(len(kept), 2, [p.name for p in kept])
        for path in kept:
            with contextlib.closing(sqlite3.connect(path)) as conn:
                count = conn.execute(
                    "SELECT quantity FROM parts WHERE part_code = ?", ("3001",)
                ).fetchone()[0]
            self.assertEqual(count, 42)

    def test_backup_output_creates_nested_parent_dir(self) -> None:
        out_file = self.root / "nested" / "sub" / "manual.db"
        res = self._run_cli("backup", "--db", str(self.src_db), "--output", str(out_file))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(out_file.is_file())
        with contextlib.closing(sqlite3.connect(out_file)) as conn:
            row = conn.execute(
                "SELECT part_code, quantity, notes FROM parts WHERE part_code = ?", ("3001",)
            ).fetchone()
        self.assertEqual(tuple(row), ("3001", 42, "D4 backup test brick"))

    def test_backup_missing_db_fails_cleanly(self) -> None:
        missing_db = self.root / "does_not_exist.db"
        out_file = self.root / "out.db"
        res = self._run_cli("backup", "--db", str(missing_db), "--output", str(out_file))
        self.assertNotEqual(res.returncode, 0)
        self.assertTrue(res.stderr.strip())
        self.assertFalse(out_file.exists())

    def test_restore_roundtrip_with_yes(self) -> None:
        backup_file = self.root / "snap.db"
        res = self._run_cli("backup", "--db", str(self.src_db), "--output", str(backup_file))
        self.assertEqual(res.returncode, 0, res.stderr)

        target_db = self.root / "restored" / "target.db"
        res = self._run_cli("restore", str(backup_file), "--db", str(target_db), "--yes")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(target_db.is_file())
        with db.connection_scope(target_db) as conn:
            row = conn.execute(
                "SELECT part_code, quantity, notes FROM parts WHERE part_code = ?", ("3001",)
            ).fetchone()
        self.assertEqual(tuple(row), ("3001", 42, "D4 backup test brick"))

    def test_restore_without_yes_fails_without_hanging(self) -> None:
        backup_file = self.root / "snap_noyes.db"
        res = self._run_cli("backup", "--db", str(self.src_db), "--output", str(backup_file))
        self.assertEqual(res.returncode, 0, res.stderr)

        target_db = self.root / "should_not_exist.db"
        res = self._run_cli("restore", str(backup_file), "--db", str(target_db))
        self.assertNotEqual(res.returncode, 0)
        self.assertTrue(res.stderr.strip())
        self.assertFalse(target_db.exists())

    def test_restore_corrupt_file_fails_cleanly(self) -> None:
        corrupt_file = self.root / "corrupt.db"
        corrupt_file.write_bytes(b"not a valid sqlite database payload")
        target_db = self.root / "corrupt_target.db"
        res = self._run_cli("restore", str(corrupt_file), "--db", str(target_db), "--yes")
        self.assertNotEqual(res.returncode, 0)
        self.assertTrue(res.stderr.strip())

    def test_restore_missing_file_fails_cleanly(self) -> None:
        missing_file = self.root / "missing_backup.db"
        target_db = self.root / "missing_target.db"
        res = self._run_cli("restore", str(missing_file), "--db", str(target_db), "--yes")
        self.assertNotEqual(res.returncode, 0)
        self.assertTrue(res.stderr.strip())


class DockerArtifactsStaticTest(unittest.TestCase):
    """Static verification of Dockerfile, .dockerignore, and docker-compose.yml."""

    def setUp(self) -> None:
        self.dockerfile = ROOT_DIR / "Dockerfile"
        self.dockerignore = ROOT_DIR / ".dockerignore"
        self.compose = ROOT_DIR / "docker-compose.yml"

    def test_all_docker_files_exist(self) -> None:
        self.assertTrue(self.dockerfile.is_file())
        self.assertTrue(self.dockerignore.is_file())
        self.assertTrue(self.compose.is_file())

    def test_dockerfile_requirements(self) -> None:
        content = self.dockerfile.read_text(encoding="utf-8")
        self.assertIn("FROM python:3.13-slim", content)
        self.assertNotIn("pip install", content.lower())
        user_matches = re.findall(r"(?m)^\s*USER\s+(\S+)", content)
        self.assertTrue(user_matches, "Dockerfile must declare a non-root USER")
        self.assertNotIn(user_matches[-1].lower(), {"root", "0"})
        self.assertIn("HEALTHCHECK", content)
        self.assertIn("/api/health", content)
        self.assertIn('VOLUME ["/data"]', content)
        self.assertIn("scripts/backup_sqlite.py", content)
        self.assertIn('CMD ["python", "server.py"]', content)

    def test_dockerignore_excludes_sensitive_and_dev_files(self) -> None:
        lines = {
            line.strip()
            for line in self.dockerignore.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }
        required_entries = {".git", "__pycache__", "*.db", "tests/", ".env*"}
        missing = required_entries - lines
        self.assertEqual(missing, set(), f"Missing .dockerignore entries: {sorted(missing)}")

    def test_docker_compose_requirements(self) -> None:
        content = self.compose.read_text(encoding="utf-8")
        self.assertIn("/api/health", content)
        self.assertIn("/data", content)
        self.assertIn("DATA_DIR", content)
        self.assertIn("restart: unless-stopped", content)
        self.assertIsNone(
            re.search(r"(?m)^version\s*:", content),
            "docker-compose.yml must not declare deprecated top-level version:",
        )

    def test_zero_postgresql_references(self) -> None:
        for path in (self.dockerfile, self.dockerignore, self.compose):
            content = path.read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"postgres(?:ql)?", content, flags=re.IGNORECASE),
                f"Forbidden PostgreSQL reference found in {path.name}",
            )


class FirstSetupDbNamingTest(unittest.TestCase):
    """Tests for sanitize_db_filename and first-setup DB renaming/config persistence."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp_dir.name)
        self.db_path = self.data_dir / "inventory.db"
        self.cfg = server.AppConfig(
            db_path=self.db_path,
            public_dir=PUBLIC_DIR,
            allow_db_rename=True,
        )
        server.ensure_initialized(self.cfg)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.tmp_dir.cleanup()

    def test_sanitize_db_filename(self) -> None:
        self.assertEqual(server.sanitize_db_filename("my_collection"), "my_collection.db")
        self.assertEqual(server.sanitize_db_filename("  My-Col_1.DB  "), "My-Col_1.db")

        for blank in (None, "", "   "):
            generated = server.sanitize_db_filename(blank)
            self.assertRegex(generated, r"^inv_[0-9a-f]{8}\.db$")

        for invalid in ("../evil", "a/b", "bad.name", "space name", "a" * 49):
            with self.assertRaises(ValueError) as ctx:
                server.sanitize_db_filename(invalid)
            self.assertEqual(str(ctx.exception), "errors.invalid_db_name")

    def test_setup_local_custom_db_name_renames_and_persists_config(self) -> None:
        status, _, raw = _http_request(
            self.port,
            "POST",
            "/api/auth/setup-local",
            {"db_name": "my_custom_set"},
        )
        self.assertEqual(status, 200, raw.decode("utf-8", errors="replace"))
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload.get("db_filename"), "my_custom_set.db")

        new_db_path = self.data_dir / "my_custom_set.db"
        self.assertFalse(self.db_path.exists())
        self.assertTrue(new_db_path.is_file())

        cfg_path = self.data_dir / ".db_config.json"
        self.assertTrue(cfg_path.is_file())
        cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg_data, {"db_filename": "my_custom_set.db"})

        with mock.patch.dict(os.environ, {"DATA_DIR": str(self.data_dir)}, clear=True):
            self.assertEqual(server.resolve_default_db_path(), new_db_path)

    def test_setup_local_blank_db_name_generates_random_filename(self) -> None:
        status, _, raw = _http_request(
            self.port,
            "POST",
            "/api/auth/setup-local",
            {"db_name": "   "},
        )
        self.assertEqual(status, 200, raw.decode("utf-8", errors="replace"))
        payload = json.loads(raw.decode("utf-8"))
        db_filename = payload.get("db_filename", "")
        self.assertRegex(db_filename, r"^inv_[0-9a-f]{8}\.db$")

        new_db_path = self.data_dir / db_filename
        self.assertFalse(self.db_path.exists())
        self.assertTrue(new_db_path.is_file())

        cfg_path = self.data_dir / ".db_config.json"
        self.assertTrue(cfg_path.is_file())
        self.assertEqual(
            json.loads(cfg_path.read_text(encoding="utf-8")),
            {"db_filename": db_filename},
        )

    def test_setup_local_invalid_db_name_returns_400_without_mutation(self) -> None:
        status, _, raw = _http_request(
            self.port,
            "POST",
            "/api/auth/setup-local",
            {"db_name": "../hack"},
        )
        self.assertEqual(status, 400)
        payload = json.loads(raw.decode("utf-8"))
        self.assertIn("error", payload)

        self.assertTrue(self.db_path.is_file())
        self.assertFalse((self.data_dir / ".db_config.json").exists())
        with db.connection_scope(self.db_path) as conn:
            ctx = db.resolve_request_context(conn)
            self.assertTrue(ctx.needs_setup)
            user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            self.assertEqual(user_count, 0)


if __name__ == "__main__":
    unittest.main()
