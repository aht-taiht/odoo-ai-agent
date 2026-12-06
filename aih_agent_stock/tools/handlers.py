"""Handler functions for the aih_agent_stock tools."""

import logging

from odoo.addons.aih_agent.utils.tool_executor import ToolError

_logger = logging.getLogger(__name__)


def _get_ref(args):
    if args.get("record_id"):
        return args["record_id"]
    if args.get("record_name"):
        return args["record_name"]
    raise ToolError("Pass 'record_id' or 'record_name'.")


def _result(name, record):
    return {"status": "done", "tool": name,
            "record_id": record.id, "name": record.display_name,
            "state": record.state}


def run_confirm_picking(executor, args):
    record = executor._workflow_resolve_record(
        "stock.picking", _get_ref(args))
    executor._workflow_check_state(
        record, {"draft", "confirmed", "waiting", "assigned"},
        "confirm picking")
    record.action_confirm()
    return _result("confirm_picking", record)


def run_assign_picking(executor, args):
    record = executor._workflow_resolve_record(
        "stock.picking", _get_ref(args))
    if record.state in ("done", "cancel"):
        raise ToolError(
            f"Cannot reserve stock on {record.display_name}: state is "
            f"'{record.state}'.")
    record.action_assign()
    return _result("assign_picking", record)


def run_validate_picking(executor, args):
    record = executor._workflow_resolve_record(
        "stock.picking", _get_ref(args))
    if record.state == "done":
        raise ToolError(
            f"Cannot validate {record.display_name}: already done.")
    result = record.button_validate()
    # If a wizard (e.g. backorder confirmation) was returned, surface
    # it for the LLM to handle in a follow-up call.
    wizard = executor._workflow_describe_wizard(result)
    if wizard:
        wizard["tool"] = "validate_picking"
        wizard["record_id"] = record.id
        wizard["name"] = record.display_name
        return wizard
    return _result("validate_picking", record)


def run_cancel_picking(executor, args):
    record = executor._workflow_resolve_record(
        "stock.picking", _get_ref(args))
    if record.state == "done":
        raise ToolError(
            f"Cannot cancel {record.display_name}: already done. "
            f"Cancelled or undone requires stock_manager group.")
    record.action_cancel()
    return _result("cancel_picking", record)
