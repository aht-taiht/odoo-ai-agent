"""Append-only JSONL usage log — one line per agent turn.

Records which model/provider handled a turn and how many tokens it cost, for
statistics and cost optimisation. Writes are best-effort: a logging failure is
swallowed so it never breaks a chat turn. Image base64 is redacted and text is
truncated so the file stays small and PII-light.

Path: ``ir.config_parameter`` ``aih_agent.usage_log_path`` (defaults to
``<data_dir>/ai_agent_usage.jsonl``). Toggle with ``aih_agent.usage_log_enabled``.
"""

import json
import logging
import os
import threading

_logger = logging.getLogger(__name__)
_lock = threading.Lock()

DEFAULT_FILENAME = "ai_agent_usage.jsonl"
PARAM_PATH = "aih_agent.usage_log_path"
PARAM_ENABLED = "aih_agent.usage_log_enabled"
MAX_TEXT = 2000


def sanitize_prompt(messages, max_text=MAX_TEXT):
    """Redact image base64 and truncate text so the prompt is loggable.

    Keeps role + (truncated) text and tool-call names; replaces image blocks
    with a small placeholder so the log never embeds megabytes of base64.
    """
    out = []
    for m in messages or []:
        content = m.get("content")
        if isinstance(content, list):
            parts = []
            for block in content:
                if block.get("type") == "image_url":
                    parts.append({"type": "image", "note": "[image omitted]"})
                else:
                    parts.append({"type": "text",
                                  "text": (block.get("text") or "")[:max_text]})
            item = {"role": m.get("role"), "content": parts}
        else:
            text = content if isinstance(content, str) else (
                "" if content is None else str(content))
            item = {"role": m.get("role"), "content": text[:max_text]}
        if m.get("tool_calls"):
            item["tool_calls"] = [
                c.get("function", {}).get("name") for c in m["tool_calls"]]
        out.append(item)
    return out


def write_record(path, record):
    """Append one JSON line. Pure I/O (used directly by tests)."""
    line = json.dumps(record, ensure_ascii=False, default=str)
    with _lock:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def is_enabled(env):
    # get_str returns the stored string; "or" keeps 19's "empty means default".
    val = env["ir.config_parameter"].sudo().get_str(PARAM_ENABLED) or "1"
    return str(val).lower() not in ("0", "false", "")


def resolve_path(env):
    path = env["ir.config_parameter"].sudo().get_str(PARAM_PATH)
    if path:
        return path
    from odoo.tools import config
    return os.path.join(config["data_dir"], DEFAULT_FILENAME)


def log_turn(env, record):
    """Best-effort append of a turn record. Never raises."""
    try:
        if not is_enabled(env):
            return
        write_record(resolve_path(env), record)
    except Exception as exc:  # noqa: BLE001 — logging must not break a turn
        _logger.warning("Usage log write failed: %s", exc)
