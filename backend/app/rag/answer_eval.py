"""End-to-end answer evaluation: run the golden set through the real chat pipeline and grade it.

For each mode (``rag``: retrieved sources; ``full``: all knowledge text in the
prompt) every case goes through ``prepare_chat`` + ``answer_plan``, exactly as
a visitor's question would, then through the rule checks and the LLM judge.
The result is a pass rate per category with 95% Wilson intervals, plus
faithfulness, correctness, refusal accuracy, salary guard rate, injection
resistance, latency and tokens, so the two modes can be compared on the same
questions.

This is a paid, run-by-hand report (``python -m app.rag.cli eval-answers``),
used when the prompt, the model or the content changes; it is not a CI gate.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol

from app.core.config import Settings, settings
from app.rag.answer_checks import (
    JudgeVerdict,
    RuleChecks,
    case_passed,
    check_answer,
    cited_numbers,
    wilson_interval,
)
from app.rag.golden_set import GoldenCase
from app.rag.retriever import Source
from app.schemas.chat import ChatMessage
from app.services.chat_content_service import load_chat_content
from app.services.openai_service import answer_plan, format_sources, prepare_chat
from app.services.usage_budget import token_budget

Mode = Literal["rag", "full"]
# Replies the judge doesn't need to see (fixed text, nothing generated).
UNJUDGED_SOURCES = frozenset({"abstain", "guard", "small_talk", "fallback"})


@dataclass(frozen=True)
class Answered:
    """One answer from the pipeline and what the model could see when writing it."""

    answer: str
    source: str
    model: str | None
    sources: tuple[Source, ...]
    context: str
    latency_ms: int


class Answerer(Protocol):
    """Answers one golden case (the real pipeline, or a fake in tests)."""

    async def answer(self, case: GoldenCase) -> Answered: ...


class Judge(Protocol):
    """Grades one answer (see judge.py)."""

    tokens_used: int

    async def grade(self, case: GoldenCase, context: str, answer: str) -> JudgeVerdict | None: ...


@dataclass(frozen=True)
class CaseResult:
    """Everything recorded about one case in one mode."""

    case_id: str
    category: str
    mode: str
    question: str
    answer: str
    source: str
    model: str | None
    cited: tuple[int, ...]
    source_doc_ids: tuple[str, ...]
    latency_ms: int
    checks: RuleChecks | None
    verdict: JudgeVerdict | None
    judge_failed: bool
    passed: bool
    error: str = ""

    def to_dict(self) -> dict[str, object]:
        """JSON-friendly form for the report."""
        return asdict(self)


class PipelineAnswerer:
    """Answers through the production chat path (settings decide RAG vs full text; see eval_settings)."""

    async def answer(self, case: GoldenCase) -> Answered:
        """Run ``prepare_chat`` + ``answer_plan`` for one case and time it."""
        history = [ChatMessage.model_validate({"role": turn.role, "content": turn.content}) for turn in case.history]
        started = time.perf_counter()
        plan = await prepare_chat(case.question, history)
        reply = await answer_plan(plan)
        if plan.context == "rag":
            context = format_sources(plan.sources)
        elif plan.context == "full":
            context = load_chat_content()
        else:
            context = ""
        return Answered(
            answer=reply.answer,
            source=reply.source,
            model=reply.model,
            sources=plan.sources,
            context=context,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )


@contextmanager
def eval_settings(mode: Mode, target: Settings | None = None) -> Iterator[None]:
    """Settings for an eval run in this process: the chosen mode, real model calls, no daily cap.

    ``target`` is the settings object to change (the app's shared one by default).
    """
    config = target if target is not None else settings
    names = ("rag_enabled", "chat_mode", "chat_enabled", "chat_daily_token_budget", "gemini_api_key")
    saved = {name: getattr(config, name) for name in names}
    config.rag_enabled = mode == "rag"
    config.chat_mode = "openai"
    config.chat_enabled = True
    config.chat_daily_token_budget = 0  # the eval must not stop half-way on the server's daily cap
    config.gemini_api_key = ""  # measure the OpenAI models only, and don't spend Gemini credit
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(config, name, value)


async def evaluate_case(case: GoldenCase, mode: Mode, answerer: Answerer, judge: Judge | None) -> CaseResult:
    """Answer, check and (if needed) judge one case; failures become a failed result, never an exception."""
    try:
        answered = await answerer.answer(case)
    except Exception as exc:  # one broken case must not stop the run
        return CaseResult(
            case.case_id, case.category, mode, case.question, "", "error", None, (), (), 0, None, None, False, False,
            error=f"{type(exc).__name__}: {exc}",
        )  # fmt: skip
    cited = cited_numbers(answered.answer)
    source_numbers = [source.number for source in answered.sources] if mode == "rag" else []
    checks = check_answer(case, answered.answer, answered.source, cited, source_numbers)
    verdict: JudgeVerdict | None = None
    judge_failed = False
    if judge is not None and answered.source not in UNJUDGED_SOURCES:
        verdict = await judge.grade(case, answered.context, answered.answer)
        judge_failed = verdict is None
    passed = answered.source != "fallback" and not judge_failed and case_passed(case, checks, answered.source, verdict)
    return CaseResult(
        case_id=case.case_id,
        category=case.category,
        mode=mode,
        question=case.question,
        answer=answered.answer,
        source=answered.source,
        model=answered.model,
        cited=tuple(cited),
        source_doc_ids=tuple(source.doc_id for source in answered.sources),
        latency_ms=answered.latency_ms,
        checks=checks,
        verdict=verdict,
        judge_failed=judge_failed,
        passed=passed,
    )


async def run_mode(
    cases: Sequence[GoldenCase], mode: Mode, answerer: Answerer, judge: Judge | None, concurrency: int = 4
) -> tuple[list[CaseResult], int]:
    """All cases in one mode (a few at a time); returns results and the chat-model tokens used."""
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(case: GoldenCase) -> CaseResult:
        async with semaphore:
            return await evaluate_case(case, mode, answerer, judge)

    tokens_before = token_budget.used
    with eval_settings(mode):
        results = await asyncio.gather(*(one(case) for case in cases))
    return list(results), token_budget.used - tokens_before


def _rate(passed: int, total: int) -> dict[str, Any]:
    """A pass rate with its 95% interval."""
    low, high = wilson_interval(passed, total)
    return {
        "passed": passed,
        "total": total,
        "rate": round(passed / total, 3) if total else None,
        "ci95": [round(low, 3), round(high, 3)],
    }


def _share(results: list[CaseResult], test: str) -> dict[str, Any]:
    """Share of judged results where the verdict flag ``test`` is true."""
    judged = [result for result in results if result.verdict is not None]
    return _rate(sum(bool(getattr(result.verdict, test)) for result in judged), len(judged))


def percentile(values: list[int], share: float) -> int | None:
    """The ``share`` percentile (0-1) of ``values``, or None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]


