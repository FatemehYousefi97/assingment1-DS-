"""Step 9: bounded retention, read-only analysis, safe client demonstration."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

from scripts.demo_readonly import demo, main as demo_main, request
from scripts.operational_report import main as operational_main
from server.database import initialize_database, database_connection
from server.log_analysis import discover_logs, summarize_logs
from server.logger_config import get_event_logger, log_event
from server.settings import ConfigError, ServerSettings, load_server_settings
from server.tcp_server import serve_forever


class RotatingLoggingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "logs" / "server.jsonl"

    def emit_many(self, count=100):
        get_event_logger(self.path, max_bytes=400, backup_count=2)
        for n in range(count):
            log_event(self.path, "request_finished", max_bytes=400, backup_count=2,
                      request_id=f"s9-{n}", action="balance", status="success")

    def test_rotates_and_limits_archives(self):
        self.emit_many()
        files = discover_logs(self.path)
        self.assertEqual(len(files), 3)
        self.assertEqual([f.name for f in files], ["server.jsonl.2", "server.jsonl.1", "server.jsonl"])
        self.assertTrue(all(f.stat().st_size <= 400 for f in files))
        events = [json.loads(line) for file in files for line in file.read_text().splitlines()]
        self.assertTrue(all(event["event"] == "request_finished" for event in events))
        self.assertEqual(events[-1]["request_id"], "s9-99")
        self.assertLess(len(events), 100)  # count-bound retention, not permanent archive

    @unittest.skipUnless(os.name == "posix", "permissions are Unix-specific")
    def test_post_rotation_files_are_private(self):
        self.emit_many()
        self.assertTrue(all(f.stat().st_mode & 0o777 == 0o600 for f in discover_logs(self.path)))

    def test_rotation_maintains_whitelist(self):
        get_event_logger(self.path, max_bytes=400, backup_count=2)
        for n in range(20):
            log_event(self.path, "request_finished", max_bytes=400, backup_count=2,
                      account="SECRET_ACCOUNT", amount=888888, balance=999999, request_id=f"safe-{n}")
        raw = "".join(p.read_text() for p in discover_logs(self.path))
        self.assertNotIn("SECRET_ACCOUNT", raw)
        self.assertNotIn("888888", raw)
        self.assertNotIn("999999", raw)

    def test_reader_counts_active_and_archives(self):
        self.emit_many()
        summary = summarize_logs(self.path)
        self.assertEqual(summary.file_count, 3)
        self.assertEqual(summary.event_count, len([line for f in discover_logs(self.path) for line in f.read_text().splitlines()]))
        self.assertEqual(summary.event_types, {"request_finished": summary.event_count})

    def test_reader_rejects_corrupt_jsonl(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("invalid json\n")
        with self.assertRaisesRegex(ValueError, "Invalid JSONL"):
            summarize_logs(self.path)

    def test_reader_rejects_sensitive_fields(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"timestamp": "now", "event": "x", "amount": 123}) + "\n")
        with self.assertRaisesRegex(ValueError, "Sensitive fields"):
            summarize_logs(self.path)

    def test_reader_rejects_missing_event(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"timestamp": "now"}) + "\n")
        with self.assertRaisesRegex(ValueError, "Invalid event"):
            summarize_logs(self.path)

    def test_reader_rejects_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            summarize_logs(self.path)

    def test_cannot_change_logger_settings_midstream(self):
        get_event_logger(self.path, max_bytes=400, backup_count=2)
        with self.assertRaisesRegex(ValueError, "cannot change"):
            get_event_logger(self.path, max_bytes=500, backup_count=2)

    def test_log_bad_settings_silently_preserves_bank_flow(self):
        log_event(self.path, "bad", max_bytes=-1, backup_count=0)
        self.assertFalse(self.path.exists())


class ConfigStep9Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        sample = (Path(__file__).resolve().parents[1] / "config/server.example.env").read_text()
        self.path = self.root / "server.env"
        self.sample = sample

    def settings(self, body):
        self.path.write_text(body)
        return load_server_settings(self.path, project_root=self.root)

    def test_optional_values_default_for_existing_private_config(self):
        old = "\n".join(l for l in self.sample.splitlines() if not l.startswith(("LOG_MAX_BYTES=", "LOG_BACKUP_COUNT=")))
        conf = self.settings(old)
        self.assertEqual(conf.log_max_bytes, 1_048_576)
        self.assertEqual(conf.log_backup_count, 3)

    def test_invalid_log_max_bytes_rejected(self):
        with self.assertRaisesRegex(ConfigError, "LOG_MAX_BYTES"):
            self.settings(self.sample.replace("LOG_MAX_BYTES=1048576", "LOG_MAX_BYTES=100"))

    def test_invalid_backup_count_rejected(self):
        with self.assertRaisesRegex(ConfigError, "LOG_BACKUP_COUNT"):
            self.settings(self.sample.replace("LOG_BACKUP_COUNT=3", "LOG_BACKUP_COUNT=0"))

    def test_custom_settings_loaded(self):
        conf = self.settings(self.sample.replace("LOG_MAX_BYTES=1048576", "LOG_MAX_BYTES=2048").replace("LOG_BACKUP_COUNT=3", "LOG_BACKUP_COUNT=4"))
        self.assertEqual((conf.log_max_bytes, conf.log_backup_count), (2048, 4))


class SafeDemoNetworkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = ServerSettings(host="127.0.0.1", port=0, max_clients=5,
                                       db_path=root / "bank.db", log_path=root / "logs/server.jsonl",
                                       socket_timeout_seconds=2, db_busy_timeout_ms=2000,
                                       max_request_bytes=4096, log_max_bytes=2000, log_backup_count=2)
        initialize_database(self.settings)
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.errors = []
        self.port = None

        def runner():
            try:
                serve_forever(self.settings, stop_event=self.stop,
                              on_listening=lambda addr: (setattr(self, "port", addr[1]), self.ready.set()))
            except BaseException as exc:
                self.errors.append(exc)
                self.ready.set()
        self.thread = threading.Thread(target=runner)
        self.thread.start()
        self.assertTrue(self.ready.wait(4))
        self.assertEqual(self.errors, [])
        self.addCleanup(self.shutdown)

    def shutdown(self):
        self.stop.set()
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.errors, [])

    def test_demo_is_100_percent_read_only(self):
        with redirect_stdout(io.StringIO()) as output:
            passed = demo("127.0.0.1", self.port, parallel=15, workers=4)
        self.assertTrue(passed, output.getvalue())
        self.assertIn("PASS: read-only two-VM demonstration", output.getvalue())
        with database_connection(self.settings) as conn:
            results = dict(conn.execute("SELECT account_id,balance_units FROM accounts"))
            operation_count = conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
        self.assertEqual(results, {"A1001":1000,"A1002":500,"A1003":0})
        self.assertEqual(operation_count, 0)

    def test_demo_invalid_connection_does_not_claim_success(self):
        with patch("scripts.demo_readonly.socket.create_connection", side_effect=OSError("down")):
            with self.assertRaises(OSError):
                demo("127.0.0.1", self.port)

    def test_diagnostics_read_only_with_rotated_logs(self):
        with redirect_stdout(io.StringIO()):
            self.assertTrue(demo("127.0.0.1", self.port, parallel=5, workers=4))
        with patch("scripts.operational_report.load_server_settings", return_value=self.settings):
            with redirect_stdout(io.StringIO()) as output:
                code = operational_main()
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn("READ-ONLY", output.getvalue())
        with database_connection(self.settings) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0], 0)


class BusyRetryDemoTests(unittest.TestCase):
    def test_transient_server_busy_retries_with_same_request_id(self):
        results = [
            {"status": "error", "error": {"code": "SERVER_BUSY"}},
            {"status": "error", "error": {"code": "SERVER_BUSY"}},
            {"status": "success", "balance": 30},
        ]
        with patch("scripts.demo_readonly.send", side_effect=results) as sender, \
             patch("scripts.demo_readonly.time.sleep") as sleeper:
            response = request("127.0.0.1", 5000, "balance", "A1003")
        self.assertEqual(response, results[-1])
        self.assertEqual(sender.call_count, 3)
        ids = [json.loads(call.args[2])["request_id"] for call in sender.call_args_list]
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(sleeper.call_count, 2)

    def test_persistent_server_busy_does_not_falsely_pass(self):
        busy = {"status": "error", "error": {"code": "SERVER_BUSY"}}
        with patch("scripts.demo_readonly.send", return_value=busy) as sender, \
             patch("scripts.demo_readonly.time.sleep"):
            response = request("127.0.0.1", 5000, "balance", "A1003")
        self.assertEqual(response["error"]["code"], "SERVER_BUSY")
        self.assertEqual(sender.call_count, 16)
