import json
import logging
import time
from datetime import datetime, timezone

import markdown as md
import markupsafe

from odoo import _
from odoo.tools.mail import html_sanitize

from . import usage_log
from .multimodal import build_user_content, extract_attachment_blocks
from .provider_adapter import get_adapter
from .system_prompt import build_system_prompt
from .tool_executor import ToolExecutor, ToolError
from .tool_schema import build_tool_schemas
from .token_utils import build_payload, html_to_text, total_tokens

_logger = logging.getLogger(__name__)


def _emit_token_update(channel, used):
    """Publish real-time token gauge update over the Discuss bus."""
    channel.env["bus.bus"]._sendone(
        channel, "aih_agent/token_update",
        # channel_id: a gauge shows its own channel, not every update the
        # user's session receives.
        {"channel_id": channel.id, "used": used,
         "max": channel.sudo().aih_max_context_tokens or 0})


def _markdown_to_html(text):
    raw = md.markdown(text or "", extensions=["fenced_code", "tables"])
    return html_sanitize(raw)


def _history(channel):
    """Plain-text user/assistant turns after the compaction watermark."""
    watermark = channel.aih_compaction_watermark_id.id or 0
    msgs = channel.message_ids.filtered(
        lambda m: m.id > watermark and m.message_type in ("comment", "notification")
        and (m.body or "").strip())
    out = []
    for m in msgs.sorted("id"):
        role = "assistant" if m.author_id == channel.aih_agent_id.partner_id else "user"
        out.append({"role": role, "content": html_to_text(m.body)})
    return out


def _post_error(channel, agent):
    """Post a friendly failure notice as the agent (user message already saved)."""
    return channel.message_post(
        body=markupsafe.Markup(
            "<p><em>Sorry, I couldn't complete that request right now. "
            "Please try again.</em></p>"),
        author_id=agent.partner_id.id, message_type="comment",
        subtype_xmlid="mail.mt_comment")


