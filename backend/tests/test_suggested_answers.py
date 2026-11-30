"""Tests for the fixed answers to the chatbot's suggested questions."""

import ast
import re
from pathlib import Path

import pytest

from app.services import suggested_answers
from app.services.chat_content_service import load_chat_content
from app.services.openai_service import is_compensation_question
from app.services.suggested_answers import (
    find_suggested_answer,
    load_suggested_answers,
    normalize_question,
    parse_suggested_answers,
)

WIDGET_PATH = Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "ChatbotWidget.tsx"


def _widget_prompts() -> list[str]:
    """The SUGGESTED_PROMPTS strings from the chat widget's source."""
    source = WIDGET_PATH.read_text(encoding="utf-8")
    block = re.search(r"SUGGESTED_PROMPTS\s*=\s*(\[.*?\])", source, re.DOTALL)
    assert block, "SUGGESTED_PROMPTS not found in ChatbotWidget.tsx"
    prompts = ast.literal_eval(block.group(1))
    assert prompts and all(isinstance(prompt, str) for prompt in prompts)
    return prompts


@pytest.mark.skipif(not WIDGET_PATH.exists(), reason="frontend source not present")
def test_every_suggested_question_chip_has_a_fixed_answer() -> None:
    missing = [prompt for prompt in _widget_prompts() if find_suggested_answer(prompt) is None]

    assert missing == [], f"Add answers for these chips to suggested_answers.json: {missing}"


def test_fixed_answers_stick_to_the_portfolio_rules() -> None:
    content = load_chat_content()
    answers = load_suggested_answers()

    assert answers
    for answer in answers.values():
        assert "Ganesh" in answer  # third person, like the model's answers
        assert not re.search(r"\bI\b", answer)
        assert not is_compensation_question(answer)
    job_answer = find_suggested_answer("Are you looking for a new full-time role?") or ""
    for fact in ["Pune", "remote", "immediately", "notice period"]:
        assert fact in job_answer and fact.lower() in content.lower()


@pytest.mark.parametrize(
    "variant",
    [
        "Are you looking for a new full-time role?",
        "  are you looking for a new   FULL-TIME role  ",
        "Are you looking for a new full-time role!!",
    ],
)
def test_matching_ignores_case_spacing_and_trailing_punctuation(variant: str) -> None:
    assert find_suggested_answer(variant) is not None


def test_other_questions_have_no_fixed_answer() -> None:
    assert find_suggested_answer("Are you looking for a new part-time role?") is None
    assert normalize_question("  What   AI projects?? ") == "what ai projects"


def test_incomplete_entries_are_skipped() -> None:
    raw = '{"answers": [{"question": "Q?", "answer": "A."}, {"question": "", "answer": "x"}, {"question": "R"}]}'

    assert parse_suggested_answers(raw) == {"q": "A."}


def test_a_missing_or_broken_file_means_no_fixed_answers(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")

    assert load_suggested_answers(tmp_path / "missing.json") == {}
    assert load_suggested_answers(broken) == {}


def test_answers_are_loaded_once_and_can_be_reloaded() -> None:
    suggested_answers._cached_answers.cache_clear()

    assert suggested_answers._cached_answers() is suggested_answers._cached_answers()
