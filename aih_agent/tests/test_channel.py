import unittest
from odoo.tests.common import tagged
from odoo.exceptions import ValidationError
from .common import AIAgentCase


@tagged("aih_agent", "post_install", "-at_install")
class TestChannel(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({"name": "P",
            "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai"})
        cls.agent = cls.Agent.create({"name": "H", "provider_id": cls.provider.id,
                                      "model": "gpt-4o"})

    def test_open_session_creates_ai_chat(self):
        channel = self.agent._get_or_create_chat()
        self.assertEqual(channel.channel_type, "aih_chat")
        self.assertEqual(channel.sudo().aih_agent_id, self.agent)
        members = channel.channel_member_ids.partner_id
        self.assertIn(self.env.user.partner_id, members)
        self.assertIn(self.agent.partner_id, members)

    def test_open_chat_returns_action(self):
        action = self.agent.action_open_chat()
        self.assertEqual(action["type"], "ir.actions.client")
        self.assertEqual(action["tag"], "aih_agent.open_chat")
        self.assertIn("channel_id", action.get("params", {}))
        # The JS handler (aih_agent/static/src/launcher/open_chat.js) is the
        # only registered consumer of this tag — pin the contract here.
        self.assertTrue(
            self.env["ir.module.module"].sudo().search_count(
                [("name", "=", "aih_agent")]),
            "aih_agent module must be installed for the launcher to load",
        )

    def test_ai_agent_requires_ai_chat_type(self):
        with self.assertRaises(ValidationError):
            self.env["discuss.channel"].create({
                "name": "x", "channel_type": "channel",
                "aih_agent_id": self.agent.id})
