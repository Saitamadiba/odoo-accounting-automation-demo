"""acctauto CLI.

  seed                      build the synthetic group in a fresh Odoo database (+ input files)
  run                       e-mail intake, AP capture, bank import + matching, processor rec, revenue release, payment runs
  proposals | exceptions    list the queue
  approve --login LOGIN [--all | ID ...] [--kind K]     sign in to Odoo; name and role come from there
  reject ID --login LOGIN --note TEXT
  policy                    which policy is approved, by whom; `policy --approve --login LOGIN` (controller only)
  close                     vendor statements, depreciation, accruals, FX, credit losses, reminders, intercompany,
                            TB checks, flux, consolidation, checklist
  frameworks                compare the accounting frameworks; `frameworks KEY` shows one
  framework KEY --login L   switch the reporting framework (before a close starts)
  vat COUNTRY [DATE]        VAT rates of a country on a date
  rules                     read the official sources and report changed rates, laws and standards
  rules --ack ID --login L  accept a changed law text as read
  report                    close pack (Markdown + HTML) and the scorecard against data/planted.json
  remind [--today DATE]     close checklist items due or overdue (for cron)
  mcp                       read-only MCP server (stdio) for an AI assistant
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from .config import OUT


def _ctx():
    from .audit import Audit
    from .ledger import Ledger
    from .odoo import Odoo
    return Ledger(Odoo()), Audit()


def run_id():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")


def state_path():
    return OUT / "state.json"


def load_state():
    p = state_path()
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(st):
    OUT.mkdir(exist_ok=True)
    state_path().write_text(json.dumps(st, indent=1, default=str))


def cmd_run(a):
    from . import processor
    from .ap import AP, payment_run
    from .cash import Cash
    from .config import require_approved_policy
    from .monthend import revenue_release
    L, audit = _ctx()
    require_approved_policy(L.o)
    rid = run_id()
    st = load_state()
    from . import mail_intake
    st["mail"] = mail_intake.run(L, audit, rid)
    st.setdefault("mail_first", st["mail"])
    st["ap"] = AP(L, audit, rid).run()
    pending = {}
    for p in audit.proposals(status="proposed", kind="ap_bill"):
        pending.setdefault(p["entity"], []).append({"amount": p["amount"], "title": p["title"]})
    st["bank"] = {}
    for ent in ("GMBH", "INC"):
        c = Cash(L, audit, rid, ent)
        proof = c.import_statement()
        st["bank"][ent] = {"proof": proof, **c.run(pending)}
    st["bank_import"] = True
    st["processor"] = processor.run(L, audit, rid)
    st["revenue"] = revenue_release(L, audit, rid, st["processor"])
    st["payment_runs"] = {ent: payment_run(L, audit, rid, ent, "2026-12-01", "2026-12-15") for ent in ("GMBH", "INC")}
    save_state(st)
    audit.log("acctauto", "run", rid, {"ap": st["ap"], "bank": {k: {x: y for x, y in v.items() if x != "proof"} for k, v in st["bank"].items()}})
    print(f"run {rid}")
    print(" mail:", st["mail"])
    print(" AP:", st["ap"])
    for k, v in st["bank"].items():
        print(f" bank {k}:", {x: y for x, y in v.items() if x != "proof"}, "proof diff", v["proof"]["difference"])
    p = st["processor"]
    print(f" processor: balance {p['processor_balance']:,.2f}, ledger(adj) {p['ledger_adjusted']:,.2f}, in transit {p['in_transit']}, "
          f"unbooked {p['unbooked']}, unexplained {p['unexplained']}")
    r = st["revenue"]
    print(f" revenue Nov: {json.dumps(r['rollforward'])}\n   tie-out {r['tieout']}")
    print(f" queue: {len(audit.proposals(status='proposed'))} proposals, {len(audit.exceptions())} open exceptions")


def cmd_list(a, what):
    from .audit import Audit
    audit = Audit()
    rows = audit.proposals(status=a.status) if what == "proposals" else audit.exceptions(status=a.status)
    for r in rows:
        if what == "proposals":
            print(f"P-{r['id']:<4} {r['status']:<9} {r['entity']:<5} {r['kind']:<16} {r['approver_role']:<15} {r['title']}")
        else:
            print(f"E-{r['id']:<4} {r['severity']:<6} {r['entity']:<5} {r['kind']:<26} {r['title'][:150]}")
    print(f"{len(rows)} {what}")


def cmd_approve(a):
    from .approve import approve_many
    from .audit import Audit
    from .config import require_approved_policy
    from .identity import sign_in
    ids = [int(x.lstrip("P-")) for x in a.ids] if a.ids else None
    if not ids and not a.all:
        sys.exit("give proposal ids or --all")
    who = sign_in(a.login)
    require_approved_policy(who.o)
    print(f"signed in: {who}, {who.role or 'no approval role'}")
    for pid, status, note in approve_many(Audit(), who, ids, a.kind):
        print(f"P-{pid}: {status}: {note}")


def cmd_reject(a):
    from .approve import covers
    from .audit import Audit
    from .identity import sign_in
    audit, pid, who = Audit(), int(a.id.lstrip("P-")), sign_in(a.login)
    p = next((p for p in audit.proposals(status="proposed") if p["id"] == pid), None)
    if not p:
        sys.exit(f"P-{pid} is not waiting for a decision")
    if not covers(who, p["approver_role"]):
        sys.exit(f"P-{pid} needs {p['approver_role']} or above; {who} is {who.role or 'not an approver'}")
    audit.decide(pid, "rejected", str(who), a.note)
    print(f"rejected by {who}")


def cmd_policy(a):
    from .config import load_policy, policy_sha256
    from .identity import sign_in
    from .odoo import Odoo
    if a.approve:
        if not a.login:
            sys.exit("--approve needs --login")
        ok = sign_in(a.login).o.gate("approve_policy", policy_sha256(), load_policy()["version"])
    else:
        ok = Odoo().gate("policy")
    if not ok:
        sys.exit("no policy approved yet")
    print(f"version {ok['version']} approved by {ok['by']} at {ok['at']} UTC, sha256 {ok['sha256'][:16]}")
    print("files on disk: " + ("identical" if ok["sha256"] == policy_sha256() else "CHANGED since that approval: nothing will run"))


def cmd_close(a):
    from .config import require_approved_policy
    from .monthend import checklist, flux, fx_revaluation, intercompany, tb_checks
    L, audit = _ctx()
    require_approved_policy(L.o)
    rid = run_id()
    st = load_state()
    from . import accruals, assets, consolidation, frameworks, receivables, vendor_statements
    st["vendor_statements"] = vendor_statements.run(L, audit, rid)
    st["depreciation"] = assets.depreciation(L, audit, rid)
    st["accruals"] = accruals.run(L, audit, rid, st["vendor_statements"])
    st["fx"] = fx_revaluation(L, audit, rid)
    st["credit_loss"] = receivables.credit_loss(L, audit, rid)
    st["dunning"] = receivables.dunning(L, audit, rid)
    st["intercompany"] = intercompany(L, audit, rid)
    from . import processor
    from .monthend import revenue_release
    st["processor"] = processor.run(L, audit, rid)
    st["revenue"] = revenue_release(L, audit, rid, st["processor"])
    st["consolidation"] = consolidation.prepare(L, audit, rid)
    st["bridge"] = frameworks.bridge({e: v["items"] for e, v in st["credit_loss"].items()}, assets.register(), st["fx"])
    st["framework"] = frameworks.active()
    st["tb"] = tb_checks(L, audit, rid, st)
    st["flux"] = flux(L, audit, rid)
    st["checklist"] = checklist(audit, st)
    save_state(st)
    for ent, v in st["fx"].items():
        print(f" FX {ent}: {len(v['items'])} items, net {v['net']:+,.2f}")
    for x in st["vendor_statements"]:
        print(f" statement {x['vendor']}: theirs {x['vendor_balance']:,.2f}, ours {x['our_balance']:,.2f}, explained {x['explained']:+,.2f}, unexplained {x['unexplained']:,.2f}")
    for ent in ("INC", "GMBH"):
        print(f" {ent}: depreciation {st['depreciation'][ent]['charge']:,.2f}, accruals {st['accruals'][ent]['total']:,.2f}, "
              f"allowance {st['credit_loss'][ent]['required']:,.2f} (booked {st['credit_loss'][ent]['booked']:,.2f})")
    d = st["dunning"]
    print(f" reminders: {len(d['letters'])} letters, {len(d['held'])} held, {len(d['collections'])} for collection {d.get('note', '')}")
    g = st["consolidation"]
    print(f" group: {g.get('note') or g['pack'] + ', result Nov ' + format(g['result_month'], ',.2f') + ' USD, sums to ' + str(g['group_sums_to'])}")
    ic = st["intercompany"]
    print(f" IC: GmbH {ic['gmbh_receivable_eur']:,.2f} EUR vs Inc {ic['inc_payable_eur']:,.2f} EUR -> diff {ic['difference_eur']:+,.2f}")
    for c in st["tb"]:
        print(f" TB {c['entity']:<5} {'OK ' if c['ok'] else 'FAIL'} {c['check']}: {c['detail'][:110]}")
    print(f" flux: {sum(r['flagged'] for r in st['flux'])} accounts flagged")
    for c in st["checklist"]:
        print(f" WD{c['workday']} {c['due']} {c['status']:<28} {c['task']}")


def cmd_report(a):
    from .report import build
    L, audit = _ctx()
    st = load_state()
    st["pack"] = True
    save_state(st)
    print(build(L, audit, st))


def cmd_frameworks(a):
    from .frameworks import active, load
    f, st = load(), load_state()
    if a.key:
        if a.key not in f:
            sys.exit(f"unknown framework. Choose from: {', '.join(f)}")
        x = f[a.key]
        print(f"{x['name']} ({x['region']}): {x['typical_use']}")
        for t, r in x["rules"].items():
            print(f"  {t:<14} {r['ref']}: {r['text']}")
        for u in x["upcoming"]:
            print(f"  from {u['effective']}: {u['title']}")
        return
    b = (st.get("bridge") or {}).get("frameworks", {})
    print(f"{'key':<11}{'framework':<30}{'result vs reporting framework, USD':>36}")
    for k, x in f.items():
        d = f"{b[k]['group_profit_difference_usd']:+,.2f}" if k in b else "run close first"
        print(f"{k:<11}{x['name']:<30}{d:>36}{'  <- reporting' if k == active() else ''}")


def cmd_rules(a):
    from .audit import Audit
    from .rulewatch import acknowledge, run
    if a.ack:
        from .identity import sign_in
        if not a.login:
            sys.exit("--ack needs --login")
        print(acknowledge(a.ack, str(sign_in(a.login)), Audit()))
        return
    r = run(Audit(), run_id())
    st = load_state()
    st["rulewatch"] = r
    save_state(st)
    for f in r["findings"]:
        if f["severity"] != "INFO" or a.all:
            print(f"{f['severity']:<5}{f['text']} {f['url']}")
    print(f"{r['summary']}, {len(r['findings'])} findings, digest: {r['digest']}")


def cmd_vat(a):
    from datetime import date
    from .vat import period, table
    on = date.fromisoformat(a.date) if a.date else date.today()
    c, p = table().get(a.country.upper()), period(a.country.upper(), on)
    if not p:
        sys.exit(f"no rates for {a.country} on {on}. Countries: {', '.join(table())}")
    print(f"{c['name']} on {on}: standard {p['standard']:g} %, other rates {', '.join(f'{x:g} %' for x in p['reduced']) or '-'} (source: {c['source']}{', ' + c['check'] if 'check' in c else ''})")


def cmd_remind(a):
    from .monthend import checklist
    from .audit import Audit
    audit = Audit()
    today = a.today or datetime.now().date().isoformat()
    due = [c for c in checklist(audit, load_state()) if c["status"] != "done" and c["due"] <= today]
    for c in due:
        print(f"REMINDER WD{c['workday']} (due {c['due']}): {c['task']} -> {c['status']}")
    if not due:
        print("nothing due")


def main():
    ap = argparse.ArgumentParser(prog="acctauto", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    sub.add_parser("run")
    for w in ("proposals", "exceptions"):
        s = sub.add_parser(w)
        s.add_argument("--status", default="proposed" if w == "proposals" else "open")
    s = sub.add_parser("approve")
    s.add_argument("ids", nargs="*")
    s.add_argument("--all", action="store_true")
    s.add_argument("--login", required=True)
    s.add_argument("--kind", action="append")
    s = sub.add_parser("reject")
    s.add_argument("id")
    s.add_argument("--login", required=True)
    s.add_argument("--note", required=True)
    sub.add_parser("close")
    sub.add_parser("report")
    s = sub.add_parser("remind")
    s.add_argument("--today")
    sub.add_parser("mcp")
    s = sub.add_parser("frameworks")
    s.add_argument("key", nargs="?")
    s = sub.add_parser("framework")
    s.add_argument("key")
    s.add_argument("--login", required=True)
    s = sub.add_parser("policy")
    s.add_argument("--approve", action="store_true")
    s.add_argument("--login")
    s = sub.add_parser("vat")
    s.add_argument("country")
    s.add_argument("date", nargs="?")
    s = sub.add_parser("rules")
    s.add_argument("--all", action="store_true")
    s.add_argument("--ack", metavar="SOURCE")
    s.add_argument("--login")
    a = ap.parse_args()
    if a.cmd == "seed":
        from .seed import main as m
        m()
    elif a.cmd == "run":
        cmd_run(a)
    elif a.cmd in ("proposals", "exceptions"):
        cmd_list(a, a.cmd)
    elif a.cmd == "approve":
        cmd_approve(a)
    elif a.cmd == "reject":
        cmd_reject(a)
    elif a.cmd == "policy":
        cmd_policy(a)
    elif a.cmd == "close":
        cmd_close(a)
    elif a.cmd == "report":
        cmd_report(a)
    elif a.cmd == "remind":
        cmd_remind(a)
    elif a.cmd == "frameworks":
        cmd_frameworks(a)
    elif a.cmd == "framework":
        from .audit import Audit
        from .frameworks import use
        from .identity import sign_in
        print(use(a.key, sign_in(a.login), Audit()))
    elif a.cmd == "vat":
        cmd_vat(a)
    elif a.cmd == "rules":
        cmd_rules(a)
    elif a.cmd == "mcp":
        from .mcp_server import main as m
        m()


if __name__ == "__main__":
    main()
