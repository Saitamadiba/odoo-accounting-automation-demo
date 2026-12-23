"""Attacks on the approval gate, sent straight to Odoo: the client code is not trusted here, only the server.

Needs the local Odoo after scripts/demo.sh. Every test leaves the books as it found them.
"""
import json
import subprocess
import threading
import time

import pytest

from acctauto import config
from acctauto.approve import Refused, approve
from acctauto.audit import Audit
from acctauto.config import DEMO_USERS, policy_sha256, require_approved_policy
from acctauto.identity import sign_in
from acctauto.ledger import Ledger
from acctauto.monthend import _draft_entry_proposal
from acctauto.odoo import Odoo, OdooError
from tests.test_integration import UP

pytestmark = pytest.mark.skipif(not UP, reason="local Odoo not running or demo not run")
MAIL = "@demo-group.example"


def person(who):
    return sign_in(who + MAIL, json.loads(DEMO_USERS.read_text())[who + MAIL])


@pytest.fixture(scope="module")
def bot():
    return Ledger(Odoo())


@pytest.fixture
def draft(bot, tmp_path):
    """A 20,000 USD entry prepared by the bot, with its own empty queue."""
    a = Audit(tmp_path / "a.db")
    pid = _draft_entry_proposal(bot, a, "t", "test:gate", "INC", "gate test", "gate test",
                                [{"account": bot.acc("INC", "fees"), "debit": 20000.0}, {"account": bot.acc("INC", "rent"), "credit": 20000.0}], "test")
    p = a.proposals()[0]
    yield a, pid, p["odoo_id"], json.loads(p["payload"])["fingerprint"]
    assert state(bot, p["odoo_id"]) == "draft", "the attack got the entry posted"
    bot.o.x("account.move", "unlink", [p["odoo_id"]])


def state(L, mid):
    return L.o.search_read("account.move", [["id", "=", mid]], ["state"])[0]["state"]


# ---- 1. who approves ---------------------------------------------------------------------------
def test_a_name_is_not_enough():
    with pytest.raises(OdooError, match="login refused"):
        sign_in("cfo" + MAIL, "guess")


def test_the_bot_cannot_sign_in_as_an_approver():
    with pytest.raises(PermissionError, match="segregation"):
        sign_in(config.BOT_LOGIN, json.loads(DEMO_USERS.read_text())[config.BOT_LOGIN])


def test_limits_hold_in_odoo_even_if_the_client_is_bypassed(bot, draft):
    a, pid, mid, seal = draft
    cid = bot.company("INC")
    with pytest.raises(Refused, match="needs CFO"):
        approve(a, pid, person("ap.lead"))
    for who in ("ap.lead", "finance.manager"):
        with pytest.raises(OdooError, match="needs CFO"):
            person(who).o.gate("post_entry", cid, mid, seal, "attack")
    with pytest.raises(OdooError, match="not an approver"):
        person("controller").o.gate("post_entry", cid, mid, seal, "attack")
    with pytest.raises(OdooError):                             # not even the CFO can post around the gate
        person("cfo").o.x("account.move", "action_post", [mid])


def test_odoo_records_who_approved(bot):
    rows = [p for p in Audit().proposals(status="approved") if p["kind"] in ("ap_bill", "journal")]
    assert rows
    notes = bot.o.search_read("mail.message", [["model", "=", "account.move"], ["res_id", "in", [p["odoo_id"] for p in rows]],
                                               ["body", "ilike", "through the gate"]], ["res_id", "author_id"])
    author = {n["res_id"]: n["author_id"][1] for n in notes}
    assert all(p["decided_by"].split(" (")[0] in author[p["odoo_id"]] for p in rows)
    assert len({p["decided_by"] for p in rows}) == 3            # AP lead, finance manager and CFO each approved their share


# ---- 2. the bot cannot post --------------------------------------------------------------------
def test_the_bot_cannot_post_by_any_door(bot, draft):
    _, _, mid, seal = draft
    o, cid = bot.o, bot.company("INC")
    line = o.search_read("account.move.line", [["move_id", "=", mid]], ["id"])[0]["id"]
    posted = o.search_read("account.move.line", [["company_id", "=", cid], ["parent_state", "=", "posted"], ["account_id.account_type", "=", "liability_payable"],
                                                 ["reconciled", "=", False]], ["id", "move_id"], limit=2)
    st = o.search_read("account.bank.statement.line", [["company_id", "=", cid]], ["id", "move_id"], limit=1)[0]
    ctx = {"is_statement_line": True, "skip_readonly_check": True, "su": True}
    attacks = {
        "press Post": ("account.move", "action_post", [mid]),
        "write the state": ("account.move", "write", [mid], {"state": "posted"}),
        "pretend it is a bank line": ("account.move", "write", [mid], {"statement_line_id": st["id"]}),
        "let the scheduler post it": ("account.move", "write", [mid], {"auto_post": "at_date"}),
        "create it scheduled": ("account.move", "create", {"move_type": "entry", "date": "2026-11-30", "auto_post": "at_date"}),
        "move a line into a posted entry": ("account.move.line", "write", [line], {"move_id": posted[0]["move_id"][0]}),
        "edit a posted line": ("account.move.line", "write", [posted[0]["id"]], {"name": "x"}),
        "reset a posted entry to draft": ("account.move", "button_draft", [posted[0]["move_id"][0]]),
        "reconcile": ("account.move.line", "reconcile", [r["id"] for r in posted]),
        "edit the bank statement": ("account.bank.statement.line", "write", [st["id"]], {"amount": 1.0}),
        "add a bank line around the gate": ("account.bank.statement.line", "create", {"payment_ref": "x", "amount": 1.0}),
        "register a payment": ("account.payment", "create", {"amount": 1.0}),
        "change a vendor's bank account": ("res.partner.bank", "create", {"acc_number": "DE00", "partner_id": 1}),
        "give itself the invoicing group": ("res.users", "write", [o.uid], {"groups_id": [(4, 1)]}),
        "approve the policy": ("acctauto.policy.approval", "create", {"sha256": "x", "approved_by": o.uid, "approved_at": "2026-12-01"}),
        "use the gate itself": ("acctauto.gate", "post_entry", cid, mid, seal, "attack"),
        "settle a bank line": ("acctauto.gate", "settle", cid, st["id"], 1.0, 1),
        "approve the policy at the gate": ("acctauto.gate", "approve_policy", policy_sha256(), "x"),
        "choose the other side of a bank line": ("acctauto.gate", "import_bank_line", cid, "X-1", {"date": "2026-11-30", "amount": 1.0, "counterpart_account_id": 1}),
    }
    for name, call in attacks.items():
        with pytest.raises(OdooError):
            o.x(*call, context={**ctx, "allowed_company_ids": [cid]})
            pytest.fail(f"Odoo accepted: {name}")
        assert state(bot, mid) == "draft", name


