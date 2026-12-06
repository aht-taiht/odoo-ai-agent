"""Các lỗi còn mở sau review + E2E (2026-12-06).

A. call_action: đưa cho mọi agent (kể cả agent chỉ đọc), gọi NGAY không qua thẻ xác nhận, chặn mỗi tên
   bắt đầu bằng `_` → `unlink` xoá thẳng bản ghi; không blacklist, không domain_restriction.
B. Tool chuyên biệt (create_partner, create_sale_order, …) tạo invocation chờ nhưng action_confirm chỉ nhận
   6 tên tool chung → bấm Confirm luôn lỗi "Only write tools require confirmation.".
C. H2: xác nhận thất bại → ghi state=error rồi raise → transaction RPC rollback, trạng thái lỗi mất; lỗi SQL
   thì ghi state còn hỏng luôn (transaction aborted).
D. Sau khi xác nhận, `result` bị ghi đè → thẻ mất phần Values đã duyệt.
"""
from unittest.mock import patch

from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.aih_agent.utils.tool_executor import ToolError, ToolExecutor
from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas

AI_USER = "base.group_user,base.group_partner_manager,aih_agent.group_ai_user"
AI_MANAGER = "base.group_user,base.group_partner_manager,aih_agent.group_ai_manager"
NO_TURN = "odoo.addons.aih_agent.utils.chat_engine.run_turn"


