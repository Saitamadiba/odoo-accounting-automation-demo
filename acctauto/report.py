"""Close pack (Markdown + HTML) and the scorecard against the planted answer key."""
from __future__ import annotations

import html
import json
import re

from .audit import Audit
from .config import DATA, OUT
from .ledger import Ledger

AP_KIND = {"duplicate_resent": "duplicate", "duplicate_of_posted": "duplicate"}
INFO_KINDS = {"flux", "waiting_for_approval"}


def scorecard(audit: Audit, st: dict) -> dict:
    planted = json.loads((DATA / "planted.json").read_text())
    ex = [dict(r) for r in audit.exceptions(status=None)]
    open_ex = [e for e in ex if e["status"] == "open"]
    used, rows = set(), []

    def hit(area, what, pred):
        m = next((e for e in open_ex if pred(e)), None)
        if m:
            used.add(m["id"])
        rows.append({"area": area, "planted": what, "caught": bool(m), "by": f"E-{m['id']} {m['kind']}" if m else "-"})

    for p in planted["ap"]:
        hit("AP", f"{p['trap']} ({p['file']})", lambda e, p=p: e["natural_key"] == f"ap:{p['file']}" and e["kind"] == AP_KIND.get(p["trap"], p["trap"]))
    for p in planted["cash"]:
        hit("Bank", f"{p['trap']} {p['entity']} {p['amount']:,.2f}",
            lambda e, p=p: e["entity"] == p["entity"] and e["kind"] == p["trap"] and abs((e["amount"] or 0) - p["amount"]) < 0.005)
    for p in planted["processor"]:
        if p.get("kind") == "in_transit":
            ok = any(pid == p["payout_id"] for pid, _ in st.get("processor", {}).get("in_transit", []))
            rows.append({"area": "Processor", "planted": f"payout {p['payout_id']} in transit at month end", "caught": ok,
                         "by": "reconciling item (not an error)" if ok else "-"})
        elif p.get("kind") == "unbooked_chargeback":
            hit("Processor", f"unbooked chargeback {p['txn']}", lambda e, p=p: e["kind"] == "unbooked_processor_item" and p["txn"] in e["title"])
        elif p.get("trap") == "payout_short":
            hit("Processor", "payout short in bank by 5.00", lambda e: e["kind"] == "payout_short")
        elif p.get("trap") == "unexpected_deposit":
            hit("Bank", f"unidentified deposit {p['amount']:,.2f}", lambda e, p=p: e["kind"] == "unknown_payer" and abs((e["amount"] or 0) - p["amount"]) < 0.005)
    for p in planted["revenue"]:
        hit("Revenue", f"ledger contract liability off by {p['amount_usd']:+,.2f}",
            lambda e, p=p: e["kind"] == "deferred_revenue_tieout" and abs(abs(e["amount"] or 0) - abs(p["amount_usd"])) < 0.005)
    for p in planted["ic"]:
        k = {"missing_in_inc": "intercompany_missing_in_Inc", "amount_differs": "intercompany_amount_differs"}[p["kind"]]
        hit("Intercompany", f"{p['kind']} {p['ref']}", lambda e, k=k, p=p: e["kind"] == k and p["ref"] in e["title"])
    for p in planted["fx"]:
        items = st.get("fx", {}).get(p["entity"], {}).get("items", [])
        ok = any(p["ref"] in (i["item"] + " " + i["ref"]) and abs(i["diff"]) >= 0.01 for i in items)
        rows.append({"area": "FX", "planted": f"{p['currency']} item {p['ref']} ({p['entity']})", "caught": ok,
                     "by": "revalued in the IAS 21 entry" if ok else "-"})
    for p in planted["flux"]:
        hit("Flux", f"{p['entity']} {p['account']}: {p['why']}", lambda e, p=p: e["kind"] == "flux" and e["entity"] == p["entity"] and e["title"].startswith(p["account"]))
    clean_ok = 0
    props = {r["source"] for r in audit.proposals(kind="ap_bill")}
    for f in planted["ap_clean"]:
        clean_ok += (f in props) and not any(e["natural_key"] == f"ap:{f}" for e in open_ex)
    false_flags = [e for e in open_ex if e["id"] not in used and e["kind"] not in INFO_KINDS and not e["natural_key"].startswith("tb:")]
    caught = sum(r["caught"] for r in rows)
    return {"rows": rows, "caught": caught, "planted": len(rows), "clean_invoices": len(planted["ap_clean"]),
            "clean_drafted": clean_ok, "false_flags": [f"E-{e['id']} {e['kind']}: {e['title']}" for e in false_flags],
            "other_review_items": [e["title"] for e in open_ex if e["id"] not in used and e["kind"] in INFO_KINDS]}


