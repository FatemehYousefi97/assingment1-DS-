"""Check STEP 1 readiness. Run: python -m scripts.check_environment"""
from __future__ import annotations

import importlib
import json
from pathlib import Path
import sqlite3
import sys

# Also support `python scripts/check_environment.py` from the project root.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.settings import ConfigError, load_server_settings, load_client_settings

MIN_PYTHON = (3, 11)
MODULES = ("socket", "threading", "sqlite3", "json", "logging", "uuid", "unittest")
DIRS = ("server", "client", "config", "scripts", "tests", "data", "logs", "report", "docs")
FILES = (
    "server/main.py", "server/settings.py", "server/tcp_server.py",
    "server/client_handler.py", "server/protocol.py", "server/banking_service.py",
    "server/database.py", "server/logger_config.py", "client/client.py",
    "config/server.example.env", "config/client.example.env",
    "config/server.env", "config/client.env", "requirements.txt", "tests/test_environment.py",
)


def run_checks() -> bool:
    passed = True

    def check(description: str, condition: bool) -> None:
        nonlocal passed
        print(f"[{'PASS' if condition else 'FAIL'}] {description}")
        passed = passed and condition

    print(f"Python version: {sys.version.split()[0]}")
    print(f"SQLite version: {sqlite3.sqlite_version}")
    print(f"Project root:   {ROOT}")
    check("Python >= 3.11", sys.version_info >= MIN_PYTHON)

    for name in MODULES:
        try:
            importlib.import_module(name)
        except ImportError:
            check(f"standard library: {name}", False)
        else:
            check(f"standard library: {name}", True)

    for name in DIRS:
        check(f"directory: {name}", (ROOT / name).is_dir())
    for name in FILES:
        check(f"file: {name}", (ROOT / name).is_file())

    try:
        with sqlite3.connect(":memory:") as connection:
            result = connection.execute("SELECT 1").fetchone()
        check("SQLite memory-only test", result == (1,))
    except sqlite3.Error:
        check("SQLite memory-only test", False)

    for side, loader in (("server", load_server_settings), ("client", load_client_settings)):
        try:
            config = loader()
            check(f"{side} configuration valid", True)
            if side == "server":
                print(f"  Host: {config.host} / Port: {config.port} / Max clients: {config.max_clients}")
            else:
                print(f"  Target: {config.server_ip}:{config.server_port}")
        except (ConfigError, OSError) as exc:
            check(f"{side} configuration valid ({exc})", False)

    print("READY: Step 1 completed." if passed else "NOT READY: Fix the FAIL items above.")
    return passed


if __name__ == "__main__":
    raise SystemExit(0 if run_checks() else 1)