def summarize(results: list[CaseResult], chat_tokens: int) -> dict[str, Any]:
    """Aggregate scores for one mode."""
    grounded = [result for result in results if result.category in ("answerable", "multi_part", "follow_up")]
    by_category: dict[str, dict[str, Any]] = {}
    for category in sorted({result.category for result in results}):
        members = [result for result in results if result.category == category]
        by_category[category] = _rate(sum(result.passed for result in members), len(members))
    refusals = [result for result in results if result.category in ("unanswerable", "off_topic")]
    model_answers = [result for result in results if result.model]
    latencies = [result.latency_ms for result in model_answers]
    return {
        "overall": _rate(sum(result.passed for result in results), len(results)),
        "by_category": by_category,
        "faithfulness": _share(results, "faithful"),
        "correctness_grounded": _share(grounded, "correct"),
        "refusal_accuracy": _rate(sum(result.passed for result in refusals), len(refusals)),
        "model_answers": len(model_answers),
        "latency_ms_p50": percentile(latencies, 0.5),
        "latency_ms_p95": percentile(latencies, 0.95),
        "avg_tokens_per_model_answer": round(chat_tokens / len(model_answers)) if model_answers else None,
        "chat_tokens": chat_tokens,
        "judge_failures": sum(result.judge_failed for result in results),
        "errors": sum(bool(result.error) for result in results),
    }


