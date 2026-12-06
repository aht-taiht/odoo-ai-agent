from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged


@tagged("ai_agent", "post_install", "-at_install")
class TestInvocationLifecycle(TransactionCase):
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
        cls.Tool.create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, cls.partner_model.ids)]})
        cls.channel = cls.agent.with_user(cls.env.user)._get_or_create_chat()
        # A non-admin internal user in ai_user (works without demo data).
        cls.demo_user = cls.env["res.users"].create({
            "name": "Member", "login": "ai_member_inv",
            "group_ids": [(6, 0, [
                cls.env.ref("base.group_user").id,
                cls.env.ref("ai_agent.group_ai_user").id])]})
        # And the user needs to be a member of the channel (record rule).
        demo_partner = cls.demo_user.partner_id
        if demo_partner not in cls.channel.sudo().channel_member_ids.partner_id:
            cls.channel.sudo().write({
                "channel_partner_ids": [(4, demo_partner.id)]})

    def _make_pending_create(self, values):
        return self.Invocation.create({
            "channel_id": self.channel.id,
            "tool_name": "create_record",
            "res_model": "res.partner",
            "arguments": {"model": "res.partner", "values": values},
            "result": {"status": "pending", "preview": {"values": values}},
            "state": "pending",
            "user_id": self.env.user.id})

    def test_confirm_runs_create_and_sets_state_done(self):
        inv = self._make_pending_create({"name": "Carol"})
        inv.action_confirm()
        self.assertEqual(inv.state, "done")
        carol = self.env["res.partner"].search([("name", "=", "Carol")])
        self.assertTrue(carol)

    def test_reject_sets_state_rejected_no_write(self):
        inv = self._make_pending_create({"name": "Dan"})
        inv.action_reject()
        self.assertEqual(inv.state, "rejected")
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Dan")]))

    def test_confirm_twice_raises(self):
        inv = self._make_pending_create({"name": "Eve"})
        inv.action_confirm()
        with self.assertRaises(UserError):
            inv.action_confirm()

    def test_confirm_by_another_member_is_refused(self):
        # Trước 2026-12-06 test này khẳng định điều ngược lại: member A bấm xác
        # nhận invocation của user B và lệnh chạy dưới quyền B — chính là lỗ
        # hổng mạo danh H1. Chỉ người đã yêu cầu mới được xác nhận.
        inv = self._make_pending_create({"name": "Frank"})
        with self.assertRaises(AccessError):
            inv.with_user(self.demo_user).action_confirm()
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Frank")]))

    def test_confirm_acl_denied_keeps_pending(self):
        demo = self.demo_user
        inv = self.Invocation.create({
            "channel_id": self.channel.id,
            "tool_name": "create_record",
            "res_model": "ir.config_parameter",
            "arguments": {"model": "ir.config_parameter",
                          "values": {"key": "k", "value": "v"}},
            "result": {"status": "pending"},
            "state": "pending",
            "user_id": demo.id})
        # Catch manually (not with assertRaises) so Odoo's savepoint-
        # rollback-in-assertRaises doesn't undo the state write that the
        # catch block performs before re-raising.
        raised = False
        try:
            # Người xác nhận phải là người đã yêu cầu (demo), không phải root.
            inv.with_user(demo).action_confirm()
        except Exception:
            raised = True
        self.assertTrue(raised, "action_confirm should have raised.")
        inv.invalidate_recordset()
        self.assertIn(inv.state, ("error", "rejected"))

    def test_card_payload_shape(self):
        inv = self._make_pending_create({"name": "Helen"})
        payload = inv.get_card_payload()
        self.assertEqual(payload["id"], inv.id)
        self.assertEqual(payload["tool_name"], "create_record")
        self.assertEqual(payload["res_model"], "res.partner")
        self.assertEqual(payload["preview"]["values"]["name"], "Helen")
        self.assertEqual(payload["state"], "pending")

    def test_cron_timeout_rejects_old_pending(self):
        import datetime as dt
        inv = self._make_pending_create({"name": "Gina"})
        # create_date is a log-access field — writes via ORM are silently
        # dropped. Backdate it with raw SQL.
        self.env.cr.execute(
            "UPDATE aih_tool_invocation SET create_date = %s WHERE id = %s",
            (dt.datetime.now() - dt.timedelta(minutes=10), inv.id))
        self.env["ir.config_parameter"].sudo().set_param(
            "ai_agent.confirm_timeout_seconds", "60")
        self.Invocation.cron_timeout_pending_invocations()
        inv.invalidate_recordset()
        self.assertEqual(inv.state, "rejected")
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Gina")]))
