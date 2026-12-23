#!/usr/bin/env bash
# Full November close on a fresh local Odoo: seed -> run -> approve -> run -> close -> approve -> close -> report.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
# Three people approve, each up to their own limit. Passwords are random, made by the seed. Reading them from one
# file is a shortcut of this demo only: in real use each person types their own.
as() { ACCTAUTO_PASSWORD="$($PY -c 'import json,sys; print(json.load(open(".demo_users.json"))[sys.argv[1]])' "$1")" $PY -m acctauto "${@:2}" --login "$1"; }
approve() { for who in ap.lead finance.manager cfo; do as "$who@demo-group.example" approve --all "$@"; done; }
rm -f audit.db out/state.json out/*.csv out/outbox/reminder_*.eml
./scripts/reset_odoo.sh
$PY -m acctauto seed
as controller@demo-group.example policy --approve
$PY -m acctauto run
# bills, bank matches and the revenue release first; the payment run is released after the second pass
approve --kind ap_bill --kind bank_match --kind processor_payout --kind journal
$PY -m acctauto run                      # second pass: bank lines that waited for a bill now approved; payment runs refreshed
approve
$PY -m acctauto close                    # proposes depreciation, accruals, FX, credit losses, reminders; runs every check
approve
$PY -m acctauto close                    # everything is posted: builds the group accounts
approve --kind consolidation
$PY -m acctauto close
if [ "${RULES:-1}" = 1 ]; then $PY -m acctauto rules; fi      # reads official websites; RULES=0 to stay offline
$PY -m acctauto report
