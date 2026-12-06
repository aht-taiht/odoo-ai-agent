"""Tests for the ToolRegistry — the extension point that lets business
modules (aih_agent_sale, aih_agent_purchase, aih_agent_stock, aih_agent_account) register
workflow-specific tools without modifying aih_agent.

Architecture:
  - aih_agent/utils/tool_registry.py  →  ToolRegistry class (singleton)
  - aih_agent/utils/tool_executor.py  →  ToolExecutor.run() consults the
                                          registry first, then falls back
                                          to built-in _run_<name> methods.
  - aih_agent/utils/tool_schema.py    →  build_tool_schemas() merges
                                          built-in + registered schemas.
  - aih_agent_sale/models/...              →  calls ToolRegistry.register(
                                          "confirm_sale_order", handler,
                                          schema, {"sale.order"}) on module
                                          load.
"""

import unittest

from odoo.tests.common import tagged

from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry

from .common import AIAgentCase


@tagged("aih_agent", "post_install", "-at_install")
class TestToolRegistry(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Save existing registry so tests can clean up after themselves.
        cls._saved = dict(ToolRegistry._handlers)

    def tearDown(self):
        # Restore the registry to the state before this test.
        ToolRegistry._handlers.clear()
        ToolRegistry._handlers.update(self._saved)

    def test_register_and_lookup_handler(self):
        def my_handler(executor, args):
            return {"ok": True, "echo": args}

        ToolRegistry.register(
            "test_echo", my_handler,
            schema={"type": "function",
                    "function": {"name": "test_echo",
                                 "description": "echo",
                                 "parameters": {"type": "object"}}},
            allowed_models={"res.partner"})
        self.assertIs(ToolRegistry.get_handler("test_echo"), my_handler)
        self.assertIsNone(ToolRegistry.get_handler("test_nonexistent"))

    def test_register_schemas_filtered_by_enabled_models(self):
        ToolRegistry.register(
            "test_sale_only", lambda e, a: {},
            schema={"type": "function",
                    "function": {"name": "test_sale_only",
                                 "description": "x",
                                 "parameters": {"type": "object"}}},
            allowed_models={"sale.order"})
        schemas = ToolRegistry.all_schemas({"sale.order"})
        names = {s["function"]["name"] for s in schemas}
        self.assertIn("test_sale_only", names)

        # Other models don't see the sale-only tool.
        schemas = ToolRegistry.all_schemas({"res.partner"})
        names = {s["function"]["name"] for s in schemas}
        self.assertNotIn("test_sale_only", names)

    def test_universal_tools_always_exposed(self):
        """Tools registered without allowed_models (or with empty set)
        are exposed to every model context."""
        ToolRegistry.register(
            "test_universal", lambda e, a: {},
            schema={"type": "function",
                    "function": {"name": "test_universal",
                                 "description": "x",
                                 "parameters": {"type": "object"}}},
            allowed_models=None)
        for enabled in (set(), {"sale.order"}, {"res.partner"}):
            schemas = ToolRegistry.all_schemas(enabled)
            names = {s["function"]["name"] for s in schemas}
            self.assertIn("test_universal", names,
                          f"universal tool missing for {enabled}")

    def test_tool_executor_dispatches_to_registered_handler(self):
        """The full integration: register a handler, then call it via
        ToolExecutor.run() and verify it runs."""
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolExecutor, ToolError)
        from odoo.addons.aih_agent.models.aih_agent import AihAgent

        # Create a dummy agent.
        provider = self.env["aih.provider"].create({
            "name": "PReg", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        agent = self.env["aih.agent"].create({
            "name": "RegAgent", "provider_id": provider.id,
            "model": "gpt-4o"})

        calls = []

        def reg_handler(executor, args):
            calls.append((executor, args))
            return {"status": "done", "echo": args}

        ToolRegistry.register("test_dispatch", reg_handler,
                             schema={"type": "function",
                                     "function": {"name": "test_dispatch",
                                                  "description": "x",
                                                  "parameters":
                                                      {"type": "object"}}},
                             allowed_models=None)
        executor = ToolExecutor(agent, self.env.user)
        result = executor.run("test_dispatch", {"x": 1})
        self.assertEqual(result, {"status": "done", "echo": {"x": 1}})
        self.assertEqual(len(calls), 1)
        # The handler received the executor as first arg.
        self.assertIs(calls[0][0], executor)

    def test_tool_executor_raises_for_unknown_tool(self):
        from odoo.addons.aih_agent.utils.tool_executor import (
            ToolExecutor, ToolError)
        from odoo.addons.aih_agent.models.aih_agent import AihAgent
        provider = self.env["aih.provider"].create({
            "name": "PReg2", "api_base_url": "https://x/v1",
            "api_key": "sk", "provider_type": "openai"})
        agent = self.env["aih.agent"].create({
            "name": "RegAgent2", "provider_id": provider.id,
            "model": "gpt-4o"})
        executor = ToolExecutor(agent, self.env.user)
        with self.assertRaises(ToolError):
            executor.run("not_a_real_tool_xyz", {})
