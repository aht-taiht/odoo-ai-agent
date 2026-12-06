import unittest
from odoo.tests.common import tagged
from .common import AIAgentCase


@tagged("aih_agent", "post_install", "-at_install")
class TestPartnerFlag(AIAgentCase):
    """Tests that don't need aih.agent to exist."""

    def test_partner_has_agent_flag(self):
        p = self.env["res.partner"].create({"name": "Bot"})
        self.assertFalse(p.aih_is_agent)


@tagged("aih_agent", "post_install", "-at_install")
class TestAgent(AIAgentCase):
    """Tests for aih.agent model."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")

    def _provider(self):
        return self.Provider.create({"name": "P", "api_base_url": "https://x/v1",
                                     "api_key": "sk", "provider_type": "openai"})

    def test_create_agent_creates_partner(self):
        a = self.Agent.create({"name": "Helper", "provider_id": self._provider().id,
                               "model": "gpt-4o"})
        self.assertTrue(a.partner_id)
        self.assertTrue(a.partner_id.aih_is_agent)
        self.assertEqual(a.partner_id.name, "Helper")
        self.assertEqual(a.max_context_tokens, 32000)
        self.assertEqual(a.auto_compact_threshold, 0.8)

    def test_temperature_nullable(self):
        a = self.Agent.create({"name": "H", "provider_id": self._provider().id,
                               "model": "gpt-4o"})
        self.assertFalse(a.temperature)  # unset by default => not sent to API

    def test_create_agent_with_existing_partner_uses_it(self):
        p = self.env["res.partner"].create({"name": "Existing"})
        a = self.Agent.create({"name": "A", "provider_id": self._provider().id,
                               "model": "gpt-4o", "partner_id": p.id})
        self.assertEqual(a.partner_id, p)
        # The partner should not have been auto-flagged as agent
        self.assertFalse(p.aih_is_agent)
