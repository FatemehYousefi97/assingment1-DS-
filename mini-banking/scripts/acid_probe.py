"""Step 7 educational ACID proof: safe to run on the Ubuntu SERVER.

First checks the existing demo bank in READ-ONLY mode (no mutations), then
runs isolated concurrent, rollback and crash/restart tests in disposable DBs.
Unlike Step 6 banking_probe.py, this does NOT change the live A1003 balance.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import unittest

from server.settings import ConfigError, load_server_settings
from server.database import DatabaseSetupError
from server.transaction_audit import audit_seeded_bank

CASES = (
    ("Atomic rollback", "tests.test_transactions.AcidTransactionTests.test_rollback_undoes_update_and_insert_as_one_unit"),
    ("Isolation and writer lock", "tests.test_transactions.AcidTransactionTests.test_begin_immediate_second_writer_waits_for_commit"),
    ("Concurrent 120 deposits", "tests.test_transactions.AcidTransactionTests.test_high_contention_no_lost_updates_and_complete_ledger"),
    ("Concurrent 24 withdrawals", "tests.test_transactions.AcidTransactionTests.test_high_contention_withdrawals_are_bounded"),
    ("Idempotent simultaneous retry", "tests.test_transactions.AcidTransactionTests.test_parallel_retry_same_id_updates_once"),
    ("Crash before commit", "tests.test_recovery.ProcessRecoveryTests.test_abrupt_exit_after_both_writes_before_commit_rolls_back"),
    ("Crash after commit and safe replay", "tests.test_recovery.ProcessRecoveryTests.test_commit_before_response_then_abrupt_exit_is_durable"),
    ("TCP parallel transactions", "tests.test_acid_network.TcpAcidTests.test_parallel_tcp_deposits_have_exactly_one_ledger_entry_each"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 7 safe ACID verification")
    parser.add_argument("--skip-live-audit", action="store_true", help="run only isolated tests (no live database read)")
    args = parser.parse_args()

    if not args.skip_live_audit:
        try:
            report = audit_seeded_bank(load_server_settings())
        except Exception as exc:
            # Do not mutate or attempt to repair the database automatically.
            print(f"FAIL [live READ-ONLY audit]: {type(exc).__name__}: {exc}")
            return 1
        if not report.passed:
            print(f"FAIL [live READ-ONLY audit]: {report.issues}")
            return 1
        print(
            "PASS [live READ-ONLY audit]: "
            f"balances={report.actual_balances}, success={report.successful_operations}, "
            f"business_errors={report.rejected_operations}"
        )

    success_count = 0
    for label, name in CASES:
        buffer = io.StringIO()
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        # Silence the TCP server's request-by-request debug prints.
        with redirect_stdout(buffer):
            result = unittest.TextTestRunner(stream=buffer, verbosity=0).run(suite)
        if not result.wasSuccessful():
            print(f"FAIL [{label}]:\n{buffer.getvalue()}")
            return 1
        success_count += 1
        print(f"PASS [{label}]")

    print(f"PASS: {success_count}/{len(CASES)} isolated ACID demonstrations; live bank unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
