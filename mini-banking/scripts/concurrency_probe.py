"""Step 4 remote smoke test: demonstrate concurrent clients and SERVER_BUSY.

Run from the Client VM: python3 concurrency_probe.py --host SERVER_VM_IP
No third-party packages and no banking-data side effects.
"""
from __future__ import annotations

import argparse
import json
import socket
import time


def response_line(sock: socket.socket) -> dict:
    sock.settimeout(8)
    data = bytearray()
    while b"\n" not in data:
        part = sock.recv(1024)
        if not part:
            raise ConnectionError("Connection closed before full JSON response")
        data.extend(part)
        if len(data) > 8192:
            raise ValueError("Unexpectedly large response")
    return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))


def connect(host: str, port: int) -> socket.socket:
    return socket.create_connection((host, port), timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 4 bounded concurrency smoke test")
    parser.add_argument("--host", required=True, help="Server VM IP")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--max-clients", type=int, default=5,
                        help="Must equal MAX_CLIENTS of the running server")
    args = parser.parse_args()
    if not 1 <= args.max_clients <= 100:
        parser.error("--max-clients must be between 1 and 100 for this probe")

    held = []
    try:
        # Each idle connection holds a worker waiting for its JSON newline.
        for i in range(args.max_clients):
            s = connect(args.host, args.port)
            held.append(s)
        # Let the accept loop admit all the held clients before testing capacity.
        time.sleep(0.5)
        with connect(args.host, args.port) as extra:
            busy = response_line(extra)
        print("EXCESS CLIENT:", busy)
        if busy.get("error", {}).get("code") != "SERVER_BUSY":
            print("FAIL: capacity was not enforced (check --max-clients and other connections)")
            return 1

        # Complete held requests and observe successful transport responses.
        for s in held:
            s.sendall(b'{"request_id":"capacity-check","action":"balance","account":"A1001"}\n')
            reply = response_line(s)
            if reply.get("status") != "success" or reply.get("balance") is None:
                print("FAIL: unexpected held-client response", reply)
                return 1
        print(f"PASS: {args.max_clients} active workers; additional client rejected with SERVER_BUSY")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"PROBE FAILED: {type(exc).__name__}: {exc}")
        return 1
    finally:
        for s in held:
            s.close()


if __name__ == "__main__":
    raise SystemExit(main())
