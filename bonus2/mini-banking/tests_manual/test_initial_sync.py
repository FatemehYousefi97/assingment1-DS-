"""Isolated 2-process initial-sync acceptance test. No production database touched."""
import os, sys, shutil, socket, subprocess, tempfile, time, sqlite3, uuid, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PYTHON=sys.executable

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0)); return s.getsockname()[1]

def wait(fn, seconds=6):
    stop=time.monotonic()+seconds
    while time.monotonic()<stop:
        try:
            result=fn()
            if result: return result
        except (OSError, ConnectionError): pass
        time.sleep(.1)
    raise AssertionError('Timed out waiting for condition')

def main():
    sys.path.insert(0,str(ROOT))
    from server.cluster import wire_call
    from server.database import initialize_database
    from server.settings import load_server_settings
    from server.banking_service import process_banking_request
    from server.protocol import parse_request
    ports=[port() for _ in range(4)]
    work=Path(tempfile.mkdtemp(prefix='step2-acceptance-'))
    children=[]
    try:
        from server.settings import ServerSettings
        for i,role in enumerate(('PRIMARY','BACKUP')):
            base=work/str(i); base.mkdir()
            for component in ('server','client','scripts'):
                shutil.copytree(ROOT/component,base/component,ignore=shutil.ignore_patterns('__pycache__'))
            for name in ('config','logs','data'): (base/name).mkdir()
            (base/'config/server.env').write_text(f'SERVER_HOST=127.0.0.1\nSERVER_PORT={ports[2*i]}\nMAX_CLIENTS=8\nDB_PATH=data/bank.db\nLOG_PATH=logs/server.jsonl\nSOCKET_TIMEOUT_SECONDS=3\nDB_BUSY_TIMEOUT_MS=5000\nMAX_REQUEST_BYTES=4096\n')
            (base/'config/cluster.env').write_text(f'NODE_ID={chr(65+i)}\nCLUSTER_ROLE={role}\nCLIENT_HOST=127.0.0.1\nCLIENT_PORT={ports[2*i]}\nPEER_HOST=127.0.0.1\nPEER_PORT={ports[2*i+1]}\nOTHER_HOST=127.0.0.1\nOTHER_PEER_PORT={ports[3-2*i]}\nCLUSTER_SECRET=TEST_ONLY_SECURE_KEY_123456789999\nHEARTBEAT_INTERVAL=0.15\nFAILURE_TIMEOUT=1.2\nREPLICATION_TIMEOUT=2\nRECONNECT_TIMEOUT=0.1\n')
            # Seed via isolated subprocess because settings resolves project root from CWD.
            initialize_database(ServerSettings('127.0.0.1',ports[2*i],8,base/'data/bank.db',base/'logs/server.jsonl',3,5000,4096))
        a_db=work/'0/data/bank.db'; b_db=work/'1/data/bank.db'
        with sqlite3.connect(a_db) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('UPDATE accounts SET balance_units=600 WHERE account_id="A1002"')
            db.execute('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?)', ('before-cluster-100','A1002','deposit',100,'success',500,600,None,'2026-10-20T00:00:00Z'))
        assert sqlite3.connect(b_db).execute('SELECT balance_units FROM accounts WHERE account_id="A1002"').fetchone()[0]==500
        print('PASS: Primary=600 Backup=500 before synchronization',flush=True)
        def start(i):
            base=work/str(i)
            log=(base/'node.out').open('w')
            p=subprocess.Popen([PYTHON,'-m','server.cluster','--config','config/cluster.env'],cwd=base,env=dict(os.environ),stdout=log,stderr=subprocess.STDOUT)
            children.append((p,log))
            return p
        def status(i): return wire_call('127.0.0.1',ports[2*i],{'kind':'cluster_status'},1)
        def query(i,data): return wire_call('127.0.0.1',ports[2*i],data,1)
        b=start(1)
        wait(lambda:status(1)['bootstrap']=='BOOTSTRAPPING')
        time.sleep(1.5)
        assert status(1)['role']=='BACKUP'
        print('PASS: Promotion forbidden before bootstrap READY',flush=True)
        a=start(0)
        wait(lambda:status(0)['bootstrap']=='READY' and status(1)['bootstrap']=='READY')
        assert query(0,{'request_id':'balance-before','action':'balance','account':'A1002'})['balance']==600
        with sqlite3.connect(b_db) as db:
            assert db.execute('SELECT balance_units FROM accounts WHERE account_id="A1002"').fetchone()[0]==600
            assert db.execute('SELECT COUNT(*) FROM operations WHERE request_id="before-cluster-100"').fetchone()[0]==1
            assert db.execute('SELECT ready FROM cluster_bootstrap').fetchone()[0]==1
        print('PASS: Initial sync copied balance=600 and durable request history',flush=True)
        a.kill();a.wait(timeout=3)
        wait(lambda:status(1)['role']=='PRIMARY',seconds=5)
        assert query(1,{'request_id':'balance-after','action':'balance','account':'A1002'})['balance']==600
        rep=query(1,{'request_id':'before-cluster-100','action':'deposit','account':'A1002','amount':100})
        assert rep['balance']==600 and rep['replayed'] is True
        assert query(1,{'request_id':'balance-final','action':'balance','account':'A1002'})['balance']==600
        print('PASS: Forced SIGKILL / automatic promotion / balance=600 / retry not 700',flush=True)
        # Attempt return of old A: B is now PRIMARY, must fence A.
        again=start(0)
        wait(lambda:again.poll() is not None,seconds=5)
        assert again.returncode != 0
        print('PASS: Old Primary fenced after promotion',flush=True)
        # Restart promoted B and ensure durable promotion marker persists.
        b.kill();b.wait(timeout=3)
        brestart=start(1)
        wait(lambda:status(1)['role']=='PRIMARY')
        assert query(1,{'request_id':'balance-restart','action':'balance','account':'A1002'})['balance']==600
        print('PASS: Restart of promoted Backup preserves balance',flush=True)
        print('RESULT: PASS',flush=True)
    finally:
        for p,log in children:
            if p.poll() is None:
                p.kill()
                try:p.wait(timeout=3)
                except subprocess.TimeoutExpired: pass
            log.close()
        shutil.rmtree(work,ignore_errors=True)

if __name__=='__main__': main()
