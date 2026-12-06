import json
import os
import tempfile
import unittest
from unittest.mock import patch

from odoo.tests.common import tagged

from .common import AIAgentCase, FakeAdapter
from odoo.addons.aih_agent.utils.provider_adapter import ChatResult


@tagged("aih_agent", "post_install", "-at_install")
class TestUsageLog(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({
            "name": "OpenAI P", "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id, "model": "gpt-4o"})

    def _point_log_to(self, path):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("aih_agent.usage_log_path", path)
        icp.set_param("aih_agent.usage_log_enabled", "1")

    def test_turn_appends_usage_record(self):
        ch = self.agent._get_or_create_chat()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "usage.jsonl")
            self._point_log_to(path)
            fake = FakeAdapter([ChatResult(
                content="hi", usage={"prompt_tokens": 100, "completion_tokens": 20,
                                     "total_tokens": 120})])
            with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                       return_value=fake):
                ch.aih_post_and_reply("xin chào")
            with open(path, encoding="utf-8") as fh:
                lines = [l for l in fh.read().strip().split("\n") if l]
            self.assertTrue(lines, "a usage line must be written")
            rec = json.loads(lines[-1])
            self.assertEqual(rec["model"], "gpt-4o")
            self.assertEqual(rec["usage"]["total_tokens"], 120)
            self.assertEqual(rec["status"], "ok")
            self.assertEqual(rec["provider_type"], "openai")

    def test_disabled_writes_nothing(self):
        ch = self.agent._get_or_create_chat()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "usage.jsonl")
            self._point_log_to(path)
            self.env["ir.config_parameter"].sudo().set_param(
                "aih_agent.usage_log_enabled", "0")
            fake = FakeAdapter([ChatResult(content="hi", usage={"total_tokens": 5})])
            with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                       return_value=fake):
                ch.aih_post_and_reply("hi")
            self.assertFalse(os.path.exists(path),
                             "no file should be written when disabled")
