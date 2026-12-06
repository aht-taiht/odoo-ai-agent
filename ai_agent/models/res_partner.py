from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    aih_is_agent = fields.Boolean(string="Is AI Agent", default=False, index=True)
