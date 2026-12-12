"""Tests for the inline-confirmation card placeholder in the assistant body.

When an agent turn produces one or more pending `aih.tool.invocation` rows,
the assistant's reply must embed a `<div data-oe-model="aih.tool.invocation"
data-oe-id="<id>">` placeholder per invocation. The Discuss-message-view JS
patch (`static/src/ai_invocation_card/patch_message.js`) finds these and
mounts the `AiInvocationCard` OWL component into them.

These tests cover the SERVER side: the placeholder is correctly appended
to the assistant body and the data-oe-* attributes survive Odoo's
`html_sanitize` whitelist (which strips unknown ``data-*`` attrs — the
``data-ai-invocation-id`` name from the Phase 2 design spec would be lost).
"""

from unittest.mock import patch

from odoo.tests.common import tagged

from odoo.addons.aih_agent.utils.provider_adapter import ChatResult

from .common import AIAgentCase, FakeAdapter


@tagged("aih_agent", "post_install", "-at_install")
class TestCardPlaceholder(AIAgentCase):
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
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, cls.partner_model.ids)]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()

    def _create_call(self, call_id, name):
        return {"id": call_id, "type": "function",
                "function": {"name": "create_record",
                             "arguments": (
                                 '{"model":"res.partner",'
                                 f'"values":{{"name":"{name}"}}}}')}}

    def test_assistant_message_embeds_placeholder_for_each_pending(self):
        """After a turn that creates 2 pending invocations, the assistant
        message body contains one REAL <div> placeholder per invocation
        (not the escaped &lt;div&gt; text — which the JS patch cannot find)."""
        results = [
            ChatResult(content="", tool_calls=[
                self._create_call("c1", "A"),
                self._create_call("c2", "B"),
            ], usage={"total_tokens": 4}),
            ChatResult(content="Đã gửi yêu cầu tạo.", tool_calls=[],
                       usage={"total_tokens": 10}),
        ]
        fake = FakeAdapter(results)
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            self.channel.aih_post_and_reply("tạo 2 khách hàng A, B")
        # Find the assistant's final text message.
        final = self.channel.message_ids.filtered(
            lambda m: m.author_id == self.agent.partner_id
            and "Đã gửi" in (m.body or "")
        ).sorted("id")[-1]
        # Both invocations must be referenced as REAL <div> elements, not
        # escaped text. The substring 'data-oe-model=...' alone is not
        # enough — a buggy Markup+string concat would leak it as text.
        invs = self.env["aih.tool.invocation"].search(
            [("channel_id", "=", self.channel.id),
             ("state", "=", "pending")], order="id")
        self.assertEqual(len(invs), 2)
        for inv in invs:
            # Opening tag only: the placeholder now carries fallback text.
            real_div = (
                f'<div data-oe-model="aih.tool.invocation" '
                f'data-oe-id="{inv.id}">')
            self.assertIn(real_div, final.body,
                          f"Real <div> placeholder for {inv.id} not in body: "
                          f"{final.body}")
            self.assertNotIn('&lt;div data-oe-model', final.body,
                             f"Placeholder got HTML-escaped to text: "
                             f"{final.body}")

    def test_placeholder_attributes_survive_html_sanitize(self):
        """Regression for the Phase 2 design bug: the spec used
        ``data-ai-invocation-id`` which is NOT in Odoo 19's sanitizer
        whitelist and would be silently stripped. The actual attrs we
        use (``data-oe-model`` + ``data-oe-id``) MUST survive.
        """
        from odoo.tools.mail import html_sanitize
        raw = ('<div data-oe-model="aih.tool.invocation" '
               'data-oe-id="42"></div>')
        sanitized = html_sanitize(raw)
        self.assertIn('data-oe-model="aih.tool.invocation"', sanitized)
        self.assertIn('data-oe-id="42"', sanitized)

    def test_no_placeholder_when_no_pending_invocations(self):
        """A pure read-only turn (no write tool calls) must not embed any
        placeholder — keeps the message body clean."""
        # Add a search tool so the agent can do something read-only.
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "search_count",
            "model_ids": [(6, 0, [self.partner_model.id])]})
        tool_call = {"id": "sc1", "type": "function",
                     "function": {"name": "search_count",
                                  "arguments": '{"model":"res.partner"}'}}
        results = [
            ChatResult(content="", tool_calls=[tool_call],
                       usage={"total_tokens": 3}),
            ChatResult(content="Có 0 khách hàng.", tool_calls=[],
                       usage={"total_tokens": 6}),
        ]
        fake = FakeAdapter(results)
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            self.channel.aih_post_and_reply("có bao nhiêu khách hàng?")
        final = self.channel.message_ids.filtered(
            lambda m: m.author_id == self.agent.partner_id
            and "Có 0" in (m.body or "")
        ).sorted("id")[-1]
        self.assertNotIn("data-oe-model", final.body)
