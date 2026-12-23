"""The only way to post for everyone but the Odoo administrator.

Each public method is one remote call, so one database transaction: it identifies the caller from the Odoo
login, compares the entry with what was proposed, and applies the change. Either all of it happens or none of
it. If somebody edits the entry in the meantime, PostgreSQL stops the transaction, Odoo repeats it on the new
data, and the comparison refuses. The row locks make that happen at the start rather than at the write.
"""
import hashlib
import json
from pathlib import Path

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

LIMITS = json.loads((Path(__file__).resolve().parent.parent / "limits.json").read_text())
ROLES = [name for name, _ in LIMITS["roles"]]
GROUPS = {"AP lead": "group_ap_lead", "Finance manager": "group_finance_manager", "CFO": "group_cfo"}
BANK_FIELDS = {"date", "payment_ref", "amount", "partner_id", "account_number", "partner_name"}


def required_role(amount):
    return next(name for name, limit in LIMITS["roles"] if limit is None or abs(amount) <= limit)


class Gate(models.AbstractModel):
    _name = "acctauto.gate"
    _description = "Approval gate"

    # ---- who is calling ----------------------------------------------------------------------
    def _is(self, group):
        return self.env.user.has_group(f"acctauto_guard.{group}")

    def _role(self):
        return None if self._is("group_preparer") else next((r for r in reversed(ROLES) if self._is(GROUPS[r])), None)

    @api.model
    def whoami(self):
        u = self.env.user
        return {"uid": u.id, "name": u.name, "login": u.login, "role": self._role(),
                "preparer": self._is("group_preparer"), "controller": self._is("group_controller") and not self._is("group_preparer")}

    def _approver(self, amount):
        role, need = self._role(), required_role(amount)
        if role is None:
            raise AccessError(f"{self.env.user.name} is not an approver.")
        if ROLES.index(role) < ROLES.index(need):
            raise AccessError(f"{amount:,.2f} needs {need} or above; {self.env.user.name} is {role}.")

    def _in(self, model, company_id):
        """The model with full rights in one company. The user stays the caller, so Odoo records who did it."""
        if company_id not in self.env.user.company_ids.ids:
            raise AccessError("This company is not one of yours.")
        return self.env[model].sudo().with_company(company_id).with_context(allowed_company_ids=[company_id])

    def _lock(self, records):
        records.flush_model()
        if records:
            self.env.cr.execute(f'SELECT id FROM "{records._table}" WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(records.ids)])
            records.invalidate_recordset()

    # ---- entries and bills -------------------------------------------------------------------
    def _move(self, company_id, move_id):
        m = self._in("account.move", company_id).search([("id", "=", move_id), ("company_id", "=", company_id)])
        if not m:
            raise UserError(f"Draft {move_id} no longer exists.")
        return m

    def _seal(self, m):
        """A fingerprint of everything that matters in an entry, and the role its amount needs."""
        def money(x):
            return f"{x or 0.0:.2f}"
        body = {"type": m.move_type, "company": m.company_id.id, "journal": m.journal_id.id, "ref": m.ref or "", "partner": m.partner_id.id,
                "currency": m.currency_id.id, "date": str(m.date), "invoice_date": str(m.invoice_date), "due": str(m.invoice_date_due),
                "pay_to": m.partner_bank_id.sanitized_acc_number or "", "total": money(m.amount_total),
                "lines": sorted([ln.account_id.id, ln.partner_id.id or 0, ln.name or "", money(ln.debit), money(ln.credit), ln.currency_id.id,
                                 money(ln.amount_currency), sorted(ln.tax_ids.ids), ln.tax_line_id.id or 0, ln.purchase_line_id.id or 0,
                                 str(ln.date_maturity)] for ln in m.line_ids)}
        amount = round(sum(m.line_ids.mapped("debit")), 2)
        return {"fingerprint": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(), "role": required_role(amount), "amount": amount}

    @api.model
    def seal(self, company_id, move_id):
        return self._seal(self._move(company_id, move_id))

    @api.model
    def post_entry(self, company_id, move_id, fingerprint, reference, reverse_on=False):
        """Check and post one draft, with its reversal if it has one, in a single transaction."""
        self._approver(0.0)
        m = self._move(company_id, move_id)
        self._lock(m)
        self._lock(m.line_ids)
        if m.state != "draft":
            raise UserError(f"Entry {move_id} is {m.state}, not draft.")
        if m.create_uid == self.env.user:
            raise AccessError("Whoever prepared an entry cannot approve it.")
        now = self._seal(m)
        if now["fingerprint"] != fingerprint:
            raise UserError("The draft was edited after the proposal: nothing posted, re-run.")
        self._approver(now["amount"])
        m.action_post()
        if m.state != "posted":
            raise UserError(f"Odoo did not post entry {move_id}: it is {m.state}.")
        m.message_post(body=f"{reference}: approved and posted by {self.env.user.name} ({self._role()}) through the gate.")
        rev = False
        if reverse_on:
            base = m.company_id.currency_id
            rev = self._entry(company_id, reverse_on, f"Reversal of {m.ref}", [
                {"account_id": ln.account_id.id, "partner_id": ln.partner_id.id, "name": f"Reversal: {ln.name}", "debit": ln.credit, "credit": ln.debit,
                 **({"currency_id": ln.currency_id.id, "amount_currency": 0.0} if ln.currency_id != base else {})} for ln in m.line_ids]).id
        return {"posted": m.id, "reversal": rev}

    def _entry(self, company_id, date, ref, lines):
        journal = self._in("account.journal", company_id).search([("company_id", "=", company_id), ("type", "=", "general")], order="id", limit=1)
        m = self._in("account.move", company_id).create({"move_type": "entry", "journal_id": journal.id, "date": date, "ref": ref,
                                                         "line_ids": [(0, 0, v) for v in lines]})
        m.action_post()
        return m

    # ---- bank --------------------------------------------------------------------------------
    @api.model
    def import_bank_line(self, company_id, line_id, vals):
        """A line of the bank's own statement. Its other side always goes to suspense; each bank line id enters once."""
        if not self._is("group_preparer"):
            raise AccessError("Only the preparer imports bank statements.")
        if not line_id or set(vals) - BANK_FIELDS:
            raise UserError(f"Bank line refused: it needs the bank's line id, and only these fields: {', '.join(sorted(BANK_FIELDS))}.")
        journal = self._in("account.journal", company_id).search([("company_id", "=", company_id), ("type", "=", "bank")], order="id", limit=1)
        self._lock(journal)
        Line = self._in("account.bank.statement.line", company_id)
        old = Line.search([("journal_id", "=", journal.id), ("ref", "=", line_id)], limit=1)
        return old.id or Line.create({**vals, "journal_id": journal.id, "ref": line_id}).id

    @api.model
    def settle(self, company_id, st_id, amount, account_id, partner_id=False, targets=(), residuals=None, writeoff=None):
        """Move a bank line out of suspense and reconcile it with open items, if all are still as proposed.

        writeoff: [account_id, amount, label] for a small difference, booked and reconciled with the same items."""
        self._approver(0.0)
        Line = self._in("account.move.line", company_id)
        st = self._in("account.bank.statement.line", company_id).search([("id", "=", st_id), ("company_id", "=", company_id)])
        items = Line.search([("id", "in", list(targets)), ("company_id", "=", company_id)])
        self._lock(st)
        self._lock(st.move_id.line_ids | items)
        if not st or st.is_reconciled:
            raise UserError("The statement line is already reconciled or gone.")
        if abs(st.amount - amount) > 0.005:
            raise UserError("The statement amount changed since the proposal.")
        now = {str(i.id): round(i.amount_residual, 2) for i in items}
        if now != (residuals or {}) or len(items) != len(set(targets)):
            raise UserError(f"The open items changed since the proposal ({now} vs {residuals}): re-run.")
        self._approver(sum(st.move_id.line_ids.mapped("debit")))
        susp = st.move_id.line_ids.filtered(lambda ln: ln.account_id == st.journal_id.suspense_account_id)
        if len(susp) != 1:
            raise UserError(f"Statement line {st_id}: expected one open suspense line, found {len(susp)}.")
        susp.write({"account_id": account_id, **({"partner_id": partner_id} if partner_id else {})})
        if items:
            (susp | items).reconcile()
        if writeoff:
            wacc, amt, label = writeoff
            left = round(sum(items.mapped("amount_residual")), 2)
            if abs(abs(left) - abs(amt)) > 0.005 or abs(amt) > LIMITS["writeoff_max"]:
                raise UserError(f"Write-off {amt} refused: the open difference is {left}, the maximum {LIMITS['writeoff_max']}.")
            a, b = ("debit", "credit") if left > 0 else ("credit", "debit")
            m = self._entry(company_id, st.date, label, [{"account_id": wacc, "name": label, a: abs(amt)},
                                                         {"account_id": account_id, "partner_id": partner_id, "name": label, b: abs(amt)}])
            (m.line_ids.filtered(lambda ln: ln.account_id.id == account_id) | items.filtered(lambda i: abs(i.amount_residual) > 0.005)).reconcile()
        return True

    # ---- policy ------------------------------------------------------------------------------
    @api.model
    def policy(self):
        p = self.env["acctauto.policy.approval"].sudo().search([], limit=1)
        return {"sha256": p.sha256, "version": p.version, "by": p.approved_by.name, "at": str(p.approved_at)} if p else False

    @api.model
    def approve_policy(self, sha256, version):
        if not self.whoami()["controller"]:
            raise AccessError("Only a signed-in controller can approve the accounting policy.")
        self.env["acctauto.policy.approval"].sudo().create({"sha256": sha256, "version": version, "approved_by": self.env.uid,
                                                            "approved_at": fields.Datetime.now()})
        return self.policy()
