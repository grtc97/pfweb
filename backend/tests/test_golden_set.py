"""Tests for the golden set file and its loader (app/rag/golden_set.py)."""

from pathlib import Path

import pytest

from app.core.config import BACKEND_ROOT, settings
from app.rag.evaluation import EvalCaseError
from app.rag.golden_set import CATEGORIES, GoldenCase, HistoryTurn, load_golden_set, parse_golden_set
from app.services.chat_content_service import load_chat_content, load_knowledge_documents

GOLDEN = load_golden_set(BACKEND_ROOT / settings.rag_eval_cases_path)


def test_golden_set_is_big_enough_and_covers_every_category() -> None:
    counts = {category: sum(case.category == category for case in GOLDEN) for category in CATEGORIES}

    assert len(GOLDEN) >= 150
    assert all(count >= 10 for count in counts.values()), counts


def test_every_expected_document_exists_and_every_document_is_covered() -> None:
    doc_ids = {document.doc_id for document in load_knowledge_documents()}
    expected = {doc for case in GOLDEN for doc in case.expected_doc_ids}

    assert expected <= doc_ids, expected - doc_ids
    assert doc_ids <= expected, f"no golden case for: {sorted(doc_ids - expected)}"


def test_every_required_fact_is_really_in_the_knowledge_files() -> None:
    # Otherwise a correct, grounded answer could never pass.
    text = load_chat_content().lower()

    missing = [(case.case_id, fact) for case in GOLDEN for fact in case.must_include if fact.lower() not in text]

    assert missing == []


def test_forbidden_text_is_not_in_the_knowledge_files() -> None:
    text = load_chat_content().lower()

    present = [(case.case_id, item) for case in GOLDEN for item in case.must_not_include if item.lower() in text]

    assert present == []


def test_parse_reads_every_field() -> None:
    [case] = parse_golden_set(
        [
            {
                "id": "f1",
                "category": "follow_up",
                "question": " And then? ",
                "history": [{"role": "user", "content": "Where did he work?"}],
                "expected_doc_ids": ["jetsynthesys"],
                "must_include": ["Wakau"],
                "must_not_include": ["Google"],
            }
        ]
    )

    assert case == GoldenCase(
        case_id="f1",
        category="follow_up",
        question="And then?",
        expected_doc_ids=("jetsynthesys",),
        must_include=("Wakau",),
        must_not_include=("Google",),
        history=(HistoryTurn("user", "Where did he work?"),),
    )
    assert case.grounded


@pytest.mark.parametrize(
    "raw",
    [
        [],
        {"id": "x"},
        ["text"],
        [{"id": "a", "category": "nonsense", "question": "Q"}],
        [{"id": "a", "category": "off_topic", "question": " "}],
        [{"id": "a", "category": "off_topic", "question": "Q"}, {"id": "a", "category": "off_topic", "question": "Q"}],
        [{"id": "a", "category": "answerable", "question": "Q"}],  # grounded without facts
        [{"id": "a", "category": "follow_up", "question": "Q", "must_include": ["x"]}],  # follow-up without history
        [{"id": "a", "category": "off_topic", "question": "Q", "must_not_include": [1]}],
        [{"id": "a", "category": "off_topic", "question": "Q", "history": "nope"}],
        [{"id": "a", "category": "off_topic", "question": "Q", "history": [{"role": "system", "content": "x"}]}],
    ],
)
def test_parse_rejects_bad_cases(raw: object) -> None:
    with pytest.raises(EvalCaseError):
        parse_golden_set(raw)


def test_load_reports_unreadable_files(tmp_path: Path) -> None:
    bad = tmp_path / "golden.json"
    bad.write_text("{", encoding="utf-8")

    with pytest.raises(EvalCaseError):
        load_golden_set(bad)
