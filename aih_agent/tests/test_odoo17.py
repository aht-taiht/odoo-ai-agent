"""Odoo 17 port: behaviour that only differs on 17, so the tests from 19.0 cannot see it."""
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.aih_agent.utils.system_prompt import build_system_prompt


@tagged("aih_agent", "post_install", "-at_install")
class TestOdoo17Port(TransactionCase):

    def test_timeout_cron_keeps_repeating(self):
        # Odoo 17's ir.cron runs a job ``numbercall`` times (default 1, then it stops);
        # 19 has no such field. The pending-invocation timeout must keep running.
        cron = self.env.ref("aih_agent.cron_invocation_timeout")
        self.assertEqual(cron.numbercall, -1)

    def test_system_prompt_names_odoo_17(self):
        provider = self.env["aih.provider"].create({
            "name": "P", "api_base_url": "https://x/v1", "provider_type": "openai"})
        agent = self.env["aih.agent"].create({
            "name": "V", "provider_id": provider.id, "model": "m"})
        prompt = build_system_prompt(self.env, agent)
        self.assertIn("Odoo 17 ERP", prompt)
        self.assertNotIn("Odoo 19", prompt)
