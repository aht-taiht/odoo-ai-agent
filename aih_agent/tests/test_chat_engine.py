import base64
import unittest
from unittest.mock import patch
from odoo.tests.common import tagged
from .common import AIAgentCase, FakeAdapter
from odoo.addons.aih_agent.utils.provider_adapter import ChatResult


@tagged("aih_agent", "post_install", "-at_install")
class TestChatEngine(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({"name": "P",
            "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai"})
        cls.agent = cls.Agent.create({"name": "H", "provider_id": cls.provider.id,
                                      "model": "gpt-4o", "system_prompt": "SYS"})
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "search_count",
            "model_ids": [(6, 0, cls.partner_model.ids)]})

    def test_plain_answer(self):
        ch = self.agent._get_or_create_chat()
        fake = FakeAdapter([ChatResult(content="**Hello**", usage={"total_tokens": 5})])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            ch.aih_post_and_reply("hi")
        last = ch.message_ids.sorted("id")[-1]
        self.assertEqual(last.author_id, self.agent.partner_id)
        self.assertIn("<strong>Hello</strong>", last.body)  # markdown -> html
        self.assertEqual(ch.sudo().aih_total_tokens, 5)

    def test_tool_call_then_answer(self):
        ch = self.agent._get_or_create_chat()
        tool_call = {"id": "c1", "type": "function",
                     "function": {"name": "search_count",
                                  "arguments": '{"model":"res.partner","domain":[]}'}}
        results = [
            ChatResult(content="", tool_calls=[tool_call], usage={"total_tokens": 3}),
            ChatResult(content="There are many.", usage={"total_tokens": 8}),
        ]
        fake = FakeAdapter(results)
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            ch.aih_post_and_reply("how many partners?")
        invs = self.env["aih.tool.invocation"].search([("channel_id", "=", ch.id)])
        self.assertTrue(invs)
        self.assertEqual(invs[0].tool_name, "search_count")
        self.assertEqual(invs[0].state, "done")
        last = ch.message_ids.sorted("id")[-1]
        self.assertIn("There are many.", last.body)
        self.assertEqual(len(fake.calls), 2)
        self.assertTrue(any(m.get("role") == "tool" for m in fake.calls[1]["messages"]))

    def test_image_attachment_becomes_multimodal(self):
        # An image attached to the user's message must reach the model as a
        # multimodal content block, not be dropped.
        ch = self.agent._get_or_create_chat()
        att = self.env["ir.attachment"].create({
            "name": "invoice.png", "mimetype": "image/png",
            "datas": base64.b64encode(b"PNGDATA")})
        fake = FakeAdapter([ChatResult(content="ok", usage={"total_tokens": 1})])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            ch.message_post(body="đọc hóa đơn này", message_type="comment",
                            subtype_xmlid="mail.mt_comment",
                            attachment_ids=att.ids)
        user_msgs = [m for m in fake.calls[0]["messages"] if m["role"] == "user"]
        self.assertTrue(user_msgs)
        last = user_msgs[-1]
        self.assertIsInstance(last["content"], list)
        self.assertTrue(any(b.get("type") == "image_url" for b in last["content"]))

    def test_provider_error_keeps_user_message(self):
        ch = self.agent._get_or_create_chat()

        class FailingAdapter:
            def chat(self, *a, **k):
                raise Exception("boom sk-secret")

        before = len(ch.message_ids)
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=FailingAdapter()):
            ch.aih_post_and_reply("hi")  # must not raise
        msgs = ch.message_ids.sorted("id")
        # user message + friendly agent error message both persisted
        self.assertEqual(len(msgs), before + 2)
        last = msgs[-1]
        self.assertEqual(last.author_id, self.agent.partner_id)
        self.assertNotIn("sk-secret", last.body)
        self.assertIn("couldn't complete", last.body)

    def test_multi_write_round_creates_pending(self):
        ch = self.agent._get_or_create_chat()
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "create",
            "model_ids": [(6, 0, [self.env["ir.model"]._get("res.partner").id])]})
        tool_calls = [
            {"id": "c1", "type": "function",
             "function": {"name": "create_record",
                          "arguments": '{"model":"res.partner","values":{"name":"A"}}'}},
            {"id": "c2", "type": "function",
             "function": {"name": "create_record",
                          "arguments": '{"model":"res.partner","values":{"name":"B"}}'}},
        ]
        # First response: 2 write tool calls (both become pending)
        # Second response: final answer (LLM sees pending statuses and wraps up)
        results = [
            ChatResult(content="", tool_calls=tool_calls, usage={"total_tokens": 4}),
            ChatResult(content="Done.", tool_calls=[], usage={"total_tokens": 10}),
        ]
        fake = FakeAdapter(results)
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            ch.aih_post_and_reply("create 2 partners")
        # Exactly 2 invocations, all pending — no duplicate "done" rows
        all_invs = self.env["aih.tool.invocation"].search(
            [("channel_id", "=", ch.id)], order="id")
        self.assertEqual(len(all_invs), 2,
            f"Expected 2 invocations, got {len(all_invs)}: "
            f"{[(i.id, i.state) for i in all_invs]}")
        self.assertEqual(all_invs[0].state, "pending")
        self.assertEqual(all_invs[1].state, "pending")
        # Neither partner was actually created
        self.assertFalse(self.env["res.partner"].search([("name", "in", ["A", "B"])]))
        # Adapter was called twice (tool round + final answer round)
        self.assertEqual(len(fake.calls), 2)

    def test_confirm_one_resolves_only_that_invocation(self):
        ch = self.agent._get_or_create_chat()
        self.env["aih.agent.tool"].create({
            "agent_id": self.agent.id, "operation": "create",
            "model_ids": [(6, 0, [self.env["ir.model"]._get("res.partner").id])]})
        inv1 = self.env["aih.tool.invocation"].create({
            "channel_id": ch.id, "tool_name": "create_record",
            "res_model": "res.partner",
            "arguments": {"model": "res.partner", "values": {"name": "A"}},
            "result": {"status": "pending"},
            "state": "pending", "user_id": self.env.user.id})
        inv2 = self.env["aih.tool.invocation"].create({
            "channel_id": ch.id, "tool_name": "create_record",
            "res_model": "res.partner",
            "arguments": {"model": "res.partner", "values": {"name": "B"}},
            "result": {"status": "pending"},
            "state": "pending", "user_id": self.env.user.id})
        inv1.action_confirm()
        inv1.invalidate_recordset(); inv2.invalidate_recordset()
        self.assertEqual(inv1.state, "done")
        self.assertEqual(inv2.state, "pending")
        self.assertTrue(self.env["res.partner"].search([("name", "=", "A")]))
        self.assertFalse(self.env["res.partner"].search([("name", "=", "B")]))
