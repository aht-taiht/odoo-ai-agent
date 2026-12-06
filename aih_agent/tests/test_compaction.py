import unittest
from unittest.mock import patch
from odoo.tests.common import tagged
from .common import AIAgentCase, FakeAdapter
from odoo.addons.aih_agent.utils.provider_adapter import ChatResult


@tagged("aih_agent", "post_install", "-at_install")
class TestCompaction(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({"name": "P",
            "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id, "model": "gpt-4o",
            "keep_recent_messages": 2, "max_context_tokens": 100,
            "auto_compact_threshold": 0.5})

    def _make_channel(self):
        """Always create a fresh channel to avoid dedup-guard reuse between tests."""
        return self.env["discuss.channel"].sudo().create({
            "name": "test",
            "channel_type": "aih_chat",
            "aih_agent_id": self.agent.id,
            "channel_partner_ids": [(4, self.env.user.partner_id.id),
                                    (4, self.agent.partner_id.id)],
        }).with_user(self.env.user)

    def _seed(self, ch, n):
        for i in range(n):
            ch.message_post(body=f"msg {i}", message_type="comment",
                            subtype_xmlid="mail.mt_comment")

    def test_manual_compact_sets_summary_and_watermark(self):
        ch = self._make_channel()
        self._seed(ch, 6)
        fake = FakeAdapter([ChatResult(content="SUMMARY TEXT")])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            ch.action_aih_compact()
        self.assertEqual(ch.sudo().aih_context_summary, "SUMMARY TEXT")
        self.assertTrue(ch.sudo().aih_compaction_watermark_id)

    def test_clear_resets_session(self):
        ch = self._make_channel()
        self._seed(ch, 3)
        self.env["aih.tool.invocation"].sudo().create({
            "channel_id": ch.id, "tool_name": "x", "state": "done"})
        ch.action_aih_clear()
        self.assertFalse(ch.sudo().aih_context_summary)
        self.assertFalse(ch.sudo().aih_total_tokens)
        self.assertFalse(self.env["aih.tool.invocation"].search(
            [("channel_id", "=", ch.id)]))

    def test_auto_compact_triggers_over_threshold(self):
        ch = self._make_channel()
        self._seed(ch, 6)
        ch.sudo().aih_total_tokens = 80  # > 0.5 * 100
        fake = FakeAdapter([ChatResult(content="AUTO SUMMARY")])
        from odoo.addons.aih_agent.utils import chat_engine
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            did = chat_engine._maybe_autocompact(ch.sudo())
        self.assertTrue(did)
        self.assertEqual(ch.sudo().aih_context_summary, "AUTO SUMMARY")
