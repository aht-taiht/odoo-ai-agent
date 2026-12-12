from odoo.tests.common import TransactionCase, tagged


# post_install like the module's other test classes: setUpClass creates a res.users, and
# under ``-u`` an at_install run happens before the database's later modules are loaded
# (e.g. calendar, whose res.users.settings.calendar_default_privacy is NOT NULL), so the
# user's settings row cannot be created.
@tagged("aih_agent", "post_install", "-at_install")
class TestTokenGauge(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Provider = cls.env["aih.provider"]
        cls.Agent = cls.env["aih.agent"]
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id,
            "model": "gpt-4o", "max_context_tokens": 8000})
        # A non-admin internal user (works on DBs without demo data).
        cls.other_user = cls.env["res.users"].create({
            "name": "Member", "login": "ai_member_tg",
            "groups_id": [(6, 0, [cls.env.ref("base.group_user").id])]})

    def test_get_token_stats_returns_dict(self):
        ch = self.agent.with_user(self.env.user)._get_or_create_chat()
        ch.sudo().aih_total_tokens = 2000
        stats = ch.get_token_stats()
        self.assertEqual(stats["used"], 2000)
        self.assertEqual(stats["max"], 8000)
        self.assertAlmostEqual(stats["ratio"], 0.25)

    def test_get_token_stats_handles_zero_max(self):
        self.agent.write({"max_context_tokens": 0})
        ch = self.agent.with_user(self.env.user)._get_or_create_chat()
        ch.sudo().aih_total_tokens = 0
        stats = ch.get_token_stats()
        self.assertEqual(stats["max"], 0)
        self.assertEqual(stats["ratio"], 0.0)

    def test_ai_max_context_tokens_mirrors_agent(self):
        ch = self.agent.with_user(self.env.user)._get_or_create_chat()
        self.assertEqual(ch.aih_max_context_tokens, 8000)
        self.agent.write({"max_context_tokens": 16000})
        ch.invalidate_recordset()
        self.assertEqual(ch.aih_max_context_tokens, 16000)

    def test_get_token_stats_as_non_admin_user(self):
        # A non-admin internal user verifies the sudo() path works.
        demo_user = self.other_user
        ch = self.agent._get_or_create_chat()  # admin creates channel
        # Grant demo user membership by adding their partner
        ch.sudo().write({
            "channel_partner_ids": [(4, demo_user.partner_id.id)]
        })
        ch.sudo().aih_total_tokens = 3000
        # Call get_token_stats as demo user — must succeed (member) and return correct values
        stats = ch.with_user(demo_user).get_token_stats()
        self.assertEqual(stats["used"], 3000)
        self.assertEqual(stats["max"], 8000)

    def test_get_token_stats_raises_for_non_member(self):
        from odoo.exceptions import AccessError
        demo_user = self.other_user
        ch = self.agent._get_or_create_chat()  # admin creates, demo not added
        with self.assertRaises(AccessError):
            ch.with_user(demo_user).get_token_stats()
