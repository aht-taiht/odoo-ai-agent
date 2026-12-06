from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged
from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor, ToolError


@tagged("aih_agent", "post_install", "-at_install")
class TestWriteToolSchemas(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Provider = cls.env["aih.provider"]
        cls.Agent = cls.env["aih.agent"]
        cls.Tool = cls.env["aih.agent.tool"]
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id,
            "model": "gpt-4o"})

    def _add_tool(self, op):
        return self.Tool.create({
            "agent_id": self.agent.id, "operation": op,
            "model_ids": [(6, 0, [self.env["ir.model"]._get("res.partner").id])]})

    def test_create_record_schema_present(self):
        self._add_tool("create")
        schemas = build_tool_schemas(self.agent)
        names = {s["function"]["name"] for s in schemas}
        self.assertIn("create_record", names)

    def test_write_records_schema_present(self):
        self._add_tool("write")
        schemas = build_tool_schemas(self.agent)
        names = {s["function"]["name"] for s in schemas}
        self.assertIn("write_records", names)

    def test_unlink_records_schema_present(self):
        self._add_tool("unlink")
        schemas = build_tool_schemas(self.agent)
        names = {s["function"]["name"] for s in schemas}
        self.assertIn("unlink_records", names)

    def test_create_schema_has_model_and_values(self):
        self._add_tool("create")
        schema = next(s for s in build_tool_schemas(self.agent)
                      if s["function"]["name"] == "create_record")
        props = schema["function"]["parameters"]["properties"]
        self.assertIn("model", props)
        self.assertIn("values", props)
        self.assertEqual(set(schema["function"]["parameters"]["required"]),
                         {"model", "values"})

    def test_write_schema_requires_ids(self):
        self._add_tool("write")
        schema = next(s for s in build_tool_schemas(self.agent)
                      if s["function"]["name"] == "write_records")
        self.assertEqual(set(schema["function"]["parameters"]["required"]),
                         {"model", "ids", "values"})

    def test_unlink_schema_no_values(self):
        self._add_tool("unlink")
        schema = next(s for s in build_tool_schemas(self.agent)
                      if s["function"]["name"] == "unlink_records")
        self.assertNotIn("values", schema["function"]["parameters"]["properties"])
        self.assertEqual(set(schema["function"]["parameters"]["required"]),
                         {"model", "ids"})


class TestWriteToolExecutor(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Provider = cls.env["aih.provider"]
        cls.Agent = cls.env["aih.agent"]
        cls.Tool = cls.env["aih.agent.tool"]
        cls.Invocation = cls.env["aih.tool.invocation"]
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id, "model": "gpt-4o"})
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.tool = cls.Tool.create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, cls.partner_model.ids)]})
        cls.user = cls.env.user
        cls.executor = ToolExecutor(cls.agent, cls.user)

    def _create_channel(self):
        return self.agent.with_user(self.user)._get_or_create_chat()

    def test_create_record_creates_pending_invocation(self):
        ch = self._create_channel()
        result = self.executor.run("create_record", {
            "model": "res.partner", "values": {"name": "Alice"}})
        self.assertEqual(result["status"], "pending")
        self.assertIn("invocation_id", result)
        inv = self.Invocation.browse(result["invocation_id"])
        self.assertEqual(inv.state, "pending")
        self.assertEqual(inv.tool_name, "create_record")
        self.assertEqual(inv.res_model, "res.partner")
        self.assertIn("Alice", inv.result["preview"]["values"]["name"])
        # No partner was actually created yet
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Alice")]))

    def test_write_records_preview_includes_before(self):
        partner = self.env["res.partner"].create({"name": "Bob"})
        self.tool.write({"operation": "write"})
        ch = self._create_channel()
        result = self.executor.run("write_records", {
            "model": "res.partner", "ids": [partner.id],
            "values": {"name": "Bobby"}})
        self.assertEqual(result["status"], "pending")
        inv = self.Invocation.browse(result["invocation_id"])
        self.assertEqual(inv.state, "pending")
        preview = inv.result["preview"]
        self.assertEqual(preview["count"], 1)
        self.assertEqual(preview["before"][0]["name"], "Bob")
        self.assertEqual(preview["after_values"]["name"], "Bobby")
        # Record not actually written
        self.assertEqual(partner.name, "Bob")

    def test_unlink_records_preview_includes_names(self):
        p1 = self.env["res.partner"].create({"name": "P1"})
        p2 = self.env["res.partner"].create({"name": "P2"})
        self.tool.write({"operation": "unlink"})
        ch = self._create_channel()
        result = self.executor.run("unlink_records", {
            "model": "res.partner", "ids": [p1.id, p2.id]})
        self.assertEqual(result["status"], "pending")
        inv = self.Invocation.browse(result["invocation_id"])
        preview = inv.result["preview"]
        self.assertEqual(preview["count"], 2)
        self.assertTrue(p1.exists() and p2.exists())  # not actually deleted

    def test_field_ids_whitelist_blocks_unauthorised_field(self):
        name_field = self.env["ir.model.fields"]._get("res.partner", "name")
        self.tool.write({"field_ids": [(6, 0, [name_field.id])]})
        ch = self._create_channel()
        with self.assertRaises(ToolError) as cm:
            self.executor.run("create_record", {
                "model": "res.partner",
                "values": {"name": "X", "email": "x@y.z"}})
        self.assertIn("email", str(cm.exception))
        self.assertFalse(self.Invocation.search(
            [("tool_name", "=", "create_record"), ("state", "=", "pending")]))

    def test_blacklist_blocks_write_tool(self):
        # ir.config_parameter is in the hard blacklist
        self.tool.write({"operation": "write", "model_ids": [(5, 0, 0)]})
        ch = self._create_channel()
        with self.assertRaises(ToolError) as cm:
            self.executor.run("write_records", {
                "model": "ir.config_parameter",
                "ids": [1], "values": {"value": "x"}})
        self.assertIn("not accessible", str(cm.exception))

    def test_run_rejects_unknown_write_tool(self):
        with self.assertRaises(ToolError):
            self.executor.run("drop_database", {})
