"""Tests for the LLM-driven text-confirmation flow.

When a user types "xác nhận" (or "ok", "đồng ý", "confirm", ...) on a channel
that has pending `aih.tool.invocation` rows, the LLM should be able to call
the `confirm_invocation` / `reject_invocation` meta-tools — NOT us hardcoding
a regex. These tests verify:

  1. The meta-tool schemas are exposed to the LLM alongside the ORM tools.
  2. The ToolExecutor handlers resolve pending invocations and respect the
     channel/pending-state invariants.
  3. The system prompt is augmented with a "Pending tool invocations" section
     whenever a channel has any (so the LLM has the context to call them).
"""

import json
from unittest.mock import patch

from odoo.tests.common import tagged

from odoo.addons.aih_agent.utils.provider_adapter import ChatResult

from .common import AIAgentCase, FakeAdapter


@tagged("aih_agent", "post_install", "-at_install")
class TestTextConfirm(AIAgentCase):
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

    def _make_pending(self, name):
        return self.env["aih.tool.invocation"].create({
            "channel_id": self.channel.id,
            "tool_name": "create_record",
            "res_model": "res.partner",
            "arguments": {"model": "res.partner", "values": {"name": name}},
            "result": {"status": "pending",
                       "preview": {"values": {"name": name}}},
            "state": "pending",
            "user_id": self.env.user.id})

    # -- Layer 1: meta-tool schemas are exposed to the LLM -----------

    def test_schemas_expose_confirm_and_reject_invocation(self):
        """The LLM must see `confirm_invocation` and `reject_invocation` so it
        can route a "xác nhận" message to a real confirm, not hallucinate."""
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        schemas = build_tool_schemas(self.agent)
        names = {s["function"]["name"] for s in schemas}
        self.assertIn("confirm_invocation", names)
        self.assertIn("reject_invocation", names)

    def test_confirm_invocation_tool_requires_invocation_id(self):
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        schemas = build_tool_schemas(self.agent)
        conf = next(s for s in schemas
                    if s["function"]["name"] == "confirm_invocation")
        params = conf["function"]["parameters"]
        self.assertIn("invocation_id", params["required"])
        self.assertEqual(params["properties"]["invocation_id"]["type"], "integer")

    # -- Layer 2: handlers resolve pending invocations -----------------

    def test_executor_confirm_invocation_marks_done_and_creates_record(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        inv = self._make_pending("TDD Confirm")
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("confirm_invocation", {"invocation_id": inv.id})
        inv.invalidate_recordset()
        self.assertEqual(inv.state, "done")
        self.assertTrue(
            self.env["res.partner"].search([("name", "=", "TDD Confirm")]))
        self.assertEqual(result["status"], "confirmed")

    def test_executor_reject_invocation_marks_rejected_no_record(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        inv = self._make_pending("TDD Reject")
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        result = executor.run("reject_invocation", {"invocation_id": inv.id})
        inv.invalidate_recordset()
        self.assertEqual(inv.state, "rejected")
        self.assertFalse(
            self.env["res.partner"].search([("name", "=", "TDD Reject")]))
        self.assertEqual(result["status"], "rejected")

    def test_executor_confirm_invocation_raises_on_wrong_channel(self):
        """An invocation from another channel must NOT be confirmable by
        this executor — prevents cross-channel privilege escalation."""
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        other_agent = self.Agent.create({
            "name": "Other", "provider_id": self.provider.id,
            "model": "gpt-4o"})
        other_channel = other_agent.with_user(self.env.user)._get_or_create_chat()
        inv = self.env["aih.tool.invocation"].create({
            "channel_id": other_channel.id,
            "tool_name": "create_record",
            "res_model": "res.partner",
            "arguments": {"model": "res.partner", "values": {"name": "X"}},
            "result": {"status": "pending"},
            "state": "pending",
            "user_id": self.env.user.id})
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError):
            executor.run("confirm_invocation", {"invocation_id": inv.id})

    def test_executor_confirm_invocation_raises_on_non_pending(self):
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolError, ToolExecutor)
        inv = self._make_pending("TDD Done")
        inv.write({"state": "done"})
        executor = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        with self.assertRaises(ToolError):
            executor.run("confirm_invocation", {"invocation_id": inv.id})

    # -- Layer 3: end-to-end LLM turn with a confirm_invocation call ----

    def test_system_prompt_lists_pending_invocations(self):
        """When a channel has pending invocations, the system prompt must
        tell the LLM about them — otherwise the LLM cannot route 'xác nhận'
        to the right invocation_id."""
        from odoo.addons.aih_agent.utils.system_prompt import build_system_prompt
        inv = self._make_pending("Pending One")
        prompt = build_system_prompt(self.env, self.agent, channel=self.channel)
        self.assertIn("Pending tool invocations", prompt)
        self.assertIn(str(inv.id), prompt)
        self.assertIn("confirm_invocation", prompt)
        self.assertIn("reject_invocation", prompt)

    def test_system_prompt_omits_pending_section_when_no_pending(self):
        from odoo.addons.aih_agent.utils.system_prompt import build_system_prompt
        prompt = build_system_prompt(self.env, self.agent, channel=self.channel)
        self.assertNotIn("Pending tool invocations", prompt)

    def test_system_prompt_includes_vietnamese_confirm_examples(self):
        """The LLM must see the canonical Vietnamese phrases the user will
        type — otherwise it can't interpret 'xác nhận' as confirmation."""
        from odoo.addons.aih_agent.utils.system_prompt import build_system_prompt
        self._make_pending("V")
        prompt = build_system_prompt(self.env, self.agent, channel=self.channel)
        self.assertIn("xác nhận", prompt)
        self.assertIn("đồng ý", prompt)
        self.assertIn("hủy", prompt)

    def test_llm_turn_with_confirm_invocation_resolves_and_follows_up(self):
        """Full turn: pending exists → user posts 'xác nhận' → LLM (scripted
        adapter) calls confirm_invocation → record is created → follow-up
        LLM turn summarises."""
        inv = self._make_pending("TDD End2End")
        confirm_call = {
            "id": "tc1", "type": "function",
            "function": {"name": "confirm_invocation",
                         "arguments": json.dumps({"invocation_id": inv.id})}}
        follow_up_text = ChatResult(content="Đã tạo xong.", tool_calls=[],
                                    usage={"total_tokens": 7})
        first = ChatResult(content="", tool_calls=[confirm_call],
                           usage={"total_tokens": 5})
        # Pad extra responses in case the chat engine triggers the
        # follow-up turn AND the outer tool-round loop both consume
        # responses (the outer loop does a second round after action_confirm's
        # nested _aih_run_turn("") finishes).
        fake = FakeAdapter([
            first, follow_up_text,
            ChatResult(content="ok", tool_calls=[], usage={"total_tokens": 1}),
            ChatResult(content="ok", tool_calls=[], usage={"total_tokens": 1}),
        ])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            self.channel.aih_post_and_reply("xác nhận")
        inv.invalidate_recordset()
        self.assertEqual(inv.state, "done")
        self.assertTrue(
            self.env["res.partner"].search([("name", "=", "TDD End2End")]))
        # Adapter was called at least twice: confirm tool round + follow-up.
        self.assertGreaterEqual(len(fake.calls), 2)

    def test_confirm_via_llm_posts_exactly_one_followup_message(self):
        """Regression: after action_confirm, the user must see ONE
        follow-up assistant message — not two. The outer chat_engine
        loop already calls the LLM again to summarise the tool result;
        a nested _aih_run_turn("") in _action_resolve causes a duplicate."""
        inv = self._make_pending("TDD Dup")
        confirm_call = {
            "id": "tc1", "type": "function",
            "function": {"name": "confirm_invocation",
                         "arguments": json.dumps({"invocation_id": inv.id})}}
        # First call: confirm_invocation. Second call: outer-loop follow-up.
        # If the buggy nested _aih_run_turn("") also runs, we'd consume a
        # third response (and may still post a message if the adapter
        # error path is taken instead of cleanly returning).
        fake = FakeAdapter([
            ChatResult(content="", tool_calls=[confirm_call],
                       usage={"total_tokens": 5}),
            ChatResult(content="Đã tạo xong.", tool_calls=[],
                       usage={"total_tokens": 7}),
            ChatResult(content="dup?", tool_calls=[],
                       usage={"total_tokens": 1}),
        ])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            before = len(self.channel.message_ids)
            self.channel.aih_post_and_reply("xác nhận")
        # Exactly 1 new agent-authored message should appear. The user
        # "xác nhận" msg + 1 agent follow-up = 2 new total. A duplicate
        # would make it 3.
        new_msgs = self.channel.message_ids.sorted("id")[-3:]
        agent_msgs = new_msgs.filtered(
            lambda m: m.author_id == self.agent.partner_id)
        self.assertEqual(
            len(agent_msgs), 1,
            f"Expected 1 agent follow-up, got {len(agent_msgs)}: "
            f"{[m.body[:50] for m in agent_msgs]}")
        # The single follow-up must contain the "Đã tạo xong" content
        # (not the duplicate "dup?" content from the third call).
        self.assertIn("Đã tạo xong", agent_msgs.body)

    def test_action_confirm_from_button_still_triggers_followup_turn(self):
        """Regression for the OTHER path: when the user clicks Confirm
        on the card (RPC → action_confirm directly, NOT via the LLM),
        a follow-up LLM turn MUST still be triggered so the agent can
        summarise ("Đã tạo xong Nguyễn Văn A, link: ...") — otherwise
        the user just sees the bookkeeping 'Created res.partner (id=N)'
        message with no friendly follow-up.
        """
        inv = self._make_pending("Button Click")
        # The LLM should be called exactly once after button-click confirm.
        # If the fix wrongly removed the nested follow-up, the adapter
        # would never be called and `fake.calls` would be empty.
        fake = FakeAdapter([ChatResult(content="Đã tạo xong từ button.",
                                       tool_calls=[],
                                       usage={"total_tokens": 3})])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            # Direct RPC-style call (no LLM context flag set).
            inv.action_confirm()
        inv.invalidate_recordset()
        self.assertEqual(inv.state, "done")
        self.assertTrue(
            self.env["res.partner"].search([("name", "=", "Button Click")]))
        # Follow-up turn was triggered.
        self.assertEqual(len(fake.calls), 1,
            f"Expected 1 follow-up LLM call, got {len(fake.calls)}")
        # The follow-up message should be in the channel.
        follow_up = self.channel.message_ids.filtered(
            lambda m: m.author_id == self.agent.partner_id
            and "Đã tạo xong từ button" in (m.body or ""))
        self.assertTrue(follow_up,
            f"Follow-up message not found in channel. "
            f"Messages: {[(m.author_id.name, m.body[:60]) for m in self.channel.message_ids.sorted('id')]}")

    def test_resolution_messages_render_as_real_html_not_escaped(self):
        """Regression: Odoo's message_post auto-escapes plain str bodies.
        Our resolution summaries use <em>...</em> tags for italic. The
        body must be a Markup object (or wrapped) so the tags survive
        html_sanitize and render as real DOM elements in the chat.

        Without the fix, the body is stored as
        ``<p>&lt;em&gt;User rejected create_record.&lt;/em&gt;</p>``
        and the user sees the literal ``<em>`` text in the chat.
        """
        inv = self._make_pending("RenderHtmlTest")
        # --- action_confirm path ---
        inv.action_confirm()
        inv.invalidate_recordset()
        # Resolution messages are posted as the invoking user (not the
        # agent) — message_post defaults author_id to env.user.partner_id.
        ch_msgs = self.channel.message_ids.filtered(
            lambda m: "Created" in (m.body or "")
            and "res.partner" in (m.body or ""))
        self.assertTrue(ch_msgs,
            f"Confirm summary message not found. "
            f"Messages: {[(m.body[:60]) for m in self.channel.message_ids.sorted('id')]}")
        # The <em> tag must NOT be escaped.
        body = ch_msgs[0].body
        self.assertNotIn("&lt;em&gt;", body,
            f"Confirm summary was HTML-escaped: {body!r}")
        self.assertIn("<em>", body,
            f"Confirm summary missing <em> tag: {body!r}")

        # --- action_reject path (the bug the user reported) ---
        inv2 = self._make_pending("RejectRender")
        inv2.action_reject()
        inv2.invalidate_recordset()
        reject_msgs = self.channel.message_ids.filtered(
            lambda m: "User rejected" in (m.body or ""))
        self.assertTrue(reject_msgs,
            "Reject summary message not found in channel.")
        body = reject_msgs[0].body
        self.assertNotIn("&lt;em&gt;", body,
            f"Reject summary was HTML-escaped: {body!r}")
        self.assertIn("<em>", body,
            f"Reject summary missing <em> tag: {body!r}")
        # The text inside the <em> must still be there.
        self.assertIn("User rejected", body)
