"""Tests for the specialized LLM-callable tools (create_product,
create_partner, create_sale_order, create_purchase_order).

These tools give the LLM a cleaner, domain-specific schema instead of
the generic ``create_record`` and avoid the "LLM trained on Odoo 17/18
sends ``product.template.type='product'``" class of bug.

Each tool maps LLM-friendly parameter names to actual Odoo field names,
handles lookups (e.g. category by name → categ_id), and creates a
pending invocation the user must confirm.
"""

import json
from unittest.mock import patch

from odoo.tests.common import tagged

from odoo.addons.aih_agent.utils.provider_adapter import ChatResult

from odoo.addons.aih_agent.tests.common import AIAgentCase, FakeAdapter


def _storable_type(env):
    """Odoo 17's product.template.type for storable goods: 'product', added
    by the stock module; without stock there is none and goods are 'consu'."""
    selection = dict(env["product.template"]._fields["type"].selection)
    return "product" if "product" in selection else "consu"


@tagged("aih_agent_sale", "post_install", "-at_install")
class TestSpecializedTools(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            import unittest
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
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
        cls.purchase_model = cls.env["ir.model"].search(
            [("model", "=", "purchase.order")], limit=1)
        enabled_ids = [m.id for m in [
            cls.partner_model, cls.product_model,
            cls.sale_model, cls.purchase_model] if m]
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, enabled_ids)]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()

    # -- create_product -----------------------------------------------

    def test_create_product_schema_is_exposed(self):
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"] for s in build_tool_schemas(self.agent)}
        self.assertIn("create_product", names)

    def test_create_product_with_friendly_values_creates_pending(self):
        """The LLM passes a friendly schema (type='goods', sale_price=10).
        The handler must map to Odoo fields (list_price=10) and create a
        pending invocation the user confirms.

        Odoo 17: goods + is_storable=True is the storable type 'product'
        (when stock is installed); Odoo 19 writes type='consu' + is_storable."""
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_product", {
            "name": "Sản Phẩm Demo",
            "type": "goods",
            "is_storable": True,
            "sale_price": 10.0,
            "cost": 3.0,
        })
        self.assertEqual(result["status"], "pending")
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        # The pending invocation should carry the Odoo 19-valid values.
        # (We don't materialise the record yet — user hasn't confirmed.)
        args = inv.arguments
        self.assertEqual(args.get("model"), "product.template")
        values = args.get("values") or {}
        self.assertEqual(values.get("name"), "Sản Phẩm Demo")
        self.assertEqual(values.get("type"), _storable_type(self.env))
        self.assertEqual(values.get("list_price"), 10.0)
        self.assertEqual(values.get("standard_price"), 3.0)

    def test_create_product_requires_name(self):
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError) as cm:
            executor.run("create_product", {"type": "goods"})
        self.assertIn("name", str(cm.exception).lower())

    def test_create_product_rejects_unknown_type_alias(self):
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError) as cm:
            executor.run("create_product", {
                "name": "X", "type": "foo_bar_invalid",  # not in alias map
            })
        self.assertIn("type", str(cm.exception).lower())

    def test_create_product_category_lookup_by_name(self):
        """If the LLM passes a category name, the handler looks up the
        matching ``product.category`` and passes its id as ``categ_id``."""
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        categ = self.env["product.category"].create({"name": "DemoCat"})
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_product", {
            "name": "Categ Product",
            "type": "goods",
            "category": "DemoCat",
        })
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        self.assertEqual(inv.arguments["values"]["categ_id"], categ.id)

    def test_create_product_service_type_passes_through(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_product", {
            "name": "Consulting",
            "type": "service",
            "sale_price": 100.0,
        })
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        self.assertEqual(inv.arguments["values"]["type"], "service")
        # service products must NOT be is_storable (cannot track inventory).
        self.assertNotIn("is_storable", inv.arguments["values"])

    # -- create_partner -----------------------------------------------

    def test_create_partner_schema_is_exposed(self):
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"] for s in build_tool_schemas(self.agent)}
        self.assertIn("create_partner", names)

    def test_create_partner_company_maps_to_is_company(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_partner", {
            "name": "ACME Corp",
            "type": "company",
            "is_customer": True,
        })
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        self.assertEqual(inv.arguments["model"], "res.partner")
        values = inv.arguments["values"]
        self.assertEqual(values["name"], "ACME Corp")
        self.assertTrue(values["is_company"])
        self.assertGreater(values.get("customer_rank", 0), 0)

    def test_create_partner_person_sets_customer_rank(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_partner", {
            "name": "Nguyễn Văn A",
            "type": "person",
            "is_customer": True,
            "is_vendor": True,
        })
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        values = inv.arguments["values"]
        self.assertFalse(values["is_company"])
        self.assertGreater(values["customer_rank"], 0)
        self.assertGreater(values["supplier_rank"], 0)

    def test_create_partner_requires_name(self):
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError):
            executor.run("create_partner", {"type": "person"})

    def test_create_partner_country_lookup(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        vn = self.env.ref("base.vn")
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_partner", {
            "name": "Vietnam Co",
            "type": "company",
            "country": "Vietnam",
        })
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        self.assertEqual(inv.arguments["values"]["country_id"], vn.id)

    # -- create_sale_order -------------------------------------------

    def test_create_sale_order_schema_is_exposed(self):
        if not self.sale_model:
            self.skipTest("sale.order not installed in this DB")
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"] for s in build_tool_schemas(self.agent)}
        self.assertIn("create_sale_order", names)

    def test_create_sale_order_resolves_partner_and_product_by_name(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        partner = self.env["res.partner"].create({"name": "Khách Demo"})
        product = self.env["product.template"].create({
            "name": "SP Demo", "type": "consu", "list_price": 10.0})
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_sale_order", {
            "partner": "Khách Demo",
            "lines": [{"product": "SP Demo", "quantity": 2}],
        })
        self.assertEqual(result["status"], "pending")
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        self.assertEqual(inv.arguments["model"], "sale.order")
        values = inv.arguments["values"]
        self.assertEqual(values["partner_id"], partner.id)
        self.assertEqual(len(values["order_line"]), 1)
        # Odoo Command tuple format: (0, 0, {dict}) — line[2] holds the values.
        line = values["order_line"][0]
        self.assertEqual(line[0], 0)
        self.assertEqual(line[1], 0)
        self.assertEqual(line[2], {
            "product_id": product.product_variant_id.id,
            "product_uom_qty": 2})

    def test_create_sale_order_unknown_partner_raises(self):
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        if not self.sale_model:
            self.skipTest("sale.order not installed in this DB")
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError) as cm:
            executor.run("create_sale_order", {
                "partner": "Không tồn tại XYZ",
                "lines": [{"product": "anything", "quantity": 1}],
            })
        self.assertIn("Không tồn tại XYZ", str(cm.exception))

    def test_create_sale_order_requires_lines(self):
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        if not self.sale_model:
            self.skipTest("sale.order not installed in this DB")
        self.env["res.partner"].create({"name": "Empty Test"})
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError):
            executor.run("create_sale_order", {
                "partner": "Empty Test",
                "lines": [],
            })

    # -- create_purchase_order ---------------------------------------

    def test_create_purchase_order_schema_is_exposed(self):
        if not self.purchase_model:
            self.skipTest("purchase.order not installed in this DB")
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        names = {s["function"]["name"] for s in build_tool_schemas(self.agent)}
        self.assertIn("create_purchase_order", names)

    def test_create_purchase_order_resolves_vendor_and_product_by_name(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        if not self.purchase_model:
            self.skipTest("purchase.order not installed in this DB")
        vendor = self.env["res.partner"].create({"name": "Vendor Demo"})
        product = self.env["product.template"].create({
            "name": "Mat 1", "type": "consu", "list_price": 5.0})
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_purchase_order", {
            "vendor": "Vendor Demo",
            "lines": [{"product": "Mat 1", "quantity": 10}],
        })
        self.assertEqual(result["status"], "pending")
        inv = self.env["aih.tool.invocation"].browse(result["invocation_id"])
        self.assertEqual(inv.arguments["model"], "purchase.order")
        values = inv.arguments["values"]
        self.assertEqual(values["partner_id"], vendor.id)
        self.assertEqual(len(values["order_line"]), 1)
        # Command tuple: (0, 0, {dict}); dict is at index 2.
        self.assertEqual(values["order_line"][0][2]["product_id"],
                         product.product_variant_id.id)

    # -- LLM end-to-end (sanity) -------------------------------------

    def test_llm_chooses_create_product_over_create_record(self):
        """The LLM should see the specialized tool in its schema and
        prefer it over the generic create_record for product creation.
        This is a behavioural assertion: the schema is exposed with a
        clearer description so the LLM picks the right one."""
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        schemas = build_tool_schemas(self.agent)
        create_product = next(s for s in schemas
                              if s["function"]["name"] == "create_product")
        desc = create_product["function"]["description"].lower()
        # The description should explicitly say "use this for products"
        # and reference the Odoo version (17 on this branch) to make the
        # LLM prefer it.
        self.assertIn("product", desc)
        self.assertIn("odoo 17", desc)
