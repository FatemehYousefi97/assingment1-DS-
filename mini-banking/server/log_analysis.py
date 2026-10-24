"""Read-only JSONL analysis across the active and rotated server event logs."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path

_FORBIDDEN_FIELDS = {"account", "amount", "balance", "balance_before", "raw_request", "password", "exception_message"}


@dataclass(frozen=True)
class EventSummary:
    file_count: int
    event_count: int
    event_types: dict[str, int]
    error_codes: dict[str, int]


def discover_logs(path: Path) -> list[Path]:
    """Oldest to newest. Include all numeric archives, not unrelated log files."""
    archives = []
    if path.parent.is_dir():
        for candidate in path.parent.glob(path.name + ".*"):
            suffix = candidate.name[len(path.name) + 1:]
            if suffix.isdecimal() and candidate.is_file():
                archives.append((int(suffix), candidate))
    result = [p for _, p in sorted(archives, reverse=True)]
    if path.is_file():
        result.append(path)
    return result


def summarize_logs(path: Path) -> EventSummary:
    files = discover_logs(path)
    if not files:
        raise FileNotFoundError("No server event log files exist")
    events: Counter[str] = Counter()
    errors: Counter[str] = Counter()
    for log_file in files:
        with log_file.open(encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSONL in {log_file.name} line {line_no}") from exc
                if not isinstance(record, dict) or not isinstance(record.get("event"), str) or not isinstance(record.get("timestamp"), str):
                    raise ValueError(f"Invalid event in {log_file.name} line {line_no}")
                if _FORBIDDEN_FIELDS.intersection(record):
                    raise ValueError(f"Sensitive fields found in {log_file.name} line {line_no}")
                events[record["event"]] += 1
                code = record.get("error_code")
                if code is not None:
                    if not isinstance(code, str):
                        raise ValueError(f"Invalid error_code in {log_file.name} line {line_no}")
                    errors[code] += 1
    return EventSummary(len(files), sum(events.values()),
                        dict(sorted(events.items())), dict(sorted(errors.items())))
