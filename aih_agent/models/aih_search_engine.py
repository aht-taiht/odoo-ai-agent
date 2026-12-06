from odoo import fields, models

from ..utils.search_engine import SearchEngineRegistry
from ..utils.tool_executor import ToolError


class AihSearchEngine(models.Model):
    _name = "aih.search.engine"
    _description = "AI Web Search Engine"
    _order = "name"

    name = fields.Char(required=True)
    engine = fields.Selection(
        [("minimax", "MiniMax")], default="minimax", required=True,
        help="Search backend. Each engine has its own API key.")
    api_key = fields.Char(groups="aih_agent.group_ai_manager")
    base_url = fields.Char(help="e.g. https://api.minimax.io/v1")
    active = fields.Boolean(default=True)

    def run_search(self, query):
        """Run a web search through this engine's registered handler.

        Named ``run_search`` (not ``search``) to avoid shadowing the ORM's
        ``search(domain)``. Returns a normalized list of
        ``{title, link, snippet}`` dicts; raises ``ToolError`` on a
        recoverable failure so the LLM can relay it to the user.
        """
        self.ensure_one()
        if not self.api_key:
            raise ToolError(f"Search engine '{self.name}' is missing its API key.")
        handler = SearchEngineRegistry.get(self.engine)
        if handler is None:
            raise ToolError(f"No handler for search engine '{self.engine}'.")
        return handler(self, query)
