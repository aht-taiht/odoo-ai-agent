BLACKLIST_MODELS = {
    "ir.config_parameter", "res.users.apikeys", "res.users.apikeys.description",
    "ir.attachment", "ir.cron", "ir.mail_server", "iap.account",
    "aih.provider",
}


def _models_param(tool):
    param = {"type": "string", "description": "Technical model name, e.g. 'res.partner'"}
    if tool.model_ids:
        param["enum"] = sorted(tool.model_ids.mapped("model"))
    return param


def _search_schema(tool):
    return {"type": "function", "function": {
        "name": "search_records",
        "description": "Search records of a model and return selected fields.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "domain": {"type": "array", "description": "Odoo domain, e.g. [['active','=',true]]"},
            "fields": {"type": "array", "items": {"type": "string"}},
            "limit": {"type": "integer", "description": "Max 200, default 80"},
            "order": {"type": "string"},
        }, "required": ["model"]}}}


def _count_schema(tool):
    return {"type": "function", "function": {
        "name": "search_count",
        "description": "Count records matching a domain.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "domain": {"type": "array"},
        }, "required": ["model"]}}}


def _read_schema(tool):
    return {"type": "function", "function": {
        "name": "read_records",
        "description": "Read given record ids.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "ids": {"type": "array", "items": {"type": "integer"}},
            "fields": {"type": "array", "items": {"type": "string"}},
        }, "required": ["model", "ids"]}}}


def _read_group_schema(tool):
    return {"type": "function", "function": {
        "name": "read_group",
        "description": "Aggregate records (group by + sum/avg/count) at the SQL level. "
                       "Prefer this for totals and reports.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "domain": {"type": "array"},
            "groupby": {"type": "array", "items": {"type": "string"}},
            "aggregates": {"type": "array", "items": {"type": "string"},
                           "description": "e.g. ['amount_total:sum','__count']"},
        }, "required": ["model", "groupby", "aggregates"]}}}


def _get_fields_schema():
    return {"type": "function", "function": {
        "name": "get_model_fields",
        "description": "Introspect a model: returns field names, labels, types and relations. "
                       "Call this before building domains on an unfamiliar model.",
        "parameters": {"type": "object", "properties": {
            "model": {"type": "string"},
        }, "required": ["model"]}}}


def _knowledge_schema(tool):
    return {"type": "function", "function": {
        "name": "search_knowledge",
        "description": "Search the company knowledge base (uploaded documents) for "
                       "passages relevant to a question. Use this for internal "
                       "policies, product specs, procedures or any company-specific "
                       "information not stored as ORM records.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Natural-language question."},
            "k": {"type": "integer", "description": "How many passages (max 20, default 5)."},
        }, "required": ["query"]}}}


def _create_schema(tool):
    return {"type": "function", "function": {
        "name": "create_record",
        "description": "Create a new record. Returns a preview; user must confirm before execution.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "values": {"type": "object",
                       "description": "Field values for the new record.",
                       "additionalProperties": True},
        }, "required": ["model", "values"]}}}


def _write_schema(tool):
    return {"type": "function", "function": {
        "name": "write_records",
        "description": "Update existing records. Returns a preview; user must confirm.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "ids": {"type": "array", "items": {"type": "integer"}},
            "values": {"type": "object",
                       "description": "Field values to update.",
                       "additionalProperties": True},
        }, "required": ["model", "ids", "values"]}}}


def _unlink_schema(tool):
    return {"type": "function", "function": {
        "name": "unlink_records",
        "description": "Delete records. Returns a preview; user must confirm.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "ids": {"type": "array", "items": {"type": "integer"}},
        }, "required": ["model", "ids"]}}}


def _create_batch_schema(tool):
    return {"type": "function", "function": {
        "name": "create_records",
        "description": "Create MANY records at once (bulk import from a file/list). "
                       "Returns one preview; the user confirms the whole batch once.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "records": {"type": "array",
                        "items": {"type": "object", "additionalProperties": True},
                        "description": "List of field-value dicts, one per record."},
        }, "required": ["model", "records"]}}}


