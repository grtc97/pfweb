"""Dense (OpenAI) and sparse (BM25) encoders behind small interfaces.

The ingestion pipeline and the retrieval eval only depend on the two
protocols below, so tests swap in fake encoders and run offline, and a
different provider can be dropped in without touching the pipeline.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from openai import OpenAI, OpenAIError
from qdrant_client import models

from app.core.config import settings

if TYPE_CHECKING:
    from fastembed import SparseTextEmbedding

logger = logging.getLogger("webpf")

# Texts per embeddings request: well under OpenAI's per-request input limits.
DENSE_BATCH_SIZE = 96
# Illustrative list price for text-embedding-3-small (USD per 1M tokens); check current pricing.
EMBEDDING_PRICE_PER_MILLION_TOKENS_USD = 0.02
# The only file English BM25 needs: the stop-word list from Hugging Face "Qdrant/bm25" (Apache-2.0).
BM25_MODEL = "Qdrant/bm25"
BM25_FILES_DIR = Path(__file__).parent / "bm25_files"


class EmbeddingError(RuntimeError):
    """An embedding call failed or returned something unusable."""


class EmbeddingNotConfiguredError(EmbeddingError):
    """OPENAI_API_KEY is not set, so dense embeddings can't be made."""


class DenseEncoder(Protocol):
    """Turns texts into dense vectors and counts the tokens it was billed for."""

    tokens_used: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in order."""
        ...


class SparseEncoder(Protocol):
    """Turns texts into sparse keyword vectors (documents and queries are weighted differently)."""

    def embed_documents(self, texts: Sequence[str]) -> list[models.SparseVector]:
        """One sparse vector per document text, in order."""
        ...

    def embed_query(self, text: str) -> models.SparseVector:
        """The sparse vector for one search query."""
        ...


def estimate_embedding_cost_usd(tokens: int) -> float:
    """Approximate USD cost of ``tokens`` embedding tokens at the illustrative list price."""
    return tokens * EMBEDDING_PRICE_PER_MILLION_TOKENS_USD / 1_000_000


def batched(items: Sequence[str], size: int) -> list[Sequence[str]]:
    """Split ``items`` into consecutive batches of at most ``size``."""
    if size < 1:
        raise ValueError("size must be at least 1")
    return [items[start : start + size] for start in range(0, len(items), size)]


@dataclass
class OpenAIDenseEncoder:
    """Dense vectors from the OpenAI embeddings API, shortened to ``dimensions``."""

    client: OpenAI
    model: str
    dimensions: int
    batch_size: int = DENSE_BATCH_SIZE
    tokens_used: int = field(default=0, init=False)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed ``texts`` in batches; raises EmbeddingError on any API or shape problem."""
        vectors: list[list[float]] = []
        for batch in batched(texts, self.batch_size):
            vectors.extend(self._embed_batch(batch))
        return vectors

    def _embed_batch(self, batch: Sequence[str]) -> list[list[float]]:
        """One embeddings request, checked for count and vector size."""
        try:
            response = self.client.embeddings.create(model=self.model, input=list(batch), dimensions=self.dimensions)
        except OpenAIError as exc:
            logger.error("OpenAI embeddings request failed: %s", exc)
            raise EmbeddingError(f"embedding request failed: {exc}") from exc
        self.tokens_used += response.usage.total_tokens if response.usage else 0
        ordered = sorted(response.data, key=lambda item: item.index)
        if len(ordered) != len(batch):
            raise EmbeddingError(f"asked for {len(batch)} embeddings, got {len(ordered)}")
        vectors = [list(item.embedding) for item in ordered]
        if any(len(vector) != self.dimensions for vector in vectors):
            raise EmbeddingError(f"expected {self.dimensions}-dimension vectors from {self.model}")
        return vectors


def openai_dense_encoder_from_settings() -> OpenAIDenseEncoder:
    """A dense encoder using OPENAI_API_KEY, EMBEDDING_MODEL and EMBEDDING_DIMENSIONS."""
    if not settings.openai_api_key:
        raise EmbeddingNotConfiguredError("OPENAI_API_KEY is not configured")
    client = OpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.openai_timeout_seconds,
        max_retries=settings.openai_max_retries,
    )
    return OpenAIDenseEncoder(client=client, model=settings.embedding_model, dimensions=settings.embedding_dimensions)


class FastEmbedSparseEncoder:
    """BM25 keyword vectors computed locally with FastEmbed (no API, no cost).

    Nothing is ever downloaded: BM25 uses the stop-word list in ``bm25_files``,
    and any other model must already be in ``cache_dir`` or loading fails.
    """

    def __init__(self, model_name: str, cache_dir: str = "") -> None:
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._model: SparseTextEmbedding | None = None

    def _load(self) -> SparseTextEmbedding:
        """Load the model on first use, so importing this module stays cheap."""
        if self._model is None:
            try:
                from fastembed import SparseTextEmbedding

                self._model = SparseTextEmbedding(
                    self.model_name,
                    cache_dir=self.cache_dir or None,
                    local_files_only=True,
                    specific_model_path=self._bundled_files(),
                )
            except Exception as exc:  # missing files and model-name problems all surface here
                logger.error("Could not load sparse model %s: %s", self.model_name, exc)
                raise EmbeddingError(f"could not load sparse model {self.model_name}: {exc}") from exc
        return self._model

    def _bundled_files(self) -> str | None:
        """Folder with this model's files in the repository, or None if they aren't bundled."""
        if self.model_name != BM25_MODEL:
            return None
        if not (BM25_FILES_DIR / "english.txt").is_file():  # FastEmbed would silently skip stop-word removal
            raise FileNotFoundError(f"BM25 stop-word list not found in {BM25_FILES_DIR}")
        return str(BM25_FILES_DIR)

    def embed_documents(self, texts: Sequence[str]) -> list[models.SparseVector]:
        """BM25 term weights for each document."""
        return [_to_sparse_vector(item) for item in self._load().embed(list(texts))]

    def embed_query(self, text: str) -> models.SparseVector:
        """Query terms for BM25 (each term weighted 1; Qdrant applies IDF)."""
        return _to_sparse_vector(next(iter(self._load().query_embed(text))))


def _to_sparse_vector(embedding: object) -> models.SparseVector:
    """Convert a FastEmbed SparseEmbedding (numpy arrays) to a Qdrant SparseVector."""
    indices = embedding.indices.tolist()  # type: ignore[attr-defined]
    values = embedding.values.tolist()  # type: ignore[attr-defined]
    return models.SparseVector(indices=indices, values=values)


def sparse_encoder_from_settings() -> FastEmbedSparseEncoder:
    """A BM25 encoder using SPARSE_MODEL and FASTEMBED_CACHE_DIR."""
    return FastEmbedSparseEncoder(settings.sparse_model, settings.fastembed_cache_dir)
