"""Safely create/inspect the persistent banking database (substep 2).

From project root:
    python -m scripts.seed_database
    python -m scripts.seed_database --show
"""
from __future__ import annotations

import argparse
import sqlite3

from server.database import (
    DatabaseSetupError,
    database_connection,
    initialize_database,
)
from server.settings import ConfigError, load_server_settings


def print_database_status(settings, *, show: bool) -> None:
    with database_connection(settings) as conn:
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
        sync = conn.execute("PRAGMA synchronous").fetchone()[0]
        busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        schema_version = conn.execute("PRAGMA user_version").fetchone()[0]
        print(f"Database: {settings.db_path}")
        print(f"Schema version: {schema_version}")
        print(f"journal_mode={journal} synchronous={sync} (FULL=2) busy_timeout={busy_timeout}ms")
        print("Table: accounts | Table: operations")
        if show:
            print("Initial/current balances (fictional units):")
            rows = conn.execute(
                "SELECT account_id, balance_units FROM accounts ORDER BY account_id"
            ).fetchall()
            for row in rows:
                print(f"  {row['account_id']}: {row['balance_units']}")
            print(f"Total accounts: {len(rows)}")
            n_operations = conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
            print(f"Stored financial operations: {n_operations}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true", help="only inspect an initialized database")
    args = parser.parse_args()
    try:
        settings = load_server_settings()
        if not args.show:
            outcome = initialize_database(settings)
            if outcome.newly_initialized:
                print(f"[CREATED] Schema v1 + {outcome.accounts_inserted} fictional accounts")
            else:
                print("[PRESERVED] Existing schema and balances (not reseeded)")
        print_database_status(settings, show=True)
    except (ConfigError, DatabaseSetupError, sqlite3.Error, OSError) as exc:
        parser.exit(1, f"DATABASE ERROR: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
