"""Step 7: read-only ACID consistency audit for the seeded demo bank.

Scope: the original three fictional accounts created by initialize_database.
The audit reconstructs their balances from *committed* operations, ordered by
SQLite rowid, and compares each ledger transition and actual account balance.
Do not use this as a substitute for SQLite's ACID guarantees or as a generic
ledger validator for manually imported accounts/legacy transactions.
"""
from __future__ import annotations

from dataclasses import dataclass

from server.database import INITIAL_ACCOUNTS, database_connection
from server.settings import ServerSettings


@dataclass(frozen=True)
class AuditReport:
    actual_balances: dict[str, int]
    expected_balances: dict[str, int]
    successful_operations: int
    rejected_operations: int
    issues: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.issues


def audit_seeded_bank(settings: ServerSettings) -> AuditReport:
    """Check committed seeded-account/ledger state using one read snapshot.

    BEGIN plus first read in WAL yields a stable snapshot while writers may
    continue. This function executes no UPDATE, INSERT, or DELETE statements.
    """
    with database_connection(settings) as conn:
        conn.execute("BEGIN")
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            accounts = conn.execute(
                "SELECT account_id, balance_units FROM accounts ORDER BY account_id"
            ).fetchall()
            operations = conn.execute(
                "SELECT request_id, account_id, action, amount_units, status, "
                "balance_before, balance_after, error_code FROM operations ORDER BY rowid"
            ).fetchall()
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise

    actual = {row["account_id"]: row["balance_units"] for row in accounts}
    expected = dict(INITIAL_ACCOUNTS)
    issues: list[str] = []
    if integrity != "ok":
        issues.append(f"SQLite integrity_check: {integrity}")
    if set(actual) != set(expected):
        issues.append("Account IDs do not match the seeded demo accounts")

    successful = rejected = 0
    for op in operations:
        identifier = op["request_id"]
        account_id = op["account_id"]
        amount = op["amount_units"]
        if op["status"] == "error":
            rejected += 1
            if op["balance_after"] is not None:
                issues.append(f"{identifier}: failed operation has balance_after")
            if account_id in expected and op["balance_before"] is not None:
                if op["balance_before"] != expected[account_id]:
                    issues.append(f"{identifier}: failed operation has unexpected balance_before")
            continue

        successful += 1
        if account_id not in expected:
            issues.append(f"{identifier}: successful operation refers to unknown seeded account")
            continue
        previous = expected[account_id]
        if op["balance_before"] != previous:
            issues.append(f"{identifier}: ledger continuity mismatch")
        computed = previous + amount if op["action"] == "deposit" else previous - amount
        if computed < 0 or op["balance_after"] != computed:
            issues.append(f"{identifier}: arithmetic or negative balance mismatch")
        # Reconstruct independently of the stored balance_after value.
        expected[account_id] = computed

    for account_id, expected_amount in expected.items():
        if actual.get(account_id) != expected_amount:
            issues.append(f"{account_id}: account balance differs from committed ledger")

    return AuditReport(
        actual_balances=actual,
        expected_balances=expected,
        successful_operations=successful,
        rejected_operations=rejected,
        issues=tuple(issues),
    )
