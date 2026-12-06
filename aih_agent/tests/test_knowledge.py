import base64
import unittest
from unittest.mock import patch

from odoo.tests.common import tagged

from .common import AIAgentCase


class _FakeEmbed:
    """Deterministic 3-dim embeddings keyed on simple word presence so cosine
    ranking is predictable without a network call."""

    def embed(self, texts, model):
        out = []
        for t in (texts or []):
            low = t.lower()
            out.append([
                1.0 if "nghỉ phép" in low or "leave" in low else 0.0,
                1.0 if "lương" in low or "salary" in low else 0.0,
                0.1,
            ])
        return out


@tagged("aih_agent", "post_install", "-at_install")
class TestKnowledge(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.Doc = cls.env["aih.knowledge.document"]
        cls.provider = cls.Provider.create({
            "name": "Emb", "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai", "embedding_model": "text-embedding-3-small"})
        cls.env["ir.config_parameter"].sudo().set_param(
            "aih_agent.embedding_provider_id", str(cls.provider.id))

    def _doc(self, name, text):
        att = self.env["ir.attachment"].create({
            "name": f"{name}.txt", "mimetype": "text/plain",
            "datas": base64.b64encode(text.encode())})
        return self.Doc.create({"name": name, "attachment_id": att.id})

    def test_index_creates_chunks_with_embeddings(self):
        doc = self._doc("Chính sách", "Quy định nghỉ phép năm là 12 ngày.")
        with patch("odoo.addons.aih_agent.models.aih_knowledge.get_adapter",
                   return_value=_FakeEmbed()):
            doc.action_index()
        self.assertEqual(doc.state, "indexed")
        self.assertTrue(doc.chunk_ids)
        self.assertTrue(doc.chunk_ids[0].embedding)

    def test_search_knowledge_ranks_relevant_doc_first(self):
        leave = self._doc("Nghỉ phép", "Quy định nghỉ phép năm là 12 ngày.")
        salary = self._doc("Lương", "Bảng lương được trả vào ngày 5 hàng tháng.")
        with patch("odoo.addons.aih_agent.models.aih_knowledge.get_adapter",
                   return_value=_FakeEmbed()):
            leave.action_index()
            salary.action_index()
            results = self.Doc.search_knowledge("chính sách nghỉ phép", k=2)
        self.assertTrue(results)
        self.assertEqual(results[0]["document"], "Nghỉ phép")

    def test_search_knowledge_empty_when_nothing_indexed(self):
        with patch("odoo.addons.aih_agent.models.aih_knowledge.get_adapter",
                   return_value=_FakeEmbed()):
            self.assertEqual(self.Doc.search_knowledge("bất kỳ"), [])

    def test_tool_executor_search_knowledge(self):
        from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor
        agent = self.Agent.create({
            "name": "K", "provider_id": self.provider.id, "model": "gpt-4o"})
        self.env["aih.agent.tool"].create({
            "agent_id": agent.id, "operation": "knowledge"})
        doc = self._doc("Nghỉ phép", "Quy định nghỉ phép năm là 12 ngày.")
        with patch("odoo.addons.aih_agent.models.aih_knowledge.get_adapter",
                   return_value=_FakeEmbed()):
            doc.action_index()
            res = ToolExecutor(agent, self.env.user).run(
                "search_knowledge", {"query": "nghỉ phép", "k": 1})
        self.assertIn("results", res)
        self.assertEqual(res["results"][0]["document"], "Nghỉ phép")
