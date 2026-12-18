"""Apply an approved proposal to Odoo, after re-checking that nothing changed since it was made."""
from __future__ import annotations

import csv
import json

from . import consolidation
from .audit import Audit, check_approver
from .config import ENTITIES, OUT, PREPARER
from .ledger import Ledger
from .receivables import release_letter

ROLES = ["AP lead", "Finance manager", "CFO"]


class Refused(Exception):
    pass


def approve(L: Ledger, audit: Audit, pid: int, by: str, role: str) -> str:
    check_approver(by)
    p = audit.db.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone()
    if not p:
        raise Refused(f"P-{pid} does not exist")
    if p["status"] != "proposed":
        raise Refused(f"P-{pid} is {p['status']}")
    if role not in ROLES or ROLES.index(role) < ROLES.index(p["approver_role"]):
        raise Refused(f"P-{pid} needs {p['approver_role']} or above; {by} approved as {role}")
    pay = json.loads(p["payload"])
    ent, o = p["entity"], L.o
    kind = p["kind"]
    cid = L.company(ent) if ent in ENTITIES else None      # group-level proposals belong to no company
    if kind in ("ap_bill", "journal"):
        m = o.search_read("account.move", [["id", "=", p["odoo_id"]]], ["state", "amount_total", "ref", "partner_id", "line_ids"], company=cid)
        if not m:
            raise Refused(f"P-{pid}: draft {p['odoo_id']} no longer exists")
        m = m[0]
        if m["state"] != "draft":
            raise Refused(f"P-{pid}: entry is {m['state']}, not draft")
        if kind == "ap_bill" and (abs(m["amount_total"] - pay["amount_total"]) > 0.005 or m["ref"] != pay["ref"]
                                  or m["partner_id"][0] != pay["partner_id"]):
            raise Refused(f"P-{pid}: the draft was edited after the proposal (total/ref/vendor changed): re-run")
        if kind == "journal":
            now = o.search_read("account.move.line", [["move_id", "=", p["odoo_id"]]], ["account_id", "debit", "credit", "partner_id"], company=cid)
            got = sorted((r["account_id"][0], round(r["debit"], 2), round(r["credit"], 2), r["partner_id"][0] if r["partner_id"] else None) for r in now)
            want = sorted(tuple(x) for x in pay["lines"])
            if got != want:
                raise Refused(f"P-{pid}: journal lines changed since the proposal: re-run")
        L.post(ent, p["odoo_id"])
        note = f"posted {p['odoo_id']}"
        if pay.get("reverse_on"):
            lines = o.search_read("account.move.line", [["move_id", "=", p["odoo_id"]]],
                                  ["account_id", "debit", "credit", "partner_id", "currency_id", "name"], company=cid)
            rev = L.entry(ent, pay["reverse_on"], f"Reversal of {pay['ref']}", [
                {"account": r["account_id"][0], "debit": r["credit"], "credit": r["debit"],
                 "partner": r["partner_id"][0] if r["partner_id"] else None, "name": "Reversal: " + r["name"],
                 **({"currency": r["currency_id"][0], "amount_currency": 0.0} if r["currency_id"] and r["currency_id"][0] != L.o.search_read(
                     "res.company", [["id", "=", cid]], ["currency_id"])[0]["currency_id"][0] else {})} for r in lines], post=True)
            note += f", reversal {rev} on {pay['reverse_on']}"
    elif kind in ("bank_match", "processor_payout"):
        st = o.search_read("account.bank.statement.line", [["id", "=", pay["statement_line"]]], ["is_reconciled", "amount"], company=cid)[0]
        if st["is_reconciled"]:
            raise Refused(f"P-{pid}: statement line already reconciled")
        if abs(st["amount"] - pay["amount"]) > 0.005:
            raise Refused(f"P-{pid}: statement amount changed")
        if pay["targets"]:
            cur = {str(r["id"]): round(r["amount_residual"], 2) for r in
                   o.search_read("account.move.line", [["id", "in", pay["targets"]]], ["amount_residual"], company=cid)}
            if cur != pay["expected_residuals"]:
                raise Refused(f"P-{pid}: the open items changed since the proposal ({cur} vs {pay['expected_residuals']}): re-run")
        L.settle(ent, pay["statement_line"], pay["account"], partner=pay["partner"], reconcile_with=pay["targets"],
                 writeoff=tuple(pay["writeoff"]) if pay["writeoff"] else None)
        note = "reconciled"
    elif kind == "payment_run":
        OUT.mkdir(exist_ok=True)
        f = OUT / f"payment_run_{ent}_{pay['pay_date']}.csv"
        with open(f, "w", newline="") as fh:
            w = csv.DictWriter(fh, ["bill", "ref", "vendor", "due", "currency", "amount"])
            w.writeheader()
            w.writerows(pay["items"])
        note = f"payment file {f.name} released to the bank upload folder (payments are booked from the bank statement)"
    elif kind in ("dunning", "consolidation"):
        try:
            note = release_letter(L, ent, pay, pid) if kind == "dunning" else consolidation.release(L, pay)
        except ValueError as e:
            raise Refused(f"P-{pid}: {e}") from e
    else:
        raise Refused(f"unknown kind {kind}")
    audit.decide(pid, "approved", by, f"{role}: {note}")
    return note


def approve_many(L: Ledger, audit: Audit, by: str, role: str, ids=None, kinds=None) -> list:
    if by.strip().lower() == PREPARER:
        raise PermissionError("the preparer cannot approve")
    res = []
    for p in audit.proposals(status="proposed"):
        if ids and p["id"] not in ids:
            continue
        if kinds and p["kind"] not in kinds:
            continue
        if ROLES.index(role) < ROLES.index(p["approver_role"]):
            res.append((p["id"], "skipped", f"needs {p['approver_role']}"))
            continue
        try:
            res.append((p["id"], "approved", approve(L, audit, p["id"], by, role)))
        except Refused as e:
            res.append((p["id"], "refused", str(e)))
    return res
