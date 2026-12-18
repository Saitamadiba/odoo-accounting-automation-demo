"""Payment processor reconciliation (Demo Group Inc.).

Three questions, each answered to the cent:
  1 Is each payout explained by its transactions?  sum(net of its balance transactions) = payout
  2 Did each payout reach the bank?                 bank line with that payout id, same amount
  3 Does the ledger agree with the processor?       clearing account (101450) vs processor balance,
    with every difference named: payouts in transit, payouts not yet applied, processor items
    missing from the ledger (found by comparing each day's ledger settlement with the export).
"""
from __future__ import annotations

import csv
from collections import defaultdict
from datetime import date

from .audit import Audit
from .config import CLOSE_DATE, DATA, approver_role
from .ledger import Ledger

TXNS = DATA / "processor_balance_transactions_2026-09..11.csv"
PAYOUTS = DATA / "processor_payouts_2026-09..11.csv"


def load():
    with open(TXNS, newline="") as f:
        txns = [dict(r, created=date.fromisoformat(r["created"]), amount_usd=float(r["amount_usd"]),
                     fee_usd=float(r["fee_usd"]), net_usd=float(r["net_usd"])) for r in csv.DictReader(f)]
    with open(PAYOUTS, newline="") as f:
        pays = [dict(r, created=date.fromisoformat(r["created"]), arrival=date.fromisoformat(r["arrival"]),
                     amount_usd=float(r["amount_usd"])) for r in csv.DictReader(f)]
    return txns, pays


