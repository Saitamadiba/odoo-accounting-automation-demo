"""Group accounts: translate the GmbH into USD, eliminate intercompany items, prove the result.

The entries live in a consolidation file, not in either company's books: an elimination exists only at group
level. Only what both companies agree on is eliminated. A disagreement stays visible as its own line and
keeps the pack in DRAFT: it is never forced to zero.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date, timedelta

from .audit import Audit, digest
from .config import CLOSE_DATE, ENTITIES, OUT, PERIOD_START, usd_per
from .ledger import Ledger

CAPTION = {"asset_cash": "Cash", "asset_receivable": "Trade receivables", "asset_current": "Other current assets", "asset_prepayments": "Other current assets",
           "asset_fixed": "Fixed assets", "asset_non_current": "Fixed assets", "liability_payable": "Trade payables", "liability_current": "Other current liabilities",
           "liability_credit_card": "Other current liabilities", "liability_non_current": "Non-current liabilities", "equity": "Share capital",
           "equity_unaffected": "Retained earnings", "income": "Revenue", "income_other": "Other income", "expense": "Operating expenses",
           "expense_direct_cost": "Cost of sales", "expense_depreciation": "Depreciation"}
ORDER = ["Cash", "Trade receivables", "Intercompany receivable", "Other current assets", "Fixed assets", "Trade payables", "Intercompany payable",
         "Other current liabilities", "Deferred revenue", "Non-current liabilities", "Share capital", "Retained earnings", "Translation difference (CTA)",
         "Revenue", "Intercompany revenue", "Other income", "Cost of sales", "Operating expenses", "Intercompany expense", "Depreciation",
         "Currency result", "Exchange difference on eliminations"]
PL = set(ORDER[ORDER.index("Revenue"):])


def average_rate(ccy: str, y: int, m: int) -> float:
    """Daily average of the month's rates, up to the close date."""
    d, end, rates = date(y, m, 1), CLOSE_DATE, []
    while d.month == m and d <= end:
        rates.append(usd_per(ccy, d))
        d += timedelta(days=1)
    return sum(rates) / len(rates)


def lines(L: Ledger, ent: str) -> list[dict]:
    """Posted balances to the close date by caption and month, in company currency (debit positive)."""
    cid, o, acc = L.company(ent), L.o, ENTITIES[ent]["acc"]
    types = {a["id"]: a for a in o.search_read("account.account", [["company_ids", "in", [cid]]], ["code", "account_type"], company=cid)}
    fx = set(L.fx_accounts(ent))
    ic_bs = L.acc(ent, "ic_receivable" if ent == "GMBH" else "ic_payable")
    ic_partner = {p["id"] for p in o.search_read("res.partner", [["company_id", "=", cid], ["ref", "like", "IC-"]], ["id"], company=cid)}
    rows = defaultdict(float)
    dom = [["company_id", "=", cid], ["parent_state", "=", "posted"], ["date", "<=", CLOSE_DATE.isoformat()]]
    for r in o.x("account.move.line", "read_group", dom, ["balance:sum"], ["account_id", "partner_id", "date:month"], context=L.ctx(ent), lazy=False):
        if not r["balance"]:
            continue
        a, partner = r["account_id"][0], r["partner_id"][0] if r["partner_id"] else None
        month = r["__range"]["date:month"]["from"][:7]
        t = types[a]["account_type"]
        cap = CAPTION[t]
        if a == ic_bs:
            cap = "Intercompany receivable" if ent == "GMBH" else "Intercompany payable"
        elif types[a]["code"] == acc["allowance"]:
            cap = "Trade receivables"                      # shown net of the allowance
        elif a in fx:
            cap = "Currency result"
        elif ent == "INC" and types[a]["code"] == acc["deferred"]:
            cap = "Deferred revenue"
        elif partner in ic_partner and t.startswith("income"):
            cap = "Intercompany revenue"
        elif partner in ic_partner and t.startswith("expense"):
            cap = "Intercompany expense"
        rows[(cap, month)] += r["balance"]
    return [{"caption": c, "month": m, "balance": round(v, 2)} for (c, m), v in rows.items()]


