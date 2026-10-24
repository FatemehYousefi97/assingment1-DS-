"""Non-destructive isolated tests of snapshot installation and failure safety."""
import base64
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace

from server.cluster import Cluster, ClusterConfig
from server.database import initialize_database
from server.settings import ServerSettings

class SyncSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='step2-safety-')
        root = Path(self.tmp.name)
        self.a = root / 'a.db'; self.b = root / 'b.db'
        self.make_db(self.a); self.make_db(self.b)
        self.config = ClusterConfig('B','BACKUP','127.0.0.1',6001,'127.0.0.1',6002,'127.0.0.1',6003,'secrettttttttttttttttttttttttttt',.1,1,1,.1)
        self.settings = self.settings_for(self.b)
        with patch('server.cluster.load_server_settings', return_value=self.settings):
            self.bnode = Cluster(self.config)

    def tearDown(self): self.tmp.cleanup()

    def settings_for(self, path):
        return ServerSettings('127.0.0.1',5000,8,path,path.with_suffix('.log'),3,5000,4096)

    def make_db(self, path): initialize_database(self.settings_for(path))

    def set_a(self, amount=100, request_id='old-deposit'):
        with sqlite3.connect(self.a) as db:
            db.execute('UPDATE accounts SET balance_units=500+? WHERE account_id="A1002"', (amount,))
            db.execute('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)', (request_id,'A1002','deposit',amount,'success',500,500+amount,None,'test-time'))

    def blob(self):
        with sqlite3.connect(self.a) as source:
            with sqlite3.connect(':memory:') as memory:
                source.backup(memory)
                temp = Path(self.tmp.name) / 'stage.sqlite'
                with sqlite3.connect(temp) as target: memory.backup(target)
        payload = temp.read_bytes()
        return {'snapshot':base64.b64encode(payload).decode(), 'digest':hashlib.sha256(payload).hexdigest()}

    def balance(self):
        with sqlite3.connect(self.b) as db:
            return db.execute('SELECT balance_units FROM accounts WHERE account_id="A1002"').fetchone()[0]

    def test_seeded_stale_backup_and_history(self):
        self.set_a()
        res=self.bnode.install_snapshot(self.blob())
        self.assertEqual(res['status'],'success')
        self.assertEqual(self.balance(),600)
        with sqlite3.connect(self.b) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM operations WHERE request_id="old-deposit"').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT ready FROM cluster_bootstrap').fetchone()[0],1)

    def test_corrupted_transfer_no_change_no_promotion(self):
        self.set_a()
        data=self.blob();data['digest']='invalid'
        res=self.bnode.install_snapshot(data)
        self.assertEqual(res['status'],'error')
        self.assertEqual(self.balance(),500)
        self.assertEqual(self.bnode.bootstrap,'FAILED')
        self.assertFalse(self.bnode.seen_primary)

    def test_truncated_snapshot_no_change(self):
        self.set_a()
        data=self.blob();data['snapshot']=base64.b64encode(b'not sqlite').decode();data['digest']=hashlib.sha256(b'not sqlite').hexdigest()
        self.assertEqual(self.bnode.install_snapshot(data)['status'],'error')
        self.assertEqual(self.balance(),500)

    def test_promoted_backup_protected(self):
        self.set_a()
        with sqlite3.connect(self.b) as db:
            db.execute('UPDATE cluster_state SET promoted=1 WHERE id=1')
        self.assertEqual(self.bnode.install_snapshot(self.blob())['status'],'error')
        self.assertEqual(self.balance(),500)
        with sqlite3.connect(self.b) as db:
            self.assertEqual(db.execute('SELECT promoted FROM cluster_state').fetchone()[0],1)

    def test_conflicting_history_never_overwritten(self):
        self.set_a()
        with sqlite3.connect(self.b) as db:
            db.execute('UPDATE accounts SET balance_units=505 WHERE account_id="A1002"')
            db.execute('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)',('own-request','A1002','deposit',5,'success',500,505,None,'test-time'))
        self.assertEqual(self.bnode.install_snapshot(self.blob())['status'],'error')
        self.assertEqual(self.balance(),505)

    def test_unrecognized_non_seed_data_never_overwritten(self):
        self.set_a()
        with sqlite3.connect(self.b) as db:
            db.execute('UPDATE accounts SET balance_units=501 WHERE account_id="A1002"')
        self.assertEqual(self.bnode.install_snapshot(self.blob())['status'],'error')
        self.assertEqual(self.balance(),501)

    def test_install_failure_rolls_back_all_business_rows(self):
        self.set_a()
        with sqlite3.connect(self.b) as db:
            db.execute("CREATE TRIGGER reject_snapshot BEFORE INSERT ON operations BEGIN SELECT RAISE(ABORT, 'injected install failure'); END")
        self.assertEqual(self.bnode.install_snapshot(self.blob())['status'],'error')
        self.assertEqual(self.balance(),500)
        with sqlite3.connect(self.b) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM operations').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT ready FROM cluster_bootstrap').fetchone()[0],0)

    def test_restart_unready_does_not_promote(self):
        with patch('server.cluster.load_server_settings', return_value=self.settings):
            node=Cluster(self.config)
        self.assertEqual(node.bootstrap,'BOOTSTRAPPING')
        self.assertFalse(node.seen_primary)

if __name__=='__main__': unittest.main(verbosity=2)
