import unittest
from odoo.tests.common import tagged
from .common import AIAgentCase


@tagged("aih_agent", "post_install", "-at_install")
class TestProvider(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None:
            raise unittest.SkipTest("aih.provider not installed")

    def test_create_provider_defaults(self):
        p = self.Provider.create({
            "name": "OpenAI",
            "api_base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
        })
        self.assertEqual(p.provider_type, "openai")
        self.assertEqual(p.timeout, 120)
        self.assertTrue(p.active)

    def test_api_key_field_group_restricted(self):
        # api_key must carry a groups attribute so non-managers cannot read it
        field = self.Provider._fields["api_key"]
        self.assertTrue(getattr(field, "groups", False),
                        "api_key must be group-restricted")

    def test_action_test_connection_ok(self):
        from unittest.mock import patch
        p = self.Provider.create({"name": "P", "api_base_url": "https://x/v1",
                                  "api_key": "sk"})
        with patch("odoo.addons.aih_agent.utils.provider_adapter."
                   "OpenAIAdapter.test_connection", return_value=True):
            action = p.action_test_connection()
        self.assertEqual(action["params"]["type"], "success")
