"""Accounts payable: inbox PDFs -> validated DRAFT vendor bills in Odoo, or exceptions.

Controls, in order (an invoice is drafted only if every one passes):
  capture       text layer present (scans: two local readers must agree, see local_scan.py), required fields found
  entity        the 'bill to' is one of the group's companies
  vendor        known vendor of that company (VAT ID, then exact name)
  bank details  bank account on the invoice = the one in the vendor master (else HOLD: call back)
  arithmetic    lines = net, net x rate = VAT, net + VAT = total
  VAT rate      valid for the two countries on the invoice date (rules/vat_rates.json)
  duplicate     same vendor + same normalised number already in Odoo (any state) or earlier in this inbox
  PO            PO exists, same vendor and currency; price <= PO price + 2 %; billed qty <= received
                and not yet billed (3-way); without a PO, coding comes from the vendor's history
  Odoo total    the draft's total as computed by Odoo equals the invoice total, else the draft is removed
"""
from __future__ import annotations

import base64
import json
import re
from collections import Counter
from difflib import SequenceMatcher

from . import vat
from .audit import Audit
from .config import ENTITIES, INBOX, TOL, approver_role, convert
from .extract import InvoiceDoc, extract, sha256_file
from .ledger import Ledger, currency_id


def norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


class AP:
    def __init__(self, L: Ledger, audit: Audit, run_id: str):
        self.L, self.o, self.audit, self.run_id = L, L.o, audit, run_id
        self.vendors = {k: self._vendors(k) for k in ENTITIES}
        self.seen_in_run: dict[tuple[str, int, str], str] = {}
        self.stats = Counter()

    def _vendors(self, ent):
        cid = self.L.company(ent)
        rows = self.o.search_read("res.partner", [["company_id", "=", cid], ["supplier_rank", ">", 0]],
                                  ["id", "name", "ref", "bank_ids", "country_code"], company=cid)
        banks = {b["id"]: b["acc_number"] for b in self.o.search_read(
            "res.partner.bank", [["partner_id", "in", [r["id"] for r in rows]]], ["acc_number"], company=cid)}
        for r in rows:
            r["banks"] = [banks[b] for b in r["bank_ids"] if b in banks]
        return rows

    # ------------------------------------------------------------------------------------------
    def run(self):
        done = {r["source_sha256"]: r["source"] for r in self.audit.proposals(kind="ap_bill")}
        for pdf in sorted(INBOX.glob("*.pdf")):
            sha = sha256_file(pdf)
            if sha in done and done[sha] != pdf.name:     # the very same file under another name
                self.fail(pdf, sha, [("duplicate", f"identical file to {done[sha]}, already processed (re-sent copy)")])
                continue
            if sha in done:
                self.stats["already_drafted"] += 1
                continue
            self.process(pdf, sha)
            done = {r["source_sha256"]: r["source"] for r in self.audit.proposals(kind="ap_bill")}
        self.audit.resolve_stale(self.run_id, "ap:")
        return dict(self.stats)

    def fail(self, pdf, sha, reasons, ent=None, doc: InvoiceDoc | None = None, vendor: str = ""):
        kind = reasons[0][0]
        sev = "high" if kind in ("bank_details_changed", "duplicate") else "medium"
        title = f"{pdf.name}: {reasons[0][1]}"
        detail = "\n".join(f"- [{k}] {m}" for k, m in reasons)
        amt = doc.total if doc else None
        self.audit.exception(self.run_id, f"ap:{pdf.name}", kind, ent or "?", sev, title, detail, amt,
                             doc.currency if doc else None, source=f"{pdf.name}|vendor={vendor}|sha256={sha[:16]}")
        self.stats["exceptions"] += 1

    def process(self, pdf, sha):
        try:
            doc = extract(pdf)
        except Exception as e:  # noqa: BLE001 - any capture failure goes to a person
            return self.fail(pdf, sha, [("no_text_layer" if "text layer" in str(e) else "capture", str(e))])
        reasons = []
        for f in ("number", "invoice_date", "currency", "total", "bill_to"):
            if not getattr(doc, f):
                reasons.append(("capture", f"field '{f}' not found"))
        if reasons:
            return self.fail(pdf, sha, reasons, doc=doc)
        ent = next((k for k, e in ENTITIES.items() if norm(e["name"]) == norm(doc.bill_to)), None)
        if not ent:
            return self.fail(pdf, sha, [("entity", f"bill-to '{doc.bill_to}' is not a group company")], doc=doc)
        cid = self.L.company(ent)

        vendor = None
        if doc.vendor_vat:
            vendor = next((v for v in self.vendors[ent] if norm(v["ref"]) == norm(doc.vendor_vat)), None)
        if not vendor:
            vendor = next((v for v in self.vendors[ent] if norm(v["name"]) == norm(doc.vendor_name)), None)
        if not vendor:
            close = max(self.vendors[ent], key=lambda v: SequenceMatcher(None, v["name"], doc.vendor_name).ratio())
            return self.fail(pdf, sha, [("unknown_vendor",
                                         f"'{doc.vendor_name}' (VAT {doc.vendor_vat or '-'}) is not in {ENTITIES[ent]['name']}'s vendor master; "
                                         f"closest name: '{close['name']}'. Onboard the vendor (KYC, bank details) before booking.")], ent, doc)

        if norm(doc.iban) not in {norm(b) for b in vendor["banks"]}:
            reasons.append(("bank_details_changed",
                            f"bank account on the invoice {doc.iban} differs from the vendor master. HOLD: confirm by calling "
                            f"{vendor['name']} on the number in the master file, not one printed on the invoice."
                            + (f" Invoice says: '{doc.note}'" if doc.note else "")))

        lines_sum = round(sum(a for _, _, _, a in doc.lines), 2)
        for desc, q, u, a in doc.lines:
            if abs(round(q * u, 2) - a) > TOL["arith_abs"]:
                reasons.append(("arithmetic", f"line '{desc}': {q} x {u} = {q * u:.2f}, printed {a:.2f}"))
        if doc.net is None or abs(lines_sum - doc.net) > TOL["arith_abs"]:
            reasons.append(("arithmetic", f"lines add up to {lines_sum:.2f}, net printed {doc.net}"))
        if doc.net is not None and doc.vat is not None and abs(round(doc.net * (doc.vat_rate or 0) / 100, 2) - doc.vat) > TOL["arith_abs"]:
            reasons.append(("arithmetic", f"VAT {doc.vat_rate} % of {doc.net:.2f} is {doc.net * doc.vat_rate / 100:.2f}, printed {doc.vat:.2f}"))
        if doc.net is not None and doc.vat is not None and abs(doc.net + doc.vat - doc.total) > TOL["arith_abs"]:
            reasons.append(("arithmetic", f"net {doc.net:.2f} + VAT {doc.vat:.2f} = {doc.net + doc.vat:.2f}, total printed {doc.total:.2f}"))

        try:
            allowed, why = vat.allowed(ENTITIES[ent]["country"], vendor["country_code"] or "?", doc.invoice_date)
            if (doc.vat_rate or 0.0) not in allowed:
                reasons.append(("vat_rate", f"VAT rate {doc.vat_rate:g} % is not valid here (allowed: {', '.join(f'{x:g}' for x in sorted(allowed))} %; {why})"))
        except KeyError as e:
            reasons.append(("vat_rate", str(e)))

        # crash recovery: a draft this bot made from this very file (sha in its narration) is adopted, not duplicated
        mine = self.o.search_read("account.move", [["company_id", "=", cid], ["move_type", "=", "in_invoice"],
                                                   ["state", "=", "draft"], ["narration", "ilike", sha[:16]], ["create_uid", "=", self.o.uid]],
                                  ["id", "amount_total", "ref"], company=cid)
        if mine:
            m = mine[0]
            if abs(m["amount_total"] - doc.total) > TOL["arith_abs"]:
                return self.fail(pdf, sha, [("odoo_total", f"draft {m['id']} left by an interrupted run shows {m['amount_total']:.2f}, invoice says {doc.total:.2f}")], ent, doc)
            seal = self.L.seal(ent, m["id"])
            self.audit.propose(self.run_id, f"ap_bill:{ent}:{vendor['id']}:{norm(doc.number)}", "ap_bill", ent,
                               f"Bill {doc.number} {vendor['name']} {doc.total:,.2f} {doc.currency} (recovered draft)",
                               doc.total, doc.currency, seal["role"], pdf.name, sha, "recovered after interrupted run",
                               {"move_id": m["id"], "partner_id": vendor["id"], "ref": m["ref"], "amount_total": round(m["amount_total"], 2),
                                "currency": doc.currency, "invoice_date": doc.invoice_date.isoformat(), "fingerprint": seal["fingerprint"]}, "account.move", m["id"])
            self.stats["recovered"] += 1
            return
        key = (ent, vendor["id"], norm(doc.number))
        existing = self.o.search_read("account.move", [["company_id", "=", cid], ["move_type", "=", "in_invoice"],
                                                       ["partner_id", "=", vendor["id"]], ["state", "!=", "cancel"]],
                                      ["id", "name", "ref", "state", "amount_total", "invoice_date"], company=cid)
        dup = next((m for m in existing if norm(m["ref"]) == norm(doc.number)), None)
        if dup:
            reasons.insert(0, ("duplicate", f"vendor invoice {doc.number} is already in Odoo as {dup['name'] or 'draft'} "
                                            f"(ref {dup['ref']}, {dup['state']}, {dup['amount_total']:.2f}, {dup['invoice_date']})"))
        elif key in self.seen_in_run:
            reasons.insert(0, ("duplicate", f"same vendor invoice number as {self.seen_in_run[key]} in this inbox (re-sent copy)"))
        self.seen_in_run.setdefault(key, pdf.name)

        if doc.currency != ENTITIES[ent]["currency"] and doc.currency not in ("EUR", "USD", "GBP"):
            reasons.append(("currency", f"currency {doc.currency} not supported"))

        po_lines = None
        if doc.po:
            pos = self.o.search_read("purchase.order", [["name", "=", doc.po], ["company_id", "=", cid]],
                                     ["id", "partner_id", "currency_id", "state"], company=cid)
            if not pos:
                reasons.append(("po", f"PO {doc.po} not found in {ENTITIES[ent]['name']}"))
            else:
                po = pos[0]
                if po["partner_id"][0] != vendor["id"]:
                    reasons.append(("po", f"PO {doc.po} belongs to {po['partner_id'][1]}"))
                if po["currency_id"][1] != doc.currency:
                    reasons.append(("currency_mismatch", f"invoice in {doc.currency}, PO {doc.po} in {po['currency_id'][1]}"))
                po_lines = self.o.search_read("purchase.order.line", [["order_id", "=", po["id"]]],
                                              ["id", "name", "product_qty", "qty_received", "qty_invoiced", "price_unit",
                                               "taxes_id", "product_id"], company=cid, order="id")
                if len(po_lines) != len(doc.lines):
                    reasons.append(("po", f"{len(doc.lines)} invoice lines vs {len(po_lines)} PO lines"))
                for (desc, q, u, _), pl in zip(doc.lines, po_lines):
                    if u > pl["price_unit"] * (1 + TOL["po_price_pct"] / 100) + 1e-9:
                        reasons.append(("price_over_po", f"'{desc}': unit price {u:.2f} vs PO {pl['price_unit']:.2f} "
                                                         f"(+{(u / pl['price_unit'] - 1) * 100:.1f} %, tolerance {TOL['po_price_pct']} %)"))
                    open_qty = pl["qty_received"] - pl["qty_invoiced"]
                    if q > open_qty + TOL["po_qty_over"] + 1e-9:
                        reasons.append(("qty_over_receipt", f"'{desc}': billed {q:g}, received {pl['qty_received']:g}, "
                                                            f"already billed {pl['qty_invoiced']:g} -> open {open_qty:g} (3-way match fails)"))
        if reasons:
            return self.fail(pdf, sha, reasons, ent, doc, vendor=vendor["name"])
        return self.draft(pdf, sha, ent, cid, vendor, doc, po_lines)

    def coding(self, ent, cid, vendor_id):
        rows = self.o.search_read("account.move.line", [["company_id", "=", cid], ["partner_id", "=", vendor_id],
                                                        ["move_id.move_type", "=", "in_invoice"], ["parent_state", "=", "posted"],
                                                        ["display_type", "=", "product"]], ["account_id"], company=cid)
        c = Counter(r["account_id"][0] for r in rows)
        return (c.most_common(1)[0][0], f"vendor history ({c.most_common(1)[0][1]} earlier lines)") if c else (None, "")

    def draft(self, pdf, sha, ent, cid, vendor, doc, po_lines):
        tax_name = {19.0: "19% I", 7.0: "7% I"}.get(doc.vat_rate or 0.0)
        tax = []
        if tax_name:
            tax = [t["id"] for t in self.o.search_read("account.tax", [["company_id", "=", cid], ["name", "=", tax_name],
                                                                     ["type_tax_use", "=", "purchase"]], ["id"], company=cid)][:1]
        il, rule = [], ""
        if po_lines:
            rule = "PO + receipt (3-way)"
            for (desc, q, u, _), pl in zip(doc.lines, po_lines):
                il.append((0, 0, {"name": desc, "quantity": q, "price_unit": u, "purchase_line_id": pl["id"],
                                  "product_id": pl["product_id"][0], "tax_ids": [(6, 0, pl["taxes_id"] or tax)]}))
        else:
            acc, why = self.coding(ent, cid, vendor["id"])
            if not acc:
                return self.fail(pdf, sha, [("coding", "no PO and no booking history for this vendor: code it by hand")], ent, doc)
            rule = f"no PO; account from {why}"
            for desc, q, u, _ in doc.lines:
                il.append((0, 0, {"name": desc, "quantity": q, "price_unit": u, "account_id": acc, "tax_ids": [(6, 0, tax)]}))
        vals = {"move_type": "in_invoice", "partner_id": vendor["id"], "ref": doc.number,
                "invoice_date": doc.invoice_date.isoformat(), "currency_id": currency_id(self.o, doc.currency),
                "invoice_line_ids": il,
                "narration": f"Drafted by acctauto from {pdf.name} (sha256 {sha[:16]}), extractor {doc.extractor}, rule: {rule}. "
                             f"Not posted: needs approval."}
        if doc.due_date:
            vals["invoice_date_due"] = doc.due_date.isoformat()
        mid = self.o.create("account.move", vals, company=cid)
        m = self.o.search_read("account.move", [["id", "=", mid]], ["amount_total", "amount_untaxed", "state"], company=cid)[0]
        if abs(m["amount_total"] - doc.total) > TOL["arith_abs"]:
            self.o.x("account.move", "unlink", [mid], context=self.L.ctx(ent))
            return self.fail(pdf, sha, [("odoo_total", f"Odoo computes {m['amount_total']:.2f}, invoice says {doc.total:.2f}: draft removed")], ent, doc)
        self.o.create("ir.attachment", {"name": pdf.name, "res_model": "account.move", "res_id": mid,
                                        "datas": base64.b64encode(pdf.read_bytes()).decode(), "mimetype": "application/pdf"}, company=cid)
        seal = self.L.seal(ent, mid)
        payload = {"move_id": mid, "partner_id": vendor["id"], "ref": doc.number, "amount_total": round(m["amount_total"], 2),
                   "currency": doc.currency, "invoice_date": doc.invoice_date.isoformat(), "fingerprint": seal["fingerprint"]}
        label = " (AI-extracted: compare with the image)" if doc.extractor != "parser" else ""
        self.audit.propose(self.run_id, f"ap_bill:{ent}:{vendor['id']}:{norm(doc.number)}", "ap_bill", ent,
                           f"Bill {doc.number} {vendor['name']} {doc.total:,.2f} {doc.currency}{label}",
                           doc.total, doc.currency, seal["role"], pdf.name, sha, rule, payload,
                           "account.move", mid)
        self.stats["drafted"] += 1


