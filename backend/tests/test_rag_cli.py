"""Tests for the knowledge-base and vector-store CLI (app/rag/cli.py)."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from app.rag import cli, vector_store
from app.rag.vector_store import active_collection, create_client
from app.services import chat_content_service
from tests.rag_fakes import DOCUMENTS, SPEC, FakeDenseEncoder, FakeSparseEncoder

# Local mode warns that payload indexes do nothing there; they matter only on a server.
pytestmark = pytest.mark.filterwarnings("ignore:Payload indexes have no effect")

GOOD_DOC = "---\nid: a\ntype: t\nsection: S\ntitle: T\n---\nBody\n"


def _point_at(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    # Patch the settings object the loader reads: some test modules replace
    # app.core.config.settings, so modules can hold different instances.
    monkeypatch.setattr(chat_content_service.settings, "chat_content_dir", str(folder))


def _set_qdrant_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setattr(vector_store.settings, "qdrant_url", url)


def test_check_content_passes_on_the_real_knowledge_folder(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["check-content"]) == 0
    assert "0 skipped" in capsys.readouterr().out


def test_check_content_fails_when_a_file_is_skipped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "good.md").write_text(GOOD_DOC, encoding="utf-8")
    (tmp_path / "bad.md").write_text("no frontmatter", encoding="utf-8")
    _point_at(monkeypatch, tmp_path)

    assert cli.main(["check-content"]) == 1


def test_check_content_fails_on_an_empty_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _point_at(monkeypatch, tmp_path)

    assert cli.main(["check-content"]) == 1


def test_status_without_qdrant_configured(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _set_qdrant_url(monkeypatch, "")

    assert cli.main(["status"]) == 1
    assert json.loads(capsys.readouterr().out)["configured"] is False


def test_status_with_a_reachable_store(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _set_qdrant_url(monkeypatch, ":memory:")

    assert cli.main(["status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert (status["reachable"], status["active_collection"]) == (True, None)


def test_unknown_command_is_rejected() -> None:
    with pytest.raises(SystemExit):
        cli.main(["delete-everything"])


# --- ingest, eval-retrieval and rollback (fake encoders, in-memory Qdrant) ---


@pytest.fixture
def memory_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[QdrantClient]:
    """One in-memory Qdrant shared by every CLI call in a test, with fake encoders and tiny content."""
    store = create_client(":memory:")
    store.close = lambda: None  # type: ignore[method-assign]  # the CLI closes its client after each command
    monkeypatch.setattr(cli, "client_from_settings", lambda: store)
    monkeypatch.setattr(cli, "openai_dense_encoder_from_settings", FakeDenseEncoder)
    monkeypatch.setattr(cli, "sparse_encoder_from_settings", FakeSparseEncoder)
    monkeypatch.setattr(cli, "index_spec_from_settings", lambda: SPEC)
    monkeypatch.setattr(cli, "load_knowledge_documents", lambda: DOCUMENTS)
    cases = tmp_path / "cases.json"
    cases.write_text(
        json.dumps([{"id": "wacc", "question": "WACC calculators", "expected_doc_ids": ["finance-bot"]}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "_eval_cases_path", lambda: cases)
    yield store


def test_ingest_releases_and_writes_a_report(memory_store: QdrantClient, tmp_path: Path) -> None:
    report_file = tmp_path / "report.json"

    assert cli.main(["ingest", "--report", str(report_file)]) == 0
    assert json.loads(report_file.read_text(encoding="utf-8"))["status"] == "released"
    assert cli.main(["ingest", "--dry-run"]) == 0  # already up to date


def test_ingest_exit_code_when_the_gate_rejects(memory_store: QdrantClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.settings, "rag_eval_min_mrr", 1.01)

    assert cli.main(["ingest"]) == 1


def test_eval_retrieval_scores_the_live_index(memory_store: QdrantClient, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["eval-retrieval"]) == 1  # no live index yet
    cli.main(["ingest"])
    capsys.readouterr()

    assert cli.main(["eval-retrieval"]) == 0
    output = capsys.readouterr().out
    summary = json.loads(output[output.index("{\n") :])
    assert (summary["collection"], summary["hit_rate"]) == ("portfolio_v1", 1.0)


def test_rollback_to_previous_and_to_a_chosen_version(memory_store: QdrantClient) -> None:
    cli.main(["ingest"])
    cli.main(["ingest", "--force"])
    assert active_collection(memory_store, "portfolio") == "portfolio_v2"

    assert cli.main(["rollback"]) == 0
    assert active_collection(memory_store, "portfolio") == "portfolio_v1"
    assert cli.main(["rollback"]) == 1  # nothing older than v1
    assert cli.main(["rollback", "--to", "2"]) == 0
    assert active_collection(memory_store, "portfolio") == "portfolio_v2"
    assert cli.main(["rollback", "--to", "9"]) == 1


def test_choose_rollback_target() -> None:
    assert cli.choose_rollback_target([1, 2, 3], 3, None) == 2
    assert cli.choose_rollback_target([1, 2, 3], None, None) == 3
    assert cli.choose_rollback_target([1, 2, 3], 3, 1) == 1


def test_missing_configuration_exits_with_code_2(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_qdrant_url(monkeypatch, "")

    assert cli.main(["ingest"]) == 2
