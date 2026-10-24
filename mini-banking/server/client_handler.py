"""Step 8: bounded JSON-Line request handling, safe errors and event logging."""
from __future__ import annotations

import json
import re
import socket
import sqlite3
import time
from typing import Any

from server.protocol import (
    ACCOUNT_PATTERN, REQUEST_ID_PATTERN, ProtocolError, error_response, parse_request,
)
from server.banking_service import process_banking_request
from server.logger_config import log_event
from server.settings import ServerSettings


class RequestReadError(Exception):
    """Expected framing problem for a single request."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def receive_one_line(connection: socket.socket, max_bytes: int) -> bytes:
    """Read one LF-terminated request with a strict total byte budget."""
    buffer = bytearray()
    while True:
        part = connection.recv(min(1024, max_bytes + 2 - len(buffer)))
        if not part:
            raise RequestReadError("INCOMPLETE_REQUEST", "Request must end with a newline")

        first, separator, _rest = part.partition(b"\n")
        if len(buffer) + len(first) > max_bytes:
            raise RequestReadError("REQUEST_TOO_LARGE", "Request exceeds configured byte limit")
        buffer.extend(first)
        if separator:
            return bytes(buffer)


def _send_response(connection: socket.socket, body: dict[str, Any]) -> None:
    wire = (json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")
    connection.sendall(wire)


def send_error_response(connection: socket.socket, code: str, message: str) -> None:
    """Used in the accept loop for SERVER_BUSY and INTERNAL_ERROR."""
    _send_response(connection, error_response(code, message))


_SAFE_ACTION = re.compile(r"[A-Za-z][A-Za-z_-]{0,31}\Z", re.ASCII)


def _metadata_for_rejected_request(raw: bytes) -> tuple[str | None, str | None, str | None]:
    """Extract only validated, non-sensitive identifiers for audit metadata.

    For broken JSON/binary frames nothing can be extracted; those fields
    stay null. No raw request, monetary amount, or unvalidated strings log.
    """
    try:
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (ValueError, UnicodeError, RecursionError):
        return None, None, None
    if not isinstance(payload, dict):
        return None, None, None
    rid = payload.get("request_id")
    action = payload.get("action")
    account = payload.get("account")
    return (
        rid if isinstance(rid, str) and REQUEST_ID_PATTERN.fullmatch(rid) else None,
        action if isinstance(action, str) and _SAFE_ACTION.fullmatch(action) else None,
        account if isinstance(account, str) and ACCOUNT_PATTERN.fullmatch(account) else None,
    )


def _no_duplicate_keys(items: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def handle_client(connection: socket.socket, address: tuple[str, int], settings: ServerSettings) -> None:
    """Handle exactly one request, preserving request_id on server-side errors."""
    started = time.monotonic()
    request_id: str | None = None
    action: str | None = None
    account_id: str | None = None
    bytes_received = 0
    raw: bytes | None = None
    client_ip = address[0]  # Socket peer, not a client-controlled JSON field.

    connection.settimeout(settings.socket_timeout_seconds)
    try:
        raw = receive_one_line(connection, settings.max_request_bytes)
        bytes_received = len(raw)
        request = parse_request(raw)
        request_id, action, account_id = request.request_id, request.action, request.account
        response = process_banking_request(request, settings)
    except socket.timeout:
        response = error_response("REQUEST_TIMEOUT", "Timed out waiting for a full request")
    except RequestReadError as exc:
        response = error_response(exc.code, str(exc))
    except ProtocolError as exc:
        # Parsing may stop before reaching the account/action (invalid amount,
        # missing fields, etc.). Capture safe identifiers from valid JSON.
        meta_id, meta_action, meta_account = _metadata_for_rejected_request(raw or b"")
        request_id = exc.request_id if exc.request_id is not None else meta_id
        action, account_id = meta_action, meta_account
        response = error_response(exc.code, str(exc), request_id=exc.request_id)
    except (ConnectionError, BrokenPipeError, ConnectionResetError) as exc:
        # Once the client has gone, there is no meaningful response channel.
        log_event(settings.log_path, "client_disconnected", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="WARNING", exception_type=type(exc).__name__, client_ip=client_ip)
        return
    except (sqlite3.Error,) as exc:
        # No raw SQLite exception text is ever exposed to the client.
        response = error_response("DATABASE_ERROR", "Database operation failed; retry with same request_id", request_id=request_id)
        log_event(settings.log_path, "database_exception", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="ERROR", request_id=request_id,
                  action=action, account_id=account_id, client_ip=client_ip, error_code="DATABASE_ERROR", exception_type=type(exc).__name__)
    except Exception as exc:
        # A worker exception must not shut down the listener or expose details.
        response = error_response("INTERNAL_ERROR", "Unexpected server error", request_id=request_id)
        log_event(settings.log_path, "handler_exception", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="ERROR", request_id=request_id,
                  action=action, account_id=account_id, client_ip=client_ip, error_code="INTERNAL_ERROR", exception_type=type(exc).__name__)

    delivered = True
    try:
        _send_response(connection, response)
    except OSError as exc:
        delivered = False
        log_event(settings.log_path, "response_send_failed", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="WARNING", request_id=request_id,
                  action=action, account_id=account_id, client_ip=client_ip, exception_type=type(exc).__name__)

    status = response.get("status")
    error_code = response.get("error", {}).get("code") if status == "error" else None
    latency_ms = round((time.monotonic() - started) * 1000, 3)
    log_event(settings.log_path, "request_finished", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="INFO" if status == "success" else "WARNING",
              request_id=request_id, client_ip=client_ip, action=action, account_id=account_id,
              status=status, result=status, error_code=error_code,
              duration_ms=latency_ms, latency_ms=latency_ms,
              bytes_received=bytes_received, delivered=delivered)
