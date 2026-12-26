#!/usr/bin/env python3
"""Zero-dependency CLI for WAL-safe SQLite backups and restores."""

from __future__ import annotations

import argparse
import datetime
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import server  # noqa: E402


def _make_backup_path(target_dir: Path) -> Path:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    candidate = target_dir / f"backup-{stamp}.db"
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        candidate = target_dir / f"backup-{stamp}-{idx}.db"
        if not candidate.exists():
            return candidate
        idx += 1


def _write_bytes_atomic(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".inventory-backup-", suffix=".tmp", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _rotate_backups(target_dir: Path, keep: int) -> list[Path]:
    files = [p for p in target_dir.glob("backup-*.db") if p.is_file()]
    files.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    removed: list[Path] = []
    for old_path in files[keep:]:
        old_path.unlink(missing_ok=True)
        removed.append(old_path)
    return removed


def _cmd_backup(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"Error: database file not found: {db_path}", file=sys.stderr)
        return 1

    if args.keep is not None:
        if args.keep < 1:
            print("Error: --keep must be at least 1", file=sys.stderr)
            return 2
        if args.dir is None:
            print("Error: --keep can only be used with --dir", file=sys.stderr)
            return 2

    if args.output is not None:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rotate_dir: Path | None = None
    else:
        rotate_dir = Path(args.dir)
        rotate_dir.mkdir(parents=True, exist_ok=True)
        out_path = _make_backup_path(rotate_dir)

    try:
        with db.connection_scope(db_path) as conn:
            raw_bytes = db.create_sqlite_backup_bytes(conn)
        _write_bytes_atomic(out_path, raw_bytes)
        if rotate_dir is not None and args.keep is not None:
            _rotate_backups(rotate_dir, args.keep)
    except (TimeoutError, sqlite3.Error, OSError) as exc:
        print(f"Error: backup failed: {exc}", file=sys.stderr)
        return 1

    print(out_path)
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    if not args.yes:
        print(
            "Error: restore is destructive; pass --yes to confirm non-interactive restore.",
            file=sys.stderr,
        )
        return 2

    backup_path = Path(args.file)
    if not backup_path.is_file():
        print(f"Error: backup file not found: {backup_path}", file=sys.stderr)
        return 1

    db_path = Path(args.db)
    try:
        raw_bytes = backup_path.read_bytes()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with db.connection_scope(db_path) as conn:
            db.restore_sqlite_backup_bytes(conn, raw_bytes)
    except (ValueError, TimeoutError, sqlite3.Error, OSError) as exc:
        print(f"Error: restore failed: {exc}", file=sys.stderr)
        return 1

    print(f"Restored {backup_path} -> {db_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    default_db = server.resolve_default_db_path()
    parser = argparse.ArgumentParser(
        description="WAL-safe SQLite backup and restore tool."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup_parser = subparsers.add_parser("backup", help="Create a consistent SQLite backup.")
    backup_parser.add_argument(
        "--db",
        type=Path,
        default=default_db,
        help=f"Source SQLite database path (default: {default_db})",
    )
    target_group = backup_parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument(
        "--output",
        type=Path,
        help="Explicit destination backup file path.",
    )
    target_group.add_argument(
        "--dir",
        type=Path,
        help="Directory to write auto-named backup-YYYYMMDD-HHMMSS.db files.",
    )
    backup_parser.add_argument(
        "--keep",
        type=int,
        default=None,
        help="Keep only the newest N backup-*.db files when using --dir.",
    )
    backup_parser.set_defaults(func=_cmd_backup)

    restore_parser = subparsers.add_parser(
        "restore", help="Validate and restore a SQLite backup file."
    )
    restore_parser.add_argument("file", type=Path, help="Backup file path to restore.")
    restore_parser.add_argument(
        "--db",
        type=Path,
        default=default_db,
        help=f"Target SQLite database path (default: {default_db})",
    )
    restore_parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm overwriting the target database non-interactively.",
    )
    restore_parser.set_defaults(func=_cmd_restore)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
