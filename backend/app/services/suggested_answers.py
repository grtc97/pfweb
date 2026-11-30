"""Fixed answers for the chatbot's suggested questions (no model call, zero tokens).

The answers live in ``app/content/suggested_answers.json``. A question matches
when it equals a stored question after normalisation (case, spacing and
trailing punctuation are ignored), so typing a chip's text by hand also works.
"""

import json
import logging
import re
from functools import lru_cache
from pathlib import Path

from app.core.config import BACKEND_ROOT

logger = logging.getLogger("webpf")

SUGGESTED_ANSWERS_PATH = BACKEND_ROOT / "app" / "content" / "suggested_answers.json"

_TRAILING_PUNCTUATION = re.compile(r"[\s?.!]+$")
_WHITESPACE = re.compile(r"\s+")


def normalize_question(text: str) -> str:
    """Lower-case, collapse whitespace and drop trailing ``?``/``.``/``!``."""
    collapsed = _WHITESPACE.sub(" ", text.strip().lower())
    return _TRAILING_PUNCTUATION.sub("", collapsed)


def parse_suggested_answers(raw: str) -> dict[str, str]:
    """Turn the JSON file's text into ``{normalised question: answer}``.

    Entries with a missing or blank question/answer are skipped with a warning.
    """
    data = json.loads(raw)
    answers: dict[str, str] = {}
    for entry in data.get("answers", []):
        question = str(entry.get("question", "")).strip()
        answer = str(entry.get("answer", "")).strip()
        if not question or not answer:
            logger.warning("Skipping an incomplete suggested answer entry")
            continue
        answers[normalize_question(question)] = answer
    return answers


def load_suggested_answers(path: Path = SUGGESTED_ANSWERS_PATH) -> dict[str, str]:
    """Read the answers file; any problem returns ``{}`` so chat keeps working."""
    try:
        return parse_suggested_answers(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning("Suggested answers file not found at %s", path)
    except (OSError, UnicodeDecodeError, ValueError, AttributeError):
        logger.exception("Could not read suggested answers from %s", path)
    return {}


@lru_cache
def _cached_answers() -> dict[str, str]:
    """Load the answers once per process (cache_clear() reloads them)."""
    return load_suggested_answers()


def find_suggested_answer(message: str) -> str | None:
    """Return the fixed answer for a suggested question, or None."""
    return _cached_answers().get(normalize_question(message))
