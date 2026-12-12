from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.aih_agent.utils.provider_adapter import ChatResult

from .common import FakeAdapter


@tagged("aih_agent", "post_install", "-at_install")
class TestCardGaugeTour(HttpCase):
    def test_card_only_reply_and_gauge_in_discuss(self):
        admin = self.env.ref("base.user_admin")
        provider = self.env["aih.provider"].create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        agent = self.env["aih.agent"].create({
            "name": "Sales", "provider_id": provider.id,
            "model": "gpt-4o", "system_prompt": "Bán hàng"})
        self.env["aih.agent.tool"].create({
            "agent_id": agent.id, "operation": "create",
            "model_ids": [(6, 0, self.env["ir.model"]._get("res.partner").ids)]})
        channel = agent.with_user(admin)._get_or_create_chat()
        call = {"id": "c1", "type": "function", "function": {
            "name": "create_record",
            "arguments": '{"model":"res.partner","values":{"name":"Card Only"}}'}}
        fake = FakeAdapter([
            ChatResult(content="", tool_calls=[call], usage={"total_tokens": 4}),
            ChatResult(content="", tool_calls=[], usage={"total_tokens": 10}),
        ])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter", return_value=fake):
            channel.with_user(admin).aih_post_and_reply("tạo khách hàng Card Only")
        self.start_tour(f"/web#action=mail.action_discuss&active_id=discuss.channel_{channel.id}",
                        "aih_agent_card_and_gauge", login="admin")
