from odoo import api, fields, models


class AihUsageLog(models.Model):
    """One row per agent turn — the queryable basis for the usage dashboard.

    Written best-effort from the chat engine (alongside the JSONL file). Cost is
    snapshotted at write time from the provider's per-1M-token prices so that
    later price edits do not rewrite history.
    """

    _name = "aih.usage.log"
    _description = "AI Usage Log"
    _order = "create_date desc"

    agent_id = fields.Many2one("aih.agent", ondelete="set null", index=True)
    provider_id = fields.Many2one("aih.provider", ondelete="set null", index=True)
    provider_type = fields.Char(index=True)
    model = fields.Char(string="LLM Model", index=True)
    user_id = fields.Many2one("res.users", ondelete="set null", index=True)
    channel_id = fields.Many2one("discuss.channel", ondelete="set null")
    status = fields.Selection(
        [("ok", "OK"), ("error", "Error"), ("tool_limit", "Tool limit")],
        index=True)
    rounds = fields.Integer()
    prompt_tokens = fields.Integer()
    completion_tokens = fields.Integer()
    total_tokens = fields.Integer(index=True)
    cost = fields.Float(digits=(16, 6),
                        help="Snapshotted cost from the provider's token prices.")
    duration_ms = fields.Integer(string="Duration (ms)")
    has_attachments = fields.Boolean()

    @api.model
    def log_turn(self, vals):
        """Create a usage row, computing ``cost`` from the provider's prices."""
        provider_id = vals.get("provider_id")
        if provider_id:
            provider = self.env["aih.provider"].sudo().browse(provider_id)
            if provider.exists():
                pt = vals.get("prompt_tokens") or 0
                ct = vals.get("completion_tokens") or 0
                vals["cost"] = (
                    pt / 1_000_000.0 * provider.price_input_per_1m
                    + ct / 1_000_000.0 * provider.price_output_per_1m)
        return self.sudo().create(vals)
