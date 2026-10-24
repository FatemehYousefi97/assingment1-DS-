"""Step 6 read-only TCP smoke test against real SQLite banking server."""
from __future__ import annotations

import argparse
import json
import socket


def main() -> int:
    parser = argparse.ArgumentParser(description="Send one JSON line to the banking TCP server")
    parser.add_argument("--host", default="127.0.0.1", help="server IP; use actual VM IP for final deployment")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    request = {"request_id": "probe-step3-001", "action": "balance", "account": "A1001"}
    payload = (json.dumps(request, separators=(",", ":")) + "\n").encode("utf-8")
    try:
        with socket.create_connection((args.host, args.port), timeout=5) as connection:
            connection.settimeout(5)
            connection.sendall(payload)
            response = bytearray()
            while b"\n" not in response:
                chunk = connection.recv(1024)
                if not chunk:
                    raise ConnectionError("Server closed without a complete response line")
                response.extend(chunk)
                if len(response) > 4096:
                    raise ConnectionError("Response too large for smoke test")
    except (OSError, ConnectionError) as exc:
        print(f"PROBE FAILED: {exc}")
        return 1

    answer = json.loads(response.split(b"\n", 1)[0].decode("utf-8"))
    print("Request sent:", request)
    print("Response:", answer)
    if answer.get("status") == "success" and isinstance(answer.get("balance"), int):
        print("PASS: TCP connection + read-only balance from SQLite")
        return 0
    print("UNEXPECTED RESPONSE: check server version")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
