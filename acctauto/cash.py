"""Bank: import the statement into Odoo, then propose a match for every line, or raise an exception.

Import is mechanical and safe (each line once, by its bank line id; refused if the file's opening
balance differs from the ledger). Matching only PROPOSES; a person approves before anything is
reconciled. Passes, most certain first, and an open item claimed by one line is not offered to another:
  1 reference  invoice / bill numbers found in the remittance text (any spacing or separators)
  2 payer      counterparty IBAN -> customer/vendor, and exactly one open item of that amount
  3 rules      bank charges -> fees account; processor payouts are left to processor.py
Anything else is an exception with the reason: partial, overpaid, already paid, ambiguous, unknown.
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

from .ap import norm
from .audit import Audit
from .config import DATA, ENTITIES, TOL, approver_role
from .ledger import Ledger

FEE_WORDS = ("KONTOFÜHRUNGSGEBÜHR", "KONTOFUHRUNGSGEBUHR", "SERVICE FEE", "BANK CHARGES")
STATEMENTS = {"GMBH": DATA / "bank_gmbh_2026-11.csv", "INC": DATA / "bank_inc_2026-11.csv"}


def read_statement(p: Path):
    with open(p, newline="") as f:
        head = f.readline().lstrip("# ").strip()
        meta = dict(kv.split("=", 1) for kv in head.split("; "))
        rows = list(csv.DictReader(f))
    return meta, rows


class Cash:
    def __init__(self, L: Ledger, audit: Audit, run_id: str, ent: str):
        self.L, self.o, self.audit, self.run_id, self.ent = L, L.o, audit, run_id, ent
        self.cid = L.company(ent)
        self.stats = Counter()

    # ---- import -----------------------------------------------------------------------------
    def import_statement(self):
        meta, rows = read_statement(STATEMENTS[self.ent])
        bank = self.L.acc(self.ent, "bank")
        known = {r["ref"] for r in self.o.search_read(
            "account.bank.statement.line", [["company_id", "=", self.cid], ["ref", "like", f"{self.ent}-2026-11-"]],
            ["ref"], company=self.cid)}
        new = [r for r in rows if r["line_id"] not in known]
        if new:
            gl_open = self.L.balance(self.ent, bank, "2026-10-31")
            if abs(gl_open - float(meta["opening"])) > 0.005:
                raise SystemExit(f"{self.ent}: statement opening {meta['opening']} != ledger {gl_open:.2f}: import refused")
        partners = {norm(b["acc_number"]): b["partner_id"][0] for b in self.o.search_read(
            "res.partner.bank", [["company_id", "in", [self.cid, False]]], ["acc_number", "partner_id"], company=self.cid)}
        for r in new:
            self.L.statement_line(self.ent, r["booking_date"], f"{r['counterparty']} | {r['remittance']}", float(r["amount"]),
                                  partner=partners.get(norm(r["counterparty_iban"])) if r["counterparty_iban"] else None,
                                  import_id=r["line_id"], account_number=r["counterparty_iban"] or None,
                                  partner_name=r["counterparty"])
        self.stats["imported"] += len(new)
        gl_close = self.L.balance(self.ent, bank, "2026-11-30")
        self.proof = {"statement_opening": float(meta["opening"]), "statement_closing": float(meta["closing"]),
                      "ledger_bank_at_close": gl_close, "difference": round(gl_close - float(meta["closing"]), 2)}
        if abs(self.proof["difference"]) > 0.005:
            self.audit.exception(self.run_id, f"bank:{self.ent}:proof", "bank_proof", self.ent, "high",
                                 "ledger bank balance differs from the statement", str(self.proof))
        return self.proof

    # ---- matching -----------------------------------------------------------------------------
    def open_statement_lines(self):
        lines = self.o.search_read("account.bank.statement.line", [["company_id", "=", self.cid], ["is_reconciled", "=", False],
                                                                  ["date", ">=", "2026-11-01"], ["date", "<=", "2026-11-30"]],
                                   ["id", "date", "payment_ref", "amount", "partner_id", "ref", "move_id"],
                                   company=self.cid, order="date,id")
        return lines

    def documents(self):
        """Every invoice/bill of the company by normalised number and vendor reference."""
        moves = self.o.search_read("account.move", [["company_id", "=", self.cid],
                                                   ["move_type", "in", ["out_invoice", "in_invoice", "out_refund", "in_refund"]],
                                                   ["state", "!=", "cancel"]],
                                   ["id", "name", "ref", "state", "payment_state", "partner_id", "amount_total", "move_type"],
                                   company=self.cid)
        keys = {}
        for m in moves:
            for k in (m["name"], m["ref"]):
                if k and k != "/" and len(norm(k)) >= 6:
                    keys.setdefault(norm(k), []).append(m)
        return keys

    def run(self, pending_drafts=None):
        lines = self.open_statement_lines()
        items = self.L.open_items(self.ent)
        by_move = {}
        for it in items:
            by_move.setdefault(it["move_id"][0], []).append(it)
        docs = self.documents()
        self.claimed: set[int] = set()
        claimed = self.claimed
        proposed = {r["natural_key"] for r in self.audit.proposals() if r["kind"] in ("bank_match", "processor_payout")
                    and r["status"] == "proposed"}
        # pass order: lines with a reference first, so they claim their items before the payer pass
        lines.sort(key=lambda s: 0 if self._refs(s, docs) else 1)
        for s in lines:
            nk = f"bank:{self.ent}:{s['ref'] or s['id']}"
            if nk in proposed:
                self.stats["already_proposed"] += 1
                claimed.update(json.loads(self.audit.proposal(nk)["payload"]).get("targets", []))
                continue
            text = s["payment_ref"].upper()
            if "PAYOUT PO_" in text:
                continue                                          # processor.py
            self.match_one(s, nk, docs, by_move, claimed, pending_drafts or {})
        self.audit.resolve_stale(self.run_id, f"bank:{self.ent}:")
        return dict(self.stats)

    def _refs(self, s, docs):
        t = norm(s["payment_ref"].split("|", 1)[-1])
        return [k for k in docs if k in t]

    def match_one(self, s, nk, docs, by_move, claimed, pending_drafts):
        amt = round(s["amount"], 2)
        ccy = ENTITIES[self.ent]["currency"]
        label = s["payment_ref"]
        refs = self._refs(s, docs)
        if refs:
            moves = {m["id"]: m for k in refs for m in docs[k]}
            open_lines = [it for mid in moves for it in by_move.get(mid, []) if it["id"] not in claimed]
            paid = [m for m in moves.values() if m["payment_state"] in ("paid", "in_payment") and m["id"] not in by_move]
            drafts = [m for m in moves.values() if m["state"] == "draft"]
            if not open_lines and drafts:
                return self.exc(nk, "waiting_for_approval", "low", f"{label}: matches draft bill {drafts[0]['ref']} not yet approved; "
                                "it will be matched on the next run after approval", amt)
            if not open_lines and paid:
                return self.exc(nk, "already_paid", "medium",
                                f"{label}: {', '.join(m['name'] for m in paid)} already paid in full. Second payment of {amt:,.2f}: "
                                "refund the customer or hold as credit (ask them)", amt)
            if open_lines:
                due = round(sum(it["amount_residual"] for it in open_lines), 2)
                diff = round(amt - due, 2)
                if abs(diff) < 0.005:
                    return self.prop(s, nk, open_lines, "reference", f"{label} -> {self._names(open_lines)}")
                if amt > 0 and -TOL["short_pay_abs"] <= diff < 0:
                    return self.prop(s, nk, open_lines, "reference + bank charges write-off",
                                     f"{label} -> {self._names(open_lines)}, short {-diff:.2f} written off to bank charges",
                                     writeoff=(self.L.acc(self.ent, "fees"), -diff, f"Bank charges deducted by payer {self._names(open_lines)}"))
                kind = "overpayment" if abs(amt) > abs(due) else "partial_payment"
                return self.exc(nk, kind, "medium", f"{label}: received {amt:,.2f} for {self._names(open_lines)} "
                                f"open {due:,.2f} (difference {diff:+,.2f} {ccy}). Decide: "
                                + ("refund or credit the excess" if kind == "overpayment" else "apply as partial or dispute the rest"), amt)
        if s["partner_id"]:
            cands = [it for mid, its in by_move.items() for it in its
                     if it["partner_id"] and it["partner_id"][0] == s["partner_id"][0] and it["id"] not in claimed
                     and abs(round(it["amount_residual"], 2) - amt) < 0.005]
            if len(cands) == 1:
                return self.prop(s, nk, cands, "payer IBAN + unique amount", f"{label} -> {self._names(cands)} (no reference given)")
            if len(cands) > 1:
                return self.exc(nk, "ambiguous", "medium", f"{label}: {len(cands)} open items of {amt:,.2f} for "
                                f"{s['partner_id'][1]} ({self._names(cands)}) and no reference: ask the payer", amt)
        if amt < 0 and any(w in norm(label) for w in map(norm, FEE_WORDS)):
            return self.prop(s, nk, [], "rule: bank charges", f"{label} -> bank charges", account=self.L.acc(self.ent, "fees"))
        for d in pending_drafts.get(self.ent, []):
            if abs(abs(d["amount"]) - abs(amt)) < 0.005:
                return self.exc(nk, "waiting_for_approval", "low", f"{label}: amount matches draft {d['title']}; matched after approval", amt)
        who = s["partner_id"][1] if s["partner_id"] else "unknown counterparty"
        kind = "unknown_payer" if amt > 0 else "unknown_payment"
        return self.exc(nk, kind, "high" if amt > 0 and amt >= 1000 else "medium",
                        f"{label}: {amt:+,.2f} {ccy} from {who}, no reference and no matching open item. Stays in bank suspense "
                        "until identified (call the bank for the sender details)", amt)

    def _names(self, its):
        return ", ".join(sorted({it["move_name"] + (f" ({it['ref']})" if it["ref"] and it["ref"] != it["move_name"] else "") for it in its}))

    def prop(self, s, nk, targets, rule, title, writeoff=None, account=None):
        acct = account or (targets[0]["account_id"][0] if targets else None)
        partner = targets[0]["partner_id"][0] if targets and targets[0]["partner_id"] else None
        payload = {"statement_line": s["id"], "amount": round(s["amount"], 2), "account": acct, "partner": partner,
                   "targets": [t["id"] for t in targets],
                   "expected_residuals": {str(t["id"]): round(t["amount_residual"], 2) for t in targets},
                   "writeoff": writeoff}
        self.audit.propose(self.run_id, nk, "bank_match", self.ent, title, s["amount"], ENTITIES[self.ent]["currency"],
                           approver_role(s["amount"]), s["ref"] or "", "", rule, payload,
                           "account.bank.statement.line", s["id"])
        self.claimed.update(t["id"] for t in targets)
        self.stats["proposed"] += 1

    def exc(self, nk, kind, sev, title, amt):
        self.audit.exception(self.run_id, nk, kind, self.ent, sev, title, title, amt, ENTITIES[self.ent]["currency"],
                             source="bank statement")
        self.stats["exceptions"] += 1
