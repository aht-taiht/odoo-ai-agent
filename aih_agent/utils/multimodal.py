"""Multimodal helpers — turn message image attachments into model-ready content.

Vision-capable models (gpt-4o, Claude, Gemini) accept images inline in the
user message. We normalise to the OpenAI "content block" shape; the Anthropic
adapter translates from there. Only images are handled (PDFs are a follow-up).
"""

import logging

from .document_extract import extract_text

_logger = logging.getLogger(__name__)

IMAGE_MIMETYPES = {
    "image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp",
}
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB per image (decoded)


def _image_block(att):
    """OpenAI-shape image_url block for one attachment, or None if unusable."""
    data = att.raw  # Odoo 20: a BinaryValue (raw content), `datas` is gone
    if not data:
        return None
    b64 = data.to_base64()
    mimetype = (att.mimetype or "").lower()
    return {"type": "image_url",
            "image_url": {"url": f"data:{mimetype};base64,{b64}"}}


def extract_image_blocks(message, max_images=MAX_IMAGES, max_bytes=MAX_IMAGE_BYTES):
    """Return OpenAI-shape ``image_url`` blocks for a message's image attachments.

    Non-image attachments and oversized images are skipped. Returns ``[]`` for a
    falsy message.
    """
    if not message:
        return []
    blocks = []
    for att in message.attachment_ids:
        if len(blocks) >= max_images:
            break
        mimetype = (att.mimetype or "").lower()
        if mimetype not in IMAGE_MIMETYPES:
            continue
        if att.file_size and att.file_size > max_bytes:
            _logger.info("Skipping oversized image attachment %s (%s bytes)",
                         att.name, att.file_size)
            continue
        block = _image_block(att)
        if block:
            blocks.append(block)
    return blocks


def extract_attachment_blocks(message, max_images=MAX_IMAGES,
                              max_bytes=MAX_IMAGE_BYTES):
    """All model-ready content blocks for a message's attachments.

    Images become vision ``image_url`` blocks (capped); every other supported
    document (PDF, Excel, Word, CSV, text) is extracted to a ``text`` block
    prefixed with its filename so the model knows the source.
    """
    if not message:
        return []
    blocks = []
    image_count = 0
    for att in message.attachment_ids:
        mimetype = (att.mimetype or "").lower()
        if mimetype in IMAGE_MIMETYPES:
            if image_count >= max_images:
                continue
            if att.file_size and att.file_size > max_bytes:
                _logger.info("Skipping oversized image %s (%s bytes)",
                             att.name, att.file_size)
                continue
            block = _image_block(att)
            if block:
                blocks.append(block)
                image_count += 1
        else:
            text = extract_text(att)
            if text:
                blocks.append({"type": "text",
                               "text": f"[File: {att.name}]\n{text}"})
    return blocks


def build_user_content(text, image_blocks):
    """Compose the user message content.

    Plain string when there are no images (keeps the common path simple);
    otherwise an OpenAI-shape block list with the text first.
    """
    if not image_blocks:
        return text or ""
    content = []
    if text:
        content.append({"type": "text", "text": text})
    content.extend(image_blocks)
    return content
