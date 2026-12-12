"""Retrieval evaluation: does the right document come back for each test question?

The cases come from the golden set (``evals/golden_set.json``): every case
with ``expected_doc_ids`` is a question plus the documents that answer it.
Follow-ups are skipped here (they need the conversation to make sense; the
answer eval covers them), as are cases with nothing to retrieve (off-topic,
salary, injection, unanswerable). For every case we run the real hybrid search and record
the rank of the first correct document. Two numbers come out:

- **hit rate @k**: share of questions with a correct document in the top k.
- **MRR** (mean reciprocal rank): 1 for rank 1, 0.5 for rank 2, ... averaged;
  it rewards putting the right document first, not just somewhere in the top k.

The ingestion pipeline refuses to release an index that scores below the
configured floors. With a few dozen cases the numbers are coarse (one miss
moves the hit rate by several points), so treat the gate as a regression
alarm and grow the case set as the content grows.

Cost: one embeddings request for all questions (a few hundred tokens).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from qdrant_client import QdrantClient

from app.rag.embeddings import DenseEncoder, SparseEncoder
from app.rag.retrieval import hybrid_search, unique_doc_ids

logger = logging.getLogger("webpf")


class EvalCaseError(ValueError):
    """The eval case file is missing, malformed or refers to unknown documents."""


@dataclass(frozen=True)
class RetrievalCase:
    """One test question and the document ids that correctly answer it."""

    case_id: str
    question: str
    expected_doc_ids: tuple[str, ...]


@dataclass(frozen=True)
class CaseResult:
    """How one case did: the rank of the first correct document (None = not in the top k)."""

    case: RetrievalCase
    retrieved_doc_ids: tuple[str, ...]
    first_hit_rank: int | None


@dataclass(frozen=True)
class RetrievalReport:
    """Aggregate scores for a run, plus the misses to look at."""

    top_k: int
    hit_rate: float
    mrr: float
    results: tuple[CaseResult, ...] = field(default_factory=tuple)

    @property
    def misses(self) -> list[CaseResult]:
        """Cases whose answer document was not in the top k."""
        return [result for result in self.results if result.first_hit_rank is None]

    def passes(self, min_hit_rate: float, min_mrr: float) -> bool:
        """True when both floors are met."""
        return self.hit_rate >= min_hit_rate and self.mrr >= min_mrr

    def summary(self) -> dict[str, object]:
        """A JSON-friendly summary (for logs and the CLI)."""
        return {
            "cases": len(self.results),
            "top_k": self.top_k,
            "hit_rate": round(self.hit_rate, 3),
            "mrr": round(self.mrr, 3),
            "misses": [
                {
                    "id": miss.case.case_id,
                    "question": miss.case.question,
                    "expected": list(miss.case.expected_doc_ids),
                    "got": list(miss.retrieved_doc_ids[:3]),
                }
                for miss in self.misses
            ],
        }


# Cases that need earlier turns to be searchable; the retrieval gate skips them.
SKIPPED_CATEGORIES = frozenset({"follow_up"})


def parse_cases(raw: object) -> list[RetrievalCase]:
    """Retrieval cases from the decoded golden set (a list of {id, question, expected_doc_ids, ...}).

    Cases without ``expected_doc_ids``, or in a skipped category, are left
    out; a present but malformed ``expected_doc_ids`` is an error.
    """
    if not isinstance(raw, list) or not raw:
        raise EvalCaseError("the eval file must hold a non-empty JSON list of cases")
    cases: list[RetrievalCase] = []
    seen: set[str] = set()
    for position, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise EvalCaseError(f"case {position} is not an object")
        case_id, question = item.get("id"), item.get("question")
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise EvalCaseError(f"case {position} needs a unique string 'id'")
        seen.add(case_id)
        if "expected_doc_ids" not in item or item.get("category") in SKIPPED_CATEGORIES:
            continue
        expected = item["expected_doc_ids"]
        if not isinstance(question, str) or not question.strip():
            raise EvalCaseError(f"case {case_id} needs a 'question'")
        if not isinstance(expected, list) or not expected or not all(isinstance(doc, str) for doc in expected):
            raise EvalCaseError(f"case {case_id} needs a non-empty 'expected_doc_ids' list")
        cases.append(RetrievalCase(case_id, question.strip(), tuple(expected)))
    if not cases:
        raise EvalCaseError("the eval file has no retrieval cases (none with expected_doc_ids)")
    return cases


def load_cases(path: Path) -> list[RetrievalCase]:
    """Read and validate the eval case file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvalCaseError(f"could not read eval cases from {path}: {exc}") from exc
    return parse_cases(raw)


def check_cases_match_documents(cases: list[RetrievalCase], doc_ids: set[str]) -> None:
    """Fail when a case expects a document that doesn't exist (renamed or deleted id)."""
    unknown = sorted({doc for case in cases for doc in case.expected_doc_ids if doc not in doc_ids})
    if unknown:
        raise EvalCaseError(f"eval cases refer to unknown document ids: {', '.join(unknown)}")


def first_hit_rank(retrieved: list[str], expected: tuple[str, ...]) -> int | None:
    """1-based rank of the first expected document in ``retrieved``, or None."""
    return next((rank for rank, doc_id in enumerate(retrieved, start=1) if doc_id in expected), None)


def score_results(results: list[CaseResult], top_k: int) -> RetrievalReport:
    """Hit rate @k and MRR over the case results."""
    if not results:
        return RetrievalReport(top_k=top_k, hit_rate=0.0, mrr=0.0)
    ranks = [result.first_hit_rank for result in results]
    hit_rate = sum(rank is not None for rank in ranks) / len(results)
    mrr = sum(1 / rank for rank in ranks if rank is not None) / len(results)
    return RetrievalReport(top_k=top_k, hit_rate=hit_rate, mrr=mrr, results=tuple(results))


def evaluate_retrieval(
    client: QdrantClient,
    collection: str,
    cases: list[RetrievalCase],
    dense: DenseEncoder,
    sparse: SparseEncoder,
    top_k: int,
    prefetch_limit: int,
) -> RetrievalReport:
    """Run every case through hybrid search on ``collection`` and score the results."""
    dense_vectors = dense.embed([case.question for case in cases])
    results: list[CaseResult] = []
    for case, dense_vector in zip(cases, dense_vectors, strict=True):
        hits = hybrid_search(client, collection, dense_vector, sparse.embed_query(case.question), top_k, prefetch_limit)
        retrieved = unique_doc_ids(hits)
        results.append(CaseResult(case, tuple(retrieved), first_hit_rank(retrieved, case.expected_doc_ids)))
    report = score_results(results, top_k)
    logger.info(
        "Retrieval eval: hit rate %.3f, MRR %.3f over %d cases",
        report.hit_rate,
        report.mrr,
        len(results),
        extra={"collection": collection},
    )
    return report
