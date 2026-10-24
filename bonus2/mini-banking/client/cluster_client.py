"""Retry the SAME logical request_id through both server endpoints."""
from __future__ import annotations
import argparse
import json
import socket
import time
import uuid

from server.cluster import wire_call


def request(endpoints, payload, *, timeout=1.0, retries=12, delay=.35):
    # Stable ID across attempts, including connection loss after durable commit.
    payload = dict(payload)
    payload.setdefault('request_id', uuid.uuid4().hex)
    for attempt in range(retries):
        for host, port in endpoints:
            try:
                result = wire_call(host, port, payload, timeout)
                code = result.get('error', {}).get('code')
                if code in ('NOT_PRIMARY', 'SERVER_UNAVAILABLE', 'SERVER_BUSY', 'DATABASE_BUSY'):
                    continue
                return result
            except (OSError, ConnectionError, ValueError):
                continue
        time.sleep(delay)
    return {'status': 'error', 'request_id': payload['request_id'],
            'error': {'code': 'RETRY_EXHAUSTED', 'message': 'Outcome unknown; retry with same request_id'}}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--servers', nargs='+', required=True, help='host:port host:port')
    p.add_argument('--action', choices=['balance', 'deposit', 'withdraw'], required=True)
    p.add_argument('--account', default='A1001')
    p.add_argument('--amount', type=int)
    p.add_argument('--request-id')
    p.add_argument('--retries', type=int, default=15)
    p.add_argument('--timeout', type=float, default=1.0)
    args = p.parse_args()
    endpoints = []
    for address in args.servers:
        host, port = address.rsplit(':', 1)
        endpoints.append((host, int(port)))
    payload = {'action': args.action, 'account': args.account,
               'request_id': args.request_id or uuid.uuid4().hex}
    if args.action != 'balance': payload['amount'] = args.amount
    print(json.dumps(request(endpoints, payload, retries=args.retries, timeout=args.timeout), indent=2))


if __name__ == '__main__': main()
