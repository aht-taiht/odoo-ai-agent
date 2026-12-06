import unittest
from unittest.mock import patch

from odoo.tests.common import tagged

from .common import AIAgentCase, FakeAdapter
from odoo.addons.aih_agent.utils.provider_adapter import ChatResult
from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor, ToolError
from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas

_FAKE = "odoo.addons.aih_agent.utils.chat_engine.get_adapter"


@tagged("aih_agent", "post_install", "-at_install")
class TestBulkTools(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id, "model": "gpt-4o"})
        pm = cls.env["ir.model"]._get("res.partner")
        Tool = cls.env["aih.agent.tool"]
        Tool.create({"agent_id": cls.agent.id, "operation": "create",
                     "model_ids": [(6, 0, pm.ids)]})
        Tool.create({"agent_id": cls.agent.id, "operation": "write",
                     "model_ids": [(6, 0, pm.ids)]})

    def _exec(self):
        ch = self.agent._get_or_create_chat()
        return ToolExecutor(self.agent, self.env.user, channel=ch)

    def _confirm(self, invocation_id):
        inv = self.env["aih.tool.invocation"].browse(invocation_id)
        with patch(_FAKE, return_value=FakeAdapter([ChatResult(content="ok")])):
            inv.action_confirm()
        return inv

    # -- create_records --------------------------------------------------

    def test_create_records_preview_does_not_write(self):
        res = self._exec().run("create_records", {
            "model": "res.partner",
            "records": [{"name": "BulkA"}, {"name": "BulkB"}]})
        self.assertEqual(res["status"], "pending")
        self.assertEqual(res["preview"]["count"], 2)
        self.assertFalse(self.env["res.partner"].search([("name", "=", "BulkA")]))

    def test_create_records_confirm_creates_all(self):
        res = self._exec().run("create_records", {
            "model": "res.partner",
            "records": [{"name": "BulkA"}, {"name": "BulkB"}]})
        inv = self._confirm(res["invocation_id"])
        self.assertEqual(inv.state, "done")
        self.assertTrue(self.env["res.partner"].search([("name", "=", "BulkA")]))
        self.assertTrue(self.env["res.partner"].search([("name", "=", "BulkB")]))

    def test_create_records_rejects_empty(self):
        with self.assertRaises(ToolError):
            self._exec().run("create_records",
                             {"model": "res.partner", "records": []})

    # -- write_records_batch ---------------------------------------------

    def test_write_batch_applies_per_row_values(self):
        p1 = self.env["res.partner"].create({"name": "X1"})
        p2 = self.env["res.partner"].create({"name": "X2"})
        res = self._exec().run("write_records_batch", {
            "model": "res.partner",
            "updates": [{"id": p1.id, "values": {"phone": "111"}},
                        {"id": p2.id, "values": {"phone": "222"}}]})
        self.assertEqual(res["preview"]["count"], 2)
        self._confirm(res["invocation_id"])
        p1.invalidate_recordset(); p2.invalidate_recordset()
        self.assertEqual(p1.phone, "111")
        self.assertEqual(p2.phone, "222")

    # -- upsert_records --------------------------------------------------

    def test_upsert_updates_existing_and_creates_new(self):
        existing = self.env["res.partner"].create({
            "name": "Acme", "email": "acme@x.com"})
        res = self._exec().run("upsert_records", {
            "model": "res.partner", "key_fields": ["email"],
            "records": [{"name": "Acme Updated", "email": "acme@x.com"},
                        {"name": "New Co", "email": "new@x.com"}]})
        self.assertEqual(res["preview"]["to_update"], 1)
        self.assertEqual(res["preview"]["to_create"], 1)
        self._confirm(res["invocation_id"])
        existing.invalidate_recordset()
        self.assertEqual(existing.name, "Acme Updated")
        self.assertTrue(self.env["res.partner"].search([("email", "=", "new@x.com")]))

    def test_upsert_requires_key_fields(self):
        with self.assertRaises(ToolError):
            self._exec().run("upsert_records", {
                "model": "res.partner", "key_fields": [],
                "records": [{"name": "Z"}]})

    # -- schema ----------------------------------------------------------

    def test_schema_exposes_batch_tools(self):
        names = {s["function"]["name"] for s in build_tool_schemas(self.agent)}
        self.assertIn("create_records", names)
        self.assertIn("write_records_batch", names)
        self.assertIn("upsert_records", names)
