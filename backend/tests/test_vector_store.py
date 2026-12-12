"""Tests for the Qdrant index setup (app/rag/vector_store.py).

They use Qdrant's in-process local mode (":memory:"): no server, no network,
no API key, so they run offline in CI.
"""

from collections.abc import Iterator
from unittest.mock import MagicMock

import httpx
import pytest
from qdrant_client import QdrantClient, models

from app.rag import vector_store
from app.rag.vector_store import (
    DENSE_VECTOR_NAME,
    SCHEMA_VERSION,
    SPARSE_VECTOR_NAME,
    IndexSpec,
    VectorStoreError,
    VectorStoreNotConfiguredError,
    activate_collection,
    active_collection,
    collection_name,
    create_client,
    create_index_collection,
    get_store_status,
    list_versions,
    parse_version,
    prune_old_versions,
)

# Local mode warns that payload indexes do nothing there; they matter only on a server.
pytestmark = pytest.mark.filterwarnings("ignore:Payload indexes have no effect")

SPEC = IndexSpec(alias="portfolio", embedding_model="emb-model", embedding_dimensions=8, sparse_model="Qdrant/bm25")


@pytest.fixture
def client() -> Iterator[QdrantClient]:
    store = create_client(":memory:")
    yield store
    store.close()


def _broken_client(error: Exception) -> MagicMock:
    broken = MagicMock(spec=QdrantClient)
    broken.get_collections.side_effect = error
    broken.get_aliases.side_effect = error
    return broken


def test_create_client_needs_a_url() -> None:
    with pytest.raises(VectorStoreNotConfiguredError):
        create_client("  ")


def test_create_client_for_a_server_url_makes_no_request() -> None:
    remote = create_client("https://localhost:6333", api_key="key", timeout_seconds=2)

    assert isinstance(remote, QdrantClient)
    remote.close()


def test_client_from_settings_uses_qdrant_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vector_store.settings, "qdrant_url", ":memory:")

    store = vector_store.client_from_settings()

    assert list_versions(store, "portfolio") == []
    store.close()


def test_index_spec_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vector_store.settings, "embedding_dimensions", 256)

    spec = vector_store.index_spec_from_settings()

    assert spec.embedding_dimensions == 256
    assert spec.alias == vector_store.settings.qdrant_collection_alias


@pytest.mark.parametrize(
    ("name", "expected"),
    [("portfolio_v1", 1), ("portfolio_v12", 12), ("portfolio", None), ("portfolio_v", None), ("other_v1", None)],
)
def test_parse_version(name: str, expected: int | None) -> None:
    assert parse_version("portfolio", name) == expected


def test_versions_count_up_from_one(client: QdrantClient) -> None:
    first = create_index_collection(client, SPEC)
    second = create_index_collection(client, SPEC)
    client.create_collection("unrelated", vectors_config=models.VectorParams(size=2, distance=models.Distance.DOT))

    assert (first, second) == ("portfolio_v1", "portfolio_v2")
    assert list_versions(client, "portfolio") == [1, 2]


def test_new_collection_has_hybrid_vectors_and_build_metadata(client: QdrantClient) -> None:
    name = create_index_collection(client, SPEC)

    config = client.get_collection(name).config
    dense = config.params.vectors[DENSE_VECTOR_NAME]  # type: ignore[index]
    sparse = config.params.sparse_vectors[SPARSE_VECTOR_NAME]  # type: ignore[index]
    assert (dense.size, dense.distance) == (8, models.Distance.COSINE)
    assert sparse.modifier == models.Modifier.IDF
    assert config.metadata == {
        "schema_version": SCHEMA_VERSION,
        "embedding_model": "emb-model",
        "embedding_dimensions": 8,
        "sparse_model": "Qdrant/bm25",
    }


def test_new_collection_is_not_live_until_activated(client: QdrantClient) -> None:
    create_index_collection(client, SPEC)

    assert active_collection(client, "portfolio") is None


def test_half_built_collection_is_deleted(client: QdrantClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise ValueError("index rejected")

    monkeypatch.setattr(client, "create_payload_index", fail)

    with pytest.raises(VectorStoreError, match="indexing payload fields"):
        create_index_collection(client, SPEC)
    assert list_versions(client, "portfolio") == []


def test_activate_switches_alias_and_supports_rollback(client: QdrantClient) -> None:
    first = create_index_collection(client, SPEC)
    second = create_index_collection(client, SPEC)

    assert activate_collection(client, "portfolio", first) is None
    assert activate_collection(client, "portfolio", second) == first
    assert active_collection(client, "portfolio") == second
    # Rollback is the same operation pointed at the older version.
    assert activate_collection(client, "portfolio", first) == second
    assert active_collection(client, "portfolio") == first


@pytest.mark.parametrize("name", ["portfolio_v9", "unrelated"])
def test_activate_refuses_unknown_collections(client: QdrantClient, name: str) -> None:
    with pytest.raises(VectorStoreError):
        activate_collection(client, "portfolio", name)


def test_prune_keeps_newest_versions_and_the_active_one(client: QdrantClient) -> None:
    for _ in range(5):
        create_index_collection(client, SPEC)
    activate_collection(client, "portfolio", collection_name("portfolio", 1))

    deleted = prune_old_versions(client, "portfolio", keep=2)

    assert deleted == ["portfolio_v2", "portfolio_v3"]
    assert list_versions(client, "portfolio") == [1, 4, 5]


def test_prune_rejects_keeping_nothing(client: QdrantClient) -> None:
    with pytest.raises(ValueError):
        prune_old_versions(client, "portfolio", keep=0)


def test_status_when_not_configured() -> None:
    status = get_store_status(None, "portfolio")

    assert (status.configured, status.reachable, status.active_collection) == (False, False, None)


def test_status_of_a_live_index(client: QdrantClient) -> None:
    name = create_index_collection(client, SPEC)
    create_index_collection(client, SPEC)
    activate_collection(client, "portfolio", name)

    status = get_store_status(client, "portfolio")

    assert status.reachable is True
    assert status.active_collection == "portfolio_v1"
    assert status.versions == (1, 2)
    assert status.points_count == 0


def test_status_before_first_release(client: QdrantClient) -> None:
    status = get_store_status(client, "portfolio")

    assert (status.reachable, status.active_collection, status.points_count) == (True, None, None)


def test_status_reports_an_unreachable_server_without_raising() -> None:
    status = get_store_status(_broken_client(httpx.ConnectError("connection refused")), "portfolio")

    assert (status.configured, status.reachable) == (True, False)
    assert "connection refused" in status.error


def test_errors_become_vector_store_errors() -> None:
    with pytest.raises(VectorStoreError, match="listing collections"):
        list_versions(_broken_client(httpx.ReadTimeout("timed out")), "portfolio")
