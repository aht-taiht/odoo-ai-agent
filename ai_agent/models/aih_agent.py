from odoo import api, fields, models


class AihAgent(models.Model):
    _name = "aih.agent"
    _description = "AI Agent"
    _inherits = {"res.partner": "partner_id"}
    _order = "name"

    # Delegation field — owned by this agent, never reassigned.
    partner_id = fields.Many2one("res.partner", required=True, ondelete="cascade",
                                 auto_join=True)
    # name, image_*, email, phone … come from res.partner via _inherits delegation.

    active = fields.Boolean(default=True)
    provider_id = fields.Many2one("aih.provider", required=True)
    model = fields.Char(required=True, help="Model name sent to the API")
    system_prompt = fields.Text()
    temperature = fields.Float(help="Leave empty to omit from the request")
    max_context_tokens = fields.Integer(default=32000)
    max_output_tokens = fields.Integer(default=2048)
    auto_compact_threshold = fields.Float(default=0.8)
    keep_recent_messages = fields.Integer(default=6)
    tool_ids = fields.One2many("aih.agent.tool", "agent_id")
    enable_web_search = fields.Boolean(
        default=False,
        help="Expose the web_search tool to this agent. Requires an active "
             "Search Engine to be configured.")

    @api.model
    def get_active_agents(self) -> list:
        """Return active agents readable by the current user.

        Called by the frontend AI bubble launcher to populate the agent picker.
        """
        agents = self.search([("active", "=", True)], order="name")
        return [{
            "id": a.id,
            "name": a.name,
            "partner_id": a.partner_id.id,
            "avatar_url": f"/web/image/aih.agent/{a.id}/image_128",
        } for a in agents]

    @api.model_create_multi
    def create(self, vals_list):
        # Only when we auto-create the delegated partner do we flag it as an AI
        # agent. If the caller passes an existing partner_id, leave that partner
        # untouched (it may be a real contact reused on purpose).
        for vals in vals_list:
            if not vals.get("partner_id"):
                vals.setdefault("aih_is_agent", True)
                vals.setdefault("is_company", False)
        return super().create(vals_list)
