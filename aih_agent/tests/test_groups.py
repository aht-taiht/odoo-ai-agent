from odoo.tests.common import TransactionCase, tagged


@tagged("aih_agent", "post_install", "-at_install")
class TestGroups(TransactionCase):
    def test_groups_exist(self):
        user = self.env.ref("aih_agent.group_ai_user")
        manager = self.env.ref("aih_agent.group_ai_manager")
        # manager implies user
        self.assertIn(user, manager.implied_ids)
