"""Step 7 crash/restart simulation on a disposable SQLite bank.

We deliberately terminate CHILD Python processes using os._exit, leaving the
parent/test runner and the user's real database untouched. These tests cover
process interruption, not physical power-loss or filesystem hardware failure.
Step 10 will add full VM-runbook and cold-start operational verification.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from server.banking_service import process_banking_request
from server.database import database_connection, initialize_database
from server.protocol import BankRequest
from server.settings import ServerSettings
from server.transaction_audit import audit_seeded_bank


class ProcessRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bank-crash-sandbox-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5,
            db_path=root / "bank.db", log_path=root / "log.jsonl",
            socket_timeout_seconds=2, db_busy_timeout_ms=5000, max_request_bytes=4096,
        )
        initialize_database(self.settings)

    def child(self, code: str, expected_returncode: int):
        result = subprocess.run(
            [sys.executable, "-c", code, str(self.settings.db_path)],
            capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, expected_returncode, result.stderr)

    def balance(self):
        with database_connection(self.settings) as conn:
            amount = conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0]
            count = conn.execute("SELECT count(*) FROM operations").fetchone()[0]
            return amount, count

    def test_abrupt_exit_after_update_before_ledger_insert_rolls_back(self):
        self.child('''
import os, sqlite3, sys
c=sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute("PRAGMA synchronous=FULL")
c.execute("BEGIN IMMEDIATE")
c.execute("UPDATE accounts SET balance_units=1100 WHERE account_id='A1001'")
os._exit(71)
''', 71)
        self.assertEqual(self.balance(), (1000, 0))
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_abrupt_exit_after_both_writes_before_commit_rolls_back(self):
        self.child('''
import os, sqlite3, sys
c=sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute("PRAGMA synchronous=FULL")
c.execute("BEGIN IMMEDIATE")
c.execute("UPDATE accounts SET balance_units=1100 WHERE account_id='A1001'")
c.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)", (
  'crash-before-commit', 'A1001', 'deposit', 100, 'success', 1000, 1100, None, 'time'))
os._exit(72)
''', 72)
        self.assertEqual(self.balance(), (1000, 0))
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_commit_before_response_then_abrupt_exit_is_durable(self):
        # Commit is performed by the production banking service. The child
        # process disappears before it can send a reply to its hypothetical client.
        self.child('''
import os, sys
from pathlib import Path
from server.banking_service import process_banking_request
from server.protocol import BankRequest
from server.settings import ServerSettings
p=Path(sys.argv[1]); root=p.parent
s=ServerSettings('127.0.0.1', 0, 5, p, root/'log', 2, 5000, 4096)
response=process_banking_request(BankRequest('lost-response', 'deposit', 'A1001', 77), s)
assert response['status']=='success'
os._exit(73)
''', 73)
        self.assertEqual(self.balance(), (1077, 1))
        # A retry with the SAME request_id retrieves the durable result.
        answer = process_banking_request(BankRequest('lost-response', 'deposit', 'A1001', 77), self.settings)
        self.assertEqual((answer['balance'], answer['replayed']), (1077, True))
        self.assertEqual(self.balance(), (1077, 1))
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_failed_withdraw_committed_and_replayed_after_restart(self):
        self.child('''
import os, sys
from pathlib import Path
from server.banking_service import process_banking_request
from server.protocol import BankRequest
from server.settings import ServerSettings
p=Path(sys.argv[1]); root=p.parent
s=ServerSettings('127.0.0.1', 0, 5, p, root/'log', 2, 5000, 4096)
response=process_banking_request(BankRequest('failed-once', 'withdraw', 'A1001', 1001), s)
assert response['error']['code']=='INSUFFICIENT_FUNDS'
os._exit(74)
''', 74)
        self.assertEqual(self.balance(), (1000, 1))
        # Fresh startup, different request may modify balance, but the original
        # failed request must never unexpectedly turn into a success.
        process_banking_request(BankRequest('more', 'deposit', 'A1001', 500), self.settings)
        again = process_banking_request(BankRequest('failed-once', 'withdraw', 'A1001', 1001), self.settings)
        self.assertEqual(again['error']['code'], 'INSUFFICIENT_FUNDS')
        self.assertEqual(self.balance(), (1500, 2))
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_wal_recovery_without_checkpoint(self):
        # Keep an older read snapshot while a writer commits, so WAL frames
        # remain useful across a child process restart.
        self.child('''
import os, sqlite3, sys
c=sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute('PRAGMA synchronous=FULL')
c.execute('BEGIN IMMEDIATE')
c.execute("UPDATE accounts SET balance_units=1300 WHERE account_id='A1001'")
c.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)", (
  'wal-survive', 'A1001', 'deposit', 300, 'success', 1000, 1300, None, 'time'))
c.commit()
os._exit(75)
''', 75)
        self.assertEqual(self.balance(), (1300, 1))
        self.assertTrue(audit_seeded_bank(self.settings).passed)


if __name__ == '__main__':
    unittest.main()
