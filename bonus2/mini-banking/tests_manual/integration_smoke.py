import os, sys, shutil, socket, subprocess, tempfile, time, sqlite3, uuid
from pathlib import Path
ROOT=Path('/mnt/data/bonus_work/mini-banking')
src=ROOT
work=Path(tempfile.mkdtemp(prefix='bank-cluster-'))

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0)); return s.getsockname()[1]
ports=[port() for _ in range(4)]
secret='DEMO_LOCAL_ONLY_KEY_CHANGE_IT_1234567'
children=[]
for i, role in enumerate(('PRIMARY','BACKUP')):
    base=work/str(i)
    shutil.copytree(src, base,ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
    (base/'config/server.env').write_text(f'SERVER_HOST=127.0.0.1\nSERVER_PORT={ports[2*i]}\nMAX_CLIENTS=8\nDB_PATH=data/bank.db\nLOG_PATH=logs/server.jsonl\nSOCKET_TIMEOUT_SECONDS=3\nDB_BUSY_TIMEOUT_MS=5000\nMAX_REQUEST_BYTES=4096\n')
    (base/'config/cluster.env').write_text(f'NODE_ID={chr(65+i)}\nCLUSTER_ROLE={role}\nCLIENT_HOST=127.0.0.1\nCLIENT_PORT={ports[2*i]}\nPEER_HOST=127.0.0.1\nPEER_PORT={ports[2*i+1]}\nOTHER_HOST=127.0.0.1\nOTHER_PEER_PORT={ports[3-2*i]}\nCLUSTER_SECRET={secret}\nHEARTBEAT_INTERVAL=0.2\nFAILURE_TIMEOUT=1.5\nREPLICATION_TIMEOUT=1.0\nRECONNECT_TIMEOUT=0.2\n')
    (base/'logs').mkdir(exist_ok=True)
    subprocess.run([sys.executable,'-m','scripts.seed_database'],cwd=base,check=True,capture_output=True)

def start(i):
    base=work/str(i)
    p=subprocess.Popen([sys.executable,'-m','server.cluster','--config','config/cluster.env'],cwd=base,stdout=(base/'stdout.txt').open('w'),stderr=subprocess.STDOUT)
    children.append(p); return p

def ask(i,payload,tries=45):
    from server.cluster import wire_call
    for _ in range(tries):
        try:return wire_call('127.0.0.1',ports[2*i],payload,1.5)
        except OSError:time.sleep(.15)
    raise Exception('not online')

sys.path.insert(0,str(ROOT))
from client.cluster_client import request
b=start(1)
time.sleep(1.5)
a=start(0)
time.sleep(1.5)
print('INITIAL',ask(0,{'kind':'cluster_status'}), ask(1,{'kind':'cluster_status'}),flush=True)
eps=[('127.0.0.1',ports[0]),('127.0.0.1',ports[2])]
print('DEPOSIT',request(eps,{'request_id':'test-123','action':'deposit','account':'A1001','amount':50}),flush=True)
print('DUPLICATE',request(eps,{'request_id':'test-123','action':'deposit','account':'A1001','amount':50}),flush=True)
print('CONFLICT',request(eps,{'request_id':'test-123','action':'deposit','account':'A1001','amount':51}),flush=True)
print('BALANCE',request(eps,{'request_id':str(uuid.uuid4()),'action':'balance','account':'A1001'}),flush=True)
a.kill();a.wait()
time.sleep(2.3)
print('PROMOTED',ask(1,{'kind':'cluster_status'}),flush=True)
print('RETRY',request(eps,{'request_id':'test-123','action':'deposit','account':'A1001','amount':50}),flush=True)
print('AFTER_FAILOVER',request(eps,{'request_id':'test-124','action':'withdraw','account':'A1001','amount':25}),flush=True)
print('BALANCE',request(eps,{'request_id':str(uuid.uuid4()),'action':'balance','account':'A1001'}),flush=True)
a2=start(0);time.sleep(1.5)
print('OLD_PRIMARY_RETURN_CODE',a2.poll(),flush=True)
for p in children:
    if p.poll() is None:p.kill();p.wait()
print('ARTIFACT',work)
