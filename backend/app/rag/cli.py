"""Command-line tools for the knowledge base and the vector store.

Run from the backend folder:

    python -m app.rag.cli check-content      # parse every knowledge file; exit 1 if any is skipped
    python -m app.rag.cli status             # Qdrant reachability, live index, versions, chunk count
    python -m app.rag.cli ingest --dry-run   # what would be (re-)embedded; no paid calls, no writes
    python -m app.rag.cli ingest             # build, evaluate and release a new index version
    python -m app.rag.cli ingest --force     # same, even if nothing changed
    python -m app.rag.cli ingest --report r.json   # also write the JSON report to a file
    python -m app.rag.cli eval-retrieval     # score the live index on the eval cases
    python -m app.rag.cli rollback           # point the alias back at the previous version
    python -m app.rag.cli rollback --to 3    # ... or at a specific version
    python -m app.rag.cli eval-answers --sample 3      # answer quality on 3 cases per category (paid)
    python -m app.rag.cli eval-answers                 # full golden set, RAG vs full-context (paid)

Costs: ``ingest`` embeds only new or changed chunks with OpenAI (a fraction of
a cent for this site); ``ingest`` and ``eval-retrieval`` also embed the eval
questions (a few hundred tokens). ``eval-answers`` calls the chat model and the
judge model once per case and mode (see DOCUMENTATION.md for an estimate).
Everything else is free.

Exit codes: 0 success, 1 a check failed or the new index was rejected,
2 bad arguments or configuration.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from qdrant_client import QdrantClient

from app.core import tracing
from app.core.config import BACKEND_ROOT, settings
from app.core.logging_config import configure_logging
from app.rag.answer_eval import (
    CaseResult,
    Mode,
    PipelineAnswerer,
    render_markdown,
    run_mode,
    sample_per_category,
    summarize,
)
from app.rag.documents import find_document_files, load_documents
from app.rag.embeddings import (
    EmbeddingError,
    EmbeddingNotConfiguredError,
    estimate_embedding_cost_usd,
    openai_dense_encoder_from_settings,
    sparse_encoder_from_settings,
)
from app.rag.evaluation import EvalCaseError, evaluate_retrieval, load_cases
from app.rag.golden_set import GoldenCase, load_golden_set
from app.rag.ingestion import IngestionConfig, IngestionError, run_ingestion
from app.rag.judge import OpenAIJudge
from app.rag.local_index import build_local_index, local_retriever
from app.rag.retriever import get_retriever, reset_retriever
from app.rag.vector_store import (
    VectorStoreError,
    VectorStoreNotConfiguredError,
    activate_collection,
    active_collection,
    client_from_settings,
    collection_name,
    get_store_status,
    index_spec_from_settings,
    list_versions,
    parse_version,
)
from app.services.chat_content_service import load_knowledge_documents, resolve_content_dir

logger = logging.getLogger("webpf")

EXIT_OK, EXIT_FAILED, EXIT_CONFIG = 0, 1, 2


def _print_json(data: object) -> None:
    """Pretty-print ``data`` as JSON on stdout."""
    print(json.dumps(data, indent=2, default=str))


def _eval_cases_path() -> Path:
    """RAG_EVAL_CASES_PATH, resolved against the backend folder when relative."""
    path = Path(settings.rag_eval_cases_path)
    return path if path.is_absolute() else BACKEND_ROOT / path


def check_content(_args: argparse.Namespace) -> int:
    """Load the knowledge folder and report it; 1 when any file was skipped or none exist."""
    folder = resolve_content_dir()
    files = find_document_files(folder)
    documents = load_documents(folder)
    for document in documents:
        print(f"ok   {document.source_path:<60} {document.doc_type:<12} {document.doc_id}")
    skipped = len(files) - len(documents)
    print(f"\n{len(documents)} document(s) loaded from {folder}, {skipped} skipped.")
    if not documents:
        print("No knowledge documents found.", file=sys.stderr)
        return EXIT_FAILED
    if skipped:
        print("Some files were skipped; the warnings above say why.", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


def show_status(_args: argparse.Namespace) -> int:
    """Print the vector store status as JSON; 1 when it is not configured or unreachable."""
    try:
        client: QdrantClient | None = client_from_settings()
    except VectorStoreNotConfiguredError:
        client = None
    try:
        status = get_store_status(client, settings.qdrant_collection_alias)
    finally:
        if client is not None:
            client.close()
    _print_json(asdict(status))
    return EXIT_OK if status.reachable else EXIT_FAILED


def ingest(args: argparse.Namespace) -> int:
    """Build, evaluate and (if it passes) release a new index version."""
    documents = load_knowledge_documents()
    cases = load_cases(_eval_cases_path())
    client = client_from_settings()
    try:
        report = run_ingestion(
            client,
            documents,
            cases,
            openai_dense_encoder_from_settings(),
            sparse_encoder_from_settings(),
            index_spec_from_settings(),
            IngestionConfig.from_settings(),
            force=args.force,
            dry_run=args.dry_run,
        )
    finally:
        client.close()
    _print_json(report.summary())
    if args.report:
        Path(args.report).write_text(json.dumps(report.summary(), indent=2, default=str) + "\n", encoding="utf-8")
    return EXIT_FAILED if report.status == "rejected" else EXIT_OK


def eval_retrieval(_args: argparse.Namespace) -> int:
    """Score the live index on the eval cases; 1 when it is below the configured floors."""
    cases = load_cases(_eval_cases_path())
    dense = openai_dense_encoder_from_settings()
    client = client_from_settings()
    try:
        live = active_collection(client, settings.qdrant_collection_alias)
        if live is None:
            print("No live index yet; run `ingest` first.", file=sys.stderr)
            return EXIT_FAILED
        report = evaluate_retrieval(
            client,
            live,
            cases,
            dense,
            sparse_encoder_from_settings(),
            settings.rag_eval_top_k,
            settings.rag_prefetch_limit,
        )
    finally:
        client.close()
    summary = report.summary()
    summary["collection"] = live
    summary["estimated_embedding_cost_usd"] = round(estimate_embedding_cost_usd(dense.tokens_used), 6)
    _print_json(summary)
    return EXIT_OK if report.passes(settings.rag_eval_min_hit_rate, settings.rag_eval_min_mrr) else EXIT_FAILED


def choose_rollback_target(versions: list[int], live_version: int | None, to_version: int | None) -> int:
    """The version to roll back to: ``to_version`` if given, else the newest one older than the live one."""
    if to_version is not None:
        if to_version not in versions:
            raise VectorStoreError(f"version {to_version} does not exist (have: {versions})")
        return to_version
    older = [version for version in versions if live_version is None or version < live_version]
    if not older:
        raise VectorStoreError("there is no older version to roll back to")
    return older[-1]


def rollback(args: argparse.Namespace) -> int:
    """Point the alias at an older index version (or a chosen one)."""
    alias = settings.qdrant_collection_alias
    client = client_from_settings()
    try:
        live = active_collection(client, alias)
        target = choose_rollback_target(
            list_versions(client, alias), parse_version(alias, live) if live else None, args.to
        )
        name = collection_name(alias, target)
        activate_collection(client, alias, name)
    finally:
        client.close()
    _print_json({"alias": alias, "now_live": name, "was_live": live})
    return EXIT_OK


async def _run_modes(
    cases: list[GoldenCase], modes: list[Mode], judge: OpenAIJudge | None, concurrency: int
) -> tuple[dict[str, list[CaseResult]], dict[str, dict[str, object]]]:
    """Run every mode in turn and summarise each."""
    results: dict[str, list[CaseResult]] = {}
    summaries: dict[str, dict[str, object]] = {}
    for mode in modes:
        mode_results, tokens = await run_mode(cases, mode, PipelineAnswerer(), judge, concurrency)
        results[mode], summaries[mode] = mode_results, summarize(mode_results, tokens)
    return results, summaries


def _prepare_rag_index(index: str, folder: Path) -> str:
    """Point retrieval at the live index or a fresh local one; returns a description for the report."""
    if index == "auto":
        index = "live" if settings.qdrant_url else "local"
    if index == "local":
        report = build_local_index(folder)
        reset_retriever(local_retriever(folder))
        return f"local ({report.new_collection}, retrieval hit@5 {report.evaluation.get('hit_rate')})"
    if get_retriever() is None:
        raise VectorStoreNotConfiguredError("QDRANT_URL is not set; use --index local")
    return "live"


def _write_reports(
    report_dir: Path, results: dict[str, list[CaseResult]], markdown: str, meta: dict[str, object]
) -> Path:
    """Save the JSON (every case) and Markdown (summary) reports; returns the Markdown path."""
    report_dir.mkdir(parents=True, exist_ok=True)
    stem = report_dir / f"answer-eval-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    payload = {"meta": meta, "results": {mode: [result.to_dict() for result in rows] for mode, rows in results.items()}}
    stem.with_suffix(".json").write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    stem.with_suffix(".md").write_text(markdown, encoding="utf-8")
    return stem.with_suffix(".md")


def eval_answers(args: argparse.Namespace) -> int:
    """Run the golden set through the chat pipeline (RAG and/or full text), judge it, write reports."""
    from openai import AsyncOpenAI

    from app.services.openai_service import PROMPT_VERSION

    if not settings.openai_api_key:
        raise EmbeddingNotConfiguredError("OPENAI_API_KEY is not configured")
    cases = sample_per_category(load_golden_set(_eval_cases_path()), args.sample)
    if args.category:
        cases = [case for case in cases if case.category in args.category]
    modes: list[Mode] = ["rag", "full"] if args.mode == "both" else [args.mode]
    judge = None
    if not args.no_judge:
        judge = OpenAIJudge(
            AsyncOpenAI(api_key=settings.openai_api_key, timeout=60, max_retries=2), settings.eval_judge_model
        )
    tracing.set_client(None)  # eval runs must not land in the production Langfuse project
    with tempfile.TemporaryDirectory(prefix="pfweb-eval-index-") as folder:
        index = _prepare_rag_index(args.index, Path(folder)) if "rag" in modes else "not used"
        try:
            results, summaries = asyncio.run(_run_modes(cases, modes, judge, args.concurrency))
        finally:
            reset_retriever(None)
    meta: dict[str, object] = {
        "date": f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        "cases": len(cases),
        "chat model": settings.openai_model,
        "judge": settings.eval_judge_model if judge else "off",
        "judge tokens": judge.tokens_used if judge else 0,
        "prompt": PROMPT_VERSION,
        "index": index,
    }
    markdown = render_markdown(summaries, results, meta)
    path = _write_reports(Path(args.report_dir), results, markdown, meta)
    print(markdown.split("\n## By category")[0])
    print(f"Full report: {path} (and {path.with_suffix('.json').name})")
    return EXIT_FAILED if any(summary["errors"] for summary in summaries.values()) else EXIT_OK


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "check-content": check_content,
    "status": show_status,
    "ingest": ingest,
    "eval-retrieval": eval_retrieval,
    "rollback": rollback,
    "eval-answers": eval_answers,
}


def build_parser() -> argparse.ArgumentParser:
    """Argument parser with one sub-command per tool."""
    parser = argparse.ArgumentParser(prog="python -m app.rag.cli", description="Knowledge base and vector store tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-content", help="parse every knowledge file")
    commands.add_parser("status", help="show the vector store status")
    ingest_parser = commands.add_parser("ingest", help="build, evaluate and release a new index version")
    ingest_parser.add_argument("--dry-run", action="store_true", help="report what would change; no paid calls")
    ingest_parser.add_argument("--force", action="store_true", help="build a new version even if nothing changed")
    ingest_parser.add_argument("--report", metavar="FILE", help="also write the JSON report to FILE (used by CI)")
    commands.add_parser("eval-retrieval", help="score the live index on the eval cases")
    rollback_parser = commands.add_parser("rollback", help="point the alias at an older version")
    rollback_parser.add_argument("--to", type=int, help="version number to make live (default: previous)")
    answers = commands.add_parser("eval-answers", help="grade answers on the golden set (paid)")
    answers.add_argument("--mode", choices=["rag", "full", "both"], default="both", help="what to evaluate")
    answers.add_argument("--sample", type=int, metavar="N", help="at most N cases per category")
    answers.add_argument("--category", action="append", help="only this category (repeatable)")
    answers.add_argument("--index", choices=["auto", "live", "local"], default="auto", help="RAG index to use")
    answers.add_argument("--no-judge", action="store_true", help="rule checks only (cheaper, less thorough)")
    answers.add_argument("--concurrency", type=int, default=4, help="cases answered at the same time")
    answers.add_argument("--report-dir", default=str(BACKEND_ROOT / "evals" / "reports"), help="where to write reports")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments, run one command and return its exit code."""
    args = build_parser().parse_args(argv)
    configure_logging("text", settings.log_level)
    try:
        return COMMANDS[args.command](args)
    except (VectorStoreNotConfiguredError, EmbeddingNotConfiguredError, EvalCaseError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except (VectorStoreError, IngestionError, EmbeddingError) as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
