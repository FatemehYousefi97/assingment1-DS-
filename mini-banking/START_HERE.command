#!/usr/bin/env bash
# Mini Banking Assignment 1 — Mac restart menu. Uses SSH and rsync. No destructive action on the main bank.
set -u
cd "$(dirname "$0")" || exit 1
PROJECT_DIR="$(pwd -P)"
VM_USER="${BANK_VM_USER:-fatemeh}"
SERVER_IP="${BANK_SERVER_IP:-172.20.10.3}"
CLIENT_IP="${BANK_CLIENT_IP:-172.16.119.137}"
SERVER="${VM_USER}@${SERVER_IP}"
CLIENT="${VM_USER}@${CLIENT_IP}"

heading() { printf '\n========== %s ==========\n' "$1"; }
help_text() {
  cat <<EOF

  Mini Banking — Mac launcher (two Ubuntu VMs)
  Server : $SERVER
  Client : $CLIENT
  Project: $PROJECT_DIR

  [1] Prepare both VMs from THIS ZIP (safe, keeps bank.db)
  [2] Start a FRESH isolated Demo server (RESET DEMO ONLY)
  [3] Run banking transactions on Ubuntu Client (ONE TIME per reset)
  [4] Audit demo SQLite and ledger (read-only)
  [5] RESUME isolated Demo server after stopping it
  [6] Verify persistence + idempotency after restart
  [7] Audit original bank.db and ACID tests (read-only main bank)
  [8] Start normal production-mode banking server
  [9] Check complete unit test suite on Ubuntu Server
  [10] ALL 6 graded error cases from Ubuntu Client (AFTER [3])
  [11] Show real server JSONL log fields (read-only)
  [12] Show 24 concurrent withdrawals + mid-transaction rollback (temporary DB)
  [13] Show adjustable MAX_CLIENTS setting (read-only)
  [0] Exit

  Two Mac Terminal windows needed for running a server and Client.
  Run THIS menu in each. Stop foreground server with Ctrl+C.
  Do NOT run both servers on port 5000 at the same time.
EOF
}

prepare() {
  heading 'PREPARE VM FILES (preserves all existing data)'
  echo 'Step 1/4: Check Ubuntu Server and prepare remote project directory...'
  ssh -o ConnectTimeout=10 "$SERVER" 'mkdir -p "$HOME/mini-banking"' || return 1
  echo 'Step 2/4: Copy only source/docs from extracted ZIP to Ubuntu Server...'
  rsync -az --exclude '.venv/' --exclude 'data/' --exclude 'logs/' \
    --exclude '__pycache__/' --exclude '*.pyc' \
    --exclude 'config/server.env' --exclude 'config/client.env' \
    --exclude '.DS_Store' "$PROJECT_DIR/" "$SERVER:mini-banking/" || return 1
  echo 'Step 3/4: Create/preserve Ubuntu venv, private config, persistent database...'
  ssh "$SERVER" 'cd "$HOME/mini-banking" && \
    (test -x .venv/bin/python || python3 -m venv .venv) && \
    .venv/bin/python -m scripts.initialize_project && \
    .venv/bin/python -m scripts.seed_database' || return 1
  echo 'Step 4/4: Copy standalone demo Client to Ubuntu Client...'
  scp -o ConnectTimeout=10 "$PROJECT_DIR/scripts/final_demo_client.py" "$PROJECT_DIR/scripts/grading_error_client.py" "$CLIENT:" || return 1
  echo 'PASS: Server/Client prepared. Existing bank.db and logs were preserved.'
  echo 'Next: choose [2] in this Terminal, then choose [3] in a SECOND Terminal.'
}
server_demo_reset() {
  heading 'FRESH DEMO — ONLY presentation_demo_bank.db is reset'
  echo 'Stop any other process using TCP port 5000 first.'
  echo 'Keep this Terminal open during demo. Ctrl+C stops server.'
  ssh -t "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m scripts.final_demo_server --reset'
}
server_demo_resume() {
  heading 'RESUME DEMO — no reset, should preserve 162 balance'
  echo 'Keep this Terminal open. Ctrl+C stops server.'
  ssh -t "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m scripts.final_demo_server --resume'
}
client_run() {
  heading 'REAL TCP DEMO TRANSACTIONS — isolated bank ONLY'
  echo 'Run ONLY once after [2] reset. Server must be listening in OTHER Terminal.'
  ssh -t "$CLIENT" "python3 ~/final_demo_client.py --host '$SERVER_IP' --port 5000 --run-transactions"
}
client_verify() {
  heading 'DURABILITY + IDEMPOTENCY CHECK — after Demo restart'
  ssh -t "$CLIENT" "python3 ~/final_demo_client.py --host '$SERVER_IP' --port 5000 --verify-restart"
}
server_report() {
  heading 'READ-ONLY SQLite DEMO LEDGER AUDIT'
  ssh "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m scripts.final_demo_report'
}
main_audit() {
  heading 'READ-ONLY original bank + isolated 8 ACID scenarios'
  ssh "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m scripts.acid_probe'
}
main_server() {
  heading 'NORMAL BANK — uses original data/bank.db'
  echo 'Stop demo server first. Ctrl+C stops this server.'
  ssh -t "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m server.main'
}
unit_tests() {
  heading 'Full isolated Python test suite on Ubuntu Server'
  ssh "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m unittest discover -s tests -q'
}

grading_errors() {
  heading 'ALL 6 REQUIRED ERRORS — Ubuntu Client -> real demo TCP'
  echo 'Run AFTER [3] (balance 162). Does not alter the demo or original balance.'
  ssh -t "$CLIENT" "python3 ~/grading_error_client.py --host '$SERVER_IP' --port 5000"
}
grading_logs() {
  heading 'REAL DEMO JSONL REQUEST/RESPONSE AUDIT FIELDS (READ-ONLY)'
  ssh "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m scripts.grading_log_show'
}
grading_acid() {
  heading 'EXPLICIT 24 PARALLEL WITHDRAWALS + INJECTED FAILURE/ROLLBACK'
  ssh "$SERVER" 'cd "$HOME/mini-banking" && .venv/bin/python -m scripts.grading_acid_evidence'
}
grading_config() {
  heading 'CONFIGURABLE CONCURRENT CLIENT LIMIT (READ-ONLY)'
  ssh "$SERVER" 'cd "$HOME/mini-banking" && grep -E "^(MAX_CLIENTS|SERVER_HOST|SERVER_PORT)=" config/server.env'
}

while : ; do
  help_text
  printf '\nChoose a menu number: '
  IFS= read -r selected || exit 0
  case "$selected" in
    1) prepare ;;
    2) server_demo_reset ;;
    3) client_run ;;
    4) server_report ;;
    5) server_demo_resume ;;
    6) client_verify ;;
    7) main_audit ;;
    8) main_server ;;
    9) unit_tests ;;
    10) grading_errors ;;
    11) grading_logs ;;
    12) grading_acid ;;
    13) grading_config ;;
    0) echo 'Exit.'; exit 0 ;;
    *) echo 'Please enter a listed menu number.' ;;
  esac
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "Operation exited with status $status. Review its output before continuing."
  fi
  echo
  printf 'Press Enter to return to the menu (or Ctrl+C to close)... '
  IFS= read -r _ || exit 0
done
