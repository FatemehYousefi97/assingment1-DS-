"""Grade-focused, READ-ONLY/error-only TCP probe from separate Ubuntu CLIENT.

Safety: requires the Step-10 marker and A1003=162 BEFORE requesting an
existing recorded overdraft. All successful requests are balance inquiries.
Run only AFTER the normal Step-10 transaction demo and SQLite audit.
Standalone standard-library script copied to the Ubuntu Client home folder.
"""
from __future__ import annotations

import argparse
import json
import socket
import sys


class ProbeError(RuntimeError):
    pass


def exchange(host: str, port: int, wire: bytes) -> dict:
    with socket.create_connection((host, port), timeout=8) as sock:
        sock.settimeout(8)
        sock.sendall(wire)
        result = bytearray()
        while b"\n" not in result:
            part = sock.recv(4096)
            if not part:
                raise ProbeError("Server closed connection without a JSON response")
            result.extend(part)
            if len(result) > 8192:
                raise ProbeError("Response exceeded maximum size")
        parsed = json.loads(result.partition(b"\n")[0].decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ProbeError("Response is not a JSON object")
        return parsed


def wire(request_id: str, action: str, account: str, **extra: object) -> bytes:
    request = {"request_id": request_id, "action": action, "account": account, **extra}
    return json.dumps(request, separators=(",", ":")).encode("utf-8") + b"\n"


def balance(host: str, port: int, account: str) -> int:
    answer = exchange(host, port, wire("grading-balance-" + account, "balance", account))
    if answer.get("status") != "success" or type(answer.get("balance")) is not int:
        raise ProbeError(f"Could not read {account}: {answer}")
    return answer["balance"]


def run(host: str, port: int) -> None:
    # Never run a demo test blindly against the production listener.
    if balance(host, port, "DEMO_STEP10_PROOF") != 271828:
        raise ProbeError("Not a verified isolated DEMO server. STOP.")
    if balance(host, port, "A1003") != 162:
        raise ProbeError("First run option [3] once on a fresh demo, then option [4].")
    print("PASS [SAFETY]: isolated demo confirmed; balance A1003 = 162")

    cases = (
        ("unknown account", wire("grade-unknown", "balance", "Z9999"), "ACCOUNT_NOT_FOUND"),
        # This exact overdraft request was stored during option [3]. Replay it
        # without creating a new ledger entry or changing the balance.
        ("insufficient funds (recorded replay)", wire("step10-overdraft-999", "withdraw", "A1003", amount=999), "INSUFFICIENT_FUNDS"),
        ("negative amount", wire("grade-negative", "deposit", "A1003", amount=-50), "INVALID_AMOUNT"),
        ("zero amount", wire("grade-zero", "deposit", "A1003", amount=0), "INVALID_AMOUNT"),
        ("non-numeric amount", wire("grade-abc", "deposit", "A1003", amount="abc"), "INVALID_AMOUNT"),
        ("unsupported action", wire("grade-unsupported", "transfer", "A1003", amount=1), "INVALID_ACTION"),
        ("missing amount", wire("grade-missing-amount", "withdraw", "A1003"), "INVALID_REQUEST"),
        ("missing account", b'{"request_id":"grade-missing-account","action":"balance"}\n', "INVALID_ACCOUNT"),
        ("malformed JSON", b'{not-valid-json}\n', "INVALID_JSON"),
        ("invalid UTF-8", b'\xff\n', "INVALID_ENCODING"),
    )
    for title, request, expected in cases:
        response = exchange(host, port, request)
        code = response.get("error", {}).get("code")
        if response.get("status") != "error" or code != expected:
            raise ProbeError(f"{title}: expected {expected}; got {response}")
        print(f"PASS [{title}]: {code}")

    if balance(host, port, "A1003") != 162:
        raise ProbeError("Balance changed during read-only/error probe!")
    print("PASS: ALL 6 required error categories + 4 extra cases; server is still online; A1003=162")


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only/error-only 2-VM grading demo")
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    try:
        run(args.host, args.port)
    except (OSError, ValueError, ProbeError, UnicodeError) as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
