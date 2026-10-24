"""Read-only bonus2 database audit. Compare digests on A/B after quiescence."""
import hashlib
import json
import sqlite3
from server.settings import load_server_settings


def main():
    settings = load_server_settings()
    # SQLite URI mode=ro: no accidental creation or mutation.
    uri = f'file:{settings.db_path}?mode=ro'
    db = sqlite3.connect(uri, uri=True)
    try:
        check = db.execute('PRAGMA integrity_check').fetchone()[0]
        balances = db.execute('SELECT account_id,balance_units FROM accounts ORDER BY account_id').fetchall()
        rows = db.execute('SELECT request_id,account_id,action,amount_units,status,balance_before,balance_after,error_code FROM operations ORDER BY request_id').fetchall()
        state = db.execute('SELECT promoted FROM cluster_state WHERE id=1').fetchone()[0]
        payload = json.dumps({'accounts': balances, 'operations': rows}, separators=(',', ':'), ensure_ascii=False).encode()
        print('DATABASE:', settings.db_path)
        print('SQLITE_INTEGRITY:', check)
        print('PROMOTED:', state)
        print('BALANCES:', dict(balances))
        print('OPERATIONS:', len(rows))
        print('BUSINESS_DIGEST:', hashlib.sha256(payload).hexdigest())
        if check != 'ok':
            raise SystemExit(1)
    finally:
        db.close()


if __name__ == '__main__':
    main()
