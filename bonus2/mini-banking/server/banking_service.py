"""Steps 6–7: execute balance/deposit/withdraw against the shared SQLite database.

Each worker opens its OWN SQLite connection. All money-changing operations are
serialized by BEGIN IMMEDIATE and record the outcome with their request_id in
exactly the same transaction. No in-memory account state or float arithmetic.

Step 7 adds isolated process-crash, concurrent stress and ACID verification tests.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from server.database import database_connection, immediate_transaction, utc_timestamp
from server.protocol import BankRequest, MAX_AMOUNT_UNITS, error_response
from server.settings import ServerSettings

BUSINESS_ERRORS = {
    "ACCOUNT_NOT_FOUND": "Account does not exist",
    "INSUFFICIENT_FUNDS": "Insufficient funds for withdrawal",
    "BALANCE_OVERFLOW": "Deposit would exceed maximum supported balance",
}


def _success(request: BankRequest, balance: int, *, before: int | None = None, replayed: bool = False) -> dict[str, Any]:
    answer: dict[str, Any] = {
        "status": "success",
        "request_id": request.request_id,
        "action": request.action,
        "account": request.account,
        "balance": balance,
    }
    if request.amount is not None:
        answer["amount"] = request.amount
        answer["balance_before"] = before
        answer["replayed"] = replayed
    return answer


def _record(
    conn: sqlite3.Connection,
    request: BankRequest,
    *,
    status: str,
    before: int | None = None,
    after: int | None = None,
    error_code: str | None = None,
) -> None:
    """Record money outcome in the SAME transaction as account balance update."""
    conn.execute(
        "INSERT INTO operations "
        "(request_id, account_id, action, amount_units, status, balance_before, balance_after, error_code, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (request.request_id, request.account, request.action, request.amount, status,
         before, after, error_code, utc_timestamp()),
    )


def _execute_money(request: BankRequest, settings: ServerSettings) -> dict[str, Any]:
    assert request.amount is not None  # Parser guarantees this for deposit/withdraw.
    with database_connection(settings) as conn:
        with immediate_transaction(conn):
            # Serialize both the lookup and all writes using SQLite's writer lock.
            # A second thread repeating this ID waits, then sees the committed result.
            old = conn.execute(
                "SELECT account_id, action, amount_units, status, balance_before, balance_after, error_code "
                "FROM operations WHERE request_id=?", (request.request_id,),
            ).fetchone()
            if old is not None:
                if (old["account_id"], old["action"], old["amount_units"]) != (
                    request.account, request.action, request.amount
                ):
                    return error_response(
                        "REQUEST_ID_CONFLICT", "request_id was already used for another operation",
                        request_id=request.request_id,
                    )
                if old["status"] == "error":
                    code = old["error_code"]
                    return error_response(code, BUSINESS_ERRORS.get(code, "Previously rejected transaction"),
                                          request_id=request.request_id)
                return _success(request, old["balance_after"],
                                before=old["balance_before"], replayed=True)

            account = conn.execute(
                "SELECT balance_units FROM accounts WHERE account_id=?", (request.account,),
            ).fetchone()
            if account is None:
                code = "ACCOUNT_NOT_FOUND"
                _record(conn, request, status="error", error_code=code)
                return error_response(code, BUSINESS_ERRORS[code], request_id=request.request_id)

            before = account["balance_units"]
            if request.action == "withdraw" and request.amount > before:
                code = "INSUFFICIENT_FUNDS"
                _record(conn, request, status="error", before=before, error_code=code)
                return error_response(code, BUSINESS_ERRORS[code], request_id=request.request_id)

            if request.action == "deposit" and request.amount > MAX_AMOUNT_UNITS - before:
                code = "BALANCE_OVERFLOW"
                _record(conn, request, status="error", before=before, error_code=code)
                return error_response(code, BUSINESS_ERRORS[code], request_id=request.request_id)

            after = before + request.amount if request.action == "deposit" else before - request.amount
            updated = conn.execute(
                "UPDATE accounts SET balance_units=?, updated_at=? WHERE account_id=?",
                (after, utc_timestamp(), request.account),
            )
            if updated.rowcount != 1:
                raise RuntimeError("Account disappeared while holding the SQLite writer lock")
            _record(conn, request, status="success", before=before, after=after)
            return _success(request, after, before=before)


def process_banking_request(request: BankRequest, settings: ServerSettings) -> dict[str, Any]:
    """Run a validated request and return one JSON-serializable response."""
    try:
        if request.action == "balance":
            with database_connection(settings) as conn:
                row = conn.execute(
                    "SELECT balance_units FROM accounts WHERE account_id=?", (request.account,),
                ).fetchone()
                if row is None:
                    return error_response("ACCOUNT_NOT_FOUND", BUSINESS_ERRORS["ACCOUNT_NOT_FOUND"],
                                          request_id=request.request_id)
                return _success(request, row["balance_units"])
        return _execute_money(request, settings)
    except sqlite3.OperationalError as exc:
        # Lock contention is retriable; the client can safely retry using the
        # SAME request_id. No fabricated success response on lock timeout.
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            return error_response("DATABASE_BUSY", "Database is temporarily busy; retry with same request_id",
                                  request_id=request.request_id)
        raise
