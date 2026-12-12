import json
import logging
from dataclasses import dataclass, field

import requests

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list = field(default_factory=list)
    usage: dict = field(default_factory=dict)


class ProviderAdapter:
    def __init__(self, provider):
        self.provider = provider
        # Odoo 17 has no env._(): its _() takes the language from the caller's ``self.env``.
        self.env = provider.env
        self.base_url = (provider.api_base_url or "").rstrip("/")
        self.timeout = provider.timeout or 120

    def chat(self, messages, model, tools=None, temperature=None,
             max_tokens=None, stream_cb=None):
        raise NotImplementedError

    def embed(self, texts, model):
        """Return one embedding vector (list of floats) per input text."""
        raise NotImplementedError

    def test_connection(self):
        raise NotImplementedError

    @staticmethod
    def estimate_tokens(text):
        return max(1, len(text or "") // 4)


class OpenAIAdapter(ProviderAdapter):
    def __init__(self, provider):
        super().__init__(provider)
        self._api_key = provider.sudo().api_key or ""

    def _headers(self):
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    def chat(self, messages, model, tools=None, temperature=None,
             max_tokens=None, stream_cb=None):
        # stream_cb reserved for Phase 3 streaming; ignored in Phase 1
        body = {"model": model, "messages": messages}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if temperature is not None:
            body["temperature"] = temperature
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        data = self._post("/chat/completions", body)
        msg = (data.get("choices") or [{}])[0].get("message", {}) or {}
        # Some reasoning models (e.g. MiMo) return the answer in
        # `reasoning_content` with an empty `content` field.
        content = msg.get("content") or msg.get("reasoning_content") or ""
        return ChatResult(
            content=content,
            tool_calls=msg.get("tool_calls") or [],
            usage=data.get("usage") or {},
        )

    def embed(self, texts, model):
        data = self._post("/embeddings", {"model": model, "input": list(texts)})
        return [row["embedding"] for row in data.get("data", [])]

    def test_connection(self):
        try:
            r = requests.get(f"{self.base_url}/models",
                             headers=self._headers(), timeout=self.timeout)
            if r.status_code < 400:
                return True
        except Exception:
            _logger.debug("GET /models probe failed, trying completion fallback")
        # Fallback: minimal completion
        self._post("/chat/completions", {
            "model": self.provider.default_model or "gpt-4o-mini",
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 1,
        })
        return True

    def _post(self, endpoint, body):
        try:
            r = requests.post(
                f"{self.base_url}{endpoint}",
                headers=self._headers(),
                data=json.dumps(body),
                timeout=self.timeout,
            )
            r.raise_for_status()
            return r.json()
        except requests.HTTPError as exc:
            try:
                body_preview = json.dumps(exc.response.json())[:300]
            except Exception:  # noqa: BLE001
                body_preview = (exc.response.text or "")[:300]
            _logger.warning(
                "AI provider HTTPError: %s %s — body: %s",
                exc.response.status_code, exc.response.reason, body_preview)
            raise UserError(_(
                "AI provider request failed (HTTP %s). Check the provider URL, "
                "key and model.", exc.response.status_code))
        except Exception as exc:  # noqa: BLE001
            _logger.warning("AI provider request failed: %s", type(exc).__name__)
            raise UserError(_(
                "AI provider request failed (%s). Check the provider URL, "
                "key and model.", type(exc).__name__))


class AnthropicAdapter(ProviderAdapter):
    """Phase 3 — Anthropic Messages API (POST {base}/v1/messages).

    Translates between the OpenAI-shape the rest of the module uses
    (system as messages[0], tools as
    ``{"type":"function","function":{name,description,parameters}}``)
    and Anthropic's flat
    (``system`` body field, tools as ``{name,description,input_schema}``,
    ``tool_use`` blocks inside ``content``).

    Response: ``content: [{type:"text",text}, {type:"tool_use",id,name,input}]``
    — we fold text blocks into ``ChatResult.content`` (joined) and
    tool_use blocks into the OpenAI-shape
    ``[{id, type:"function", function:{name, arguments:json_str}}]``
    so the existing chat_engine loop needs zero changes.
    """

    ANTHROPIC_VERSION = "2023-06-01"

    def __init__(self, provider):
        super().__init__(provider)
        self._api_key = provider.sudo().api_key or ""

    def _headers(self):
        return {
            "x-api-key": self._api_key,
            "anthropic-version": self.ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

    def _split_system(self, messages):
        """Pull the leading OpenAI-shape system message into a top-level
        ``system`` string. Returns (system, rest)."""
        system = ""
        rest = []
        for m in messages or []:
            if m.get("role") == "system" and not system:
                system = m.get("content") or ""
            else:
                rest.append(m)
        return system, rest

    def _convert_messages(self, messages):
        """Translate the OpenAI-shape replay used by chat_engine into
        Anthropic's flat content-block shape:

        - ``{"role": "assistant", "content": None, "tool_calls": [...]}``
          → ``{"role": "assistant",
               "content": [{"type": "tool_use", "id", "name", "input"}]}``
        - ``{"role": "tool", "tool_call_id": ..., "content": "..."}``
          → ``{"role": "user",
               "content": [{"type": "tool_result",
                            "tool_use_id": <tool_call_id>,
                            "content": <content as text>}]}``

        Plain user/assistant messages pass through unchanged (text content
        may be a string or a list of ``{"type": "text", "text": ...}``
        blocks — Anthropic accepts both).
        """
        out = []
        for m in messages or []:
            role = m.get("role")
            if role == "assistant" and m.get("tool_calls"):
                content = []
                if m.get("content"):
                    content.append({"type": "text", "text": m["content"]})
                for call in m["tool_calls"]:
                    fn = call.get("function", {})
                    try:
                        input_data = json.loads(fn.get("arguments") or "{}")
                    except (TypeError, json.JSONDecodeError):
                        input_data = {}
                    content.append({
                        "type": "tool_use",
                        "id": call.get("id", ""),
                        "name": fn.get("name", ""),
                        "input": input_data,
                    })
                out.append({"role": "assistant", "content": content})
            elif role == "tool":
                out.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": m.get("tool_call_id", ""),
                        "content": m.get("content", ""),
                    }],
                })
            elif isinstance(m.get("content"), list):
                # Multimodal user message: translate OpenAI image_url blocks
                # into Anthropic image blocks (text blocks pass through).
                out.append({**m, "content": [
                    self._convert_content_block(b) for b in m["content"]]})
            else:
                out.append(m)
        return out

    def _convert_content_block(self, block):
        """OpenAI {type:image_url, image_url:{url:'data:<mime>;base64,<data>'}}
        → Anthropic {type:image, source:{type:base64, media_type, data}}."""
        if block.get("type") == "image_url":
            url = (block.get("image_url") or {}).get("url", "")
            if url.startswith("data:"):
                header, _, data = url.partition(",")
                media_type = header[5:].split(";")[0] or "image/png"
                return {"type": "image", "source": {
                    "type": "base64", "media_type": media_type, "data": data}}
        return block

    def _convert_tools(self, tools):
        """OpenAI {type:function, function:{name,description,parameters}}
        → Anthropic {name,description,input_schema}."""
        out = []
        for t in tools or []:
            fn = t.get("function", {}) if t.get("type") == "function" else t
            out.append({
                "name": fn.get("name"),
                "description": fn.get("description", ""),
                "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
            })
        return out

    def _convert_response(self, data):
        """Anthropic response → ChatResult in OpenAI shape."""
        content_text = []
        tool_calls = []
        for block in data.get("content", []):
            btype = block.get("type")
            if btype == "text":
                content_text.append(block.get("text", ""))
            elif btype == "tool_use":
                tool_calls.append({
                    "id": block.get("id", ""),
                    "type": "function",
                    "function": {
                        "name": block.get("name", ""),
                        "arguments": json.dumps(block.get("input") or {}),
                    },
                })
        # OpenAI-shape usage keeps chat_engine.key_utils.total_tokens happy.
        usage_in = data.get("usage", {}).get("input_tokens", 0)
        usage_out = data.get("usage", {}).get("output_tokens", 0)
        return ChatResult(
            content="".join(content_text),
            tool_calls=tool_calls,
            usage={
                "prompt_tokens": usage_in,
                "completion_tokens": usage_out,
                "total_tokens": usage_in + usage_out,
            },
        )

    def chat(self, messages, model, tools=None, temperature=None,
             max_tokens=None, stream_cb=None):
        system, convo = self._split_system(messages)
        body = {"model": model, "messages": self._convert_messages(convo)}
        if system:
            body["system"] = system
        ant_tools = self._convert_tools(tools)
        if ant_tools:
            body["tools"] = ant_tools
        # Anthropic requires max_tokens — fall back to a safe default if unset.
        body["max_tokens"] = int(max_tokens) if max_tokens else 1024
        if temperature is not None:
            body["temperature"] = temperature
        data = self._post("/v1/messages", body)
        return self._convert_response(data)

    def embed(self, texts, model):
        # Anthropic has no embeddings API — point the embedding provider at an
        # OpenAI-compatible endpoint (OpenAI, Gemini, a local server, …).
        raise UserError(_(
            "Anthropic has no embeddings API. Configure an OpenAI-compatible "
            "provider for embeddings."))

    def test_connection(self):
        # Anthropic doesn't expose GET /models on every server. Probe the
        # messages endpoint with a 1-token ping instead.
        self._post("/v1/messages", {
            "model": self.provider.default_model or "claude-3-5-sonnet",
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 1,
        })
        return True

    def _post(self, endpoint, body):
        try:
            r = requests.post(
                f"{self.base_url}{endpoint}",
                headers=self._headers(),
                data=json.dumps(body),
                timeout=self.timeout,
            )
            r.raise_for_status()
            return r.json()
        except requests.HTTPError as exc:
            try:
                body_preview = json.dumps(exc.response.json())[:300]
            except Exception:  # noqa: BLE001
                body_preview = (exc.response.text or "")[:300]
            _logger.warning(
                "AI provider HTTPError: %s %s — body: %s",
                exc.response.status_code, exc.response.reason, body_preview)
            raise UserError(_(
                "AI provider request failed (HTTP %s). Check the provider URL, "
                "key and model.", exc.response.status_code))
        except Exception as exc:  # noqa: BLE001
            _logger.warning("AI provider request failed: %s", type(exc).__name__)
            raise UserError(_(
                "AI provider request failed (%s). Check the provider URL, "
                "key and model.", type(exc).__name__))


ADAPTERS = {
    "openai": OpenAIAdapter,
    "anthropic": AnthropicAdapter,
}


def get_adapter(provider):
    cls = ADAPTERS.get(provider.provider_type)
    if not cls:
        context = provider.env.context  # noqa: F841 — Odoo 17's _() reads the language from it
        raise UserError(_("Unsupported provider type: %s", provider.provider_type))
    return cls(provider)
