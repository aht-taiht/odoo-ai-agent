from . import schemas
from . import handlers
from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry


def register_all():
    ToolRegistry.register(
        "create_purchase_order", handlers.run_create_purchase_order,
        schemas.create_purchase_order_schema(),
        allowed_models={"purchase.order"},
    )
    ToolRegistry.register(
        "confirm_purchase_order", handlers.run_confirm_purchase_order,
        schemas.confirm_purchase_order_schema(),
        allowed_models={"purchase.order"},
    )
    ToolRegistry.register(
        "cancel_purchase_order", handlers.run_cancel_purchase_order,
        schemas.cancel_purchase_order_schema(),
        allowed_models={"purchase.order"},
    )
    ToolRegistry.register(
        "create_vendor_bill", handlers.run_create_vendor_bill,
        schemas.create_vendor_bill_schema(),
        allowed_models={"purchase.order"},
    )
    ToolRegistry.register(
        "view_vendor_bill", handlers.run_view_vendor_bill,
        schemas.view_vendor_bill_schema(),
        allowed_models={"purchase.order"},
    )
