"""Configuration parser and validation tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from server.settings import ConfigError, read_env_file, load_server_settings, load_client_settings

ROOT = Path(__file__).resolve().parents[1]


class SettingsTests(unittest.TestCase):
    def test_examples_load(self):
        server = load_server_settings(ROOT / "config" / "server.example.env")
        client = load_client_settings(ROOT / "config" / "client.example.env")
        self.assertEqual(server.port, 5000)
        self.assertEqual(server.max_clients, 5)
        self.assertEqual(client.server_port, server.port)
        self.assertEqual(server.max_request_bytes, 4096)

    def test_duplicate_key_rejected(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "x.env"
            path.write_text("X=1\nX=2\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "duplicate"):
                read_env_file(path)

    def test_malformed_line_rejected(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "x.env"
            path.write_text("not-an-assignment", encoding="utf-8")
            with self.assertRaises(ConfigError):
                read_env_file(path)

    def test_missing_config_file_rejected(self):
        with TemporaryDirectory() as d:
            with self.assertRaises(ConfigError):
                read_env_file(Path(d) / "missing.env")

    def test_max_clients_must_be_positive(self):
        with TemporaryDirectory() as d:
            original = (ROOT / "config" / "server.example.env").read_text(encoding="utf-8")
            path = Path(d) / "server.env"
            path.write_text(original.replace("MAX_CLIENTS=5", "MAX_CLIENTS=0"), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "MAX_CLIENTS"):
                load_server_settings(path)

    def test_invalid_port_rejected(self):
        with TemporaryDirectory() as d:
            original = (ROOT / "config" / "client.example.env").read_text(encoding="utf-8")
            path = Path(d) / "client.env"
            path.write_text(original.replace("SERVER_PORT=5000", "SERVER_PORT=65536"), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "SERVER_PORT"):
                load_client_settings(path)

    def test_traversal_db_path_rejected(self):
        with TemporaryDirectory() as d:
            original = (ROOT / "config" / "server.example.env").read_text(encoding="utf-8")
            path = Path(d) / "server.env"
            path.write_text(original.replace("DB_PATH=data/bank.db", "DB_PATH=../outside.db"), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "DB_PATH"):
                load_server_settings(path)

    def test_invalid_ipv4_rejected(self):
        with TemporaryDirectory() as d:
            original = (ROOT / "config" / "client.example.env").read_text(encoding="utf-8")
            path = Path(d) / "client.env"
            path.write_text(original.replace("SERVER_IP=192.168.56.10", "SERVER_IP=bad-ip"), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "SERVER_IP"):
                load_client_settings(path)
