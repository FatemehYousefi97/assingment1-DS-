"""SQLite schema/first-boot tests; NO TCP or banking request engine yet."""
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest

from server.database import (
    DatabaseSetupError,
    database_connection,
    connect_database,
    immediate_transaction,
    initialize_database,
)
from server.settings import load_server_settings

ROOT = Path(__file__).resolve().parents[1]


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "data" / "bank.db"
        base = load_server_settings(ROOT / "config" / "server.example.env")
        self.settings = replace(base, db_path=self.path)

    def initialize(self):
        return initialize_database(self.settings)

    def test_connect_refuses_missing_db_without_creating_file(self):
        with self.assertRaises(DatabaseSetupError):
            connect_database(self.settings)
        self.assertFalse(self.path.exists())

    def test_init_creates_file_and_two_tables(self):
        out = self.initialize()
        self.assertTrue(out.newly_initialized)
        self.assertEqual(out.accounts_inserted, 3)
        self.assertTrue(self.path.is_file())
        with database_connection(self.settings) as conn:
            names = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        self.assertIn("accounts", names)
        self.assertIn("operations", names)

    def test_default_balances(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            actual = {r["account_id"]: r["balance_units"]
                      for r in conn.execute("SELECT * FROM accounts")}
        self.assertEqual(actual, {"A1001": 1000, "A1002": 500, "A1003": 0})

    def test_wal_full_and_busy_timeout_per_connection(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 2)
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], self.settings.db_busy_timeout_ms)
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_second_init_preserves_changed_balance(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            with immediate_transaction(conn):
                conn.execute("UPDATE accounts SET balance_units=1725 WHERE account_id='A1001'")
        out = self.initialize()
        self.assertFalse(out.newly_initialized)
        self.assertEqual(out.accounts_inserted, 0)
        with database_connection(self.settings) as conn:
            self.assertEqual(conn.execute(
                "SELECT balance_units FROM accounts WHERE account_id='A1001'"
            ).fetchone()[0], 1725)

    def test_schema_constraints_reject_negative_balance(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE accounts SET balance_units=-1 WHERE account_id='A1001'")
            self.assertEqual(conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0], 1000)

    def test_schema_constraints_reject_fractional_balance(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE accounts SET balance_units=1.5 WHERE account_id='A1001'")

    def test_account_id_is_unique(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO accounts VALUES('A1001', 100, 't', 't')")

    def test_transaction_rollback_after_simulated_failure(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            with self.assertRaisesRegex(RuntimeError, "injected"):
                with immediate_transaction(conn):
                    conn.execute("UPDATE accounts SET balance_units=123 WHERE account_id='A1001'")
                    raise RuntimeError("injected error before COMMIT")
            self.assertEqual(conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0], 1000)

    def test_successful_direct_sql_survives_connection_reopen(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            with immediate_transaction(conn):
                conn.execute("UPDATE accounts SET balance_units=1200 WHERE account_id='A1001'")
        with database_connection(self.settings) as reopened:
            self.assertEqual(reopened.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0], 1200)

    def test_connections_are_independent(self):
        self.initialize()
        a = connect_database(self.settings)
        b = connect_database(self.settings)
        try:
            self.assertIsNot(a, b)
            self.assertEqual(a.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 3)
            self.assertEqual(b.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 3)
        finally:
            a.close()
            b.close()

    def test_operations_requires_unique_request_id(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            params = ("req-test-1", "A1001", "deposit", 10, "success", 1000, 1010, None, "t")
            query = "INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            conn.execute(query, params)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(query, params)

    def test_operations_reject_invalid_amount_or_status(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            query = "INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(query, ("req-1", "A1001", "deposit", 0, "success", 100, 100, None, "t"))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(query, ("req-2", "A1001", "deposit", 10, "unknown", 100, 110, None, "t"))

    def test_failed_operation_can_reference_unknown_account(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            conn.execute("INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("req-3", "Z9999", "withdraw", 20, "error", None, None, "ACCOUNT_NOT_FOUND", "t"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0], 1)

    def test_two_table_changes_rollback_together(self):
        """A controlled fault before COMMIT undoes balance AND operation insert."""
        self.initialize()
        with database_connection(self.settings) as conn:
            with self.assertRaisesRegex(RuntimeError, "before commit"):
                with immediate_transaction(conn):
                    conn.execute("UPDATE accounts SET balance_units=1050 WHERE account_id='A1001'")
                    conn.execute(
                        "INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("req-rollback", "A1001", "deposit", 50, "success", 1000, 1050, None, "t"),
                    )
                    raise RuntimeError("fault injected before commit")
            self.assertEqual(conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0], 1000)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0], 0)

    def test_two_table_committed_changes_survive_reopen(self):
        """Schema can durably store balance+request result in one transaction."""
        self.initialize()
        with database_connection(self.settings) as conn:
            with immediate_transaction(conn):
                conn.execute("UPDATE accounts SET balance_units=1050 WHERE account_id='A1001'")
                conn.execute(
                    "INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("req-commit", "A1001", "deposit", 50, "success", 1000, 1050, None, "t"),
                )
        with database_connection(self.settings) as reopened:
            self.assertEqual(reopened.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0], 1050)
            self.assertEqual(reopened.execute("SELECT COUNT(*) FROM operations WHERE request_id='req-commit'").fetchone()[0], 1)

    def test_incompatible_future_schema_rejected(self):
        self.initialize()
        with database_connection(self.settings) as conn:
            conn.execute("PRAGMA user_version = 99")
        with self.assertRaises(DatabaseSetupError):
            connect_database(self.settings)
        with self.assertRaises(DatabaseSetupError):
            self.initialize()


if __name__ == "__main__":
    unittest.main()