def build(L: Ledger, audit: Audit, st: dict) -> str:
    sc = scorecard(audit, st)
    OUT.mkdir(exist_ok=True)
    md = []
    a = md.append
    props = [dict(r) for r in audit.proposals(status=None)]
    approved = [p for p in props if p["status"] == "approved"]
    ex_open = [dict(e) for e in audit.exceptions()]
    rf = st["revenue"]["rollforward"]
    proc = st["processor"]
    from .cash import STATEMENTS, read_statement
    n_bank = sum(len(read_statement(f)[1]) for f in STATEMENTS.values())
    a("# Month-end close pack: Demo Group, November 2026\n")
    a("_Synthetic group on Odoo 18 Community. Every figure below was produced by `acctauto` against the live Odoo "
      "database; every posting was approved by a named person (see the audit trail)._\n")
    a("## Scorecard against the planted problems\n")
    a(f"- **Planted problems caught: {sc['caught']} / {sc['planted']}**; clean invoices drafted without a flag: "
      f"**{sc['clean_drafted']} / {sc['clean_invoices']}**; false alarms: **{len(sc['false_flags'])}**.")
    a(f"- Volume: {len(list((DATA / 'inbox').glob('*.pdf')))} vendor invoices, {n_bank} bank lines in 2 currencies, "
      f"{proc['transactions']:,} processor transactions, {rf['orders']:,} November subscription orders "
      f"(schedule over {sum(1 for _ in open(DATA / 'subscriptions_export_2026-09..11.csv')) - 1:,} orders).")
    a(f"- Queue: {len(props)} proposals ({len(approved)} approved and applied), {len(ex_open)} open exceptions for people.\n")
    a("| area | planted problem | caught | by |\n|---|---|---|---|")
    for r in sc["rows"]:
        a(f"| {r['area']} | {r['planted']} | {'yes' if r['caught'] else '**NO**'} | {r['by']} |")
    if sc["false_flags"]:
        a("\nFalse alarms:\n" + "\n".join(f"- {x}" for x in sc["false_flags"]))
    a("\n## Close checklist\n\n| WD | due | task | status |\n|---|---|---|---|")
    for c in st.get("checklist", []):
        a(f"| {c['workday']} | {c['due']} | {c['task']} | {c['status']} |")
    a("\n## Trial balance checks\n\n| entity | check | result | detail |\n|---|---|---|---|")
    for c in st.get("tb", []):
        a(f"| {c['entity']} | {c['check']} | {'pass' if c['ok'] else '**FAIL**'} | {c['detail']} |")
    a("\n## Revenue (IFRS 15), Demo Group Inc., USD\n")
    a("| opening liability | billings | revenue earned | reversed by refunds | refunded from liability | closing liability |\n|---|---|---|---|---|---|")
    a(f"| {rf['opening']:,.2f} | {rf['billings']:,.2f} | {rf['revenue_recognised']:,.2f} | {-rf['revenue_reversal']:,.2f} | "
      f"{-rf['refund_from_liability']:,.2f} | {rf['closing']:,.2f} |")
    t = st["revenue"]["tieout"]
    a(f"\nRevenue for November (net): **{rf['revenue_net']:,.2f}**. Ledger liability after the release {t['ledger_liability_after_release']:,.2f} "
      f"vs schedule {t['schedule_closing']:,.2f}: difference **{t['difference']:+,.2f}** "
      + (f"(explained by the {t['explained_by']})." if t.get("explained_by") else
         "(ties)." if abs(t["difference"]) < 0.005 else "(**not explained**)."))
    a("\n## Payment processor (Inc.)\n")
    a(f"| processor balance | + payouts in transit | + payouts not yet applied | − items missing in the ledger | = expected ledger | ledger (as if approved) | unexplained |\n|---|---|---|---|---|---|---|")
    transit = sum(x for _, x in proc["in_transit"])
    unb = sum(x for _, x in proc["unbooked"])
    exp = proc["ledger_adjusted"] - proc["unexplained"]
    a(f"| {proc['processor_balance']:,.2f} | {transit:,.2f} | {exp - proc['processor_balance'] - transit + unb:,.2f} | {unb:,.2f} | {exp:,.2f} | "
      f"{proc['ledger_adjusted']:,.2f} | **{proc['unexplained']:,.2f}** |")
    a("\n## FX revaluation (IAS 21, closing rate 2026-11-30)\n\n| entity | item | partner | open (FC) | carrying | at closing rate | difference |\n|---|---|---|---|---|---|---|")
    for ent, v in st.get("fx", {}).items():
        for i in v["items"]:
            a(f"| {ent} | {i['item']} {i['ref'] or ''} | {i['partner']} | {i['open_fc']:,.2f} {i['currency']} | {i['carrying']:,.2f} | "
              f"{i['at_closing_rate']:,.2f} | {i['diff']:+,.2f} |")
    ic = st.get("intercompany")
    if ic:
        a("\n## Intercompany (GmbH receivable vs Inc payable, EUR)\n\n| invoice | GmbH | Inc | status |\n|---|---|---|---|")
        for r in ic["rows"]:
            fmt = lambda v: "-" if v is None else f"{v:,.2f}"
            a(f"| {r['invoice']} | {fmt(r['gmbh_eur'])} | {fmt(r['inc_eur'])} | {r['status']} |")
        a(f"\nTotal GmbH {ic['gmbh_receivable_eur']:,.2f} vs Inc {ic['inc_payable_eur']:,.2f}: difference {ic['difference_eur']:+,.2f} EUR, "
          f"to correct before eliminating on consolidation.")
    a("\n## Flux: November vs October, flagged accounts (draft commentary, to be reviewed)\n\n| entity | account | Nov | Oct | change | draft commentary |\n|---|---|---|---|---|---|")
    for r in st.get("flux", []):
        if r["flagged"]:
            pct = "" if r["pct"] is None else f" ({r['pct']:+.0f} %)"
            a(f"| {r['entity']} | {r['account']} | {r['nov']:,.0f} | {r['oct']:,.0f} | {r['delta']:+,.0f}{pct} | {r['draft_commentary']} |")
    a("\n## Open exceptions (for people)\n\n| id | entity | kind | what to do |\n|---|---|---|---|")
    for e in ex_open:
        a(f"| E-{e['id']} | {e['entity'] if e['entity'] != '?' else 'unassigned'} | {e['kind']} | {e['title']} |")
    a("\n## Audit trail: approvals\n\n| proposal | kind | entity | amount | approved by | when | result |\n|---|---|---|---|---|---|---|")
    for p in approved:
        a(f"| P-{p['id']} | {p['kind']} | {p['entity']} | {p['amount']:,.2f} {p['currency']} | {p['decided_by']} | {p['decided_at']} | {p['note']} |")
    text = "\n".join(md) + "\n"
    (OUT / "close_pack_2026-11.md").write_text(text)
    (OUT / "close_pack_2026-11.html").write_text(to_html(text))
    (OUT / "scorecard.json").write_text(json.dumps(sc, indent=1))
    return f"caught {sc['caught']}/{sc['planted']}, clean drafted {sc['clean_drafted']}/{sc['clean_invoices']}, false alarms {len(sc['false_flags'])}; " \
           f"wrote {OUT / 'close_pack_2026-11.md'} and .html"


