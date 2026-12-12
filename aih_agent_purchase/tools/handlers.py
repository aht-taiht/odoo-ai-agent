"""Handler functions for the aih_agent_purchase tools."""

import logging

from odoo.addons.aih_agent.utils.tool_executor import ToolError

_logger = logging.getLogger(__name__)


def _get_ref(args):
    if args.get("record_id"):
        return args["record_id"]
    if args.get("record_name"):
        return args["record_name"]
    raise ToolError("Pass 'record_id' or 'record_name'.")


def _is_locked(record):
    """Odoo 17 locks a purchase order by moving it to state 'done' ("Locked"); Odoo 19 uses a
    ``locked`` boolean and keeps state 'purchase'."""
    return record.state == "done"


def _result(name, record):
    return {"status": "done", "tool": name,
            "record_id": record.id, "name": record.display_name,
            "state": record.state}


# ----- create_purchase_order (migrated from aih_agent) ---------------

def run_create_purchase_order(executor, args):
    vendor = executor._workflow_resolve_record(
        "res.partner", args.get("vendor") or "")
    if not args.get("lines"):
        raise ToolError("'lines' must contain at least one entry.")
    order_line = []
    for line in args["lines"]:
        tmpl = executor._workflow_resolve_record(
            "product.template", line.get("product") or "")
        vals = {
            "product_id": tmpl.product_variant_id.id,
            # product_qty is the ordered quantity; purchase computes
            # product_uom_qty from it (writing that one was lost).
            "product_qty": float(line.get("quantity") or 1.0),
        }
        if line.get("price") is not None:
            vals["price_unit"] = float(line["price"])
        order_line.append((0, 0, vals))
    values = {"partner_id": vendor.id, "order_line": order_line}
    if args.get("notes"):
        values["notes"] = args["notes"]
    odoo_args = {"model": "purchase.order", "values": values}
    return executor._create_pending(
        "create_purchase_order", odoo_args,
        preview={"model": "purchase.order", "values": values})


# ----- confirm_purchase_order (NEW) ---------------------------------

def run_confirm_purchase_order(executor, args):
    record = executor._workflow_resolve_record(
        "purchase.order", _get_ref(args))
    if _is_locked(record):
        raise ToolError(
            f"Cannot confirm {record.display_name}: order is locked.")
    # purchase.order.button_confirm handles approval routing: if the
    # order needs approval, it goes to 'to approve' first; otherwise
    # to 'purchase'. Either transition is a valid outcome.
    record.button_confirm()
    return _result("confirm_purchase_order", record)


# ----- cancel_purchase_order (NEW) ----------------------------------

def run_cancel_purchase_order(executor, args):
    record = executor._workflow_resolve_record(
        "purchase.order", _get_ref(args))
    if _is_locked(record):
        raise ToolError(
            f"Cannot cancel {record.display_name}: order is locked. "
            f"Ask the user to unlock it first.")
    record.button_cancel()
    return _result("cancel_purchase_order", record)


# ----- create_vendor_bill (NEW) -------------------------------------

def run_create_vendor_bill(executor, args):
    record = executor._workflow_resolve_record(
        "purchase.order", _get_ref(args))
    # A locked order (Odoo 17: state 'done') is still billable, as on 19.
    if record.state not in ("purchase", "done"):
        raise ToolError(
            f"Cannot create vendor bill for {record.display_name}: "
            f"state is '{record.state}', must be 'purchase'. "
            f"Confirm the PO first.")
    # action_create_invoice returns an action dict pointing to the
    # new vendor bill(s) — surface it so the LLM / UI can open it.
    action = record.action_create_invoice()
    return {"status": "done", "tool": "create_vendor_bill",
            "record_id": record.id, "name": record.display_name,
            "state": record.state, "action": action}


# ----- view_vendor_bill (NEW) ---------------------------------------

def run_view_vendor_bill(executor, args):
    record = executor._workflow_resolve_record(
        "purchase.order", _get_ref(args))
    bills = record.invoice_ids
    action = record.action_view_invoice()
    return {
        "status": "done", "tool": "view_vendor_bill",
        "record_id": record.id, "name": record.display_name,
        "bills": [{"id": i.id, "name": i.name, "state": i.state,
                   "amount_total": i.amount_total}
                  for i in bills],
        "action": action,
    }
