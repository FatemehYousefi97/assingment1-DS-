import multiprocessing as mp
import sqlite3
import tempfile
import time
from pathlib import Path

from server.banking_service import process_banking_request
from server.database import initialize_database
from server.protocol import BankRequest
from server.settings import ServerSettings


def worker(settings, pipe):
    try:
        result = process_banking_request(
            BankRequest(
                "demo-durability-001",
                "deposit",
                "A1001",
                75,
            ),
            settings,
        )
        pipe.send(result)
        time.sleep(60)
    finally:
        pipe.close()


def inspect(db_path):
    with sqlite3.connect(db_path) as conn:
        balance = conn.execute(
            "SELECT balance_units FROM accounts WHERE account_id='A1001'"
        ).fetchone()[0]
        ledger = conn.execute(
            "SELECT COUNT(*) FROM operations "
            "WHERE request_id='demo-durability-001'"
        ).fetchone()[0]
    return balance, ledger


def main():
    with tempfile.TemporaryDirectory(prefix="durability_demo_") as temp:
        root = Path(temp)
        settings = ServerSettings(
            host="127.0.0.1",
            port=0,
            max_clients=5,
            db_path=root / "bank.db",
            log_path=root / "server.jsonl",
            socket_timeout_seconds=2,
            db_busy_timeout_ms=5000,
            max_request_bytes=512,
        )

        initialize_database(settings)

        print("=== DURABILITY LIVE DEMO ===", flush=True)
        print("[1] BEFORE  | Balance, Ledger =", inspect(settings.db_path), flush=True)

        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe(duplex=False)
        process = ctx.Process(target=worker, args=(settings, child))

        process.start()
        child.close()

        try:
            if not parent.poll(15):
                raise RuntimeError("Worker did not return a committed result")

            response = parent.recv()
            assert response["status"] == "success", response

            print("[2] COMMIT  | Deposit +75 confirmed", flush=True)
            print("[3] RECEIPT | Balance =", response["balance"], flush=True)

            process.kill()
            process.join(timeout=5)

            assert process.exitcode is not None
            print("[4] CRASH   | Worker killed with SIGKILL", flush=True)

            balance, ledger = inspect(settings.db_path)
            print(
                f"[5] REOPEN  | Balance={balance} | Ledger={ledger}",
                flush=True
            )

            assert balance == 1075
            assert ledger == 1

            print(
                "[6] RESULT  | PASS: Committed transaction survived crash",
                flush=True
            )
        finally:
            if process.is_alive():
                process.kill()
                process.join()
            parent.close()


if __name__ == "__main__":
    main()
