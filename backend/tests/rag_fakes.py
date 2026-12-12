"""Offline stand-ins for the RAG encoders and small document builders, shared by the RAG tests.

The fake encoders hash words into vectors, so texts that share words end up
close: good enough to test retrieval and ingestion without any API call.
"""

from __future__ import annotations

import math
import re
import zlib
from collections import Counter
from collections.abc import Sequence

from qdrant_client import models

from app.rag.documents import KnowledgeDocument
from app.rag.vector_store import IndexSpec

DIMENSIONS = 16
SPEC = IndexSpec(alias="portfolio", embedding_model="fake-dense", embedding_dimensions=DIMENSIONS, sparse_model="fake")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _bucket(word: str, size: int) -> int:
    return zlib.crc32(word.encode("utf-8")) % size


class FakeDenseEncoder:
    """Hashed bag-of-words vectors; counts one 'token' per word and records every call."""

    def __init__(self, dimensions: int = DIMENSIONS) -> None:
        self.dimensions = dimensions
        self.tokens_used = 0
        self.calls: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        vectors = []
        for text in texts:
            words = _words(text)
            self.tokens_used += len(words)
            vector = [0.0] * self.dimensions
            for word in words:
                vector[_bucket(word, self.dimensions)] += 1.0
            norm = math.sqrt(sum(value * value for value in vector)) or 1.0
            vectors.append([value / norm for value in vector])
        return vectors


class FakeSparseEncoder:
    """Word-count sparse vectors (documents) and unit weights (queries)."""

    def __init__(self) -> None:
        self.document_calls = 0

    def embed_documents(self, texts: Sequence[str]) -> list[models.SparseVector]:
        self.document_calls += 1
        return [self._vector(Counter(_words(text))) for text in texts]

    def embed_query(self, text: str) -> models.SparseVector:
        return self._vector(Counter(set(_words(text))))

    @staticmethod
    def _vector(counts: Counter[str]) -> models.SparseVector:
        merged: Counter[int] = Counter()
        for word, count in counts.items():
            merged[_bucket(word, 100_000)] += count
        indices = sorted(merged)
        return models.SparseVector(indices=indices, values=[float(merged[index]) for index in indices])


def make_document(doc_id: str, body: str, section: str = "Projects", order: int = 10) -> KnowledgeDocument:
    """A KnowledgeDocument with sensible defaults for tests."""
    return KnowledgeDocument(
        doc_id=doc_id,
        doc_type="project",
        section=section,
        title=doc_id.replace("-", " ").title(),
        body=body,
        source_path=f"{doc_id}.md",
        url=f"/projects#{doc_id}",
        order=order,
        updated="2026-12-12",
    )


DOCUMENTS = [
    make_document("wakau", "Wakau recommendation system for short videos, deployed on AWS.", order=1),
    make_document("finance-bot", "Finance chatbot with WACC and loan amortisation calculators.", order=2),
    make_document("portfolio", "Portfolio website built with React, TypeScript and FastAPI.", order=3),
]
