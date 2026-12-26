"""Zero-dependency watchdog test runner with idle and total timeouts."""

from __future__ import annotations

import argparse
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_LINE_RE = re.compile(r"\b(test_[A-Za-z0-9_]+)\s*\(")


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate a process and all descendants cleanly on Windows or POSIX."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


def run_with_watchdog(
    cmd: list[str],
    *,
    cwd: Path = ROOT_DIR,
    timeout: float = 180.0,
    idle_timeout: float = 45.0,
    env: dict[str, str] | None = None,
) -> int:
    """Run a command while enforcing both total and per-line idle timeouts."""
    merged_env = os.environ.copy()
    merged_env["PYTHONUNBUFFERED"] = "1"
    if env:
        merged_env.update(env)

    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=merged_env,
    )

    line_queue: queue.Queue[str | None] = queue.Queue()

    def _reader() -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                line_queue.put(line)
        finally:
            line_queue.put(None)

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()

    start = time.monotonic()
    last_output = start
    last_test = ""
    eof = False

    while not eof:
        now = time.monotonic()
        elapsed = now - start
        idle = now - last_output

        if elapsed >= timeout:
            _kill_process_tree(proc)
            hint = f" (last test: {last_test})" if last_test else ""
            print(
                f"\n[WATCHDOG TIMEOUT] Total timeout of {timeout:.0f}s exceeded{hint}. "
                f"Process tree {proc.pid} terminated.",
                file=sys.stderr,
                flush=True,
            )
            return 124

        if idle >= idle_timeout:
            _kill_process_tree(proc)
            hint = f" (last test: {last_test})" if last_test else ""
            print(
                f"\n[WATCHDOG IDLE TIMEOUT] No output for {idle_timeout:.0f}s{hint}. "
                f"Process tree {proc.pid} terminated.",
                file=sys.stderr,
                flush=True,
            )
            return 124

        wait_slice = min(0.25, max(0.05, min(timeout - elapsed, idle_timeout - idle)))
        try:
            item = line_queue.get(timeout=wait_slice)
        except queue.Empty:
            continue

        if item is None:
            eof = True
        else:
            last_output = time.monotonic()
            sys.stdout.write(item)
            sys.stdout.flush()
            match = TEST_LINE_RE.search(item)
            if match:
                last_test = item.strip()

    try:
        return proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        return 124


def run_js_checks(timeout: float = 30.0) -> int:
    """Run node --check on frontend JS modules and node --test on frontend tests."""
    js_files: list[Path] = []
    for name in ("public/i18n.js", "public/sw.js"):
        candidate = ROOT_DIR / name
        if candidate.exists():
            js_files.append(candidate)
    js_dir = ROOT_DIR / "public" / "js"
    if js_dir.exists():
        js_files.extend(sorted(js_dir.rglob("*.js")))

    for path in js_files:
        rc = run_with_watchdog(
            ["node", "--check", str(path)],
            timeout=timeout,
            idle_timeout=timeout,
        )
        if rc != 0:
            return rc
    print(f"node --check OK ({len(js_files)} files)", flush=True)

    return run_with_watchdog(
        ["node", "--test", "tests/test_i18n_frontend.mjs"],
        timeout=timeout,
        idle_timeout=timeout,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Python/JS tests with total and idle watchdog timeouts."
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="Total wall-clock timeout in seconds (default: 180).",
    )
    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=45.0,
        help="Max silence between output lines in seconds (default: 45).",
    )
    parser.add_argument(
        "--js",
        action="store_true",
        help="Run node --check on frontend JS and node --test tests/test_i18n_frontend.mjs.",
    )
    parser.add_argument(
        "--cmd",
        nargs=argparse.REMAINDER,
        help="Run an arbitrary command under the watchdog instead of unittest.",
    )
    parser.add_argument(
        "targets",
        nargs="*",
        help="Optional unittest target(s) (default: discover -s tests -v).",
    )
    args = parser.parse_args(argv)

    if args.cmd:
        return run_with_watchdog(
            args.cmd,
            timeout=args.timeout,
            idle_timeout=args.idle_timeout,
        )

    if args.js:
        js_timeout = min(args.timeout, 30.0) if args.timeout == 180.0 else args.timeout
        return run_js_checks(timeout=js_timeout)

    if args.targets:
        cmd = [sys.executable, "-u", "-m", "unittest", "-v", *args.targets]
    else:
        cmd = [sys.executable, "-u", "-m", "unittest", "discover", "-s", "tests", "-v"]
    return run_with_watchdog(
        cmd,
        timeout=args.timeout,
        idle_timeout=args.idle_timeout,
    )


if __name__ == "__main__":
    raise SystemExit(main())
