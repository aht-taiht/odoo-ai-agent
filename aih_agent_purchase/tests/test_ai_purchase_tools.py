"""Tests for the aih_agent_purchase module."""

import unittest

from odoo.tests.common import tagged

from odoo.addons.aih_agent.tests.common import AIAgentCase
from odoo.addons.aih_agent.utils.tool_executor import ToolError


@tagged("aih_agent_purchase", "post_install", "-at_install")
class TestAiPurchaseTools(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih_agent not installed")
        # Skip entirely if purchase module isn't installed in this DB.
        purchase_model = cls.env["ir.model"].search(
            [("model", "=", "purchase.order")], limit=1)
        if not purchase_model:
            raise unittest.SkipTest("purchase.order not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "PurchaseAgent", "provider_id": cls.provider.id,
            "model": "gpt-4o"})
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, [purchase_model.id])]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()
        from odoo.addons.aih_agent_purchase.tools import register_all
        register_all()

    def _executor(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        return ToolExecutor(self.agent, self.env.user, channel=self.channel)

    def test_ai_purchase_tools_are_registered(self):
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"]
                 for s in build_tool_schemas(self.agent)}
        for tool in ("create_purchase_order", "confirm_purchase_order",
                     "cancel_purchase_order", "create_vendor_bill",
                     "view_vendor_bill"):
            self.assertIn(tool, names, f"Tool {tool} not exposed.")

    def test_create_purchase_order_creates_pending(self):
        self.env["res.partner"].create({"name": "Vendor A"})
        self.env["product.template"].create({
            "name": "Mat A", "type": "consu", "list_price": 5.0})
        result = self._executor().run("create_purchase_order", {
            "vendor": "Vendor A",
            "lines": [{"product": "Mat A", "quantity": 10}],
        })
        self.assertEqual(result["status"], "pending")
        inv = self.env["aih.tool.invocation"].browse(
            result["invocation_id"])
        self.assertEqual(inv.tool_name, "create_purchase_order")
        self.assertEqual(inv.arguments["model"], "purchase.order")

    def test_confirm_purchase_order_transitions_state(self):
        po = self.env["purchase.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "Vendor C"}).id})
        result = self._executor().run(
            "confirm_purchase_order", {"record_id": po.id})
        po.invalidate_recordset()
        self.assertEqual(result["state"], po.state)
        # Without approval config, it should be 'purchase'.
        self.assertIn(po.state, ("purchase", "to approve"))

    def test_cancel_purchase_order_transitions_to_cancel(self):
        po = self.env["purchase.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "Vendor X"}).id})
        self._executor().run(
            "cancel_purchase_order", {"record_id": po.id})
        po.invalidate_recordset()
        self.assertEqual(po.state, "cancel")

    def test_create_vendor_bill_rejects_draft_po(self):
        po = self.env["purchase.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "Vendor V"}).id})
        with self.assertRaises(ToolError) as cm:
            self._executor().run(
                "create_vendor_bill", {"record_id": po.id})
        self.assertIn("purchase", str(cm.exception).lower())
