"""Step 4 integration tests for worker threads and capacity enforcement."""
from __future__ import annotations

import json
import socket
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from server.database import initialize_database
from server.settings import ServerSettings
from server.tcp_server import serve_forever


def read_response(sock: socket.socket) -> dict:
    sock.settimeout(3)
    line = bytearray()
    while b"\n" not in line:
        chunk = sock.recv(1024)
        if not chunk:
            raise AssertionError("Socket closed before one response line")
        line.extend(chunk)
    return json.loads(line.split(b"\n", 1)[0].decode("utf-8"))


class ThreadedTcpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=2,
            db_path=root / "bank.db", log_path=root / "server.jsonl",
            socket_timeout_seconds=2, db_busy_timeout_ms=5000,
            max_request_bytes=128,
        )
        initialize_database(self.settings)
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.admitted = threading.Condition()
        self.admission_count = 0
        self.port = 0
        self.errors: list[BaseException] = []

    def start_server(self, *, max_clients: int = 2) -> None:
        settings = replace(self.settings, max_clients=max_clients)

        def on_listening(addr: tuple[str, int]) -> None:
            self.port = addr[1]
            self.ready.set()

        def on_admitted(_addr: tuple[str, int]) -> None:
            with self.admitted:
                self.admission_count += 1
                self.admitted.notify_all()

        def run() -> None:
            try:
                serve_forever(
                    settings,
                    stop_event=self.stop,
                    on_listening=on_listening,
                    on_admitted=on_admitted,
                )
            except BaseException as exc:
                self.errors.append(exc)
                self.ready.set()

        self.thread = threading.Thread(target=run, name="test-listener")
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.assertTrue(self.ready.wait(timeout=3))
        self.assertEqual(self.errors, [])

    def stop_server(self) -> None:
        self.stop.set()
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive(), "listener/worker did not stop")
        self.assertEqual(self.errors, [])

    def wait_for_admitted(self, n: int) -> None:
        with self.admitted:
            self.assertTrue(
                self.admitted.wait_for(lambda: self.admission_count >= n, timeout=3),
                f"Only {self.admission_count} workers admitted; expected {n}",
            )

    def connect(self) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), timeout=3)

    def test_slow_client_does_not_block_fast_client(self) -> None:
        self.start_server(max_clients=2)
        with self.connect() as slow:
            # The first worker is occupied waiting for the missing '\n'.
            slow.sendall(b'{"partial":')
            self.wait_for_admitted(1)
            begin = time.monotonic()
            with self.connect() as fast:
                fast.sendall(b'{"request_id":"concurrency-check","action":"balance","account":"A1001"}\n')
                response = read_response(fast)
            elapsed = time.monotonic() - begin
            self.assertEqual(response["status"], "success")
            self.assertLess(elapsed, 1.5, "Fast client waited for slow client")

    def test_limit_rejects_excess_client_then_permit_reused(self) -> None:
        self.start_server(max_clients=1)
        with self.connect() as occupying:
            self.wait_for_admitted(1)
            with self.connect() as extra:
                answer = read_response(extra)
                self.assertEqual(answer["error"]["code"], "SERVER_BUSY")
                self.assertEqual(extra.recv(1), b"")
            # Complete the first request so its worker returns its permit.
            occupying.sendall(b'{"request_id":"concurrency-check","action":"balance","account":"A1001"}\n')
            self.assertEqual(read_response(occupying)["status"], "success")
        # Worker release can occur just after response delivery; retry briefly.
        deadline = time.monotonic() + 2
        while True:
            with self.connect() as new_client:
                new_client.sendall(b'{"request_id":"concurrency-check","action":"balance","account":"A1001"}\n')
                answer = read_response(new_client)
            if answer["status"] == "success":
                break
            self.assertEqual(answer["error"]["code"], "SERVER_BUSY")
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def test_two_workers_admitted_third_busy(self) -> None:
        self.start_server(max_clients=2)
        with self.connect() as first, self.connect() as second:
            self.wait_for_admitted(2)
            with self.connect() as third:
                response = read_response(third)
                self.assertEqual(response["error"]["code"], "SERVER_BUSY")
            first.sendall(b'{"request_id":"concurrency-check","action":"balance","account":"A1001"}\n')
            second.sendall(b'{"request_id":"concurrency-check","action":"balance","account":"A1001"}\n')
            self.assertEqual(read_response(first)["status"], "success")
            self.assertEqual(read_response(second)["status"], "success")

    def test_worker_error_does_not_stop_listener_or_leak_permit(self) -> None:
        from server import tcp_server

        real_handler = tcp_server.handle_client
        seen = []

        def flaky_handler(conn, addr, settings):
            seen.append(threading.current_thread().name)
            if len(seen) == 1:
                raise RuntimeError("Injected per-client handler failure")
            return real_handler(conn, addr, settings)

        with patch.object(tcp_server, "handle_client", side_effect=flaky_handler):
            self.start_server(max_clients=1)
            with self.connect() as first:
                # Handler fails but worker sends one safe error and frees slot.
                self.assertEqual(read_response(first)["error"]["code"], "INTERNAL_ERROR")
                self.assertEqual(first.recv(1), b"")
            self.wait_for_admitted(1)
            deadline = time.monotonic() + 2
            while True:
                with self.connect() as second:
                    second.sendall(b'{"request_id":"concurrency-check","action":"balance","account":"A1001"}\n')
                    response = read_response(second)
                if response["status"] == "success":
                    break
                self.assertEqual(response["error"]["code"], "SERVER_BUSY")
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            self.assertTrue(all(s.startswith("bank-client-") for s in seen))

    def test_worker_timeout_releases_capacity(self) -> None:
        self.start_server(max_clients=1)
        with self.connect() as idle:
            self.wait_for_admitted(1)
            response = read_response(idle)  # waits up to the 2 second server timeout
            self.assertEqual(response["error"]["code"], "REQUEST_TIMEOUT")
        deadline = time.monotonic() + 2
        while True:
            with self.connect() as fresh:
                fresh.sendall(b'{"request_id":"concurrency-check","action":"balance","account":"A1001"}\n')
                response = read_response(fresh)
            if response["status"] == "success":
                break
            self.assertEqual(response["error"]["code"], "SERVER_BUSY")
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
