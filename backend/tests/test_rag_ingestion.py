"""Tests for the ingestion pipeline (app/rag/ingestion.py): offline, in-memory Qdrant, fake encoders."""

from collections.abc import Iterator
from dataclasses import replace

import pytest
from qdrant_client import QdrantClient

from app.rag import ingestion
from app.rag.chunking import chunk_documents
from app.rag.evaluation import EvalCaseError, RetrievalCase
from app.rag.ingestion import (
    IngestionConfig,
    IngestionError,
    StoredVectors,
    chunks_to_embed,
    is_up_to_date,
    run_ingestion,
)
from app.rag.vector_store import active_collection, create_client, list_versions
from tests.rag_fakes import DOCUMENTS, SPEC, FakeDenseEncoder, FakeSparseEncoder, make_document

pytestmark = pytest.mark.filterwarnings("ignore:Payload indexes have no effect")

CASES = [
    RetrievalCase("wacc", "WACC calculators", ("finance-bot",)),
    RetrievalCase("videos", "short videos recommendation", ("wakau",)),
    RetrievalCase("react", "React TypeScript website", ("portfolio",)),
]
CONFIG = IngestionConfig(max_chars=1500, top_k=3, prefetch_limit=10, min_hit_rate=0.9, min_mrr=0.7, keep_versions=2)


@pytest.fixture
def client() -> Iterator[QdrantClient]:
    store = create_client(":memory:")
    yield store
    store.close()


def _ingest(client: QdrantClient, documents=DOCUMENTS, dense=None, config=CONFIG, **flags):  # type: ignore[no-untyped-def]
    dense = dense or FakeDenseEncoder()
    return run_ingestion(client, documents, CASES, dense, FakeSparseEncoder(), SPEC, config, **flags), dense


def test_first_run_embeds_everything_and_releases(client: QdrantClient) -> None:
    report, dense = _ingest(client)

    assert report.status == "released"
    assert (report.chunks, report.to_embed, report.reused) == (3, 3, 0)
    assert report.new_collection == "portfolio_v1"
    assert active_collection(client, "portfolio") == "portfolio_v1"
    assert report.embedding_tokens == dense.tokens_used > 0
    assert report.evaluation["hit_rate"] == 1.0
    assert client.count("portfolio", exact=True).count == 3


def test_second_run_with_no_changes_is_free(client: QdrantClient) -> None:
    _ingest(client)

    report, dense = _ingest(client)

    assert report.status == "up_to_date"
    assert dense.calls == []
    assert list_versions(client, "portfolio") == [1]


def test_only_changed_chunks_are_re_embedded(client: QdrantClient) -> None:
    _ingest(client)
    edited = [*DOCUMENTS[:2], replace(DOCUMENTS[2], body=DOCUMENTS[2].body + " Deployed on Vercel.")]

    report, dense = _ingest(client, documents=edited)

    assert report.status == "released"
    assert (report.to_embed, report.reused) == (1, 2)
    assert "Deployed on Vercel" in dense.calls[0][0]
    assert active_collection(client, "portfolio") == "portfolio_v2"
    assert client.count("portfolio", exact=True).count == 3


def test_new_and_removed_documents_are_handled(client: QdrantClient) -> None:
    _ingest(client)
    added = [*DOCUMENTS, make_document("extra", "Something new.")]

    report, _ = _ingest(client, documents=added)
    assert (report.to_embed, report.chunks) == (1, 4)

    report, dense = _ingest(client, documents=DOCUMENTS)
    assert report.status == "released"  # a deleted chunk still means a new version
    assert dense.calls[0] == [question.question for question in CASES]  # only the eval questions were embedded
    assert client.count("portfolio", exact=True).count == 3


def test_force_builds_a_new_version_without_re_embedding(client: QdrantClient) -> None:
    _ingest(client)

    report, _ = _ingest(client, force=True)

    assert report.status == "released"
    assert (report.to_embed, report.reused) == (0, 3)
    assert active_collection(client, "portfolio") == "portfolio_v2"


def test_changed_index_settings_re_embed_everything(client: QdrantClient) -> None:
    _ingest(client)

    report = run_ingestion(
        client,
        DOCUMENTS,
        CASES,
        FakeDenseEncoder(),
        FakeSparseEncoder(),
        replace(SPEC, embedding_model="another-model"),
        CONFIG,
    )

    assert (report.to_embed, report.reused) == (3, 0)


def test_dry_run_makes_no_calls_and_no_writes(client: QdrantClient) -> None:
    report, dense = _ingest(client, dry_run=True)

    assert report.status == "dry_run"
    assert report.to_embed == 3
    assert dense.calls == []
    assert list_versions(client, "portfolio") == []


def test_failing_eval_gate_keeps_the_live_index(client: QdrantClient) -> None:
    _ingest(client)
    edited = [replace(document, body=document.body + " Updated.") for document in DOCUMENTS]
    strict = replace(CONFIG, min_mrr=1.01)

    report, _ = _ingest(client, documents=edited, config=strict)

    assert report.status == "rejected"
    assert report.new_collection == "portfolio_v2"
    assert active_collection(client, "portfolio") == "portfolio_v1"
    assert list_versions(client, "portfolio") == [1]  # the rejected collection was deleted


def test_old_versions_are_pruned(client: QdrantClient) -> None:
    for _ in range(4):
        _ingest(client, force=True)

    assert list_versions(client, "portfolio") == [3, 4]


def test_upload_failure_deletes_the_new_collection(client: QdrantClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise IngestionError("upload broke")

    monkeypatch.setattr(ingestion, "upload_points", fail)

    with pytest.raises(IngestionError):
        _ingest(client)
    assert list_versions(client, "portfolio") == []


def test_point_count_mismatch_is_an_error(client: QdrantClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "count", lambda *_args, **_kwargs: type("Count", (), {"count": 99})())

    with pytest.raises(IngestionError, match="holds 99 points"):
        _ingest(client)


def test_empty_knowledge_base_is_refused(client: QdrantClient) -> None:
    with pytest.raises(IngestionError, match="no knowledge documents"):
        _ingest(client, documents=[])


def test_eval_cases_for_unknown_documents_are_refused_before_spending(client: QdrantClient) -> None:
    dense = FakeDenseEncoder()

    with pytest.raises(EvalCaseError):
        _ingest(client, documents=DOCUMENTS[:2], dense=dense)
    assert dense.calls == []


def test_chunks_to_embed_and_up_to_date_helpers() -> None:
    chunks = chunk_documents(DOCUMENTS)
    stored = {chunk.chunk_id: StoredVectors(chunk.content_hash, [0.0], None) for chunk in chunks}  # type: ignore[arg-type]

    assert chunks_to_embed(chunks, stored) == []
    assert is_up_to_date(chunks, stored)
    assert not is_up_to_date(chunks, {})
    stale = {**stored, chunks[0].chunk_id: StoredVectors("old-hash", [0.0], None)}  # type: ignore[arg-type]
    assert chunks_to_embed(chunks, stale) == [chunks[0]]


def test_report_summary_includes_cost_estimate(client: QdrantClient) -> None:
    report, _ = _ingest(client)

    summary = report.summary()

    assert summary["status"] == "released"
    assert summary["estimated_embedding_cost_usd"] >= 0
    assert summary["deleted_versions"] == []


def test_config_from_settings() -> None:
    config = IngestionConfig.from_settings()

    assert config.top_k == ingestion.settings.rag_eval_top_k
    assert config.keep_versions == ingestion.settings.qdrant_keep_versions
