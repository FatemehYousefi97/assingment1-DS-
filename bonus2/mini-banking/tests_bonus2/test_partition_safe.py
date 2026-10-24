"""Local two-process protocol tests. A controllable TCP relay emulates link loss.

These are NOT evidence of a real inter-VM network partition; use the provided
three-VM firewall demonstration separately for that requirement.
"""
import json
from contextlib import closing
import os
import select
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.cluster import wire_call
from server.database import initialize_database
from server.settings import ServerSettings


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class PartitionRelay:
    def __init__(self, upstream_port):
        self.port = free_port()
        self.upstream_port = upstream_port
        self.allowed = threading.Event()
        self.allowed.set()
        self.stop = threading.Event()
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(('127.0.0.1', self.port))
        self.server.listen(20)
        self.server.settimeout(.2)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self.stop.is_set():
            try:
                sock, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if not self.allowed.is_set():
                sock.close()
            else:
                threading.Thread(target=self._forward, args=(sock,), daemon=True).start()

    def _forward(self, sock):
        with sock:
            try:
                peer = socket.create_connection(('127.0.0.1', self.upstream_port), timeout=2)
            except OSError:
                return
            with peer:
                for s in (sock, peer):
                    s.setblocking(False)
                while not self.stop.is_set() and self.allowed.is_set():
                    try:
                        readable, _, _ = select.select([sock, peer], [], [], .15)
                        for s in readable:
                            data = s.recv(65536)
                            if not data:
                                return
                            dst = peer if s is sock else sock
                            dst.setblocking(True)
                            try:
                                dst.sendall(data)
                            finally:
                                dst.setblocking(False)
                    except (OSError, ConnectionError):
                        return

    def close(self):
        self.stop.set()
        self.server.close()
        self.thread.join(timeout=2)


class PartitionSafeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='bonus2-partition-test-'))
        self.children = []
        self.ports = [free_port() for _ in range(4)]
        self.relay = PartitionRelay(self.ports[3])
        for index, role in enumerate(('PRIMARY', 'BACKUP')):
            base = self.root / str(index)
            base.mkdir()
            for component in ('server',):
                shutil.copytree(ROOT / component, base / component,
                                ignore=shutil.ignore_patterns('__pycache__'))
            for sub in ('config', 'logs', 'data'):
                (base / sub).mkdir()
            (base / 'config/server.env').write_text(
                f'SERVER_HOST=127.0.0.1\nSERVER_PORT={self.ports[2*index]}\n'
                'MAX_CLIENTS=12\nDB_PATH=data/bank.db\nLOG_PATH=logs/server.jsonl\n'
                'SOCKET_TIMEOUT_SECONDS=3\nDB_BUSY_TIMEOUT_MS=5000\nMAX_REQUEST_BYTES=4096\n')
            (base / 'config/cluster.env').write_text(
                f'NODE_ID={chr(65+index)}\nCLUSTER_ROLE={role}\n'
                f'CLIENT_HOST=127.0.0.1\nCLIENT_PORT={self.ports[2*index]}\n'
                f'PEER_HOST=127.0.0.1\nPEER_PORT={self.ports[2*index+1]}\n'
                f'OTHER_HOST=127.0.0.1\nOTHER_PEER_PORT={self.relay.port if index == 0 else self.ports[1]}\n'
                'CLUSTER_SECRET=TEST_ONLY_PARTITION_SECRET_123456789\n'
                'HEARTBEAT_INTERVAL=0.1\nFAILURE_TIMEOUT=0.6\n'
                'REPLICATION_TIMEOUT=0.4\nRECONNECT_TIMEOUT=0.1\n')
            initialize_database(ServerSettings('127.0.0.1', self.ports[2*index], 12,
                                              base / 'data/bank.db', base / 'logs/server.jsonl',
                                              3, 5000, 4096))

    def tearDown(self):
        self.relay.close()
        for proc, handle in self.children:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            handle.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def start(self, index):
        base = self.root / str(index)
        log = (base / 'process.out').open('a')
        proc = subprocess.Popen([sys.executable, '-m', 'server.partition_safe', '--config', 'config/cluster.env'],
                                cwd=base, stdout=log, stderr=subprocess.STDOUT)
        self.children.append((proc, log))
        return proc

    def call(self, index, message):
        return wire_call('127.0.0.1', self.ports[2*index], message, .8)

    def status(self, index):
        return self.call(index, {'kind': 'cluster_status'})

    def wait(self, fn, limit=10):
        deadline = time.monotonic() + limit
        last = None
        while time.monotonic() < deadline:
            try:
                last = fn()
                if last:
                    return last
            except (OSError, ConnectionError, ValueError) as exc:
                last = exc
            time.sleep(.08)
        details = '\n'.join((self.root/str(i)/'process.out').read_text()[-2000:]
                            for i in (0, 1) if (self.root/str(i)/'process.out').is_file())
        self.fail(f'Wait timed out: {last!r}\n{details}')

    def initialized(self):
        b = self.start(1)
        self.wait(lambda: self.status(1)['role'] == 'BACKUP')
        a = self.start(0)
        self.wait(lambda: self.status(0)['bootstrap'] == 'READY' and
                           self.status(0)['healthy'] and self.status(1)['bootstrap'] == 'READY')
        return a, b

    def balance(self, index):
        return self.call(index, {'action': 'balance', 'account': 'A1001', 'request_id': 'status-123'})

    def deposit(self, index, reqid, amount):
        return self.call(index, {'action': 'deposit', 'account': 'A1001',
                                 'amount': amount, 'request_id': reqid})

    def sql_balance(self, index):
        with closing(sqlite3.connect(self.root / str(index) / 'data/bank.db')) as conn:
            return conn.execute('SELECT balance_units FROM accounts WHERE account_id=?', ('A1001',)).fetchone()[0]

    def test_partition_fails_closed_and_reconnect_resumes(self):
        a, b = self.initialized()
        self.assertEqual(self.deposit(0, 'before-split', 20)['balance'], 1020)
        self.relay.allowed.clear()
        self.wait(lambda: not self.status(0)['healthy'])
        self.assertEqual(self.status(1)['role'], 'BACKUP')
        response = self.deposit(0, 'during-split', 9)
        self.assertEqual(response['error']['code'], 'SERVER_UNAVAILABLE')
        self.assertEqual(self.deposit(1, 'backup-cannot-write', 9)['error']['code'], 'NOT_PRIMARY')
        time.sleep(1.1)  # more than failure_timeout, neither process killed
        self.assertIsNone(a.poll())
        self.assertIsNone(b.poll())
        self.assertEqual(self.status(1)['role'], 'BACKUP')
        self.assertEqual(self.sql_balance(0), 1020)
        self.assertEqual(self.sql_balance(1), 1020)
        self.relay.allowed.set()
        self.wait(lambda: self.status(0)['writable'])
        self.assertEqual(self.deposit(0, 'after-split', 7)['balance'], 1027)
        self.assertEqual(self.sql_balance(0), 1027)
        self.assertEqual(self.sql_balance(1), 1027)
        print('PASS: partition both nodes up; no dual writers; recovered; balances=1027')

    def test_lost_replication_ack_reconciles_from_backup(self):
        self.initialized()
        self.assertEqual(self.deposit(0, 'before-lost', 11)['balance'], 1011)
        self.relay.allowed.clear()
        self.wait(lambda: not self.status(0)['healthy'])
        # Model B-committed replication with a missing ACK to A.
        request = {'action': 'deposit', 'account': 'A1001', 'amount': 13, 'request_id': 'ack-lost'}
        packet = {'secret': 'TEST_ONLY_PARTITION_SECRET_123456789',
                  'kind': 'replicate', 'request': request}
        result = wire_call('127.0.0.1', self.ports[3], packet, 1)
        self.assertEqual(result['status'], 'success')
        self.assertEqual(self.sql_balance(1), 1024)
        self.assertEqual(self.sql_balance(0), 1011)
        self.relay.allowed.set()
        self.wait(lambda: self.status(0)['writable'])
        self.assertEqual(self.sql_balance(0), 1024)
        replay = self.deposit(0, 'ack-lost', 13)
        self.assertEqual(replay['balance'], 1024)
        self.assertTrue(replay.get('replayed'))
        self.assertEqual(self.sql_balance(1), 1024)
        self.assertEqual(self.deposit(0, 'after-recover', 1)['balance'], 1025)
        self.assertEqual(self.sql_balance(1), 1025)
        print('PASS: durable B-only commit reconciled; same ID replayed once')

    def test_primary_process_restart_uses_authoritative_backup(self):
        a, b = self.initialized()
        self.assertEqual(self.deposit(0, 'before-kill', 3)['balance'], 1003)
        self.relay.allowed.clear()
        self.wait(lambda: not self.status(0)['healthy'])
        request = {'action': 'deposit', 'account': 'A1001', 'amount': 5, 'request_id': 'crash-window-ack-lost'}
        packet = {'secret': 'TEST_ONLY_PARTITION_SECRET_123456789',
                  'kind': 'replicate', 'request': request}
        self.assertEqual(wire_call('127.0.0.1', self.ports[3], packet, 1)['status'], 'success')
        self.assertEqual(self.sql_balance(0), 1003)
        self.assertEqual(self.sql_balance(1), 1008)
        a.kill()
        a.wait(timeout=3)
        time.sleep(.9)  # beyond configured .6s failure timeout
        self.assertIsNone(b.poll())
        self.assertEqual(self.status(1)['role'], 'BACKUP')
        self.relay.allowed.set()
        restarted = self.start(0)
        self.wait(lambda: self.status(0)['writable'])
        self.assertIsNone(restarted.poll())
        self.assertEqual(self.sql_balance(0), 1008)
        self.assertEqual(self.deposit(0, 'crash-window-ack-lost', 5)['balance'], 1008)
        self.assertEqual(self.deposit(0, 'after-restarted', 2)['balance'], 1010)
        self.assertEqual(self.sql_balance(1), 1010)
        print('PASS: primary process restarted, recovered backup superset, no duplicate')

    def test_divergent_primary_must_not_rejoin(self):
        self.initialized()
        self.relay.allowed.clear()
        self.wait(lambda: not self.status(0)['healthy'])
        # Deliberate test-only tampering, isolated disposable database.
        with closing(sqlite3.connect(self.root / '0/data/bank.db')) as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('UPDATE accounts SET balance_units=12345 WHERE account_id="A1001"')
            conn.commit()
        self.relay.allowed.set()
        time.sleep(1.2)
        self.assertFalse(self.status(0)['writable'])
        self.assertEqual(self.deposit(0, 'blocked-tamper', 4)['error']['code'], 'SERVER_UNAVAILABLE')
        self.assertEqual(self.sql_balance(0), 12345)
        self.assertEqual(self.sql_balance(1), 1000)
        print('PASS: inconsistent history prevented automatic recovery')


if __name__ == '__main__':
    unittest.main(verbosity=2)
