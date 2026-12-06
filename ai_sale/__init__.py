"""AI Sale Workflow — registers sale-specific tools on the ai_agent
ToolRegistry. Tools:
  - create_sale_order    (moved from ai_agent)
  - create_partner      (moved from ai_agent — used by sales)
  - create_product      (moved from ai_agent — used by sales)
  - confirm_sale_order  (NEW)
  - cancel_sale_order   (NEW)
  - send_quotation      (NEW)
  - view_invoice        (NEW)
"""
from . import models
from .tools import register_all

register_all()
