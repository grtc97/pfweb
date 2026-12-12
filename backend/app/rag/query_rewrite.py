"""Turn a follow-up question into a standalone search query, only when needed.

"What about the second one?" can't be searched on its own. When a question
looks like a follow-up (and there is history), a cheap non-reasoning model
rewrites it using the recent conversation. Every other question is searched
as typed: no extra call, no extra latency.

If the rewrite call fails or times out, the query falls back to the
previous question plus the new one, which keeps most of the context for free.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, cast

from openai import AsyncOpenAI, OpenAIError
from openai.types.chat import ChatCompletionMessageParam

logger = logging.getLogger("webpf")

# Words that point back at something said earlier. "he/his/him" are not here:
# in this chat they always mean Ganesh, so they don't make a question a follow-up.
_REFERRING_WORDS = frozenset(
    {"it", "its", "that", "this", "those", "these", "they", "them", "their", "there", "one", "ones", "former", "latter"}
)
_FOLLOW_UP_OPENERS = (
    "what about",
    "how about",
    "and ",
    "also",
    "tell me more",
    "more about",
    "more details",
    "why",
    "how so",
    "which one",
    "same for",
)
# Questions this short rarely stand on their own ("And AWS?", "Where?").
_SHORT_QUESTION_WORDS = 3
# Recent turns given to the rewriter (it needs the topic, not the whole chat).
_REWRITE_HISTORY_MESSAGES = 4
_MAX_REWRITE_TOKENS = 60
_CITATION_PATTERN = re.compile(r"\s*\[\d+\]")

REWRITE_PROMPT = """Rewrite the user's last question as one standalone search query about Ganesh R's portfolio \
(his experience, projects, skills, education or job search).
Use the conversation only to resolve what the question refers to. Keep names, tools and companies exactly as written.
Reply with the query only: no quotes, no explanation. If the question already stands on its own, repeat it unchanged."""


class HistoryMessage(Protocol):
    """Anything with a chat ``role`` and ``content`` (e.g. the API's ChatMessage)."""

    @property
    def role(self) -> str:
        """``user`` or ``assistant``."""
        ...

    @property
    def content(self) -> str:
        """The message text."""
        ...


@dataclass(frozen=True)
class RewriteResult:
    """The query to search with, how it was made, and the model tokens it cost."""

    query: str
    method: str  # "original" | "rewritten" | "heuristic"
    tokens: int = 0


def strip_citations(text: str) -> str:
    """Remove ``[n]`` citation markers (they refer to sources of an earlier turn)."""
    return _CITATION_PATTERN.sub("", text)


def looks_like_follow_up(message: str) -> bool:
    """True when the question probably depends on earlier turns to make sense."""
    lowered = message.strip().lower()
    words = re.findall(r"[a-z0-9']+", lowered)
    if not words:
        return False
    if len(words) <= _SHORT_QUESTION_WORDS:
        return True
    if lowered.startswith(_FOLLOW_UP_OPENERS):
        return True
    return any(word in _REFERRING_WORDS for word in words)


def last_user_question(history: Sequence[HistoryMessage]) -> str:
    """The most recent earlier question from the visitor, or ""."""
    return next((item.content.strip() for item in reversed(history) if item.role == "user"), "")


def heuristic_query(message: str, history: Sequence[HistoryMessage]) -> str:
    """Free fallback: the previous question followed by the new one."""
    previous = last_user_question(history)
    return f"{previous} {message}".strip() if previous else message


def build_rewrite_messages(message: str, history: Sequence[HistoryMessage]) -> list[dict[str, str]]:
    """Prompt for the rewriter: rules, the last few turns (without citations), then the question."""
    turns = [f"{item.role}: {strip_citations(item.content).strip()}" for item in history[-_REWRITE_HISTORY_MESSAGES:]]
    conversation = "\n".join(turns) or "(no earlier messages)"
    return [
        {"role": "system", "content": REWRITE_PROMPT},
        {"role": "user", "content": f"Conversation:\n{conversation}\n\nLast question: {message}"},
    ]


def clean_rewrite(text: str | None, fallback: str) -> str:
    """The model's query, trimmed of quotes; ``fallback`` when it's empty or runs on too long."""
    query = (text or "").strip().strip('"').strip("'").strip()
    if not query or len(query) > 300:
        return fallback
    return query


async def rewrite_query(
    client: AsyncOpenAI,
    model: str,
    message: str,
    history: Sequence[HistoryMessage],
    timeout_seconds: float,
) -> RewriteResult:
    """The query to search for ``message``: as typed, rewritten, or the free heuristic."""
    if not history or not looks_like_follow_up(message):
        return RewriteResult(message, "original")
    fallback = heuristic_query(message, history)
    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                messages=cast("list[ChatCompletionMessageParam]", build_rewrite_messages(message, history)),
                temperature=0,
                extra_body={"max_completion_tokens": _MAX_REWRITE_TOKENS},
            ),
            timeout=timeout_seconds,
        )
    except (TimeoutError, OpenAIError) as exc:
        logger.warning("Query rewrite failed (%s); using the previous question as context", type(exc).__name__)
        return RewriteResult(fallback, "heuristic")
    content = response.choices[0].message.content if response.choices else None
    usage = getattr(response, "usage", None)
    tokens = int(getattr(usage, "total_tokens", 0) or 0)
    return RewriteResult(clean_rewrite(content, fallback), "rewritten", tokens)
