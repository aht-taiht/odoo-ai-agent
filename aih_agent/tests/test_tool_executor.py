import unittest

from odoo.tests.common import tagged

from .common import AIAgentCase
from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor, ToolError


@tagged("aih_agent", "post_install", "-at_install")
class TestToolExecutor(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({
            "name": "P",
            "api_base_url": "https://x/v1",
            "api_key": "sk",
            "provider_type": "openai",
        })
        cls.agent = cls.Agent.create({
            "name": "H",
            "provider_id": cls.provider.id,
            "model": "gpt-4o",
        })
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        Tool = cls.env["aih.agent.tool"]
        # Create all tools upfront — shared cls.agent has unique(agent_id, operation)
        cls.search_tool = Tool.create({
            "agent_id": cls.agent.id,
            "operation": "search",
            "model_ids": [(6, 0, cls.partner_model.ids)],
        })
        cls.count_tool = Tool.create({
            "agent_id": cls.agent.id,
            "operation": "search_count",
            "model_ids": [(6, 0, cls.partner_model.ids)],
        })
        cls.read_tool = Tool.create({
            "agent_id": cls.agent.id,
            "operation": "read",
            "model_ids": [(6, 0, cls.partner_model.ids)],
        })
        cls.group_tool = Tool.create({
            "agent_id": cls.agent.id,
            "operation": "read_group",
            "model_ids": [(6, 0, cls.partner_model.ids)],
        })

    def _exec(self, agent=None):
        return ToolExecutor(agent or self.agent, self.env.user)

    def test_blacklisted_model_rejected(self):
        # search_tool only allows res.partner, but blacklist check happens first
        with self.assertRaises(ToolError):
            self._exec().run("search_records",
                             {"model": "ir.config_parameter", "domain": []})

    def test_model_not_in_allowlist_rejected(self):
        # count_tool only allows res.partner; res.users is not in the list
        with self.assertRaises(ToolError):
            self._exec().run("search_count", {"model": "res.users", "domain": []})

    def test_search_count_runs(self):
        res = self._exec().run("search_count", {"model": "res.partner", "domain": []})
        self.assertIsInstance(res["count"], int)

    def test_read_group_aggregates(self):
        res = self._exec().run("read_group", {
            "model": "res.partner",
            "domain": [],
            "groupby": ["is_company"],
            "aggregates": ["__count"],
        })
        self.assertIn("groups", res)

    def test_domain_restriction_applied(self):
        # Create a separate agent with a domain-restricted search_count tool
        agent2 = self.Agent.create({
            "name": "H2",
            "provider_id": self.provider.id,
            "model": "gpt-4o",
        })
        self.env["aih.agent.tool"].create({
            "agent_id": agent2.id,
            "operation": "search_count",
            "model_ids": [(6, 0, self.partner_model.ids)],
            "domain_restriction": "[('is_company','=',True)]",
        })
        all_companies = self.env["res.partner"].search_count([("is_company", "=", True)])
        res = ToolExecutor(agent2, self.env.user).run(
            "search_count", {"model": "res.partner", "domain": []}
        )
        self.assertEqual(res["count"], all_companies)

    def test_invalid_field_in_domain_rejected(self):
        with self.assertRaises(ToolError):
            self._exec().run("search_count",
                             {"model": "res.partner", "domain": [["nope", "=", 1]]})

    def test_read_records_applies_domain_restriction(self):
        # An agent restricted to companies must not read an individual by id.
        agent2 = self.Agent.create({
            "name": "H3", "provider_id": self.provider.id, "model": "gpt-4o",
        })
        self.env["aih.agent.tool"].create({
            "agent_id": agent2.id, "operation": "read",
            "model_ids": [(6, 0, self.partner_model.ids)],
            "domain_restriction": "[('is_company','=',True)]",
        })
        person = self.env["res.partner"].create({
            "name": "Individual", "is_company": False})
        res = ToolExecutor(agent2, self.env.user).run(
            "read_records", {"model": "res.partner", "ids": [person.id]})
        self.assertEqual(res["records"], [],
                         "domain_restriction must filter read_records by id")

    def test_get_model_fields_respects_allowlist(self):
        # cls.agent's tools only allow res.partner.
        ok = self._exec().run("get_model_fields", {"model": "res.partner"})
        self.assertIn("name", ok["fields"])
        with self.assertRaises(ToolError):
            self._exec().run("get_model_fields", {"model": "res.users"})

    def test_search_records_attaches_link(self):
        # Every returned record must carry a ready-to-use /mail/view link so the
        # LLM never constructs URLs itself.
        company = self.env["res.partner"].create({"name": "Acme", "is_company": True})
        res = self._exec().run("search_records", {
            "model": "res.partner",
            "domain": [["id", "=", company.id]],
            "fields": ["name"],
        })
        self.assertTrue(res["records"], "expected at least one record")
        link = res["records"][0]["link"]
        self.assertIn("/mail/view?model=res.partner&res_id=%s" % company.id, link)

    def test_read_records_attaches_link(self):
        company = self.env["res.partner"].create({"name": "Beta", "is_company": True})
        res = self._exec().run("read_records", {
            "model": "res.partner", "ids": [company.id], "fields": ["name"]})
        self.assertEqual(res["records"][0]["link"].split("res_id=")[-1],
                         str(company.id))
