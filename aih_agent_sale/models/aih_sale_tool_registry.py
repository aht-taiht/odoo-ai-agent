from odoo import api, models, SUPERUSER_ID


class AihSaleToolRegistry(models.AbstractModel):
    """Marker model — its ``_register_hook`` is called once when the
    aih_agent_sale module is fully loaded. It exists so Odoo treats the module
    as a regular addon (with proper upgrade flags, etc.) while the
    actual tool registration happens in ``tools/register_all`` invoked
    from ``__init__.py``.

    We could have used a plain Python ``__init__.py`` to call
    ``register_all()``; the marker model is here to make the module
    Odoo-idiomatic and to give an extension point for upgrades (e.g.
    loading seed data on install).
    """
    _name = "aih_agent_sale.tool.registry"
    _description = "AI Sale tool registry (marker)"

    @api.model
    def _register_hook(self):
        # Re-register on every registry reload (e.g. after test DB
        # reinstall). The ToolRegistry dedup is by name so it's safe.
        from ..tools import register_all
        register_all()
        return super()._register_hook()
