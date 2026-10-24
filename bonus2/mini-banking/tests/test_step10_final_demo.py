"""Step 10 isolated end-to-end tests: no production database touched."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import queue
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

from scripts.final_demo_client import (DemoFailure, MARKER, assert_demo_server,
                                       request, run_presentation, verify_restart)
from scripts.final_demo_report import audit_demo
from scripts.final_demo_server import (DEMO_DB_NAME, DEMO_MARKER_BALANCE,
                                      demo_settings, run_server)
from server.database import database_connection, initialize_database
from server.settings import ServerSettings
from server.tcp_server import serve_forever


class FinalDemoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='final-demo-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.production = ServerSettings(host='127.0.0.1', port=0, max_clients=5,
                                         db_path=self.root / 'data' / 'bank.db',
                                         log_path=self.root / 'logs' / 'server.jsonl',
                                         socket_timeout_seconds=2, db_busy_timeout_ms=10000,
                                         max_request_bytes=4096)
        initialize_database(self.production)
        with database_connection(self.production) as conn:
            conn.execute('UPDATE accounts SET balance_units=30 WHERE account_id=?', ('A1003',))

    def production_balance(self):
        with database_connection(self.production) as conn:
            return conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1003'").fetchone()[0]

    def launch(self, settings):
        ready = queue.Queue()
        stop = threading.Event()
        errors = []
        def go():
            try:
                serve_forever(settings, stop_event=stop, on_listening=ready.put)
            except BaseException as exc:
                errors.append(exc)
                ready.put(('error', 0))
        worker = threading.Thread(target=go)
        worker.start()
        addr = ready.get(timeout=5)
        self.assertEqual(errors, [])
        self.assertTrue(addr[1] > 0)
        self.addCleanup(self.stop_server, stop, worker, errors)
        self.last_server = (stop, worker, errors)
        return addr

    def stop_server(self, stop, worker, errors):
        stop.set()
        worker.join(timeout=6)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])

    def test_demo_settings_never_match_production(self):
        demo = demo_settings(self.production, root=self.root)
        self.assertEqual(demo.db_path.name, DEMO_DB_NAME)
        self.assertNotEqual(demo.db_path, self.production.db_path)
        self.assertNotEqual(demo.log_path, self.production.log_path)
        self.assertEqual(demo.max_clients, 5)

    def test_refuses_production_config_pointing_to_demo_database(self):
        with self.assertRaisesRegex(ValueError, 'different|demo database filename'):
            demo_settings(self.production.__class__(**{**vars(self.production),
                'db_path': self.root / 'data' / DEMO_DB_NAME}), root=self.root)

    def test_initialization_and_reset_leave_real_database_untouched(self):
        demo = run_server('reset', production=self.production, root=self.root, listen=False)
        okay, errors, balances = audit_demo(demo, final=False)
        self.assertTrue(okay, errors)
        self.assertEqual(balances['DEMO_STEP10_PROOF'], DEMO_MARKER_BALANCE)
        self.assertEqual(self.production_balance(), 30)
        with database_connection(demo) as conn:
            conn.execute("UPDATE accounts SET balance_units=42 WHERE account_id='A1003'")
        run_server('reset', production=self.production, root=self.root, listen=False)
        self.assertTrue(audit_demo(demo, final=False)[0])
        self.assertEqual(self.production_balance(), 30)

    def test_resume_requires_existing_demo_database(self):
        with self.assertRaisesRegex(Exception, 'absent|not initialized'):
            run_server('resume', production=self.production, root=self.root, listen=False)
        self.assertEqual(self.production_balance(), 30)

    def test_production_listener_not_allowed_as_presentation_server(self):
        address = self.launch(self.production)
        with self.assertRaises(DemoFailure):
            assert_demo_server(*address)
        with database_connection(self.production) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM operations').fetchone()[0], 0)

    def test_full_network_flow_and_resume_is_idempotent(self):
        demo = run_server('reset', production=self.production, root=self.root, listen=False)
        addr = self.launch(demo)
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(run_presentation(*addr))
        self.assertIn('PASS: full two-VM banking presentation completed', output.getvalue())
        self.assertTrue(audit_demo(demo, final=True)[0], audit_demo(demo, final=True)[1])
        self.assertEqual(self.production_balance(), 30)
        # Stop TCP and reopen the existing SQLite demo under a fresh listener.
        self.stop_server(*self.last_server)
        run_server('resume', production=self.production, root=self.root, listen=False)
        restarted_address = self.launch(demo)
        self.assertTrue(verify_restart(*restarted_address))
        self.assertEqual(self.production_balance(), 30)
        with self.assertRaises(DemoFailure):
            run_presentation(*restarted_address)  # no accidental duplicate video execution

    def test_audit_detects_manual_corruption(self):
        demo = run_server('reset', production=self.production, root=self.root, listen=False)
        with database_connection(demo) as conn:
            conn.execute("UPDATE accounts SET balance_units=42 WHERE account_id='A1003'")
        self.assertFalse(audit_demo(demo, final=False)[0])

    def test_retry_same_id_when_busy(self):
        attempts = [
            {'status': 'error', 'error': {'code': 'SERVER_BUSY'}},
            {'status': 'success', 'request_id': 'demo-check', 'balance': 50},
        ]
        with patch('scripts.final_demo_client.send', side_effect=attempts) as sender, \
             patch('scripts.final_demo_client.time.sleep'):
            response = request('127.0.0.1', 5000, 'demo-check', 'balance', 'A1001')
        self.assertEqual(response['balance'], 50)
        self.assertEqual(len({json.loads(x.args[2])['request_id'] for x in sender.call_args_list}), 1)


if __name__ == '__main__':
    unittest.main()
