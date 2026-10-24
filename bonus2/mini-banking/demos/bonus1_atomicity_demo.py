import tempfile
from pathlib import Path
from unittest.mock import patch

from server import banking_service
from server.banking_service import process_banking_request
from server.database import database_connection, initialize_database
from server.protocol import BankRequest
from server.settings import ServerSettings

with tempfile.TemporaryDirectory(prefix="atomicity_demo_") as tmp:
    root = Path(tmp)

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

    def inspect():
        with database_connection(settings) as conn:
            balance = conn.execute(
                "SELECT balance_units FROM accounts WHERE account_id='A1001'"
            ).fetchone()[0]
            operations = conn.execute(
                "SELECT COUNT(*) FROM operations"
            ).fetchone()[0]
            return balance, operations

    before_balance, before_ops = inspect()

    print("=== ATOMICITY LIVE DEMO ===", flush=True)
    print(f"[1] BEFORE   | Balance={before_balance} | Ledger={before_ops}")
    print("[2] REQUEST  | Deposit +99 into A1001")

    def inject_failure(*args, **kwargs):
        print("[3] FAILURE  | Injected before Ledger insert / COMMIT")
        raise RuntimeError("simulated crash before ledger insert")

    try:
        with patch.object(
            banking_service, "_record", side_effect=inject_failure
        ):
            process_banking_request(
                BankRequest(
                    "demo-atomicity-001",
                    "deposit",
                    "A1001",
                    99,
                ),
                settings,
            )
    except RuntimeError as exc:
        print(f"[4] ROLLBACK | {exc}")
    else:
        raise AssertionError("Expected injected failure did not occur")

    after_balance, after_ops = inspect()

    print(f"[5] AFTER    | Balance={after_balance} | Ledger={after_ops}")

    assert before_balance == after_balance == 1000
    assert before_ops == after_ops == 0

    print("[6] RESULT   | PASS: No partial changes persisted")
