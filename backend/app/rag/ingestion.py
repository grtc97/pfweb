"""Build, check and release a new index version from the knowledge files.

Pipeline (``run_ingestion``):

1. Chunk the documents (``chunking.py``).
2. Compare with the live index: chunks whose id and content hash are unchanged
   reuse their stored vectors, so only new or edited text is embedded (paid).
   If nothing changed, stop: no new version, no cost. The scheduled daily run
   is therefore free, and its Qdrant read keeps the free cluster active.
3. Embed the changed chunks (OpenAI dense + local BM25 sparse).
4. Upload everything into a brand-new collection ``<alias>_v<N>``.
5. Retrieval eval gate on the new collection. Below the floors, the new
   collection is deleted and the live index stays as it was.
6. Switch the alias (atomic release) and prune old versions.

If the live index was built with different settings (embedding model,
dimensions, sparse model or schema), nothing is reused and every chunk is
re-embedded. If the Qdrant cluster was deleted, the same run rebuilds it from
Git. Nothing here touches the live index until step 6, so a failed run never
breaks the chatbot.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal

from qdrant_client import QdrantClient, models

from app.core.config import settings
from app.rag.chunking import Chunk, chunk_documents
from app.rag.documents import KnowledgeDocument
from app.rag.embeddings import DenseEncoder, SparseEncoder, estimate_embedding_cost_usd
from app.rag.evaluation import RetrievalCase, check_cases_match_documents, evaluate_retrieval
from app.rag.vector_store import (
    DENSE_VECTOR_NAME,
    SPARSE_VECTOR_NAME,
    IndexSpec,
    VectorStoreError,
    activate_collection,
    active_collection,
    create_index_collection,
    prune_old_versions,
    qdrant_errors,
)

logger = logging.getLogger("webpf")

UPLOAD_BATCH_SIZE = 64
SCROLL_PAGE_SIZE = 256

IngestionStatus = Literal["released", "up_to_date", "rejected", "dry_run"]


class IngestionError(RuntimeError):
    """The run could not finish (no content, bad eval cases, or an upload problem)."""


@dataclass(frozen=True)
class IngestionConfig:
    """Tunable knobs for one run (defaults come from settings)."""

    max_chars: int
    top_k: int
    prefetch_limit: int
    min_hit_rate: float
    min_mrr: float
    keep_versions: int

    @classmethod
    def from_settings(cls) -> IngestionConfig:
        """The configuration described by the current settings."""
        return cls(
            max_chars=settings.rag_chunk_max_chars,
            top_k=settings.rag_eval_top_k,
            prefetch_limit=settings.rag_prefetch_limit,
            min_hit_rate=settings.rag_eval_min_hit_rate,
            min_mrr=settings.rag_eval_min_mrr,
            keep_versions=settings.qdrant_keep_versions,
        )


@dataclass(frozen=True)
class StoredVectors:
    """Vectors already in the live index for one chunk, with the hash they were built from."""

    content_hash: str
    dense: list[float]
    sparse: models.SparseVector


@dataclass(frozen=True)
class IngestionReport:
    """What a run did, for logs, the CLI and the GitHub Actions summary."""

    status: IngestionStatus
    chunks: int
    to_embed: int
    reused: int
    live_collection: str | None
    new_collection: str | None = None
    embedding_tokens: int = 0
    evaluation: dict[str, object] = field(default_factory=dict)
    deleted_versions: tuple[str, ...] = ()

    def summary(self) -> dict[str, object]:
        """A JSON-friendly summary."""
        return {
            "status": self.status,
            "chunks": self.chunks,
            "embedded": self.to_embed,
            "reused": self.reused,
            "live_collection_before": self.live_collection,
            "new_collection": self.new_collection,
            "embedding_tokens": self.embedding_tokens,
            "estimated_embedding_cost_usd": round(estimate_embedding_cost_usd(self.embedding_tokens), 6),
            "evaluation": self.evaluation,
            "deleted_versions": list(self.deleted_versions),
        }


def _read_vectors(record: models.Record) -> tuple[list[float], models.SparseVector] | None:
    """Dense and sparse vectors of a stored point, or None if either is missing."""
    vectors = record.vector if isinstance(record.vector, dict) else {}
    dense, sparse = vectors.get(DENSE_VECTOR_NAME), vectors.get(SPARSE_VECTOR_NAME)
    if not isinstance(dense, list) or not isinstance(sparse, models.SparseVector):
        return None
    numbers = [float(value) for value in dense if isinstance(value, int | float)]
    return (numbers, sparse) if len(numbers) == len(dense) else None


def load_reusable_vectors(client: QdrantClient, spec: IndexSpec) -> dict[str, StoredVectors]:
    """Vectors from the live index, keyed by chunk id; empty when none can be reused.

    Nothing is reused when there is no live index yet, or when it was built
    with different settings than ``spec`` (its vectors would not be comparable).
    """
    live = active_collection(client, spec.alias)
    if live is None:
        return {}
    with qdrant_errors(f"reading collection {live}"):
        metadata = client.get_collection(live).config.metadata or {}
    if metadata != spec.metadata():
        logger.info("Live index %s was built with other settings; re-embedding every chunk", live)
        return {}
    stored: dict[str, StoredVectors] = {}
    offset: models.ExtendedPointId | None = None
    while True:
        with qdrant_errors(f"reading points of {live}"):
            records, offset = client.scroll(
                live,
                limit=SCROLL_PAGE_SIZE,
                offset=offset,
                with_payload=["chunk_id", "content_hash"],
                with_vectors=True,
            )
        for record in records:
            payload = record.payload or {}
            vectors = _read_vectors(record)
            chunk_id, content_hash = payload.get("chunk_id"), payload.get("content_hash")
            if vectors and isinstance(chunk_id, str) and isinstance(content_hash, str):
                stored[chunk_id] = StoredVectors(content_hash, *vectors)
        if offset is None:
            return stored


def chunks_to_embed(chunks: list[Chunk], stored: dict[str, StoredVectors]) -> list[Chunk]:
    """Chunks that are new or whose text changed since the live index was built."""
    return [
        chunk
        for chunk in chunks
        if chunk.chunk_id not in stored or stored[chunk.chunk_id].content_hash != chunk.content_hash
    ]


def is_up_to_date(chunks: list[Chunk], stored: dict[str, StoredVectors]) -> bool:
    """True when the live index already holds exactly these chunks, unchanged."""
    return bool(stored) and set(stored) == {chunk.chunk_id for chunk in chunks} and not chunks_to_embed(chunks, stored)


def build_points(
    chunks: list[Chunk],
    stored: dict[str, StoredVectors],
    new_dense: dict[str, list[float]],
    new_sparse: dict[str, models.SparseVector],
) -> list[models.PointStruct]:
    """One Qdrant point per chunk, with fresh vectors where embedded and stored ones otherwise."""
    points: list[models.PointStruct] = []
    for chunk in chunks:
        if chunk.chunk_id in new_dense:
            dense, sparse = new_dense[chunk.chunk_id], new_sparse[chunk.chunk_id]
        else:
            dense, sparse = stored[chunk.chunk_id].dense, stored[chunk.chunk_id].sparse
        points.append(
            models.PointStruct(
                id=chunk.point_id,
                vector={DENSE_VECTOR_NAME: dense, SPARSE_VECTOR_NAME: sparse},
                payload=chunk.payload(),
            )
        )
    return points


def upload_points(client: QdrantClient, collection: str, points: list[models.PointStruct]) -> None:
    """Upload in batches, then check the collection holds exactly ``len(points)`` points."""
    for start in range(0, len(points), UPLOAD_BATCH_SIZE):
        with qdrant_errors(f"uploading points to {collection}"):
            client.upsert(collection, points=points[start : start + UPLOAD_BATCH_SIZE], wait=True)
    with qdrant_errors(f"counting points in {collection}"):
        stored = client.count(collection, exact=True).count
    if stored != len(points):
        raise IngestionError(f"{collection} holds {stored} points, expected {len(points)}")


def _delete_collection(client: QdrantClient, collection: str) -> None:
    """Remove a rejected or half-built collection; failures are only logged."""
    try:
        with qdrant_errors(f"deleting collection {collection}"):
            client.delete_collection(collection)
    except VectorStoreError:
        logger.warning("Left collection %s behind; it will be pruned by a later run", collection)


def _embed(
    chunks: list[Chunk], dense: DenseEncoder, sparse: SparseEncoder
) -> tuple[dict[str, list[float]], dict[str, models.SparseVector]]:
    """Dense and sparse vectors for ``chunks``, keyed by chunk id."""
    if not chunks:
        return {}, {}
    texts = [chunk.embed_text for chunk in chunks]
    dense_vectors = dense.embed(texts)
    sparse_vectors = sparse.embed_documents(texts)
    ids = [chunk.chunk_id for chunk in chunks]
    return dict(zip(ids, dense_vectors, strict=True)), dict(zip(ids, sparse_vectors, strict=True))


def run_ingestion(
    client: QdrantClient,
    documents: list[KnowledgeDocument],
    cases: list[RetrievalCase],
    dense: DenseEncoder,
    sparse: SparseEncoder,
    spec: IndexSpec,
    config: IngestionConfig,
    *,
    force: bool = False,
    dry_run: bool = False,
) -> IngestionReport:
    """Run the whole pipeline (see the module docstring) and report what happened.

    ``force`` builds a new version even when nothing changed (e.g. to re-run
    the eval gate after editing eval cases). ``dry_run`` stops before any paid
    call or write and only reports what would be embedded.
    """
    chunks = chunk_documents(documents, config.max_chars)
    if not chunks:
        raise IngestionError("no knowledge documents to index")
    check_cases_match_documents(cases, {document.doc_id for document in documents})

    live = active_collection(client, spec.alias)
    stored = load_reusable_vectors(client, spec)
    pending = chunks_to_embed(chunks, stored)

    def report_as(status: IngestionStatus, **details: object) -> IngestionReport:
        return IngestionReport(
            status=status,
            chunks=len(chunks),
            to_embed=len(pending),
            reused=len(chunks) - len(pending),
            live_collection=live,
            **details,  # type: ignore[arg-type]
        )

    if not force and is_up_to_date(chunks, stored):
        logger.info("Index %s is up to date (%d chunks); nothing to do", live, len(chunks))
        return report_as("up_to_date")
    if dry_run:
        return report_as("dry_run")

    tokens_before = dense.tokens_used
    new_dense, new_sparse = _embed(pending, dense, sparse)
    points = build_points(chunks, stored, new_dense, new_sparse)

    collection = create_index_collection(client, spec)
    try:
        upload_points(client, collection, points)
        report = evaluate_retrieval(client, collection, cases, dense, sparse, config.top_k, config.prefetch_limit)
    except Exception:
        _delete_collection(client, collection)
        raise
    tokens = dense.tokens_used - tokens_before

    if not report.passes(config.min_hit_rate, config.min_mrr):
        logger.error(
            "New index %s failed the retrieval gate (hit rate %.3f < %.2f or MRR %.3f < %.2f); not released",
            collection,
            report.hit_rate,
            config.min_hit_rate,
            report.mrr,
            config.min_mrr,
        )
        _delete_collection(client, collection)
        return report_as("rejected", new_collection=collection, embedding_tokens=tokens, evaluation=report.summary())

    activate_collection(client, spec.alias, collection)
    deleted = prune_old_versions(client, spec.alias, config.keep_versions)
    logger.info("Released index %s (%d chunks, %d embedded)", collection, len(chunks), len(pending))
    return report_as(
        "released",
        new_collection=collection,
        embedding_tokens=tokens,
        evaluation=report.summary(),
        deleted_versions=tuple(deleted),
    )
