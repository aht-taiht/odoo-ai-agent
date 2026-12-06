import json
import unittest
from unittest.mock import patch, MagicMock
from odoo.tests.common import tagged
from .common import AIAgentCase
from odoo.addons.aih_agent.utils.provider_adapter import (
    AnthropicAdapter, get_adapter, ChatResult)


@tagged("aih_agent", "post_install", "-at_install")
class TestProviderAdapter(AIAgentCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.Provider is None:
            raise unittest.SkipTest("aih.provider not installed")

    def _provider(self):
        return self.Provider.create({
            "name": "P", "api_base_url": "https://x/v1", "api_key": "sk",
            "provider_type": "openai",
        })

    def _fake_response(self, payload):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = payload
        resp.raise_for_status.return_value = None
        return resp

    def test_chat_returns_content(self):
        adapter = get_adapter(self._provider())
        payload = {
            "choices": [{"message": {"role": "assistant", "content": "hi"}}],
            "usage": {"total_tokens": 12},
        }
        with patch("odoo.addons.aih_agent.utils.provider_adapter.requests.post",
                   return_value=self._fake_response(payload)) as post:
            res = adapter.chat(messages=[{"role": "user", "content": "yo"}],
                               model="gpt-4o")
        self.assertIsInstance(res, ChatResult)
        self.assertEqual(res.content, "hi")
        self.assertEqual(res.usage["total_tokens"], 12)
        # endpoint + auth header correct
        self.assertEqual(post.call_args.args[0], "https://x/v1/chat/completions")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer sk")

    def test_chat_returns_tool_calls(self):
        adapter = get_adapter(self._provider())
        payload = {"choices": [{"message": {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function",
                            "function": {"name": "search_count",
                                         "arguments": '{"model":"res.partner"}'}}],
        }}], "usage": {}}
        with patch("odoo.addons.aih_agent.utils.provider_adapter.requests.post",
                   return_value=self._fake_response(payload)):
            res = adapter.chat(messages=[], model="gpt-4o", tools=[{"x": 1}])
        self.assertEqual(len(res.tool_calls), 1)
        self.assertEqual(res.tool_calls[0]["function"]["name"], "search_count")

    def test_openai_passes_multimodal_content(self):
        adapter = get_adapter(self._provider())
        content = [
            {"type": "text", "text": "đọc hóa đơn"},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64,QQ=="}},
        ]
        payload = {"choices": [{"message": {"role": "assistant", "content": "ok"}}],
                   "usage": {}}
        with patch("odoo.addons.aih_agent.utils.provider_adapter.requests.post",
                   return_value=self._fake_response(payload)) as post:
            adapter.chat(messages=[{"role": "user", "content": content}],
                         model="gpt-4o")
        sent = json.loads(post.call_args.kwargs["data"])
        self.assertEqual(sent["messages"][0]["content"], content)

    def test_anthropic_converts_image_url_to_image_block(self):
        provider = self.Provider.create({
            "name": "C", "api_base_url": "https://api.anthropic.com",
            "api_key": "sk", "provider_type": "anthropic"})
        adapter = AnthropicAdapter(provider)
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "hi"},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64,QQ=="}},
        ]}]
        out = adapter._convert_messages(messages)
        imgs = [b for b in out[0]["content"] if b.get("type") == "image"]
        self.assertEqual(len(imgs), 1)
        self.assertEqual(imgs[0]["source"], {
            "type": "base64", "media_type": "image/png", "data": "QQ=="})

    def test_embed_posts_and_parses(self):
        adapter = get_adapter(self._provider())
        payload = {"data": [{"embedding": [0.1, 0.2]}, {"embedding": [0.3, 0.4]}]}
        with patch("odoo.addons.aih_agent.utils.provider_adapter.requests.post",
                   return_value=self._fake_response(payload)) as post:
            vecs = adapter.embed(["a", "b"], model="text-embedding-3-small")
        self.assertEqual(vecs, [[0.1, 0.2], [0.3, 0.4]])
        self.assertEqual(post.call_args.args[0], "https://x/v1/embeddings")

    def test_error_does_not_leak_key(self):
        from odoo.exceptions import UserError
        adapter = get_adapter(self._provider())
        with patch("odoo.addons.aih_agent.utils.provider_adapter.requests.post",
                   side_effect=Exception("boom sk-secret")):
            with self.assertRaises(UserError) as e:
                adapter.chat(messages=[], model="gpt-4o")
        self.assertNotIn("sk", str(e.exception))
