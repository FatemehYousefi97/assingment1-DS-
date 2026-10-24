<!-- BONUS2_ENTRYPOINT -->
# Mini Banking — Bonus 2 (Extreme Bonus +15%)

**NEW:** Two-node partition-safe mode, startup and real 3-VM link-cut experiment:
[`BONUS2_START_HERE_FA.md`](BONUS2_START_HERE_FA.md) · [`docs/BONUS2_PARTITION_LAB_FA.md`](docs/BONUS2_PARTITION_LAB_FA.md).

The original `server.cluster` Bonus 1 behavior remains intact. The new `server.partition_safe` conservatively blocks money operations during an inter-server partition, never promotes the backup on timeout, and validates/reconciles the backup durable ledger before resuming. **This sacrifices availability and does not claim quorum consensus.**

---

## Bonus 1 (preserved legacy documentation)

# Mini Banking Transaction Server — Phase 2 / Substep 10

Educational implementation for **Distributed Systems — Assignment 1** using
Python standard library, SQLite and TCP. Developed on Mac VS Code; deployed to
an Ubuntu Server VM; requests sent from a distinct Ubuntu Client VM.

## Implemented through Step 10

1. Python scaffold and strict configuration.
2. SQLite `accounts` / `operations` with WAL, `synchronous=FULL` and schema constraints.
3. TCP with line-delimited UTF-8 JSON (one request/response per connection).
4. Thread-per-client + `BoundedSemaphore(MAX_CLIENTS)` and `SERVER_BUSY`.
5. Request validation with explicit protocol errors.
6. Real `balance`, `deposit`, `withdraw`; `BEGIN IMMEDIATE`, transactionally
   recorded outcomes, request-id replay/idempotency, no overdrafts.
7. **ACID assurance**: isolated process-crash/restart tests, WAL snapshot and
   lock-contention tests, high-concurrency stress, parallel socket tests and
   read-only ledger-to-balance audit for the three original demo accounts.
8. **Error handling + JSONL logs:** safe error envelopes for timeouts, framing, malformed requests, database failures, and worker exceptions; threaded event logging with request correlation but without amounts, balances or raw request bodies.

9. **Bounded operational logs and demo preparation:** 1 MiB rotating JSONL logs
   (three retained backups by default); combined read-only reporting, read-only
   database+log diagnostics, and concurrency demo that never writes money.

10. **Final delivery/demo:** isolated two-VM demonstration server and standalone Ubuntu Client; real deposit/withdraw, overdraft, idempotency and concurrent transactions with audit, persisted restart check, Persian final report, recording script, and delivery checklist. Production SQLite data remains untouched.

### Wire protocol example

```json
{"request_id":"balance-r1","action":"balance","account":"A1003"}
```

```json
{"request_id":"deposit-r2","action":"deposit","account":"A1003","amount":100}
```

Amounts are positive signed 64-bit integer *units*, never floating point.
Money-changing request IDs are unique, persisted and safe to retry unchanged.

### Test

From the project root after initializing local config:

```bash
python -m scripts.initialize_project
python -m unittest discover -s tests -v
```

Expected after grading-compliance patch: **160 tests, OK** (155 earlier tests + 5 compliance/logging tests). Tests use disposable SQLite databases;
none of the failure/crash simulations acts on `data/bank.db`.

On Ubuntu Server, after seeding the normal demo bank, run:

```bash
.venv/bin/python -m scripts.acid_probe
```

This does a **read-only** audit of `data/bank.db` and **8 isolated ACID tests**
on temporary databases. Successful runs should not change A1003's balance.
Use `--skip-live-audit` to run isolated scenarios without an initialized bank.

See [`docs/STEP_09_FA.md`](docs/STEP_09_FA.md) for step-9 operations and demo, [`docs/STEP_08_FA.md`](docs/STEP_08_FA.md) for step-8 deployment, error codes and logging, and [`docs/STEP_07_FA.md`](docs/STEP_07_FA.md) for ACID explanations, tests and quiz questions. Earlier steps have
separate `docs/STEP_01_FA.md` to `docs/STEP_06_FA.md` documents.

**Scope note:** The ledger audit reconstructs the balances only for the three
original seeded accounts; manually created accounts, direct SQL adjustments or
imported starting balances are outside its scope. The process-abort tests do
not constitute physical power-loss certification. A single SQLite WAL database
on one VM is **not** a replicated fault-tolerant system.

**Security:** Private isolated lab network only. No authentication or TLS; this
is an assignment, not a real financial service.

### Step 9 operational commands

Server-side, after server deployment:

