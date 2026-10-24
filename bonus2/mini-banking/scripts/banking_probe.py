"""Standalone Step 6 smoke test on Ubuntu Client (stdlib only).

WARNING: Performs REAL fictional transactions on A1003; a successful run
changes that account's balance by +30 units. Unique request IDs on every run.
"""
from __future__ import annotations

import argparse
import json
import socket
import uuid


def exchange(host: str, port: int, request: dict) -> dict:
    with socket.create_connection((host, port), timeout=5) as connection:
        connection.settimeout(5)
        connection.sendall((json.dumps(request, separators=(",", ":")) + "\n").encode("utf-8"))
        line = bytearray()
        while b"\n" not in line:
            part = connection.recv(1024)
            if not part:
                raise ConnectionError("Server closed before full JSON response")
            line.extend(part)
            if len(line) > 8192:
                raise ValueError("Response too large")
        return json.loads(line.split(b"\n", 1)[0].decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 6 real banking demonstration")
    parser.add_argument("--host", required=True, help="Ubuntu Server VM IP")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    prefix = "s6-" + uuid.uuid4().hex[:12]

    def ask(tag, action="balance", account="A1003", amount=None, request_id=None):
        request = {"request_id": request_id or f"{prefix}-{tag}", "action": action, "account": account}
        if amount is not None:
            request["amount"] = amount
        return exchange(args.host, args.port, request)

    def check(label, answer, *, status=None, balance=None, error=None):
        if status is not None and answer.get("status") != status:
            raise AssertionError(f"{label}: wrong status: {answer}")
        if balance is not None and answer.get("balance") != balance:
            raise AssertionError(f"{label}: wrong balance: {answer}")
        if error is not None and answer.get("error", {}).get("code") != error:
            raise AssertionError(f"{label}: wrong error: {answer}")
        print(f"PASS [{label}]: {answer}")

    try:
        before = ask("before")
        check("initial balance", before, status="success")
        start = before["balance"]
        deposit_id = f"{prefix}-deposit"
        check("deposit +50", ask("deposit", "deposit", amount=50), status="success", balance=start+50)
        repeated = ask("again", "deposit", amount=50, request_id=deposit_id)
        check("same request_id replay", repeated, status="success", balance=start+50)
        if repeated.get("replayed") is not True:
            raise AssertionError("Duplicate deposit was not flagged as replayed")
        check("withdraw -20", ask("withdraw", "withdraw", amount=20), status="success", balance=start+30)
        check("insufficient funds", ask("large", "withdraw", amount=start+31), error="INSUFFICIENT_FUNDS")
        check("unknown account", ask("unknown", account="A9999"), error="ACCOUNT_NOT_FOUND")
        check("negative amount", ask("negative", "deposit", amount=-1), error="INVALID_AMOUNT")
        check("ID conflict", ask("conflict", "withdraw", amount=10, request_id=deposit_id), error="REQUEST_ID_CONFLICT")
        check("final balance", ask("end"), status="success", balance=start+30)
        print(f"PASS: 9/9 real banking cases; A1003 balance changed {start} -> {start+30}")
        return 0
    except (OSError, ValueError, KeyError, ConnectionError, AssertionError) as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