def ic_documents(L: Ledger) -> list[dict]:
    """Intercompany invoices as each side booked them, matched on the invoice number."""
    o, out = L.o, {}
    for ent, mtype in (("GMBH", "out_invoice"), ("INC", "in_invoice")):
        cid = L.company(ent)
        for m in o.search_read("account.move", [["company_id", "=", cid], ["move_type", "=", mtype], ["state", "=", "posted"], ["partner_id.ref", "like", "IC-"],
                                                ["date", "<=", CLOSE_DATE.isoformat()]], ["name", "ref", "amount_total", "amount_total_signed", "amount_residual", "date"], company=cid):
            k = m["name"] if ent == "GMBH" else m["ref"]
            out.setdefault(k, {})[ent] = m
    return [{"invoice": k, **v} for k, v in sorted(out.items())]


def translate(rows: list[dict], ccy: str) -> tuple[dict, dict, float]:
    """Balance sheet at closing rate, income at each month's average, equity at the rate of its month (first day)."""
    ytd, month, analytic = defaultdict(float), defaultdict(float), 0.0
    closing, this = usd_per(ccy, CLOSE_DATE), PERIOD_START.isoformat()[:7]
    for r in rows:
        y, m = int(r["month"][:4]), int(r["month"][5:])
        if ccy == "USD":
            rate = 1.0
        elif r["caption"] in PL:
            rate = average_rate(ccy, y, m)
        elif r["caption"] in ("Share capital", "Retained earnings"):
            rate = usd_per(ccy, date(y, m, 1))
        else:
            rate = closing
        ytd[r["caption"]] += r["balance"] * rate
        if r["caption"] in PL or r["caption"] in ("Share capital", "Retained earnings"):
            analytic += r["balance"] * (closing - rate)
        if r["caption"] in PL and r["month"] == this:
            month[r["caption"]] += r["balance"] * rate
    return ytd, month, analytic


def prepare(L: Ledger, audit: Audit, run_id: str) -> dict:
    waiting = [f"P-{p['id']}" for p in audit.proposals(status="proposed") if p["kind"] in ("ap_bill", "journal", "bank_match", "processor_payout")]
    if waiting:
        return {"status": "waiting", "note": f"{len(waiting)} entries are not approved yet: the group accounts are built after they are posted"}
    return propose(audit, run_id, compute(L))


