import base64

from odoo.tests.common import tagged

from .common import AIAgentCase
from odoo.addons.aih_agent.utils.multimodal import (
    build_user_content,
    extract_image_blocks,
)


@tagged("aih_agent", "post_install", "-at_install")
class TestMultimodal(AIAgentCase):
    def _img(self, mimetype="image/png", name="invoice.png", raw=b"PNGDATA"):
        return self.env["ir.attachment"].create({
            "name": name, "mimetype": mimetype, "datas": base64.b64encode(raw)})

    def _message_with(self, attachments):
        return self.env["mail.message"].create({
            "model": "discuss.channel", "res_id": 1, "message_type": "comment",
            "attachment_ids": [(6, 0, attachments.ids)]})

    def test_extracts_image_as_data_url(self):
        msg = self._message_with(self._img())
        blocks = extract_image_blocks(msg)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["type"], "image_url")
        self.assertTrue(
            blocks[0]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_skips_non_image(self):
        att = self.env["ir.attachment"].create({
            "name": "note.txt", "mimetype": "text/plain",
            "datas": base64.b64encode(b"hello")})
        self.assertEqual(extract_image_blocks(self._message_with(att)), [])

    def test_caps_number_of_images(self):
        atts = self.env["ir.attachment"]
        for i in range(6):
            atts |= self._img(name=f"i{i}.png")
        self.assertLessEqual(len(extract_image_blocks(self._message_with(atts),
                                                      max_images=4)), 4)

    def test_none_message_returns_empty(self):
        self.assertEqual(extract_image_blocks(None), [])

    def test_build_user_content_plain_text_when_no_images(self):
        self.assertEqual(build_user_content("hi", []), "hi")

    def test_build_user_content_multimodal_with_images(self):
        block = {"type": "image_url",
                 "image_url": {"url": "data:image/png;base64,QQ=="}}
        content = build_user_content("read this", [block])
        self.assertIsInstance(content, list)
        self.assertEqual(content[0], {"type": "text", "text": "read this"})
        self.assertIn(block, content)
