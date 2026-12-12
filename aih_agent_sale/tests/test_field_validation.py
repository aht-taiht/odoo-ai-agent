"""Tests for LLM hallucination guards in the tool executor.

The LLM is trained on other Odoo versions and may send values that don't
match this database's schema. Odoo 17 (this branch) has
``product.template.type`` in ``('consu', 'service')``, plus 'product' (the
storable type) with stock and 'combo' with Point of Sale; Odoo 18+ dropped
'product' and moved inventory tracking to an ``is_storable`` boolean.

These tests verify the tool executor pre-validates Selection field
values BEFORE creating a pending invocation, so the LLM gets a
structured error (and can self-correct) instead of crashing at the
final ``action_confirm`` step — which is what broke in production on
2026-06-16 with the product-demo scenario.
"""

import json

from odoo.tests.common import tagged

from odoo.addons.aih_agent.tests.common import AIAgentCase


@tagged("aih_agent_sale", "post_install", "-at_install")
class TestFieldValidation(AIAgentCase):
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
            "name": "H", "provider_id": cls.provider.id, "model": "gpt-4o"})
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.product_model = cls.env["ir.model"]._get("product.template")
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, [cls.partner_model.id, cls.product_model.id])]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()

    def test_create_product_with_obsolete_type_value_is_rejected(self):
        """LLM sent a product.template.type this Odoo does not have.
        Executor must reject before creating a pending invocation, so the
        LLM gets a clean error and can self-correct.

        Odoo 17: 'product' is valid here (the storable type, stock) and so is
        'combo' (Point of Sale), so the invalid value is 'goods' — create_product's
        alias, which create_record does not translate. 19.0 sends 'product'."""
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError) as cm:
            executor.run("create_record", {
                "model": "product.template",
                "values": {
                    "name": "Demo Product",
                    "type": "goods",  # create_product alias, not an Odoo 17 value
                    "list_price": 10.0,
                },
            })
        # Error message should name the field and the invalid value so
        # the LLM can read it back and correct itself.
        msg = str(cm.exception)
        self.assertIn("type", msg)
        self.assertIn("goods", msg)
        # No pending invocation should have been created — we want the
        # error to be returned to the LLM, not a useless card.
        pending = self.env["aih.tool.invocation"].search([
            ("channel_id", "=", self.channel.id),
            ("state", "=", "pending")])
        self.assertFalse(pending)

    def test_create_product_with_valid_o19_values_succeeds(self):
        """Sanity: Odoo 19-valid values pass validation and create a
        pending invocation as normal. Only 'type' is required; the
        legacy 'is_storable' flag belongs to the stock module which
        may or may not be installed, so we don't set it here."""
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("create_record", {
            "model": "product.template",
            "values": {
                "name": "Demo Product",
                "type": "consu",
                "list_price": 10.0,
                "standard_price": 3.0,
            },
        })
        self.assertEqual(result["status"], "pending")
        self.assertIn("invocation_id", result)

    def test_create_partner_with_invalid_selection_raises(self):
        """Regression guard: any Selection field, any model — invalid
        values must be caught pre-invocation."""
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError):
            executor.run("create_record", {
                "model": "res.partner",
                "values": {
                    "name": "Bad",
                    "type": "invalid_not_a_real_type",  # res.partner has no `type`
                },
            })

    def test_system_prompt_documents_o19_product_type_values(self):
        """The LLM should be told the valid values for product.template.type
        in the system prompt, so it doesn't hallucinate based on training data
        from another Odoo version. (Name kept from 19.0; on Odoo 17 the prompt
        documents 17's values and warns that is_storable does not exist.)"""
        from odoo.addons.aih_agent.utils.system_prompt import build_system_prompt
        prompt = build_system_prompt(self.env, self.agent)
        # Must mention 'consu' as the goods value.
        self.assertIn("'consu'", prompt)
        # Must mention is_storable — on Odoo 17 to say it does not exist
        # (storable goods are type 'product'), so the LLM self-corrects.
        self.assertIn("is_storable", prompt)
        # The literal substring "type='product'" must NOT appear in the
        # prompt — that exact string would teach the LLM the bad value.
        self.assertNotIn("type='product'", prompt)


@tagged("aih_agent_sale", "post_install", "-at_install")
class TestRelationFieldValidation(AIAgentCase):
    """Validate that m2o/m2m IDs in create values actually exist BEFORE
    the pending invocation is created. Catches the LLM-hallucinated
    country_id / state_id class of bug at tool-call time, not at
    confirm time."""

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
            "name": "Rel", "provider_id": cls.provider.id,
            "model": "gpt-4o"})
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, [cls.partner_model.id])]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()

    def _executor(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        return ToolExecutor(self.agent, self.env.user, channel=self.channel)

    def test_create_partner_with_invalid_country_id_raises_before_pending(self):
        """The original bug: LLM sent country_id=256 (a country that
        doesn't exist in this DB). The validation must catch this at
        create_pending time, not at action_confirm time."""
        from odoo.addons.aih_agent.utils.tool_executor import ToolError
        # 999999 is definitely not a country id.
        with self.assertRaises(ToolError) as cm:
            self._executor().run("create_record", {
                "model": "res.partner",
                "values": {
                    "name": "DHG Pharma",
                    "country_id": 999999,
                },
            })
        msg = str(cm.exception)
        # Error must be specific so the LLM can self-correct.
        self.assertIn("country_id", msg)
        self.assertIn("999999", msg)
        self.assertIn("res.country", msg)
        # NO pending invocation should have been created.
        pending = self.env["aih.tool.invocation"].search([
            ("channel_id", "=", self.channel.id),
            ("state", "=", "pending")])
        self.assertFalse(pending,
            f"Pending invocation was created despite invalid FK: {pending}")

    def test_create_partner_with_valid_country_id_passes(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolError
        vietnam = self.env["res.country"].search(
            [("name", "=", "Vietnam")], limit=1)
        if not vietnam:
            self.skipTest("Vietnam country not loaded in this DB")
        result = self._executor().run("create_record", {
            "model": "res.partner",
            "values": {
                "name": "ACME VN",
                "country_id": vietnam.id,
            },
        })
        self.assertEqual(result["status"], "pending")

    def test_create_partner_with_invalid_state_id_raises(self):
        """Same validation for state_id (partner state — also m2o)."""
        from odoo.addons.aih_agent.utils.tool_executor import ToolError
        with self.assertRaises(ToolError) as cm:
            self._executor().run("create_record", {
                "model": "res.partner",
                "values": {
                    "name": "X",
                    "state_id": 999999,
                },
            })
        self.assertIn("state_id", str(cm.exception))

    def test_create_partner_with_invalid_parent_id_raises(self):
        """Validation also covers parent_id (self-referential m2o)."""
        from odoo.addons.aih_agent.utils.tool_executor import ToolError
        with self.assertRaises(ToolError):
            self._executor().run("create_record", {
                "model": "res.partner",
                "values": {
                    "name": "Child",
                    "parent_id": 999999,
                },
            })

    def test_create_partner_with_invalid_category_id_raises(self):
        """m2m: category_id (res.partner.category)."""
        from odoo.addons.aih_agent.utils.tool_executor import ToolError
        with self.assertRaises(ToolError) as cm:
            self._executor().run("create_record", {
                "model": "res.partner",
                "values": {
                    "name": "X",
                    "category_id": [999999],
                },
            })
        self.assertIn("category_id", str(cm.exception))
