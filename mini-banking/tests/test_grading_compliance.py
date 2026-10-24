"""Regression tests for PDF-mandatory video evidence; no production data used."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest

from scripts.final_demo_client import run_presentation
from scripts.final_demo_server import run_server
from scripts.grading_error_client import ProbeError, run as check_six_errors
from scripts.grading_acid_evidence import run as check_acid_evidence
from scripts.grading_log_show import REQUIRED, inspect as inspect_log
from server.database import database_connection, initialize_database
from server.settings import ServerSettings
from server.tcp_server import serve_forever


class GradingComplianceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="grade-assign1-")
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.production = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5,
            db_path=self.root / "data" / "bank.db",
            log_path=self.root / "logs" / "server.jsonl",
            socket_timeout_seconds=2, db_busy_timeout_ms=10000, max_request_bytes=4096,
        )
        initialize_database(self.production)

    def launch(self, settings):
        signal = queue.Queue()
        event = threading.Event()
        errors = []
        def go():
            try:
                serve_forever(settings, stop_event=event, on_listening=signal.put)
            except BaseException as exc:
                errors.append(exc)
                signal.put(None)
        thread = threading.Thread(target=go, name="grading-test-listener")
        thread.start()
        addr = signal.get(timeout=5)
        self.assertIsNotNone(addr, errors)
        def stop():
            event.set()
            thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertFalse(errors, errors)
        self.addCleanup(stop)
        return addr

    def test_grading_errors_full_tcp_evidence_and_actual_jsonl(self):
        settings = run_server("reset", production=self.production, root=self.root, listen=False)
        address = self.launch(settings)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(run_presentation(*address))
        with redirect_stdout(io.StringIO()) as console:
            check_six_errors(*address)
        self.assertIn("ALL 6 required error categories", console.getvalue())
        with database_connection(settings) as conn:
            self.assertEqual(conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1003'").fetchone()[0], 162)
            # Error probe must replay the recorded overdraft; no extra money ledger rows.
            self.assertEqual(conn.execute("SELECT count(*) FROM operations").fetchone()[0], 15)
        with database_connection(self.production) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM operations").fetchone()[0], 0)
        for _ in range(150):
            lines = [json.loads(line) for line in settings.log_path.read_text().splitlines()]
            if any(e.get("event") == "request_finished" and e.get("error_code") == "INVALID_ENCODING" for e in lines):
                break
            time.sleep(.01)
        items = [x for x in lines if x.get("event") == "request_finished"]
        self.assertTrue(items)
        self.assertTrue(all(all(key in x for key in REQUIRED) for x in items))
        successful = [x for x in items if x.get("status") == "success" and x.get("account_id") == "A1003"]
        self.assertTrue(successful)
        self.assertTrue(all(x.get("client_ip") == "127.0.0.1" for x in items))
        invalid = [x for x in items if x.get("error_code") == "INVALID_JSON"]
        self.assertTrue(invalid)
        self.assertIsNone(invalid[-1]["account_id"])
        self.assertIsNone(invalid[-1]["action"])
        unsupported = [x for x in items if x.get("error_code") == "INVALID_ACTION"]
        self.assertTrue(unsupported)
        self.assertEqual(unsupported[-1]["action"], "transfer")
        self.assertEqual(unsupported[-1]["account_id"], "A1003")
        with redirect_stdout(io.StringIO()) as evidence:
            self.assertEqual(inspect_log(settings.log_path), 0)
        self.assertIn("JSONL audit includes", evidence.getvalue())

    def test_error_probe_rejects_production_listener_before_any_money(self):
        addr = self.launch(self.production)
        with self.assertRaises(ProbeError):
            check_six_errors(*addr)
        with database_connection(self.production) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM operations").fetchone()[0], 0)

    def test_error_probe_rejects_demo_before_required_step_3(self):
        demo = run_server("reset", production=self.production, root=self.root, listen=False)
        addr = self.launch(demo)
        with self.assertRaises(ProbeError):
            check_six_errors(*addr)
        with database_connection(demo) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM operations").fetchone()[0], 0)

    def test_isolated_24_parallel_withdrawals_and_halfway_rollback(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(check_acid_evidence())
        self.assertIn("success=8; insufficient_funds=16; final=0; ledger=24", output.getvalue())
        self.assertIn("attempted=1111; raised BEFORE COMMIT; after=1000; ledger_rows=0", output.getvalue())
        with database_connection(self.production) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM operations").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