def run(L: Ledger, audit: Audit, run_id: str) -> dict:
    ent, o = "INC", L.o
    cid = L.company(ent)
    txns, pays = load()
    out = {"transactions": len(txns), "payouts": len(pays), "payout_checks": [], "items": []}

    # 1. payouts explained by their transactions
    by_payout = defaultdict(float)
    for t in txns:
        if t["payout_id"]:
            by_payout[t["payout_id"]] += t["net_usd"]
    for p in pays:
        diff = round(by_payout[p["payout_id"]] - p["amount_usd"], 2)
        out["payout_checks"].append((p["payout_id"], p["amount_usd"], diff))
        if abs(diff) > 0.005:
            audit.exception(run_id, f"proc:payout:{p['payout_id']}", "payout_export_gap", ent, "high",
                            f"payout {p['payout_id']} {p['amount_usd']:,.2f} != its transactions {by_payout[p['payout_id']]:,.2f}",
                            "the export is incomplete or the payout is wrong: re-export before closing", diff, "USD", "processor")

    # 2. payouts -> bank lines
    lines = o.search_read("account.bank.statement.line", [["company_id", "=", cid], ["date", ">=", "2026-11-01"],
                                                         ["date", "<=", "2026-11-30"], ["payment_ref", "ilike", "PAYOUT po_"]],
                          ["id", "date", "payment_ref", "amount", "is_reconciled", "ref"], company=cid)
    clearing = L.acc(ent, "clearing")
    pending_apply = 0.0       # payouts that reached the bank but are not (yet) credited to clearing
    for s in lines:
        pid = s["payment_ref"].split("PAYOUT ")[1].split()[0]
        p = next((x for x in pays if x["payout_id"] == pid), None)
        nk = f"bank:{ent}:{s['ref']}"
        if s["is_reconciled"]:
            continue
        if p and abs(p["amount_usd"] - s["amount"]) < 0.005 and abs((s_date := date.fromisoformat(s["date"])) - p["arrival"]).days <= 3:
            audit.propose(run_id, nk, "processor_payout", ent, f"Payout {pid} {s['amount']:,.2f} USD -> processor clearing",
                          s["amount"], "USD", approver_role(s["amount"]), s["ref"], "", "payout id + amount + date",
                          {"statement_line": s["id"], "amount": s["amount"], "account": clearing, "partner": None,
                           "targets": [], "expected_residuals": {}, "writeoff": None}, "account.bank.statement.line", s["id"])
            pending_apply += s["amount"]
            del s_date
        else:
            exp = p["amount_usd"] if p else None
            # its own prefix: the bank matcher resolves stale 'bank:' exceptions and must not touch this one
            audit.exception(run_id, f"proc:bank:{s['ref']}", "payout_short" if p else "payout_unknown", ent, "medium",
                            f"bank received {s['amount']:,.2f} for payout {pid}, processor paid {exp:,.2f} "
                            f"(difference {s['amount'] - exp:+,.2f}): ask the bank/processor; book the difference once explained"
                            if p else f"payout {pid} not in the processor's payout file", "", s["amount"] - (exp or 0), "USD", "processor")
            if p:
                out["items"].append(("payout reached bank, not applied (exception)", p["amount_usd"]))
    # 3. ledger vs processor
    net_to_close = round(sum(t["net_usd"] for t in txns if t["created"] <= CLOSE_DATE), 2)
    paid_out = round(sum(p["amount_usd"] for p in pays if p["created"] <= CLOSE_DATE), 2)
    processor_balance = round(net_to_close - paid_out, 2)
    in_transit = [p for p in pays if p["created"] <= CLOSE_DATE < p["arrival"]]
    gl = L.balance(ent, clearing, CLOSE_DATE.isoformat())
    pending = round(sum(r["amount"] for r in audit.proposals(status="proposed", kind="processor_payout")), 2)
    gl_adj = round(gl - pending, 2)
    # unbooked items: compare each day's ledger settlement with the export's net for that day
    gl_days = defaultdict(float)
    for r in o.search_read("account.move.line", [["company_id", "=", cid], ["account_id", "=", clearing], ["parent_state", "=", "posted"],
                                                ["move_id.ref", "like", "Processor settlement"]], ["balance", "date"], company=cid):
        gl_days[r["date"]] += r["balance"]
    ex_days = defaultdict(float)
    for t in txns:
        ex_days[t["created"].isoformat()] += t["net_usd"]
    unbooked = []
    for d in sorted(ex_days):
        diff = round(ex_days[d] - gl_days.get(d, 0.0), 2)
        if abs(diff) > 0.005:
            cands = [t for t in txns if t["created"].isoformat() == d and abs(t["net_usd"] - diff) < 0.005]
            unbooked.append((d, diff, cands[0] if len(cands) == 1 else None))
    explained = processor_balance + sum(p["amount_usd"] for p in in_transit) \
        + sum(a for _, a in out["items"]) - sum(diff for _, diff, _ in unbooked)
    unexplained = round(gl_adj - explained, 2)
    for d, diff, t in unbooked:
        what = (f"{t['type']} {t['id']} (order {t['order_id']}, {t['amount_usd']:,.2f} + fee {t['fee_usd']:,.2f})"
                if t else "one or more transactions")
        audit.exception(run_id, f"proc:unbooked:{d}", "unbooked_processor_item", ent, "high",
                        f"{what} on {d} is in the processor export but not in the ledger ({diff:+,.2f} USD)",
                        "book it in the settlement entry for that day; it also overstates deferred revenue (see revenue tie-out)",
                        diff, "USD", "processor")
    if abs(unexplained) > 0.005:
        audit.exception(run_id, "proc:unexplained", "processor_unexplained", ent, "high",
                        f"processor clearing has an unexplained difference of {unexplained:+,.2f} USD", "", unexplained, "USD", "processor")
    out.update(processor_balance=processor_balance, ledger_clearing=gl, pending_payout_matches=pending, ledger_adjusted=gl_adj,
               in_transit=[(p["payout_id"], p["amount_usd"]) for p in in_transit], unbooked=[(d, diff) for d, diff, _ in unbooked],
               unbooked_items=[{"date": d, "net": diff, "txn": t["id"] if t else None, "type": t["type"] if t else None,
                                "amount_usd": t["amount_usd"] if t else None} for d, diff, t in unbooked],
               unexplained=unexplained)
    audit.resolve_stale(run_id, "proc:")
    return out
