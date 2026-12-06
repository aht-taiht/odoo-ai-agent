from odoo import api, models


class AihAccountToolRegistry(models.AbstractModel):
    _name = "aih_agent_account.tool.registry"
    _description = "AI Account tool registry (marker)"

    @api.model
    def _register_hook(self):
        from ..tools import register_all
        register_all()
        return super()._register_hook()
