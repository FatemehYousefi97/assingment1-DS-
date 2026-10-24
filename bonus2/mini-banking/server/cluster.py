"""Crash-stop primary/backup extension. NOT partition-safe quorum consensus.

Replicate every financial operation durably to backup before applying locally.
A single process-wide lock serializes writes and reads on the primary.
Backup can promote itself upon missing primary heartbeats, under an explicit
crash-stop, reliable-network assumption. No automatic old-primary rejoin.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import tempfile
import json
import os
import signal
import socket
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from server.banking_service import process_banking_request
from server.database import database_connection, SCHEMA_VERSION, INITIAL_ACCOUNTS
from server.logger_config import log_event
from server.protocol import parse_request, ProtocolError, error_response
from server.settings import read_env_file, load_server_settings


def wire_call(host: str, port: int, payload: dict, timeout: float) -> dict:
    data = (json.dumps(payload, separators=(',', ':'), allow_nan=False) + '\n').encode()
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall(data)
        return receive(s)


def receive(s: socket.socket, limit: int = 16 * 1024 * 1024) -> dict:
    chunks = bytearray()
    while len(chunks) <= limit:
        part = s.recv(min(4096, limit + 1 - len(chunks)))
        if not part:
            raise ConnectionError('Incomplete TCP frame')
        before, sep, _ = part.partition(b'\n')
        chunks.extend(before)
        if sep:
            result = json.loads(chunks.decode())
            if not isinstance(result, dict):
                raise ValueError('Expected JSON object')
            return result
    raise ValueError('Frame too large')


def send(s: socket.socket, payload: dict) -> None:
    s.sendall((json.dumps(payload, separators=(',', ':'), allow_nan=False) + '\n').encode())


@dataclass(frozen=True)
class ClusterConfig:
    node: str
    role: str
    client_host: str
    client_port: int
    peer_host: str
    peer_port: int
    other_host: str
    other_port: int
    secret: str
    heartbeat: float
    failure_timeout: float
    replication_timeout: float
    reconnect: float

    @classmethod
    def load(cls, path: Path) -> 'ClusterConfig':
        v = read_env_file(path)
        def f(k, default, lo, hi):
            n = float(v.get(k, default))
            if not lo <= n <= hi:
                raise ValueError(f'{k} out of range')
            return n
        role = v['CLUSTER_ROLE'].upper()
        if role not in ('PRIMARY', 'BACKUP'):
            raise ValueError('CLUSTER_ROLE invalid')
        secret = v['CLUSTER_SECRET']
        if len(secret) < 24:
            raise ValueError('CLUSTER_SECRET must contain at least 24 characters')
        return cls(v['NODE_ID'], role, v.get('CLIENT_HOST', '0.0.0.0'), int(v.get('CLIENT_PORT', 5000)),
                   v.get('PEER_HOST', '0.0.0.0'), int(v.get('PEER_PORT', 5001)),
                   v['OTHER_HOST'], int(v['OTHER_PEER_PORT']), secret,
                   f('HEARTBEAT_INTERVAL', '0.3', .05, 20),
                   f('FAILURE_TIMEOUT', '2.5', .3, 120),
                   f('REPLICATION_TIMEOUT', '1.2', .1, 120),
                   f('RECONNECT_TIMEOUT', '0.25', .05, 30))


class Cluster:
    def __init__(self, c: ClusterConfig):
        self.c = c
        self.settings = load_server_settings()
        self.role = 'BACKUP' if c.role == 'BACKUP' else 'PRIMARY'
        self.started = threading.Event()
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.last_heartbeat = time.monotonic()
        self.seen_primary = False
        self._test_bootstrap_ack_dropped = False
        self.healthy = c.role == 'BACKUP'
        self.bootstrap = 'BOOTSTRAPPING'
        self.failure_reason = None
        self.permits = threading.BoundedSemaphore(self.settings.max_clients)
        with database_connection(self.settings) as db:
            db.execute('CREATE TABLE IF NOT EXISTS cluster_state (id INTEGER PRIMARY KEY CHECK(id=1), promoted INTEGER NOT NULL)')
            db.execute('INSERT OR IGNORE INTO cluster_state(id,promoted) VALUES(1,0)')
            db.execute('CREATE TABLE IF NOT EXISTS cluster_bootstrap (id INTEGER PRIMARY KEY CHECK(id=1), ready INTEGER NOT NULL DEFAULT 0, digest TEXT)')
            db.execute('INSERT OR IGNORE INTO cluster_bootstrap(id,ready,digest) VALUES(1,0,NULL)')
            promoted = db.execute('SELECT promoted FROM cluster_state WHERE id=1').fetchone()[0]
            previously_ready = db.execute('SELECT ready FROM cluster_bootstrap WHERE id=1').fetchone()[0]
        if c.role == 'PRIMARY' and promoted:
            raise RuntimeError('Previously promoted data cannot start as old primary')
        if c.role == 'BACKUP' and promoted:
            self.role = 'PRIMARY'
            self.seen_primary = True
            self.healthy = True
            self.bootstrap = 'READY'
        elif c.role == 'BACKUP':
            # A rebooted backup must receive a fresh live-primary synchronization
            # before it may promote. This never clears its durable financial data.
            with database_connection(self.settings) as db:
                db.execute('UPDATE cluster_bootstrap SET ready=0 WHERE id=1')
            self.healthy = True
        else:
            self.healthy = False

    def log(self, event, **meta):
        log_event(self.settings.log_path, event, max_bytes=self.settings.log_max_bytes,
                  backup_count=self.settings.log_backup_count, node_id=self.c.node, role=self.role, **meta)

    def status(self):
        return {'status': 'success', 'node': self.c.node, 'role': self.role, 'healthy': self.healthy,
                'failure_reason': self.failure_reason, 'bootstrap': self.bootstrap}

    def peer_handler(self, s):
        with s:
            s.settimeout(self.c.replication_timeout + 1)
            try:
                m = receive(s)
                if m.get('secret') != self.c.secret:
                    send(s, {'status': 'error', 'code': 'FORBIDDEN'})
                    return
                kind = m.get('kind')
                if kind == 'status':
                    send(s, self.status())
                    return
                if self.role != 'BACKUP':
                    send(s, {'status': 'error', 'code': 'NOT_BACKUP', 'role': self.role})
                    return
                with self.lock:
                    if kind == 'install_snapshot':
                        result = self.install_snapshot(m)
                        if (os.environ.get('BANKING_TEST_CRASH_POINT') == 'bootstrap_drop_ack_once'
                                and result.get('status') == 'success'
                                and not self._test_bootstrap_ack_dropped):
                            # Test-only simulation: durable bootstrap installation completed,
                            # but ACK is lost. Primary must retry the identical snapshot.
                            self._test_bootstrap_ack_dropped = True
                            self.log('TEST_BOOTSTRAP_ACK_DROPPED', digest=result.get('digest'))
                            return
                        send(s, result)
                    elif kind == 'heartbeat':
                        self.last_heartbeat = time.monotonic()
                        send(s, {'status': 'success', 'role': self.role, 'bootstrap': self.bootstrap})
                    elif kind == 'replicate':
                        request = parse_request(json.dumps(m['request']).encode())
                        if request.action == 'balance':
                            send(s, {'status': 'error', 'code': 'INVALID_ACTION'})
                            return
                        self.last_heartbeat = time.monotonic()
                        self.seen_primary = True
                        if self.bootstrap != 'READY':
                            send(s, {'status': 'error', 'code': 'BOOTSTRAP_NOT_READY'})
                            return
                        self.fault_point('backup_before_durable')
                        result = process_banking_request(request, self.settings)
                        self.log('REPLICATION_DURABLE', request_id=request.request_id, result=result['status'])
                        self.fault_point('backup_after_durable_before_ack')
                        if os.environ.get('BANKING_TEST_CRASH_POINT') == 'backup_drop_ack_after_durable':
                            # Fault injection only: emulate an ACK lost after durable storage.
                            # Closing the peer socket forces the primary to fail closed.
                            self.log('TEST_REPLICATION_ACK_DROPPED', request_id=request.request_id)
                            return
                        send(s, {'status': 'success', 'result': result})
                    else:
                        send(s, {'status': 'error', 'code': 'UNKNOWN_MESSAGE'})
            except Exception as exc:
                self.log('peer_error', exception_type=type(exc).__name__)
                try: send(s, {'status': 'error', 'code': 'PEER_ERROR'})
                except OSError: pass

    def peer_rpc(self, message):
        return wire_call(self.c.other_host, self.c.other_port,
                         dict(message, secret=self.c.secret), self.c.replication_timeout)

    @staticmethod
    def fault_point(name: str):
        """Test-only process crash; disabled unless explicit fault injection env is set."""
        if os.environ.get('BANKING_TEST_CRASH_POINT') == name:
            os.kill(os.getpid(), signal.SIGKILL)

    def handle_request(self, data: dict):
        if data.get('kind') == 'cluster_status':
            return self.status()
        try:
            req = parse_request(json.dumps(data, allow_nan=False).encode())
        except (ProtocolError, ValueError, TypeError) as exc:
            if isinstance(exc, ProtocolError):
                return error_response(exc.code, str(exc), request_id=exc.request_id)
            return error_response('INVALID_JSON', 'Invalid request')
        with self.lock:
            if self.role != 'PRIMARY':
                return error_response('NOT_PRIMARY', 'Connect to the active primary', req.request_id)
            if not self.healthy or self.bootstrap != 'READY':
                return error_response('SERVER_UNAVAILABLE', 'Replication unavailable; safely refusing requests', req.request_id)
            if req.action == 'balance':
                return process_banking_request(req, self.settings)
            # A promoted backup owns a durable copy and must not replicate to the crashed A.
            if self.c.role == 'BACKUP' and self.role == 'PRIMARY':
                result = process_banking_request(req, self.settings)
                self.log('TRANSACTION_COMMITTED', request_id=req.request_id, result=result['status'])
                return result
            # The backup persists both outcome and deduplication record BEFORE
            # primary applies locally. On uncertain replication outcome, primary
            # is permanently failed closed until an operator reconciles nodes.
            self.fault_point('before_replication')
            self.log('REPLICATION_SENT', request_id=req.request_id)
            try:
                peer_result = self.peer_rpc({'kind': 'replicate', 'request': data})
                if peer_result.get('status') != 'success':
                    raise RuntimeError('Replica refused request')
            except Exception as exc:
                self.healthy = False
                self.failure_reason = 'REPLICATION_UNCERTAIN'
                self.log('REPLICATION_UNCERTAIN', request_id=req.request_id, exception_type=type(exc).__name__)
                return error_response('SERVER_UNAVAILABLE', 'Replication uncertain; retry same ID after failover', req.request_id)
            self.fault_point('after_backup_ack_before_primary_commit')
            self.fault_point('before_primary_commit')
            local = process_banking_request(req, self.settings)
            self.fault_point('after_primary_commit')
            self.fault_point('after_primary_commit_before_response')
            if local != peer_result['result']:
                # A replay can differ in 'replayed' if this was previously
                # committed and the two durable copies remain consistent.
                l = dict(local); r = dict(peer_result['result'])
                l.pop('replayed', None); r.pop('replayed', None)
                if l != r:
                    self.healthy = False
                    self.failure_reason = 'REPLICA_DIVERGENCE'
                    self.log('REPLICA_DIVERGENCE', request_id=req.request_id)
                    return error_response('SERVER_UNAVAILABLE', 'Replica mismatch', req.request_id)
            self.log('TRANSACTION_COMMITTED', request_id=req.request_id, result=local['status'])
            return local

    def bootstrap_primary(self):
        """Freeze this process's requests while SQLite makes a consistent backup.

        Requires exclusive ownership of the initial PRIMARY DB: do not start a
        separate legacy banking server against it during cluster startup.
        """
        with self.lock:
            with database_connection(self.settings) as source:
                with tempfile.TemporaryDirectory(prefix='banking-snapshot-') as folder:
                    snap = Path(folder) / 'snapshot.sqlite'
                    target = sqlite3.connect(snap)
                    try:
                        source.backup(target)
                    finally:
                        target.close()
                    payload = snap.read_bytes()
            digest = hashlib.sha256(payload).hexdigest()
            message = {'kind': 'install_snapshot', 'snapshot': base64.b64encode(payload).decode('ascii'), 'digest': digest}
            # Retry the *same* snapshot after a lost ACK; never take a newer
            # snapshot while the first outcome is uncertain.
            for attempt in range(3):
                try:
                    answer = self.peer_rpc(message)
                    if answer.get('status') == 'success' and answer.get('digest') == digest and answer.get('bootstrap') == 'READY':
                        break
                    raise RuntimeError('Backup rejected bootstrap: ' + str(answer.get('code', 'INVALID_ACK')))
                except (OSError, ConnectionError, TimeoutError):
                    if attempt == 2:
                        raise
                    self.stop.wait(self.c.reconnect)
            else:
                raise RuntimeError('Backup did not durably acknowledge exact snapshot')
            self.bootstrap = 'READY'
            self.healthy = True
            self.log('BOOTSTRAP_READY', digest=digest)

    def install_snapshot(self, msg):
        """Stage and validate first; atomically replace only business tables.

        Retain cluster_state and promotion marker. A crash inside the SQLite
        transaction rolls back; READY is committed with accounts and operations.
        """
        was_ready = self.bootstrap == 'READY'
        if not was_ready:
            self.bootstrap = 'BOOTSTRAPPING'
        try:
            encoded = msg['snapshot']
            if not isinstance(encoded, str) or len(encoded) > 12 * 1024 * 1024:
                raise ValueError('Oversized snapshot')
            content = base64.b64decode(encoded, validate=True)
            digest = hashlib.sha256(content).hexdigest()
            if digest != msg.get('digest'):
                raise ValueError('Snapshot digest mismatch')
            with tempfile.TemporaryDirectory(prefix='banking-verify-') as folder:
                candidate = Path(folder) / 'candidate.sqlite'
                candidate.write_bytes(content)
                staged = sqlite3.connect(f'file:{candidate}?mode=ro', uri=True)
                staged.row_factory = sqlite3.Row
                try:
                    if staged.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                        raise ValueError('Snapshot integrity check failed')
                    if staged.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
                        raise ValueError('Schema version mismatch')
                    expected = {
                        'accounts': ['account_id', 'balance_units', 'created_at', 'updated_at'],
                        'operations': ['request_id', 'account_id', 'action', 'amount_units', 'status', 'balance_before', 'balance_after', 'error_code', 'created_at']}
                    for table, columns in expected.items():
                        if [r['name'] for r in staged.execute(f'PRAGMA table_info({table})')] != columns:
                            raise ValueError('Snapshot table schema mismatch: ' + table)
                    accounts = [tuple(r) for r in staged.execute('SELECT * FROM accounts ORDER BY account_id')]
                    operations = [tuple(r) for r in staged.execute('SELECT * FROM operations ORDER BY request_id')]
                    if not accounts or any(not isinstance(r[1], int) or r[1] < 0 for r in accounts):
                        raise ValueError('Invalid accounts')
                    ids = {r[0] for r in accounts}
                    if len(ids) != len(accounts):
                        raise ValueError('Duplicate account')
                    for op in operations:
                        rid, aid, action, amount, status, before, after, error, created = op
                        if not rid or action not in ('deposit', 'withdraw') or not isinstance(amount, int) or amount <= 0:
                            raise ValueError('Invalid operation history')
                        if status == 'success' and (aid not in ids or before is None or after is None or after != before + (amount if action == 'deposit' else -amount)):
                            raise ValueError('Inconsistent operation history')
                        if status == 'error' and (not error or after is not None):
                            raise ValueError('Invalid error history')
                finally:
                    staged.close()
            # Critical: business rows and READY marker become durable together.
            with database_connection(self.settings) as db:
                db.execute('BEGIN IMMEDIATE')
                try:
                    if db.execute('SELECT promoted FROM cluster_state WHERE id=1').fetchone()[0]:
                        raise ValueError('PROMOTED_BACKUP_PROTECTED')
                    marker = db.execute('SELECT ready,digest FROM cluster_bootstrap WHERE id=1').fetchone()
                    if was_ready or marker['ready']:
                        # A lost ACK can be acknowledged again ONLY if the durable
                        # installation marker AND both current business tables are
                        # exactly equal to the already installed snapshot. A later
                        # successful write changes those rows and fails closed.
                        live_accounts = [tuple(r) for r in db.execute('SELECT * FROM accounts ORDER BY account_id')]
                        live_operations = [tuple(r) for r in db.execute('SELECT * FROM operations ORDER BY request_id')]
                        if (self.bootstrap != 'READY' or marker['ready'] != 1 or
                            marker['digest'] != digest or live_accounts != accounts or
                            live_operations != operations):
                            raise ValueError('ALREADY_READY_STATE_MISMATCH')
                        db.rollback()
                        self.last_heartbeat = time.monotonic()
                        self.seen_primary = True
                        self.failure_reason = None
                        self.log('BOOTSTRAP_ACK_REPLAYED', digest=digest)
                        return {'status': 'success', 'bootstrap': 'READY', 'digest': digest, 'replayed': True}
                    old_ops = {r[0]: tuple(r[1:8]) for r in db.execute('SELECT request_id,account_id,action,amount_units,status,balance_before,balance_after,error_code FROM operations')}
                    new_ops = {r[0]: tuple(r[1:8]) for r in operations}
                    if any(new_ops.get(k) != v for k, v in old_ops.items()):
                        raise ValueError('CONFLICTING_HISTORY')
                    if not old_ops:
                        current = {r[0]: r[1] for r in db.execute('SELECT account_id,balance_units FROM accounts')}
                        if current and current != dict(INITIAL_ACCOUNTS):
                            raise ValueError('NON_SEED_BACKUP_DATA')
                    db.execute('DELETE FROM operations')
                    db.execute('DELETE FROM accounts')
                    db.executemany('INSERT INTO accounts VALUES (?,?,?,?)', accounts)
                    db.executemany('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)', operations)
                    db.execute('UPDATE cluster_bootstrap SET ready=1,digest=? WHERE id=1', (digest,))
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
            self.bootstrap = 'READY'
            self.seen_primary = True
            self.last_heartbeat = time.monotonic()
            self.log('BOOTSTRAP_READY', digest=digest)
            return {'status': 'success', 'bootstrap': 'READY', 'digest': digest}
        except Exception as exc:
            # A rejected retry must never downgrade an already verified READY
            # replica (nor alter its durable marker or financial data).
            if not was_ready:
                self.bootstrap = 'FAILED'
                self.failure_reason = 'BOOTSTRAP_FAILED'
            self.log('BOOTSTRAP_FAILED', exception_type=type(exc).__name__, reason=str(exc)[:100])
            return {'status': 'error', 'code': 'BOOTSTRAP_FAILED'}

    def client_handler(self, s, address):
        started = time.monotonic()
        request_id = None
        action = None
        account = None
        response = None
        with s:
            try:
                s.settimeout(self.settings.socket_timeout_seconds)
                data = receive(s, self.settings.max_request_bytes)
                request_id = data.get('request_id') if isinstance(data.get('request_id'), str) else None
                action = data.get('action')
                account = data.get('account')
                response = self.handle_request(data)
                if data.get('action') in ('deposit', 'withdraw') and self.role == 'PRIMARY':
                    self.fault_point('before_client_response')
                send(s, response)
            except Exception as exc:
                self.log('client_handler_error', exception_type=type(exc).__name__, client_ip=address[0])
                response = error_response('INVALID_REQUEST', 'Malformed or incomplete request')
                try: send(s, response)
                except OSError: pass
            finally:
                self.log('request_finished', request_id=request_id, action=action, account_id=account,
                         client_ip=address[0], result=response.get('status') if response else 'error',
                         latency_ms=round((time.monotonic()-started)*1000, 3))
                self.permits.release()

    def listener(self, host, port, peer):
        with socket.socket() as srv:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((host, port))
            srv.listen(self.settings.max_clients + 8)
            srv.settimeout(.2)
            self.log('listener_started', listener='peer' if peer else 'client', port=srv.getsockname()[1])
            while not self.stop.is_set():
                try: sock, address = srv.accept()
                except socket.timeout: continue
                if not peer and not self.permits.acquire(False):
                    try: send(sock, error_response('SERVER_BUSY', 'Connection limit reached'))
                    except OSError: pass
                    sock.close()
                    continue
                fn = self.peer_handler if peer else (lambda s, addr=address: self.client_handler(s, addr))
                threading.Thread(target=fn, args=(sock,), daemon=True).start()

    def heartbeat_loop(self):
        while not self.stop.is_set():
            if self.role == 'PRIMARY' and self.c.role == 'PRIMARY' and self.healthy:
                try:
                    result = self.peer_rpc({'kind': 'heartbeat'})
                    if result.get('status') != 'success':
                        raise RuntimeError('backup heartbeat refused')
                except Exception as exc:
                    # Fail closed before serving more operations. This is a
                    # crash-stop demo and does not claim partition tolerance.
                    with self.lock:
                        self.healthy = False
                        self.failure_reason = 'BACKUP_HEARTBEAT_FAILED'
                    self.log('BACKUP_UNREACHABLE', exception_type=type(exc).__name__)
            elif self.role == 'BACKUP' and self.seen_primary:
                if self.bootstrap == 'READY' and time.monotonic() - self.last_heartbeat > self.c.failure_timeout:
                    with self.lock:
                        if self.role == 'BACKUP' and self.bootstrap == 'READY' and time.monotonic() - self.last_heartbeat > self.c.failure_timeout:
                            self.log('PRIMARY_FAILURE_DETECTED')
                            with database_connection(self.settings) as db:
                                db.execute('BEGIN IMMEDIATE')
                                db.execute('UPDATE cluster_state SET promoted=1 WHERE id=1')
                                db.commit()
                            self.role = 'PRIMARY'
                            self.healthy = True
                            self.log('BACKUP_PROMOTED')
            self.stop.wait(self.c.heartbeat)

    def run(self):
        if self.c.role == 'PRIMARY':
            # Prevent an old primary from restarting as a writer if the backup
            # already promoted. A starts only if B is reachable and BACKUP.
            result = self.peer_rpc({'kind': 'status'})
            if result.get('role') != 'BACKUP':
                raise RuntimeError('Backup is not BACKUP. Old primary fenced pending manual rejoin.')
        threading.Thread(target=self.listener, args=(self.c.peer_host, self.c.peer_port, True), daemon=True).start()
        threading.Thread(target=self.listener, args=(self.c.client_host, self.c.client_port, False), daemon=True).start()
        if self.c.role == 'PRIMARY':
            try:
                self.bootstrap_primary()
            except Exception as exc:
                self.bootstrap = 'FAILED'
                self.healthy = False
                self.failure_reason = 'BOOTSTRAP_FAILED'
                self.log('BOOTSTRAP_FAILED', exception_type=type(exc).__name__)
                raise
        self.log('PRIMARY_STARTED' if self.role == 'PRIMARY' else 'BACKUP_STARTED')
        self.heartbeat_loop()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', required=True, type=Path)
    args = p.parse_args()
    node = Cluster(ClusterConfig.load(args.config))
    try: node.run()
    except KeyboardInterrupt: node.stop.set()


if __name__ == '__main__':
    main()
