"""Month-end: revenue release, FX revaluation, intercompany, TB checks, flux, checklist."""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from datetime import date

from .audit import Audit
from .config import CLOSE_DATE, DATA, ENTITIES, PERIOD_START, PRIOR_END, PRIOR_START, TOL, approver_role, convert
from .frameworks import fx_in_profit, params, ref
from .ledger import Ledger, currency_id
from .revenue import load_orders, month_rollforward

ORDERS = DATA / "subscriptions_export_2026-09..11.csv"
PL_TYPES = ["income", "income_other", "expense", "expense_direct_cost", "expense_depreciation"]


def _draft_entry_proposal(L: Ledger, audit: Audit, run_id, nk, ent, title, ref, lines, rule, extra=None, amount=None):
    if audit.proposal(nk) and audit.proposal(nk)["status"] in ("proposed", "approved"):
        return audit.proposal(nk)["id"]
    mid = L.entry(ent, CLOSE_DATE.isoformat(), ref, lines, post=False)
    amt = amount if amount is not None else sum(ln.get("debit", 0) for ln in lines)
    payload = {"move_id": mid, "ref": ref, "lines": [(ln["account"], round(ln.get("debit", 0), 2), round(ln.get("credit", 0), 2),
                                                       ln.get("partner")) for ln in lines], **(extra or {})}
    return audit.propose(run_id, nk, "journal", ent, title, amt, ENTITIES[ent]["currency"],
                         approver_role(convert(amt, ENTITIES[ent]["currency"], ENTITIES[ent]["currency"], CLOSE_DATE)),
                         "odoo", "", rule, payload, "account.move", mid)


# ---------------------------------------------------------------------------------------------
def revenue_release(L: Ledger, audit: Audit, run_id: str, processor_result: dict | None = None) -> dict:
    ent = "INC"
    orders = load_orders(ORDERS)
    rf = month_rollforward(orders, PERIOD_START, CLOSE_DATE)
    # completeness: the subscription system and the processor must agree on what was sold
    charges = defaultdict(lambda: [0, 0.0])
    with open(DATA / "processor_balance_transactions_2026-09..11.csv", newline="") as f:
        for t in csv.DictReader(f):
            if t["type"] == "charge" and t["created"] >= PERIOD_START.isoformat():
                charges["n"][0] += 1
                charges["n"][1] += float(t["amount_usd"])
    comp = {"orders": rf["orders"], "billings": rf["billings"], "processor_charges": charges["n"][0],
            "processor_amount": round(charges["n"][1], 2)}
    if comp["orders"] != comp["processor_charges"] or abs(comp["billings"] - comp["processor_amount"]) > 0.005:
        audit.exception(run_id, "rev:completeness", "revenue_completeness", ent, "high",
                        "subscription export and processor charges disagree for November", str(comp))
    nk = "rev:INC:2026-11"
    deferred, revenue = L.acc(ent, "deferred"), L.acc(ent, "revenue")
    pid = _draft_entry_proposal(L, audit, run_id, nk, ent, f"Revenue release Nov 2026 ({ref('revenue')}): {rf['revenue_net']:,.2f} USD",
                                "Revenue release 2026-11",
                                [{"account": deferred, "debit": rf["revenue_net"], "name": "Release of contract liability"},
                                 {"account": revenue, "credit": rf["revenue_net"], "name": "Subscription revenue earned in November"}],
                                "straight-line by day; refunds lower the transaction price (policy.json)")
    # tie-out: ledger contract liability (as if the release were posted) vs the schedule
    gl = L.balance(ent, deferred, CLOSE_DATE.isoformat())
    posted = audit.db.execute("SELECT status FROM proposals WHERE id=?", (pid,)).fetchone()["status"] == "approved"
    projected = round(-(gl + (0 if posted else rf["revenue_net"])), 2)
    diff = round(projected - rf["closing"], 2)
    tie = {"ledger_liability_after_release": projected, "schedule_closing": rf["closing"], "difference": diff}
    expl = [u for u in (processor_result or {}).get("unbooked_items", [])
            if u["amount_usd"] is not None and abs(abs(u["amount_usd"]) - abs(diff)) < 0.005]
    tie["explained_by"] = (f"{expl[0]['type']} {expl[0]['txn']} of {abs(expl[0]['amount_usd']):,.2f} on {expl[0]['date']}, in the "
                           f"processor export but not in the ledger") if expl else None
    if abs(diff) > 0.005:
        audit.exception(run_id, "rev:tieout", "deferred_revenue_tieout", ent, "high",
                        f"contract liability in the ledger {projected:,.2f} vs the revenue schedule {rf['closing']:,.2f} ({diff:+,.2f} USD)",
                        "the schedule comes from the subscription export, the ledger from processor settlements. "
                        + (f"Explained by the {tie['explained_by']}: book it and the difference closes." if expl
                           else "No processor item explains it: investigate before closing."), diff, "USD", "revenue")
    audit.resolve_stale(run_id, "rev:")
    return {"rollforward": rf, "completeness": comp, "tieout": tie}


