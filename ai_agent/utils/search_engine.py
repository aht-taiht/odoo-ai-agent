"""Pluggable web-search engine registry.

The web-search capability is engine-agnostic: each engine (MiniMax today;
Tavily / Serper / Brave later) registers a handler here, and
``aih.search.engine.run_search()`` dispatches to it by ``engine`` type. Adding
an engine = register a handler + add a Selection option on the model — no change
to the executor or the tool schema. (Same extension philosophy as
``ToolRegistry``.)

Handler signature:
    def handler(engine, query) -> list[dict]   # [{title, link, snippet}]
``engine`` is the ``aih.search.engine`` record (so the handler can read
api_key / base_url); the handler raises ``ToolError`` on a recoverable failure
so it is fed back to the LLM rather than crashing the turn.
"""

import json
import logging

import requests

from .tool_executor import ToolError

_logger = logging.getLogger(__name__)

SEARCH_TIMEOUT = 30
MAX_RESULTS = 8


class SearchEngineRegistry:
    _handlers = {}

    @classmethod
    def register(cls, engine_type, handler):
        cls._handlers[engine_type] = handler

    @classmethod
    def get(cls, engine_type):
        return cls._handlers.get(engine_type)


# ---------------------------------------------------------------------------
# MiniMax engine — native search via the Coding/Token Plan endpoint.
# Endpoint reverse-engineered from MiniMax-AI/MiniMax-Coding-Plan-MCP
# (minimax_mcp/server.py): POST {root}/v1/coding_plan/search, body {"q": query}.
# The search runs on MiniMax's own infrastructure — no third-party search key.
# ---------------------------------------------------------------------------

def _minimax_search(engine, query):
    # base_url is stored OpenAI-compat style (".../v1"); the search path is
    # itself rooted at /v1, so strip a trailing /v1 before appending it.
    root = (engine.base_url or "https://api.minimax.io").rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3].rstrip("/")
    url = f"{root}/v1/coding_plan/search"
    try:
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {engine.api_key}",
                "MM-API-Source": "Minimax-MCP",
                "Content-Type": "application/json",
            },
            data=json.dumps({"q": query}),
            timeout=SEARCH_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else "?"
        _logger.warning("Web search HTTP error: %s", code)
        raise ToolError(f"Web search request failed (HTTP {code}).")
    except Exception as exc:  # noqa: BLE001 — network/timeout/JSON
        _logger.warning("Web search failed: %s", type(exc).__name__)
        raise ToolError(
            f"Web search request failed ({type(exc).__name__}).")

    base = data.get("base_resp") or {}
    status = base.get("status_code")
    if status:  # 0 / None = success
        if status == 1004:
            raise ToolError("Web search: API key is invalid or expired.")
        if status == 2038:
            raise ToolError(
                "Web search: this MiniMax account has no Coding/Token Plan.")
        raise ToolError(
            f"Web search failed: {base.get('status_msg') or status}.")

    organic = data.get("organic") or []
    return [
        {"title": o.get("title"), "link": o.get("link"),
         "snippet": o.get("snippet")}
        for o in organic[:MAX_RESULTS]
    ]


SearchEngineRegistry.register("minimax", _minimax_search)
