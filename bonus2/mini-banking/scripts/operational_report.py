"""Step 9 server-side read-only diagnostics; does not open a TCP listener."""
from __future__ import annotations

import os

from server.log_analysis import summarize_logs
from server.settings import load_server_settings
from server.transaction_audit import audit_seeded_bank


def main() -> int:
    try:
        settings = load_server_settings()
        print(f"CONFIG OK: max_clients={settings.max_clients}, port={settings.port}, "
              f"log_max_bytes={settings.log_max_bytes}, log_backups={settings.log_backup_count}")
        if not settings.db_path.is_file():
            raise FileNotFoundError("Bank database missing")
        audit = audit_seeded_bank(settings)
        if not audit.passed:
            print("FAIL [SQLite read-only audit]:", audit.issues)
            return 1
        print(f"PASS [SQLite read-only audit]: successful={audit.successful_operations}, "
              f"rejected={audit.rejected_operations}")
        summary = summarize_logs(settings.log_path)
        print(f"PASS [JSONL + rotation]: {summary.event_count} events, {summary.file_count} files")
        print("Log error codes:", summary.error_codes)
        if os.name == "posix":
            from server.log_analysis import discover_logs
            for path in discover_logs(settings.log_path):
                if path.stat().st_mode & 0o077:
                    print("FAIL [log file permissions]: log readable by group or others")
                    return 1
            print("PASS [log permissions]: no group/other access")
        print("READ-ONLY: no database updates or TCP requests were performed")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"DIAGNOSTIC ERROR: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
