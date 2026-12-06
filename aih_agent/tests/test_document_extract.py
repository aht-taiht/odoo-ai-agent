import base64
import io

from odoo.tests.common import tagged

from .common import AIAgentCase
from odoo.addons.aih_agent.utils.document_extract import extract_text
from odoo.addons.aih_agent.utils.multimodal import extract_attachment_blocks


@tagged("aih_agent", "post_install", "-at_install")
class TestDocumentExtract(AIAgentCase):
    def _att(self, name, mimetype, raw):
        return self.env["ir.attachment"].create({
            "name": name, "mimetype": mimetype, "datas": base64.b64encode(raw)})

    def _message_with(self, attachments):
        return self.env["mail.message"].create({
            "model": "discuss.channel", "res_id": 1, "message_type": "comment",
            "attachment_ids": [(6, 0, attachments.ids)]})

    def test_extract_csv(self):
        att = self._att("d.csv", "text/csv", b"sp,sl\nban,2")
        text = extract_text(att)
        self.assertIn("ban | 2", text)

    def test_extract_xlsx(self):
        import openpyxl
        wb = openpyxl.Workbook(); ws = wb.active
        ws.append(["SP", "SL"]); ws.append(["Ban go", 3])
        buf = io.BytesIO(); wb.save(buf)
        att = self._att(
            "d.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            buf.getvalue())
        text = extract_text(att)
        self.assertIn("Ban go", text)
        self.assertIn("3", text)

    def test_extract_pdf_text_layer(self):
        from reportlab.pdfgen import canvas
        buf = io.BytesIO(); c = canvas.Canvas(buf)
        c.drawString(72, 700, "Hoa don ban hang"); c.showPage(); c.save()
        att = self._att("d.pdf", "application/pdf", buf.getvalue())
        self.assertIn("Hoa don", extract_text(att))

    def test_unsupported_returns_none(self):
        att = self._att("a.zip", "application/zip", b"PK\x03\x04")
        self.assertIsNone(extract_text(att))

    def test_corrupt_file_returns_notice_not_crash(self):
        att = self._att("bad.pdf", "application/pdf", b"not a pdf")
        text = extract_text(att)
        self.assertIsInstance(text, str)
        self.assertIn("bad.pdf", text)

    def test_attachment_blocks_mixes_image_and_document(self):
        img = self._att("photo.png", "image/png", b"PNGDATA")
        doc = self._att("d.csv", "text/csv", b"a,b\n1,2")
        msg = self._message_with(img + doc)
        blocks = extract_attachment_blocks(msg)
        types = [b["type"] for b in blocks]
        self.assertIn("image_url", types)
        self.assertTrue(any(b["type"] == "text" and "d.csv" in b["text"]
                            for b in blocks))
