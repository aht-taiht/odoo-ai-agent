import unittest
from odoo.tests.common import tagged
from .common import AIAgentCase
from odoo.addons.aih_agent.utils.token_utils import (
    estimate_tokens, html_to_text, build_payload)


@tagged("aih_agent", "post_install", "-at_install")
class TestTokenUtils(AIAgentCase):
    def test_estimate(self):
        self.assertGreaterEqual(estimate_tokens("a" * 40), 10)

    def test_html_to_text_strips_tags(self):
        self.assertEqual(html_to_text("<p>Hello <b>x</b></p>").strip(), "Hello x")

    def test_build_payload_order(self):
        msgs = [{"role": "user", "content": "q1"},
                {"role": "assistant", "content": "a1"}]
        payload = build_payload(system_prompt="SYS", summary="SUM",
                                history=msgs)
        self.assertEqual(payload[0]["role"], "system")
        self.assertIn("SYS", payload[0]["content"])
        self.assertIn("SUM", payload[1]["content"])
        self.assertTrue(any(m["content"] == "q1" for m in payload))

    def test_total_tokens_basic(self):
        from odoo.addons.aih_agent.utils.token_utils import total_tokens
        payload = [{"role": "system", "content": "a" * 40},
                   {"role": "user", "content": "b" * 20}]
        self.assertGreater(total_tokens(payload), 0)

    def test_html_to_text_empty(self):
        self.assertEqual(html_to_text(""), "")

    def test_estimate_empty(self):
        self.assertEqual(estimate_tokens(""), 1)

    def test_build_payload_with_replay(self):
        payload = build_payload("SYS", None, [], replay=[{"role": "tool", "content": "x"}])
        self.assertTrue(any(m.get("role") == "tool" for m in payload))
