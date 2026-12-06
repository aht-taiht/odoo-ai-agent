"""Handler functions for the aih_agent_account tools.

Most account actions return WIZARDS (payment registration, invoice
send, reversal) — the handler surfaces the wizard description so the
LLM can fill it in a follow-up call. Only `post_invoice`, `post_payment`,
`validate_payment`, `reject_payment` are immediate.
"""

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


# ----- account.move --------------------------------------------------

def run_post_invoice(executor, args):
    record = executor._workflow_resolve_record(
        "account.move", _get_ref(args))
    if record.state != "draft":
        raise ToolError(
            f"Cannot post {record.display_name}: state is "
            f"'{record.state}', must be 'draft'.")
    result = record.action_post()
    wizard = executor._workflow_describe_wizard(result)
    if wizard:
        # E.g. validate.account.move for abnormal amounts.
        wizard["tool"] = "post_invoice"
        wizard["record_id"] = record.id
        wizard["name"] = record.display_name
        return wizard
    return _result("post_invoice", record)


def run_register_payment(executor, args):
    record = executor._workflow_resolve_record(
        "account.move", _get_ref(args))
    if record.state != "posted":
        raise ToolError(
            f"Cannot register payment on {record.display_name}: "
            f"state is '{record.state}', must be 'posted'.")
    result = record.action_register_payment()
    wizard = executor._workflow_describe_wizard(result)
    if wizard:
        wizard["tool"] = "register_payment"
        wizard["record_id"] = record.id
        wizard["name"] = record.display_name
        return wizard
    return _result("register_payment", record)


def run_send_invoice(executor, args):
    record = executor._workflow_resolve_record(
        "account.move", _get_ref(args))
    result = record.action_send_and_print()
    wizard = executor._workflow_describe_wizard(result)
    if wizard:
        wizard["tool"] = "send_invoice"
        wizard["record_id"] = record.id
        wizard["name"] = record.display_name
        return wizard
    return _result("send_invoice", record)


def run_reverse_invoice(executor, args):
    record = executor._workflow_resolve_record(
        "account.move", _get_ref(args))
    result = record.action_reverse()
    wizard = executor._workflow_describe_wizard(result)
    if wizard:
        wizard["tool"] = "reverse_invoice"
        wizard["record_id"] = record.id
        wizard["name"] = record.display_name
        return wizard
    return _result("reverse_invoice", record)


# ----- account.payment ----------------------------------------------

def run_post_payment(executor, args):
    record = executor._workflow_resolve_record(
        "account.payment", _get_ref(args))
    if record.state not in (False, "draft", "in_process"):
        raise ToolError(
            f"Cannot post {record.display_name}: state is "
            f"'{record.state}'.")
    record.action_post()
    return _result("post_payment", record)


def run_validate_payment(executor, args):
    record = executor._workflow_resolve_record(
        "account.payment", _get_ref(args))
    if record.state != "in_process":
        raise ToolError(
            f"Cannot validate {record.display_name}: state is "
            f"'{record.state}', must be 'in_process'.")
    record.action_validate()
    return _result("validate_payment", record)


def run_reject_payment(executor, args):
    record = executor._workflow_resolve_record(
        "account.payment", _get_ref(args))
    record.action_reject()
    return _result("reject_payment", record)