class _Case(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env["aih.provider"].create({
            "name": "P", "api_base_url": "https://x/v1", "api_key": "sk", "provider_type": "openai"})
        cls.owner = new_test_user(cls.env, login="ai_open_owner", groups=AI_USER)
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.reader = cls._agent("Reader", ["search", "read"])
        cls.writer = cls._agent("Writer", ["search", "read", "write"])
        cls.target = cls.env["res.partner"].create({"name": "Đích call_action"})

    @classmethod
    def _agent(cls, name, ops):
        agent = cls.env["aih.agent"].create({"name": name, "provider_id": cls.provider.id, "model": "m"})
        for op in ops:
            cls.env["aih.agent.tool"].create({
                "agent_id": agent.id, "operation": op,
                "model_ids": [(6, 0, cls.partner_model.ids)]})
        return agent

    def _executor(self, agent):
        channel = agent.with_user(self.owner)._get_or_create_chat().sudo()
        return ToolExecutor(agent, self.owner, channel=channel), channel

    def _pending(self, user, channel, tool_name="create_record", model="res.partner", args=None):
        args = args or {"model": model, "values": {"name": "Chờ"}}
        return self.env["aih.tool.invocation"].sudo().create({
            "channel_id": channel.id, "tool_name": tool_name, "res_model": model,
            "arguments": args, "result": {"status": "pending", "preview": {"values": args.get("values")}},
            "state": "pending", "user_id": user.id})


@tagged("aih_agent", "post_install", "-at_install")
class TestCallActionGuard(_Case):

    def _names(self, agent):
        return {s["function"]["name"] for s in build_tool_schemas(agent)}

    def test_hidden_from_agent_without_write_permission(self):
        self.assertNotIn("call_action", self._names(self.reader))

    def test_refused_without_write_permission(self):
        ex, _ch = self._executor(self.reader)
        with self.assertRaises(ToolError):
            ex.run("call_action", {"model": "res.partner", "record_id": self.target.id,
                                   "action_name": "action_archive"})
        self.assertTrue(self.target.active)

    def test_refuses_methods_that_are_not_action_or_button(self):
        ex, _ch = self._executor(self.writer)
        with self.assertRaises(ToolError):
            ex.run("call_action", {"model": "res.partner", "record_id": self.target.id,
                                   "action_name": "unlink"})
        self.assertTrue(self.target.exists())

    def test_refuses_blacklisted_model(self):
        wide = self._agent("Wide", ["write"])
        wide.tool_ids.model_ids = [(5, 0, 0)]          # write trên mọi model không bị blacklist
        ex, _ch = self._executor(wide)
        with self.assertRaisesRegex(ToolError, "not accessible"):
            ex.run("call_action", {"model": "ir.config_parameter", "record_id": 1,
                                   "action_name": "action_archive"})

    def test_goes_through_confirmation_card(self):
        ex, _ch = self._executor(self.writer)
        res = ex.run("call_action", {"model": "res.partner", "record_id": self.target.id,
                                     "action_name": "action_archive"})
        self.assertEqual(res["status"], "pending")
        self.assertTrue(self.target.active, "call_action không được chạy trước khi người dùng xác nhận")
        inv = self.env["aih.tool.invocation"].browse(res["invocation_id"])
        with patch(NO_TURN):
            self.assertTrue(inv.with_user(self.owner).action_confirm())
        self.assertFalse(self.target.active)
        self.assertEqual(inv.state, "done")


@tagged("aih_agent", "post_install", "-at_install")
class TestConfirmFlow(_Case):

    def test_specialized_pending_tools_are_confirmable(self):
        _ex, ch = self._executor(self.writer)
        inv = self._pending(self.owner, ch, tool_name="create_partner",
                            args={"model": "res.partner", "values": {"name": "Từ create_partner"}})
        with patch(NO_TURN):
            inv.with_user(self.owner).action_confirm()
        self.assertEqual(inv.state, "done")
        self.assertTrue(self.env["res.partner"].search([("name", "=", "Từ create_partner")]))

    def test_failed_confirm_is_recorded_not_raised(self):
        _ex, ch = self._executor(self.writer)
        inv = self._pending(self.owner, ch, args={"model": "res.partner",
                                                  "values": {"name": "Lỗi", "khong_co_field": 1}})
        with patch(NO_TURN):
            ok = inv.with_user(self.owner).action_confirm()
        self.assertFalse(ok)
        self.assertEqual(inv.state, "error")
        self.assertIn("khong_co_field", inv.error_message)

    def test_failed_confirm_after_sql_error_still_records_state(self):
        manager = new_test_user(self.env, login="ai_open_mgr", groups=AI_MANAGER)
        channel = self.writer.with_user(manager)._get_or_create_chat().sudo()
        dup = {"model": "aih.agent.tool",
               "values": {"agent_id": self.writer.id, "operation": "write"}}   # trùng unique_op
        inv = self._pending(manager, channel, model="aih.agent.tool", args=dup)
        with patch(NO_TURN), mute_logger("odoo.sql_db"):
            ok = inv.with_user(manager).action_confirm()
        self.assertFalse(ok)
        self.assertEqual(inv.state, "error")

    def test_llm_confirm_of_failing_action_reports_tool_error(self):
        ex, ch = self._executor(self.writer)
        inv = self._pending(self.owner, ch, args={"model": "res.partner",
                                                  "values": {"name": "Lỗi", "khong_co_field": 1}})
        # Bắt tay, không dùng assertRaises: assertRaises của Odoo rollback savepoint khi có exception,
        # kéo theo cả state=error. Luồng thật (run_turn) bắt ToolError rồi chạy tiếp, không rollback.
        try:
            ex.run("confirm_invocation", {"invocation_id": inv.id})
            raised = False
        except ToolError:
            raised = True
        self.assertTrue(raised, "LLM phải nhận ToolError khi lệnh xác nhận thất bại")
        self.assertEqual(inv.state, "error")

    def test_card_keeps_reviewed_values_after_confirm(self):
        _ex, ch = self._executor(self.writer)
        inv = self._pending(self.owner, ch, args={"model": "res.partner",
                                                  "values": {"name": "Giữ preview"}})
        with patch(NO_TURN):
            inv.with_user(self.owner).action_confirm()
        self.assertEqual(inv.get_card_payload()["preview"].get("values"), {"name": "Giữ preview"})

    def test_specialized_create_summary_names_the_record(self):
        # E2E trên demo: create_partner xác nhận xong chỉ đăng "Action completed." → agent nói tiếp mơ hồ.
        _ex, ch = self._executor(self.writer)
        inv = self._pending(self.owner, ch, tool_name="create_partner",
                            args={"model": "res.partner", "values": {"name": "Tóm tắt"}})
        self.assertIn("id=42", inv._summary_html({"id": 42, "name": "Tóm tắt"}))