def payable(L: Ledger, audit: Audit, ent: str, horizon: str) -> tuple[list[dict], list]:
    """Posted, open vendor bills due by `horizon`, vendor not on hold; and what was left out, with the reason."""
    o, cid = L.o, L.company(ent)
    held_vendors = {r["source"].split("|vendor=")[1].split("|")[0]
                    for r in audit.exceptions(kind="bank_details_changed", entity=ent)}
    being_paid = {t for r in audit.proposals() if r["kind"] == "bank_match" and r["status"] in ("proposed", "approved")
                  for t in json.loads(r["payload"])["targets"]}
    items, skipped = [], []
    for ln in L.open_items(ent, ("liability_payable",), fields=["journal_id"]):
        if ln["amount_residual"] >= 0 or (ln["date_maturity"] or "9999") > horizon:
            continue
        if ln["account_id"][0] == (L.acc(ent, "ic_payable") if "ic_payable" in ENTITIES[ent]["acc"] else -1):
            skipped.append((ln["move_name"], "intercompany: settled by netting, not in the vendor run"))
            continue
        vendor = ln["partner_id"][1]
        if ln["id"] in being_paid:
            skipped.append((ln["move_name"], "already paid per the bank statement (match awaiting approval)"))
            continue
        if vendor in held_vendors:
            skipped.append((ln["move_name"], f"{vendor}: on hold (bank details change not verified)"))
            continue
        items.append({"bill": ln["move_name"], "ref": ln["ref"], "vendor": vendor, "due": ln["date_maturity"],
                      "currency": ln["currency_id"][1], "amount": round(-ln["amount_residual_currency"], 2)})
    return items, skipped


