from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    channel_type = fields.Selection(
        selection_add=[("aih_chat", "AI chat")],
        ondelete={"aih_chat": "cascade"})
    aih_agent_id = fields.Many2one("aih.agent", index="btree_not_null",
                                  groups=fields.NO_ACCESS)
    aih_context_summary = fields.Text(groups=fields.NO_ACCESS)
    aih_compaction_watermark_id = fields.Many2one("mail.message",
                                                 ondelete="set null",
                                                 groups=fields.NO_ACCESS)
    aih_total_tokens = fields.Integer(groups=fields.NO_ACCESS)
    aih_max_context_tokens = fields.Integer(
        related="aih_agent_id.max_context_tokens", readonly=True,
        groups=fields.NO_ACCESS)

    @api.constrains("aih_agent_id", "channel_type")
    def _check_aih_agent_type(self):
        for ch in self:
            if ch.aih_agent_id and ch.channel_type != "aih_chat":
                raise ValidationError("AI agent can only be set on aih_chat channels.")

    def _aih_check_chat_access(self):
        """Gate for the public AI entry points below.

        ``call_kw`` reaches any public method on any channel id without an
        access check, and these methods work under sudo — so they must
        themselves require an aih_chat channel the caller is a member of.
        """
        self.ensure_one()
        channel = self.sudo()
        if channel.channel_type != "aih_chat":
            raise AccessError(self.env._(
                "This action is only available in AI chat channels."))
        if self.env.user.partner_id not in channel.channel_member_ids.partner_id:
            raise AccessError(self.env._("You are not a member of this channel."))

    def aih_post_and_reply(self, body):
        """Post the user's message, then run the agent turn (sudo for memory fields).

        Used by direct callers (form buttons, RPC). Does NOT loop through
        ``message_post``'s auto-trigger — we post with a context flag that
        the override checks.
        """
        self._aih_check_chat_access()
        self.with_context(_aih_agent_no_autoreply=True).message_post(
            body=body, message_type="comment",
            subtype_xmlid="mail.mt_comment")
        return self._aih_run_turn(body)

    def _aih_run_turn(self, user_text, message=None):
        """Run the LLM turn (and auto-compact) for this aih_chat channel.

        ``message`` carries the user's image attachments (if any) for vision.
        """
        self.ensure_one()
        from ..utils.chat_engine import run_turn, _maybe_autocompact
        run_turn(self.sudo(), user_text, message=message)
        _maybe_autocompact(self.sudo())
        return True

    def message_post(self, **kwargs):
        """Auto-trigger the agent turn when a *user* posts to an aih_chat channel.

        Discuss UI calls ``message_post`` directly when the user hits Enter.
        For aih_chat channels we want the LLM reply to follow automatically —
        without this hook the user would have to invoke ``aih_post_and_reply``
        via RPC, which is invisible from the Discuss composer.

        Skip author == agent.partner_id (the agent's own posts), skip system
        / notification subtypes, and skip when the caller passed
        ``_aih_agent_no_autoreply=True`` in context (used by ``aih_post_and_reply``
        itself to avoid recursion). Only human turns in aih_chat trigger the
        agent.

        ``aih_agent_id`` carries ``groups=fields.NO_ACCESS`` so it must be
        read via sudo — the user never has direct read access to it.
        """
        msg = super().message_post(**kwargs)
        if self.channel_type != "aih_chat" or msg.message_type != "comment":
            return msg
        if self.env.context.get("_aih_agent_no_autoreply"):
            return msg
        agent = self.sudo().aih_agent_id
        if not agent or not msg.author_id or msg.author_id == agent.partner_id:
            return msg
        # Body of the user message, plain text, for the LLM turn.
        body = kwargs.get("body") or msg.body or ""
        # Run synchronously: the LLM turn in Phase 1 is in-request
        # (Phase 3 moves this to a streaming controller with its own
        # cursor — see design §5 "Known Phase 1 limitations").
        # Pass msg so image attachments reach the model (vision).
        self._aih_run_turn(body, message=msg)
        return msg

    def action_aih_clear(self):
        self._aih_check_chat_access()
        from ..utils.chat_engine import clear_channel
        clear_channel(self.sudo())
        return True

    def action_aih_compact(self):
        self._aih_check_chat_access()
        from ..utils.chat_engine import compact_channel
        compact_channel(self.sudo())
        return True

    def get_token_stats(self):
        self.ensure_one()
        # Only channel members may read token stats.
        partner = self.env.user.partner_id
        if partner not in self.sudo().channel_member_ids.mapped("partner_id"):
            from odoo.exceptions import AccessError
            raise AccessError("You are not a member of this channel.")
        # aih_max_context_tokens carries NO_ACCESS; read via sudo for the
        # gauge OWL component (which runs as the channel member).
        rec = self.sudo()
        max_tokens = rec.aih_max_context_tokens or 0
        used = rec.aih_total_tokens or 0
        return {
            "used": used,
            "max": max_tokens,
            "ratio": (used / max_tokens) if max_tokens else 0.0,
        }


class AihAgentChat(models.Model):
    _inherit = "aih.agent"

    def _get_or_create_chat(self):
        """Return (or create) the aih_chat channel for the current user + this agent."""
        self.ensure_one()
        partner = self.env.user.partner_id
        existing = self.env["discuss.channel"].sudo().search([
            ("channel_type", "=", "aih_chat"),
            ("aih_agent_id", "=", self.id),
            ("channel_member_ids.partner_id", "=", partner.id),
        ], limit=1)
        if existing:
            return existing.with_user(self.env.user)
        return self.env["discuss.channel"].sudo().create({
            "name": self.name,
            "channel_type": "aih_chat",
            "aih_agent_id": self.id,
            "channel_partner_ids": [(4, partner.id), (4, self.partner_id.id)],
        }).with_user(self.env.user)

    def action_open_chat(self):
        """Button handler: get/create aih_chat channel and return a custom client
        action (tag ``aih_agent.open_chat``).

        The JS handler at ``aih_agent/static/src/launcher/open_chat.js`` is
        registered under that tag and forwards to ``mail.action_discuss`` with
        the channel thread id as ``active_id``. Keeping a thin indirection
        lets Phase 2 layer in toasts, systray notifications, or a "thinking…"
        indicator without touching the Python side.

        Public (no leading underscore) so it is callable from a view button
        and from RPC.
        """
        channel = self._get_or_create_chat()
        return {
            "type": "ir.actions.client",
            "tag": "aih_agent.open_chat",
            "params": {"channel_id": channel.id},
        }
