import re

from odoo.tools import html2plaintext


def estimate_tokens(text):
    return max(1, len(text or "") // 4)


def html_to_text(html):
    """Convert HTML to plain text, stripping all markup including markdown-style formatting."""
    if not html:
        return ""
    text = html2plaintext(html)
    # html2plaintext emits *bold* and _italic_ — strip those markers
    text = re.sub(r'\*([^*]+)\*', r'\1', text)
    text = re.sub(r'_([^_]+)_', r'\1', text)
    return text


def build_payload(system_prompt, summary, history, replay=None):
    """Compose the OpenAI messages array.

    history: list of {role, content} (content already plain text).
    replay:  list of provider messages restoring assistant(tool_calls)->tool(result)
             chains for the current turn (built by chat_engine).
    """
    payload = [{"role": "system", "content": system_prompt or "You are a helpful assistant."}]
    if summary:
        payload.append({"role": "system",
                        "content": "Conversation summary so far:\n" + summary})
    payload.extend(history)
    if replay:
        payload.extend(replay)
    return payload


def total_tokens(payload):
    def _text(content):
        if isinstance(content, list):
            return " ".join(
                p.get("text", "") if isinstance(p, dict) else str(p)
                for p in content)
        return str(content or "")
    return sum(estimate_tokens(_text(m.get("content"))) for m in payload)
