"""Step 5 real-socket tests: parse errors must be isolated per request/worker."""
from __future__ import annotations

import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from server.database import initialize_database
from server.settings import ServerSettings
from server.tcp_server import serve_forever


class ProtocolSocketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.db_path = root / "bank.db"
        self.settings = ServerSettings(
            host="127.0.0.1", port=0, max_clients=5,
            db_path=self.db_path, log_path=root / "server.jsonl",
            socket_timeout_seconds=1, db_busy_timeout_ms=5000, max_request_bytes=512,
        )
        initialize_database(self.settings)
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.port = 0
        self.errors = []

        def listening(address):
            self.port = address[1]
            self.ready.set()

        def run():
            try:
                serve_forever(self.settings, stop_event=self.stop, on_listening=listening)
            except BaseException as exc:
                self.errors.append(exc)
                self.ready.set()

        self.listener = threading.Thread(target=run)
        self.listener.start()
        self.assertTrue(self.ready.wait(3))
        self.assertEqual(self.errors, [])
        self.addCleanup(self.stop_listener)

    def stop_listener(self):
        self.stop.set()
        self.listener.join(3)
        self.assertFalse(self.listener.is_alive())
        self.assertEqual(self.errors, [])

    def roundtrip(self, message: bytes) -> dict:
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as client:
            client.settimeout(3)
            client.sendall(message + b"\n")
            response = bytearray()
            while b"\n" not in response:
                chunk = client.recv(1024)
                self.assertTrue(chunk, "Expected a response line")
                response.extend(chunk)
            self.assertEqual(client.recv(1), b"")
        return json.loads(response.split(b"\n", 1)[0].decode("utf-8"))

    def test_valid_operations_hit_database(self):
        for action in ("balance", "deposit", "withdraw"):
            with self.subTest(action=action):
                obj = {"request_id": "vm-proto-" + action, "action": action, "account": "A1001"}
                if action != "balance":
                    obj["amount"] = 2
                response = self.roundtrip(json.dumps(obj).encode())
                self.assertEqual(response["status"], "success")
                self.assertEqual(response["request_id"], "vm-proto-" + action)
        self.assertTrue(self.db_path.exists(), "Step 6 reads/writes the shared bank database")

    def test_invalid_json_then_valid_request_server_survives(self):
        self.assertEqual(self.roundtrip(b'{bad')["error"]["code"], "INVALID_JSON")
        valid = b'{"request_id":"p","action":"balance","account":"A1001"}'
        self.assertEqual(self.roundtrip(valid)["status"], "success")

    def test_wrong_utf8_code(self):
        self.assertEqual(self.roundtrip(b'\xff')["error"]["code"], "INVALID_ENCODING")

    def test_no_request_id(self):
        self.assertEqual(self.roundtrip(b'{"action":"balance"}')["error"]["code"], "INVALID_REQUEST_ID")

    def test_invalid_money_amount(self):
        answer = self.roundtrip(b'{"request_id":"neg-1","action":"deposit","account":"A1001","amount":-1}')
        self.assertEqual(answer["error"]["code"], "INVALID_AMOUNT")
        self.assertEqual(answer["request_id"], "neg-1")

    def test_duplicate_key(self):
        answer = self.roundtrip(b'{"request_id":"a","request_id":"b","action":"balance","account":"A1001"}')
        self.assertEqual(answer["error"]["code"], "INVALID_JSON")

    def test_unsupported_action(self):
        answer = self.roundtrip(b'{"request_id":"u","action":"transfer","account":"A1001"}')
        self.assertEqual(answer["error"]["code"], "INVALID_ACTION")

    def test_balance_cannot_supply_amount(self):
        answer = self.roundtrip(b'{"request_id":"u","action":"balance","account":"A1001","amount":100}')
        self.assertEqual(answer["error"]["code"], "INVALID_REQUEST")


if __name__ == "__main__":
    unittest.main()
