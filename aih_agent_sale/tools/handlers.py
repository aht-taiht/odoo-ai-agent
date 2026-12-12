"""Handler functions for the aih_agent_sale tools.

Each handler:
  1. Resolves the record (by id or name) using the executor helper.
  2. For state-changing actions, pre-checks the state.
  3. Calls the Odoo action.
  4. Returns a structured payload — either a "done" status or a
     "wizard" description that the LLM handles in a follow-up call.

Errors raise ``ToolError`` (imported from aih_agent). The executor turns
those into structured tool results the LLM can read.
"""

import logging

from odoo.addons.aih_agent.utils.tool_executor import ToolError

_logger = logging.getLogger(__name__)


# ----- helpers -------------------------------------------------------

def _get_ref(args):
    """Pull the record reference from the LLM's args. Accepts either
    ``record_id`` (int) or ``record_name`` (str)."""
    if args.get("record_id"):
        return args["record_id"]
    if args.get("record_name"):
        return args["record_name"]
    raise ToolError("Pass 'record_id' or 'record_name'.")


def _result(name, record):
    return {"status": "done", "tool": name,
            "record_id": record.id, "name": record.display_name,
            "state": record.state}


# ----- create_sale_order (moved from aih_agent) -----------------------

def run_create_sale_order(executor, args):
    partner = executor._workflow_resolve_record(
        "res.partner", args.get("partner") or "")
    if not args.get("lines"):
        raise ToolError("'lines' must contain at least one entry.")
    order_line = []
    for line in args["lines"]:
        tmpl = executor._workflow_resolve_record(
            "product.template", line.get("product") or "")
        vals = {
            "product_id": tmpl.product_variant_id.id,
            "product_uom_qty": float(line.get("quantity") or 1.0),
        }
        if line.get("price") is not None:
            vals["price_unit"] = float(line["price"])
        order_line.append((0, 0, vals))
    values = {"partner_id": partner.id, "order_line": order_line}
    if args.get("notes"):
        values["note"] = args["notes"]
    odoo_args = {"model": "sale.order", "values": values}
    # Reuse the executor's _create_pending helper (which creates the
    # pending invocation the user must confirm).
    return executor._create_pending(
        "create_sale_order", odoo_args,
        preview={"model": "sale.order", "values": values})


# ----- create_partner (moved from aih_agent) --------------------------

def run_create_partner(executor, args):
    name = (args.get("name") or "").strip()
    if not name:
        raise ToolError("'name' is required.")
    is_company = (args.get("type") or "person").lower() == "company"
    values = {"name": name, "is_company": is_company}
    for f in ("email", "phone", "street", "city"):
        if args.get(f):
            values[f] = args[f]
    if args.get("is_customer"):
        values["customer_rank"] = 1
    if args.get("is_vendor"):
        values["supplier_rank"] = 1
    if args.get("country"):
        country = executor.env["res.country"].search(
            [("name", "=ilike", args["country"])], limit=1)
        if not country:
            raise ToolError(
                f"Country '{args['country']}' not found. Use the "
                f"English name (e.g. 'Vietnam', 'United States').")
        values["country_id"] = country.id
    odoo_args = {"model": "res.partner", "values": values}
    return executor._create_pending(
        "create_partner", odoo_args,
        preview={"model": "res.partner", "values": values})


# ----- create_product (moved from aih_agent) -------------------------

# LLM-friendly type → Odoo 18 product.template.type. Odoo 17 and older
# used 'product' for storable; Odoo 18 only accepts ('consu', 'service',
# 'combo'). 'is_storable' is the new flag (added by the stock module).
_PRODUCT_TYPE_ALIASES = {
    "goods": "consu", "consu": "consu",
    "storable": "consu", "product": "consu",
    "service": "service", "combo": "combo",
}


def run_create_product(executor, args):
    name = (args.get("name") or "").strip()
    if not name:
        raise ToolError("'name' is required.")
    type_alias = (args.get("type") or "goods").lower()
    if type_alias not in _PRODUCT_TYPE_ALIASES:
        raise ToolError(
            f"Invalid 'type': '{type_alias}'. Allowed: "
            f"{sorted(set(_PRODUCT_TYPE_ALIASES))}.")
    odoo_type = _PRODUCT_TYPE_ALIASES[type_alias]
    values = {
        "name": name,
        "type": odoo_type,
        "list_price": float(args.get("sale_price") or 0.0),
        "standard_price": float(args.get("cost") or 0.0),
        "sale_ok": bool(args.get("can_be_sold", True)),
        "purchase_ok": bool(args.get("can_be_purchased", True)),
    }
    if args.get("is_storable") and odoo_type == "consu":
        if "is_storable" in executor.env["product.template"]._fields:
            values["is_storable"] = True
    if args.get("category"):
        categ = executor.env["product.category"].search(
            [("name", "=ilike", args["category"])], limit=1)
        if not categ:
            raise ToolError(
                f"Category '{args['category']}' not found.")
        values["categ_id"] = categ.id
    odoo_args = {"model": "product.template", "values": values}
    return executor._create_pending(
        "create_product", odoo_args,
        preview={"model": "product.template", "values": values})


# ----- confirm_sale_order (NEW) --------------------------------------

def run_confirm_sale_order(executor, args):
    record = executor._workflow_resolve_record("sale.order", _get_ref(args))
    executor._workflow_check_state(
        record, {"draft", "sent"}, "confirm sale order")
    record.action_confirm()
    return _result("confirm_sale_order", record)


# ----- cancel_sale_order (NEW) ---------------------------------------

def run_cancel_sale_order(executor, args):
    record = executor._workflow_resolve_record("sale.order", _get_ref(args))
    # sale.order.action_cancel accepts any non-locked state; check for
    # locked so the user gets a clear "ask admin to unlock" error.
    if getattr(record, "locked", False):
        raise ToolError(
            f"Cannot cancel {record.display_name}: order is locked. "
            f"Ask the user to unlock it first (action_unlock).")
    record.action_cancel()
    return _result("cancel_sale_order", record)


# ----- send_quotation (NEW) -----------------------------------------

def run_send_quotation(executor, args):
    record = executor._workflow_resolve_record("sale.order", _get_ref(args))
    # action_quotation_send returns a mail.compose.message wizard — we
    # surface it for the LLM to fill in a follow-up call.
    result = record.action_quotation_send()
    wizard = executor._workflow_describe_wizard(result)
    if wizard:
        return wizard
    return _result("send_quotation", record)


# ----- view_invoice (NEW) -------------------------------------------

def run_view_invoice(executor, args):
    record = executor._workflow_resolve_record("sale.order", _get_ref(args))
    invoices = record.invoice_ids
    if not invoices:
        return {"status": "done", "tool": "view_invoice",
                "record_id": record.id, "name": record.display_name,
                "invoices": [], "note": "Order has no invoices yet."}
    action = record.action_view_invoice()
    return {
        "status": "done",
        "tool": "view_invoice",
        "record_id": record.id,
        "name": record.display_name,
        "invoices": [{"id": i.id, "name": i.name, "state": i.state,
                      "amount_total": i.amount_total}
                     for i in invoices],
        "action": action,
    }
