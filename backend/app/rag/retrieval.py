"""Hybrid retrieval: dense + BM25 candidates fused with Reciprocal Rank Fusion (RRF).

One Qdrant Query API request does all of it: two prefetches (meaning-based
and keyword) and an RRF fusion on top. RRF uses ranks, not raw scores, so the
two very different score scales never need tuning against each other.

The release gate (retrieval eval) and the live chatbot use this same
function, so what is evaluated is exactly what is served.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from qdrant_client import AsyncQdrantClient, QdrantClient, models

from app.rag.vector_store import DENSE_VECTOR_NAME, SPARSE_VECTOR_NAME, qdrant_errors


@dataclass(frozen=True)
class RetrievedChunk:
    """A search hit: the fused score, its rank and the stored payload."""

    rank: int
    score: float
    chunk_id: str
    doc_id: str
    payload: dict[str, object] = field(default_factory=dict)
    # Cosine similarity between the query and this chunk's dense vector, when
    # the search asked for vectors. RRF scores only say "rank", not "how
    # relevant", so this is what the relevance threshold uses.
    dense_similarity: float | None = None


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Cosine of the angle between two vectors (0.0 when either is all zeros)."""
    norm = math.sqrt(sum(value * value for value in left)) * math.sqrt(sum(value * value for value in right))
    if not norm:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / norm


def _stored_dense_vector(point: models.ScoredPoint) -> list[float] | None:
    """The point's dense vector, if the search returned it."""
    vectors = point.vector if isinstance(point.vector, dict) else {}
    dense = vectors.get(DENSE_VECTOR_NAME)
    if not isinstance(dense, list):
        return None
    numbers = [float(value) for value in dense if isinstance(value, int | float)]
    return numbers if len(numbers) == len(dense) else None


def build_hybrid_prefetch(
    dense_vector: list[float], sparse_vector: models.SparseVector, prefetch_limit: int
) -> list[models.Prefetch]:
    """The two candidate searches that RRF fuses: dense and keyword."""
    return [
        models.Prefetch(query=dense_vector, using=DENSE_VECTOR_NAME, limit=prefetch_limit),
        models.Prefetch(query=sparse_vector, using=SPARSE_VECTOR_NAME, limit=prefetch_limit),
    ]


def to_retrieved_chunks(
    points: list[models.ScoredPoint], query_dense: list[float] | None = None
) -> list[RetrievedChunk]:
    """Convert Qdrant points into RetrievedChunk objects, ranked from 1.

    With ``query_dense`` and points that carry their dense vector, each hit
    also gets its cosine similarity to the query.
    """
    hits: list[RetrievedChunk] = []
    for rank, point in enumerate(points, start=1):
        payload = dict(point.payload or {})
        stored = _stored_dense_vector(point)
        similarity = cosine_similarity(query_dense, stored) if query_dense and stored else None
        hits.append(
            RetrievedChunk(
                rank=rank,
                score=point.score,
                chunk_id=str(payload.get("chunk_id", point.id)),
                doc_id=str(payload.get("doc_id", "")),
                payload=payload,
                dense_similarity=similarity,
            )
        )
    return hits


def hybrid_search(
    client: QdrantClient,
    collection: str,
    dense_vector: list[float],
    sparse_vector: models.SparseVector,
    limit: int,
    prefetch_limit: int,
) -> list[RetrievedChunk]:
    """Top ``limit`` chunks for one query from ``collection`` (an alias works too)."""
    with qdrant_errors(f"searching {collection}"):
        response = client.query_points(
            collection_name=collection,
            prefetch=build_hybrid_prefetch(dense_vector, sparse_vector, prefetch_limit),
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
        )
    return to_retrieved_chunks(response.points)


def unique_doc_ids(hits: list[RetrievedChunk]) -> list[str]:
    """Document ids in first-seen rank order (several chunks may share a document)."""
    seen: list[str] = []
    for hit in hits:
        if hit.doc_id and hit.doc_id not in seen:
            seen.append(hit.doc_id)
    return seen


async def hybrid_search_async(
    client: AsyncQdrantClient,
    collection: str,
    dense_vector: list[float],
    sparse_vector: models.SparseVector,
    limit: int,
    prefetch_limit: int,
) -> list[RetrievedChunk]:
    """The same hybrid query as ``hybrid_search`` for the live chat (async client).

    It also returns each hit's dense vector, so every hit carries its cosine
    similarity to the question (used for the relevance threshold).
    """
    with qdrant_errors(f"searching {collection}"):
        response = await client.query_points(
            collection_name=collection,
            prefetch=build_hybrid_prefetch(dense_vector, sparse_vector, prefetch_limit),
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
            with_vectors=[DENSE_VECTOR_NAME],
        )
    return to_retrieved_chunks(response.points, dense_vector)
