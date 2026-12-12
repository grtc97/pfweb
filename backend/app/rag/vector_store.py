"""Qdrant setup: versioned index collections behind one alias.

Every index build goes into a new collection ``<alias>_v<N>``. The chatbot
always reads through the alias, so a release is one atomic alias switch and a
rollback is switching it back. Each collection holds two named vectors per chunk:

- ``dense``: OpenAI embedding (cosine distance) for meaning-based search.
- ``bm25``: sparse keyword vector with server-side IDF, for exact terms such as
  names, employers and tools.

Hybrid retrieval queries both and fuses the results with RRF. Failures from
Qdrant are raised as VectorStoreError (with a log line), except in
``get_store_status``, which never raises so health checks stay cheap and safe.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import httpx
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from app.core.config import settings

logger = logging.getLogger("webpf")

DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "bm25"
# Payload fields filtered on at query time get a keyword index.
KEYWORD_PAYLOAD_FIELDS = ("doc_id", "type")
# Bump when the collection layout changes, so old indexes can be told apart.
SCHEMA_VERSION = 1

# Errors the client raises for an unreachable server, a rejected request or
# (in local mode, used by tests) a bad operation.
_QDRANT_ERRORS: tuple[type[Exception], ...] = (
    UnexpectedResponse,
    ResponseHandlingException,
    httpx.HTTPError,
    OSError,
    ValueError,
)


class VectorStoreError(RuntimeError):
    """A Qdrant operation failed (unreachable, unauthorised or rejected)."""


class VectorStoreNotConfiguredError(VectorStoreError):
    """QDRANT_URL is not set, so there is no vector store to talk to."""


@dataclass(frozen=True)
class IndexSpec:
    """What a new index collection is built with; stored as collection metadata."""

    alias: str
    embedding_model: str
    embedding_dimensions: int
    sparse_model: str

    def metadata(self) -> dict[str, str | int]:
        """Collection metadata, so every index records how it was built."""
        return {
            "schema_version": SCHEMA_VERSION,
            "embedding_model": self.embedding_model,
            "embedding_dimensions": self.embedding_dimensions,
            "sparse_model": self.sparse_model,
        }


@dataclass(frozen=True)
class StoreStatus:
    """A snapshot of the vector store for health checks and the CLI."""

    configured: bool
    reachable: bool
    alias: str
    active_collection: str | None = None
    versions: tuple[int, ...] = ()
    points_count: int | None = None
    error: str = ""


def index_spec_from_settings() -> IndexSpec:
    """The IndexSpec described by the current settings."""
    return IndexSpec(
        alias=settings.qdrant_collection_alias,
        embedding_model=settings.embedding_model,
        embedding_dimensions=settings.embedding_dimensions,
        sparse_model=settings.sparse_model,
    )


@contextmanager
def qdrant_errors(action: str) -> Iterator[None]:
    """Turn client and network errors into VectorStoreError, logging each once."""
    try:
        yield
    except VectorStoreError:
        raise
    except _QDRANT_ERRORS as exc:
        logger.error("Qdrant %s failed: %s", action, exc)
        raise VectorStoreError(f"Qdrant {action} failed: {exc}") from exc


def create_client(url: str, api_key: str = "", timeout_seconds: int = 5) -> QdrantClient:
    """A Qdrant client for ``url`` (``":memory:"`` gives an in-process store for tests)."""
    if not url.strip():
        raise VectorStoreNotConfiguredError("QDRANT_URL is not set")
    if url == ":memory:":
        return QdrantClient(location=":memory:")
    # check_compatibility=False: skip the version request the client would
    # otherwise send on creation, so building a client never touches the network.
    return QdrantClient(url=url, api_key=api_key or None, timeout=timeout_seconds, check_compatibility=False)


def client_from_settings() -> QdrantClient:
    """A Qdrant client built from QDRANT_URL, QDRANT_API_KEY and the timeout setting."""
    return create_client(settings.qdrant_url, settings.qdrant_api_key, settings.qdrant_timeout_seconds)


def collection_name(alias: str, version: int) -> str:
    """The collection name for one index version, e.g. ``portfolio_v3``."""
    return f"{alias}_v{version}"


def parse_version(alias: str, name: str) -> int | None:
    """The version number in ``<alias>_v<N>``, or None for any other collection."""
    match = re.fullmatch(rf"{re.escape(alias)}_v(\d+)", name)
    return int(match.group(1)) if match else None


def list_versions(client: QdrantClient, alias: str) -> list[int]:
    """Index versions that exist for ``alias``, oldest first."""
    with qdrant_errors("listing collections"):
        names = [collection.name for collection in client.get_collections().collections]
    return sorted(version for name in names if (version := parse_version(alias, name)) is not None)


def active_collection(client: QdrantClient, alias: str) -> str | None:
    """The collection the alias points at, or None before the first release."""
    with qdrant_errors("reading aliases"):
        aliases = client.get_aliases().aliases
    return next((item.collection_name for item in aliases if item.alias_name == alias), None)


def build_vectors_config(dimensions: int) -> dict[str, models.VectorParams]:
    """Dense vector layout: one named cosine vector of the embedding size."""
    return {DENSE_VECTOR_NAME: models.VectorParams(size=dimensions, distance=models.Distance.COSINE)}


def build_sparse_vectors_config() -> dict[str, models.SparseVectorParams]:
    """Sparse vector layout: BM25 term weights, with IDF computed by Qdrant."""
    return {SPARSE_VECTOR_NAME: models.SparseVectorParams(modifier=models.Modifier.IDF)}


def create_index_collection(client: QdrantClient, spec: IndexSpec) -> str:
    """Create the next empty index collection (``<alias>_v<N+1>``) and return its name.

    The alias is not touched: the new index only goes live after it is filled
    and checked, via ``activate_collection``. If setting it up fails halfway,
    the partial collection is deleted so the next run starts clean.
    """
    versions = list_versions(client, spec.alias)
    name = collection_name(spec.alias, (versions[-1] + 1) if versions else 1)
    with qdrant_errors(f"creating collection {name}"):
        client.create_collection(
            collection_name=name,
            vectors_config=build_vectors_config(spec.embedding_dimensions),
            sparse_vectors_config=build_sparse_vectors_config(),
            metadata=spec.metadata(),
        )
    try:
        with qdrant_errors(f"indexing payload fields of {name}"):
            for field_name in KEYWORD_PAYLOAD_FIELDS:
                client.create_payload_index(name, field_name, models.PayloadSchemaType.KEYWORD)
    except VectorStoreError:
        _delete_quietly(client, name)
        raise
    logger.info("Created index collection %s", name, extra={"collection": name})
    return name


def _delete_quietly(client: QdrantClient, name: str) -> None:
    """Best-effort cleanup of a half-built collection; failures are only logged."""
    try:
        client.delete_collection(name)
    except _QDRANT_ERRORS:
        logger.exception("Could not delete half-built collection %s", name)


def activate_collection(client: QdrantClient, alias: str, name: str) -> str | None:
    """Point ``alias`` at ``name`` in one atomic step; return the previous collection.

    Used both to release a new index and to roll back to an older one.
    """
    if parse_version(alias, name) is None:
        raise VectorStoreError(f"{name!r} is not an index collection of alias {alias!r}")
    with qdrant_errors(f"checking collection {name}"):
        exists = client.collection_exists(name)
    if not exists:
        raise VectorStoreError(f"collection {name} does not exist")
    previous = active_collection(client, alias)
    operations: list[models.CreateAliasOperation | models.DeleteAliasOperation] = []
    if previous is not None:
        operations.append(models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=alias)))
    operations.append(
        models.CreateAliasOperation(create_alias=models.CreateAlias(collection_name=name, alias_name=alias))
    )
    with qdrant_errors(f"switching alias {alias} to {name}"):
        client.update_collection_aliases(change_aliases_operations=operations)
    logger.info("Alias %s now points at %s (was %s)", alias, name, previous, extra={"collection": name})
    return previous


def prune_old_versions(client: QdrantClient, alias: str, keep: int) -> list[str]:
    """Delete all but the newest ``keep`` index versions; the active one always stays.

    Returns the names of the deleted collections.
    """
    if keep < 1:
        raise ValueError("keep must be at least 1")
    active = active_collection(client, alias)
    versions = list_versions(client, alias)
    stale = [collection_name(alias, version) for version in versions[:-keep]]
    deleted: list[str] = []
    for name in stale:
        if name == active:
            continue
        with qdrant_errors(f"deleting collection {name}"):
            client.delete_collection(name)
        deleted.append(name)
    if deleted:
        logger.info("Deleted old index collections: %s", ", ".join(deleted))
    return deleted


def get_store_status(client: QdrantClient | None, alias: str) -> StoreStatus:
    """Describe the vector store without raising (for /api/health and the CLI).

    ``client`` is None when QDRANT_URL is not set.
    """
    if client is None:
        return StoreStatus(configured=False, reachable=False, alias=alias)
    try:
        versions = tuple(list_versions(client, alias))
        active = active_collection(client, alias)
        points = None
        if active is not None:
            with qdrant_errors(f"reading collection {active}"):
                points = client.get_collection(active).points_count
    except VectorStoreError as exc:
        return StoreStatus(configured=True, reachable=False, alias=alias, error=str(exc))
    return StoreStatus(
        configured=True,
        reachable=True,
        alias=alias,
        active_collection=active,
        versions=versions,
        points_count=points,
    )
