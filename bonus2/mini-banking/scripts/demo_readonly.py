"""Step 9: safe two-VM demonstration (Ubuntu CLIENT, no money writes).

Can be copied as a single .py file to a machine with Python 3 standard library.
Only sends balance reads and deliberately INVALID requests. No valid deposit or
withdraw is ever constructed here. Step 10 covers isolated money-operation demo.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import socket
import time
from uuid import uuid4


def send(host: str, port: int, data: bytes, timeout: float = 8) -> dict:
    with socket.create_connection((host, port), timeout=timeout) as connection:
        connection.settimeout(timeout)
        connection.sendall(data)
        buffer = bytearray()
        while b"\n" not in buffer:
            piece = connection.recv(4096)
            if not piece:
                raise ConnectionError("Connection closed without JSON-Line response")
            buffer.extend(piece)
            if len(buffer) > 8192:
                raise ValueError("Response exceeds demonstration limit")
        result = json.loads(buffer.split(b"\n", 1)[0].decode("utf-8"))
        if not isinstance(result, dict):
            raise ValueError("Response must be JSON object")
        return result


def request(host: str, port: int, action: str, account: str,
            *, amount: int | None = None) -> dict:
    data = {"request_id": "demo9-" + uuid4().hex, "action": action, "account": account}
    if amount is not None:
        data["amount"] = amount
    # A bounded server may briefly reject admission while a previous worker
    # finishes logging/closing, even if the client pool has fewer workers than
    # MAX_CLIENTS. Retry only SERVER_BUSY, with the SAME request_id. Never
    # disguise other protocol/database failures as a passing demonstration.
    wire = json.dumps(data, separators=(",", ":")).encode() + b"\n"
    for attempt in range(16):
        response = send(host, port, wire)
        if response.get("error", {}).get("code") != "SERVER_BUSY":
            return response
        if attempt < 15:
            time.sleep(min(0.02 * (attempt + 1), 0.15))
    return response


def demo(host: str, port: int, *, parallel: int = 12, workers: int = 4) -> bool:
    initial = {}
    for account in ("A1001", "A1002", "A1003"):
        reply = request(host, port, "balance", account)
        if reply.get("status") != "success" or type(reply.get("balance")) is not int:
            print(f"FAIL [balance {account}]: {reply}")
            return False
        initial[account] = reply["balance"]
        print(f"PASS [balance {account}]: {reply['balance']}")

    for label, payload, code in (
        ("invalid JSON", b"{bad json}\n", "INVALID_JSON"),
        ("invalid amount", b'{"request_id":"demo9-invalid","action":"withdraw","account":"A1003","amount":-1}\n', "INVALID_AMOUNT"),
        ("missing account", b'{"request_id":"demo9-missing","action":"balance","account":"NO_SUCH_ACCOUNT"}\n', "ACCOUNT_NOT_FOUND"),
    ):
        reply = send(host, port, payload)
        if reply.get("status") != "error" or reply.get("error", {}).get("code") != code:
            print(f"FAIL [{label}]: {reply}")
            return False
        print(f"PASS [{label}]: {code}")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        replies = list(executor.map(lambda _: request(host, port, "balance", "A1003"), range(parallel)))
    if not all(r.get("status") == "success" and r.get("balance") == initial["A1003"] for r in replies):
        print("FAIL [concurrent reads]: inconsistent or failed response")
        return False
    print(f"PASS [concurrent reads]: {parallel} requests, {workers} workers")
    final = {account: request(host, port, "balance", account).get("balance") for account in initial}
    if final != initial:
        print("FAIL [balance unchanged]: balances differ before and after")
        return False
    print(f"PASS [unchanged balances]: {final}")
    print("PASS: read-only two-VM demonstration complete; no valid deposit/withdraw sent")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Safe Step 9 TCP demonstration; NO money writes")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--parallel", type=int, default=12)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.parallel <= 100 or not 1 <= args.workers <= 4:
        parser.error("parallel must be 1..100 and workers must be 1..4")
    try:
        return 0 if demo(args.host, args.port, parallel=args.parallel, workers=args.workers) else 1
    except (OSError, ValueError, ConnectionError, json.JSONDecodeError) as exc:
        print(f"FAIL [TCP demo]: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
