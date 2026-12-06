from odoo import api, models


class AihPurchaseToolRegistry(models.AbstractModel):
    _name = "aih_agent_purchase.tool.registry"
    _description = "AI Purchase tool registry (marker)"

    @api.model
    def _register_hook(self):
        from ..tools import register_all
        register_all()
        return super()._register_hook()
