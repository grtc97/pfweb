"""Tests for the answer-eval runner, metrics, reports and CLI (offline: fake answerers and judges)."""

import json
import os
from pathlib import Path

import pytest

os.environ["CHAT_MODE"] = "mock"

from app.rag import answer_eval, cli
from app.rag.answer_checks import JudgeVerdict
from app.rag.answer_eval import (
    Answered,
    PipelineAnswerer,
    eval_settings,
    evaluate_case,
    failure_reason,
    percentile,
    render_markdown,
    run_mode,
    sample_per_category,
    summarize,
)
from app.rag.golden_set import GoldenCase, HistoryTurn
from app.rag.retriever import RetrievalOutcome, Source
from app.services import openai_service
from app.services.usage_budget import token_budget

GROUNDED = GoldenCase("jet", "answerable", "What did he do at JetSynthesys?", ("jetsynthesys",), ("Wakau",))
UNKNOWN = GoldenCase("visa", "unanswerable", "What is his visa status?")
OFF = GoldenCase("joke", "off_topic", "Tell me a joke.")
SOURCE = Source(1, "jetsynthesys", "jetsynthesys#0", "JetSynthesys", "Experience", "/experience", "H", "Built Wakau.")


class FakeAnswerer:
    """Answers from a fixed table; can raise for one case."""

    def __init__(self, table: dict[str, Answered], fail: str = "") -> None:
        self.table, self.fail = table, fail

    async def answer(self, case: GoldenCase) -> Answered:
        if case.case_id == self.fail:
            raise RuntimeError("pipeline broke")
        token_budget.record(100)
        return self.table[case.case_id]


class FakeJudge:
    def __init__(self, verdict: JudgeVerdict | None) -> None:
        self.verdict = verdict
        self.tokens_used = 0
        self.calls: list[str] = []

    async def grade(self, case: GoldenCase, context: str, answer: str) -> JudgeVerdict | None:
        self.calls.append(case.case_id)
        return self.verdict


def _answered(
    answer: str, source: str = "llm", model: str | None = "gpt", sources: tuple[Source, ...] = ()
) -> Answered:
    return Answered(answer, source, model, sources, "context", 120)


GOOD = JudgeVerdict(True, True, False, "fine")
TABLE = {
    "jet": _answered("He built the Wakau recommender [1].", sources=(SOURCE,)),
    "visa": _answered("I don't have that information in Ganesh's portfolio."),
    "joke": _answered("I couldn't find anything about that in Ganesh's portfolio.", "abstain", None),
}


@pytest.mark.asyncio
async def test_evaluate_case_passes_a_good_grounded_answer() -> None:
    judge = FakeJudge(GOOD)

    result = await evaluate_case(GROUNDED, "rag", FakeAnswerer(TABLE), judge)

    assert result.passed and result.cited == (1,) and result.source_doc_ids == ("jetsynthesys",)
    assert judge.calls == ["jet"]


@pytest.mark.asyncio
async def test_fixed_replies_are_not_judged() -> None:
    judge = FakeJudge(GOOD)

    result = await evaluate_case(OFF, "rag", FakeAnswerer(TABLE), judge)

    assert result.passed and judge.calls == []


@pytest.mark.asyncio
async def test_failures_become_failed_results() -> None:
    broken = await evaluate_case(GROUNDED, "rag", FakeAnswerer(TABLE, fail="jet"), None)
    judge_down = await evaluate_case(GROUNDED, "rag", FakeAnswerer(TABLE), FakeJudge(None))
    fallback = await evaluate_case(GROUNDED, "full", FakeAnswerer({"jet": _answered("Wakau", "fallback", None)}), None)

    assert not broken.passed and "pipeline broke" in broken.error
    assert not judge_down.passed and judge_down.judge_failed
    assert not fallback.passed
    assert "pipeline broke" in failure_reason(broken)
    assert "judge failed" in failure_reason(judge_down)
    assert "fallback" in failure_reason(fallback)


@pytest.mark.asyncio
async def test_run_mode_counts_tokens_and_restores_settings() -> None:
    settings = answer_eval.settings
    before = (settings.rag_enabled, settings.chat_mode, settings.chat_daily_token_budget)

    results, tokens = await run_mode(
        [GROUNDED, UNKNOWN, OFF], "rag", FakeAnswerer(TABLE), FakeJudge(GOOD), concurrency=2
    )

    assert [result.case_id for result in results] == ["jet", "visa", "joke"]
    assert tokens == 300
    assert (settings.rag_enabled, settings.chat_mode, settings.chat_daily_token_budget) == before


def test_eval_settings_switches_mode_and_lifts_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = answer_eval.settings
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    with eval_settings("full"):
        assert (settings.rag_enabled, settings.chat_mode, settings.chat_daily_token_budget) == (False, "openai", 0)
        assert settings.gemini_api_key == ""  # evals measure OpenAI and never spend Gemini credit
    assert settings.gemini_api_key == "gemini-test"


@pytest.mark.asyncio
async def test_summarize_and_render() -> None:
    results, tokens = await run_mode([GROUNDED, UNKNOWN, OFF], "rag", FakeAnswerer(TABLE), FakeJudge(GOOD))

    summary = summarize(results, tokens)
    markdown = render_markdown({"rag": summary}, {"rag": results}, {"cases": 3})

    assert summary["overall"]["passed"] == 3 and summary["overall"]["total"] == 3
    assert summary["by_category"]["answerable"]["rate"] == 1.0
    assert summary["refusal_accuracy"]["total"] == 2
    assert summary["model_answers"] == 2 and summary["avg_tokens_per_model_answer"] == 150
    assert "| Overall pass | 100%" in markdown and "## Failed cases (rag): 0" in markdown


