from . import schemas
from . import handlers
from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry


def register_all():
    """Register every aih_agent_sale tool on the ToolRegistry.

    Called twice:
      - From aih_agent_sale/__init__.py (module load)
      - From aih_sale.tool.registry._register_hook (Odoo model load)
    ToolRegistry dedup is by name so the second call is a no-op for
    unchanged entries.
    """
    ToolRegistry.register(
        "create_sale_order", handlers.run_create_sale_order,
        schemas.create_sale_order_schema(),
        allowed_models={"sale.order"},
    )
    ToolRegistry.register(
        "create_partner", handlers.run_create_partner,
        schemas.create_partner_schema(),
        allowed_models={"res.partner"},
    )
    ToolRegistry.register(
        "create_product", handlers.run_create_product,
        schemas.create_product_schema(),
        allowed_models={"product.template"},
    )
    ToolRegistry.register(
        "confirm_sale_order", handlers.run_confirm_sale_order,
        schemas.confirm_sale_order_schema(),
        allowed_models={"sale.order"},
    )
    ToolRegistry.register(
        "cancel_sale_order", handlers.run_cancel_sale_order,
        schemas.cancel_sale_order_schema(),
        allowed_models={"sale.order"},
    )
    ToolRegistry.register(
        "send_quotation", handlers.run_send_quotation,
        schemas.send_quotation_schema(),
        allowed_models={"sale.order"},
    )
    ToolRegistry.register(
        "view_invoice", handlers.run_view_invoice,
        schemas.view_invoice_schema(),
        allowed_models={"sale.order"},
    )
