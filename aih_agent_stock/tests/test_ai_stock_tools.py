"""Tests for the aih_agent_stock module.

Workflow state-transition tests for stock.picking are intentionally
lightweight here: setting up a usable picking requires non-trivial
stock data (warehouses, locations, moves with quants). The dispatcher
and state-check are covered by the shared tests in
``aih_agent.tests.test_tool_registry`` + the workflow helper tests in
the same module. Here we focus on the aih_agent_stock-specific behaviour:
schema exposure and registry wiring.
"""

import unittest

from odoo.tests.common import tagged

from odoo.addons.aih_agent.tests.common import AIAgentCase


@tagged("aih_agent_stock", "post_install", "-at_install")
class TestAiStockTools(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih_agent not installed")
        picking_model = cls.env["ir.model"].search(
            [("model", "=", "stock.picking")], limit=1)
        if not picking_model:
            raise unittest.SkipTest("stock.picking not installed")
        cls.picking_model = picking_model
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "StockAgent", "provider_id": cls.provider.id,
            "model": "gpt-4o"})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()
        from odoo.addons.aih_agent_stock.tools import register_all
        register_all()

    def test_ai_stock_tools_are_registered(self):
        # Enable the stock tool on the agent for this test.
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "create",
            "model_ids": [(6, 0, [self.picking_model.id])]})
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"]
                 for s in build_tool_schemas(self.agent)}
        for tool in ("confirm_picking", "assign_picking",
                     "validate_picking", "cancel_picking"):
            self.assertIn(tool, names, f"Tool {tool} not exposed.")

    def test_ai_stock_tools_gated_to_stock_picking_agent(self):
        """When the agent's model_ids do NOT include stock.picking,
        the stock tools must NOT appear in the schema (no leakage)."""
        partner_model = self.env["ir.model"].search(
            [("model", "=", "res.partner")], limit=1)
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "create",
            "model_ids": [(6, 0, [partner_model.id])]})
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"]
                 for s in build_tool_schemas(self.agent)}
        for tool in ("confirm_picking", "assign_picking",
                     "validate_picking", "cancel_picking"):
            self.assertNotIn(tool, names,
                             f"Stock tool {tool} leaked to a non-stock agent.")

    def test_validate_picking_returns_wizard_payload_for_partial(self):
        """When button_validate returns a backorder wizard, the handler
        surfaces the wizard model so the LLM can fill it in."""
        # We can't easily build a real partial picking here; instead,
        # patch the executor to return a fake action dict and verify
        # the handler routes it through _workflow_describe_wizard.
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry
        from unittest.mock import patch as mpatch

        executor = ToolExecutor(self.agent, self.env.user)

        def fake_resolve(model, ref, *a, **kw):
            # Build a fake record with the attributes the handler reads.
            class FakeRec:
                id = 1
                state = "assigned"
                display_name = "WH/TEST/0001"
                def button_validate(self):
                    return {"type": "ir.actions.act_window",
                            "res_model": "stock.backorder.confirmation",
                            "view_mode": "form", "target": "new"}
            return FakeRec()

        with mpatch.object(executor, "_workflow_resolve_record",
                           side_effect=fake_resolve):
            result = ToolRegistry.get_handler("validate_picking")(executor, {
                "record_id": 1})
        self.assertEqual(result["status"], "wizard")
        self.assertEqual(result["wizard_res_model"],
                         "stock.backorder.confirmation")
        self.assertEqual(result["tool"], "validate_picking")
