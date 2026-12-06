import unittest
from unittest.mock import MagicMock, patch

from odoo.tests.common import tagged

from .common import AIAgentCase
from odoo.addons.aih_agent.utils.tool_executor import ToolExecutor, ToolError


def _fake_resp(payload):
    """Build a fake requests.Response with .json() and .raise_for_status()."""
    resp = MagicMock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


_OK_PAYLOAD = {
    "base_resp": {"status_code": 0, "status_msg": "success"},
    "organic": [
        {"title": f"Result {i}", "link": f"https://e.com/{i}",
         "snippet": f"snippet {i}", "date": "2026-06-17"}
        for i in range(12)  # 12 results → handler must cap to 8
    ],
    "related_searches": [{"query": "abc"}],
}


@tagged("aih_agent", "post_install", "-at_install")
class TestWebSearchEngine(AIAgentCase):
    """Engine model + registry + MiniMax handler."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "aih.search.engine" not in cls.env.registry:
            raise unittest.SkipTest("aih.search.engine not installed")
        cls.Engine = cls.env["aih.search.engine"]

    def _engine(self, **kw):
        vals = {"name": "MM", "engine": "minimax",
                "api_key": "sk-x", "base_url": "https://api.minimax.io/v1"}
        vals.update(kw)
        return self.Engine.create(vals)

    # -- registry --------------------------------------------------------

    def test_registry_has_minimax_handler(self):
        from odoo.addons.aih_agent.utils.search_engine import SearchEngineRegistry
        self.assertIsNotNone(SearchEngineRegistry.get("minimax"))
        self.assertIsNone(SearchEngineRegistry.get("does-not-exist"))

    # -- engine.search() normalization ----------------------------------

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_search_normalizes_and_caps_top_8(self, post):
        post.return_value = _fake_resp(_OK_PAYLOAD)
        results = self._engine().run_search("vietnam suppliers")
        self.assertEqual(len(results), 8, "must cap organic results to top 8")
        self.assertEqual(
            set(results[0].keys()), {"title", "link", "snippet"},
            "each result keeps only title/link/snippet")
        self.assertEqual(results[0]["link"], "https://e.com/0")

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_search_calls_correct_endpoint(self, post):
        post.return_value = _fake_resp(_OK_PAYLOAD)
        self._engine(base_url="https://api.minimax.io/v1").run_search("q")
        url = post.call_args[0][0]
        self.assertEqual(url, "https://api.minimax.io/v1/coding_plan/search",
                         "strip OpenAI-compat /v1 root then append the search path")
        headers = post.call_args.kwargs.get("headers", {})
        self.assertEqual(headers.get("Authorization"), "Bearer sk-x")
        self.assertEqual(headers.get("MM-API-Source"), "Minimax-MCP")

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_search_sends_query_in_body(self, post):
        post.return_value = _fake_resp(_OK_PAYLOAD)
        self._engine().run_search("find paper suppliers")
        import json as _json
        body = post.call_args.kwargs.get("data")
        self.assertEqual(_json.loads(body), {"q": "find paper suppliers"})

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_search_empty_organic_returns_empty(self, post):
        post.return_value = _fake_resp(
            {"base_resp": {"status_code": 0}, "organic": []})
        self.assertEqual(self._engine().run_search("nothing"), [])

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_search_auth_error_raises(self, post):
        post.return_value = _fake_resp(
            {"base_resp": {"status_code": 1004, "status_msg": "bad key"}})
        with self.assertRaises(ToolError):
            self._engine().run_search("q")

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_search_no_plan_error_raises(self, post):
        post.return_value = _fake_resp(
            {"base_resp": {"status_code": 2038, "status_msg": "no plan"}})
        with self.assertRaises(ToolError) as ctx:
            self._engine().run_search("q")
        self.assertIn("plan", str(ctx.exception).lower())

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_search_missing_api_key_no_http_call(self, post):
        with self.assertRaises(ToolError):
            self._engine(api_key=False).run_search("q")
        post.assert_not_called()


@tagged("aih_agent", "post_install", "-at_install")
class TestWebSearchSchemaGating(AIAgentCase):
    """web_search appears in the tool schema only when enabled + active engine."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None \
                or "aih.search.engine" not in cls.env.registry:
            raise unittest.SkipTest("aih_agent web search not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id, "model": "m"})

    def _names(self, agent):
        from odoo.addons.aih_agent.utils.tool_schema import build_tool_schemas
        return {s["function"]["name"] for s in build_tool_schemas(agent)}

    def test_absent_when_disabled(self):
        self.env["aih.search.engine"].create({
            "name": "MM", "engine": "minimax", "api_key": "k",
            "base_url": "https://api.minimax.io/v1", "active": True})
        self.agent.enable_web_search = False
        self.assertNotIn("web_search", self._names(self.agent))

    def test_absent_when_no_active_engine(self):
        self.env["aih.search.engine"].search([]).write({"active": False})
        self.agent.enable_web_search = True
        self.assertNotIn("web_search", self._names(self.agent))

    def test_present_when_enabled_and_active_engine(self):
        self.env["aih.search.engine"].create({
            "name": "MM2", "engine": "minimax", "api_key": "k",
            "base_url": "https://api.minimax.io/v1", "active": True})
        self.agent.enable_web_search = True
        self.assertIn("web_search", self._names(self.agent))


@tagged("aih_agent", "post_install", "-at_install")
class TestWebSearchExecutor(AIAgentCase):
    """_run_web_search dispatch in the tool executor (auto, no confirmation)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None or cls.Agent is None \
                or "aih.search.engine" not in cls.env.registry:
            raise unittest.SkipTest("aih_agent web search not installed")
        cls.provider = cls.Provider.create({
            "name": "P", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        cls.agent = cls.Agent.create({
            "name": "H", "provider_id": cls.provider.id, "model": "m"})

    def _exec(self):
        return ToolExecutor(self.agent, self.env.user)

    @patch("odoo.addons.aih_agent.utils.search_engine.requests.post")
    def test_run_web_search_returns_results(self, post):
        post.return_value = _fake_resp(_OK_PAYLOAD)
        self.env["aih.search.engine"].create({
            "name": "MM", "engine": "minimax", "api_key": "k",
            "base_url": "https://api.minimax.io/v1", "active": True})
        out = self._exec().run("web_search", {"query": "suppliers"})
        self.assertIn("results", out)
        self.assertEqual(len(out["results"]), 8)

    def test_run_web_search_no_engine_raises(self):
        self.env["aih.search.engine"].search([]).write({"active": False})
        with self.assertRaises(ToolError) as ctx:
            self._exec().run("web_search", {"query": "x"})
        # "engine" appears in the GREEN message but not in the generic
        # "Tool 'web_search' is not available." → keeps RED honest.
        self.assertIn("engine", str(ctx.exception).lower())

    def test_run_web_search_empty_query_raises(self):
        self.env["aih.search.engine"].create({
            "name": "MM", "engine": "minimax", "api_key": "k",
            "base_url": "https://api.minimax.io/v1", "active": True})
        with self.assertRaises(ToolError) as ctx:
            self._exec().run("web_search", {"query": ""})
        self.assertIn("query", str(ctx.exception).lower())
