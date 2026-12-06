import unittest
from odoo.tests.common import tagged
from .common import AIAgentCase


@tagged("aih_agent", "post_install", "-at_install")
class TestInvocation(AIAgentCase):
    def test_create_invocation(self):
        inv = self.env["aih.tool.invocation"].create({
            "tool_name": "search_count", "res_model": "res.partner",
            "arguments": {"model": "res.partner"}, "state": "done",
        })
        self.assertEqual(inv.state, "done")
        self.assertEqual(inv.arguments["model"], "res.partner")
