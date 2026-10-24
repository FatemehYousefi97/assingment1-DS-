"""Ensure setup never overwrites local settings or bank data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.initialize_project import initialize


class InitializationTests(unittest.TestCase):
    def test_creates_local_configs(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            (root / "config").mkdir()
            for name in ("server", "client"):
                (root / "config" / f"{name}.example.env").write_text("KEY=value\n")
            status = initialize(root)
            self.assertEqual(set(status.values()), {"CREATED"})
            self.assertTrue((root / "data").is_dir())
            self.assertTrue((root / "logs").is_dir())

    def test_rerun_preserves_existing_data_and_config(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            (root / "config").mkdir()
            for name in ("server", "client"):
                (root / "config" / f"{name}.example.env").write_text("NEW=1\n")
            initialize(root)
            (root / "config" / "server.env").write_text("MY=custom\n")
            (root / "data" / "bank.db").write_bytes(b"placeholder for preservation test")
            status = initialize(root)
            self.assertEqual(set(status.values()), {"PRESERVED"})
            self.assertEqual((root / "config" / "server.env").read_text(), "MY=custom\n")
            self.assertEqual((root / "data" / "bank.db").read_bytes(), b"placeholder for preservation test")

    def test_missing_example_fails(self):
        with TemporaryDirectory() as td:
            with self.assertRaises(FileNotFoundError):
                initialize(Path(td))
