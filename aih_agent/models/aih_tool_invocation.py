import logging

import markupsafe

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..utils.tool_executor import action_name_problem
from ..utils.tool_schema import BLACKLIST_MODELS
from .json_field import Json

# Mọi tool tạo invocation chờ xác nhận — một tập dùng chung cho action_confirm. Trước đây
# action_confirm có danh sách riêng thiếu các tool chuyên biệt của aih_agent_sale/aih_agent_purchase, nên
# create_partner/create_sale_order/… không bao giờ xác nhận được.
CONFIRMABLE_TOOLS = {
    "create_record", "write_records", "unlink_records",
    "create_records", "write_records_batch", "upsert_records",
    "create_product", "create_partner", "create_sale_order", "create_purchase_order",
    "call_action",
}

_logger = logging.getLogger(__name__)


class AihToolInvocation(models.Model):
    _name = "aih.tool.invocation"
    _description = "AI Tool Invocation (audit + replay)"
    _order = "id"

    channel_id = fields.Many2one("discuss.channel", index=True, ondelete="cascade")
    message_id = fields.Many2one("mail.message", ondelete="set null")
    call_id = fields.Char(help="Provider tool_call id (for replay)")
    tool_name = fields.Char()
    res_model = fields.Char()
    # Odoo 17: Json with 19's serialisation (see json_field.py).
    arguments = Json()
    result = Json()
    state = fields.Selection(
        [("pending", "Pending"), ("done", "Done"),
         ("error", "Error"), ("rejected", "Rejected")],
        default="done")
    error_message = fields.Char()
    user_id = fields.Many2one("res.users", default=lambda s: s.env.user)
    duration_ms = fields.Integer()

    # -- state machine ---------------------------------------------------
    # All write tools run as the user who originally requested the chat
    # (inv.user_id), never as superuser. The action_confirm / action_reject
    # entry points are public so they can be wired to RPC buttons + OWL
    # card click handlers.

    def action_confirm(self):
        self.ensure_one()
        # The mutation runs as ``user_id``: only that user may trigger it,
        # otherwise any reader of the invocation (a manager, another channel
        # member) could act under someone else's identity. Compare uids, not
        # ``env.su``: the confirm_invocation meta-tool browses in sudo but
        # keeps the chatting user's uid.
        if self.env.uid != self.sudo().user_id.id:
            raise AccessError(_(
                "Only the user who requested this action can confirm it."))
        if self.state != "pending":
            raise UserError("This invocation has already been resolved.")
        if self.tool_name not in CONFIRMABLE_TOOLS:
            raise UserError("Only write tools require confirmation.")
        try:
            # The savepoint undoes a half-done mutation and clears an aborted
            # SQL transaction, so the failure can be recorded below.
            with self.env.cr.savepoint():
                self._action_resolve()
        except Exception as exc:  # noqa: BLE001
            # Record the failure and return False instead of raising: a raise
            # would roll this bookkeeping back with the RPC transaction, leaving
            # the invocation "pending" until the timeout cron rejects it. The
            # card shows "Failed" + the message; the confirm_invocation
            # meta-tool turns False into a ToolError for the LLM.
            message = str(exc)[:240]
            self.sudo().write({"state": "error", "error_message": message})
            self._post_resolution_message(
                markupsafe.Markup("<em>Action failed: %s</em>") % message)
            return False
        return True

    def action_reject(self, reason=None):
        self.ensure_one()
        if self.state != "pending":
            return False
        self.sudo().write({"state": "rejected",
                           "error_message": reason or "User rejected."})
        self._post_resolution_message(
            f"<em>User rejected {self.tool_name}.</em>")
        return True

    def _action_resolve(self):
        """Actually run the ORM op under with_user(self.user_id), update the
        invocation record, post the resolution summary.

        We deliberately bypass ``ToolExecutor._run_<tool>`` here. That handler
        creates *another* pending invocation as a preview; on a confirm from
        the user we want the actual mutation, not a duplicate preview row.

        NOTE: We do NOT call ``self.channel_id._aih_run_turn("")`` here to
        trigger a follow-up LLM turn. The OUTER ``chat_engine.run_turn``
        loop, which originally invoked our ``confirm_invocation`` tool,
        already loops back to a new round after the tool result is added
        to its ``replay`` list — and the LLM is called again with the
        full tool result in context to summarise. A nested call here
        produced a SECOND, duplicate "Đã tạo xong" message in production
        (bug fix 2026-06-16 — see ``test_text_confirm`` regression test).
        """
        self.ensure_one()
        args = self.arguments or {}
        model_name = self.res_model or args.get("model")
        # Re-check at execution time, not only when the preview was built:
        # the stored model is what actually runs.
        if not model_name or model_name in BLACKLIST_MODELS:
            raise AccessError(_(
                "Model '%s' is not accessible to AI tools.", model_name))
        Model = self.env[model_name].with_user(self.user_id)
        if self.tool_name in (
                "create_record", "create_product", "create_partner",
                "create_sale_order", "create_purchase_order"):
            # Specialized tools store the FULL Odoo args (model + values
            # + order_line if applicable) in self.arguments. The LLM-
            # friendly parameter mapping is done at tool-call time, not
            # at confirm time — so _action_resolve just executes the
            # stored args as a normal create.
            new = Model.create(args.get("values") or {})
            result = {"id": new.id, "name": new.display_name}
        elif self.tool_name == "write_records":
            n = Model.browse(args.get("ids") or []).write(args.get("values") or {})
            result = {"updated": n, "ids": args.get("ids") or []}
        elif self.tool_name == "unlink_records":
            Model.browse(args.get("ids") or []).unlink()
            result = {"unlinked": args.get("ids") or []}
        elif self.tool_name == "create_records":
            recs = Model.create(args.get("records") or [])
            result = {"created": len(recs), "ids": recs.ids}
        elif self.tool_name == "write_records_batch":
            for upd in args.get("updates") or []:
                Model.browse(int(upd["id"])).write(upd.get("values") or {})
            result = {"updated": len(args.get("updates") or [])}
        elif self.tool_name == "upsert_records":
            creates = args.get("_creates") or []
            updates = args.get("_updates") or []
            new = Model.create(creates) if creates else Model.browse([])
            for upd in updates:
                Model.browse(int(upd["id"])).write(upd.get("values") or {})
            result = {"created": len(new), "updated": len(updates),
                      "created_ids": new.ids}
        elif self.tool_name == "call_action":
            name = args.get("action_name") or ""
            # Re-check at execution time, like the model blacklist above.
            problem = action_name_problem(self.env[model_name], name)
            if problem:
                raise AccessError(problem)
            record = Model.browse(int(args.get("record_id") or 0)).exists()
            if not record:
                raise UserError("The record no longer exists.")
            outcome = getattr(record, name)()
            result = {"called": name, "record_id": record.id}
            if isinstance(outcome, dict) and outcome.get("type") in (
                    "ir.actions.act_window", "ir.actions.client"):
                result["wizard"] = outcome.get("res_model") or outcome.get("tag") or True
        else:
            raise UserError(f"Unknown write tool: {self.tool_name}")
        # Keep the preview the user approved, so the card still shows it after
        # the action. Invocations are read-only to users (ACL): write via sudo.
        result = dict(result, preview=(self.result or {}).get("preview", {}))
        self.sudo().write({"state": "done", "result": result})
        self._post_resolution_message(self._summary_html(result))
        # Only schedule a nested follow-up LLM turn when this confirm
        # was triggered from OUTSIDE an LLM tool round (i.e. a UI
        # button click on the card). When triggered from the LLM via
        # the confirm_invocation tool, the outer chat_engine.run_turn
        # loop already loops back to summarise the tool result — a
        # nested call here would post a duplicate message in production.
        if not self.env.context.get("_aih_in_llm_tool_round"):
            self.channel_id._aih_run_turn("")

    def _summary_html(self, result):
        if self.tool_name in ("create_record", "create_product", "create_partner",
                              "create_sale_order", "create_purchase_order"):
            new_id = result.get("id")
            return (f"<em>Created <b>{self.res_model}</b> "
                    f"(id={new_id}).</em>")
        if self.tool_name == "write_records":
            n = (self.arguments or {}).get("ids") or []
            return f"<em>Updated {len(n)} {self.res_model} record(s).</em>"
        if self.tool_name == "unlink_records":
            n = (self.arguments or {}).get("ids") or []
            return f"<em>Deleted {len(n)} {self.res_model} record(s).</em>"
        if self.tool_name == "create_records":
            return (f"<em>Created {result.get('created', 0)} "
                    f"{self.res_model} record(s).</em>")
        if self.tool_name == "write_records_batch":
            return (f"<em>Updated {result.get('updated', 0)} "
                    f"{self.res_model} record(s).</em>")
        if self.tool_name == "upsert_records":
            return (f"<em>Imported {self.res_model}: created "
                    f"{result.get('created', 0)}, updated "
                    f"{result.get('updated', 0)}.</em>")
        if self.tool_name == "call_action":
            action = markupsafe.escape(result.get("called") or "")
            target = markupsafe.escape(f"{self.res_model} #{result.get('record_id')}")
            if result.get("wizard"):
                return (f"<em>{action} on {target} opened a wizard — finish it "
                        f"from the record.</em>")
            return f"<em>Called <b>{action}</b> on {target}.</em>"
        return "<em>Action completed.</em>"

    def get_card_payload(self):
        """Serialised payload the OWL card component reads on mount."""
        self.ensure_one()
        return {
            "id": self.id,
            "tool_name": self.tool_name,
            "res_model": self.res_model,
            "state": self.state,
            "preview": (self.result or {}).get("preview", {}),
            "arguments": self.arguments or {},
            "error_message": self.error_message or False,
        }

    def _post_resolution_message(self, html):
        # Suppress the discuss.channel auto-trigger so posting a system
        # message does not kick off an LLM turn mid-resolution (which
        # would mask the real error from callers and is wasteful for a
        # bookkeeping post).
        #
        # CRITICAL: ``message_post`` accepts ``str|Markup``. If we pass
        # a plain ``str``, Odoo auto-escapes it via ``markupsafe.escape``
        # (rule documented in ``mail_thread.message_post``: "str content
        # will be escaped, Markup content will be rendered as-is"). Our
        # summary HTML (``<em>Created res.partner (id=42).</em>``) was
        # being stored as ``<p>&lt;em&gt;...&lt;/em&gt;</p>`` and rendered
        # as literal text in the chat. Wrapping in ``Markup`` tells
        # Odoo the body is trusted HTML.
        self.channel_id.with_context(
            _aih_agent_no_autoreply=True).message_post(
            body=markupsafe.Markup(html) if isinstance(html, str) else html,
            message_type="comment",
            subtype_xmlid="mail.mt_comment")

    # -- cron ------------------------------------------------------------
    @api.model
    def cron_timeout_pending_invocations(self):
        """Auto-reject pending invocations older than the configured timeout."""
        timeout = int(self.env["ir.config_parameter"].sudo().get_param(
            "aih_agent.confirm_timeout_seconds", 300))
        cutoff = fields.Datetime.subtract(fields.Datetime.now(),
                                          seconds=timeout)
        pending = self.search([("state", "=", "pending"),
                               ("create_date", "<", cutoff)])
        for inv in pending:
            try:
                inv.action_reject(reason="timeout")
            except Exception:  # noqa: BLE001
                _logger.warning("Failed to auto-reject invocation %s",
                                inv.id, exc_info=True)
        return len(pending)
