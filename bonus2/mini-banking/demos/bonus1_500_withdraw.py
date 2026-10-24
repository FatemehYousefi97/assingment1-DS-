import argparse
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from client.cluster_client import request

def parse_servers():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--servers", nargs="+", required=True,
        help="Server endpoints in HOST:PORT format"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Explicitly authorize 500 real withdrawals"
    )
    args = parser.parse_args()

    if not args.execute:
        print("=== 500 WITHDRAWAL DEMO: DRY RUN ===")
        print("SERVERS:", ", ".join(args.servers))
        print("PLANNED: 500 withdrawals of 1 unit, 3 workers")
        print("NO TRANSACTIONS SENT")
        print("Add --execute to perform real withdrawals.")
        raise SystemExit(0)

    endpoints = []
    for address in args.servers:
        host, sep, port = address.rpartition(":")
        if not sep or not host:
            parser.error(f"Invalid endpoint: {address}")
        try:
            port = int(port)
        except ValueError:
            parser.error(f"Invalid port: {address}")
        if not 1 <= port <= 65535:
            parser.error(f"Port out of range: {address}")
        endpoints.append((host, port))
    return endpoints


SERVERS = parse_servers()

RUN_ID = uuid.uuid4().hex[:8]
TOTAL = 500
WORKERS = 3

def balance():
    result = request(
        SERVERS,
        {"action": "balance", "account": "A1001"},
        timeout=2,
        retries=10,
        delay=0.2,
    )
    if result.get("status") != "success":
        raise RuntimeError(f"Balance check failed: {result}")
    return result["balance"]

def withdraw(i):
    request_id = f"demo-500-{RUN_ID}-{i:03d}"

    try:
        result = request(
            SERVERS,
            {
                "action": "withdraw",
                "account": "A1001",
                "amount": 1,
                "request_id": request_id,
            },
            timeout=2,
            retries=12,
            delay=0.2,
        )
    except Exception as exc:
        result = {
            "status": "error",
            "error": str(exc),
        }

    time.sleep(0.12)
    return request_id, result

print("=== 500 CONCURRENT WITHDRAWALS ===", flush=True)
print(f"Run ID: {RUN_ID}", flush=True)

before = balance()
print(f"INITIAL BALANCE: {before}", flush=True)

success = 0
failed = []

with ThreadPoolExecutor(max_workers=WORKERS) as pool:
    futures = [pool.submit(withdraw, i) for i in range(TOTAL)]

    for completed, future in enumerate(as_completed(futures), 1):
        request_id, result = future.result()

        if result.get("status") == "success":
            success += 1
        else:
            failed.append((request_id, result.get("error")))

        if completed % 25 == 0:
            print(
                f"PROGRESS: {completed}/500 | "
                f"SUCCESS: {success} | "
                f"OTHER: {len(failed)}",
                flush=True,
            )

after = balance()
expected = before - success

print(f"FINAL BALANCE: {after}")
print(f"EXPECTED FROM CONFIRMED SUCCESSES: {expected}")
print(f"SUCCESSFUL REQUESTS: {success}")
print(f"NON-SUCCESS RESPONSES: {len(failed)}")

if failed:
    print("UNRESOLVED/FAILED REQUESTS:")
    for item in failed[:10]:
        print(item)
    print("AUDIT REQUIRED: Check request IDs in database.")
elif after == expected and success == TOTAL:
    print("RESULT: PASS - 500 withdrawals, correct balance")
else:
    print("RESULT: CHECK REQUIRED - Balance mismatch")
