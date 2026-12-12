import datetime as dt
import logging
import re
from decimal import Decimal

from odoo.exceptions import AccessError, UserError
from odoo.service.model import get_public_method
from odoo.tools.safe_eval import safe_eval

from .tool_registry import ToolRegistry
from .tool_schema import BLACKLIST_MODELS

_logger = logging.getLogger(__name__)
MAX_LIMIT = 200
DEFAULT_LIMIT = 80
MAX_BATCH = 200
WRITE_TOOLS = {"create_record", "write_records", "unlink_records",
               "create_records", "write_records_batch", "upsert_records"}
READ_TOOLS = {
    "search_records",
    "search_count",
    "read_records",
    "read_group",
    "get_model_fields",
    "search_knowledge",
}
# Meta-tools: server-side state transitions, not ORM reads or writes.
# They route the LLM's interpretation of "xác nhận"/"hủy" to action_confirm/
# action_reject on the matching pending aih.tool.invocation.
META_TOOLS = {"confirm_invocation", "reject_invocation"}
# Generic escape hatch — call_action(model, record_id, action_name)
# invokes any public action_*/button_* method. Registered as a built-in
# so it's always available regardless of which ai_* modules are installed.
GENERIC_TOOLS = {"call_action"}
# Web search — read-only external lookup, runs automatically (no confirm).
# Dispatches to the active aih.search.engine.
WEB_TOOLS = {"web_search"}
# Specialized tools: friendlier schemas for common models, internally
# route through the create_record pending-invocation path. They are
# state transitions (require user confirm) just like create_record.
SPECIALIZED_TOOLS = {
    "create_product", "create_partner",
    "create_sale_order", "create_purchase_order",
}
HANDLERS = (READ_TOOLS | WRITE_TOOLS | META_TOOLS |
            GENERIC_TOOLS | SPECIALIZED_TOOLS | WEB_TOOLS)

# Type alias mapping: LLM-friendly → Odoo 17 product.template.type.
# The create_product tool takes the same arguments as on 19.0 (type goods/service/combo +
# is_storable), but Odoo 17 stores storable goods as type 'product' (added by stock) where
# 18+ use 'consu' + is_storable, and its 'combo' type comes from point_of_sale.
_PRODUCT_TYPE_ALIASES = {
    "goods": "consu",
    "consu": "consu",
    "storable": "product",  # Odoo 17's storable type
    "product": "product",
    "service": "service",
    "combo": "combo",
}


def resolve_product_type(env, type_alias, is_storable=False):
    """Odoo 17 ``product.template.type`` for the create_product tool's type + is_storable.

    Goods that track inventory become 'product'; without the stock module that type does not
    exist and they stay 'consu' (19.0 likewise drops is_storable when stock is absent). A type
    this database does not have (e.g. 'combo' without Point of Sale) is a ToolError.
    """
    if type_alias not in _PRODUCT_TYPE_ALIASES:
        raise ToolError(
            f"Invalid 'type': '{type_alias}'. Allowed: "
            f"{sorted(set(_PRODUCT_TYPE_ALIASES))}.")
    odoo_type = _PRODUCT_TYPE_ALIASES[type_alias]
    if odoo_type == "consu" and is_storable:
        odoo_type = "product"
    available = dict(env["product.template"]._fields["type"].selection)
    if odoo_type == "product" and "product" not in available:
        odoo_type = "consu"
    if odoo_type not in available:
        raise ToolError(
            f"Product type '{type_alias}' is not available in this database "
            f"(product.template.type allows {sorted(available)}).")
    return odoo_type


ACTION_METHOD_RE = re.compile(r"^(action|button)_[a-z0-9_]+$")


def action_name_problem(model, name):
    """Why ``name`` may not be called through call_action on ``model`` — or None.

    Only public ``action_*`` / ``button_*`` methods: ``unlink``, ``write``, ``copy`` …
    would otherwise run without the matching write tool's checks. Public-ness is
    Odoo's own RPC rule (``get_public_method``: no ``_`` prefix, not ``@api.private``).
    """
    if not ACTION_METHOD_RE.match(name or ""):
        return f"'{name}' is not an action_*/button_* method."
    try:
        get_public_method(model, name)
    except (AttributeError, AccessError) as exc:
        return str(exc)
    return None


class ToolError(Exception):
    """Recoverable tool error fed back to the LLM (not raised to the user)."""


