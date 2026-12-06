"""Tests for the aih_agent_account module — focuses on schema exposure and
registry wiring. Account state transitions need real chart-of-accounts
data to exercise fully, so we keep the tests lightweight and rely on
the dispatch + state-check tests in aih_agent.tests.test_tool_registry.
"""

import unittest

from odoo.tests.common import tagged

from odoo.addons.aih_agent.tests.common import AIAgentCase


@tagged("aih_agent_account", "post_install", "-at_install")
class TestAiAccountTools(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih_agent not installed")
        move_model = cls.env["ir.model"].search(
            [("model", "=", "account.move")], limit=1)
        if not move_model:
            raise unittest.SkipTest("account.move not installed")
        cls.move_model = move_model
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "AccountAgent", "provider_id": cls.provider.id,
            "model": "gpt-4o"})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()
        from odoo.addons.aih_agent_account.tools import register_all
        register_all()

    def test_ai_account_tools_are_registered(self):
        # Enable both account.move and account.payment on the agent.
        payment_model = self.env["ir.model"].search(
            [("model", "=", "account.payment")], limit=1)
        ids = [self.move_model.id]
        if payment_model:
            ids.append(payment_model.id)
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "create",
            "model_ids": [(6, 0, ids)]})
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"]
                 for s in build_tool_schemas(self.agent)}
        for tool in ("post_invoice", "register_payment",
                     "send_invoice", "reverse_invoice",
                     "post_payment", "validate_payment", "reject_payment"):
            self.assertIn(tool, names, f"Tool {tool} not exposed.")

    def test_ai_account_tools_gated_to_account_agent(self):
        """Without account.move in the agent's model_ids, the account
        tools must NOT appear in the schema (no leakage)."""
        partner_model = self.env["ir.model"].search(
            [("model", "=", "res.partner")], limit=1)
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "create",
            "model_ids": [(6, 0, [partner_model.id])]})
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"]
                 for s in build_tool_schemas(self.agent)}
        for tool in ("post_invoice", "register_payment",
                     "send_invoice", "reverse_invoice"):
            self.assertNotIn(tool, names,
                             f"Account tool {tool} leaked to non-account agent.")
