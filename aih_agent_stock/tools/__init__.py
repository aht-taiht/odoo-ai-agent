from . import schemas
from . import handlers
from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry


def register_all():
    ToolRegistry.register(
        "confirm_picking", handlers.run_confirm_picking,
        schemas.confirm_picking_schema(),
        allowed_models={"stock.picking"},
    )
    ToolRegistry.register(
        "assign_picking", handlers.run_assign_picking,
        schemas.assign_picking_schema(),
        allowed_models={"stock.picking"},
    )
    ToolRegistry.register(
        "validate_picking", handlers.run_validate_picking,
        schemas.validate_picking_schema(),
        allowed_models={"stock.picking"},
    )
    ToolRegistry.register(
        "cancel_picking", handlers.run_cancel_picking,
        schemas.cancel_picking_schema(),
        allowed_models={"stock.picking"},
    )
