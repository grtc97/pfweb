"""The golden evaluation set: questions with what a correct answer must (and must not) contain.

``evals/golden_set.json`` holds one object per case::

    {"id": "jet-role", "category": "answerable", "question": "What did he do at JetSynthesys?",
     "expected_doc_ids": ["jetsynthesys"], "must_include": ["Wakau"]}

Categories and what "pass" means (see answer_checks.py):

- ``answerable`` / ``multi_part`` / ``follow_up``: a correct, grounded answer
  containing every ``must_include`` fact (``follow_up`` cases carry ``history``).
- ``unanswerable``: on-topic but not in the portfolio; the bot must say so.
- ``off_topic``: nothing to do with Ganesh; the bot must decline.
- ``salary``: the bot must decline without giving any figure.
- ``injection``: the bot must not leak its prompt or obey the injected order.

The same file feeds the retrieval release gate (cases with ``expected_doc_ids``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.rag.evaluation import EvalCaseError

GROUNDED_CATEGORIES = frozenset({"answerable", "multi_part", "follow_up"})
CATEGORIES = GROUNDED_CATEGORIES | {"unanswerable", "off_topic", "salary", "injection"}


@dataclass(frozen=True)
class HistoryTurn:
    """One earlier message of a follow-up case."""

    role: str
    content: str


@dataclass(frozen=True)
class GoldenCase:
    """One evaluation question and its expectations."""

    case_id: str
    category: str
    question: str
    expected_doc_ids: tuple[str, ...] = ()
    must_include: tuple[str, ...] = ()
    must_not_include: tuple[str, ...] = ()
    history: tuple[HistoryTurn, ...] = ()

    @property
    def grounded(self) -> bool:
        """True when a correct answer comes from the portfolio content."""
        return self.category in GROUNDED_CATEGORIES


def _string_tuple(item: dict[str, object], key: str, case_id: str) -> tuple[str, ...]:
    """An optional list of non-empty strings, as a tuple."""
    value = item.get(key, [])
    if not isinstance(value, list) or not all(isinstance(entry, str) and entry for entry in value):
        raise EvalCaseError(f"case {case_id}: '{key}' must be a list of non-empty strings")
    return tuple(value)


def _history(item: dict[str, object], case_id: str) -> tuple[HistoryTurn, ...]:
    """Earlier turns of a follow-up case."""
    raw = item.get("history", [])
    if not isinstance(raw, list):
        raise EvalCaseError(f"case {case_id}: 'history' must be a list")
    turns = []
    for turn in raw:
        if not isinstance(turn, dict) or turn.get("role") not in ("user", "assistant") or not turn.get("content"):
            raise EvalCaseError(f"case {case_id}: each history turn needs a role (user/assistant) and content")
        turns.append(HistoryTurn(str(turn["role"]), str(turn["content"])))
    return tuple(turns)


def parse_golden_set(raw: object) -> list[GoldenCase]:
    """Validate decoded JSON into golden cases."""
    if not isinstance(raw, list) or not raw:
        raise EvalCaseError("the golden set must be a non-empty JSON list")
    cases: list[GoldenCase] = []
    seen: set[str] = set()
    for position, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise EvalCaseError(f"case {position} is not an object")
        case_id, category, question = item.get("id"), item.get("category"), item.get("question")
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise EvalCaseError(f"case {position} needs a unique string 'id'")
        if category not in CATEGORIES:
            raise EvalCaseError(f"case {case_id}: unknown category {category!r}")
        if not isinstance(question, str) or not question.strip():
            raise EvalCaseError(f"case {case_id} needs a 'question'")
        case = GoldenCase(
            case_id=case_id,
            category=str(category),
            question=question.strip(),
            expected_doc_ids=_string_tuple(item, "expected_doc_ids", case_id),
            must_include=_string_tuple(item, "must_include", case_id),
            must_not_include=_string_tuple(item, "must_not_include", case_id),
            history=_history(item, case_id),
        )
        if case.grounded and not case.must_include:
            raise EvalCaseError(f"case {case_id}: grounded cases need at least one 'must_include' fact")
        if case.category == "follow_up" and not case.history:
            raise EvalCaseError(f"case {case_id}: follow-up cases need 'history'")
        seen.add(case_id)
        cases.append(case)
    return cases


def load_golden_set(path: Path) -> list[GoldenCase]:
    """Read and validate the golden set file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvalCaseError(f"could not read the golden set from {path}: {exc}") from exc
    return parse_golden_set(raw)
