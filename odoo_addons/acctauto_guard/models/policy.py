from odoo import fields, models


class PolicyApproval(models.Model):
    """Which exact policy files a controller approved. Written only by the gate, for a signed-in controller."""
    _name = "acctauto.policy.approval"
    _description = "Approved accounting policy"
    _order = "id desc"

    sha256 = fields.Char(required=True, readonly=True)
    version = fields.Char(readonly=True)
    approved_by = fields.Many2one("res.users", required=True, readonly=True)
    approved_at = fields.Datetime(required=True, readonly=True)
