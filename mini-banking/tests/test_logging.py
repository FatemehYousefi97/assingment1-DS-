"""Step 8 structured logging is concurrent, parseable, and privacy-minimized."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import unittest

from server.logger_config import get_event_logger, log_event


class EventLoggingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "logs" / "events.jsonl"

    def records(self):
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]

    def test_creates_parent_and_valid_json_lines(self):
        get_event_logger(self.path)
        log_event(self.path, "server_started", port=5000, max_clients=5)
        item, = self.records()
        self.assertEqual(item["level"], "INFO")
        self.assertEqual(item["event"], "server_started")
        self.assertEqual(item["port"], 5000)
        self.assertTrue(item["timestamp"].endswith("Z"))
        self.assertNotIn("\n", self.path.read_text().splitlines()[0])

    def test_many_threads_produce_parseable_and_complete_records(self):
        def writer(n):
            log_event(self.path, "request_finished", request_id=f"r-{n}", status="success", duration_ms=1.2)
        with ThreadPoolExecutor(max_workers=15) as executor:
            list(executor.map(writer, range(300)))
        events = self.records()
        self.assertEqual(len(events), 300)
        self.assertEqual({event["request_id"] for event in events}, {f"r-{n}" for n in range(300)})

    def test_logger_setup_is_idempotent_not_duplicate_entries(self):
        self.assertIs(get_event_logger(self.path), get_event_logger(self.path))
        log_event(self.path, "server_started")
        self.assertEqual(len(self.records()), 1)

    def test_does_not_emit_unknown_fields_or_raw_bank_data(self):
        log_event(self.path, "request_finished", request_id="r-test", status="success",
                  account="PRIVATE_ACCOUNT", amount=87512, balance=99000,
                  raw_request="CONFIDENTIAL", password="TOP_SECRET")
        data = self.path.read_text()
        for secret in ("PRIVATE_ACCOUNT", "87512", "99000", "CONFIDENTIAL", "TOP_SECRET"):
            self.assertNotIn(secret, data)
        self.assertEqual(self.records()[0]["request_id"], "r-test")
        self.assertIn("account_id", self.records()[0])
        self.assertIsNone(self.records()[0]["account_id"])
        self.assertIn("client_ip", self.records()[0])

    def test_explicit_required_metadata_survives_formatter(self):
        log_event(self.path, "request_finished", request_id="rid-2", client_ip="192.168.50.12",
                  action="withdraw", account_id="A1003", status="error", result="error",
                  latency_ms=3.4, duration_ms=3.4, error_code="INSUFFICIENT_FUNDS")
        entry, = self.records()
        self.assertEqual(entry["client_ip"], "192.168.50.12")
        self.assertEqual(entry["account_id"], "A1003")
        self.assertEqual(entry["result"], "error")
        self.assertEqual(entry["latency_ms"], 3.4)

    def test_error_level_does_not_leak_exception_message(self):
        log_event(self.path, "handler_exception", level="ERROR", exception_type="RuntimeError",
                  error_code="INTERNAL_ERROR", exception_message="SUPER_SECRET_INTERNAL_PATH")
        item, = self.records()
        self.assertEqual(item["level"], "ERROR")
        self.assertEqual(item["exception_type"], "RuntimeError")
        self.assertNotIn("SUPER_SECRET_INTERNAL_PATH", self.path.read_text())

    @unittest.skipUnless(os.name == "posix", "UNIX permission bits only")
    def test_initial_log_file_permissions_restrict_other_users(self):
        get_event_logger(self.path)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_unusable_log_parent_raises_on_startup(self):
        bad_parent = Path(self.temp.name) / "regular_file"
        bad_parent.write_text("not a directory")
        with self.assertRaises(OSError):
            get_event_logger(bad_parent / "log.jsonl")


if __name__ == "__main__":
    unittest.main()
