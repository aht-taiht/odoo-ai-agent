from . import schemas
from . import handlers
from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry


def register_all():
    # account.move tools
    ToolRegistry.register(
        "post_invoice", handlers.run_post_invoice,
        schemas.post_invoice_schema(),
        allowed_models={"account.move"},
    )
    ToolRegistry.register(
        "register_payment", handlers.run_register_payment,
        schemas.register_payment_schema(),
        allowed_models={"account.move"},
    )
    ToolRegistry.register(
        "send_invoice", handlers.run_send_invoice,
        schemas.send_invoice_schema(),
        allowed_models={"account.move"},
    )
    ToolRegistry.register(
        "reverse_invoice", handlers.run_reverse_invoice,
        schemas.reverse_invoice_schema(),
        allowed_models={"account.move"},
    )
    # account.payment tools
    ToolRegistry.register(
        "post_payment", handlers.run_post_payment,
        schemas.post_payment_schema(),
        allowed_models={"account.payment"},
    )
    ToolRegistry.register(
        "validate_payment", handlers.run_validate_payment,
        schemas.validate_payment_schema(),
        allowed_models={"account.payment"},
    )
    ToolRegistry.register(
        "reject_payment", handlers.run_reject_payment,
        schemas.reject_payment_schema(),
        allowed_models={"account.payment"},
    )
