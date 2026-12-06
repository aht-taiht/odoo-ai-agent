from odoo.tests.common import TransactionCase


class AIAgentCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Models defined in Tasks 3+ — will KeyError if called before those tasks are installed
        cls.Provider = cls.env["aih.provider"] if "aih.provider" in cls.env.registry else None
        cls.Agent = cls.env["aih.agent"] if "aih.agent" in cls.env.registry else None


from odoo.addons.aih_agent.utils.provider_adapter import ChatResult  # noqa: E402


class FakeAdapter:
    """Scripted adapter: returns queued ChatResults in order."""
    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    def chat(self, messages, model, tools=None, temperature=None,
             max_tokens=None, stream_cb=None):
        self.calls.append({"messages": messages, "tools": tools})
        return self._results.pop(0)
