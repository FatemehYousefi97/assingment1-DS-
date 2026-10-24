"""Step 9: read-only summary of active and rotated JSONL event logs."""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from server.log_analysis import summarize_logs
from server.settings import ConfigError, load_server_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only JSONL operational log report")
    parser.add_argument("--json", action="store_true", help="emit machine-readable counts only")
    args = parser.parse_args()
    try:
        report = summarize_logs(load_server_settings().log_path)
    except (ConfigError, OSError, ValueError) as exc:
        print(f"LOG READ ERROR: {exc}")
        return 1
    if args.json:
        print(json.dumps(asdict(report), ensure_ascii=False, sort_keys=True))
    else:
        print(f"PASS [JSONL parse]: {report.event_count} events in {report.file_count} file(s)")
        print("Event types:", report.event_types)
        print("Error codes:", report.error_codes)
        print("READ-ONLY: no account identifiers, amounts or balances displayed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