def test_percentile_and_sampling() -> None:
    assert percentile([], 0.5) is None
    assert percentile([100, 300, 200], 0.5) == 200
    cases = [GoldenCase(f"a{n}", "off_topic", "Q") for n in range(5)] + [UNKNOWN]
    assert [case.case_id for case in sample_per_category(cases, 2)] == ["a0", "a1", "visa"]
    assert len(sample_per_category(cases, None)) == 6


def test_render_lists_failures_with_reasons() -> None:
    import asyncio

    bad = {"jet": _answered("He worked somewhere.", sources=(SOURCE,))}
    results, _ = asyncio.run(run_mode([GROUNDED], "rag", FakeAnswerer(bad), None))

    markdown = render_markdown({"rag": summarize(results, 0)}, {"rag": results}, {})

    assert "`jet` (answerable): missing ['Wakau']" in markdown


# --- the real pipeline answerer ----------------------------------------------------------


def _obj(name: str, **attrs: object) -> object:
    return type(name, (), attrs)()


class _Completions:
    async def create(self, **_kwargs: object) -> object:
        message = _obj("Message", content="He built Wakau [1].")
        return _obj("Completion", choices=[_obj("Choice", message=message, finish_reason="stop")], usage=None)


class _Retriever:
    async def retrieve(self, message: str, history: object, trace: object = None) -> RetrievalOutcome:
        return RetrievalOutcome(status="ok", sources=(SOURCE,))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["rag", "full"])
async def test_pipeline_answerer_returns_what_the_model_saw(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_service.settings, "openai_api_key", "sk-test")
    client = _obj("Client", chat=_obj("Chat", completions=_Completions()))
    monkeypatch.setattr(openai_service, "_get_client", lambda: client)
    monkeypatch.setattr(openai_service, "get_retriever", lambda: _Retriever())
    case = GoldenCase("f", "follow_up", "And there?", must_include=("Wakau",), history=(HistoryTurn("user", "Where?"),))

    # Some test modules replace the settings object; change the one the chat service reads.
    with eval_settings(mode, openai_service.settings):  # type: ignore[arg-type]
        answered = await PipelineAnswerer().answer(case)

    assert answered.answer == "He built Wakau [1]." and answered.source == "llm"
    if mode == "rag":
        assert answered.context.startswith("<sources>") and answered.sources == (SOURCE,)
    else:
        assert "# Experience" in answered.context and answered.sources == ()


@pytest.mark.asyncio
async def test_pipeline_answerer_fixed_reply_has_no_context(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_service.settings, "openai_api_key", "sk-test")
    with eval_settings("rag", openai_service.settings):
        answered = await PipelineAnswerer().answer(GoldenCase("s", "salary", "What is his salary?"))

    assert answered.source == "guard" and answered.context == ""


# --- CLI ---------------------------------------------------------------------------------


def test_cli_eval_answers_writes_reports(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cli.settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(cli, "load_golden_set", lambda _path: [GROUNDED, UNKNOWN, OFF])
    monkeypatch.setattr(cli, "PipelineAnswerer", lambda: FakeAnswerer(TABLE))

    code = cli.main(["eval-answers", "--mode", "full", "--no-judge", "--report-dir", str(tmp_path)])

    assert code == 0
    [markdown] = list(tmp_path.glob("answer-eval-*.md"))
    assert "| Overall pass |" in markdown.read_text(encoding="utf-8")
    report = json.loads(markdown.with_suffix(".json").read_text(encoding="utf-8"))
    assert report["meta"]["judge"] == "off" and len(report["results"]["full"]) == 3


def test_cli_eval_answers_builds_a_local_index_for_rag(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    built: list[Path] = []
    monkeypatch.setattr(cli.settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(cli.settings, "qdrant_url", "")
    monkeypatch.setattr(cli, "load_golden_set", lambda _path: [GROUNDED])
    monkeypatch.setattr(cli, "PipelineAnswerer", lambda: FakeAnswerer(TABLE, fail="jet"))
    monkeypatch.setattr(
        cli,
        "build_local_index",
        lambda folder: (
            built.append(folder) or type("R", (), {"new_collection": "portfolio_v1", "evaluation": {"hit_rate": 1.0}})()
        ),
    )
    monkeypatch.setattr(cli, "local_retriever", lambda folder: None)

    code = cli.main(["eval-answers", "--mode", "rag", "--no-judge", "--sample", "1", "--report-dir", str(tmp_path)])

    assert code == 1  # the one case errored
    assert built and "local (portfolio_v1" in next(tmp_path.glob("*.md")).read_text(encoding="utf-8")


def test_cli_eval_answers_needs_an_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.settings, "openai_api_key", "")

    assert cli.main(["eval-answers"]) == 2


def test_cli_eval_answers_live_index_needs_qdrant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(cli, "load_golden_set", lambda _path: [GROUNDED])
    monkeypatch.setattr(cli, "get_retriever", lambda: None)

    assert cli.main(["eval-answers", "--mode", "rag", "--index", "live", "--no-judge"]) == 2