def to_html(md: str) -> str:
    out, table = [], False
    for line in md.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= set("-") for c in cells):
                continue
            tag = "th" if not table else "td"
            if not table:
                out.append("<table>")
                table = True
            out.append("<tr>" + "".join(f"<{tag}>{_inline(c)}</{tag}>" for c in cells) + "</tr>")
            continue
        if table:
            out.append("</table>")
            table = False
        if line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
        elif line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.startswith("- "):
            out.append(f"<p class=b>• {_inline(line[2:])}</p>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
    if table:
        out.append("</table>")
    css = ("body{font:14px/1.45 -apple-system,Segoe UI,Helvetica,sans-serif;max-width:1180px;margin:32px auto;padding:0 20px;color:#1d2330}"
           "h1{font-size:24px}h2{font-size:17px;margin-top:30px;border-bottom:1px solid #d9dde5;padding-bottom:4px}"
           "table{border-collapse:collapse;width:100%;font-size:12.5px}th,td{border:1px solid #d9dde5;padding:4px 7px;text-align:left;vertical-align:top}"
           "th{background:#f2f4f8}td:nth-child(n+2){font-variant-numeric:tabular-nums}p.b{margin:3px 0}em{color:#5b6478}")
    return f"<!DOCTYPE html><html lang=en><meta charset=utf-8><title>Close pack Nov 2026</title><style>{css}</style><body>" + "\n".join(out) + "</body></html>"


def _inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    s = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<em>\1</em>", s)
    return s