def compute(L: Ledger) -> dict:
    src = {e: lines(L, e) for e in ENTITIES}
    inc, inc_m, _ = translate(src["INC"], "USD")
    ger, ger_m, analytic = translate(src["GMBH"], "EUR")
    plug = -sum(ger.values())
    ger["Translation difference (CTA)"] = plug
    local = defaultdict(float)
    for r in src["GMBH"]:
        local[r["caption"]] += r["balance"]
    elim, elim_m, entries = defaultdict(float), defaultdict(float), []
    closing, this = usd_per("EUR", CLOSE_DATE), PERIOD_START.isoformat()[:7]

    def book(text, sides, in_month):
        assert abs(sum(v for _, v in sides)) < 0.005
        for cap, v in sides:
            elim[cap] += v
            if in_month and cap in PL:
                elim_m[cap] += v
            entries.append({"entry": text, "caption": cap, "debit": round(max(v, 0), 2), "credit": round(max(-v, 0), 2)})

    for d in ic_documents(L):
        g, i = d.get("GMBH"), d.get("INC")
        if not (g and i):
            continue
        eur = min(g["amount_total"], i["amount_total"])
        y, m = int(g["date"][:4]), int(g["date"][5:7])
        rev, exp = round(eur * average_rate("EUR", y, m), 2), round(abs(i["amount_total_signed"]) * eur / i["amount_total"], 2)
        book(f"Income and expense {d['invoice']} ({eur:,.2f} EUR agreed)",
             [("Intercompany revenue", rev), ("Intercompany expense", -exp), ("Exchange difference on eliminations", round(exp - rev, 2))], g["date"][:7] == this)
        open_eur = min(g["amount_residual"], i["amount_residual"])
        if open_eur > 0.005:
            usd = round(open_eur * closing, 2)
            book(f"Balance {d['invoice']} ({open_eur:,.2f} EUR agreed)", [("Intercompany payable", usd), ("Intercompany receivable", -usd)], False)
    table, month = [], []
    for c in ORDER:
        vals = [inc.get(c, 0.0), local.get(c, 0.0), ger.get(c, 0.0), elim.get(c, 0.0)]
        if any(abs(v) >= 0.005 for v in vals):
            table.append({"caption": c, "inc": round(vals[0], 2), "gmbh_eur": round(vals[1], 2), "gmbh_usd": round(vals[2], 2), "elimination": round(vals[3], 2),
                          "group": round(vals[0] + vals[2] + vals[3], 2)})
        mv = inc_m.get(c, 0.0) + ger_m.get(c, 0.0) + elim_m.get(c, 0.0)
        if c in PL and abs(mv) >= 0.005:
            month.append({"caption": c, "group": round(mv, 2)})
    left = {r["caption"]: r["group"] for r in table if r["caption"].startswith("Intercompany") and abs(r["group"]) >= 1.0}
    total = round(sum(r["group"] for r in table), 2)
    res = {"table": table, "month": month, "entries": entries, "cta": round(plug, 2), "cta_proof": round(analytic, 2),
           "group_sums_to": total, "result_ytd": round(-sum(r["group"] for r in table if r["caption"] in PL), 2),
           "result_month": round(-sum(r["group"] for r in month), 2), "not_eliminated": left,
           "pack": "DRAFT: intercompany differences open" if left else "FINAL",
           "rates": {"closing": closing, "average_month": round(average_rate("EUR", CLOSE_DATE.year, CLOSE_DATE.month), 6)}}
    res["digest"] = digest([table, entries])
    return res


def propose(audit: Audit, run_id: str, res: dict) -> dict:
    table, entries, print_ = res["table"], res["entries"], res["digest"]
    nk, old = "consol:GROUP:2026-11", audit.proposal("consol:GROUP:2026-11")
    if old and old["status"] in ("proposed", "approved") and json.loads(old["payload"])["digest"] != print_:
        audit.decide(old["id"], "superseded", "acctauto", "the companies' books changed: rebuilt")
        audit.db.execute("UPDATE proposals SET natural_key=natural_key||'#'||id WHERE id=?", (old["id"],))
        audit.db.commit()
    volume = round(sum(e["debit"] for e in entries), 2)
    pid = audit.propose(run_id, nk, "consolidation", "GROUP", f"Consolidation entries Nov 2026: {len(entries)} lines, {volume:,.2f} USD eliminated ({res['pack'].split(':')[0]})",
                        volume, "USD", "CFO", "odoo", "", "agreed intercompany amounts only; CTA from closing, average and historical rates",
                        {"digest": print_, "entries": entries, "table": table, "pack": res["pack"]})
    res["status"] = audit.db.execute("SELECT status FROM proposals WHERE id=?", (pid,)).fetchone()["status"]
    return res


def release(L: Ledger, pay: dict) -> str:
    """On approval: the companies' books must still give the same numbers."""
    if compute(L)["digest"] != pay["digest"]:
        raise ValueError("the companies' books changed since the consolidation was prepared: re-run close")
    OUT.mkdir(exist_ok=True)
    f = OUT / "consolidation_2026-11.csv"
    with open(f, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["entry", "caption", "debit", "credit"])
        w.writeheader()
        w.writerows(pay["entries"])
    return f"{f.name} released to the consolidation ledger, {pay['pack']}"
