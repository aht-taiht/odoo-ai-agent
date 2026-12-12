from odoo import api, fields, models

WRITE_OPS = {"create", "write", "unlink"}
OPERATIONS = [
    ("search", "Search records"),
    ("search_count", "Count records"),
    ("read", "Read records"),
    ("read_group", "Group / aggregate"),
    ("create", "Create record"),
    ("write", "Update record"),
    ("unlink", "Delete record"),
    ("knowledge", "Search knowledge base"),
]
TOOL_NAMES = {
    "search": "search_records",
    "search_count": "search_count",
    "read": "read_records",
    "read_group": "read_group",
    "create": "create_record",
    "write": "write_records",
    "unlink": "unlink_records",
    "knowledge": "search_knowledge",
}


class AihAgentTool(models.Model):
    _name = "aih.agent.tool"
    _description = "AI Agent Tool Permission"

    agent_id = fields.Many2one("aih.agent", required=True, ondelete="cascade")
    operation = fields.Selection(OPERATIONS, required=True)
    model_ids = fields.Many2many("ir.model", string="Allowed Models",
                                 help="Leave empty to allow all (non-blacklisted) models")
    field_ids = fields.Many2many("ir.model.fields", string="Allowed Fields")
    domain_restriction = fields.Text(help="Domain AND-ed into every query")
    requires_confirmation = fields.Boolean(
        compute="_compute_requires_confirmation", store=True, readonly=False)
    tool_name = fields.Char(compute="_compute_tool_name", store=True)

    # Odoo 18 has no models.Constraint: same SQL name as 19.0 (aih_agent_tool_unique_op).
    _sql_constraints = [
        ("unique_op", "unique(agent_id, operation)",
         "One entry per operation per agent."),
    ]

    @api.depends("operation")
    def _compute_tool_name(self):
        for rec in self:
            rec.tool_name = TOOL_NAMES.get(rec.operation, rec.operation or "")

    @api.depends("operation")
    def _compute_requires_confirmation(self):
        for rec in self:
            rec.requires_confirmation = rec.operation in WRITE_OPS
