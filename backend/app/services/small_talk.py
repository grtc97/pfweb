"""Fixed replies for greetings, thanks and goodbyes (no model call, no retrieval).

Small talk has nothing to retrieve: "hello" is about as similar to the
portfolio as a weak real question, so it would either waste a model call or
trip the relevance threshold and get a confusing "not in the portfolio".
A whole-message pattern match answers it instantly for free.
"""

from __future__ import annotations

import re

GREETING_REPLY = (
    "Hi! I'm Ganesh's portfolio assistant. Ask me about his experience, projects, skills, education "
    "or job search, or try one of the suggested questions."
)
THANKS_REPLY = "You're welcome! Is there anything else you'd like to know about Ganesh's work?"
GOODBYE_REPLY = "Thanks for visiting! You can reach Ganesh on LinkedIn or through the Contact page."

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(hi+|hello+|hey+|hiya|yo|greetings|good (morning|afternoon|evening)|"
            r"who are you|what are you|what can you do|what do you do|help)( there)?",
        ),
        GREETING_REPLY,
    ),
    (re.compile(r"(thanks?|thank you|thx|ty|cheers|great|ok(ay)?|cool|nice|got it)( (so much|a lot))?"), THANKS_REPLY),
    (re.compile(r"(bye+|goodbye|see you|see ya|good night)"), GOODBYE_REPLY),
)


def normalize(message: str) -> str:
    """Lowercase, drop punctuation and emoji, and collapse spaces."""
    return " ".join(re.sub(r"[^a-z' ]+", " ", message.lower()).split())


def small_talk_reply(message: str) -> str | None:
    """The fixed reply when the whole message is small talk, else None."""
    text = normalize(message)
    for pattern, reply in _PATTERNS:
        if pattern.fullmatch(text):
            return reply
    return None
