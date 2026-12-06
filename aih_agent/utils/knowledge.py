"""Pure helpers for the knowledge base: text chunking + cosine retrieval.

No Odoo imports — unit-testable standalone. Embeddings are stored as plain
float lists (JSON) and ranked in Python with cosine similarity, so the feature
needs no pgvector extension. For very large corpora, swap cosine_top_k for a
pgvector query without touching callers.
"""

import math

DEFAULT_CHUNK_SIZE = 1000
DEFAULT_OVERLAP = 150


def chunk_text(text, size=DEFAULT_CHUNK_SIZE, overlap=DEFAULT_OVERLAP):
    """Split text into overlapping character windows.

    Overlap keeps context across boundaries so a fact split mid-sentence is
    still retrievable. Returns ``[]`` for blank text and one chunk for short.
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    step = max(1, size - overlap)
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += step
    return chunks


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def cosine_top_k(query_vec, items, k=5):
    """Rank ``items`` (list of ``(key, vector)``) by cosine similarity to
    ``query_vec`` and return the top ``k`` as ``(key, score)`` descending."""
    scored = [(key, _cosine(query_vec, vec)) for key, vec in items]
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored[:k]
