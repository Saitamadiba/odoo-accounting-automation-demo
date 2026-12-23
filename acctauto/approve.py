"""Apply a proposal for a signed-in approver.

What changes the ledger goes through the gate inside Odoo (odoo_addons/acctauto_guard), under the approver's own
login: Odoo checks who they are, their limit and that nothing changed, and posts, in one transaction. The kinds
that write a file (payment run, reminder, group entries) are re-checked here against Odoo just before.
"""
from __future__ import annotations

import csv
import json
import sqlite3

from . import consolidation
from .ap import still_payable
from .audit import Audit
from .config import ENTITIES, OUT, ROLES, policy_sha256
from .identity import Person
from .ledger import Ledger
from .odoo import OdooError
from .receivables import release_letter

POLICY_DRIVEN = ("journal", "dunning", "consolidation")


class Refused(Exception):
    pass


def covers(who: Person, role: str) -> bool:
    return who.role is not None and ROLES.index(who.role) >= ROLES.index(role)


def approve(audit: Audit, pid: int, who: Person) -> str:
    """The queue stays locked until the result is written, so two people cannot apply the same proposal."""
    try:
        audit.db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as e:
        raise Refused(f"P-{pid}: another approval is running, try again") from e
    try:
        note = _apply(audit, pid, who)
        audit.decide(pid, "approved", str(who), f"{who.role}: {note}")
        return note
    except (OdooError, ValueError) as e:
        raise Refused(f"P-{pid}: {e}") from e
    finally:
        audit.db.rollback()                                # no effect after decide(), which commits


def _apply(audit: Audit, pid: int, who: Person) -> str:
    p = audit.db.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone()
    if not p:
        raise Refused(f"P-{pid} does not exist")
    if p["status"] != "proposed":
        raise Refused(f"P-{pid} is {p['status']}")
    if not covers(who, p["approver_role"]):
        raise Refused(f"P-{pid} needs {p['approver_role']} or above; {who} is {who.role or 'not an approver'}")
    if p["kind"] in POLICY_DRIVEN and p["policy_sha256"] != policy_sha256():
        raise Refused(f"P-{pid} was prepared under another version of the policy: reject it and re-run")
    pay, ent, kind, L = json.loads(p["payload"]), p["entity"], p["kind"], Ledger(who.o)
    cid = L.company(ent) if ent in ENTITIES else None      # group-level proposals belong to no company
    if kind in ("ap_bill", "journal"):
        r = who.o.gate("post_entry", cid, p["odoo_id"], pay["fingerprint"], f"P-{pid}", pay.get("reverse_on") or False)
        return f"posted {r['posted']}" + (f", reversal {r['reversal']} on {pay['reverse_on']}" if r["reversal"] else "")
    if kind in ("bank_match", "processor_payout"):
        who.o.gate("settle", cid, pay["statement_line"], pay["amount"], pay["account"], pay["partner"] or False, pay["targets"],
                   pay["expected_residuals"], pay["writeoff"] or False)
        return "reconciled"
    if kind == "payment_run":
        still_payable(L, audit, ent, pay)
        OUT.mkdir(exist_ok=True)
        f = OUT / f"payment_run_{ent}_{pay['pay_date']}.csv"
        with open(f, "w", newline="") as fh:
            w = csv.DictWriter(fh, ["bill", "ref", "vendor", "due", "currency", "amount"])
            w.writeheader()
            w.writerows(pay["items"])
        return f"payment file {f.name} released to the bank upload folder (payments are booked from the bank statement)"
    if kind == "dunning":
        return release_letter(L, ent, pay, pid)
    if kind == "consolidation":
        return consolidation.release(L, pay)
    raise Refused(f"unknown kind {kind}")


def approve_many(audit: Audit, who: Person, ids=None, kinds=None) -> list:
    res = []
    for p in audit.proposals(status="proposed"):
        if ids and p["id"] not in ids:
            continue
        if kinds and p["kind"] not in kinds:
            continue
        if not covers(who, p["approver_role"]):
            res.append((p["id"], "skipped", f"needs {p['approver_role']}"))
            continue
        try:
            res.append((p["id"], "approved", approve(audit, p["id"], who)))
        except Refused as e:
            res.append((p["id"], "refused", str(e)))
    return res