def run_turn(channel, user_text, message=None):
    """Run one full agent turn. channel is sudo-capable; runs as channel's user.

    ``message`` is the user's just-posted mail.message; its image attachments
    are sent to the model inline (vision). Any provider/network failure is
    caught and surfaced as a friendly agent message so the user's message is
    preserved (design §5).
    """
    _logger.info("run_turn START channel=%s user=%s", channel.id, user_text[:60])
    agent = channel.aih_agent_id
    user = channel.env.user
    executor = ToolExecutor(agent, user, channel=channel)
    tools = build_tool_schemas(agent)

    system_prompt = build_system_prompt(channel.env, agent, channel=channel)
    base = build_payload(system_prompt, channel.aih_context_summary,
                         _history(channel))
    attachment_blocks = extract_attachment_blocks(message)
    base.append({"role": "user",
                 "content": build_user_content(user_text, attachment_blocks)})

    max_calls = int(channel.env["ir.config_parameter"].sudo().get_param(
        "aih_agent.max_tool_calls", 10))
    replay = []
    usage_total = 0
    pending_invocations = []

    # -- usage logging bookkeeping --
    started = time.monotonic()
    rounds = 0
    tool_names = []
    last_usage = {}
    last_messages = base

    def _log(status, error=None):
        usage = last_usage or {"total_tokens": usage_total}
        duration_ms = int((time.monotonic() - started) * 1000)
        # 1) JSONL file — full (sanitized) prompt for debugging / external tools.
        usage_log.log_turn(channel.env, {
            "ts": datetime.now(timezone.utc).isoformat(),
            "channel_id": channel.id,
            "agent_id": agent.id,
            "agent": agent.name,
            "provider": agent.provider_id.name,
            "provider_type": agent.provider_id.provider_type,
            "model": agent.model,
            "status": status,
            "rounds": rounds,
            "tool_calls": tool_names,
            "usage": usage,
            "duration_ms": duration_ms,
            "user_text": (user_text or "")[:2000],
            "has_attachments": bool(attachment_blocks),
            "prompt": usage_log.sanitize_prompt(last_messages),
            "error": error,
        })
        # 2) DB row — structured metrics for the usage dashboard (best-effort).
        try:
            channel.env["aih.usage.log"].log_turn({
                "agent_id": agent.id,
                "provider_id": agent.provider_id.id,
                "provider_type": agent.provider_id.provider_type,
                "model": agent.model,
                "user_id": user.id,
                "channel_id": channel.id,
                "status": status,
                "rounds": rounds,
                "prompt_tokens": usage.get("prompt_tokens") or 0,
                "completion_tokens": usage.get("completion_tokens") or 0,
                "total_tokens": usage.get("total_tokens") or usage_total or 0,
                "duration_ms": duration_ms,
                "has_attachments": bool(attachment_blocks),
            })
        except Exception as exc:  # noqa: BLE001 — logging must not break a turn
            _logger.warning("Usage DB log failed: %s", exc)

    try:
        adapter = get_adapter(agent.provider_id)
        _logger.info("run_turn adapter=%s model=%s tools=%d",
                     type(adapter).__name__, agent.model, len(tools))
        for _call in range(max_calls + 1):  # not `_`: that is the translation function
            rounds += 1
            last_messages = base + replay
            res = adapter.chat(messages=last_messages, model=agent.model,
                               tools=tools or None,
                               temperature=agent.temperature or None,
                               max_tokens=agent.max_output_tokens or None)
            # Providers return cumulative totals; last value = full turn cost
            last_usage = res.usage or last_usage
            usage_total = res.usage.get("total_tokens") or usage_total
            if not res.tool_calls:
                _logger.info("run_turn LLM reply: %d chars, %d tool calls",
                             len(res.content), len(res.tool_calls))
                html = _markdown_to_html(res.content)
                # Embed one placeholder per pending invocation. The
                # data-oe-model + data-oe-id attributes survive
                # html_sanitize (they are in the whitelist at
                # odoo/tools/mail.py:69-85) and are read by the JS
                # patch_message.js to mount the AiInvocationCard.
                # We intentionally do NOT post a separate "card" mail.message
                # — that would add noise and race with the JS patch install.
                for inv in pending_invocations:
                    # CRITICAL: wrap in markupsafe.Markup so the < and >
                    # are NOT auto-escaped when concatenated to the Markup
                    # returned by _markdown_to_html. Without this, the
                    # placeholder becomes literal text in the rendered
                    # message and the JS patch_message.js can't find it.
                    # The text inside is what shows where no card is mounted
                    # (mail notifications, a reply made only of cards): an
                    # empty <div> made Discuss show "This message has been
                    # removed". The JS patch empties it before mounting.
                    html += markupsafe.Markup(
                        '<div data-oe-model="aih.tool.invocation" data-oe-id="%s">%s</div>'
                    ) % (inv.id, _("Awaiting your confirmation: %s", inv.tool_name))
                msg = channel.message_post(
                    body=html, author_id=agent.partner_id.id,
                    message_type="comment", subtype_xmlid="mail.mt_comment")
                for inv in pending_invocations:
                    inv.message_id = msg.id
                if usage_total is not None:
                    channel.aih_total_tokens = usage_total
                    _emit_token_update(channel, usage_total)
                _log("ok")
                return msg
            # execute every tool call in this round
            replay.append({"role": "assistant", "content": None,
                           "tool_calls": res.tool_calls})
            for call in res.tool_calls:
                name = call["function"]["name"]
                tool_names.append(name)
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                try:
                    result = executor.run(name, args)
                    if isinstance(result, dict) and result.get("status") == "pending":
                        # Write tool: executor already created a pending invocation row.
                        # Reuse it (set call_id for replay) — do NOT create a second row.
                        inv_id = result.get("invocation_id")
                        inv = channel.env["aih.tool.invocation"].sudo().browse(inv_id)
                        if inv.exists():
                            inv.write({"call_id": call.get("id")})
                        else:
                            # Fallback: executor row disappeared — create a new pending one.
                            inv = channel.env["aih.tool.invocation"].sudo().create({
                                "channel_id": channel.id, "call_id": call.get("id"),
                                "tool_name": name, "res_model": args.get("model"),
                                "arguments": args, "result": result, "state": "pending",
                                "error_message": False, "user_id": user.id})
                        pending_invocations.append(inv)
                        replay.append({"role": "tool", "tool_call_id": call.get("id"),
                                       "content": json.dumps(result, default=str)})
                        continue
                    state, err = "done", False
                except ToolError as exc:
                    result, state, err = {"error": str(exc)}, "error", str(exc)
                inv = channel.env["aih.tool.invocation"].sudo().create({
                    "channel_id": channel.id, "call_id": call.get("id"),
                    "tool_name": name, "res_model": args.get("model"),
                    "arguments": args, "result": result, "state": state,
                    "error_message": err, "user_id": user.id})
                if state == "pending":
                    # Only write-tool pending invocations drive the card
                    # placeholder + the message_id linkage on the assistant's
                    # final reply. Read invocations are audit-only.
                    pending_invocations.append(inv)
                replay.append({"role": "tool", "tool_call_id": call.get("id"),
                               "content": json.dumps(result, default=str)})
    except Exception as exc:  # noqa: BLE001 — provider/network/timeout
        # Log type + repr; the api_key never appears in exc text.
        _logger.warning("AI turn failed: %s: %r", type(exc).__name__, exc)
        _log("error", error=type(exc).__name__)
        return _post_error(channel, agent)

    # tool-call budget exhausted
    _log("tool_limit")
    msg = channel.message_post(
        body=markupsafe.Markup(
            "<p><em>Reached the tool-call limit for this turn.</em></p>"),
        author_id=agent.partner_id.id, message_type="comment",
        subtype_xmlid="mail.mt_comment")
    return msg


