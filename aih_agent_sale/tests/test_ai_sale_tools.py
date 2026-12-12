"""Tests for the aih_agent_sale module — sale-specific tools registered on
the aih_agent ToolRegistry.

Tools under test:
  - create_sale_order    (migrated from aih_agent)
  - create_partner      (migrated from aih_agent)
  - create_product      (migrated from aih_agent)
  - confirm_sale_order  (NEW)
  - cancel_sale_order   (NEW)
  - send_quotation      (NEW)
  - view_invoice        (NEW)
"""

import json
from unittest.mock import patch

from odoo.tests.common import tagged

from odoo.addons.aih_agent.utils.provider_adapter import ChatResult
from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry

from odoo.addons.aih_agent.tests.common import AIAgentCase, FakeAdapter


@tagged("aih_agent_sale", "post_install", "-at_install")
class TestAiSaleTools(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            import unittest
            raise unittest.SkipTest("aih_agent not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "Sales", "provider_id": cls.provider.id,
            "model": "gpt-4o", "system_prompt": "Bán hàng"})
        cls.partner_model = cls.env["ir.model"].search(
            [("model", "=", "res.partner")], limit=1)
        cls.product_model = cls.env["ir.model"].search(
            [("model", "=", "product.template")], limit=1)
        cls.sale_model = cls.env["ir.model"].search(
            [("model", "=", "sale.order")], limit=1)
        enabled = [m.id for m in
                   [cls.partner_model, cls.product_model, cls.sale_model]
                   if m]
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, enabled)]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()
        # Force the aih_agent_sale registry to re-register (in case the
        # Odoo test loader's order put the model load before our
        # tools/__init__.py).
        from odoo.addons.aih_agent_sale.tools import register_all
        register_all()

    def _executor(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        return ToolExecutor(self.agent, self.env.user, channel=self.channel)

    def test_ai_sale_tools_are_registered(self):
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        schemas = build_tool_schemas(self.agent)
        names = {s["function"]["name"] for s in schemas}
        for tool in ("create_sale_order", "create_partner",
                     "create_product", "confirm_sale_order",
                     "cancel_sale_order", "send_quotation", "view_invoice"):
            self.assertIn(tool, names, f"Tool {tool} not exposed.")

    def test_confirm_sale_order_transitions_draft_to_sale(self):
        so = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "C"}).id})
        result = self._executor().run(
            "confirm_sale_order", {"record_id": so.id})
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["state"], "sale")
        so.invalidate_recordset()
        self.assertEqual(so.state, "sale")

    def test_confirm_sale_order_rejects_already_sale(self):
        so = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "C2"}).id})
        so.action_confirm()
        so.invalidate_recordset()
        from odoo.addons.aih_agent.utils.tool_executor import ToolError
        with self.assertRaises(ToolError) as cm:
            self._executor().run(
                "confirm_sale_order", {"record_id": so.id})
        self.assertIn("state", str(cm.exception).lower())

    def test_confirm_sale_order_by_name_lookup(self):
        so = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "CName"}).id,
            # name="SOxxx" is auto-assigned by sequence
        })
        result = self._executor().run(
            "confirm_sale_order", {"record_name": so.name})
        self.assertEqual(result["status"], "done")

    def test_cancel_sale_order_transitions_to_cancel(self):
        so = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "Cx"}).id})
        result = self._executor().run(
            "cancel_sale_order", {"record_id": so.id})
        so.invalidate_recordset()
        self.assertEqual(so.state, "cancel")

    def test_send_quotation_returns_wizard_payload(self):
        so = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "Cw"}).id})
        result = self._executor().run(
            "send_quotation", {"record_id": so.id})
        # action_quotation_send returns a mail composer wizard.
        self.assertEqual(result.get("status"), "wizard")
        self.assertEqual(result.get("wizard_res_model"),
                         "mail.compose.message")

    def test_view_invoice_returns_empty_when_no_invoices(self):
        so = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create(
                {"name": "Ci"}).id})
        result = self._executor().run(
            "view_invoice", {"record_id": so.id})
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["invoices"], [])

    def test_create_sale_order_via_registry_handler(self):
        partner = self.env["res.partner"].create({"name": "RegCustomer"})
        product = self.env["product.template"].create({
            "name": "RegProduct", "type": "consu", "list_price": 10.0})
        result = self._executor().run("create_sale_order", {
            "partner": "RegCustomer",
            "lines": [{"product": "RegProduct", "quantity": 3}],
        })
        self.assertEqual(result["status"], "pending")
        inv = self.env["aih.tool.invocation"].browse(
            result["invocation_id"])
        self.assertEqual(inv.tool_name, "create_sale_order")
        self.assertEqual(inv.arguments["model"], "sale.order")
        self.assertEqual(inv.arguments["values"]["partner_id"],
                         partner.id)

    def test_create_product_via_registry_handler_maps_legacy_type(self):
        # LLM might still send type='product'. On Odoo 19 the alias map
        # remaps it to 'consu' silently; on Odoo 17 it is the native storable
        # type and is kept (falls back to 'consu' when stock is absent).
        from odoo.addons.aih_agent_sale.tests.test_specialized_tools import (
            _storable_type)
        result = self._executor().run("create_product", {
            "name": "LegacyGood",
            "type": "product",  # Odoo 17/18 value
            "sale_price": 5.0,
        })
        self.assertEqual(result["status"], "pending")
        inv = self.env["aih.tool.invocation"].browse(
            result["invocation_id"])
        self.assertEqual(inv.arguments["values"]["type"],
                         _storable_type(self.env))
