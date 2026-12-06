"""Regression tests cho hai lỗ hổng quyền (review 2026-12-06).

C2 — các method public của discuss.channel (action_aih_clear, action_aih_compact,
aih_post_and_reply) gọi được qua RPC trên BẤT KỲ kênh nào: ``call_kw`` của Odoo
không kiểm quyền trước khi gọi method, và clear_channel chạy sudo.

H1 — luồng xác nhận invocation tin các field lưu trên record (user_id,
arguments, res_model) mà user/manager lại sửa được, và không kiểm người bấm
xác nhận có phải người đã yêu cầu hay không.
"""
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.aih_agent.utils.provider_adapter import ChatResult

from .common import FakeAdapter

AI_USER = "base.group_user,base.group_partner_manager,aih_agent.group_ai_user"
AI_MANAGER = "base.group_user,base.group_partner_manager,aih_agent.group_ai_manager"


class _GuardCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env["aih.provider"].create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.env["aih.agent"].create({
            "name": "Guard", "provider_id": cls.provider.id, "model": "gpt-4o"})
        cls.owner = new_test_user(cls.env, login="ai_guard_owner", groups=AI_USER)
        cls.stranger = new_test_user(cls.env, login="ai_guard_stranger",
                                     groups=AI_USER)
        cls.manager = new_test_user(cls.env, login="ai_guard_manager",
                                    groups=AI_MANAGER)
        # Kênh aih_chat của owner: thành viên = owner + agent.
        cls.channel = cls.agent.with_user(cls.owner)._get_or_create_chat().sudo()

    def _post_as(self, channel, user, body):
        return channel.with_user(user).with_context(
            _aih_agent_no_autoreply=True).message_post(
            body=body, message_type="comment", subtype_xmlid="mail.mt_comment")

    def _comments(self, channel):
        return channel.sudo().message_ids.filtered(
            lambda m: m.message_type == "comment")


@tagged("aih_agent", "post_install", "-at_install")
class TestChannelAiAccess(_GuardCase):
    """C2: chỉ thành viên của một kênh aih_chat mới được clear/compact/post."""

    def test_non_member_cannot_clear_ai_chat(self):
        self._post_as(self.channel, self.owner, "bí mật của owner")
        before = len(self._comments(self.channel))
        self.assertGreater(before, 0)
        with self.assertRaises(AccessError):
            self.channel.with_user(self.stranger).action_aih_clear()
        self.assertEqual(len(self._comments(self.channel)), before)

    def test_member_cannot_clear_non_ai_channel(self):
        general = self.env["discuss.channel"].create({
            "name": "guard-general", "channel_type": "channel",
            "channel_partner_ids": [(4, self.owner.partner_id.id)]})
        self._post_as(general, self.owner, "tin nhắn kênh chung")
        before = len(self._comments(general))
        self.assertGreater(before, 0)
        with self.assertRaises(AccessError):
            general.with_user(self.owner).action_aih_clear()
        self.assertEqual(len(self._comments(general)), before)

    def test_non_member_cannot_compact_ai_chat(self):
        self._post_as(self.channel, self.owner, "lịch sử của owner")
        with self.assertRaises(AccessError):
            self.channel.with_user(self.stranger).action_aih_compact()

    def test_non_member_cannot_post_and_reply(self):
        fake = FakeAdapter([ChatResult(content="ok")])
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=fake):
            with self.assertRaises(AccessError):
                self.channel.with_user(self.stranger).aih_post_and_reply(
                    "chen ngang")
        self.assertFalse(self._comments(self.channel).filtered(
            lambda m: "chen ngang" in (m.body or "")))
        self.assertFalse(fake.calls, "LLM must not be called for a non-member.")

    def test_member_can_clear_own_ai_chat(self):
        self._post_as(self.channel, self.owner, "xoá được")
        self.channel.with_user(self.owner).action_aih_clear()
        self.assertFalse(self._comments(self.channel))


@tagged("aih_agent", "post_install", "-at_install")
class TestInvocationConfirmGuards(_GuardCase):
    """H1: invocation bất biến với user, và chỉ người yêu cầu mới xác nhận được."""

    def _pending(self, user, model="res.partner", values=None):
        values = values or {"name": "Guard Partner"}
        return self.env["aih.tool.invocation"].sudo().create({
            "channel_id": self.channel.id,
            "tool_name": "create_record",
            "res_model": model,
            "arguments": {"model": model, "values": values},
            "result": {"status": "pending", "preview": {"values": values}},
            "state": "pending",
            "user_id": user.id,
        })

    def test_requesting_user_cannot_rewrite_invocation(self):
        inv = self._pending(self.owner)
        with self.assertRaises(AccessError):
            inv.with_user(self.owner).write(
                {"user_id": self.env.ref("base.user_admin").id})

    def test_manager_cannot_rewrite_invocation(self):
        inv = self._pending(self.owner)
        with self.assertRaises(AccessError):
            inv.with_user(self.manager).write({"arguments": {
                "model": "res.partner", "values": {"name": "Tampered"}}})

    def test_other_user_cannot_confirm(self):
        # Manager thấy mọi invocation (rule_invocation_manager). Cho manager là
        # thành viên kênh để lỗi KHÔNG đến muộn từ message_post (rule kênh của
        # Odoo) mà phải đến từ chính phép kiểm người xác nhận.
        self.channel.write({"channel_partner_ids": [(4, self.manager.partner_id.id)]})
        inv = self._pending(self.owner, values={"name": "Hijack Partner"})
        with self.assertRaises(AccessError):
            inv.with_user(self.manager).action_confirm()
        self.assertFalse(self.env["res.partner"].search(
            [("name", "=", "Hijack Partner")]))
        self.assertEqual(inv.state, "pending")

    def test_confirm_refuses_blacklisted_model(self):
        inv = self._pending(self.owner, model="ir.attachment",
                            values={"name": "guard-blacklisted.txt"})
        # Từ H2 (2026-12-06) thất bại được ghi lại và trả False thay vì raise.
        self.assertFalse(inv.with_user(self.owner).action_confirm())
        self.assertEqual(inv.state, "error")
        self.assertIn("not accessible", inv.error_message)
        self.assertFalse(self.env["ir.attachment"].search(
            [("name", "=", "guard-blacklisted.txt")]))

    def test_requesting_user_confirms_and_runs_as_self(self):
        inv = self._pending(self.owner, values={"name": "Owner Partner"})
        with patch("odoo.addons.aih_agent.utils.chat_engine.get_adapter",
                   return_value=FakeAdapter([ChatResult(content="xong")])):
            inv.with_user(self.owner).action_confirm()
        self.assertEqual(inv.state, "done")
        partner = self.env["res.partner"].search([("name", "=", "Owner Partner")])
        self.assertEqual(partner.create_uid, self.owner)
