"""Mini Banking TCP server entry point (substep 8: defensive errors + JSONL event logs)."""
from __future__ import annotations

import argparse
import sys

from server.settings import ConfigError, load_server_settings
from server.database import DatabaseSetupError, database_connection
import sqlite3
from server.tcp_server import serve_forever


def main() -> int:
    parser = argparse.ArgumentParser(description="Mini Banking Server (Step 9 banking server with error handling + logging)")
    parser.add_argument("--check-config", action="store_true", help="validate config without opening TCP")
    args = parser.parse_args()

    try:
        settings = load_server_settings()
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return 1

    if args.check_config:
        print("SERVER CONFIG OK (no socket opened, no database changed)")
        print(f"listen={settings.host}:{settings.port} max_clients={settings.max_clients}")
        print(f"db={settings.db_path} log={settings.log_path}")
        print(f"timeout={settings.socket_timeout_seconds}s busy={settings.db_busy_timeout_ms}ms max_request={settings.max_request_bytes}bytes")
        print(f"log_rotation={settings.log_max_bytes}bytes backups={settings.log_backup_count}")
        return 0

    try:
        # Fail at startup if the persistent bank database has not been seeded.
        with database_connection(settings):
            pass
    except (DatabaseSetupError, sqlite3.DatabaseError, OSError) as exc:
        print(f"DATABASE ERROR: {exc}", file=sys.stderr)
        return 1

    print("[STEP 9] Banking operations enabled. Press Ctrl+C to stop.", flush=True)
    try:
        serve_forever(settings)
    except KeyboardInterrupt:
        print("\n[STEP 9] Server stopped.", flush=True)
        return 0
    except OSError as exc:
        print(f"SOCKET ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
