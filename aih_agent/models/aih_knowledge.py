import base64
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..utils.document_extract import extract_text
from ..utils.knowledge import chunk_text, cosine_top_k
from ..utils.provider_adapter import get_adapter

_logger = logging.getLogger(__name__)


class AihKnowledgeDocument(models.Model):
    """A file in the AI knowledge base. Indexing extracts text, splits it into
    overlapping chunks and stores an embedding per chunk for semantic search."""

    _name = "aih.knowledge.document"
    _description = "AI Knowledge Document"
    _order = "name"

    name = fields.Char(required=True)
    attachment_id = fields.Many2one("ir.attachment", ondelete="cascade")
    file = fields.Binary(string="File")
    filename = fields.Char()
    active = fields.Boolean(default=True)
    state = fields.Selection(
        [("draft", "Draft"), ("indexed", "Indexed"), ("error", "Error")],
        default="draft", index=True)
    chunk_ids = fields.One2many("aih.knowledge.chunk", "document_id")
    chunk_count = fields.Integer(compute="_compute_chunk_count", store=True)
    error_message = fields.Char()

    @api.depends("chunk_ids")
    def _compute_chunk_count(self):
        for rec in self:
            rec.chunk_count = len(rec.chunk_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            # A direct file upload becomes the backing attachment.
            if vals.get("file") and not vals.get("attachment_id"):
                att = self.env["ir.attachment"].create({
                    "name": vals.get("filename") or vals.get("name") or "knowledge",
                    # Odoo 20: no `datas`; `raw` accepts what a Binary field
                    # receives (the web client's {filename, content} dict, a
                    # base64 string or a BinaryValue).
                    "raw": vals["file"],
                    "res_model": "aih.knowledge.document",
                })
                vals["attachment_id"] = att.id
            vals.pop("file", None)
        return super().create(vals_list)

    # -- embedding provider ---------------------------------------------

    @api.model
    def _embedding_provider(self):
        icp = self.env["ir.config_parameter"].sudo()
        pid = icp.get_int("aih_agent.embedding_provider_id")
        Provider = self.env["aih.provider"].sudo()
        provider = Provider.browse(pid) if pid else Provider.search(
            [("provider_type", "=", "openai")], limit=1)
        if not provider or not provider.exists():
            raise UserError(
                "No embedding provider configured. Set "
                "aih_agent.embedding_provider_id or add an OpenAI-compatible provider.")
        model = (icp.get_str("aih_agent.embedding_model")
                 or provider.embedding_model or "text-embedding-3-small")
        return provider, model

    def _embed(self, texts):
        provider, model = self._embedding_provider()
        return get_adapter(provider).embed(texts, model)

    # -- text extraction ------------------------------------------------

    def _extract_text(self):
        self.ensure_one()
        att = self.attachment_id
        if not att:
            return ""
        text = extract_text(att)
        if text and not text.startswith("[Không đọc được"):
            return text
        # Fall back to Odoo's own indexed content (attachment_indexation).
        return att.index_content or text or ""

    # -- indexing -------------------------------------------------------

    def action_index(self):
        Chunk = self.env["aih.knowledge.chunk"]
        for doc in self:
            try:
                doc.chunk_ids.unlink()
                text = doc._extract_text()
                chunks = chunk_text(text)
                if not chunks:
                    raise UserError("No extractable text found in the file.")
                vectors = doc._embed(chunks)
                if len(vectors) != len(chunks):
                    raise UserError("Embedding count does not match chunk count.")
                for seq, (content, vector) in enumerate(zip(chunks, vectors)):
                    Chunk.create({"document_id": doc.id, "seq": seq,
                                  "content": content, "embedding": vector})
                doc.write({"state": "indexed", "error_message": False})
            except Exception as exc:  # noqa: BLE001
                doc.write({"state": "error", "error_message": str(exc)[:240]})
                _logger.warning("Knowledge index failed for %s: %s", doc.name, exc)
                raise
        return True

    # -- retrieval ------------------------------------------------------

    @api.model
    def search_knowledge(self, query, k=5):
        """Return the top-k knowledge chunks most similar to ``query``."""
        if not query:
            return []
        provider, model = self._embedding_provider()
        qvec = get_adapter(provider).embed([query], model)[0]
        chunks = self.env["aih.knowledge.chunk"].sudo().search([
            ("document_id.active", "=", True),
            ("document_id.state", "=", "indexed")])
        items = [(c.id, c.embedding) for c in chunks if c.embedding]
        if not items:
            return []
        top = cosine_top_k(qvec, items, min(int(k or 5), 20))
        Chunk = self.env["aih.knowledge.chunk"].sudo()
        out = []
        for cid, score in top:
            chunk = Chunk.browse(cid)
            out.append({"document": chunk.document_id.name,
                        "content": chunk.content,
                        "score": round(score, 4)})
        return out


class AihKnowledgeChunk(models.Model):
    _name = "aih.knowledge.chunk"
    _description = "AI Knowledge Chunk"
    _order = "document_id, seq"

    document_id = fields.Many2one("aih.knowledge.document", required=True,
                                  ondelete="cascade", index=True)
    seq = fields.Integer()
    content = fields.Text()
    embedding = fields.Json()
