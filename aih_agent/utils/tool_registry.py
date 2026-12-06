"""Tool registry — the extension point that lets business modules
(aih_agent_sale, aih_agent_purchase, aih_agent_stock, aih_agent_account) register workflow-specific
tools without modifying aih_agent.

Why a registry:
  - aih_agent stays focused on the AI core (LLM, chat engine, prompt,
    basic read/create tools).
  - Each business module owns its workflow tools (confirm_sale_order,
    post_invoice, validate_picking, ...) and registers them on load.
  - The ToolExecutor consults the registry first; if a tool name is
    found, the registered handler runs. Otherwise the executor falls
    back to its built-in ``_run_<name>`` methods for backward compat.

How a module registers a tool:

  from odoo.addons.aih_agent.utils.tool_registry import ToolRegistry

  def _run_confirm_sale_order(executor, args):
      record = executor._workflow_resolve_record(
          "sale.order", args.get("record_id"))
      executor._workflow_check_state(
          record, {"draft", "sent"}, "confirm")
      record.action_confirm()
      return {"status": "done", "record_id": record.id}

  ToolRegistry.register(
      "confirm_sale_order",
      _run_confirm_sale_order,
      schema={...},            # OpenAI function-calling JSON
      allowed_models={"sale.order"},
  )

Handler signature:
  def handler(executor, args) -> dict
The handler is given the ToolExecutor instance so it can reuse helpers
like ``_workflow_resolve_record`` and access the user's env / channel.
"""


class ToolRegistry:
    """Singleton registry of tool handlers + schemas.

    Storage shape:
        _handlers = {
            "tool_name": {
                "handler": callable,
                "schema": dict,
                "allowed_models": set[str] | None,
            },
            ...
        }
    """
    _handlers = {}

    @classmethod
    def register(cls, name, handler, schema, allowed_models=None):
        """Register a tool.

        :param name: tool name exposed to the LLM (must be unique).
        :param handler: callable(executor, args) -> dict.
        :param schema: OpenAI function-calling JSON schema for the tool.
        :param allowed_models: iterable of model names that gate the
            tool — empty/None means "expose to every agent".
        """
        if name in cls._handlers:
            # Allow re-registration (e.g. when modules reload in tests)
            # but warn in production via a no-op for now.
            pass
        cls._handlers[name] = {
            "handler": handler,
            "schema": schema,
            "allowed_models": set(allowed_models) if allowed_models else None,
        }

    @classmethod
    def unregister(cls, name):
        """Remove a tool from the registry (used by tests + module uninstall)."""
        cls._handlers.pop(name, None)

    @classmethod
    def get_handler(cls, name):
        """Return the registered handler for ``name`` or None."""
        entry = cls._handlers.get(name)
        return entry["handler"] if entry else None

    @classmethod
    def get_schema(cls, name):
        """Return the registered JSON schema for ``name`` or None."""
        entry = cls._handlers.get(name)
        return entry["schema"] if entry else None

    @classmethod
    def all_schemas(cls, enabled_models):
        """Return every registered schema whose model gate passes.

        Tools registered with ``allowed_models=None`` (or empty set) are
        considered universal and always returned.
        """
        enabled = set(enabled_models or ())
        out = []
        for entry in cls._handlers.values():
            allowed = entry["allowed_models"]
            if not allowed or (allowed & enabled):
                out.append(entry["schema"])
        return out

    @classmethod
    def clear(cls):
        """Drop every registration. Tests use this; production never should."""
        cls._handlers.clear()
