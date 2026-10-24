"""SQLite persistence layer — Phase 2, substeps 2–7.

This module implements database initialization, schema constraints, per-use
connections and a generic BEGIN IMMEDIATE transaction context manager.
Banking processing and idempotency are implemented in substep 6; ACID auditing and crash tests in substep 7.

Run once via: python -m scripts.seed_database
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Iterator

from server.settings import ServerSettings

SCHEMA_VERSION = 1
INITIAL_ACCOUNTS: tuple[tuple[str, int], ...] = (
    ("A1001", 1000),
    ("A1002", 500),
    ("A1003", 0),
)

# Keep DDL as individual statements. sqlite3.executescript() may commit an
# existing transaction before running, which would break atomic bootstrap.
SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS accounts (
        account_id TEXT PRIMARY KEY NOT NULL CHECK(length(account_id) > 0),
        balance_units INTEGER NOT NULL
            CHECK(typeof(balance_units) = 'integer' AND balance_units >= 0),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS operations (
        request_id TEXT PRIMARY KEY NOT NULL CHECK(length(request_id) > 0),
        account_id TEXT NOT NULL CHECK(length(account_id) > 0),
        action TEXT NOT NULL CHECK(action IN ('deposit', 'withdraw')),
        amount_units INTEGER NOT NULL
            CHECK(typeof(amount_units) = 'integer' AND amount_units > 0),
        status TEXT NOT NULL CHECK(status IN ('success', 'error')),
        balance_before INTEGER CHECK(balance_before IS NULL OR
            (typeof(balance_before) = 'integer' AND balance_before >= 0)),
        balance_after INTEGER CHECK(balance_after IS NULL OR
            (typeof(balance_after) = 'integer' AND balance_after >= 0)),
        error_code TEXT,
        created_at TEXT NOT NULL,
        CHECK (
            (status = 'success' AND balance_before IS NOT NULL
                AND balance_after IS NOT NULL AND error_code IS NULL)
            OR
            (status = 'error' AND error_code IS NOT NULL
                AND length(error_code) > 0)
        )
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_operations_account_time "
    "ON operations(account_id, created_at)",
)


class DatabaseSetupError(RuntimeError):
    """Database not initialized, incompatible, or configured incorrectly."""


@dataclass(frozen=True)
class InitializationResult:
    path: Path
    newly_initialized: bool
    accounts_inserted: int


def utc_timestamp() -> str:
    """Machine-readable UTC timestamp; no dependency on local VM timezone."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _open_sqlite(settings: ServerSettings) -> sqlite3.Connection:
    # SQLite timeout is per connection. isolation_level=None disables Python's
    # implicit transactions, so BEGIN IMMEDIATE/COMMIT remain explicit.
    conn = sqlite3.connect(
        settings.db_path,
        timeout=settings.db_busy_timeout_ms / 1000,
        isolation_level=None,
        check_same_thread=True,
    )
    try:
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {settings.db_busy_timeout_ms}")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        return conn
    except BaseException:
        conn.close()
        raise


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Atomic transaction helper used by the banking service."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise


def _schema_exists(conn: sqlite3.Connection) -> bool:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name IN ('accounts', 'operations')"
    ).fetchall()
    return {row["name"] for row in rows} == {"accounts", "operations"}


def initialize_database(settings: ServerSettings) -> InitializationResult:
    """Create schema and first-time fictional accounts as one transaction.

    SQLite PRAGMA user_version marks successful first initialization. Repeated
    calls never reseed or overwrite an existing account balance.
    """
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = _open_sqlite(settings)
    try:
        # WAL is a database-file property, and must be enabled outside an
        # active transaction. Only the bootstrap path changes journal mode.
        mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        if mode.lower() != "wal":
            raise DatabaseSetupError(f"Cannot enable WAL mode (got {mode!r})")

        newly_initialized = False
        inserted = 0
        with immediate_transaction(conn):
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in SCHEMA_STATEMENTS:
                    conn.execute(statement)
                if not _schema_exists(conn):
                    raise DatabaseSetupError("Required banking tables were not created")
                timestamp = utc_timestamp()
                for account_id, amount in INITIAL_ACCOUNTS:
                    cursor = conn.execute(
                        "INSERT INTO accounts(account_id, balance_units, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?) ON CONFLICT(account_id) DO NOTHING",
                        (account_id, amount, timestamp, timestamp),
                    )
                    inserted += cursor.rowcount
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                newly_initialized = True
            elif version != SCHEMA_VERSION:
                raise DatabaseSetupError(
                    f"Unsupported database schema version {version}; expected {SCHEMA_VERSION}"
                )
            if not _schema_exists(conn):
                raise DatabaseSetupError("Database schema is missing required tables")

        return InitializationResult(settings.db_path, newly_initialized, inserted)
    finally:
        conn.close()


def connect_database(settings: ServerSettings) -> sqlite3.Connection:
    """Open a NEW SQLite connection for a worker/use; caller must close it.

    Never share this returned object across threads. All instances connect to
    the same configured database file (shared persistent account state).
    """
    if not settings.db_path.is_file():
        raise DatabaseSetupError(
            "Bank database is absent. Run: python -m scripts.seed_database"
        )
    conn = _open_sqlite(settings)
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if mode.lower() != "wal" or version != SCHEMA_VERSION or not _schema_exists(conn):
            raise DatabaseSetupError(
                "Bank database not initialized or WAL/schema mismatch; "
                "run: python -m scripts.seed_database"
            )
        return conn
    except BaseException:
        conn.close()
        raise


@contextmanager
def database_connection(settings: ServerSettings) -> Iterator[sqlite3.Connection]:
    """Close a worker's connection even when its logic raises an exception."""
    conn = connect_database(settings)
    try:
        yield conn
    finally:
        conn.close()
