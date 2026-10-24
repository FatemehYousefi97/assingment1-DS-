import argparse
import json
import socket
import uuid

from server.cluster import wire_call


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    def send(payload):
        return wire_call(args.host, args.port, payload, 3)

    def balance():
        response = send({
            "request_id": uuid.uuid4().hex,
            "action": "balance",
            "account": "A1001",
        })
        assert response["status"] == "success", response
        return response["balance"]

    initial = balance()
    print("=== ERROR HANDLING DEMO ===", flush=True)
    print("INITIAL BALANCE:", initial, flush=True)

    cases = [
        (
            "UNKNOWN ACCOUNT",
            {"action": "deposit", "account": "A9999", "amount": 25},
            "ACCOUNT_NOT_FOUND",
        ),
        (
            "INSUFFICIENT FUNDS",
            {"action": "withdraw", "account": "A1001",
             "amount": 2**63 - 1},
            "INSUFFICIENT_FUNDS",
        ),
        (
            "ZERO AMOUNT",
            {"action": "deposit", "account": "A1001", "amount": 0},
            "INVALID_AMOUNT",
        ),
        (
            "UNSUPPORTED ACTION",
            {"action": "transfer", "account": "A1001", "amount": 25},
            "INVALID_ACTION",
        ),
        (
            "MISSING ACCOUNT",
            {"action": "withdraw", "amount": 10},
            "INVALID_ACCOUNT",
        ),
    ]

    for index, (name, payload, expected) in enumerate(cases, 1):
        payload["request_id"] = "demo-error-" + uuid.uuid4().hex
        response = send(payload)
        actual = response.get("error", {}).get("code")
        passed = response.get("status") == "error" and actual == expected

        print(
            f"[{index}] {name} | "
            f"EXPECTED={expected} | ACTUAL={actual} | "
            f"{'PASS' if passed else 'FAIL'}",
            flush=True,
        )
        assert passed, response

    malformed = (
        b'{"request_id":"malformed",'
        b'"action":withdraw,"account":"A1001","amount":10}\n'
    )

    with socket.create_connection((args.host, args.port), timeout=3) as s:
        s.settimeout(3)
        s.sendall(malformed)
        with s.makefile("rb") as stream:
            raw_response = stream.readline(4096)

    response = json.loads(raw_response.decode())
    actual = response.get("error", {}).get("code")
    passed = response.get("status") == "error" and actual == "INVALID_REQUEST"

    print(
        f"[6] MALFORMED JSON | EXPECTED=INVALID_REQUEST | "
        f"ACTUAL={actual} | {'PASS' if passed else 'FAIL'}",
        flush=True,
    )
    assert passed, response

    final = balance()
    status = send({"kind": "cluster_status"})

    print("INITIAL BALANCE:", initial)
    print("FINAL BALANCE:", final)
    print("SERVER HEALTHY:", status.get("healthy"))

    assert final == initial, "Balance changed during invalid requests"
    assert status.get("healthy") is True, status

    print("RESULT: PASS - ALL 6 ERRORS HANDLED CORRECTLY")


if __name__ == "__main__":
    main()
