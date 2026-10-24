"""Step 9: thread-safe, bounded-size JSON Lines audit-event logger.

The SQLite operations table, not this best-effort operational log, is the
financial source of truth. This handler is for ONE server process. A separate
server process must not write to the same log path concurrently.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import threading

_SETUP_LOCK = threading.Lock()
_SAFE_FIELDS = frozenset({
    "request_id", "client_ip", "action", "account_id", "status", "result",
    "error_code", "exception_type", "duration_ms", "latency_ms",
    "bytes_received", "delivered", "max_clients", "port",
})
DEFAULT_MAX_BYTES = 1_048_576  # 1 MiB, rotation occurs on new events
DEFAULT_BACKUP_COUNT = 3


class PrivateRotatingFileHandler(RotatingFileHandler):
    """Ensure initial and *post-rotation* log files are mode 0600 on Unix."""
    def _open(self):
        flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        fd = os.open(self.baseFilename, flags, 0o600)
        try:
            return os.fdopen(fd, "a", encoding=self.encoding or "utf-8")
        except BaseException:
            os.close(fd)
            raise


class JsonLineFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        result = {
            "timestamp": timestamp,
            "level": record.levelname,
            "event": record.event_name,
        }
        result.update({key: value for key, value in record.event_fields.items()
                       if key in _SAFE_FIELDS and value is not None})
        if record.event_name in ("request_finished", "connection_rejected", "worker_start_failed"):
            # The assignment requires all seven fields in *every* request
            # audit row. An unparseable request cannot supply its ID/action/
            # account, so write explicit JSON nulls instead of fabrications.
            for field in ("request_id", "client_ip", "action", "account_id", "result", "latency_ms"):
                result.setdefault(field, None)
        return json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def get_event_logger(log_path: Path, *, max_bytes: int = DEFAULT_MAX_BYTES,
                     backup_count: int = DEFAULT_BACKUP_COUNT) -> logging.Logger:
    """One file-backed logger per path. Settings remain stable for its lifetime."""
    if max_bytes <= 0 or backup_count <= 0:
        raise ValueError("max_bytes and backup_count must both be positive")
    path = Path(log_path).resolve()
    name = "mini_banking." + hashlib.sha256(os.fsencode(path)).hexdigest()
    with _SETUP_LOCK:
        logger = logging.getLogger(name)
        if not logger.handlers:
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = PrivateRotatingFileHandler(
                path, maxBytes=max_bytes, backupCount=backup_count,
                encoding="utf-8", delay=False,
            )
            handler.setFormatter(JsonLineFormatter())
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            logger.propagate = False
        else:
            handler = logger.handlers[0]
            if (isinstance(handler, PrivateRotatingFileHandler) and
                (handler.maxBytes != max_bytes or handler.backupCount != backup_count)):
                raise ValueError("Logger configuration cannot change while the logger is active")
        return logger


def log_event(log_path: Path, event: str, *, level: str = "INFO",
              max_bytes: int = DEFAULT_MAX_BYTES,
              backup_count: int = DEFAULT_BACKUP_COUNT, **fields: object) -> None:
    """Best-effort metadata logging; never convert a successful COMMIT to an error."""
    try:
        logger = get_event_logger(log_path, max_bytes=max_bytes, backup_count=backup_count)
        logger.log(
            logging.WARNING if level == "WARNING" else logging.ERROR if level == "ERROR" else logging.INFO,
            "", extra={"event_name": event, "event_fields": fields},
        )
    except (OSError, RuntimeError, ValueError):
        pass