# ---------------------------------------------------------------------------------------------
def fx_revaluation(L: Ledger, audit: Audit, run_id: str) -> dict:
    """Revalue each open foreign-currency balance (account, partner, currency) at the closing rate.

    Working per balance, not per document, includes earlier revaluation lines (they carry no foreign
    amount), so running it again after posting shows a zero difference instead of revaluing twice.
    """
    res = {}
    for ent, e in ENTITIES.items():
        base = e["currency"]
        gain, loss = L.fx_accounts(ent)
        groups = {}
        for it in L.open_items(ent, upto=CLOSE_DATE.isoformat()):
            ccy = it["currency_id"][1]
            if ccy == base:
                continue
            k = (it["account_id"][0], it["partner_id"][0] if it["partner_id"] else None, ccy)
            g = groups.setdefault(k, {"docs": [], "refs": [], "fc": 0.0, "carrying": 0.0,
                                      "partner": it["partner_id"][1] if it["partner_id"] else ""})
            g["fc"] += it["amount_residual_currency"]
            g["carrying"] += it["amount_residual"]
            if abs(it["amount_residual_currency"]) >= 0.005:
                g["docs"].append(it["move_name"])
                g["refs"].append(it["ref"] or "")
        rows, total = [], 0.0
        for (acc, partner, ccy), g in groups.items():
            if abs(g["fc"]) < 0.005:
                continue
            revalued = round(convert(g["fc"], ccy, base, CLOSE_DATE), 2)
            diff = round(revalued - g["carrying"], 2)
            row = {"item": ", ".join(g["docs"]), "ref": ", ".join(r for r in g["refs"] if r), "partner": g["partner"], "currency": ccy,
                   "open_fc": round(g["fc"], 2), "carrying": round(g["carrying"], 2), "at_closing_rate": revalued, "diff": diff,
                   "_acc": acc, "_partner": partner, "_ccy": currency_id(L.o, ccy)}
            rows.append(row)
            if abs(diff) >= 0.01:
                total += diff
        # unrealised gains stay out of profit under some frameworks (Swiss CO, French PCG)
        deferred = round(sum(r["diff"] - fx_in_profit(params("fx"), r["diff"]) for r in rows), 2)
        total = round(total - deferred, 2)
        clean_rows = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
        prior = audit.proposal(f"fx:{ent}:2026-11")
        if prior and prior["status"] in ("proposed", "approved"):
            pay = json.loads(prior["payload"])
            res[ent] = {"items": pay.get("rows", []), "all_items": pay.get("rows", []), "net": pay.get("net", 0.0), "status": prior["status"], "gains_deferred": pay.get("gains_deferred", 0.0),
                        "left_to_revalue": round(total, 2) if prior["status"] == "approved" else None}
            continue
        res[ent] = {"items": clean_rows, "all_items": clean_rows, "gains_deferred": deferred, "net": round(total, 2), "status": "proposed"}
        post_rows = [r for r in rows if abs(fx_in_profit(params("fx"), r["diff"])) >= 0.01]
        if not post_rows:
            continue
        lines = []
        for r in post_rows:
            side = {"debit": r["diff"]} if r["diff"] > 0 else {"credit": -r["diff"]}
            lines.append({"account": r["_acc"], "partner": r["_partner"], **side, "currency": r["_ccy"], "amount_currency": 0.0,
                          "name": f"FX revaluation {r['open_fc']:,.2f} {r['currency']} ({r['item']})"})
        net = round(total, 2)
        lines.append({"account": gain if net > 0 else loss, **({"credit": net} if net > 0 else {"debit": -net}),
                      "name": f"Unrealised FX result ({ref('fx')})"})
        _draft_entry_proposal(L, audit, run_id, f"fx:{ent}:2026-11", ent,
                              f"FX revaluation {ent} Nov 2026: {len(post_rows)} balances, net {net:+,.2f} {base}",
                              "FX revaluation 2026-11", lines, "closing rate on 2026-11-30; reversed 2026-12-01",
                              extra={"reverse_on": "2026-12-01", "rows": clean_rows, "net": net, "gains_deferred": deferred}, amount=abs(net))
    return res


