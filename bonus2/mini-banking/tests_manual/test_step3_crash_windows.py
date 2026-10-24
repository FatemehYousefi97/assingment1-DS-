"""STEP 3.1: real SIGKILL fault windows, isolated processes and SQLite evidence.

Run: python -m unittest -v tests_manual.test_step3_crash_windows
Every test creates two independent working directories; no operational DB is used.
A TCP listener being reachable is deliberately NOT treated as cluster READY.
"""
from __future__ import annotations

import json
from contextlib import closing
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from shutil import copytree, ignore_patterns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.cluster import wire_call
from server.database import initialize_database
from server.settings import ServerSettings

REQUEST = {'action': 'deposit', 'account': 'A1002', 'amount': 100, 'request_id': 'step3-transaction-100'}
SECRET = 'TEST_ONLY_CLUSTER_TOKEN_0123456789abcd'


def spare_ports(n=4):
    """Reserve unique ports for discovery; release immediately before child start."""
    held, ports = [], []
    try:
        for _ in range(n):
            s = socket.socket()
            s.bind(('127.0.0.1', 0))
            held.append(s)
            ports.append(s.getsockname()[1])
        return ports
    finally:
        for s in held:
            s.close()


def ledger(path):
    with closing(sqlite3.connect(path, timeout=2)) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        account = db.execute('SELECT balance_units FROM accounts WHERE account_id=?', ('A1002',)).fetchone()
        records = db.execute('SELECT request_id, account_id, action, amount_units, status, balance_before, balance_after, error_code FROM operations ORDER BY request_id').fetchall()
        marker = db.execute('SELECT promoted FROM cluster_state WHERE id=1').fetchone()[0]
        boot = db.execute('SELECT ready FROM cluster_bootstrap WHERE id=1').fetchone()[0]
    return {'balance': account[0], 'ops': records, 'promoted': marker, 'ready': boot}


