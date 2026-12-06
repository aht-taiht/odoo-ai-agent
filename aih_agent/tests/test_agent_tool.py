import unittest
from odoo.tests.common import tagged
from .common import AIAgentCase


@tagged("aih_agent", "post_install", "-at_install")
class TestAgentTool(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        if "aih.agent.tool" not in cls.env.registry:
            raise unittest.SkipTest("aih.agent.tool not installed")
        cls.provider = cls.Provider.create({"name": "P",
            "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai"})
        cls.agent = cls.Agent.create({"name": "H", "provider_id": cls.provider.id,
                                      "model": "gpt-4o"})
        cls.Tool = cls.env["aih.agent.tool"]

    # Each test must use a DISTINCT operation for cls.agent —
    # unique(agent_id, operation) SQL constraint will raise IntegrityError otherwise.

    def test_tool_name_is_operation(self):
        t = self.Tool.create({"agent_id": self.agent.id, "operation": "search"})
        self.assertEqual(t.tool_name, "search_records")

    def test_read_op_no_confirmation_by_default(self):
        t = self.Tool.create({"agent_id": self.agent.id, "operation": "read_group"})
        self.assertFalse(t.requires_confirmation)

    def test_write_op_requires_confirmation_by_default(self):
        t = self.Tool.create({"agent_id": self.agent.id, "operation": "write"})
        self.assertTrue(t.requires_confirmation)

    def test_empty_models_means_all(self):
        t = self.Tool.create({"agent_id": self.agent.id, "operation": "search_count"})
        self.assertFalse(t.model_ids)  # empty == all models
