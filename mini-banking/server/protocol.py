"""Step 5: validate a single decoded JSON-Line banking request.

The protocol is deliberately independent from sockets, SQLite, and threads.
All currency amounts are *integer units*, consistent with database.balance_units.
No database mutation happens here.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z", re.ASCII)
ACCOUNT_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z", re.ASCII)
ACTIONS = frozenset({"balance", "deposit", "withdraw"})
MAX_AMOUNT_UNITS = 2**63 - 1  # SQLite signed 64-bit INTEGER maximum.


@dataclass(frozen=True, slots=True)
class BankRequest:
    request_id: str
    action: str
    account: str
    amount: int | None = None


class ProtocolError(ValueError):
    """A client-caused protocol problem, not an internal server exception."""

    def __init__(self, code: str, message: str, *, request_id: str | None = None):
        super().__init__(message)
        self.code = code
        self.request_id = request_id


def error_response(code: str, message: str, request_id: str | None = None) -> dict[str, Any]:
    """Stable structured error envelope used for both transport and protocol errors."""
    result: dict[str, Any] = {
        "status": "error",
        "error": {"code": code, "message": message},
    }
    if request_id is not None:
        result["request_id"] = request_id
    return result


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    # Python json.loads accepts non-standard NaN/Infinity unless overridden.
    raise ValueError("non-standard JSON number")


def parse_request(raw: bytes) -> BankRequest:
    """Parse one LF-free bytes payload into an immutable, validated request.

    Framing and MAX_REQUEST_BYTES are enforced separately by client_handler.
    Accepted keys: request_id, action, account, and amount (required only for
    deposit/withdraw). Unknown keys, duplicate keys, booleans and floats where
    an integer amount is needed are rejected.
    """
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ProtocolError("INVALID_ENCODING", "Request must be UTF-8") from exc

    try:
        payload = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ProtocolError("INVALID_JSON", "Request must be a valid JSON object with unique keys") from exc

    if not isinstance(payload, dict):
        raise ProtocolError("INVALID_REQUEST", "Request must be a JSON object")

    request_id = payload.get("request_id")
    if not isinstance(request_id, str) or REQUEST_ID_PATTERN.fullmatch(request_id) is None:
        raise ProtocolError("INVALID_REQUEST_ID", "request_id must be 1-64 ASCII letters, digits, . _ : or -")

    action = payload.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise ProtocolError(
            "INVALID_ACTION", "action must be balance, deposit, or withdraw", request_id=request_id,
        )

    account = payload.get("account")
    if not isinstance(account, str) or ACCOUNT_PATTERN.fullmatch(account) is None:
        raise ProtocolError(
            "INVALID_ACCOUNT", "account must be a nonempty account identifier (max 32 characters)",
            request_id=request_id,
        )

    expected = {"request_id", "action", "account"}
    if action == "balance":
        if set(payload) != expected:
            raise ProtocolError(
                "INVALID_REQUEST", "balance requires exactly request_id, action, account",
                request_id=request_id,
            )
        return BankRequest(request_id=request_id, action=action, account=account)

    expected.add("amount")
    if set(payload) != expected:
        raise ProtocolError(
            "INVALID_REQUEST", "deposit/withdraw require exactly request_id, action, account, amount",
            request_id=request_id,
        )
    amount = payload["amount"]
    if type(amount) is not int or not 1 <= amount <= MAX_AMOUNT_UNITS:
        raise ProtocolError(
            "INVALID_AMOUNT", "amount must be a positive 64-bit integer in units",
            request_id=request_id,
        )
    return BankRequest(request_id=request_id, action=action, account=account, amount=amount)
