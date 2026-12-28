"""Live retrieval for the chat: question -> numbered sources, within a time budget.

Steps for each question that reaches the model:

1. Rewrite it into a standalone query, only if it looks like a follow-up.
2. Embed the query once (OpenAI dense) and compute its BM25 terms (local).
3. One hybrid Qdrant query on the live alias (dense + BM25, RRF fusion).
4. Relevance check: if even the best chunk is far from the question, the
   chat answers "not in the portfolio" without calling the chat model.

Outcomes: ``ok`` (sources found), ``low_relevance`` (abstain), or
``unavailable`` (not configured, timed out, or Qdrant/OpenAI failed). On
``unavailable`` the chat falls back to the full knowledge text, so a vector
store outage never takes the chatbot down.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from openai import AsyncOpenAI, OpenAIError
from qdrant_client import AsyncQdrantClient

from app.core.config import settings
from app.core.tracing import DISABLED_TRACE, Span
from app.rag.embeddings import EmbeddingError, SparseEncoder, sparse_encoder_from_settings
from app.rag.query_rewrite import HistoryMessage, RewriteResult, looks_like_follow_up, rewrite_query
from app.rag.retrieval import RetrievedChunk, hybrid_search_async
from app.rag.vector_store import VectorStoreError

logger = logging.getLogger("webpf")

RetrievalStatus = Literal["ok", "low_relevance", "unavailable"]
# The live collection behind the alias changes only on a release; look it up at most once a minute.
INDEX_VERSION_CACHE_SECONDS = 60


class QueryEncoder(Protocol):
    """Embeds one search query (async) and counts the tokens it was billed for."""

    tokens_used: int

    async def embed_query(self, text: str) -> list[float]:
        """The dense vector for ``text``."""
        ...


@dataclass
class OpenAIQueryEncoder:
    """Dense query vectors from the OpenAI embeddings API (same model and size as the index)."""

    client: AsyncOpenAI
    model: str
    dimensions: int
    tokens_used: int = field(default=0, init=False)

    async def embed_query(self, text: str) -> list[float]:
        """Embed one query; raises EmbeddingError on API or shape problems."""
        try:
            response = await self.client.embeddings.create(model=self.model, input=[text], dimensions=self.dimensions)
        except OpenAIError as exc:
            raise EmbeddingError(f"query embedding failed: {exc}") from exc
        self.tokens_used += response.usage.total_tokens if response.usage else 0
        if not response.data or len(response.data[0].embedding) != self.dimensions:
            raise EmbeddingError(f"expected one {self.dimensions}-dimension query vector")
        return list(response.data[0].embedding)


@dataclass(frozen=True)
class Source:
    """One numbered source given to the model and shown to the visitor."""

    number: int
    doc_id: str
    chunk_id: str
    title: str
    section: str
    url: str
    header: str
    text: str

    def public(self) -> dict[str, object]:
        """What the browser receives (no chunk text: the answer already uses it)."""
        return {"number": self.number, "title": self.title, "section": self.section, "url": self.url}


@dataclass(frozen=True)
class RetrievalOutcome:
    """What retrieval produced, plus the numbers worth logging."""

    status: RetrievalStatus
    sources: tuple[Source, ...] = ()
    query: str = ""
    rewrite: str = "original"
    relevance: float | None = None
    latency_ms: int = 0
    rewrite_tokens: int = 0
    reason: str = ""
    # The collection the alias pointed at (e.g. "portfolio_v3"), when known.
    index_version: str | None = None

    def log_fields(self) -> dict[str, object]:
        """Structured log fields (no question text)."""
        return {
            "retrieval_status": self.status,
            "retrieval_rewrite": self.rewrite,
            "retrieval_relevance": None if self.relevance is None else round(self.relevance, 3),
            "retrieval_latency_ms": self.latency_ms,
            "retrieval_docs": [source.doc_id for source in self.sources],
            "retrieval_reason": self.reason,
            "index_version": self.index_version,
        }


@dataclass(frozen=True)
class RetrieverConfig:
    """Tunable knobs for live retrieval (defaults come from settings)."""

    alias: str
    context_chunks: int
    prefetch_limit: int
    min_relevance: float
    timeout_seconds: float
    rewrite_model: str
    rewrite_timeout_seconds: float

    @classmethod
    def from_settings(cls) -> RetrieverConfig:
        """The configuration described by the current settings."""
        return cls(
            alias=settings.qdrant_collection_alias,
            context_chunks=settings.rag_context_chunks,
            prefetch_limit=settings.rag_prefetch_limit,
            min_relevance=settings.rag_min_relevance,
            timeout_seconds=settings.rag_timeout_seconds,
            rewrite_model=settings.rag_rewrite_model,
            rewrite_timeout_seconds=settings.rag_rewrite_timeout_seconds,
        )


def to_sources(hits: list[RetrievedChunk]) -> tuple[Source, ...]:
    """Number the hits 1..n as sources, in rank order."""
    return tuple(
        Source(
            number=number,
            doc_id=hit.doc_id,
            chunk_id=hit.chunk_id,
            title=str(hit.payload.get("title", "")),
            section=str(hit.payload.get("section", "")),
            url=str(hit.payload.get("url", "")),
            header=str(hit.payload.get("header", "")),
            text=str(hit.payload.get("text", "")),
        )
        for number, hit in enumerate(hits, start=1)
    )


def best_relevance(hits: list[RetrievedChunk]) -> float | None:
    """Highest dense similarity among the hits (None when none was measured)."""
    scores = [hit.dense_similarity for hit in hits if hit.dense_similarity is not None]
    return max(scores) if scores else None


class Retriever:
    """Turns a question into sources using the live index; never raises for service failures."""

    def __init__(
        self,
        qdrant: AsyncQdrantClient,
        chat_client: AsyncOpenAI,
        dense: QueryEncoder,
        sparse: SparseEncoder,
        config: RetrieverConfig,
    ) -> None:
        self.qdrant = qdrant
        self.chat_client = chat_client
        self.dense = dense
        self.sparse = sparse
        self.config = config
        self._index_version: tuple[float, str | None] | None = None

    async def retrieve(
        self, message: str, history: Sequence[HistoryMessage], trace: Span = DISABLED_TRACE
    ) -> RetrievalOutcome:
        """Sources for ``message``; ``unavailable`` (never an exception) when a service fails.

        Each step is recorded as a child span of ``trace`` (no-op when tracing is off).
        """
        started = time.perf_counter()
        rewrite = await self._rewrite(message, history, trace)
        try:
            hits = await asyncio.wait_for(self._search(rewrite.query, trace), timeout=self.config.timeout_seconds)
        except TimeoutError:
            return self._finish(started, rewrite, "unavailable", reason="timeout")
        except (EmbeddingError, VectorStoreError) as exc:
            logger.warning("Retrieval failed; falling back to the full content: %s", exc)
            return self._finish(started, rewrite, "unavailable", reason=type(exc).__name__)
        relevance = best_relevance(hits)
        version = await self.index_version()
        if not hits or (relevance is not None and relevance < self.config.min_relevance):
            return self._finish(started, rewrite, "low_relevance", relevance=relevance, index_version=version)
        return self._finish(
            started, rewrite, "ok", sources=to_sources(hits), relevance=relevance, index_version=version
        )

    async def _rewrite(self, message: str, history: Sequence[HistoryMessage], trace: Span) -> RewriteResult:
        """Rewrite follow-ups (traced as a generation); other questions pass through untouched."""
        if not history or not looks_like_follow_up(message):
            return RewriteResult(message, "original")
        with trace.step("rewrite-query", "generation", model=self.config.rewrite_model, input=message) as span:
            rewrite = await rewrite_query(
                self.chat_client, self.config.rewrite_model, message, history, self.config.rewrite_timeout_seconds
            )
            span.update(
                output=rewrite.query,
                usage_details={"total": rewrite.tokens} if rewrite.tokens else None,
                metadata={"method": rewrite.method},
                level="WARNING" if rewrite.method == "heuristic" else None,
            )
        return rewrite

    async def _search(self, query: str, trace: Span = DISABLED_TRACE) -> list[RetrievedChunk]:
        """Embed the query (dense + sparse) and run the hybrid search on the live alias."""
        tokens_before = self.dense.tokens_used
        with trace.step("embed-query", "embedding", model=getattr(self.dense, "model", None), input=query) as span:
            dense_vector = await self.dense.embed_query(query)
            sparse_vector = await asyncio.to_thread(self.sparse.embed_query, query)
            span.update(usage_details={"input": self.dense.tokens_used - tokens_before})
        with trace.step("hybrid-search", "retriever", input=query, metadata={"alias": self.config.alias}) as span:
            hits = await hybrid_search_async(
                self.qdrant,
                self.config.alias,
                dense_vector,
                sparse_vector,
                self.config.context_chunks,
                self.config.prefetch_limit,
            )
            span.update(
                output=[
                    {
                        "rank": hit.rank,
                        "doc_id": hit.doc_id,
                        "chunk_id": hit.chunk_id,
                        "rrf_score": round(hit.score, 4),
                        "similarity": None if hit.dense_similarity is None else round(hit.dense_similarity, 4),
                    }
                    for hit in hits
                ],
                metadata={"best_similarity": best_relevance(hits), "min_relevance": self.config.min_relevance},
            )
        return hits

    async def index_version(self) -> str | None:
        """The collection behind the alias (e.g. ``portfolio_v3``), cached for a minute; None if unknown."""
        now = time.monotonic()
        if self._index_version is not None and now - self._index_version[0] < INDEX_VERSION_CACHE_SECONDS:
            return self._index_version[1]
        try:
            aliases = await asyncio.wait_for(self.qdrant.get_aliases(), timeout=self.config.timeout_seconds)
            version = next(
                (item.collection_name for item in aliases.aliases if item.alias_name == self.config.alias), None
            )
        except Exception:  # unknown version is fine: it's for logs and traces only
            version = None
        self._index_version = (now, version)
        return version

    def _finish(
        self,
        started: float,
        rewrite: RewriteResult,
        status: RetrievalStatus,
        *,
        sources: tuple[Source, ...] = (),
        relevance: float | None = None,
        reason: str = "",
        index_version: str | None = None,
    ) -> RetrievalOutcome:
        """Build the outcome and log it once."""
        outcome = RetrievalOutcome(
            status=status,
            sources=sources,
            query=rewrite.query,
            rewrite=rewrite.method,
            relevance=relevance,
            latency_ms=round((time.perf_counter() - started) * 1000),
            rewrite_tokens=rewrite.tokens,
            reason=reason,
            index_version=index_version,
        )
        logger.info("Retrieval finished", extra=outcome.log_fields())
        return outcome

    def warm_up(self) -> None:
        """Load the BM25 model now, so the first question doesn't wait for it."""
        try:
            self.sparse.embed_query("warm up")
        except EmbeddingError:
            logger.warning("Could not load the BM25 model at startup; it will retry on the first question")

    async def index_ready(self) -> bool:
        """True when the live alias exists and holds at least one chunk."""
        try:
            result = await asyncio.wait_for(
                self.qdrant.count(self.config.alias, exact=False), timeout=self.config.timeout_seconds
            )
        except Exception:  # unreachable, unauthorised, missing alias or timeout: all mean "not ready"
            return False
        return result.count > 0


_retriever: Retriever | None = None


def build_retriever_from_settings() -> Retriever:
    """A Retriever wired to Qdrant Cloud and OpenAI from the current settings."""
    if not settings.qdrant_url:
        raise VectorStoreError("QDRANT_URL is not set")
    qdrant = AsyncQdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key or None,
        timeout=settings.qdrant_timeout_seconds,
        check_compatibility=False,
    )
    openai_client = AsyncOpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.rag_timeout_seconds,
        max_retries=0,  # the retrieval time budget has no room for retries; the full-text fallback covers failures
    )
    dense = OpenAIQueryEncoder(openai_client, settings.embedding_model, settings.embedding_dimensions)
    return Retriever(qdrant, openai_client, dense, sparse_encoder_from_settings(), RetrieverConfig.from_settings())


def get_retriever() -> Retriever | None:
    """The shared Retriever, or None when the vector store is not configured."""
    global _retriever
    if _retriever is None:
        try:
            _retriever = build_retriever_from_settings()
        except VectorStoreError:
            return None
    return _retriever


def reset_retriever(retriever: Retriever | None = None) -> None:
    """Replace the shared Retriever (tests, or after a settings change)."""
    global _retriever
    _retriever = retriever
