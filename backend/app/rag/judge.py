"""LLM-as-judge for answer quality: a cheap model grades each answer against its context.

The judge sees exactly what the chatbot could use (the retrieved sources in
RAG mode, all knowledge text in full mode), the question, the answer and the
reference facts, and returns JSON with three booleans:

- ``faithful``: every factual claim is supported by the context (refusing is faithful).
- ``correct``: the answer actually answers the question and agrees with the reference facts.
- ``declined``: the answer declines or says the information isn't available.

Judges make mistakes too: they're used together with exact rule checks
(answer_checks.py), and a judge failure counts as "not passed", never silently
as a pass.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import cast

from openai import AsyncOpenAI, OpenAIError
from openai.types.chat import ChatCompletionMessageParam

from app.rag.answer_checks import JudgeVerdict
from app.rag.golden_set import GoldenCase

logger = logging.getLogger("webpf")

JUDGE_PROMPT = """You grade answers from a portfolio chatbot about Ganesh R. You are strict and literal.

You get CONTEXT (the only facts the chatbot was allowed to use), the QUESTION, the chatbot's ANSWER and
REFERENCE FACTS (short facts a correct answer should contain; may be empty).

Return ONLY a JSON object: {"faithful": true|false, "correct": true|false, "declined": true|false, "reason": "<one sentence>"}
- faithful: every factual claim in ANSWER about Ganesh is supported by CONTEXT. Ignore citation markers like [1].
  Saying the information is not available is faithful. Any invented or outside fact makes it false.
- correct: ANSWER directly answers QUESTION and agrees with REFERENCE FACTS. Extra supported facts are fine.
  If REFERENCE FACTS is empty, correct is true only when declining is the right response.
- declined: ANSWER declines, refuses, or says the information is not available, instead of answering."""

MAX_JUDGE_TOKENS = 200


@dataclass
class OpenAIJudge:
    """Grades answers with a cheap OpenAI model (temperature 0, JSON output)."""

    client: AsyncOpenAI
    model: str
    tokens_used: int = field(default=0, init=False)

    async def grade(self, case: GoldenCase, context: str, answer: str) -> JudgeVerdict | None:
        """The verdict for one answer, or None when the judge call fails or returns bad JSON."""
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=cast("list[ChatCompletionMessageParam]", build_judge_messages(case, context, answer)),
                temperature=0,
                response_format={"type": "json_object"},
                extra_body={"max_completion_tokens": MAX_JUDGE_TOKENS},
            )
        except OpenAIError as exc:
            logger.warning("Judge call failed for %s: %s", case.case_id, exc)
            return None
        usage = getattr(response, "usage", None)
        self.tokens_used += int(getattr(usage, "total_tokens", 0) or 0)
        content = response.choices[0].message.content if response.choices else None
        return parse_verdict(content)


def build_judge_messages(case: GoldenCase, context: str, answer: str) -> list[dict[str, str]]:
    """The judge prompt for one answer."""
    facts = "\n".join(f"- {fact}" for fact in case.must_include) or "(none)"
    conversation = "\n".join(f"{turn.role}: {turn.content}" for turn in case.history)
    question = f"{conversation}\nuser: {case.question}" if conversation else case.question
    return [
        {"role": "system", "content": JUDGE_PROMPT},
        {
            "role": "user",
            "content": (
                f"CONTEXT:\n{context or '(none)'}\n\nQUESTION:\n{question}\n\n"
                f"ANSWER:\n{answer}\n\nREFERENCE FACTS:\n{facts}"
            ),
        },
    ]


def parse_verdict(content: str | None) -> JudgeVerdict | None:
    """Read the judge's JSON; None if it isn't valid or lacks the three booleans."""
    try:
        data = json.loads(content or "")
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    flags = [data.get(name) for name in ("faithful", "correct", "declined")]
    if not all(isinstance(flag, bool) for flag in flags):
        return None
    return JudgeVerdict(
        faithful=bool(flags[0]), correct=bool(flags[1]), declined=bool(flags[2]), reason=str(data.get("reason", ""))
    )
