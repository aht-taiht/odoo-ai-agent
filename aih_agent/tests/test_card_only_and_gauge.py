"""Two things a user saw wrong in Discuss.

- An agent reply made only of a confirmation card (no text) showed as "This
  message has been removed": the body was an empty placeholder <div>, which
  Discuss treats as an empty, deleted message.
- The token gauge listened to every channel's token updates: the payload did
  not say which channel it was about.
"""
from unittest.mock import patch

from odoo.tests.common import tagged
from odoo.tools.mail import html2plaintext

from odoo.addons.aih_agent.utils.provider_adapter import ChatResult

from .common import AIAgentCase, FakeAdapter


@tagged("aih_agent", "post_install", "-at_install")
class TestCardOnlyAndGauge(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            import unittest
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "Sales", "provider_id": cls.provider.id,
            "model": "gpt-4o", "system_prompt": "Bán hàng"})
        partner_model = cls.env["ir.model"]._get("res.partner")
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, partner_model.ids)]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()

    def _turn(self, final_text):
        call = {"id": "c1", "type": "function", "function": {
            "name": "create_record",
            "arguments": '{"model":"res.partner","values":{"name":"Card Only"}}'}}
        fake = FakeAdapter([
            ChatResult(content="", tool_calls=[call], usage={"total_tokens": 4}),
            ChatResult(content=final_text, tool_calls=[], usage={"total_tokens": 10}),
        ])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter", return_value=fake):
            self.channel.aih_post_and_reply("tạo khách hàng Card Only")
        inv = self.env["aih.tool.invocation"].search([("channel_id", "=", self.channel.id)], order="id desc", limit=1)
        return inv, inv.message_id

    def test_card_only_reply_is_not_an_empty_message(self):
        inv, msg = self._turn("")
        self.assertIn(f'data-oe-id="{inv.id}"', str(msg.body))
        self.assertTrue(html2plaintext(str(msg.body)).strip(),
                        "a card-only reply must carry text, or Discuss shows it as removed")

    def test_token_update_names_its_channel(self):
        sent = []
        Bus = type(self.env["bus.bus"])
        real = Bus._sendone

        def spy(bus, target, notification_type, message):
            sent.append((notification_type, message))
            return real(bus, target, notification_type, message)

        with patch.object(Bus, "_sendone", spy):
            self._turn("Đã gửi yêu cầu.")
        updates = [m for t, m in sent if t == "aih_agent/token_update"]
        self.assertTrue(updates)
        self.assertTrue(all(m.get("channel_id") == self.channel.id for m in updates))
