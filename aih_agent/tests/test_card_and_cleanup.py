"""Lỗi thấy khi test E2E trên demo odoo19 (2026-12-06).

1. Thẻ xác nhận không hiện nội dung, và trạng thái không đổi sau khi đã xử lý. Phần JS (card.js gọi
   get_card_payload) được kiểm bằng Playwright trên demo; ở đây khoá hợp đồng payload phía server.
2. Agent nói "Đã tạo bản ghi…" khi lệnh mới chỉ đang chờ xác nhận.
3. Cảnh báo Odoo 19: `_sql_constraints` bị bỏ qua (ràng buộc unique không có hiệu lực), `auto_join` thừa.
"""
from psycopg2 import IntegrityError

from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.aih_agent.utils.system_prompt import build_system_prompt
from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor


class _Case(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env["aih.provider"].create({
            "name": "P", "api_base_url": "https://x/v1", "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.env["aih.agent"].create({
            "name": "Card", "provider_id": cls.provider.id, "model": "m"})
        cls.env["aih.agent.tool"].create({
            "agent_id": cls.agent.id, "operation": "create",
            "model_ids": [(6, 0, cls.env["ir.model"]._get("res.partner").ids)]})
        cls.channel = cls.agent._get_or_create_chat().sudo()


@tagged("aih_agent", "post_install", "-at_install")
class TestCardPayload(_Case):

    def test_payload_carries_error_message_for_failed_action(self):
        inv = self.env["aih.tool.invocation"].sudo().create({
            "channel_id": self.channel.id, "tool_name": "create_record", "res_model": "res.partner",
            "arguments": {}, "result": {}, "state": "error", "error_message": "Thiếu quyền"})
        self.assertEqual(inv.get_card_payload().get("error_message"), "Thiếu quyền")


@tagged("aih_agent", "post_install", "-at_install")
class TestPendingWording(_Case):

    def test_pending_tool_result_tells_llm_nothing_happened_yet(self):
        ex = ToolExecutor(self.agent, self.env.user, channel=self.channel)
        res = ex.run("create_record", {"model": "res.partner", "values": {"name": "Chờ"}})
        self.assertEqual(res["status"], "pending")
        self.assertIn("NOT been created", res["message"])

    def test_system_prompt_forbids_claiming_unconfirmed_writes(self):
        prompt = " ".join(build_system_prompt(self.env, self.agent).split())  # prompt được ngắt dòng
        self.assertIn("Never say a record was created, updated or deleted before", prompt)


@tagged("aih_agent", "post_install", "-at_install")
class TestOdoo19Cleanup(_Case):

    def test_one_tool_row_per_operation_per_agent(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["aih.agent.tool"].create({"agent_id": self.agent.id, "operation": "create"})
            self.env.flush_all()

    def test_partner_delegate_keeps_bypassing_search_access(self):
        # Bỏ auto_join (Odoo 19 không còn nhận) không được làm mất hành vi: field delegate của
        # _inherits tự bật bypass_search_access.
        # Odoo 17: thuộc tính đó tên là auto_join (19 đổi thành bypass_search_access); field
        # delegate của _inherits cũng tự bật nó (fields.Many2one._setup_attrs).
        self.assertTrue(self.env["aih.agent"]._fields["partner_id"].auto_join)


@tagged("aih_agent", "post_install", "-at_install")
class TestNoPhantomCard(_Case):

    def test_prompt_forbids_mentioning_a_card_without_a_pending_tool_result(self):
        # E2E trên demo: model free trả lời "A confirmation card has appeared" mà KHÔNG gọi tool ghi nào.
        prompt = " ".join(build_system_prompt(self.env, self.agent).split())
        self.assertIn("Only mention a confirmation card after a write tool returned status 'pending'", prompt)
