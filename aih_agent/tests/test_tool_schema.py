import unittest
from odoo.tests.common import tagged
from .common import AIAgentCase
from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas, BLACKLIST_MODELS


@tagged("aih_agent", "post_install", "-at_install")
class TestToolSchema(AIAgentCase):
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
        cls.partner_model = cls.env["ir.model"]._get("res.partner")

    def test_specific_models_become_enum(self):
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "search",
            "model_ids": [(6, 0, self.partner_model.ids)]})
        schemas = build_tool_schemas(self.agent)
        search = next(s for s in schemas if s["function"]["name"] == "search_records")
        model_param = search["function"]["parameters"]["properties"]["model"]
        self.assertEqual(model_param.get("enum"), ["res.partner"])

    def test_empty_models_no_enum(self):
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "search_count"})
        schemas = build_tool_schemas(self.agent)
        cnt = next(s for s in schemas if s["function"]["name"] == "search_count")
        self.assertNotIn("enum", cnt["function"]["parameters"]["properties"]["model"])

    def test_get_model_fields_always_present(self):
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "read"})
        names = [s["function"]["name"] for s in build_tool_schemas(self.agent)]
        self.assertIn("get_model_fields", names)

    def test_blacklist_contains_sensitive(self):
        self.assertIn("ir.config_parameter", BLACKLIST_MODELS)
