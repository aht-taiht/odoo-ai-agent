import unittest
from unittest.mock import patch

from odoo.tests.common import tagged

from .common import AIAgentCase, FakeAdapter
from odoo.addons.aih_agent.utils.provider_adapter import ChatResult


@tagged("aih_agent", "post_install", "-at_install")
class TestUsageDashboard(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.Log = cls.env["aih.usage.log"]
        cls.provider = cls.Provider.create({
            "name": "OpenAI P", "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai",
            "price_input_per_1m": 10.0, "price_output_per_1m": 30.0})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id, "model": "gpt-4o"})

    def test_log_turn_computes_cost_from_provider_prices(self):
        # 0.1M input @10 = 1.0 ; 0.1M output @30 = 3.0 ; total cost = 4.0
        rec = self.Log.log_turn({
            "provider_id": self.provider.id, "model": "gpt-4o",
            "prompt_tokens": 100000, "completion_tokens": 100000,
            "total_tokens": 200000, "status": "ok"})
        self.assertAlmostEqual(rec.cost, 4.0, places=4)

    def test_log_turn_cost_zero_without_price(self):
        p2 = self.Provider.create({
            "name": "Free", "api_base_url": "https://y/v1", "api_key": "k",
            "provider_type": "openai"})
        rec = self.Log.log_turn({
            "provider_id": p2.id, "model": "m",
            "prompt_tokens": 999, "completion_tokens": 999,
            "total_tokens": 1998, "status": "ok"})
        self.assertEqual(rec.cost, 0.0)

    def test_chat_turn_writes_db_usage_row(self):
        ch = self.agent._get_or_create_chat()
        before = self.Log.search_count([("agent_id", "=", self.agent.id)])
        fake = FakeAdapter([ChatResult(
            content="hi", usage={"prompt_tokens": 50, "completion_tokens": 10,
                                 "total_tokens": 60})])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            ch.aih_post_and_reply("xin chào")
        rows = self.Log.search([("agent_id", "=", self.agent.id)], order="id desc")
        self.assertEqual(len(rows) - 0, before + 1)
        row = rows[0]
        self.assertEqual(row.total_tokens, 60)
        self.assertEqual(row.model, "gpt-4o")
        self.assertEqual(row.provider_id, self.provider)
        self.assertEqual(row.user_id, self.env.user)

    def test_read_group_by_provider(self):
        # Dashboard aggregation: total tokens grouped by provider.
        self.Log.log_turn({"provider_id": self.provider.id, "model": "gpt-4o",
                           "total_tokens": 100, "status": "ok"})
        self.Log.log_turn({"provider_id": self.provider.id, "model": "gpt-4o",
                           "total_tokens": 250, "status": "ok"})
        groups = self.Log._read_group(
            [("provider_id", "=", self.provider.id)],
            groupby=["provider_id"], aggregates=["total_tokens:sum"])
        self.assertTrue(groups)
        self.assertGreaterEqual(groups[0][1], 350)