def _write_batch_schema(tool):
    return {"type": "function", "function": {
        "name": "write_records_batch",
        "description": "Update MANY records, each with DIFFERENT values. "
                       "Returns one preview; user confirms once.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "updates": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"type": "integer"},
                "values": {"type": "object", "additionalProperties": True},
            }, "required": ["id", "values"]},
                "description": "List of {id, values} — one update per record."},
        }, "required": ["model", "updates"]}}}


def _upsert_schema(tool):
    return {"type": "function", "function": {
        "name": "upsert_records",
        "description": "Import records, avoiding duplicates: for each record, match "
                       "existing ones by key_fields — update if found, create if not. "
                       "Returns one preview; user confirms once.",
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "key_fields": {"type": "array", "items": {"type": "string"},
                           "description": "Fields that identify a duplicate, e.g. ['email']."},
            "records": {"type": "array",
                        "items": {"type": "object", "additionalProperties": True}},
        }, "required": ["model", "key_fields", "records"]}}}


# -----------------------------------------------------------------
# create_purchase_order schema — kept in aih_agent for now because the
# aih_agent_purchase module is not yet built. Once aih_agent_purchase ships, this
# moves to that module via the ToolRegistry.
# -----------------------------------------------------------------


def _order_line_schema():
    return {"type": "object", "properties": {
        "product": {"type": "string",
                    "description": "Product display name (looked up)."},
        "quantity": {"type": "number",
                     "description": "Quantity (defaults to 1)."},
        "price": {"type": "number",
                  "description": "Optional unit price override."},
    }, "required": ["product"]}


def _create_purchase_order_schema():
    return {"type": "function", "function": {
        "name": "create_purchase_order",
        "description": (
            "Create a NEW purchase order / RFQ (model purchase.order). "
            "The vendor and products are looked up by NAME. The user must "
            "confirm before the order is saved. NOTE: this is a temporary "
            "stub in aih_agent; the full version lives in aih_agent_purchase."
        ),
        "parameters": {"type": "object", "properties": {
            "vendor": {"type": "string",
                       "description": "Vendor NAME (looked up)."},
            "lines": {"type": "array", "items": _order_line_schema(),
                      "description": "Order lines (at least one)."},
            "notes": {"type": "string",
                      "description": "Optional internal notes."},
        }, "required": ["vendor", "lines"]}}}


# ----- call_action (generic escape hatch in aih_agent core) ----------

def _call_action_schema(tool):
    return {"type": "function", "function": {
        "name": "call_action",
        "description": (
            "Call a public action_* or button_* method on a record. Returns a "
            "preview; the user must confirm before it runs. "
            "Use this ONLY when no specialized workflow tool (e.g. "
            "confirm_sale_order, post_invoice) is available — the LLM "
            "should prefer specialized tools because they have state "
            "preconditions and clear error messages. This is an escape "
            "hatch for unusual / module-specific workflows. Looks up the "
            "record by id and calls record.<action_name>()."
        ),
        "parameters": {"type": "object", "properties": {
            "model": _models_param(tool),
            "record_id": {"type": "integer",
                          "description": "ID of the record."},
            "action_name": {"type": "string",
                            "description": "Method name WITHOUT parentheses "
                                           "(e.g. 'action_confirm')."},
        }, "required": ["model", "record_id", "action_name"]}}}


def _web_search_schema():
    return {"type": "function", "function": {
        "name": "web_search",
        "description": (
            "Search the public web for live information (news, products, "
            "suppliers, prices — anything not in the company database). "
            "Returns a list of results with title, URL and snippet. Cite the "
            "source URLs in your answer."),
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string",
                      "description": "Natural-language search query."},
        }, "required": ["query"]}}}


