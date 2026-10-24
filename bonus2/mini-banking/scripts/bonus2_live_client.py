"""Traffic generator for Bonus2 partition demonstration. Defaults to dry run.

Use deposits of +1 with unique request_ids so observations are deterministic;
responses marked unknown are never counted as committed by this client.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import time
import uuid

from server.cluster import wire_call


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--servers', nargs='+', required=True, help='host:port host:port')
    p.add_argument('--count', type=int, default=60)
    p.add_argument('--workers', type=int, default=3)
    p.add_argument('--interval', type=float, default=.35)
    p.add_argument('--execute', action='store_true', help='send REAL demo deposits')
    args = p.parse_args()
    if not 1 <= args.count <= 300 or not 1 <= args.workers <= 12 or not .05 <= args.interval <= 5:
        p.error('expected 1<=count<=300, 1<=workers<=12, .05<=interval<=5')
    endpoints = []
    for address in args.servers:
        host, port = address.rsplit(':', 1)
        endpoints.append((host, int(port)))
    run_id = uuid.uuid4().hex[:8]
    print('RUN_ID:', run_id, flush=True)
    print('COUNT:', args.count, 'WORKERS:', args.workers, flush=True)
    if not args.execute:
        print('DRY RUN: NO REQUESTS SENT. Pass --execute for +1 demo deposits.', flush=True)
        return
    results = []

    def attempt(index):
        payload = {'request_id': f'b2-{run_id}-{index:04d}', 'action': 'deposit',
                   'account': 'A1001', 'amount': 1}
        # One pass only so rejected requests remain visible during partition.
        # An unknown result must later be checked using the SAME ID.
        errors = []
        for host, port in endpoints:
            try:
                answer = wire_call(host, port, payload, timeout=.7)
            except (OSError, ValueError) as exc:
                errors.append(type(exc).__name__)
                continue
            if answer.get('status') == 'success':
                return index, 'CONFIRMED', answer, payload['request_id']
            errors.append(answer.get('error', {}).get('code', 'ERROR'))
        return index, 'NOT_CONFIRMED', errors, payload['request_id']

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = []
        for index in range(args.count):
            tasks.append(pool.submit(attempt, index))
            time.sleep(args.interval)
        for task in as_completed(tasks):
            index, outcome, result, rid = task.result()
            results.append((index, outcome))
            print(json.dumps({'index': index, 'request_id': rid,
                              'outcome': outcome, 'detail': result}, ensure_ascii=False), flush=True)
    confirmed = sum(o == 'CONFIRMED' for _, o in results)
    print('CONFIRMED:', confirmed, 'NOT_CONFIRMED:', len(results) - confirmed, flush=True)
    print('IMPORTANT: NOT_CONFIRMED is NOT evidence of rollback; inspect ledger before retry.', flush=True)


if __name__ == '__main__':
    main()
