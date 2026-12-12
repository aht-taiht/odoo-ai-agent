from odoo import api, fields, models
from odoo.tools.binary import BinaryBytes
from odoo.tools.misc import file_open

# Agent mẫu (data/aih_agent_data.xml) → ảnh trong static/img/agents/<key>.png.
# Màu lấy từ icon của app Odoo mà agent phục vụ; tia góc trên-phải đánh dấu "đây là AI".
AGENT_AVATARS = {
    "aih_agent.agent_sales": "sales",
    "aih_agent.agent_purchase": "purchase",
    "aih_agent.agent_inventory": "inventory",
    "aih_agent.agent_accounting": "accounting",
    "aih_agent.agent_hr": "hr",
    "aih_agent.agent_general": "general",
}


def _avatar_image(key):
    # Odoo 20: binary fields take a BinaryValue (raw content), not base64 bytes.
    with file_open(f"aih_agent/static/img/agents/{key}.png", "rb") as f:
        return BinaryBytes(f.read())


class AihAgent(models.Model):
    _name = "aih.agent"
    _description = "AI Agent"
    _inherits = {"res.partner": "partner_id"}
    _order = "name"

    # Delegation field — owned by this agent, never reassigned.
    partner_id = fields.Many2one("res.partner", required=True, ondelete="cascade")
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
        own_partner = []
        for vals in vals_list:
            own_partner.append(not vals.get("partner_id"))
            if not vals.get("partner_id"):
                vals.setdefault("aih_is_agent", True)
                vals.setdefault("is_company", False)
        agents = super().create(vals_list)
        # Partner không ảnh hiện placeholder xám trong Discuss → agent trông như người vô danh.
        # Chỉ gán cho partner do agent tự tạo, không đụng ảnh của liên hệ thật được dùng lại.
        default = None
        for agent, own in zip(agents, own_partner):
            if own and not agent.image_1920:
                default = default or _avatar_image("default")
                agent.image_1920 = default
        return agents

    @api.model
    def _ai_set_default_avatars(self):
        """Gán avatar theo vai cho agent mẫu (gọi từ data mỗi lần cài/nâng cấp).

        Agent mẫu nằm trong data noupdate nên nâng cấp không tự gán ảnh: hàm này lo phần đó.
        Chỉ thay ảnh trống hoặc avatar mặc định — ảnh người dùng tự đặt được giữ nguyên.
        """
        default = _avatar_image("default")
        for xmlid, key in AGENT_AVATARS.items():
            agent = self.env.ref(xmlid, raise_if_not_found=False)
            # A BinaryValue has no value equality: compare the content.
            if agent and (not agent.image_1920
                          or agent.image_1920.content == default.content):
                agent.image_1920 = _avatar_image(key)