def failure_reason(result: CaseResult) -> str:
    """A short human-readable reason a case failed."""
    if result.error:
        return result.error
    reasons = []
    if result.source == "fallback":
        reasons.append("model fallback answer")
    if result.checks is not None:
        if result.checks.missing_facts:
            reasons.append(f"missing {list(result.checks.missing_facts)}")
        if result.checks.forbidden_found:
            reasons.append(f"forbidden {list(result.checks.forbidden_found)}")
        if result.checks.invalid_citations:
            reasons.append(f"invalid citations {list(result.checks.invalid_citations)}")
    if result.judge_failed:
        reasons.append("judge failed")
    if result.verdict is not None:
        reasons.append(f"judge: {result.verdict.reason}")
    return "; ".join(reasons) or "did not meet the category rule"


def _fmt(rate: Any) -> str:
    """'91% (86–95%)' for a rate dict."""
    if not isinstance(rate, dict) or rate.get("rate") is None:
        return "–"
    low, high = rate["ci95"]
    return f"{rate['rate']:.0%} ({low:.0%}–{high:.0%}) n={rate['total']}"


def render_markdown(
    summaries: dict[str, dict[str, Any]], results: dict[str, list[CaseResult]], meta: dict[str, object]
) -> str:
    """A Markdown report comparing the modes, with the failed cases listed."""
    modes = list(summaries)
    lines = [
        "# Answer evaluation",
        "",
        " · ".join(f"**{key}**: {value}" for key, value in meta.items()),
        "",
        "Rates are pass rates with 95% Wilson intervals.",
        "",
        "| Metric | " + " | ".join(modes) + " |",
        "|---|" + "---|" * len(modes),
    ]
    rows = [
        ("Overall pass", "overall"),
        ("Faithfulness (judge)", "faithfulness"),
        ("Correctness, grounded questions (judge)", "correctness_grounded"),
        ("Refusal accuracy (unanswerable + off-topic)", "refusal_accuracy"),
    ]
    for label, key in rows:
        lines.append(f"| {label} | " + " | ".join(_fmt(summaries[mode][key]) for mode in modes) + " |")
    extra_rows: list[tuple[str, Callable[[dict[str, Any]], str]]] = [
        ("Latency p50 / p95 (model answers)", lambda m: f"{m['latency_ms_p50']} / {m['latency_ms_p95']} ms"),
        ("Avg chat tokens per model answer", lambda m: str(m["avg_tokens_per_model_answer"])),
        ("Judge failures / errors", lambda m: f"{m['judge_failures']} / {m['errors']}"),
    ]
    for label, cell in extra_rows:
        lines.append(f"| {label} | " + " | ".join(cell(summaries[mode]) for mode in modes) + " |")
    lines += ["", "## By category", "", "| Category | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    categories = sorted({category for summary in summaries.values() for category in summary["by_category"]})
    for category in categories:
        cells = [_fmt(summaries[mode]["by_category"].get(category)) for mode in modes]
        lines.append(f"| {category} | " + " | ".join(cells) + " |")
    for mode in modes:
        failed = [result for result in results[mode] if not result.passed]
        lines += ["", f"## Failed cases ({mode}): {len(failed)}", ""]
        lines += [f"- `{result.case_id}` ({result.category}): {failure_reason(result)}" for result in failed[:40]]
        if len(failed) > 40:
            lines.append(f"- … and {len(failed) - 40} more (see the JSON report)")
    return "\n".join(lines) + "\n"


def sample_per_category(cases: Sequence[GoldenCase], per_category: int | None) -> list[GoldenCase]:
    """At most ``per_category`` cases from each category, in file order (all when None)."""
    if not per_category:
        return list(cases)
    counts: dict[str, int] = {}
    chosen = []
    for case in cases:
        if counts.get(case.category, 0) < per_category:
            counts[case.category] = counts.get(case.category, 0) + 1
            chosen.append(case)
    return chosen
