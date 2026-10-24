"""Step 10 read-only integrity + ledger audit for isolated presentation DB.

Unlike scripts.acid_probe, this audit knows about the extra demo-only marker.
It does NOT read or change data/bank.db (the ordinary bank).
"""
from __future__ import annotations

import argparse

from scripts.final_demo_client import CONCURRENT_COUNT, EXPECTED_END, EXPECTED_START
from scripts.final_demo_server import DEMO_MARKER, DEMO_MARKER_BALANCE, demo_settings
from server.database import database_connection
from server.settings import ServerSettings, load_server_settings


def audit_demo(settings: ServerSettings, *, final: bool = True) -> tuple[bool, list[str], dict[str, int]]:
    errors: list[str] = []
    with database_connection(settings) as conn:
        conn.execute('BEGIN')
        try:
            integrity = conn.execute('PRAGMA integrity_check').fetchone()[0]
            rows = conn.execute('SELECT account_id,balance_units FROM accounts ORDER BY account_id').fetchall()
            ops = conn.execute('SELECT request_id,account_id,action,amount_units,status, '
                               'balance_before,balance_after,error_code FROM operations ORDER BY rowid').fetchall()
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
    balances = {row['account_id']: row['balance_units'] for row in rows}
    expected = dict(EXPECTED_START)
    expected[DEMO_MARKER] = DEMO_MARKER_BALANCE
    if integrity != 'ok':
        errors.append('PRAGMA integrity_check did not return ok')
    if set(balances) != set(expected):
        errors.append('Unexpected account IDs in demo bank')
    seen = set()
    for op in ops:
        rid = op['request_id']
        if rid in seen:
            errors.append(f'Duplicate transaction record: {rid}')
        seen.add(rid)
        aid = op['account_id']
        if aid not in expected or aid == DEMO_MARKER:
            errors.append(f'Unexpected transaction account: {rid}')
            continue
        if op['status'] == 'error':
            if not (rid == 'step10-overdraft-999' and op['error_code'] == 'INSUFFICIENT_FUNDS'
                    and op['balance_before'] == 150 and op['balance_after'] is None):
                errors.append(f'Unexpected rejected transaction: {rid}')
            continue
        if op['status'] != 'success' or op['error_code'] is not None:
            errors.append(f'Invalid status for {rid}')
            continue
        before = expected[aid]
        if op['balance_before'] != before:
            errors.append(f'Ledger discontinuity: {rid}')
        after = before + op['amount_units'] if op['action'] == 'deposit' else before - op['amount_units']
        if after < 0 or op['balance_after'] != after:
            errors.append(f'Ledger arithmetic error: {rid}')
        expected[aid] = after
    if balances != expected:
        errors.append(f'Account balances mismatch reconstructed ledger: {balances} != {expected}')
    target = dict(EXPECTED_END if final else EXPECTED_START)
    target[DEMO_MARKER] = DEMO_MARKER_BALANCE
    if balances != target:
        errors.append('Balances do not match the intended presentation stage')
    required = {'step10-deposit-200', 'step10-withdraw-50', 'step10-overdraft-999'}
    required |= {f'step10-concurrent-{i:02d}' for i in range(CONCURRENT_COUNT)}
    if seen != (required if final else set()):
        errors.append(f'Transaction IDs differ from expected demo scenario (count={len(seen)})')
    if final and (len(ops) != 15 or sum(x['status'] == 'success' for x in ops) != 14):
        errors.append('Expected 14 successful writes and 1 rejected withdrawal')
    if not final and ops:
        errors.append('Reset demo must have zero ledger records')
    return not errors, errors, balances


def main() -> int:
    parser = argparse.ArgumentParser(description='Read-only audit of the isolated presentation bank')
    parser.add_argument('--initial', action='store_true', help='expect fresh reset before recording')
    args = parser.parse_args()
    try:
        settings = demo_settings(load_server_settings())
        okay, issues, balances = audit_demo(settings, final=not args.initial)
        if not okay:
            print('FAIL [isolated demo audit]: ' + '; '.join(issues))
            return 1
        print('PASS [SQLite + ledger continuity]: demo transaction history verified')
        print(f"PASS [three demo account balances]: { {a: balances[a] for a in EXPECTED_START} }")
        print('PASS [demo proof]: correct isolated presentation DB')
        print('READ-ONLY: production bank.db untouched by this report')
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'FAIL [demo report]: {type(exc).__name__}: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