# ---------------------------------------------------------------------------------------------
def intercompany(L: Ledger, audit: Audit, run_id: str) -> dict:
    upto = CLOSE_DATE.isoformat()
    g = {it["move_name"]: it for it in L.open_items("GMBH", ("asset_receivable",), upto=upto)
         if it["account_id"][0] == L.acc("GMBH", "ic_receivable")}
    inc_lines = [it for it in L.open_items("INC", ("liability_payable",), upto=upto) if it["account_id"][0] == L.acc("INC", "ic_payable")]
    # FX revaluation lines carry no EUR amount: they change the USD carrying value, not the EUR balance to agree
    i = {it["ref"]: it for it in inc_lines if abs(it["amount_residual_currency"]) >= 0.005}
    inc_fx_lines = round(-sum(it["amount_residual"] for it in inc_lines if abs(it["amount_residual_currency"]) < 0.005), 2)
    rows = []
    for k in sorted(set(g) | set(i)):
        ge = round(g[k]["amount_residual"], 2) if k in g else None
        ie = round(-i[k]["amount_residual_currency"], 2) if k in i else None
        if ge is not None and ie is not None and abs(ge - ie) < 0.005:
            st = "agreed"
        elif ie is None:
            st = "missing in Inc"
        elif ge is None:
            st = "missing in GmbH"
        else:
            st = "amount differs"
        rows.append({"invoice": k, "gmbh_eur": ge, "inc_eur": ie, "status": st,
                     "inc_usd_carrying": round(-i[k]["amount_residual"], 2) if k in i else None})
        if st != "agreed":
            diff = (ge or 0) - (ie or 0)
            audit.exception(run_id, f"ic:{k}", "intercompany_" + st.replace(" ", "_"), "INC" if st == "missing in Inc" else "GMBH", "high",
                            f"intercompany {k}: GmbH {'-' if ge is None else f'{ge:,.2f}'} EUR vs Inc {'-' if ie is None else f'{ie:,.2f}'} EUR ({st})",
                            ("Inc has not booked this GmbH invoice: book it (accrue if the invoice was not received)" if st == "missing in Inc"
                             else "the two books disagree on the amount: correct the side that differs from the signed invoice"),
                            diff, "EUR", "intercompany")
    g_tot = round(sum(r["gmbh_eur"] or 0 for r in rows), 2)
    i_tot = round(sum(r["inc_eur"] or 0 for r in rows), 2)
    inc_usd = round(sum(r["inc_usd_carrying"] or 0 for r in rows) + inc_fx_lines, 2)
    audit.resolve_stale(run_id, "ic:")
    return {"rows": rows, "gmbh_receivable_eur": g_tot, "inc_payable_eur": i_tot, "difference_eur": round(g_tot - i_tot, 2),
            "consolidation_usd": {"gmbh_receivable_at_closing_rate": round(convert(g_tot, "EUR", "USD", CLOSE_DATE), 2),
                                  "inc_payable_carrying": inc_usd,
                                  "inc_fx_not_yet_revalued": round(inc_usd - convert(i_tot, "EUR", "USD", CLOSE_DATE), 2)}}