def test_a_bank_line_enters_once(bot):
    o, cid = bot.o, bot.company("INC")
    old = o.search_read("account.bank.statement.line", [["company_id", "=", cid], ["ref", "!=", False]], ["id", "ref", "amount"], limit=1)[0]
    assert o.gate("import_bank_line", cid, old["ref"], {"date": "2026-11-30", "amount": 999.0}) == old["id"]
    assert o.search_read("account.bank.statement.line", [["id", "=", old["id"]]], ["amount"])[0]["amount"] == old["amount"]


# ---- 3. the policy approval --------------------------------------------------------------------
def test_one_changed_character_in_the_policy_stops_everything(bot, tmp_path, monkeypatch):
    require_approved_policy(bot.o)
    copy = tmp_path / "policy.json"
    copy.write_text(config.POLICY_FILE.read_text().replace('"full_refund_window_days": 14', '"full_refund_window_days": 15'))
    monkeypatch.setattr(config, "POLICY_FILES", [copy, *config.POLICY_FILES[1:]])
    with pytest.raises(SystemExit, match="changed since Demo Controller approved"):
        require_approved_policy(bot.o)


def test_only_the_controller_approves_the_policy():
    for who in ("ap.lead", "finance.manager", "cfo"):
        with pytest.raises(OdooError, match="controller"):
            person(who).o.gate("approve_policy", policy_sha256(), "attack")


def test_a_proposal_from_another_policy_is_refused(draft):
    a, pid, _, _ = draft
    a.db.execute("UPDATE proposals SET policy_sha256='older'")
    a.db.commit()
    with pytest.raises(Refused, match="another version of the policy"):
        approve(a, pid, person("cfo"))


# ---- 4. nothing slips in between the check and the posting -----------------------------------------
def test_an_edit_that_keeps_the_total_is_refused(bot, draft):
    a, pid, mid, _ = draft
    line = bot.o.search_read("account.move.line", [["move_id", "=", mid], ["debit", ">", 0]], ["id"])[0]["id"]
    bot.o.x("account.move.line", "write", [line], {"account_id": bot.acc("INC", "marketing")})
    with pytest.raises(Refused, match="edited after the proposal"):
        approve(a, pid, person("cfo"))


def test_an_edit_during_the_approval_is_refused(bot, draft):
    """Another session changes the draft and has not committed when the approval arrives. The approval waits for
    the row lock, Odoo then starts again on the new data, and the fingerprint no longer matches."""
    a, pid, mid, _ = draft
    sql = f"BEGIN; UPDATE account_move SET ref='changed meanwhile' WHERE id={int(mid)}; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"
    p = subprocess.Popen(["docker", "compose", "exec", "-T", "db", "psql", "-U", "odoo", "-At", bot.o.db], cwd=config.ROOT, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    p.stdin.write(sql + "\n")
    p.stdin.close()
    while p.stdout.readline().strip() != "locked":
        assert p.poll() is None
    cfo = person("cfo")
    t = time.monotonic()
    with pytest.raises(Refused, match="edited after the proposal"):
        approve(a, pid, cfo)
    assert time.monotonic() - t > 1, "the approval did not wait for the other session"
    p.wait()


def test_two_people_cannot_apply_the_same_proposal(tmp_path, monkeypatch):
    """Two approvals of one payment run at the same moment: one file, one refusal."""
    from acctauto import approve as mod
    path, applied, out = tmp_path / "q.db", [], []
    pid = Audit(path).propose("t", "k", "payment_run", "INC", "run", 1.0, "USD", "AP lead", "", "", "", {"pay_date": "x", "items": []})
    monkeypatch.setattr(mod, "OUT", tmp_path)
    monkeypatch.setattr(mod, "still_payable", lambda *a: (applied.append(1), time.sleep(0.5)))
    who = person("cfo")

    def go():
        try:
            out.append(approve(Audit(path), pid, who))
        except Refused as e:
            out.append(e)
    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert len(applied) == 1 and sum(isinstance(x, Refused) for x in out) == 1


def test_a_payment_run_with_a_changed_bill_is_refused(bot):
    from acctauto.ap import still_payable
    with pytest.raises(ValueError, match="re-run"):
        still_payable(bot, Audit(), "INC", {"horizon": "2026-12-15", "items": [{"bill": "BILL/NOT/THERE", "amount": 1.0}]})

