"""Bonus 2: conservative two-node network-partition safety mode.

Both nodes remain running during a partition. No node can independently
promote itself: the original primary rejects writes if backup replication is
unavailable, and the backup never writes. Once connectivity returns, the
primary reconciles from the authoritative backup-first durable ledger before
accepting any further requests. This deliberately sacrifices availability.

This is NOT majority consensus, leasing or arbitrary network-fault tolerance.
It assumes no external writers, honest trusted peer, crash-stop processes and
single normal primary. Use separately from server.cluster (Bonus 1 mode).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

from server.banking_service import process_banking_request
from server.cluster import Cluster, ClusterConfig, receive, send
from server.database import SCHEMA_VERSION, database_connection
from server.protocol import parse_request

MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


class PartitionSafeCluster(Cluster):
    """Fail-closed on uncertain reachability; never promote on timeout."""

    def __init__(self, config: ClusterConfig):
        super().__init__(config)
        if self.role == 'PRIMARY' and self.c.role == 'BACKUP':
            # A previously promoted Bonus 1 node must never silently enter
            # this mode on an old production dataset.
            raise RuntimeError('Promoted Bonus 1 database cannot enter partition-safe mode')
        self._partition_reported = False
        self._recover_reported = False

    def status(self):
        result = super().status()
        result.update({'mode': 'PARTITION_SAFE',
                       'writable': self.role == 'PRIMARY' and self.healthy and self.bootstrap == 'READY'})
        return result

    def peer_handler(self, s):
        # Implementation intentionally mirrors the Bonus 1 protocol without
        # changing its tested server.cluster module.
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
                    if kind == 'partition_snapshot':
                        send(s, self.export_backup_snapshot())
                    elif kind == 'install_snapshot':
                        result = self.install_snapshot(m)
                        if (os.environ.get('BANKING_TEST_CRASH_POINT') == 'bootstrap_drop_ack_once'
                                and result.get('status') == 'success'
                                and not self._test_bootstrap_ack_dropped):
                            self._test_bootstrap_ack_dropped = True
                            self.log('TEST_BOOTSTRAP_ACK_DROPPED', digest=result.get('digest'))
                            return
                        send(s, result)
                    elif kind == 'heartbeat':
                        self.last_heartbeat = time.monotonic()
                        self.seen_primary = True
                        self.failure_reason = None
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
                            self.log('TEST_REPLICATION_ACK_DROPPED', request_id=request.request_id)
                            return
                        send(s, {'status': 'success', 'result': result})
                    else:
                        send(s, {'status': 'error', 'code': 'UNKNOWN_MESSAGE'})
            except Exception as exc:
                self.log('peer_error', exception_type=type(exc).__name__)
                try:
                    send(s, {'status': 'error', 'code': 'PEER_ERROR'})
                except OSError:
                    pass

    def export_backup_snapshot(self):
        """Export only a READY BACKUP, under the same lock as all writes."""
        if self.role != 'BACKUP' or self.bootstrap != 'READY':
            return {'status': 'error', 'code': 'BOOTSTRAP_NOT_READY'}
        with tempfile.TemporaryDirectory(prefix='b2-backup-snapshot-') as folder:
            target_path = Path(folder) / 'snapshot.sqlite'
            with database_connection(self.settings) as source:
                target = sqlite3.connect(target_path)
                try:
                    source.backup(target)
                finally:
                    target.close()
            data = target_path.read_bytes()
        if len(data) > MAX_SNAPSHOT_BYTES:
            return {'status': 'error', 'code': 'SNAPSHOT_TOO_LARGE'}
        return {'status': 'success', 'bootstrap': 'READY',
                'digest': hashlib.sha256(data).hexdigest(),
                'snapshot': base64.b64encode(data).decode('ascii')}

    def reconcile_from_backup(self):
        """Only backup-first supersets may replace the primary's business rows.

        For every previously committed A request, the B result MUST agree.
        Additional B-only requests are safe: they are ACK-uncertain replication
        that completed at the backup before A could commit/respond.
        """
        if self.c.role != 'PRIMARY':
            raise RuntimeError('Only original primary may reconcile')
        with self.lock:
            self.healthy = False
            answer = self.peer_rpc({'kind': 'partition_snapshot'})
            if answer.get('status') != 'success' or answer.get('bootstrap') != 'READY':
                raise RuntimeError('Backup not READY for reconciliation')
            encoded = answer.get('snapshot')
            if not isinstance(encoded, str) or len(encoded) > (MAX_SNAPSHOT_BYTES * 4 // 3 + 8):
                raise ValueError('Invalid snapshot size')
            content = base64.b64decode(encoded, validate=True)
            if len(content) > MAX_SNAPSHOT_BYTES or hashlib.sha256(content).hexdigest() != answer.get('digest'):
                raise ValueError('Snapshot digest mismatch')
            with tempfile.TemporaryDirectory(prefix='b2-reconcile-') as folder:
                candidate = Path(folder) / 'candidate.sqlite'
                candidate.write_bytes(content)
                staged = sqlite3.connect(f'file:{candidate}?mode=ro', uri=True)
                staged.row_factory = sqlite3.Row
                try:
                    if staged.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                        raise ValueError('Invalid SQLite snapshot')
                    if staged.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
                        raise ValueError('Schema version mismatch')
                    expected = {
                        'accounts': ['account_id', 'balance_units', 'created_at', 'updated_at'],
                        'operations': ['request_id', 'account_id', 'action', 'amount_units', 'status',
                                       'balance_before', 'balance_after', 'error_code', 'created_at'],
                    }
                    for table, columns in expected.items():
                        actual = [r['name'] for r in staged.execute(f'PRAGMA table_info({table})')]
                        if actual != columns:
                            raise ValueError('Invalid snapshot table: ' + table)
                    accounts = [tuple(r) for r in staged.execute('SELECT * FROM accounts ORDER BY account_id')]
                    operations = [tuple(r) for r in staged.execute('SELECT * FROM operations ORDER BY request_id')]
                finally:
                    staged.close()
            if not accounts or any(not isinstance(r[1], int) or r[1] < 0 for r in accounts):
                raise ValueError('Invalid snapshot balances')
            ids = {row[0] for row in accounts}
            if len(ids) != len(accounts):
                raise ValueError('Duplicate account')
            new_ops = {}
            for op in operations:
                rid, aid, action, amount, status, before, after, error, created = op
                if not rid or rid in new_ops or not isinstance(amount, int) or amount <= 0 or action not in ('deposit', 'withdraw'):
                    raise ValueError('Invalid snapshot operation')
                if status == 'success':
                    if aid not in ids or before is None or after is None or before < 0 or after < 0 or after != before + (amount if action == 'deposit' else -amount) or error is not None:
                        raise ValueError('Invalid successful operation')
                elif status == 'error':
                    if not error or after is not None:
                        raise ValueError('Invalid failed operation')
                else:
                    raise ValueError('Invalid operation result')
                new_ops[rid] = tuple(op[1:8])
            with database_connection(self.settings) as db:
                db.execute('BEGIN IMMEDIATE')
                try:
                    prior_accounts = {row[0]: row[1] for row in db.execute('SELECT account_id,balance_units FROM accounts')}
                    new_accounts = {row[0]: row[1] for row in accounts}
                    if prior_accounts.keys() != new_accounts.keys():
                        raise ValueError('Account set mismatch')
                    old_ops = {r[0]: tuple(r[1:8]) for r in db.execute('SELECT request_id,account_id,action,amount_units,status,balance_before,balance_after,error_code FROM operations')}
                    if any(new_ops.get(rid) != value for rid, value in old_ops.items()):
                        raise ValueError('CONFLICTING_HISTORY')
                    expected_balances = dict(prior_accounts)
                    for op in operations:
                        rid, aid, action, amount, status, *_ = op
                        if rid not in old_ops and status == 'success':
                            expected_balances[aid] += amount if action == 'deposit' else -amount
                    if any(expected_balances[aid] != balance for aid, balance in new_accounts.items()):
                        raise ValueError('UNEXPECTED_BALANCE_CHANGE')
                    # Atomic replacement, retaining local cluster metadata and
                    # never resetting the promotion marker or durable request IDs.
                    db.execute('DELETE FROM operations')
                    db.execute('DELETE FROM accounts')
                    db.executemany('INSERT INTO accounts VALUES (?,?,?,?)', accounts)
                    db.executemany('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)', operations)
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
            self.bootstrap = 'READY'
            self.failure_reason = None
            self.healthy = True
            self._partition_reported = False
            self.log('PARTITION_RECOVERED', snapshot_digest=answer['digest'], records=len(operations))

    def heartbeat_loop(self):
        while not self.stop.is_set():
            if self.role == 'PRIMARY' and self.c.role == 'PRIMARY':
                if self.healthy:
                    try:
                        reply = self.peer_rpc({'kind': 'heartbeat'})
                        if (reply.get('status') != 'success' or reply.get('role') != 'BACKUP'
                                or reply.get('bootstrap') != 'READY'):
                            raise RuntimeError('Peer no longer READY BACKUP')
                    except Exception as exc:
                        with self.lock:
                            self.healthy = False
                            self.failure_reason = 'PARTITION_UNCERTAIN'
                        if not self._partition_reported:
                            self.log('PARTITION_DETECTED', exception_type=type(exc).__name__)
                            self._partition_reported = True
                else:
                    try:
                        self.reconcile_from_backup()
                    except Exception as exc:
                        if not self._recover_reported:
                            self.log('RECONCILIATION_BLOCKED', exception_type=type(exc).__name__)
                            self._recover_reported = True
                    else:
                        self._recover_reported = False
            elif self.role == 'BACKUP' and self.seen_primary:
                if (self.bootstrap == 'READY' and
                        time.monotonic() - self.last_heartbeat > self.c.failure_timeout):
                    # Never treat a timeout as proof of a crash.
                    if not self._partition_reported:
                        self.log('PARTITION_BACKUP_READ_ONLY')
                        self._partition_reported = True
                    self.failure_reason = 'PRIMARY_UNREACHABLE_NO_PROMOTION'
                elif self._partition_reported:
                    self.log('PARTITION_BACKUP_RECONNECTED')
                    self._partition_reported = False
                    self.failure_reason = None
            self.stop.wait(self.c.heartbeat)

    def run(self):
        # On startup, do not overwrite a READY backup with stale A state.
        # A fresh B bootstraps as in Bonus1; a live READY B is source of truth.
        if self.c.role == 'PRIMARY':
            response = self.peer_rpc({'kind': 'status'})
            if response.get('role') != 'BACKUP' or response.get('mode') != 'PARTITION_SAFE':
                raise RuntimeError('Peer is not partition-safe BACKUP; refusing start')
            ready_backup = response.get('bootstrap') == 'READY'
        else:
            ready_backup = False
        threading.Thread(target=self.listener, args=(self.c.peer_host, self.c.peer_port, True), daemon=True).start()
        threading.Thread(target=self.listener, args=(self.c.client_host, self.c.client_port, False), daemon=True).start()
        if self.c.role == 'PRIMARY':
            try:
                if ready_backup:
                    self.reconcile_from_backup()
                else:
                    self.bootstrap_primary()
            except Exception as exc:
                self.healthy = False
                self.failure_reason = 'STARTUP_SYNC_FAILED'
                self.log('STARTUP_SYNC_FAILED', exception_type=type(exc).__name__)
                raise
        self.log('PRIMARY_STARTED' if self.role == 'PRIMARY' else 'BACKUP_STARTED', mode='PARTITION_SAFE')
        self.heartbeat_loop()


def main():
    p = argparse.ArgumentParser(description='Bonus2 conservative network partition safe mode')
    p.add_argument('--config', required=True, type=Path)
    args = p.parse_args()
    node = PartitionSafeCluster(ClusterConfig.load(args.config))
    try:
        node.run()
    except KeyboardInterrupt:
        node.stop.set()


if __name__ == '__main__':
    main()