# ---------------------------------------------------------------------------------------------
def tb_checks(L: Ledger, audit: Audit, run_id: str, ctx: dict) -> list[dict]:
    from .cash import STATEMENTS, read_statement
    o, checks = L.o, []

    def add(ent, name, ok, detail):
        checks.append({"entity": ent, "check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            audit.exception(run_id, f"tb:{ent}:{name}", "tb_check", ent, "high", f"{ent}: {name} fails", detail)

    pending_moves = {r["odoo_id"] for r in audit.proposals(status="proposed") if r["odoo_model"] == "account.move"}
    for ent in ENTITIES:
        cid = L.company(ent)
        tb = o.x("account.move.line", "read_group", [["company_id", "=", cid], ["parent_state", "=", "posted"],
                                                     ["date", "<=", CLOSE_DATE.isoformat()]], ["balance:sum"], [], context=L.ctx(ent))
        add(ent, "trial balance sums to zero", abs(tb[0]["balance"] or 0) < 0.005, f"sum {tb[0]['balance'] or 0:.2f}")
        meta, _ = read_statement(STATEMENTS[ent])
        bank = L.balance(ent, L.acc(ent, "bank"), CLOSE_DATE.isoformat())
        add(ent, "bank ledger = statement closing", abs(bank - float(meta["closing"])) < 0.005,
            f"ledger {bank:,.2f} vs statement {float(meta['closing']):,.2f}")
        susp = L.balance(ent, L.suspense_account(ent), CLOSE_DATE.isoformat())
        open_st = o.search_read("account.bank.statement.line", [["company_id", "=", cid], ["is_reconciled", "=", False]], ["amount"], company=cid)
        add(ent, "bank suspense = unmatched statement lines", abs(susp + sum(s["amount"] for s in open_st)) < 0.005,
            f"suspense {susp:,.2f}; {len(open_st)} unmatched lines totalling {sum(s['amount'] for s in open_st):,.2f} "
            f"(each is a proposal awaiting approval or an open exception)")
        nopartner = o.x("account.move.line", "search_count", [["company_id", "=", cid], ["parent_state", "=", "posted"],
                                                               ["account_id.account_type", "in", ["asset_receivable", "liability_payable"]],
                                                               ["partner_id", "=", False]], context=L.ctx(ent))
        add(ent, "no receivable/payable line without a partner", nopartner == 0, f"{nopartner} lines")
        drafts = o.search_read("account.move", [["company_id", "=", cid], ["state", "=", "draft"],
                                                ["date", ">=", PERIOD_START.isoformat()], ["date", "<=", CLOSE_DATE.isoformat()]],
                               ["id", "name", "ref"], company=cid)
        stray = [d for d in drafts if d["id"] not in pending_moves]
        add(ent, "no draft entries outside the approval queue", not stray,
            f"{len(drafts)} drafts in November, {len(drafts) - len(stray)} awaiting approval" + (f"; stray: {stray}" if stray else ""))
    for ent, v in (ctx.get("fx") or {}).items():
        if v.get("status") == "approved":
            add(ent, "nothing left to revalue after the posted FX entry", abs(v.get("left_to_revalue") or 0) < 0.005,
                f"remaining difference {v.get('left_to_revalue')}")
    for ent, v in (ctx.get("credit_loss") or {}).items():
        if v["status"] in ("approved", "nothing to book"):
            add(ent, "credit loss allowance = calculation", abs(v["required"] - v["booked"]) < 0.005, f"booked {v['booked']:,.2f} vs required {v['required']:,.2f}")
    for ent, v in (ctx.get("accruals") or {}).items():
        if ent in ENTITIES and v["status"] == "approved":
            add(ent, "nothing left to accrue", abs(v["left_to_accrue"]) < 0.005, f"not accrued {v['left_to_accrue']:,.2f}")
    for s in ctx.get("vendor_statements") or []:
        add(s["entity"], f"statement of {s['vendor']} fully explained", abs(s["unexplained"]) < 0.005, f"unexplained {s['unexplained']:,.2f} {s['currency']}")
    g = ctx.get("consolidation") or {}
    if "table" in g:
        add("GROUP", "consolidated balance sums to zero", abs(g["group_sums_to"]) < 0.05, f"sum {g['group_sums_to']:,.2f}")
        add("GROUP", "translation difference proved from the rates", abs(g["cta"] - g["cta_proof"]) < 0.05, f"booked {g['cta']:,.2f} vs recomputed {g['cta_proof']:,.2f}")
    p = ctx.get("processor") or {}
    if p:
        add("INC", "processor clearing fully explained", abs(p.get("unexplained", 1)) < 0.005, f"unexplained {p.get('unexplained')}")
    r = (ctx.get("revenue") or {}).get("tieout")
    if r:
        add("INC", "contract liability = revenue schedule", abs(r["difference"]) < 0.005, str(r))
    ic = ctx.get("intercompany")
    if ic:
        add("GROUP", "intercompany balances agree (EUR)", abs(ic["difference_eur"]) < 0.005,
            f"GmbH {ic['gmbh_receivable_eur']:,.2f} vs Inc {ic['inc_payable_eur']:,.2f}")
    audit.resolve_stale(run_id, "tb:")
    return checks


# ---------------------------------------------------------------------------------------------
def flux(L: Ledger, audit: Audit, run_id: str) -> list[dict]:
    o, out = L.o, []
    for ent, e in ENTITIES.items():
        cid, ccy = L.company(ent), e["currency"]

        def month(a, b):
            rows = o.search_read("account.move.line", [["company_id", "=", cid], ["parent_state", "=", "posted"],
                                                       ["account_id.account_type", "in", PL_TYPES],
                                                       ["date", ">=", a.isoformat()], ["date", "<=", b.isoformat()]],
                                 ["account_id", "balance", "partner_id", "move_id", "ref"], company=cid)
            acc, by_p = defaultdict(float), defaultdict(lambda: defaultdict(lambda: [0.0, set()]))
            for r in rows:
                acc[r["account_id"][1]] += r["balance"]
                p = r["partner_id"][1] if r["partner_id"] else re.sub(r"\s*\d{4}-\d{2}(-\d{2})?", "", r["ref"] or "journal entries")
                by_p[r["account_id"][1]][p][0] += r["balance"]
                by_p[r["account_id"][1]][p][1].add(r["move_id"][0])
            return acc, by_p

        cur, cur_p = month(PERIOD_START, CLOSE_DATE)
        pri, pri_p = month(PRIOR_START, PRIOR_END)
        for a in sorted(set(cur) | set(pri)):
            c, p = round(cur.get(a, 0.0), 2), round(pri.get(a, 0.0), 2)
            d = round(c - p, 2)
            pct = (d / abs(p) * 100) if p else None
            flagged = abs(d) >= TOL["flux_abs"][ccy] and (pct is None or abs(pct) >= TOL["flux_pct"])
            drivers = []
            for party in set(cur_p[a]) | set(pri_p[a]):
                cv, cn = cur_p[a][party][0], len(cur_p[a][party][1])
                pv, pn = pri_p[a][party][0], len(pri_p[a][party][1])
                drivers.append((abs(cv - pv), party, cv, pv, cn, pn))
            drivers.sort(reverse=True)
            sign = -1 if (c or p) < 0 else 1                     # show income as positive numbers
            comment = "; ".join(f"{party}: {sign * cv + 0:,.0f} vs {sign * pv + 0:,.0f} ({cn} vs {pn} entries)"
                                for _, party, cv, pv, cn, pn in drivers[:2] if abs(cv - pv) >= 0.5)
            row = {"entity": ent, "account": a, "nov": round(sign * c, 2), "oct": round(sign * p, 2), "delta": round(sign * d, 2),
                   "pct": round(sign * pct, 1) if pct is not None else None, "flagged": flagged, "draft_commentary": comment}
            out.append(row)
            if flagged:
                audit.exception(run_id, f"flux:{ent}:{a}", "flux", ent, "low",
                                f"{a}: {sign * c:,.0f} vs {sign * p:,.0f} {ccy} ({'+' if sign * d >= 0 else ''}{sign * d:,.0f}"
                                + (f", {sign * pct:+.0f} %" if pct is not None else "") + ")",
                                "Draft commentary for review: " + comment, d, ccy, "flux")
    audit.resolve_stale(run_id, "flux:")
    return out


# ---------------------------------------------------------------------------------------------
CHECKLIST = [  # (workday, task, how its status is read)
    (1, "Bank statements imported, opening balances agree", "bank_import"),
    (1, "Mailbox read: no mail waiting for a person", "mail"),
    (1, "AP inbox processed: every invoice drafted or in exceptions", "ap"),
    (2, "Cash application: every bank line matched or explained", "cash"),
    (2, "Payment processor reconciled, no unexplained difference", "processor"),
    (2, "Vendor statements reconciled", "vst"),
    (3, "Depreciation posted, register agrees with the ledger", "dep"),
    (3, "Accruals posted", "accr"),
    (3, "Credit loss allowance posted", "ecl"),
    (3, "Customer reminders released, collection cases decided", "dun"),
    (3, "Revenue release approved and posted", "revenue"),
    (3, "FX revaluation approved and posted", "fx"),
    (3, "Intercompany balances agreed with the other entity", "ic"),
    (4, "Trial balance checks pass", "tb"),
    (4, "Flux commentary reviewed by the controller", "flux"),
    (5, "Group accounts consolidated, intercompany eliminated", "consol"),
    (5, "Management pack issued", "pack"),
]
WORKDAYS = {1: date(2026, 12, 1), 2: date(2026, 12, 2), 3: date(2026, 12, 3), 4: date(2026, 12, 4), 5: date(2026, 12, 7)}


def checklist(audit: Audit, state: dict) -> list[dict]:
    open_ex = audit.exceptions()

    def n(prefix, kinds=None):
        return sum(1 for e in open_ex if e["natural_key"].startswith(prefix) and (kinds is None or e["kind"] in kinds))

    def prop_done(prefix):
        rows = [r for r in audit.proposals() if r["natural_key"].startswith(prefix)]
        return bool(rows) and all(r["status"] == "approved" for r in rows)

    def posted(prefix, ex=None):
        rows = [r for r in audit.proposals() if r["natural_key"].startswith(prefix) and r["status"] in ("proposed", "approved")]
        wait = sum(r["status"] == "proposed" for r in rows)
        bad = n(ex) if ex else 0
        return "open" if not rows else f"{wait} to approve" if wait else f"done, {bad} open" if bad else "done"

    group = state.get("consolidation") or {}
    status = {
        "mail": "done" if not n("mail:") else f"{n('mail:')} mails stopped",
        "vst": ("done" if not n("vst:") else f"{n('vst:')} differences") if state.get("vendor_statements") else "open",
        "dep": posted("dep:", "asset:"), "accr": posted("accr:"), "ecl": posted("ecl:"), "dun": posted("dun:", "dun:"),
        "consol": "open" if "table" not in group else "draft, intercompany open" if group["not_eliminated"] and prop_done("consol:") else posted("consol:"),
        "bank_import": "done" if state.get("bank_import") else "open",
        "ap": "done" if not n("ap:") else f"{n('ap:')} invoices in exceptions",
        "cash": "done" if not n("bank:") and not audit.proposals(status="proposed", kind="bank_match") else
                f"{n('bank:')} exceptions, {len(audit.proposals(status='proposed', kind='bank_match'))} matches to approve",
        "processor": "done" if not n("proc:") else f"{n('proc:')} exceptions",
        "revenue": "done" if prop_done("rev:") and not n("rev:") else ("posted, tie-out open" if prop_done("rev:") else "awaiting approval"),
        "fx": "done" if prop_done("fx:") else "awaiting approval",
        "ic": "done" if not n("ic:") else f"{n('ic:')} differences",
        "tb": "done" if not n("tb:") else f"{n('tb:')} checks fail",
        "flux": "awaiting review" if n("flux:") else "done",
        "pack": "draft ready" if state.get("pack") else "open",
    }
    return [{"workday": wd, "due": WORKDAYS[wd].isoformat(), "task": t, "status": status[k]} for wd, t, k in CHECKLIST]
