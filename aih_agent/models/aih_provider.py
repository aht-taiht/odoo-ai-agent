from odoo import _, api, fields, models
from ..utils.provider_adapter import get_adapter


class AihProvider(models.Model):
    _name = "aih.provider"
    _description = "AI Provider Connection"
    _order = "name"

    name = fields.Char(required=True)
    provider_type = fields.Selection(
        [("openai", "OpenAI-compatible"), ("anthropic", "Anthropic")],
        default="openai", required=True,
    )
    api_base_url = fields.Char(required=True, help="e.g. https://api.openai.com/v1")
    api_key = fields.Char(groups="aih_agent.group_ai_manager")
    default_model = fields.Char()
    embedding_model = fields.Char(
        help="Embeddings model for the knowledge base, e.g. text-embedding-3-small")
    timeout = fields.Integer(default=120, help="Request timeout in seconds")
    active = fields.Boolean(default=True)
    price_input_per_1m = fields.Float(
        string="Input price / 1M tokens", digits=(16, 4),
        help="Cost per 1,000,000 input (prompt) tokens, in your chosen currency. "
             "Used to compute the cost shown in the usage dashboard.")
    price_output_per_1m = fields.Float(
        string="Output price / 1M tokens", digits=(16, 4),
        help="Cost per 1,000,000 output (completion) tokens.")

    def action_test_connection(self):
        self.ensure_one()
        get_adapter(self).test_connection()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "message": _("Connection successful."),
                "sticky": False,
            },
        }
