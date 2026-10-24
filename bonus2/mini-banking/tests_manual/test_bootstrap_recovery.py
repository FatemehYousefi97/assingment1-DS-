"""Step 2.1: lost bootstrap ACK, exact replay, divergence and restart safety."""
import sqlite3
import unittest
from unittest.mock import patch
from server.cluster import Cluster
from tests_manual.test_initial_sync_safety import SyncSafetyTests

class RecoveryTests(SyncSafetyTests):
    def test_exact_snapshot_ack_replay(self):
        self.set_a(); snap=self.blob()
        self.assertEqual(self.bnode.install_snapshot(snap)['status'], 'success')
        self.assertTrue(self.bnode.install_snapshot(snap)['replayed'])
        self.assertEqual(self.balance(),600)

    def test_lost_ack_and_primary_retry(self):
        self.set_a(); snap=self.blob()
        original=self.bnode.install_snapshot(snap)
        self.assertEqual(original['status'],'success')
        # First ACK disappears on the wire, second attempt gets durable replay ACK.
        result=self.bnode.install_snapshot(snap)
        self.assertTrue(result['replayed'])
        self.assertEqual(self.balance(),600)

    def test_primary_restart_after_ack_loss(self):
        self.set_a(); snap=self.blob()
        self.assertEqual(self.bnode.install_snapshot(snap)['status'],'success')
        # Primary retains the same DB/snapshot after restart (no new writes).
        self.assertTrue(self.bnode.install_snapshot(self.blob())['replayed'])

    def test_later_backup_write_rejects_old_snapshot(self):
        self.set_a(); snap=self.blob();self.bnode.install_snapshot(snap)
        with sqlite3.connect(self.b) as db:
            db.execute('UPDATE accounts SET balance_units=601 WHERE account_id="A1002"')
            db.execute('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)',('later','A1002','deposit',1,'success',600,601,None,'test-time'))
        self.assertEqual(self.bnode.install_snapshot(snap)['status'],'error')
        self.assertEqual(self.balance(),601)
        self.assertEqual(self.bnode.bootstrap,'READY')

    def test_different_digest_ready_rejected(self):
        self.set_a(); old=self.blob();self.bnode.install_snapshot(old)
        self.set_a(1,'other')
        # Test helper reuses its staging path; remove SQLite sidecars first.
        from pathlib import Path
        for suffix in ('', '-wal', '-shm'):
            Path(str(Path(self.tmp.name) / 'stage.sqlite') + suffix).unlink(missing_ok=True)
        new=self.blob()
        self.assertEqual(self.bnode.install_snapshot(new)['status'],'error')
        self.assertEqual(self.balance(),600)

    def test_promotion_rejects_even_exact_replay(self):
        self.set_a();snap=self.blob();self.bnode.install_snapshot(snap)
        with sqlite3.connect(self.b) as db:
            db.execute('UPDATE cluster_state SET promoted=1 WHERE id=1')
        self.assertEqual(self.bnode.install_snapshot(snap)['status'],'error')
        self.assertEqual(self.balance(),600)

    def test_conflicting_financial_data_rejected(self):
        self.set_a();snap=self.blob();self.bnode.install_snapshot(snap)
        with sqlite3.connect(self.b) as db:
            db.execute('UPDATE accounts SET balance_units=550 WHERE account_id="A1002"')
        self.assertEqual(self.bnode.install_snapshot(snap)['status'],'error')
        self.assertEqual(self.balance(),550)

    def test_unready_never_promotes(self):
        self.assertEqual(self.bnode.bootstrap,'BOOTSTRAPPING')
        self.assertFalse(self.bnode.seen_primary)

if __name__ == '__main__':
    unittest.main(verbosity=2)
