"""Step 5 independent TCP protocol demonstration for the Ubuntu Client VM.

Self-contained: can be copied to ~/protocol_probe.py and executed with python3.
It sends read-only balance and invalid requests: NO account balances are modified.
"""
from __future__ import annotations

import argparse
import json
import socket


CASES: tuple[tuple[str, bytes, str], ...] = (
    ("valid balance", b'{"request_id":"probe-5-bal","action":"balance","account":"A1001"}', "success"),
    ("valid second balance", b'{"request_id":"probe-5-bal2","action":"balance","account":"A1002"}', "success"),
    ("malformed JSON", b'{"request_id":', "INVALID_JSON"),
    ("missing request ID", b'{"action":"balance","account":"A1001"}', "INVALID_REQUEST_ID"),
    ("invalid amount", b'{"request_id":"probe-5-neg","action":"withdraw","account":"A1001","amount":-1}', "INVALID_AMOUNT"),
    ("unsupported action", b'{"request_id":"probe-5-act","action":"transfer","account":"A1001"}', "INVALID_ACTION"),
    ("duplicate JSON key", b'{"request_id":"p1","request_id":"p2","action":"balance","account":"A1001"}', "INVALID_JSON"),
)


def send_one(host: str, port: int, request: bytes) -> dict:
    with socket.create_connection((host, port), timeout=5) as connection:
        connection.settimeout(5)
        connection.sendall(request + b"\n")
        response = bytearray()
        while b"\n" not in response:
            piece = connection.recv(1024)
            if not piece:
                raise ConnectionError("Server closed without a complete response")
            response.extend(piece)
            if len(response) > 8192:
                raise ConnectionError("Response unexpectedly large")
        return json.loads(response.split(b"\n", 1)[0].decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 5 Mini Banking protocol smoke test")
    parser.add_argument("--host", required=True, help="Ubuntu server VM IP")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    try:
        for name, payload, expected in CASES:
            answer = send_one(args.host, args.port, payload)
            actual = answer.get("status") if expected == "success" else answer.get("error", {}).get("code")
            if actual != expected:
                print(f"FAIL [{name}]: expected {expected}, got {answer}")
                return 1
            print(f"PASS [{name}]: {actual}")
    except (OSError, ValueError, ConnectionError) as exc:
        print(f"PROBE FAILED: {type(exc).__name__}: {exc}")
        return 1
    print("PASS: 7/7 protocol cases across the two VMs; no balances changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
