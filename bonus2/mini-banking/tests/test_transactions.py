"""Step 7 deterministic atomicity, consistency, isolation and contention tests.

Every test uses a fresh TemporaryDirectory; the VM's data/bank.db is untouched.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from server.banking_service import process_banking_request
from server.database import database_connection, immediate_transaction, initialize_database
from server.protocol import BankRequest
from server.settings import ServerSettings
from server.transaction_audit import audit_seeded_bank


class AcidTransactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mini-bank-step7-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5,
            db_path=root / "bank.db", log_path=root / "server.jsonl",
            socket_timeout_seconds=3, db_busy_timeout_ms=10000, max_request_bytes=4096,
        )
        initialize_database(self.settings)

    def operate(self, ident, action="balance", account="A1001", amount=None):
        return process_banking_request(BankRequest(ident, action, account, amount), self.settings)

    def count(self):
        with database_connection(self.settings) as conn:
            return conn.execute("SELECT count(*) FROM operations").fetchone()[0]

    def test_empty_seeded_bank_audit(self):
        report = audit_seeded_bank(self.settings)
        self.assertTrue(report.passed, report.issues)
        self.assertEqual(report.expected_balances, {"A1001": 1000, "A1002": 500, "A1003": 0})
        self.assertEqual(report.successful_operations, 0)
        self.assertEqual(report.rejected_operations, 0)

    def test_audit_success_and_failure_ledger(self):
        self.operate("dep", "deposit", amount=70)
        self.operate("wd", "withdraw", amount=20)
        self.operate("bad", "withdraw", amount=2000)
        self.operate("missing", "deposit", "A9999", 5)
        report = audit_seeded_bank(self.settings)
        self.assertTrue(report.passed, report.issues)
        self.assertEqual((report.successful_operations, report.rejected_operations), (2, 2))
        self.assertEqual(report.actual_balances["A1001"], 1050)

    def test_audit_is_read_only(self):
        self.operate("deposit", "deposit", amount=12)
        with database_connection(self.settings) as conn:
            before = [tuple(row) for row in conn.execute("SELECT * FROM operations")]
            old_balance = conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0]
        report = audit_seeded_bank(self.settings)
        with database_connection(self.settings) as conn:
            after = [tuple(row) for row in conn.execute("SELECT * FROM operations")]
            new_balance = conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0]
        self.assertEqual(before, after)
        self.assertEqual(old_balance, new_balance)
        self.assertTrue(report.passed, report.issues)

    def test_audit_detects_direct_account_edit(self):
        self.operate("d", "deposit", amount=10)
        with database_connection(self.settings) as conn:
            conn.execute("UPDATE accounts SET balance_units=12345 WHERE account_id='A1001'")
        report = audit_seeded_bank(self.settings)
        self.assertFalse(report.passed)
        self.assertTrue(any("A1001" in issue for issue in report.issues))

    def test_audit_detects_corrupted_ledger_chain(self):
        self.operate("d", "deposit", amount=30)
        with database_connection(self.settings) as conn:
            conn.execute("UPDATE operations SET balance_before=700 WHERE request_id='d'")
        report = audit_seeded_bank(self.settings)
        self.assertFalse(report.passed)
        self.assertTrue(any("continuity" in issue for issue in report.issues))

    def test_audit_detects_corrupted_arithmetic(self):
        self.operate("d", "deposit", amount=30)
        with database_connection(self.settings) as conn:
            conn.execute("UPDATE operations SET balance_after=1400 WHERE request_id='d'")
        report = audit_seeded_bank(self.settings)
        self.assertFalse(report.passed)
        self.assertTrue(any("arithmetic" in issue for issue in report.issues))

    def test_audit_rejects_extra_unseeded_account(self):
        with database_connection(self.settings) as conn:
            conn.execute("INSERT INTO accounts VALUES ('A9999',0,'time','time')")
        self.assertFalse(audit_seeded_bank(self.settings).passed)

    def test_rollback_undoes_update_and_insert_as_one_unit(self):
        with database_connection(self.settings) as conn:
            with self.assertRaisesRegex(RuntimeError, "injected"):
                with immediate_transaction(conn):
                    conn.execute("UPDATE accounts SET balance_units=1111 WHERE account_id='A1001'")
                    conn.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)", (
                        "interrupted", "A1001", "deposit", 111, "success", 1000, 1111, None, "time"
                    ))
                    raise RuntimeError("injected failure before COMMIT")
        self.assertEqual(self.operate("read")["balance"], 1000)
        self.assertEqual(self.count(), 0)
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_wal_snapshot_reader_sees_committed_state_only(self):
        with database_connection(self.settings) as writer, database_connection(self.settings) as reader:
            writer.execute("BEGIN IMMEDIATE")
            try:
                writer.execute("UPDATE accounts SET balance_units=2000 WHERE account_id='A1001'")
                # A separate reader never observes an uncommitted change.
                self.assertEqual(reader.execute(
                    "SELECT balance_units FROM accounts WHERE account_id='A1001'"
                ).fetchone()[0], 1000)
            finally:
                writer.rollback()
            self.assertEqual(reader.execute(
                "SELECT balance_units FROM accounts WHERE account_id='A1001'"
            ).fetchone()[0], 1000)

    def test_wal_reader_keeps_snapshot_through_writer_commit(self):
        with database_connection(self.settings) as reader, database_connection(self.settings) as writer:
            reader.execute("BEGIN")
            self.assertEqual(reader.execute(
                "SELECT balance_units FROM accounts WHERE account_id='A1001'"
            ).fetchone()[0], 1000)
            # WAL writer can commit while the reader holds an old snapshot.
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE accounts SET balance_units=1200 WHERE account_id='A1001'")
            writer.commit()
            self.assertEqual(reader.execute(
                "SELECT balance_units FROM accounts WHERE account_id='A1001'"
            ).fetchone()[0], 1000)
            reader.commit()
            self.assertEqual(reader.execute(
                "SELECT balance_units FROM accounts WHERE account_id='A1001'"
            ).fetchone()[0], 1200)

    def test_begin_immediate_second_writer_waits_for_commit(self):
        started = threading.Event()
        first_committed = threading.Event()
        results: list[dict] = []
        errors: list[BaseException] = []

        def rival():
            try:
                started.set()
                results.append(self.operate("rival", "deposit", amount=25))
            except BaseException as exc:
                errors.append(exc)
            finally:
                first_committed.set()

        with database_connection(self.settings) as holder:
            holder.execute("BEGIN IMMEDIATE")
            holder.execute("UPDATE accounts SET balance_units=1050 WHERE account_id='A1001'")
            holder.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)", (
                "first", "A1001", "deposit", 50, "success", 1000, 1050, None, "time"
            ))
            thread = threading.Thread(target=rival)
            thread.start()
            self.assertTrue(started.wait(2))
            # Rival cannot finish while first writer holds the SQLite writer lock.
            self.assertFalse(first_committed.wait(0.15))
            holder.commit()
            thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual(results[0]["balance_before"], 1050)
        self.assertEqual(results[0]["balance"], 1075)
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_constraint_prevents_negative_balance_at_sql_layer(self):
        with database_connection(self.settings) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE accounts SET balance_units=-1 WHERE account_id='A1001'")
        self.assertEqual(self.operate("read")["balance"], 1000)

    def test_high_contention_no_lost_updates_and_complete_ledger(self):
        # 120 concurrent requests with 8 worker threads and real SQLite locks.
        def work(number):
            return self.operate(f"add-{number}", "deposit", amount=1)
        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = list(pool.map(work, range(120)))
        self.assertTrue(all(answer["status"] == "success" for answer in answers))
        self.assertEqual(self.operate("read")["balance"], 1120)
        self.assertEqual(self.count(), 120)
        report = audit_seeded_bank(self.settings)
        self.assertTrue(report.passed, report.issues)
        self.assertEqual(report.successful_operations, 120)

    def test_high_contention_withdrawals_are_bounded(self):
        # Each request wants 125, thus exactly 8 may succeed from 1000.
        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = list(pool.map(lambda n: self.operate(f"take-{n}", "withdraw", amount=125), range(24)))
        self.assertEqual(sum(a["status"] == "success" for a in answers), 8)
        self.assertEqual(sum(a.get("error", {}).get("code") == "INSUFFICIENT_FUNDS" for a in answers), 16)
        self.assertEqual(self.operate("read")["balance"], 0)
        self.assertEqual(self.count(), 24)
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_parallel_retry_same_id_updates_once(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = list(pool.map(lambda _: self.operate("one-ID", "deposit", amount=30), range(40)))
        self.assertTrue(all(a["status"] == "success" and a["balance"] == 1030 for a in answers))
        self.assertEqual(sum(a["replayed"] is False for a in answers), 1)
        self.assertEqual(self.count(), 1)
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_busy_database_fails_without_partial_ledger_record(self):
        short = replace(self.settings, db_busy_timeout_ms=60)
        with database_connection(self.settings) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                reply = process_banking_request(BankRequest("busy", "withdraw", "A1001", 1), short)
                self.assertEqual(reply["error"]["code"], "DATABASE_BUSY")
            finally:
                conn.rollback()
        self.assertEqual(self.count(), 0)
        self.assertTrue(audit_seeded_bank(self.settings).passed)


if __name__ == "__main__":
    unittest.main()
