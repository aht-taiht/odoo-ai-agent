"""AI Sale Workflow — registers sale-specific tools on the aih_agent
ToolRegistry. Tools:
  - create_sale_order    (moved from aih_agent)
  - create_partner      (moved from aih_agent — used by sales)
  - create_product      (moved from aih_agent — used by sales)
  - confirm_sale_order  (NEW)
  - cancel_sale_order   (NEW)
  - send_quotation      (NEW)
  - view_invoice        (NEW)
"""
from . import models
from .tools import register_all

register_all()
