"""Step 8 read-only TCP error handling probe, safe to run on Ubuntu CLIENT.

All cases are balance reads or invalid requests. There are NO deposit/withdraw
operations with positive valid amounts, hence no live bank balance mutation.
"""
from __future__ import annotations

import argparse
import json
import socket


def exchange(host: str, port: int, payload: bytes, *, incomplete: bool = False) -> dict:
    with socket.create_connection((host, port), timeout=8) as connection:
        connection.settimeout(8)
        connection.sendall(payload)
        if incomplete:
            connection.shutdown(socket.SHUT_WR)
        received = bytearray()
        while b"\n" not in received:
            chunk = connection.recv(1024)
            if not chunk:
                raise ConnectionError("Server disconnected before sending one JSON line")
            received.extend(chunk)
            if len(received) > 8192:
                raise ValueError("Response exceeded probe limit")
        return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 8 safe read-only TCP error probe")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    cases = (
        ("valid balance", b'{"request_id":"s8-ok","action":"balance","account":"A1003"}\n', None, False),
        ("invalid JSON", b'{wrong-json}\n', "INVALID_JSON", False),
        ("missing request ID", b'{"action":"balance","account":"A1003"}\n', "INVALID_REQUEST_ID", False),
        ("negative deposit rejected", b'{"request_id":"s8-neg","action":"deposit","account":"A1003","amount":-10}\n', "INVALID_AMOUNT", False),
        ("unsupported action", b'{"request_id":"s8-action","action":"transfer","account":"A1003"}\n', "INVALID_ACTION", False),
        ("unknown account", b'{"request_id":"s8-unknown","action":"balance","account":"UNKNOWN"}\n', "ACCOUNT_NOT_FOUND", False),
        ("incomplete frame", b'{"request_id":"incomplete"}', "INCOMPLETE_REQUEST", True),
        ("oversized request", b'X' * 5000 + b'\n', "REQUEST_TOO_LARGE", False),
        ("invalid UTF-8", b'\xff\n', "INVALID_ENCODING", False),
    )
    passed = 0
    for name, payload, expected_error, incomplete in cases:
        try:
            response = exchange(args.host, args.port, payload, incomplete=incomplete)
        except (OSError, ConnectionError, ValueError, json.JSONDecodeError) as exc:
            print(f"FAIL [{name}]: {type(exc).__name__}: {exc}")
            return 1
        received_error = response.get("error", {}).get("code")
        if expected_error is None:
            ok = (response.get("status") == "success" and
                  response.get("action") == "balance" and
                  isinstance(response.get("balance"), int))
            result = f"balance={response.get('balance')}" if ok else response
        else:
            ok = response.get("status") == "error" and received_error == expected_error
            result = received_error
        print(f"{'PASS' if ok else 'FAIL'} [{name}]: {result}")
        if not ok:
            return 1
        passed += 1
    print(f"PASS: {passed}/{len(cases)} read-only TCP error cases; live bank balances unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
