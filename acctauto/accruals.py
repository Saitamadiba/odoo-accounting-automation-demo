"""Accruals: costs of the month that have no booked invoice. Reversed on the first day of the next month.

Four kinds of evidence, each shown line by line:
  receipt    goods or services received on a PO and not billed (PO price)
  statement  an invoice on the vendor's statement that never reached us
  held       an invoice stopped in AP for a formal error (arithmetic, VAT rate), from a known vendor
  contract   recurring cost from policy.json (audit fee)
Never accrued by the bot: duplicates, unknown vendors, and invoices under suspicion of fraud. They are listed instead.
"""
from __future__ import annotations

import json
from datetime import date

from . import vat
from .ap import AP, norm
from .audit import Audit
from .config import CLOSE_DATE, ENTITIES, convert, load_policy
from .ledger import Ledger
from .vendor_statements import held_invoices

FORMAL = ("arithmetic", "vat_rate")


def collect(L: Ledger, audit: Audit, run_id: str, statements: list[dict]) -> tuple[dict, list[dict]]:
    ap, items, left_out = AP(L, audit, run_id), {e: [] for e in ENTITIES}, []
    taken = set()

    def add(ent, kind, vendor_id, vendor, text, amount, ccy, account=None):
        account = account or ap.coding(ent, L.company(ent), vendor_id)[0]
        if not account:
            left_out.append({"entity": ent, "text": text, "why": "no account: the vendor has no booking history"})
            return
        items[ent].append({"kind": kind, "vendor": vendor, "text": text, "amount": amount, "currency": ccy, "account": account,
                           "base": round(convert(amount, ccy, ENTITIES[ent]["currency"], CLOSE_DATE), 2)})

    for ent in ENTITIES:
        for ln in L.o.search_read("purchase.order.line", [["company_id", "=", L.company(ent)], ["state", "in", ["purchase", "done"]]],
                                  ["name", "order_id", "partner_id", "qty_received", "qty_invoiced", "price_unit", "currency_id"], company=L.company(ent)):
            q = ln["qty_received"] - ln["qty_invoiced"]
            if q > 1e-9:
                add(ent, "receipt", ln["partner_id"][0], ln["partner_id"][1], f"{ln['order_id'][1].split(' ')[0]}: {ln['name']}, {q:g} received, not billed",
                    round(q * ln["price_unit"], 2), ln["currency_id"][1])
    for s in statements:
        vid = next(v["id"] for v in ap.vendors[s["entity"]] if v["name"] == s["vendor"])
        for r in s["rows"]:
            if r["status"] == "invoice not received" and in_period(r["date"]):
                # a vendor with VAT on its invoices states gross; only the net is a cost
                home, theirs = ENTITIES[s["entity"]]["country"], next(v["country_code"] for v in ap.vendors[s["entity"]] if v["id"] == vid)
                net = r["statement"] / (1 + vat.period(home, date.fromisoformat(r["date"]))["standard"] / 100 if home == theirs else 1)
                add(s["entity"], "statement", vid, s["vendor"], f"{r['number']} on the vendor statement, not received", round(net, 2), s["currency"])
    for (vendor, number), h in held_invoices(audit).items():
        d, ent = h["doc"], h["entity"]
        v = next((x for x in ap.vendors.get(ent, []) if norm(x["name"]) == vendor), None)
        if d.po and v:
            continue                                       # the receipt on the PO is the evidence, at the agreed price
        if h["kind"] in FORMAL and v and d.net is not None and in_period(d.invoice_date.isoformat()):
            if (vendor, number) not in taken:
                taken.add((vendor, number))
                add(ent, "held", v["id"], v["name"], f"{d.number} held for {h['kind']} (E-{h['exception']}), net amount", d.net, d.currency)
        elif h["kind"] != "duplicate":
            left_out.append({"entity": ent, "text": f"{d.vendor_name} {d.number} {d.net:,.2f} {d.currency}", "why": f"{h['kind']} (E-{h['exception']}): decide by hand"})
    for c in load_policy()["recurring_accruals"]:
        add(c["entity"], "contract", None, "", c["text"], c["amount"], ENTITIES[c["entity"]]["currency"], L.acc(c["entity"], c["account"]))
    return items, left_out


def in_period(d: str) -> bool:
    return d[:7] == CLOSE_DATE.isoformat()[:7]


def run(L: Ledger, audit: Audit, run_id: str, statements: list[dict]) -> dict:
    from .monthend import _draft_entry_proposal
    items, left_out = collect(L, audit, run_id, statements)
    res = {"left_out": left_out}
    for ent, rows in items.items():
        nk, total = f"accr:{ent}:2026-11", round(sum(r["base"] for r in rows), 2)
        prior = audit.proposal(nk)
        if prior and prior["status"] in ("proposed", "approved"):
            pay = json.loads(prior["payload"])
            res[ent] = {"rows": pay["rows"], "total": pay["total"], "status": prior["status"], "left_to_accrue": round(total - pay["total"], 2)}
            continue
        res[ent] = {"rows": rows, "total": total, "status": "proposed" if rows else "nothing to book", "left_to_accrue": 0.0}
        if rows:
            lines = [{"account": r["account"], "debit": r["base"], "name": r["text"]} for r in rows]
            lines.append({"account": L.acc(ent, "accrued"), "credit": total, "name": "Accrued costs November 2026"})
            _draft_entry_proposal(L, audit, run_id, nk, ent, f"Accruals {ent} Nov 2026: {len(rows)} items, {total:,.2f} {ENTITIES[ent]['currency']}",
                                  "Accruals 2026-11", lines, "received by the close date and not booked; reversed 2026-12-01",
                                  extra={"reverse_on": "2026-12-01", "rows": rows, "total": total})
    return res
