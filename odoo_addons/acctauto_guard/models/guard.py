"""Side doors to a posted entry, closed for the bot.

Access rights already stop the bot from pressing "Post". These overrides stop the indirect ways: writing the
state field, asking Odoo's scheduler to post later (auto_post), or moving a line into a posted entry.
They test the user, not the context: a caller chooses its own context. `env.su` is safe to test because a
remote caller cannot set it; only server code (the gate's bank import) runs with it.
"""
from odoo import api, models
from odoo.exceptions import AccessError

PREPARER = "acctauto_guard.group_preparer"


def _deny(what):
    raise AccessError(f"The preparer may not {what}: a signed-in approver does that through the gate.")


class AccountMove(models.Model):
    _inherit = "account.move"

    def _acctauto_only_bank_import(self):
        return self.env.su and all(m.statement_line_id for m in self)

    def _post(self, soft=True):
        if self.env.user.has_group(PREPARER) and not self._acctauto_only_bank_import():
            _deny("post an entry")
        return super()._post(soft=soft)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.user.has_group(PREPARER):
            if any(v.get("auto_post", "no") != "no" for v in vals_list) or self.env.context.get("default_auto_post", "no") != "no":
                _deny("schedule an automatic posting")
        return super().create(vals_list)

    def write(self, vals):
        if self.env.user.has_group(PREPARER):
            if "state" in vals and not self._acctauto_only_bank_import():
                _deny("change the state of an entry")
            if vals.get("auto_post", "no") != "no":
                _deny("schedule an automatic posting")
            if "statement_line_id" in vals and not self.env.su:
                _deny("attach an entry to a bank line")
        return super().write(vals)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def write(self, vals):
        if "move_id" in vals and self.env.user.has_group(PREPARER) and not self.env.su:
            _deny("move a line to another entry")
        return super().write(vals)

    def reconcile(self):
        if self.env.user.has_group(PREPARER):
            _deny("reconcile")
        return super().reconcile()
