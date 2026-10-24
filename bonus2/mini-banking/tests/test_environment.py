"""Portable environment checks (no network or persistent database)."""
import importlib
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EnvironmentTests(unittest.TestCase):
    def test_python_version(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 11))

    def test_sqlite_in_memory(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            self.assertEqual(conn.execute("SELECT 1").fetchone(), (1,))

    def test_standard_library_modules(self):
        for module in ("socket", "threading", "json", "logging", "uuid"):
            with self.subTest(module=module):
                self.assertIsNotNone(importlib.import_module(module))

    def test_scaffold_folders(self):
        for folder in ("client", "server", "config", "scripts", "tests", "data", "logs", "report", "docs"):
            with self.subTest(folder=folder):
                self.assertTrue((ROOT / folder).is_dir())

    def test_samples_exist(self):
        self.assertTrue((ROOT / "config" / "server.example.env").is_file())
        self.assertTrue((ROOT / "config" / "client.example.env").is_file())
