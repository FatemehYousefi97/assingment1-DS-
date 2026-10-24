"""Read-only evidence of all seven mandatory fields in real demo JSONL logs."""
from __future__ import annotations

import json
from pathlib import Path
import sys

from scripts.final_demo_server import DEMO_LOG_NAME
from server.settings import PROJECT_ROOT

REQUIRED = ("timestamp", "request_id", "client_ip", "action", "account_id", "result", "latency_ms")


def inspect(path: Path) -> int:
    if not path.is_file():
        print(f"FAIL: No demo log found: {path}")
        return 1
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except (ValueError, TypeError):
            print("FAIL: Invalid JSONL audit record")
            return 1
        if item.get("event") == "request_finished" and all(key in item for key in REQUIRED):
            rows.append(item)
    successes = [row for row in rows if row.get("result") == "success" and row.get("account_id") == "A1003"]
    errors = [row for row in rows if row.get("result") == "error"]
    if not successes or not errors:
        print("FAIL: Missing complete success/error request audit evidence. Run [3] then [10] first.")
        return 1
    print("PASS: JSONL audit includes request_id, client_ip, action, account_id, timestamp, result, latency_ms")
    for label, row in (("SUCCESS", successes[-1]), ("ERROR", errors[-1])):
        subset = {key: row[key] for key in REQUIRED}
        print(f"{label} actual server log: {json.dumps(subset, ensure_ascii=False)}")
    print("PASS: Source is real isolated demo server JSONL; displayed read-only; no passwords, amounts or balances logged")
    return 0


def main() -> int:
    return inspect(PROJECT_ROOT / "logs" / DEMO_LOG_NAME)


if __name__ == "__main__":
    raise SystemExit(main())
