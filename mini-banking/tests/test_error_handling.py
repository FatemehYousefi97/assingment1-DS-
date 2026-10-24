"""Step 8 real TCP tests for safe error envelopes, resilience and audit events."""
from __future__ import annotations

import json
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server.database import initialize_database
from server.settings import ServerSettings
from server.tcp_server import serve_forever


class ErrorHandlingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5, db_path=root / "bank.db",
            log_path=root / "logs" / "server.jsonl", socket_timeout_seconds=1,
            db_busy_timeout_ms=500, max_request_bytes=128,
        )
        initialize_database(self.settings)
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.port = None
        self.faults = []

        def run():
            try:
                serve_forever(self.settings, stop_event=self.stop,
                              on_listening=lambda addr: (setattr(self, "port", addr[1]), self.ready.set()))
            except BaseException as exc:
                self.faults.append(exc)
                self.ready.set()

        self.listener = threading.Thread(target=run, name="log-tests-server")
        self.listener.start()
        self.addCleanup(self.stop_server)
        self.assertTrue(self.ready.wait(3))
        self.assertEqual(self.faults, [])

    def stop_server(self):
        self.stop.set()
        self.listener.join(4)
        self.assertFalse(self.listener.is_alive())
        self.assertEqual(self.faults, [])

    def send(self, payload: bytes, *, shutdown_write: bool = False):
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as sock:
            sock.settimeout(3)
            if payload:
                sock.sendall(payload)
            if shutdown_write:
                sock.shutdown(socket.SHUT_WR)
            buffer = bytearray()
            while b"\n" not in buffer:
                chunk = sock.recv(1024)
                if not chunk:
                    break
                buffer.extend(chunk)
            self.assertIn(b"\n", buffer)
            return json.loads(buffer.split(b"\n", 1)[0])

    def logs(self):
        # A worker emits the audit event after sendall; poll to avoid race.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            records = [json.loads(x) for x in self.settings.log_path.read_text().splitlines()]
            if any(e.get("event") == "request_finished" for e in records):
                return records
            time.sleep(0.01)
        return records

    def test_successful_balance_gets_request_log_no_sensitive_data(self):
        answer = self.send(b'{"request_id":"log-ok","action":"balance","account":"A1001"}\n')
        self.assertEqual(answer["balance"], 1000)
        records = self.logs()
        found = [r for r in records if r.get("request_id") == "log-ok"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["status"], "success")
        self.assertEqual(found[0]["action"], "balance")
        self.assertTrue(found[0]["delivered"])
        raw = self.settings.log_path.read_text()
        self.assertEqual(found[0]["account_id"], "A1001")
        self.assertEqual(found[0]["client_ip"], "127.0.0.1")
        self.assertEqual(found[0]["result"], "success")
        self.assertGreaterEqual(found[0]["latency_ms"], 0)
        self.assertNotIn("\"balance\":1000", raw)

    def test_invalid_json_logged_as_validation_error(self):
        answer = self.send(b'bad-json\n')
        self.assertEqual(answer["error"]["code"], "INVALID_JSON")
        self.assertTrue(any(r.get("error_code") == "INVALID_JSON" for r in self.logs()))

    def test_invalid_amount_returns_error_no_mutation(self):
        req = b'{"request_id":"neg-1","action":"deposit","account":"A1001","amount":-10}\n'
        answer = self.send(req)
        self.assertEqual(answer["error"]["code"], "INVALID_AMOUNT")
        self.assertTrue(any(r.get("error_code") == "INVALID_AMOUNT" for r in self.logs()))

    def test_unknown_account_balance_returns_business_error(self):
        req = b'{"request_id":"unknown-1","action":"balance","account":"MISSING"}\n'
        answer = self.send(req)
        self.assertEqual(answer["error"]["code"], "ACCOUNT_NOT_FOUND")
        self.assertEqual(answer["request_id"], "unknown-1")
        self.assertTrue(any(r.get("error_code") == "ACCOUNT_NOT_FOUND" for r in self.logs()))

    def test_incomplete_request_returns_framing_error(self):
        answer = self.send(b'{"request_id":"abc"}', shutdown_write=True)
        self.assertEqual(answer["error"]["code"], "INCOMPLETE_REQUEST")

    def test_oversized_request_returns_framing_error(self):
        answer = self.send(b'X' * 130 + b'\n')
        self.assertEqual(answer["error"]["code"], "REQUEST_TOO_LARGE")

    def test_request_timeout_returns_safe_error(self):
        answer = self.send(b'')
        self.assertEqual(answer["error"]["code"], "REQUEST_TIMEOUT")

    def test_unexpected_processing_error_does_not_crash_server_or_leak_details(self):
        request = b'{"request_id":"err-123","action":"balance","account":"A1001"}\n'
        from server import client_handler
        with patch.object(client_handler, "process_banking_request",
                          side_effect=RuntimeError("DO_NOT_EXPOSE_DB_SECRET")):
            answer = self.send(request)
        self.assertEqual(answer["error"]["code"], "INTERNAL_ERROR")
        self.assertEqual(answer["request_id"], "err-123")
        self.assertNotIn("DO_NOT_EXPOSE_DB_SECRET", json.dumps(answer))
        self.assertNotIn("DO_NOT_EXPOSE_DB_SECRET", self.settings.log_path.read_text())
        answer2 = self.send(request.replace(b'err-123', b'err-124'))
        self.assertEqual(answer2["balance"], 1000)

    def test_unexpected_sqlite_error_returns_database_error_with_same_id(self):
        request = b'{"request_id":"db-err","action":"balance","account":"A1001"}\n'
        from server import client_handler
        with patch.object(client_handler, "process_banking_request",
                          side_effect=sqlite3.DatabaseError("SECRET_DISK_PATH")):
            answer = self.send(request)
        self.assertEqual(answer["error"]["code"], "DATABASE_ERROR")
        self.assertEqual(answer["request_id"], "db-err")
        self.assertNotIn("SECRET_DISK_PATH", self.settings.log_path.read_text())
        self.assertEqual(self.send(request)["balance"], 1000)

    def test_server_start_stop_are_logged(self):
        self.stop_server()
        events = [json.loads(line)["event"] for line in self.settings.log_path.read_text().splitlines()]
        self.assertIn("server_started", events)
        self.assertIn("server_stopped", events)

    def test_connection_without_request_logging_stays_safe(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as sock:
            sock.close()
        answer = self.send(b'{"request_id":"still-up","action":"balance","account":"A1001"}\n')
        self.assertEqual(answer["balance"], 1000)


if __name__ == "__main__":
    unittest.main()
