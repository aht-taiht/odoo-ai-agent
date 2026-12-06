from odoo import api, models


class AihStockToolRegistry(models.AbstractModel):
    _name = "aih_agent_stock.tool.registry"
    _description = "AI Stock tool registry (marker)"

    @api.model
    def _register_hook(self):
        from ..tools import register_all
        register_all()
        return super()._register_hook()
