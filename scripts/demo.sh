#!/usr/bin/env bash
# Full November close on a fresh local Odoo: seed -> run -> approve -> run -> close -> approve -> close -> report.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
APPROVER="${APPROVER:-Demo Controller}"
rm -f audit.db out/state.json out/*.csv out/outbox/reminder_*.eml
./scripts/reset_odoo.sh
$PY -m acctauto seed
$PY -m acctauto run
# bills, bank matches and the revenue release first; the payment run is released after the second pass
$PY -m acctauto approve --all --by "$APPROVER" --role CFO --kind ap_bill --kind bank_match --kind processor_payout --kind journal
$PY -m acctauto run                      # second pass: bank lines that waited for a bill now approved; payment runs refreshed
$PY -m acctauto approve --all --by "$APPROVER" --role CFO
$PY -m acctauto close                    # proposes depreciation, accruals, FX, credit losses, reminders; runs every check
$PY -m acctauto approve --all --by "$APPROVER" --role CFO
$PY -m acctauto close                    # everything is posted: builds the group accounts
$PY -m acctauto approve --all --by "$APPROVER" --role CFO --kind consolidation
$PY -m acctauto close
if [ "${RULES:-1}" = 1 ]; then $PY -m acctauto rules; fi      # reads official websites; RULES=0 to stay offline
$PY -m acctauto report
