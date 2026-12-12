"""Icon app + avatar agent (2026-12-06).

Trước đó menu gốc không có web_icon (Odoo hiện icon mặc định) và partner của agent không có ảnh: Odoo 19
trả placeholder xám cho partner không gắn user nội bộ, nên trong chat agent trông như "người vô danh".
"""
from odoo.tests.common import TransactionCase, tagged
from odoo.tools.binary import BinaryBytes
from odoo.tools.misc import file_open


def _png(key):
    # Odoo 20: binary fields hold raw content (BinaryValue), not base64.
    with file_open(f"aih_agent/static/img/agents/{key}.png", "rb") as f:
        return f.read()


@tagged("aih_agent", "post_install", "-at_install")
class TestAgentAvatars(TransactionCase):

    def test_root_menu_has_app_icon(self):
        menu = self.env.ref("aih_agent.menu_aih_root")
        self.assertTrue(menu.web_icon_data, "Menu gốc AI Agent Hub chưa có icon app.")

    def test_shipped_agents_get_role_avatar(self):
        agent = self.env.ref("aih_agent.agent_sales")
        self.assertEqual(agent.image_1920.content, _png("sales"))

    def test_custom_avatar_is_not_overwritten(self):
        agent = self.env.ref("aih_agent.agent_hr")
        custom = _png("purchase")   # ảnh bất kỳ khác ảnh vai Nhân sự
        agent.image_1920 = BinaryBytes(custom)
        self.env["aih.agent"]._ai_set_default_avatars()
        self.assertEqual(agent.image_1920.content, custom)

    def test_new_agent_gets_default_avatar(self):
        provider = self.env["aih.provider"].create({
            "name": "P", "api_base_url": "https://x/v1", "provider_type": "openai"})
        agent = self.env["aih.agent"].create({
            "name": "Mới", "provider_id": provider.id, "model": "m"})
        self.assertEqual(agent.image_1920.content, _png("default"))
