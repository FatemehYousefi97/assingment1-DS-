"""Step 3 integration tests: real loopback sockets, no banking side effects."""
from __future__ import annotations

import json
import socket
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path

from server.database import initialize_database
from server.settings import ServerSettings
from server.tcp_server import serve_forever


class TcpServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5,
            db_path=root / "bank.db", log_path=root / "server.jsonl",
            socket_timeout_seconds=1, db_busy_timeout_ms=5000, max_request_bytes=128,
        )
        initialize_database(self.settings)
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.bound_port = None
        self.errors = []

        def listening(address):
            self.bound_port = address[1]
            self.ready.set()

        def runner():
            try:
                serve_forever(self.settings, stop_event=self.stop, on_listening=listening)
            except BaseException as exc:
                self.errors.append(exc)
                self.ready.set()

        self.thread = threading.Thread(target=runner, daemon=True)
        self.thread.start()
        self.assertTrue(self.ready.wait(timeout=3), "listener did not start")
        self.assertEqual(self.errors, [])
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.stop.set()
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.errors, [])

    def roundtrip(self, chunks, *, close_send=False):
        with socket.create_connection(("127.0.0.1", self.bound_port), timeout=3) as sock:
            sock.settimeout(3)
            for chunk in chunks:
                sock.sendall(chunk)
            if close_send:
                sock.shutdown(socket.SHUT_WR)
            output = bytearray()
            while b"\n" not in output:
                data = sock.recv(1024)
                if not data:
                    break
                output.extend(data)
            self.assertIn(b"\n", output)
            # one request, one response, then server closes connection
            self.assertEqual(sock.recv(1), b"")
            return json.loads(output.split(b"\n", 1)[0])

    def test_connect_and_receive_balance(self):
        answer = self.roundtrip([b'{"request_id":"net-1","action":"balance","account":"A1001"}\n'])
        self.assertEqual(answer["status"], "success")
        self.assertEqual(answer["balance"], 1000)
        self.assertEqual(answer["status"], "success")

    def test_fragmented_tcp_request(self):
        answer = self.roundtrip([b'{"request_id":"net-2","acti', b'on":"balance","account":"A1001"}\n'])
        self.assertEqual(answer["status"], "success")

    def test_limit_of_one_response_per_connection(self):
        answer = self.roundtrip([b'{"request_id":"net-3","action":"balance","account":"A1001"}\n{}\n'])
        self.assertEqual(answer["status"], "success")

    def test_oversized_request_is_rejected_and_listener_survives(self):
        answer = self.roundtrip([b'x' * 129 + b'\n'])
        self.assertEqual(answer["error"]["code"], "REQUEST_TOO_LARGE")
        self.assertEqual(self.roundtrip([b'{}\n'])["error"]["code"], "INVALID_REQUEST_ID")

    def test_eof_before_newline_does_not_crash_listener(self):
        answer = self.roundtrip([b'{"action":"balance"}'], close_send=True)
        self.assertEqual(answer["error"]["code"], "INCOMPLETE_REQUEST")
        self.assertEqual(self.roundtrip([b'{}\n'])["error"]["code"], "INVALID_REQUEST_ID")

    def test_timeout_does_not_crash_listener(self):
        with socket.create_connection(("127.0.0.1", self.bound_port), timeout=3) as sock:
            sock.settimeout(3)
            data = bytearray()
            while b'\n' not in data:
                data.extend(sock.recv(1024))
            answer = json.loads(data.split(b'\n', 1)[0])
            self.assertEqual(answer["error"]["code"], "REQUEST_TIMEOUT")
        self.assertEqual(self.roundtrip([b'{}\n'])["error"]["code"], "INVALID_REQUEST_ID")


if __name__ == "__main__":
    unittest.main()