```bash
.venv/bin/python -m scripts.log_report
.venv/bin/python -m scripts.log_report --json
.venv/bin/python -m scripts.operational_report
```

For a **safe, no-write** demonstration from Ubuntu Client, copy
`scripts/demo_readonly.py` and run `python3 ~/demo_readonly.py --host 172.20.10.3 --port 5000`.
The log file holds only the newest events due to count-based rotation/retention;
transactions live in SQLite, which is authoritative.

Optional `LOG_MAX_BYTES` (default 1048576) and `LOG_BACKUP_COUNT` (default 3)
may be added to `config/server.env`; current private config need not change.
Log rotation supports multiple threads in ONE process, not multiple server
processes writing to the same log path.

**Ubuntu concurrency portability (HOTFIX1):** Clients can briefly receive `SERVER_BUSY`
while a completed request is still being logged and its worker permit is not
yet released. The read-only demo and ACID TCP stress-test client now perform
bounded retries only for `SERVER_BUSY`, keeping the **same request_id** on
each retry. Persistent overload and every other error remain visible as failures.
Server `MAX_CLIENTS` and banking logic have **not** been changed.

### Final live demonstration (Step 10)

First stop the *ordinary* server (`Ctrl+C`). On Ubuntu Server, from the project root:

```bash
.venv/bin/python -m scripts.final_demo_server --reset
```

This starts the same threaded TCP server on the configured port, but with
`data/presentation_demo_bank.db` and `logs/presentation_demo.jsonl`, never
`data/bank.db`. On Ubuntu Client, copy `scripts/final_demo_client.py` from Server
and run:

```bash
python3 ~/final_demo_client.py --host 172.20.10.3 --port 5000 --run-transactions
```

Back on Server, the read-only demo-ledger audit is:

```bash
.venv/bin/python -m scripts.final_demo_report
```

Stop the demo server and restart with `--resume` (NOT `--reset`) for the
persistence demonstration. Ubuntu Client then runs:

```bash
python3 ~/final_demo_client.py --host 172.20.10.3 --port 5000 --verify-restart
```

**Do not run against the ordinary production bank.** The final Client first
requires the special `DEMO_STEP10_PROOF` account (with balance 271828) on the
remote Server, and verifies all initial balances before sending deposits. It
refuses to re-run a finished demonstration without resetting the isolated
presentation database. The isolated demo bank includes a special proof account,
so use `final_demo_report`, not the normal seeded-three-account `acid_probe`,
for its audit.

Full Persian step-by-step instructions: [`docs/STEP_10_FA.md`](docs/STEP_10_FA.md).
Video narration: [`docs/VIDEO_SCRIPT_FA.md`](docs/VIDEO_SCRIPT_FA.md).
Final submission report: [`report/FINAL_REPORT_FA.md`](report/FINAL_REPORT_FA.md).
Delivery checklist: [`docs/FINAL_SUBMISSION_CHECKLIST_FA.md`](docs/FINAL_SUBMISSION_CHECKLIST_FA.md).

**Final evidence (2026-10-18):** On the student's own MacBook and Ubuntu
Server, **155/155** unit tests passed. A separate Ubuntu Client successfully
completed the full real-TCP presentation (deposit, withdrawal, rejects,
12 concurrent deposits) with demo-only A1003=162; after a real server restart,
durability and idempotent replay were verified. The original bank passed a
read-only audit with A1003=30. See
[`report/VERIFIED_RESULTS_20261018_FA.md`](report/VERIFIED_RESULTS_20261018_FA.md).
**Not delivered:** a screen recording of the student's actual presentation;
record it separately and submit as required by the instructor.



### One-ZIP restart (Mac + two Ubuntu VMs)

For a safe restart after shutting down all terminals and both VMs, read [`RUN_AFTER_REBOOT_FA.md`](RUN_AFTER_REBOOT_FA.md), then run `bash START_HERE.command` on the Mac from this extracted folder. The launcher preserves the original bank and simplifies deployment and demonstrations.


## Assignment PDF compliance patch — video (2026-10-20)

New grading tools: menu **10** all six required errors from Ubuntu Client, **11** actual JSONL request metadata (including `client_ip` and `account_id`), **12** 24 parallel same-account withdrawals and mid-transaction rollback on disposable SQLite, **13** configurable MAX_CLIENTS. Menu 1 also installs the new standalone error probe on Ubuntu Client, preserving all persistent server data. See `docs/VIDEO_5_MIN_COMPLIANCE_FA.md` for a **max-5-minute** screen-recording workflow. Old 155/155 Mac and Ubuntu evidence is historical; rerun 160 tests on the patched build before submission.
