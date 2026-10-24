"""Config-only CLIs run without DB creation or opening network connections."""
from pathlib import Path
from subprocess import run
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ConfigCliTests(unittest.TestCase):
    def test_server_config_cli(self):
        proc = run([sys.executable, "-m", "server.main", "--check-config"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("SERVER CONFIG OK", proc.stdout)

    def test_client_config_cli(self):
        proc = run([sys.executable, "-m", "client.client", "--check-config"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("CLIENT CONFIG OK", proc.stdout)
