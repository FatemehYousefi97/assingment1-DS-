"""Step 10 standalone Ubuntu CLIENT: real deposit, withdraw, retry and concurrency.

This script is safe only against scripts.final_demo_server (requires sentinel).
Copy this single file to Ubuntu Client; Python 3 standard library only.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import socket
import sys
import time

MARKER = 'DEMO_STEP10_PROOF'
MARKER_BALANCE = 271828
EXPECTED_START = {'A1001': 1000, 'A1002': 500, 'A1003': 0}
EXPECTED_END = {'A1001': 1000, 'A1002': 500, 'A1003': 162}
CONCURRENT_COUNT = 12


class DemoFailure(RuntimeError):
    pass


def send(host: str, port: int, message: bytes, *, timeout: float = 8.0) -> dict:
    with socket.create_connection((host, port), timeout=timeout) as connection:
        connection.settimeout(timeout)
        connection.sendall(message)
        buffer = bytearray()
        while b'\n' not in buffer:
            chunk = connection.recv(4096)
            if not chunk:
                raise DemoFailure('Server closed connection before sending JSON-Line')
            buffer.extend(chunk)
            if len(buffer) > 8192:
                raise DemoFailure('Server response is unexpectedly large')
        response = json.loads(buffer.partition(b'\n')[0].decode('utf-8'))
        if not isinstance(response, dict):
            raise DemoFailure('JSON-Line response must be an object')
        return response


def request(host: str, port: int, request_id: str, action: str, account: str,
            amount: int | None = None) -> dict:
    payload = {'request_id': request_id, 'action': action, 'account': account}
    if amount is not None:
        payload['amount'] = amount
    wire = json.dumps(payload, separators=(',', ':')).encode('utf-8') + b'\n'
    response = {}
    for attempt in range(24):
        response = send(host, port, wire)
        code = response.get('error', {}).get('code')
        if code not in ('SERVER_BUSY', 'DATABASE_BUSY'):
            break
        if attempt < 23:
            time.sleep(min(0.025 * (attempt + 1), 0.2))
    # Even rejections must be correlated if admitted beyond the semaphore.
    if response.get('error', {}).get('code') not in ('SERVER_BUSY',) and response.get('request_id') != request_id:
        raise DemoFailure(f'Response request_id mismatch for {request_id}')
    return response


def require(condition: bool, message: str) -> None:
    if not condition:
        raise DemoFailure(message)


def balance(host: str, port: int, account: str, label: str) -> int:
    answer = request(host, port, 'step10-read-' + label, 'balance', account)
    require(answer.get('status') == 'success' and type(answer.get('balance')) is int,
            f'Balance read for {account} failed: {answer}')
    return answer['balance']


def assert_demo_server(host: str, port: int) -> None:
    """Fail CLOSED before any mutation if the remote listener is not demo."""
    proof = balance(host, port, MARKER, 'demo-proof')
    require(proof == MARKER_BALANCE, 'Demo proof mismatch. STOP; do not run against the production bank.')
    print('PASS [demo-only server proof]: isolated presentation database confirmed')


def expected_balances(host: str, port: int, expected: dict[str, int], tag: str) -> None:
    found = {account: balance(host, port, account, tag + '-' + account) for account in expected}
    require(found == expected, f'Unexpected {tag} balances: {found}; expected {expected}')
    print(f'PASS [{tag} balances]: {found}')


def run_presentation(host: str, port: int) -> bool:
    assert_demo_server(host, port)
    expected_balances(host, port, EXPECTED_START, 'initial')

    invalid = send(host, port, b'{invalid json}\n')
    require(invalid.get('error', {}).get('code') == 'INVALID_JSON', f'Invalid JSON: {invalid}')
    print('PASS [invalid JSON]: INVALID_JSON (server remains online)')

    deposited = request(host, port, 'step10-deposit-200', 'deposit', 'A1003', 200)
    require(deposited.get('status') == 'success' and deposited.get('balance') == 200
            and deposited.get('replayed') is False, f'Deposit: {deposited}')
    print('PASS [deposit 200]: A1003 0 -> 200')

    replay = request(host, port, 'step10-deposit-200', 'deposit', 'A1003', 200)
    require(replay.get('status') == 'success' and replay.get('balance') == 200
            and replay.get('replayed') is True, f'Replay: {replay}')
    print('PASS [exact same request_id]: replayed=True, only one deposit')

    conflict = request(host, port, 'step10-deposit-200', 'deposit', 'A1003', 5)
    require(conflict.get('error', {}).get('code') == 'REQUEST_ID_CONFLICT', f'Conflict: {conflict}')
    print('PASS [request_id conflict]: different amount rejected')

    withdrawn = request(host, port, 'step10-withdraw-50', 'withdraw', 'A1003', 50)
    require(withdrawn.get('status') == 'success' and withdrawn.get('balance') == 150,
            f'Withdraw: {withdrawn}')
    print('PASS [withdraw 50]: A1003 200 -> 150')

    rejected = request(host, port, 'step10-overdraft-999', 'withdraw', 'A1003', 999)
    require(rejected.get('error', {}).get('code') == 'INSUFFICIENT_FUNDS', f'Overdraft: {rejected}')
    require(balance(host, port, 'A1003', 'after-overdraft') == 150, 'Overdraft changed balance')
    print('PASS [insufficient funds]: rejected, balance still 150')

    def parallel_deposit(i: int) -> dict:
        return request(host, port, f'step10-concurrent-{i:02d}', 'deposit', 'A1003', 1)

    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(parallel_deposit, range(CONCURRENT_COUNT)))
    require(all(answer.get('status') == 'success' and answer.get('replayed') is False
                for answer in responses), f'Concurrent deposits: {responses}')
    print(f'PASS [concurrent deposits]: {CONCURRENT_COUNT} independent TCP requests, 4 workers')

    expected_balances(host, port, EXPECTED_END, 'final')
    print('PASS: full two-VM banking presentation completed; demo bank only')
    return True


def verify_restart(host: str, port: int) -> bool:
    assert_demo_server(host, port)
    expected_balances(host, port, EXPECTED_END, 'after-restart')
    replay = request(host, port, 'step10-withdraw-50', 'withdraw', 'A1003', 50)
    require(replay.get('status') == 'success' and replay.get('replayed') is True
            and replay.get('balance') == 150, f'Persisted replay failed: {replay}')
    require(balance(host, port, 'A1003', 'post-restart-replay') == 162,
            'Replay after restart changed current balance')
    print('PASS [durability + idempotency]: committed data and request IDs survived restart')
    print('PASS: restart verification completed; persisted replay made no new ledger entry')
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description='Final two-VM demo, isolated server required')
    parser.add_argument('--host', required=True, help='Ubuntu SERVER IP')
    parser.add_argument('--port', type=int, default=5000)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--run-transactions', action='store_true', help='perform the planned DEMO-ONLY money transactions')
    mode.add_argument('--verify-restart', action='store_true', help='verify persisted demo balances and replay')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be 1..65535')
    try:
        return 0 if (run_presentation(args.host, args.port) if args.run_transactions else
                     verify_restart(args.host, args.port)) else 1
    except (OSError, DemoFailure, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        print(f'FAIL [final demo]: {type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