def still_payable(L: Ledger, audit: Audit, ent: str, pay: dict) -> None:
    """On approval: every bill in the run must still be open for the same amount, and its vendor not on hold."""
    now = payable(L, audit, ent, pay["horizon"])[0]
    gone = [i["bill"] for i in pay["items"] if i not in now]
    if gone:
        raise ValueError(f"{', '.join(gone)} paid, changed or on hold since the payment run was prepared: re-run")


def payment_run(L: Ledger, audit: Audit, run_id: str, ent: str, pay_date: str, horizon: str):
    """Propose a payment run for one date."""
    items, skipped = payable(L, audit, ent, horizon)
    nk = f"payrun:{ent}:{pay_date}"
    old = audit.proposal(nk)
    if old and old["status"] == "approved":
        return {"items": 0, "skipped": skipped, "note": f"payment run for {pay_date} already released (P-{old['id']}): new bills wait for the next run"}
    if not items:
        return {"items": 0, "skipped": skipped}
    base = ENTITIES[ent]["currency"]
    from datetime import date as _d
    total = round(sum(convert(i["amount"], i["currency"], base, _d.fromisoformat(pay_date)) for i in items), 2)
    payload = {"pay_date": pay_date, "horizon": horizon, "items": items, "skipped": skipped, "total_base": total}
    if old and old["status"] == "proposed":
        if json.loads(old["payload"])["items"] == items:
            return {"items": len(items), "skipped": skipped}
        audit.decide(old["id"], "superseded", "acctauto", "bills changed: replaced by a new payment run proposal")
        audit.db.execute("UPDATE proposals SET natural_key=natural_key||'#'||id WHERE id=?", (old["id"],))
        audit.db.commit()
    audit.propose(run_id, nk, "payment_run", ent, f"Payment run {ent} {pay_date}: {len(items)} bills, {total:,.2f} {base}",
                  total, base, approver_role(total), "odoo", "", "due by horizon, vendor not on hold, not already paid", payload)
    return {"items": len(items), "skipped": skipped}