class ToolExecutor:
    def __init__(self, agent, user, channel=None):
        self.agent = agent
        self.user = user
        self.env = agent.env(user=user)
        self.channel = channel
        self._base_url_cache = None

    # -- record links ----------------------------------------------------

    @property
    def _base_url(self):
        if self._base_url_cache is None:
            self._base_url_cache = self.env["ir.config_parameter"].sudo().get_param(
                "web.base.url") or ""
        return self._base_url_cache

    def _record_link(self, model, rec_id):
        """Canonical, access-checked backend URL for a record.

        Uses /mail/view (resolves the right window action for any model) so the
        LLM never has to construct URLs itself — it just echoes this string.
        """
        return f"{self._base_url}/mail/view?model={model}&res_id={rec_id}"

    def _attach_links(self, model, records):
        """Add a ready-to-use ``link`` to each record dict (in place)."""
        for rec in records:
            if rec.get("id"):
                rec["link"] = self._record_link(model, rec["id"])
        return records

    # -- permission gate -------------------------------------------------

    def _tool_for(self, operation):
        tool = self.agent.tool_ids.filtered(lambda t: t.operation == operation)
        if not tool:
            raise ToolError(f"Operation '{operation}' is not enabled for this agent.")
        return tool[:1]

    def _check_model(self, tool, model):
        if not model or model in BLACKLIST_MODELS:
            raise ToolError(f"Model '{model}' is not accessible.")
        if tool.model_ids and model not in tool.model_ids.mapped("model"):
            raise ToolError(f"Model '{model}' is not in the allowed list.")
        if model not in self.env:
            raise ToolError(f"Unknown model '{model}'.")

    def _restriction(self, tool):
        if tool.domain_restriction:
            try:
                result = safe_eval(tool.domain_restriction)
                if not isinstance(result, list):
                    raise ToolError("Domain restriction must be a list.")
                return result
            except ToolError:
                raise
            except Exception:  # noqa: BLE001
                raise ToolError("Invalid domain restriction configured.")
        return []

    def _validate_fields(self, model, names):
        valid = set(self.env[model]._fields)
        bad = [n for n in (names or []) if n.split(".")[0] not in valid]
        if bad:
            raise ToolError(f"Unknown field(s) on {model}: {', '.join(bad)}")

    def _validate_domain(self, model, domain):
        valid = set(self.env[model]._fields)
        for leaf in (domain or []):
            if isinstance(leaf, (list, tuple)) and len(leaf) == 3:
                if str(leaf[0]).split(".")[0] not in valid:
                    raise ToolError(f"Unknown field '{leaf[0]}' on {model}.")

    # -- dispatch --------------------------------------------------------

    def run(self, tool_name, args):
        # 1) Consult the ToolRegistry first — business modules like
        #    aih_agent_sale / aih_agent_purchase / aih_agent_stock / aih_agent_account register their
        #    workflow tools here. The handler signature is
        #    ``(executor, args)`` so it can reuse the executor's helpers
        #    (env, channel, lookup methods).
        registered = ToolRegistry.get_handler(tool_name)
        if registered is not None:
            return self._dispatch_registered(registered, args or {})

        # 2) Fall back to the built-in dispatch table. This preserves
        #    backward compatibility for the read/create/meta tools that
        #    still live as ``_run_<name>`` methods on this class.
        handler = getattr(self, f"_run_{tool_name}", None)
        if not handler or tool_name not in HANDLERS:
            raise ToolError(f"Tool '{tool_name}' is not available.")
        # Mark the call as happening inside an LLM tool round, so
        # nested state-transition methods (action_confirm /
        # action_reject) can avoid scheduling a duplicate follow-up
        # turn. The outer chat_engine.run_turn loop already loops back
        # to summarise the tool result; only a UI-button click on the
        # card should trigger the nested turn.
        in_round_env = self.env(context=dict(
            self.env.context, _aih_in_llm_tool_round=True))
        saved_env = self.env
        self.env = in_round_env
        try:
            return handler(args or {})
        except ToolError:
            raise
        except (AccessError, UserError) as exc:
            raise ToolError(f"Permission denied: {exc}")
        finally:
            self.env = saved_env

    def _dispatch_registered(self, registered_handler, args):
        """Same env-context trick as ``run`` for built-ins: signal to
        nested state-transition methods that we are inside an LLM tool
        round so they skip duplicate follow-up turns."""
        in_round_env = self.env(context=dict(
            self.env.context, _aih_in_llm_tool_round=True))
        saved_env = self.env
        self.env = in_round_env
        try:
            return registered_handler(self, args)
        except ToolError:
            raise
        except (AccessError, UserError) as exc:
            raise ToolError(f"Permission denied: {exc}")
        finally:
            self.env = saved_env

    # -- shared helpers for workflow tools --------------------------
    # These are called by handlers in aih_agent_sale / aih_agent_purchase / aih_agent_stock
    # / aih_agent_account via the registered callables. They live on the
    # executor so they share its env, channel, and user context.

    def _workflow_resolve_record(self, model, ref):
        """Look up a record by id (int) or by display name (str).

        Used by workflow tools so the LLM can pass either ``record_id=42``
        or ``record_name="SO0001"`` — both work.
        """
        if isinstance(ref, int):
            rec = self.env[model].browse(ref)
        else:
            rec = self.env[model].search([("name", "=ilike", ref)], limit=1)
        if not rec.exists():
            raise ToolError(
                f"{model} {ref!r} not found. Ask the user to spell the "
                f"name or id.")
        return rec

    def _workflow_check_state(self, record, allowed_states, action_label):
        """Pre-check that ``record.state`` is in ``allowed_states`` BEFORE
        calling the Odoo action. Per the architectural decision, we do
        NOT auto-fix (no implicit action_draft / action_unlock) — the
        error is returned to the LLM so it can explain to the user.
        """
        if record.state not in allowed_states:
            allowed_repr = ", ".join(sorted(allowed_states))
            raise ToolError(
                f"Cannot {action_label} {record.display_name}: state is "
                f"'{record.state}', must be one of [{allowed_repr}]. "
                f"Ask the user to move it to the right state first.")

    def _workflow_describe_wizard(self, result):
        """If the Odoo action returned an ``ir.actions.act_window`` (e.g.
        a mail composer, backorder confirmation, validate wizard),
        structure the dict for the LLM to handle in a follow-up call.
        Per the architectural decision, we do NOT auto-resolve wizards —
        we surface their model + view mode so the LLM can fill them in.
        """
        if not isinstance(result, dict):
            return None
        action_type = result.get("type")
        if action_type not in ("ir.actions.act_window", "ir.actions.client"):
            return None
        return {
            "status": "wizard",
            "wizard_action_type": action_type,
            "wizard_res_model": result.get("res_model"),
            "wizard_view_mode": result.get("view_mode"),
            "wizard_view_id": result.get("view_id"),
            "wizard_target": result.get("target"),
            "wizard_context": result.get("context"),
            "wizard_name": result.get("name"),
        }

    _OP_BY_TOOL = {
        "search_records": "search",
        "search_count": "search_count",
        "read_records": "read",
        "read_group": "read_group",
    }

    def _prep(self, tool_name, args):
        operation = self._OP_BY_TOOL[tool_name]
        tool = self._tool_for(operation)
        model = args.get("model")
        self._check_model(tool, model)
        domain = list(args.get("domain") or [])
        self._validate_domain(model, domain)
        domain += self._restriction(tool)
        return tool, model, domain

    def _run_search_records(self, args):
        tool, model, domain = self._prep("search_records", args)
        fields = args.get("fields") or []
        self._validate_fields(model, fields)
        limit = min(int(args.get("limit") or DEFAULT_LIMIT), MAX_LIMIT)
        Model = self.env[model]
        total = Model.search_count(domain)
        recs = Model.search(domain, limit=limit, order=args.get("order") or None)
        data = recs.read(fields) if fields else recs.read()
        self._attach_links(model, data)
        return {"records": data, "returned": len(data), "total_count": total}

    def _run_search_count(self, args):
        tool, model, domain = self._prep("search_count", args)
        return {"count": self.env[model].search_count(domain)}

    def _run_web_search(self, args):
        """Live web search via the active aih.search.engine. Read-only,
        auto (no confirmation). Engine config + api_key are read with sudo
        because api_key is group-restricted."""
        query = (args.get("query") or "").strip()
        if not query:
            raise ToolError("Missing 'query' parameter for web_search.")
        engine = self.env["aih.search.engine"].sudo().search(
            [("active", "=", True)], limit=1)
        if not engine:
            raise ToolError(
                "Web search is not configured: no active search engine.")
        results = engine.run_search(query)
        return {"results": results, "returned": len(results)}

    def _run_read_records(self, args):
        tool = self._tool_for("read")
        model = args.get("model")
        self._check_model(tool, model)
        fields = args.get("fields") or []
        self._validate_fields(model, fields)
        ids = [int(i) for i in (args.get("ids") or [])]
        # Search (not browse) so record rules AND domain_restriction both apply —
        # ids outside the agent's restricted scope are silently dropped.
        domain = [("id", "in", ids)] + self._restriction(tool)
        recs = self.env[model].search(domain)
        data = recs.read(fields) if fields else recs.read()
        self._attach_links(model, data)
        return {"records": data}

    def _run_read_group(self, args):
        tool, model, domain = self._prep("read_group", args)
        groupby = list(args.get("groupby") or [])
        aggregates = list(args.get("aggregates") or ["__count"])
        self._validate_fields(model, [g.split(":")[0] for g in groupby])
        rows = self.env[model]._read_group(
            domain, groupby=groupby, aggregates=aggregates
        )
        groups = [
            dict(zip(groupby + aggregates, [_jsonable(v) for v in row]))
            for row in rows
        ]
        return {"groups": groups}

    def _run_search_knowledge(self, args):
        self._tool_for("knowledge")  # permission gate
        query = (args.get("query") or "").strip()
        if not query:
            raise ToolError("'query' is required.")
        k = min(int(args.get("k") or 5), 20)
        results = self.env["aih.knowledge.document"].search_knowledge(query, k)
        return {"results": results}

    def _run_get_model_fields(self, args):
        model = args.get("model")
        if not self.agent.tool_ids:
            raise ToolError("No tools enabled.")
        if not model or model in BLACKLIST_MODELS or model not in self.env:
            raise ToolError(f"Model '{model}' is not accessible.")
        # Introspection respects per-tool allowlists: the model must be reachable
        # by at least one tool (a tool with empty model_ids allows all non-blacklisted).
        allowed = any(
            (not t.model_ids) or model in t.model_ids.mapped("model")
            for t in self.agent.tool_ids
        )
        if not allowed:
            raise ToolError(f"Model '{model}' is not in the allowed list.")
        info = self.env[model].fields_get(
            attributes=["string", "type", "relation", "help"]
        )
        return {"model": model, "fields": info}

    # -- write tools ----------------------------------------------------
    # Write tools NEVER mutate the database from run(). They create a
    # pending invocation and return a preview so the user can confirm.

    def _validate_values(self, tool, model, values):
        """Reject values whose keys are not in the tool's field_ids whitelist
        AND whose Selection values are not in the field's allowed set
        AND whose Many2one / Many2many ids actually exist.

        The Selection + Relation checks are guards against LLM hallucination:
        - Selection: model trained on another Odoo version (or confusing
          create_product's aliases) sends e.g. ``product.template.type='goods'``,
          which Odoo 17 does not accept.
        - Relation: LLM passes raw int IDs (e.g. ``country_id=256``) that
          reference rows which don't exist in the current DB. Without
          pre-validation the FK violation surfaces only at confirm
          time — by then the user has already approved a useless card.

        Catching both classes here lets the LLM read the error back and
        self-correct in the SAME turn.
        """
        if not tool.field_ids:
            pass  # still validate Selection + Relation values below
        else:
            allowed = set(tool.field_ids.mapped("name"))
            bad = [k for k in (values or {}) if k not in allowed]
            if bad:
                raise ToolError(
                    f"Field(s) not allowed by whitelist on {model}: "
                    f"{', '.join(bad)}")
        self._check_selection_values(model, values or {})
        self._check_relation_values(model, values or {})

    def _check_relation_values(self, model, values):
        """For each m2o/m2m field in ``values``, ensure any int id
        references an existing record. Catches LLM-hallucinated FK IDs
        (e.g. ``country_id=256``) at tool-call time.

        Accepted value shapes per field type:
          - many2one: int | (id, name) tuple | False | None
          - many2many: list of int | list of (id, name) tuples
        String values (display names) are passed through unchanged — Odoo's
        ORM may resolve them via ``name_search``; if not, the error surfaces
        at create time as the ORM's normal failure.
        """
        Model = self.env[model]
        for field_name, value in (values or {}).items():
            if value is False or value is None:
                continue
            if field_name not in Model._fields:
                continue  # _validate_fields will catch the typo
            field = Model._fields[field_name]
            if field.type == "many2one":
                for rid in self._extract_relational_ids(value):
                    if not Model.env[field.comodel_name].browse(rid).exists():
                        raise ToolError(
                            f"Invalid value for {model}.{field_name}: "
                            f"id {rid} not found in {field.comodel_name}. "
                            f"Call search_records('{field.comodel_name}', "
                            f"[[...]]) first to find the correct id, "
                            f"or pass a string and let Odoo resolve it.")
            elif field.type == "many2many":
                if isinstance(value, list):
                    for item in value:
                        for rid in self._extract_relational_ids(item):
                            if not Model.env[field.comodel_name].browse(
                                    rid).exists():
                                raise ToolError(
                                    f"Invalid id {rid} in "
                                    f"{model}.{field_name}: not found in "
                                    f"{field.comodel_name}.")

    @staticmethod
    def _extract_relational_ids(value):
        """Pull ids out of a m2o/m2m value.

        Handles: int, (id, name) tuple, [int, ...], [(id, name), ...].
        Returns [] for other shapes (e.g. string display names) so the
        caller treats them as 'let Odoo resolve'.
        """
        if isinstance(value, int) and value > 0:
            return [value]
        if isinstance(value, tuple) and len(value) >= 1 and isinstance(
                value[0], int) and value[0] > 0:
            return [value[0]]
        if isinstance(value, list):
            ids = []
            for item in value:
                if isinstance(item, int) and item > 0:
                    ids.append(item)
                elif isinstance(item, tuple) and len(item) >= 1 and isinstance(
                        item[0], int) and item[0] > 0:
                    ids.append(item[0])
            return ids
        return []

    def _check_selection_values(self, model, values):
        """For each Selection field in ``values``, ensure the value is
        in the field's allowed set. Catches LLM hallucinations like
        ``product.template.type='goods'`` (a create_product alias, not a value).
        """
        Model = self.env[model]
        for fname, value in (values or {}).items():
            if value is False or value is None:
                continue
            if fname not in Model._fields:
                continue  # _validate_fields will catch the typo
            field = Model._fields[fname]
            if field.type != "selection":
                continue
            selection = field.selection
            if callable(selection):
                # Dynamic selection (lambda self: ... or method). Use a
                # brand-new empty record so the callable can run. If it
                # fails (e.g. needs saved data), skip — the real
                # create/write will surface the error in action_confirm.
                try:
                    selection = selection(Model.new())
                except Exception:  # noqa: BLE001
                    continue
            if not selection:
                continue
            allowed = [k for k, _ in selection]
            if str(value) not in allowed:
                raise ToolError(
                    f"Invalid value for {model}.{fname}: '{value}'. "
                    f"Allowed: {allowed}. Call get_model_fields('{model}') "
                    f"to see valid options for this field.")

    def _create_pending(self, tool_name, args, preview):
        """Create a pending invocation and return its preview payload."""
        channel = self.channel
        if not channel:
            channel = self.env["discuss.channel"].sudo().search([
                ("aih_agent_id", "=", self.agent.id),
                ("channel_member_ids.partner_id", "=", self.user.partner_id.id),
            ], limit=1)
        if not channel:
            channel = self.env["discuss.channel"].sudo().create({
                "name": self.agent.name, "channel_type": "aih_chat",
                "aih_agent_id": self.agent.id,
                "channel_partner_ids": [
                    (4, self.user.partner_id.id),
                    (4, self.agent.partner_id.id)]})
        inv = self.env["aih.tool.invocation"].sudo().create({
            "channel_id": channel.id,
            "tool_name": tool_name,
            "res_model": args.get("model"),
            "arguments": args,
            "result": {"status": "pending", "preview": preview},
            "state": "pending",
            "user_id": self.user.id})
        return {
            "status": "pending",
            "invocation_id": inv.id,
            "preview": preview,
            "message": ("Pending: this action has NOT been created or executed yet. A "
                        "confirmation card is shown to the user; the change happens only "
                        "when they click Confirm. Tell the user it is waiting for their "
                        "confirmation."),
        }

    def _run_create_record(self, args):
        tool = self._tool_for("create")
        model = args.get("model")
        self._check_model(tool, model)
        self._validate_values(tool, model, args.get("values") or {})
        values = args.get("values") or {}
        self._validate_fields(model, list(values.keys()))
        preview = {"model": model, "values": values}
        return self._create_pending("create_record", args, preview)

    def _run_write_records(self, args):
        tool = self._tool_for("write")
        model = args.get("model")
        self._check_model(tool, model)
        ids = [int(i) for i in (args.get("ids") or [])]
        values = args.get("values") or {}
        self._validate_values(tool, model, values)
        self._validate_fields(model, list(values.keys()))
        domain = [("id", "in", ids)] + self._restriction(tool)
        recs = self.env[model].search(domain)
        before = recs.read()
        preview = {
            "model": model, "count": len(recs),
            "ids": recs.ids,
            "before": before, "after_values": values}
        return self._create_pending("write_records", args, preview)

    def _run_unlink_records(self, args):
        tool = self._tool_for("unlink")
        model = args.get("model")
        self._check_model(tool, model)
        ids = [int(i) for i in (args.get("ids") or [])]
        domain = [("id", "in", ids)] + self._restriction(tool)
        recs = self.env[model].search(domain)
        preview = {
            "model": model, "count": len(recs),
            "ids": recs.ids,
            "names": recs.mapped("display_name")}
        return self._create_pending("unlink_records", args, preview)

    # -- bulk write tools ------------------------------------------------

    def _run_create_records(self, args):
        tool = self._tool_for("create")
        model = args.get("model")
        self._check_model(tool, model)
        records = args.get("records") or []
        if not isinstance(records, list) or not records:
            raise ToolError("'records' must be a non-empty list.")
        if len(records) > MAX_BATCH:
            raise ToolError(f"Too many records ({len(records)}); max {MAX_BATCH}.")
        for values in records:
            if not isinstance(values, dict):
                raise ToolError("Each record must be an object of field values.")
            self._validate_values(tool, model, values)
            self._validate_fields(model, list(values.keys()))
        preview = {"model": model, "mode": "create",
                   "count": len(records), "sample": records[:5]}
        return self._create_pending("create_records", args, preview)

    def _run_write_records_batch(self, args):
        tool = self._tool_for("write")
        model = args.get("model")
        self._check_model(tool, model)
        updates = args.get("updates") or []
        if not isinstance(updates, list) or not updates:
            raise ToolError("'updates' must be a non-empty list.")
        if len(updates) > MAX_BATCH:
            raise ToolError(f"Too many updates ({len(updates)}); max {MAX_BATCH}.")
        ids = []
        for upd in updates:
            if not isinstance(upd, dict) or "id" not in upd or "values" not in upd:
                raise ToolError("Each update needs 'id' and 'values'.")
            self._validate_values(tool, model, upd["values"] or {})
            self._validate_fields(model, list((upd["values"] or {}).keys()))
            ids.append(int(upd["id"]))
        # Only ids within the agent's allowed scope may be touched.
        allowed = set(self.env[model].search(
            [("id", "in", ids)] + self._restriction(tool)).ids)
        bad = [i for i in ids if i not in allowed]
        if bad:
            raise ToolError(f"Records outside the allowed scope: {bad}")
        preview = {"model": model, "mode": "write",
                   "count": len(updates), "sample": updates[:5]}
        return self._create_pending("write_records_batch", args, preview)

    def _run_upsert_records(self, args):
        create_tool = self._tool_for("create")
        write_tool = self._tool_for("write")
        model = args.get("model")
        self._check_model(create_tool, model)
        key_fields = args.get("key_fields") or []
        records = args.get("records") or []
        if not key_fields:
            raise ToolError("'key_fields' is required for upsert.")
        if not isinstance(records, list) or not records:
            raise ToolError("'records' must be a non-empty list.")
        if len(records) > MAX_BATCH:
            raise ToolError(f"Too many records ({len(records)}); max {MAX_BATCH}.")
        self._validate_fields(model, key_fields)
        Model = self.env[model]
        restriction = self._restriction(write_tool)
        creates, updates = [], []
        for values in records:
            if not isinstance(values, dict):
                raise ToolError("Each record must be an object of field values.")
            self._validate_values(create_tool, model, values)
            self._validate_fields(model, list(values.keys()))
            domain = [(k, "=", values.get(k)) for k in key_fields] + restriction
            existing = Model.search(domain, limit=1)
            if existing:
                updates.append({"id": existing.id, "values": values})
            else:
                creates.append(values)
        # Store the resolved plan so confirmation executes deterministically.
        plan = dict(args, _creates=creates, _updates=updates)
        preview = {"model": model, "mode": "upsert",
                   "to_create": len(creates), "to_update": len(updates),
                   "count": len(records), "sample": records[:5]}
        return self._create_pending("upsert_records", plan, preview)

    # -- meta-tools ----------------------------------------------------
    # confirm_invocation / reject_invocation are server-side state
    # transitions. They DO NOT mutate the database directly (action_confirm
    # handles the actual ORM op). The handlers exist to (a) validate the
    # invocation belongs to this channel and (b) route the LLM's tool call
    # to action_confirm/action_reject which already does the bookkeeping
    # (state write, summary message, follow-up LLM turn).

    def _resolve_invocation(self, args, action):
        """Common validation + dispatch for confirm/reject meta-tools."""
        inv_id = args.get("invocation_id")
        if not isinstance(inv_id, int) or inv_id <= 0:
            raise ToolError("'invocation_id' must be a positive integer.")
        # Use sudo for the lookup so a non-member caller can still resolve
        # an invocation they have legitimate access to (channel-membership
        # check is enforced next); the action_* call then runs as the
        # invocation's user_id, not the LLM's user.
        inv = self.env["aih.tool.invocation"].sudo().browse(inv_id)
        if not inv.exists():
            raise ToolError(f"Invocation {inv_id} does not exist.")
        # Channel scope: an invocation may only be resolved via the channel
        # the LLM is currently chatting in. Prevents cross-channel escalation.
        if self.channel and inv.channel_id.id != self.channel.id:
            raise ToolError(
                f"Invocation {inv_id} belongs to a different channel.")
        if inv.state != "pending":
            raise ToolError(
                f"Invocation {inv_id} is not pending (state={inv.state}).")
        if action == "confirm":
            if not inv.action_confirm():
                inv.invalidate_recordset()
                raise ToolError(f"Action failed: {inv.error_message}")
        else:
            inv.action_reject(reason=args.get("reason") or "User rejected.")
        # Re-browse in the caller's env to read the post-action state.
        inv.invalidate_recordset()
        return {
            "status": "confirmed" if action == "confirm" else "rejected",
            "invocation_id": inv_id,
            "tool_name": inv.tool_name,
            "res_model": inv.res_model,
        }

    def _run_confirm_invocation(self, args):
        return self._resolve_invocation(args, "confirm")

    def _run_reject_invocation(self, args):
        return self._resolve_invocation(args, "reject")

    # -- call_action (generic escape hatch) -------------------------
    # Calls any public action_*/button_* method on a record. Used when
    # no specialized workflow tool exists. NOT intended for routine
    # flows — the LLM should prefer specialized tools (they have
    # state preconditions and friendly errors).

    def _run_call_action(self, args):
        # call_action changes state, so it needs the agent's write permission, stays inside that
        # permission's models / domain_restriction, accepts only public action_*/button_* methods,
        # and goes through the confirmation card like every other write.
        tool = self._tool_for("write")
        model_name = args.get("model")
        record_id = args.get("record_id")
        action_name = args.get("action_name")
        if not model_name or not isinstance(record_id, int) \
                or not action_name:
            raise ToolError(
                "'model' (str), 'record_id' (int) and 'action_name' (str) "
                "are all required.")
        self._check_model(tool, model_name)
        problem = action_name_problem(self.env[model_name], action_name)
        if problem:
            raise ToolError(problem)
        record = self.env[model_name].search(
            [("id", "=", record_id)] + self._restriction(tool))
        if not record:
            raise ToolError(
                f"{model_name} #{record_id} not found or outside this agent's scope.")
        preview = {"model": model_name, "record": record.display_name,
                   "action": action_name}
        return self._create_pending(
            "call_action",
            {"model": model_name, "record_id": record_id, "action_name": action_name},
            preview)

    # -- specialized tools -------------------------------------------
    # These give the LLM a friendlier schema (e.g. type='goods' instead
    # of Odoo's type='consu') and a small bit of lookup logic
    # (category by name, country by name, partner by name, product by
    # name). Internally they all create a pending invocation that the
    # user must confirm — the same flow as create_record. The pending
    # invocation stores the FULL Odoo args, so _action_resolve can
    # route by tool_name without needing the LLM-friendly mapping
    # logic at confirm time.

    def _lookup_partner(self, name, kind="partner"):
        """Find a res.partner by exact name (case-sensitive). Tries a
        fuzzy match as a fallback so 'Nguyễn Văn A' matches even if
        the LLM wrote 'Nguyen Van A'."""
        Partner = self.env["res.partner"]
        rec = Partner.search([("name", "=", name)], limit=1)
        if rec:
            return rec
        rec = Partner.search([("name", "ilike", name)], limit=1)
        if rec:
            return rec
        kind_label = "Vendor" if kind == "vendor" else "Customer"
        raise ToolError(
            f"{kind_label} '{name}' not found. Ask the user to spell it "
            f"or create the partner first via create_partner.")

    def _lookup_product(self, name):
        ProductTmpl = self.env["product.template"]
        rec = ProductTmpl.search([("name", "=", name)], limit=1)
        if rec:
            return rec
        rec = ProductTmpl.search([("name", "ilike", name)], limit=1)
        if rec:
            return rec
        raise ToolError(
            f"Product '{name}' not found. Ask the user to spell it or "
            f"create the product first via create_product.")

    def _run_create_product(self, args):
        """Map LLM-friendly product fields to Odoo 17 product.template,
        then queue a pending invocation."""
        name = (args.get("name") or "").strip()
        if not name:
            raise ToolError("'name' is required.")
        type_alias = (args.get("type") or "goods").lower()
        odoo_type = resolve_product_type(
            self.env, type_alias, bool(args.get("is_storable")))
        values = {
            "name": name,
            "type": odoo_type,
            "list_price": float(args.get("sale_price") or 0.0),
            "standard_price": float(args.get("cost") or 0.0),
            "sale_ok": bool(args.get("can_be_sold", True)),
            "purchase_ok": bool(args.get("can_be_purchased", True)),
        }
        if args.get("category"):
            categ = self.env["product.category"].search(
                [("name", "=ilike", args["category"])], limit=1)
            if not categ:
                raise ToolError(
                    f"Category '{args['category']}' not found. Either "
                    f"create it or omit the 'category' argument.")
            values["categ_id"] = categ.id
        odoo_args = {"model": "product.template", "values": values}
        return self._create_pending("create_product", odoo_args,
                                    preview={"model": "product.template",
                                             "values": values})

    def _run_create_partner(self, args):
        """Map LLM-friendly partner fields to res.partner, then queue."""
        name = (args.get("name") or "").strip()
        if not name:
            raise ToolError("'name' is required.")
        type_alias = (args.get("type") or "person").lower()
        is_company = type_alias == "company"
        values = {"name": name, "is_company": is_company}
        for f in ("email", "phone", "street", "city"):
            if args.get(f):
                values[f] = args[f]
        # Marking as customer/vendor: set the rank to a non-zero value
        # so list/kanban views show the partner in the right column.
        if args.get("is_customer"):
            values["customer_rank"] = 1
        if args.get("is_vendor"):
            values["supplier_rank"] = 1
        if args.get("country"):
            country = self.env["res.country"].search(
                [("name", "=ilike", args["country"])], limit=1)
            if not country:
                raise ToolError(
                    f"Country '{args['country']}' not found. Use the "
                    f"English name (e.g. 'Vietnam', 'United States').")
            values["country_id"] = country.id
        odoo_args = {"model": "res.partner", "values": values}
        return self._create_pending("create_partner", odoo_args,
                                    preview={"model": "res.partner",
                                             "values": values})

    def _build_order_lines(self, lines, qty_field="product_uom_qty"):
        """Resolve {product, quantity, price} lines to the Odoo
        (0, 0, {dict}) Command format used for sale.order.line /
        purchase.order.line.

        The ordered quantity is ``product_uom_qty`` on a sale line but
        ``product_qty`` on a purchase line (purchase computes
        product_uom_qty from it, so writing that one was lost)."""
        if not lines:
            raise ToolError("'lines' must contain at least one entry.")
        out = []
        for line in lines:
            if not isinstance(line, dict) or not line.get("product"):
                raise ToolError(
                    "Each line needs a 'product' name (string).")
            tmpl = self._lookup_product(line["product"])
            line_vals = {
                "product_id": tmpl.product_variant_id.id,
                qty_field: float(line.get("quantity") or 1.0),
            }
            if line.get("price") is not None:
                line_vals["price_unit"] = float(line["price"])
            out.append((0, 0, line_vals))
        return out

    def _run_create_sale_order(self, args):
        partner = self._lookup_partner(args.get("partner") or "",
                                       kind="customer")
        order_line = self._build_order_lines(args.get("lines") or [])
        values = {"partner_id": partner.id, "order_line": order_line}
        if args.get("notes"):
            values["note"] = args["notes"]
        odoo_args = {"model": "sale.order", "values": values}
        return self._create_pending("create_sale_order", odoo_args,
                                    preview={"model": "sale.order",
                                             "values": values})

    def _run_create_purchase_order(self, args):
        vendor = self._lookup_partner(args.get("vendor") or "",
                                      kind="vendor")
        order_line = self._build_order_lines(args.get("lines") or [], qty_field="product_qty")
        values = {"partner_id": vendor.id, "order_line": order_line}
        if args.get("notes"):
            values["notes"] = args["notes"]
        odoo_args = {"model": "purchase.order", "values": values}
        return self._create_pending("create_purchase_order", odoo_args,
                                    preview={"model": "purchase.order",
                                             "values": values})


def _jsonable(value):
    """Convert an ORM value to a JSON-serializable Python primitive."""
    if hasattr(value, "id"):  # recordset from groupby
        return value.display_name if value else False
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value
