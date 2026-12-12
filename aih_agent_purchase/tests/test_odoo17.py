"""Odoo 17 port: a locked purchase order is ``state == 'done'`` here.

Odoo 19 locks a confirmed order with a ``locked`` boolean and keeps ``state == 'purchase'``; Odoo 17
has no such field and moves the order to the 'done' ("Locked") state instead. The tools must treat
both the same way: refuse to confirm or cancel a locked order, still allow billing it.
"""
import unittest
from unittest.mock import patch

from odoo.tests.common import tagged

from odoo.addons.aih_agent.tests.common import AIAgentCase
from odoo.addons.aih_agent.utils.tool_executor import ToolError, ToolExecutor


@tagged("aih_agent_purchase", "post_install", "-at_install")
class TestLockedPurchaseOrder17(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih_agent not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1", "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "PurchaseAgent17", "provider_id": cls.provider.id, "model": "gpt-4o"})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()
        from odoo.addons.aih_agent_purchase.tools import register_all
        register_all()

    def _locked_po(self):
        po = self.env["purchase.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Vendor L"}).id})
        po.button_confirm()
        po.button_done()                     # Odoo 17 "Lock"
        self.assertEqual(po.state, "done")
        return po

    def _run(self, tool, po):
        return ToolExecutor(self.agent, self.env.user, channel=self.channel).run(
            tool, {"record_id": po.id})

    def test_cancel_refuses_locked_order(self):
        po = self._locked_po()
        with self.assertRaisesRegex(ToolError, "locked"):
            self._run("cancel_purchase_order", po)
        self.assertEqual(po.state, "done")

    def test_confirm_refuses_locked_order(self):
        po = self._locked_po()
        with self.assertRaisesRegex(ToolError, "locked"):
            self._run("confirm_purchase_order", po)

    def test_vendor_bill_allowed_on_locked_order(self):
        po = self._locked_po()
        action = {"type": "ir.actions.act_window", "res_model": "account.move"}
        with patch.object(type(po), "action_create_invoice", return_value=action) as create:
            result = self._run("create_vendor_bill", po)
        create.assert_called_once()
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["action"], action)
