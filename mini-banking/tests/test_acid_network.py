"""Step 7 end-to-end ACID checks through real loopback TCP sockets.

Uses ephemeral TCP port + tempfile SQLite DB; never touches the live bank.
The real two-VM network was exercised in Steps 3-6 and is rechecked with
read-only live audit during Step 7 deployment.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import queue
import socket
import tempfile
import threading
import time
import unittest

from server.database import database_connection, initialize_database
from server.settings import ServerSettings
from server.tcp_server import serve_forever
from server.transaction_audit import audit_seeded_bank


class TcpAcidTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="bank-tcp-acid-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5,
            db_path=root / "bank.db", log_path=root / "server.jsonl",
            socket_timeout_seconds=3, db_busy_timeout_ms=10000, max_request_bytes=4096,
        )
        initialize_database(self.settings)
        ready: queue.Queue[tuple[str, int]] = queue.Queue()
        self.stop = threading.Event()
        thread = threading.Thread(
            target=serve_forever,
            args=(self.settings,),
            kwargs={"stop_event": self.stop, "on_listening": ready.put},
            daemon=True,
        )
        thread.start()
        self.address = ready.get(timeout=5)
        self.addCleanup(self._stop_server, thread)

    def _stop_server(self, thread):
        self.stop.set()
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive(), "TCP listener did not stop")

    def send(self, request):
        # Each client sees an admission limit, not a guarantee that four
        # request threads <= five server permits at EVERY instant. A response
        # can arrive before the previous worker releases its permit. Retry
        # SERVER_BUSY with the original idempotent request_id; no other errors
        # are retried or hidden by this test helper.
        wire = (json.dumps(request, separators=(",", ":")) + "\n").encode()
        for attempt in range(16):
            with socket.create_connection(self.address, timeout=3) as conn:
                conn.settimeout(3)
                conn.sendall(wire)
                with conn.makefile("rb") as response:
                    answer = json.loads(response.readline())
            if answer.get("error", {}).get("code") != "SERVER_BUSY":
                return answer
            if attempt < 15:
                time.sleep(min(0.02 * (attempt + 1), 0.15))
        return answer

    def test_parallel_tcp_deposits_have_exactly_one_ledger_entry_each(self):
        def deposit(i):
            return self.send({"request_id": f"tcp-{i}", "action": "deposit", "account": "A1001", "amount": 1})
        # 4 callers typically fit 5 permits; brief rollover may still need retry.
        with ThreadPoolExecutor(max_workers=4) as pool:
            answers = list(pool.map(deposit, range(48)))
        self.assertTrue(all(a["status"] == "success" for a in answers), [a for a in answers if a["status"] != "success"])
        with database_connection(self.settings) as conn:
            self.assertEqual(conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0], 1048)
            self.assertEqual(conn.execute("SELECT count(*) FROM operations").fetchone()[0], 48)
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_parallel_tcp_replays_apply_at_most_once(self):
        req = {"request_id": "tcp-one", "action": "withdraw", "account": "A1001", "amount": 125}
        with ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda _: self.send(req), range(15)))
        self.assertTrue(all(a["status"] == "success" and a["balance"] == 875 for a in replies))
        self.assertEqual(sum(a["replayed"] is False for a in replies), 1)
        with database_connection(self.settings) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM operations").fetchone()[0], 1)
        self.assertTrue(audit_seeded_bank(self.settings).passed)

    def test_parallel_tcp_failed_withdrawals_never_reduce_balance(self):
        def fail(i):
            return self.send({"request_id": f"fail-{i}", "action": "withdraw", "account": "A1001", "amount": 1001})
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(fail, range(24)))
        self.assertTrue(all(a.get("error", {}).get("code") == "INSUFFICIENT_FUNDS" for a in replies))
        with database_connection(self.settings) as conn:
            self.assertEqual(conn.execute("SELECT balance_units FROM accounts WHERE account_id='A1001'").fetchone()[0], 1000)
            self.assertEqual(conn.execute("SELECT count(*) FROM operations WHERE status='error'").fetchone()[0], 24)
        self.assertTrue(audit_seeded_bank(self.settings).passed)


if __name__ == '__main__':
    unittest.main()
