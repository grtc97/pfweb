"""Tests for hybrid search (app/rag/retrieval.py) and the retrieval eval (app/rag/evaluation.py).

Qdrant runs in local ":memory:" mode with fake encoders: offline and free.
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from qdrant_client import QdrantClient, models

from app.core.config import BACKEND_ROOT, settings
from app.rag.chunking import chunk_documents
from app.rag.evaluation import (
    CaseResult,
    EvalCaseError,
    RetrievalCase,
    check_cases_match_documents,
    evaluate_retrieval,
    first_hit_rank,
    load_cases,
    parse_cases,
    score_results,
)
from app.rag.ingestion import build_points, upload_points
from app.rag.retrieval import RetrievedChunk, hybrid_search, to_retrieved_chunks, unique_doc_ids
from app.rag.vector_store import create_client, create_index_collection
from app.services.chat_content_service import load_knowledge_documents
from tests.rag_fakes import DOCUMENTS, SPEC, FakeDenseEncoder, FakeSparseEncoder

pytestmark = pytest.mark.filterwarnings("ignore:Payload indexes have no effect")

CASES = [
    RetrievalCase("wacc", "Which project has WACC calculators?", ("finance-bot",)),
    RetrievalCase("videos", "short videos recommendation", ("wakau",)),
    RetrievalCase("react", "React TypeScript website", ("portfolio",)),
]


@pytest.fixture
def indexed() -> Iterator[tuple[QdrantClient, str]]:
    client = create_client(":memory:")
    collection = create_index_collection(client, SPEC)
    chunks = chunk_documents(DOCUMENTS)
    dense, sparse = FakeDenseEncoder(), FakeSparseEncoder()
    texts = [chunk.embed_text for chunk in chunks]
    ids = [chunk.chunk_id for chunk in chunks]
    points = build_points(
        chunks,
        {},
        dict(zip(ids, dense.embed(texts), strict=True)),
        dict(zip(ids, sparse.embed_documents(texts), strict=True)),
    )
    upload_points(client, collection, points)
    yield client, collection
    client.close()


def test_hybrid_search_ranks_the_matching_document_first(indexed: tuple[QdrantClient, str]) -> None:
    client, collection = indexed
    question = "WACC and loan amortisation"

    hits = hybrid_search(
        client, collection, FakeDenseEncoder().embed([question])[0], FakeSparseEncoder().embed_query(question), 2, 10
    )

    assert [hit.rank for hit in hits] == [1, 2]
    assert hits[0].doc_id == "finance-bot"
    assert hits[0].payload["url"] == "/projects#finance-bot"


def test_to_retrieved_chunks_tolerates_missing_payload() -> None:
    [hit] = to_retrieved_chunks([models.ScoredPoint(id=5, version=0, score=0.5, payload=None)])

    assert (hit.chunk_id, hit.doc_id, hit.payload) == ("5", "", {})


def test_unique_doc_ids_keeps_first_seen_order() -> None:
    hits = [RetrievedChunk(rank, 1.0, f"c{rank}", doc) for rank, doc in enumerate(["a", "b", "a", "", "c"], start=1)]

    assert unique_doc_ids(hits) == ["a", "b", "c"]


def test_evaluate_retrieval_on_an_index(indexed: tuple[QdrantClient, str]) -> None:
    client, collection = indexed
    dense = FakeDenseEncoder()

    report = evaluate_retrieval(client, collection, CASES, dense, FakeSparseEncoder(), top_k=3, prefetch_limit=10)

    assert report.hit_rate == 1.0
    assert report.mrr == 1.0
    assert report.passes(0.9, 0.7)
    assert len(dense.calls) == 1  # all questions embedded in one request
    assert report.summary()["misses"] == []


def test_first_hit_rank() -> None:
    assert first_hit_rank(["a", "b", "c"], ("c", "b")) == 2
    assert first_hit_rank(["a"], ("z",)) is None


def test_score_results_and_misses() -> None:
    results = [
        CaseResult(CASES[0], ("finance-bot",), 1),
        CaseResult(CASES[1], ("finance-bot", "wakau"), 2),
        CaseResult(CASES[2], ("wakau",), None),
    ]

    report = score_results(results, top_k=5)

    assert report.hit_rate == pytest.approx(2 / 3)
    assert report.mrr == pytest.approx((1 + 0.5) / 3)
    assert not report.passes(0.9, 0.0)
    assert report.summary()["misses"] == [
        {"id": "react", "question": CASES[2].question, "expected": ["portfolio"], "got": ["wakau"]}
    ]


def test_score_results_with_no_cases() -> None:
    report = score_results([], top_k=5)

    assert (report.hit_rate, report.mrr) == (0.0, 0.0)


def test_parse_cases_accepts_valid_cases() -> None:
    [case] = parse_cases([{"id": "a", "question": " Q? ", "expected_doc_ids": ["x"]}])

    assert case == RetrievalCase("a", "Q?", ("x",))


@pytest.mark.parametrize(
    "raw",
    [
        [],
        {"id": "a"},
        ["not an object"],
        [{"question": "Q", "expected_doc_ids": ["x"]}],
        [
            {"id": "a", "question": "Q", "expected_doc_ids": ["x"]},
            {"id": "a", "question": "Q", "expected_doc_ids": ["x"]},
        ],
        [{"id": "a", "question": " ", "expected_doc_ids": ["x"]}],
        [{"id": "a", "question": "Q", "expected_doc_ids": []}],
        [{"id": "a", "question": "Q", "expected_doc_ids": [1]}],
    ],
)
def test_parse_cases_rejects_bad_input(raw: object) -> None:
    with pytest.raises(EvalCaseError):
        parse_cases(raw)


def test_load_cases_reports_unreadable_files(tmp_path: Path) -> None:
    bad = tmp_path / "cases.json"
    bad.write_text("{not json", encoding="utf-8")

    with pytest.raises(EvalCaseError):
        load_cases(bad)
    with pytest.raises(EvalCaseError):
        load_cases(tmp_path / "missing.json")


def test_check_cases_match_documents() -> None:
    check_cases_match_documents(CASES, {"finance-bot", "wakau", "portfolio"})
    with pytest.raises(EvalCaseError, match="wakau"):
        check_cases_match_documents(CASES, {"finance-bot", "portfolio"})


def test_real_eval_cases_are_valid_and_cover_every_document() -> None:
    cases = load_cases(BACKEND_ROOT / settings.rag_eval_cases_path)
    doc_ids = {document.doc_id for document in load_knowledge_documents()}

    check_cases_match_documents(cases, doc_ids)
    covered = {doc for case in cases for doc in case.expected_doc_ids}
    assert covered == doc_ids, f"no eval case for: {sorted(doc_ids - covered)}"
    assert json.loads((BACKEND_ROOT / settings.rag_eval_cases_path).read_text(encoding="utf-8"))