COMPACTION_PROMPT = (
    "Summarize the following conversation into a concise memory that preserves "
    "facts, decisions, names and numbers. Output plain text only.\n\n")


def compact_channel(channel):
    """Summarize messages up to (count - keep_recent) into aih_context_summary."""
    agent = channel.aih_agent_id
    keep = max(0, agent.keep_recent_messages)
    msgs = channel.message_ids.filtered(
        lambda m: m.message_type in ("comment", "notification") and (m.body or "").strip()
    ).sorted("id")
    if len(msgs) <= keep:
        return False
    to_summarize = msgs[:len(msgs) - keep] if keep else msgs
    convo = "\n".join(
        ("AGENT: " if m.author_id == agent.partner_id else "USER: ")
        + html_to_text(m.body) for m in to_summarize)
    adapter = get_adapter(agent.provider_id)
    prior = (channel.aih_context_summary + "\n\n") if channel.aih_context_summary else ""
    res = adapter.chat(
        messages=[{"role": "user", "content": COMPACTION_PROMPT + prior + convo}],
        model=agent.model, max_tokens=agent.max_output_tokens or None)
    channel.aih_context_summary = res.content
    channel.aih_compaction_watermark_id = to_summarize[-1].id
    new_total = total_tokens(build_payload(
        build_system_prompt(channel.env, agent),
        channel.aih_context_summary, _history(channel)))
    channel.aih_total_tokens = new_total
    _emit_token_update(channel, new_total)
    return True


def clear_channel(channel):
    channel.env["aih.tool.invocation"].sudo().search(
        [("channel_id", "=", channel.id)]).unlink()
    channel.message_ids.filtered(
        lambda m: m.message_type in ("comment", "notification")).unlink()
    channel.write({
        "aih_context_summary": False,
        "aih_compaction_watermark_id": False,
        "aih_total_tokens": 0,
    })
    return True


def _maybe_autocompact(channel):
    agent = channel.aih_agent_id
    if not agent.max_context_tokens:
        return False
    if channel.aih_total_tokens > agent.auto_compact_threshold * agent.max_context_tokens:
        return compact_channel(channel)
    return False
