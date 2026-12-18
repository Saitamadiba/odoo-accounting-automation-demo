"""Against the live local Odoo, after scripts/demo.sh. Skipped when Odoo is not running."""
import json

import httpx
import pytest

from acctauto.config import DATA, OUT

try:
    httpx.get("http://127.0.0.1:8069/web/login", timeout=2)
    UP = (OUT / "state.json").exists()
except Exception:
    UP = False
pytestmark = pytest.mark.skipif(not UP, reason="local Odoo not running or demo not run")


@pytest.fixture(scope="module")
def ctx():
    from acctauto.audit import Audit
    from acctauto.ledger import Ledger
    from acctauto.odoo import Odoo
    return Ledger(Odoo()), Audit()


def test_scorecard_every_planted_problem_caught_no_false_alarm(ctx):
    from acctauto.report import scorecard
    sc = scorecard(ctx[1], json.loads((OUT / "state.json").read_text()))
    assert sc["caught"] == sc["planted"] == 48, [r for r in sc["rows"] if not r["caught"]]
    assert sc["clean_drafted"] == sc["clean_invoices"] == 15
    assert sc["false_flags"] == []


def test_rerun_is_idempotent(ctx):
    from acctauto.ap import AP
    from acctauto.cash import Cash
    L, audit = ctx
    n_prop = len(audit.proposals(status=None))
    n_moves = L.o.x("account.move", "search_count", [])
    AP(L, audit, "test-rerun").run()
    for ent in ("GMBH", "INC"):
        c = Cash(L, audit, "test-rerun", ent)
        c.import_statement()
        c.run()
    assert len(audit.proposals(status=None)) == n_prop
    assert L.o.x("account.move", "search_count", []) == n_moves


def test_bank_proof_ties(ctx):
    st = json.loads((OUT / "state.json").read_text())
    assert all(abs(v["proof"]["difference"]) < 0.005 for v in st["bank"].values())


def test_approval_guards(ctx, tmp_path):
    """Wrong role, the preparer, and a draft edited after the proposal are all refused; nothing is posted."""
    from acctauto.approve import Refused, approve
    from acctauto.audit import Audit
    from acctauto.monthend import _draft_entry_proposal
    L, _ = ctx
    a = Audit(tmp_path / "a.db")
    exp, bank = L.acc("INC", "fees"), L.acc("INC", "rent")
    pid = _draft_entry_proposal(L, a, "t", "test:guard", "INC", "guard test", "guard test",
                                [{"account": exp, "debit": 20000.0}, {"account": bank, "credit": 20000.0}], "test")
    mid = a.db.execute("SELECT odoo_id FROM proposals WHERE id=?", (pid,)).fetchone()[0]
    try:
        with pytest.raises(Refused):
            approve(L, a, pid, "Ann Lead", "AP lead")               # 20,000 needs the CFO
        with pytest.raises(PermissionError):
            approve(L, a, pid, "acctauto", "CFO")                   # preparer
        line = L.o.search_read("account.move.line", [["move_id", "=", mid], ["debit", ">", 0]], ["id"])[0]["id"]
        L.o.x("account.move", "write", [mid], {"line_ids": [(1, line, {"debit": 20500.0}),
                                                          *[(1, r["id"], {"credit": 20500.0}) for r in L.o.search_read(
                                                              "account.move.line", [["move_id", "=", mid], ["credit", ">", 0]], ["id"])]]})
        with pytest.raises(Refused):
            approve(L, a, pid, "Dana CFO", "CFO")                   # edited after the proposal
        assert L.o.search_read("account.move", [["id", "=", mid]], ["state"])[0]["state"] == "draft"
    finally:
        L.o.x("account.move", "unlink", [mid])


def test_close_rerun_is_idempotent(ctx):
    """Mail, statements, depreciation, accruals, credit loss, reminders and group accounts: a second close books nothing."""
    from acctauto import accruals, assets, consolidation, mail_intake, receivables, vendor_statements
    L, audit = ctx
    n, moves = len(audit.proposals(status=None)), L.o.x("account.move", "search_count", [])
    assert "accepted" not in mail_intake.run(L, audit, "t")
    vs = vendor_statements.run(L, audit, "t")
    assets.depreciation(L, audit, "t")
    acc = accruals.run(L, audit, "t", vs)
    receivables.credit_loss(L, audit, "t")
    receivables.dunning(L, audit, "t")
    g = consolidation.prepare(L, audit, "t")
    assert len(audit.proposals(status=None)) == n and L.o.x("account.move", "search_count", []) == moves
    assert all(abs(acc[e]["left_to_accrue"]) < 0.005 for e in ("INC", "GMBH"))
    assert abs(g["group_sums_to"]) < 0.05 and abs(g["cta"] - g["cta_proof"]) < 0.05


def test_framework_switch_refused_during_a_close(ctx):
    from acctauto.frameworks import use
    with pytest.raises(SystemExit, match="refused"):
        use("swiss_co", "Dana Controller", ctx[1])


def test_reminder_refused_once_the_invoice_changed(ctx):
    from acctauto.receivables import ageing, release_letter
    L, _ = ctx
    i = ageing(L, "GMBH")[0]
    with pytest.raises(ValueError):
        release_letter(L, "GMBH", {"items": [{"line": i["line"], "open_fc": i["open_fc"] + 1}]}, 0)


def test_planted_file_exists():
    assert (DATA / "planted.json").exists()
