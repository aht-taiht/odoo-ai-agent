"""Odoo 17 port: account.payment has no 'in_process' / 'paid' / 'rejected' states here.

Odoo 18+ added ``account.payment.action_validate`` (in_process → paid) and ``action_reject``
(→ rejected). Odoo 17 has neither: a posted payment counts as paid once it is reconciled with a
bank statement line, and a payment is undone by resetting it to draft and cancelling it. The two
tools stay registered (same tool set as 19) but explain that instead of failing on a missing
method — an AttributeError is not a ToolError, so it would abort the whole chat turn.
"""
import unittest

from odoo.tests.common import tagged

from odoo.addons.aih_agent.tests.common import AIAgentCase
from odoo.addons.aih_agent.utils.tool_executor import ToolError, ToolExecutor


@tagged("aih_agent_account", "post_install", "-at_install")
class TestPaymentStates17(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih_agent not installed")
        cls.bank = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.env.company.id)], limit=1)
        if not cls.bank:
            raise unittest.SkipTest("no bank journal (chart of accounts not installed)")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1", "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "AccountAgent17", "provider_id": cls.provider.id, "model": "gpt-4o"})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()
        from odoo.addons.aih_agent_account.tools import register_all
        register_all()

    def _posted_payment(self):
        payment = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.env["res.partner"].create({"name": "Payer"}).id,
            "amount": 10.0, "journal_id": self.bank.id})
        payment.action_post()
        self.assertEqual(payment.state, "posted")
        return payment

    def _run(self, tool, payment):
        return ToolExecutor(self.agent, self.env.user, channel=self.channel).run(
            tool, {"record_id": payment.id})

    def test_reject_payment_explains_instead_of_crashing(self):
        payment = self._posted_payment()
        with self.assertRaisesRegex(ToolError, "draft"):
            self._run("reject_payment", payment)
        self.assertEqual(payment.state, "posted")

    def test_validate_payment_explains_reconciliation(self):
        payment = self._posted_payment()
        with self.assertRaisesRegex(ToolError, "reconcil"):
            self._run("validate_payment", payment)
        self.assertEqual(payment.state, "posted")
