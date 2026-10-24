"""Step 10: run THE SAME TCP bank server with an isolated presentation database.

Server VM: python -m scripts.final_demo_server --reset
Restart:   python -m scripts.final_demo_server --resume

Never points at data/bank.db, and never uses the production log file.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import fcntl
import os
from pathlib import Path
import sqlite3
import sys

from server.database import database_connection, immediate_transaction, initialize_database, utc_timestamp
from server.settings import PROJECT_ROOT, ServerSettings, load_server_settings
from server.tcp_server import serve_forever

DEMO_MARKER = "DEMO_STEP10_PROOF"
DEMO_MARKER_BALANCE = 271828
DEMO_DB_NAME = "presentation_demo_bank.db"
DEMO_LOG_NAME = "presentation_demo.jsonl"


def demo_settings(production: ServerSettings, *, root: Path = PROJECT_ROOT) -> ServerSettings:
    """Create isolated settings; refuse accidental production-path overlap."""
    data_dir = root / "data"
    log_dir = root / "logs"
    # No symlinks to arbitrary database files or folders.
    if data_dir.is_symlink() or log_dir.is_symlink():
        raise ValueError("Demo data/log folders must not be symbolic links")
    demo_db = data_dir / DEMO_DB_NAME
    demo_log = log_dir / DEMO_LOG_NAME
    if demo_db.is_symlink() or demo_log.is_symlink():
        raise ValueError("Demo DB/log path must not be a symbolic link")
    if demo_db.resolve() == production.db_path.resolve() or demo_log.resolve() == production.log_path.resolve():
        raise ValueError("Demo and production data/log paths must be different")
    if production.db_path.name == DEMO_DB_NAME:
        raise ValueError("Configured production database has demo database filename")
    return replace(production, db_path=demo_db, log_path=demo_log)


def reset_demo_bank(settings: ServerSettings) -> None:
    """Only delete known presentation SQLite files, under a held exclusive lock."""
    base = settings.db_path
    if base.name != DEMO_DB_NAME or base.parent.name != 'data':
        raise ValueError("Refusing reset outside known presentation demo database")
    base.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        target = base.with_name(base.name + suffix)
        if target.is_symlink():
            raise ValueError("Refusing to delete a symlink as demo database")
        if target.exists():
            if not target.is_file():
                raise ValueError("Unexpected demo SQLite path type")
            target.unlink()
    initialize_database(settings)
    with database_connection(settings) as conn:
        with immediate_transaction(conn):
            stamp = utc_timestamp()
            conn.execute(
                "INSERT INTO accounts(account_id,balance_units,created_at,updated_at) VALUES (?,?,?,?)",
                (DEMO_MARKER, DEMO_MARKER_BALANCE, stamp, stamp),
            )


def ensure_demo_bank(settings: ServerSettings) -> None:
    """Validate the demo marker and clean SQLite schema before listening."""
    with database_connection(settings) as conn:
        marker = conn.execute(
            "SELECT balance_units FROM accounts WHERE account_id=?", (DEMO_MARKER,),
        ).fetchone()
        if marker is None or marker[0] != DEMO_MARKER_BALANCE:
            raise ValueError("Missing isolated-demo marker; use --reset while server is stopped")


def run_server(mode: str, *, production: ServerSettings | None = None,
               root: Path = PROJECT_ROOT, listen: bool = True) -> ServerSettings:
    prod = production if production is not None else load_server_settings()
    demo = demo_settings(prod, root=root)
    demo.db_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = demo.db_path.with_name(demo.db_path.name + ".lock")
    if lock_path.is_symlink():
        raise ValueError("Demo lock path is symbolic link")
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another demo server holds this database. Stop it before reset/resume") from exc
        if mode == 'reset':
            reset_demo_bank(demo)
        elif mode != 'resume':
            raise ValueError("Explicit --reset or --resume is required")
        ensure_demo_bank(demo)
        if listen:
            print("[STEP 10] ISOLATED presentation server (real bank.db untouched)", flush=True)
            print(f"[STEP 10] Demo DB: data/{DEMO_DB_NAME}; port={demo.port}; max_clients={demo.max_clients}", flush=True)
            serve_forever(demo)
        return demo
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 10 isolated two-VM presentation SERVER")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--reset', action='store_true', help='reset ONLY the dedicated demo bank; use for a fresh video')
    modes.add_argument('--resume', action='store_true', help='open the existing demo bank after server restart')
    args = parser.parse_args()
    try:
        run_server('reset' if args.reset else 'resume')
    except KeyboardInterrupt:
        print("\n[STEP 10] Demo server stopped. Demo SQLite data preserved.")
    except (OSError, sqlite3.DatabaseError, ValueError, RuntimeError) as exc:
        print(f"DEMO SERVER ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