def _confirm_invocation_schema():
    return {"type": "function", "function": {
        "name": "confirm_invocation",
        "description": "Confirm a pending write-tool invocation (the user has approved "
                       "the action). Triggers the actual ORM operation that was previewed.",
        "parameters": {"type": "object", "properties": {
            "invocation_id": {"type": "integer",
                              "description": "ID of the aih.tool.invocation row."},
        }, "required": ["invocation_id"]}}}


def _reject_invocation_schema():
    return {"type": "function", "function": {
        "name": "reject_invocation",
        "description": "Reject (cancel) a pending write-tool invocation. The user has "
                       "declined the action; no ORM mutation is performed.",
        "parameters": {"type": "object", "properties": {
            "invocation_id": {"type": "integer",
                              "description": "ID of the aih.tool.invocation row."},
            "reason": {"type": "string",
                       "description": "Optional reason shown in the audit log."},
        }, "required": ["invocation_id"]}}}


_BUILDERS = {
    "search": _search_schema,
    "search_count": _count_schema,
    "read": _read_schema,
    "read_group": _read_group_schema,
    "create": _create_schema,
    "write": _write_schema,
    "unlink": _unlink_schema,
    "knowledge": _knowledge_schema,
}


def build_tool_schemas(agent):
    """Return the JSON-schema tool list for an agent's enabled tools.

    Built-in tools (read / create / write / unlink / bulk / meta /
    specialized create tools) are always built here. Workflow tools
    registered by other modules (aih_agent_sale, aih_agent_purchase, aih_agent_stock,
    aih_agent_account, ...) are added on top via the ToolRegistry.
    """
    # Imported lazily to break a circular import (tool_schema ↔
    # tool_executor ↔ tool_registry).
    from .tool_registry import ToolRegistry

    schemas = []
    ops = set()
    enabled_models = set(agent.tool_ids.mapped("model_ids").mapped("model"))
    for tool in agent.tool_ids:
        builder = _BUILDERS.get(tool.operation)
        if builder:
            schemas.append(builder(tool))
            ops.add(tool.operation)
    if "create" in ops:
        schemas.append(_create_batch_schema(_tool_for_op(agent, "create")))
    if "write" in ops:
        schemas.append(_write_batch_schema(_tool_for_op(agent, "write")))
    if "create" in ops and "write" in ops:
        schemas.append(_upsert_schema(_tool_for_op(agent, "create")))
    if ops:
        schemas.append(_get_fields_schema())
    # create_purchase_order is still here as a temporary stub — the
    # full implementation moves to aih_agent_purchase in the next phase.
    if "purchase.order" in enabled_models:
        schemas.append(_create_purchase_order_schema())
    # call_action — escape hatch for action_*/button_* methods. It changes state, so it needs
    # the write permission, is limited to that permission's models and goes through the
    # confirmation card.
    if "write" in ops:
        schemas.append(_call_action_schema(_tool_for_op(agent, "write")))
    # web_search — exposed only when the agent opts in AND a search engine is
    # configured + active. Provider/engine-agnostic (the engine config lives in
    # aih.search.engine); runs automatically (no confirm) like a read tool.
    if agent.enable_web_search and agent.env["aih.search.engine"].sudo(
    ).search_count([("active", "=", True)]):
        schemas.append(_web_search_schema())
    # Meta-tools for confirm/reject are always available when ANY ORM tool is
    # enabled — they route the user's "xác nhận" / "hủy" message to the right
    # pending invocation. Without ORM tools there is nothing to confirm.
    if ops:
        schemas.append(_confirm_invocation_schema())
        schemas.append(_reject_invocation_schema())
    # Workflow tools registered by aih_agent_sale / aih_agent_purchase / aih_agent_stock /
    # aih_agent_account modules (and any other module that uses the registry).
    schemas.extend(ToolRegistry.all_schemas(enabled_models))
    return schemas


def _tool_for_op(agent, operation):
    return agent.tool_ids.filtered(lambda t: t.operation == operation)[:1]
