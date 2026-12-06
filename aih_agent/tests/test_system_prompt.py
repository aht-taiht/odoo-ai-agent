import unittest

from odoo.tests.common import tagged

from .common import AIAgentCase
from odoo.addons.aih_agent.utils.system_prompt import build_system_prompt


@tagged("aih_agent", "post_install", "-at_install")
class TestSystemPrompt(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None:
            raise unittest.SkipTest("aih.provider or aih.agent not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "Helper", "provider_id": cls.provider.id, "model": "gpt-4o",
            "system_prompt": "Bạn là trợ lý kế toán."})

    def test_base_prompt_includes_runtime_facts(self):
        prompt = build_system_prompt(self.env, self.agent)
        self.assertIn(self.env.user.name, prompt)
        self.assertIn("/mail/view?model=", prompt)
        # Must teach the canonical link format and warn against fabricated URLs.
        self.assertIn("NEVER invent", prompt)

    def test_base_prompt_lists_common_models(self):
        prompt = build_system_prompt(self.env, self.agent)
        for model in ("res.partner", "sale.order", "account.move"):
            self.assertIn(model, prompt)

    def test_base_prompt_mentions_attached_files(self):
        # The agent must know it can read attached images AND documents.
        prompt = build_system_prompt(self.env, self.agent)
        self.assertIn("Attached files", prompt)

    def test_agent_prompt_is_appended(self):
        prompt = build_system_prompt(self.env, self.agent)
        self.assertIn("Bạn là trợ lý kế toán.", prompt)
        self.assertIn("Agent-specific instructions", prompt)

    def test_base_prompt_advertises_web_search_to_the_llm(self):
        """Regression: the LLM must be TOLD it has web_search capability
        AND when to use it. Without this, the LLM defaults to
        "I can't access the internet" even though the tool is in the
        schema — because agent-specific prompts often say
        "only use Odoo data" and the base prompt doesn't push back."""
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        # To mirror production: turn on web_search + create an active
        # engine so the schema actually exposes the tool.
        agent = self.agent.sudo().copy({
            "enable_web_search": True})
        Engine = self.env["aih.search.engine"].sudo()
        if "aih.search.engine" in self.env.registry:
            engine = Engine.create({
                "name": "MM-Test", "engine": "minimax",
                "api_key": "sk-test",
                "base_url": "https://api.minimax.io/v1",
                "active": True,
            })
        # Verify schema exposes web_search (otherwise the test is meaningless).
        schemas = build_tool_schemas(agent)
        names = {s["function"]["name"] for s in schemas}
        self.assertIn("web_search", names,
                      "Pre-condition: web_search must be in the schema.")
        # Now check the prompt advertises it.
        prompt = build_system_prompt(self.env, agent)
        self.assertIn("web_search", prompt,
                      "Base prompt must mention web_search so the LLM "
                      "knows it has internet-search capability.")
        self.assertIn("internet", prompt.lower(),
                      "Base prompt must mention 'internet' so the LLM "
                      "knows it can answer questions outside Odoo data.")
