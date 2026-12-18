"""acctauto CLI.

  seed                      build the synthetic group in a fresh Odoo database (+ input files)
  run                       AP capture, bank import + matching, processor rec, revenue release, payment runs
  proposals | exceptions    list the queue
  approve --by NAME --role ROLE [--all | ID ...] [--kind K]
  reject ID --by NAME --note TEXT
  close                     FX revaluation, intercompany, TB checks, flux, checklist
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
    from .config import load_policy
    from .monthend import revenue_release
    load_policy()
    L, audit = _ctx()
    rid = run_id()
    st = load_state()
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
    _, audit = _ctx()
    rows = audit.proposals(status=a.status) if what == "proposals" else audit.exceptions(status=a.status)
    for r in rows:
        if what == "proposals":
            print(f"P-{r['id']:<4} {r['status']:<9} {r['entity']:<5} {r['kind']:<16} {r['approver_role']:<15} {r['title']}")
        else:
            print(f"E-{r['id']:<4} {r['severity']:<6} {r['entity']:<5} {r['kind']:<26} {r['title'][:150]}")
    print(f"{len(rows)} {what}")


def cmd_approve(a):
    from .approve import approve_many
    L, audit = _ctx()
    ids = [int(x.lstrip("P-")) for x in a.ids] if a.ids else None
    if not ids and not a.all:
        sys.exit("give proposal ids or --all")
    for pid, status, note in approve_many(L, audit, a.by, a.role, ids, a.kind):
        print(f"P-{pid}: {status}: {note}")


def cmd_reject(a):
    from .audit import check_approver
    _, audit = _ctx()
    check_approver(a.by)
    audit.decide(int(a.id.lstrip("P-")), "rejected", a.by, a.note)
    print("rejected")


def cmd_close(a):
    from .monthend import checklist, flux, fx_revaluation, intercompany, tb_checks
    L, audit = _ctx()
    rid = run_id()
    st = load_state()
    st["fx"] = fx_revaluation(L, audit, rid)
    st["intercompany"] = intercompany(L, audit, rid)
    from . import processor
    from .monthend import revenue_release
    st["processor"] = processor.run(L, audit, rid)
    st["revenue"] = revenue_release(L, audit, rid, st["processor"])
    st["tb"] = tb_checks(L, audit, rid, st)
    st["flux"] = flux(L, audit, rid)
    st["checklist"] = checklist(audit, st)
    save_state(st)
    for ent, v in st["fx"].items():
        print(f" FX {ent}: {len(v['items'])} items, net {v['net']:+,.2f}")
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


def cmd_remind(a):
    from .monthend import checklist
    _, audit = _ctx()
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
    s.add_argument("--by", required=True)
    s.add_argument("--role", required=True, choices=["AP lead", "Finance manager", "CFO"])
    s.add_argument("--kind", action="append")
    s = sub.add_parser("reject")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--note", required=True)
    sub.add_parser("close")
    sub.add_parser("report")
    s = sub.add_parser("remind")
    s.add_argument("--today")
    sub.add_parser("mcp")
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
    elif a.cmd == "close":
        cmd_close(a)
    elif a.cmd == "report":
        cmd_report(a)
    elif a.cmd == "remind":
        cmd_remind(a)
    elif a.cmd == "mcp":
        from .mcp_server import main as m
        m()


if __name__ == "__main__":
    main()