class TwoNodeHarness(unittest.TestCase):
    """A separate pair of subprocesses and SQLite databases for each method."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='banking-step3-1-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ports = spare_ports()
        self.children = []
        self.addCleanup(self.cleanup_children)
        self.bases = []
        for i, role in enumerate(('PRIMARY', 'BACKUP')):
            base = self.root / ('node-' + 'AB'[i])
            base.mkdir()
            copytree(ROOT / 'server', base / 'server', ignore=ignore_patterns('__pycache__'))
            for sub in ('config', 'data', 'logs'):
                (base / sub).mkdir()
            (base / 'config' / 'server.env').write_text(
                f'SERVER_HOST=127.0.0.1\nSERVER_PORT={self.ports[2*i]}\nMAX_CLIENTS=8\n'
                'DB_PATH=data/bank.db\nLOG_PATH=logs/server.jsonl\n'
                'SOCKET_TIMEOUT_SECONDS=2\nDB_BUSY_TIMEOUT_MS=5000\nMAX_REQUEST_BYTES=4096\n')
            (base / 'config' / 'cluster.env').write_text(
                f'NODE_ID={"AB"[i]}\nCLUSTER_ROLE={role}\nCLIENT_HOST=127.0.0.1\n'
                f'CLIENT_PORT={self.ports[2*i]}\nPEER_HOST=127.0.0.1\n'
                f'PEER_PORT={self.ports[2*i+1]}\nOTHER_HOST=127.0.0.1\n'
                f'OTHER_PEER_PORT={self.ports[3-2*i]}\nCLUSTER_SECRET={SECRET}\n'
                'HEARTBEAT_INTERVAL=0.12\nFAILURE_TIMEOUT=1.2\n'
                'REPLICATION_TIMEOUT=1.6\nRECONNECT_TIMEOUT=0.1\n')
            settings = ServerSettings('127.0.0.1', self.ports[2*i], 8,
                                      base / 'data/bank.db', base / 'logs/server.jsonl', 2, 5000, 4096)
            initialize_database(settings)
            self.bases.append(base)

    def cleanup_children(self):
        for p, log in reversed(self.children):
            if p.poll() is None:
                p.kill()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=2)
            log.close()

    def diagnostics(self):
        details = []
        for i, (p, f) in enumerate(self.children):
            f.flush()
            logfile = Path(f.name)
            details.append(f'process[{i}] pid={p.pid} returncode={p.poll()} cwd={p.args}')
            details.append(f'stdout/stderr[{i}]={logfile.read_text(errors="replace")[-2500:]}')
        for i, base in enumerate(self.bases):
            p = base / 'logs' / 'server.jsonl'
            if p.exists():
                details.append(f'jsonlog[{i}]={p.read_text(errors="replace")[-1800:]}')
        return '\n'.join(details)

    def start(self, i, fault=None):
        base = self.bases[i]
        env = os.environ.copy()
        env['PYTHONPATH'] = str(base)
        env.pop('BANKING_TEST_CRASH_POINT', None)
        if fault:
            env['BANKING_TEST_CRASH_POINT'] = fault
        log = (base / f'process-{len(self.children)}.out').open('w', encoding='utf-8')
        p = subprocess.Popen([sys.executable, '-u', '-m', 'server.cluster', '--config', 'config/cluster.env'],
                             cwd=base, env=env, stdout=log, stderr=subprocess.STDOUT)
        self.children.append((p, log))
        return p

    def wait_for(self, predicate, *, timeout=8, name='condition', may_exit=()):
        deadline = time.monotonic() + timeout
        last_error = None
        while time.monotonic() < deadline:
            # Fail fast instead of silently spinning when a listener child dies.
            for p, _ in self.children:
                if p.poll() is not None and p not in may_exit:
                    self.fail(f'{name}: child exited prematurely rc={p.returncode}\n{self.diagnostics()}')
            try:
                answer = predicate()
                if answer:
                    return answer
            except (OSError, ConnectionError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_error = repr(exc)
            time.sleep(0.05)
        self.fail(f'{name}: deadline {timeout}s, last_error={last_error}\n{self.diagnostics()}')

    def listener_open(self, i):
        try:
            with socket.create_connection(('127.0.0.1', self.ports[2*i]), timeout=0.15):
                return True
        except OSError:
            return False

    def status(self, i):
        return wire_call('127.0.0.1', self.ports[2*i], {'kind': 'cluster_status'}, 0.8)

    def call(self, i, message, timeout=2):
        return wire_call('127.0.0.1', self.ports[2*i], message, timeout)

    def db(self, i):
        return ledger(self.bases[i] / 'data' / 'bank.db')

    def cluster(self, primary_fault=None, backup_fault=None):
        self.b = self.start(1, backup_fault)
        self.wait_for(lambda: self.listener_open(1), name='B TCP listener')
        self.assertEqual(self.status(1)['bootstrap'], 'BOOTSTRAPPING')
        self.assertEqual(self.db(1)['ready'], 0)
        self.a = self.start(0, primary_fault)
        self.wait_for(lambda: self.listener_open(0), name='A TCP listener')
        self.wait_for(lambda: self.status(0)['bootstrap'] == 'READY' and
                      self.status(1)['bootstrap'] == 'READY', name='both cluster READY')
        self.assertEqual(self.db(1)['ready'], 1)

    def send_with_possible_crash(self):
        try:
            return self.call(0, REQUEST)
        except (OSError, ConnectionError, TimeoutError):
            return None

    def wait_dead(self, process):
        self.wait_for(lambda: process.poll() is not None, timeout=4,
                      name=f'SIGKILL pid {process.pid}', may_exit=(process,))
        self.assertEqual(process.returncode, -signal.SIGKILL)

    def promote_backup(self):
        self.wait_for(lambda: self.status(1)['role'] == 'PRIMARY', timeout=7,
                      name='Backup promotion', may_exit=(self.a,))
        self.assertEqual(self.db(1)['promoted'], 1)
        self.assertEqual(self.status(1)['bootstrap'], 'READY')

    def check_replay_after_failover(self, *, primary_balance, backup_balance):
        self.assertEqual(self.db(0)['balance'], primary_balance)
        self.assertEqual(self.db(1)['balance'], backup_balance)
        self.promote_backup()
        response = self.call(1, REQUEST)
        self.assertEqual(response['status'], 'success')
        self.assertEqual(response['balance'], 600)
        self.assertEqual(response['replayed'], backup_balance == 600)
        self.assertEqual(self.db(1)['balance'], 600)
        self.assertEqual(len(self.db(1)['ops']), 1)

    def test_01_crash_before_replication(self):
        self.cluster(primary_fault='before_replication')
        self.assertIsNone(self.send_with_possible_crash())
        self.wait_dead(self.a)
        self.assertEqual(self.db(1)['ops'], [])
        self.check_replay_after_failover(primary_balance=500, backup_balance=500)

    def test_02_crash_during_replication_before_backup_durable(self):
        self.cluster(backup_fault='backup_before_durable')
        reply = self.send_with_possible_crash()
        self.wait_dead(self.b)
        self.assertNotEqual((reply or {}).get('status'), 'success')
        self.assertEqual(self.db(0)['balance'], 500)
        self.assertEqual(self.db(1)['balance'], 500)
        self.assertEqual(self.db(0)['ops'], [])
        self.assertEqual(self.db(1)['ops'], [])
        self.assertEqual(self.status(0)['healthy'], False)  # safely fails closed

    def test_03_crash_after_backup_durable_before_ack(self):
        self.cluster(backup_fault='backup_after_durable_before_ack')
        reply = self.send_with_possible_crash()
        self.wait_dead(self.b)
        self.assertNotEqual((reply or {}).get('status'), 'success')
        self.assertEqual(self.db(0)['balance'], 500)
        self.assertEqual(self.db(0)['ops'], [])
        self.assertEqual(self.db(1)['balance'], 600)
        self.assertEqual(len(self.db(1)['ops']), 1)
        self.assertFalse(self.status(0)['healthy'])

    def test_04_crash_before_primary_commit(self):
        self.cluster(primary_fault='before_primary_commit')
        self.assertIsNone(self.send_with_possible_crash())
        self.wait_dead(self.a)
        self.check_replay_after_failover(primary_balance=500, backup_balance=600)

    def test_05_crash_after_backup_ack_before_primary_commit(self):
        self.cluster(primary_fault='after_backup_ack_before_primary_commit')
        self.assertIsNone(self.send_with_possible_crash())
        self.wait_dead(self.a)
        self.check_replay_after_failover(primary_balance=500, backup_balance=600)

    def test_06_crash_after_primary_commit(self):
        self.cluster(primary_fault='after_primary_commit')
        self.assertIsNone(self.send_with_possible_crash())
        self.wait_dead(self.a)
        self.check_replay_after_failover(primary_balance=600, backup_balance=600)

    def test_07_crash_before_client_response(self):
        self.cluster(primary_fault='before_client_response')
        self.assertIsNone(self.send_with_possible_crash())
        self.wait_dead(self.a)
        self.check_replay_after_failover(primary_balance=600, backup_balance=600)

    def test_08_retry_after_lost_response_without_process_crash(self):
        self.cluster()
        # Simulate the client losing the response by closing the TCP socket
        # immediately after sending; confirm the durable database outcome.
        with socket.create_connection(('127.0.0.1', self.ports[0]), timeout=2) as s:
            s.sendall((json.dumps(REQUEST) + '\n').encode())
            s.shutdown(socket.SHUT_RDWR)
        self.wait_for(lambda: len(self.db(1)['ops']) == 1 and len(self.db(0)['ops']) == 1,
                      name='both databases durable')
        replay = self.call(0, REQUEST)
        self.assertEqual((replay['status'], replay['balance'], replay['replayed']), ('success', 600, True))
        self.assertEqual(self.db(0)['balance'], 600)
        self.assertEqual(self.db(1)['balance'], 600)

    def test_09_duplicate_request_id(self):
        self.cluster()
        self.assertEqual(self.call(0, REQUEST)['balance'], 600)
        replay = self.call(0, REQUEST)
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['balance'], 600)
        self.assertEqual(len(self.db(0)['ops']), 1)
        self.assertEqual(len(self.db(1)['ops']), 1)

    def test_10_same_request_id_different_payload(self):
        self.cluster()
        self.assertEqual(self.call(0, REQUEST)['status'], 'success')
        wrong = dict(REQUEST, amount=101)
        reply = self.call(0, wrong)
        self.assertEqual(reply['status'], 'error')
        self.assertEqual(reply['error']['code'], 'REQUEST_ID_CONFLICT')
        self.assertEqual(self.db(0)['balance'], 600)
        self.assertEqual(self.db(1)['balance'], 600)
        self.assertEqual(len(self.db(0)['ops']), 1)
        self.assertEqual(len(self.db(1)['ops']), 1)

    def test_11_backup_ack_lost_after_durable(self):
        self.cluster(backup_fault='backup_drop_ack_after_durable')
        reply = self.send_with_possible_crash()
        self.assertNotEqual((reply or {}).get('status'), 'success')
        self.assertEqual(self.db(0)['balance'], 500)
        self.assertEqual(self.db(1)['balance'], 600)
        self.assertFalse(self.status(0)['healthy'])
        # Still-running B promotes because A cannot continue heartbeat after fail-closed.
        self.promote_backup()
        response = self.call(1, REQUEST)
        self.assertTrue(response['replayed'])
        self.assertEqual(response['balance'], 600)
        self.assertEqual(len(self.db(1)['ops']), 1)

    def test_12_healthy_replicas_same_durable_business_history(self):
        self.cluster()
        first = self.call(0, REQUEST)
        self.assertEqual(first['status'], 'success')
        second = self.call(0, dict(REQUEST, request_id='step3-withdraw', action='withdraw', amount=40))
        self.assertEqual(second['balance'], 560)
        a, b = self.db(0), self.db(1)
        self.assertEqual(a['balance'], b['balance'])
        self.assertEqual(a['ops'], b['ops'])  # semantic durable history; timestamps may differ
        self.assertEqual((a['balance'], len(a['ops'])), (560, 2))

    def test_13_failed_replication_never_returns_success_or_negative_balance(self):
        self.cluster(backup_fault='backup_before_durable')
        reply = self.send_with_possible_crash()
        self.wait_dead(self.b)
        self.assertNotEqual((reply or {}).get('status'), 'success')
        reply2 = self.call(0, dict(REQUEST, request_id='second-request'))
        self.assertEqual(reply2['status'], 'error')
        self.assertEqual(self.db(0)['balance'], 500)
        self.assertEqual(self.db(1)['balance'], 500)

    def test_14_bootstrap_ready_is_separate_from_listener(self):
        self.b = self.start(1)
        self.wait_for(lambda: self.listener_open(1), name='Backup listener')
        self.assertEqual(self.status(1)['bootstrap'], 'BOOTSTRAPPING')
        self.assertEqual(self.db(1)['ready'], 0)
        time.sleep(1.4)
        self.assertEqual(self.status(1)['role'], 'BACKUP')
        self.a = self.start(0)
        self.wait_for(lambda: self.status(0)['bootstrap'] == 'READY' and
                      self.status(1)['bootstrap'] == 'READY', name='bootstrap completes')

    def test_15_bootstrap_ack_lost_then_same_snapshot_retry(self):
        self.cluster(backup_fault='bootstrap_drop_ack_once')
        self.assertEqual(self.db(0)['balance'], 500)
        self.assertEqual(self.db(1)['balance'], 500)
        evidence = (self.bases[1] / 'logs/server.jsonl').read_text()
        self.assertIn('TEST_BOOTSTRAP_ACK_DROPPED', evidence)
        self.assertIn('BOOTSTRAP_ACK_REPLAYED', evidence)
        reply = self.call(0, REQUEST)
        self.assertEqual(reply['status'], 'success')
        self.assertEqual(self.db(0)['ops'], self.db(1)['ops'])

    def test_16_fail_fast_on_child_startup_error(self):
        # Intentionally use bad config in one isolated node to demonstrate
        # early exit diagnostics; the harness must fail immediately, not sleep 8s.
        bad = self.bases[1] / 'config' / 'cluster.env'
        bad.write_text('CLUSTER_ROLE=not-a-role\n')
        p = self.start(1)
        begin = time.monotonic()
        with self.assertRaises(AssertionError) as caught:
            self.wait_for(lambda: self.listener_open(1), timeout=4, name='expected startup failure')
        self.assertLess(time.monotonic() - begin, 3)
        self.assertIsNotNone(p.poll())
        self.assertIn('child exited prematurely', str(caught.exception))
        self.assertIn('Traceback', str(caught.exception))


if __name__ == '__main__':
    unittest.main(verbosity=2)
