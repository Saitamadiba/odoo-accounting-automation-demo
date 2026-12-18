"""Vendor statement reconciliation: what the vendor says we owe, against what our ledger says.

Every line of the statement gets a status, and the proof must close:
  vendor's balance = our open balance + items we have not booked + items we hold + amount differences
"""
from __future__ import annotations

import csv
from datetime import date

from .ap import norm
from .audit import Audit
from .config import INBOX, VENDOR_STATEMENTS
from .extract import parse_text, pdf_text
from .ledger import Ledger
from .mail_intake import known_senders


def held_invoices(audit: Audit) -> dict[tuple[str, str], dict]:
    """Invoices we received but stopped in the AP checks: (vendor, number) -> what and why."""
    out = {}
    for e in audit.exceptions():
        if not e["natural_key"].startswith("ap:"):
            continue
        name = e["source"].split("|")[0]
        try:
            d = parse_text(pdf_text(INBOX / name))
        except (ValueError, OSError):
            continue                                       # a scan nobody could read: its number is unknown
        out[(norm(d.vendor_name), norm(d.number))] = {"exception": e["id"], "kind": e["kind"], "entity": e["entity"], "doc": d, "file": name}
    return out


def read(path) -> tuple[dict, list[dict]]:
    with open(path, newline="", encoding="utf-8") as f:
        meta = dict(x.strip().split("=", 1) for x in f.readline().lstrip("# ").split(";"))
        return meta, list(csv.DictReader(f))


def run(L: Ledger, audit: Audit, run_id: str) -> list[dict]:
    held, out = held_invoices(audit), []
    vendors = {norm(name): (ent, name) for ent, name in known_senders(L).values()}
    for path in sorted(VENDOR_STATEMENTS.glob("*.csv")):
        meta, lines = read(path)
        hit = vendors.get(norm(meta["vendor"]))
        if not hit:
            audit.exception(run_id, f"vst:{path.name}", "statement_unknown_vendor", "GROUP", "medium", f"{path.name}: vendor '{meta['vendor']}' is not in the master", "")
            continue
        ent, vendor = hit
        cid, upto = L.company(ent), meta["date"]
        pid = L.o.one("res.partner", [["name", "=", vendor], ["company_id", "=", cid]])["id"]
        ours = L.o.search_read("account.move", [["company_id", "=", cid], ["partner_id", "=", pid], ["state", "=", "posted"],
                                                ["move_type", "in", ["in_invoice", "in_refund"]], ["invoice_date", "<=", upto]],
                               ["ref", "amount_total", "amount_residual", "move_type", "invoice_date"], company=cid)
        sign = lambda m: -1 if m["move_type"] == "in_refund" else 1
        book = {norm(m["ref"]): m for m in ours}
        open_ours = round(sum(sign(m) * m["amount_residual"] for m in ours), 2)
        paid_ours = round(sum(sign(m) * (m["amount_total"] - m["amount_residual"]) for m in ours), 2)
        rows, explained, paid_theirs = [], 0.0, 0.0
        seen = set()
        for ln in lines:
            amt = float(ln["amount"])
            if ln["type"] == "payment":
                paid_theirs -= amt
                continue
            k = norm(ln["number"])
            seen.add(k)
            m, h = book.get(k), held.get((norm(vendor), k))
            if m and abs(sign(m) * m["amount_total"] - amt) < 0.005:
                st, gap = "agreed", 0.0
            elif m:
                st, gap = "amount differs", round(amt - sign(m) * m["amount_total"], 2)
            elif h:
                st, gap = f"held by us (E-{h['exception']} {h['kind']})", amt
            else:
                st, gap = ("credit note not booked" if amt < 0 else "invoice not received"), amt
            explained += gap
            rows.append({"number": ln["number"], "date": ln["date"], "statement": amt, "ours": round(sign(m) * m["amount_total"], 2) if m else None, "status": st, "gap": gap})
            if st in ("amount differs", "credit note not booked", "invoice not received"):
                kind = {"amount differs": "statement_amount_differs", "credit note not booked": "statement_missing_credit_note",
                        "invoice not received": "statement_missing_invoice"}[st]
                todo = {"statement_amount_differs": "compare with the signed invoice and PO, then ask for a correction",
                        "statement_missing_credit_note": "ask for the credit note: we would overpay without it",
                        "statement_missing_invoice": "ask for a copy; the cost is accrued at month end"}[kind]
                audit.exception(run_id, f"vst:{vendor}:{ln['number']}", kind, ent, "medium",
                                f"{vendor} statement {upto}: {ln['number']} {amt:,.2f} {meta['currency']}, {st}"
                                + (f" (ours {rows[-1]['ours']:,.2f})" if m else ""), todo, gap, meta["currency"], path.name)
        for k, m in book.items():
            if k not in seen and m["amount_residual"]:
                rows.append({"number": m["ref"], "date": m["invoice_date"], "statement": None, "ours": sign(m) * m["amount_total"],
                             "status": "not on the statement", "gap": -sign(m) * m["amount_residual"]})
                explained -= sign(m) * m["amount_residual"]
        pay_gap = round(paid_ours - round(paid_theirs, 2), 2)     # we paid, the vendor has not recorded it yet (or the reverse)
        theirs = float(meta["closing"])
        unexplained = round(theirs - open_ours - explained - pay_gap, 2)
        if abs(unexplained) >= 0.01:
            audit.exception(run_id, f"vst:{vendor}:proof", "statement_unexplained", ent, "high",
                            f"{vendor} statement {upto}: {unexplained:+,.2f} {meta['currency']} not explained", "", unexplained, meta["currency"], path.name)
        out.append({"entity": ent, "vendor": vendor, "currency": meta["currency"], "date": upto, "vendor_balance": theirs, "our_balance": open_ours,
                    "payments_in_transit": pay_gap, "explained": round(explained, 2), "unexplained": unexplained, "rows": rows})
    audit.resolve_stale(run_id, "vst:")
    return out
