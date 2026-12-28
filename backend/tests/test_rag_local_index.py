"""Tests for the throwaway local Qdrant index (app/rag/local_index.py): fake encoders, a temp folder."""

from pathlib import Path

import pytest

from app.rag import local_index
from tests.rag_fakes import SPEC, FakeDenseEncoder, FakeSparseEncoder

pytestmark = pytest.mark.filterwarnings("ignore:Payload indexes have no effect")


class AsyncFakeQueryEncoder:
    def __init__(self, *_args: object) -> None:
        self.inner, self.tokens_used = FakeDenseEncoder(), 0

    async def embed_query(self, text: str) -> list[float]:
        return self.inner.embed([text])[0]


@pytest.mark.asyncio
async def test_build_then_read_back_a_local_index(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(local_index, "openai_dense_encoder_from_settings", FakeDenseEncoder)
    monkeypatch.setattr(local_index, "sparse_encoder_from_settings", FakeSparseEncoder)
    monkeypatch.setattr(local_index, "index_spec_from_settings", lambda: SPEC)
    monkeypatch.setattr(local_index, "OpenAIQueryEncoder", AsyncFakeQueryEncoder)
    monkeypatch.setattr(local_index.settings, "rag_eval_min_hit_rate", 0.0)  # fake vectors: only the plumbing matters
    monkeypatch.setattr(local_index.settings, "rag_eval_min_mrr", 0.0)
    monkeypatch.setattr(local_index.settings, "openai_api_key", "sk-test")

    report = local_index.build_local_index(tmp_path)
    retriever = local_index.local_retriever(tmp_path)
    outcome = await retriever.retrieve("JetSynthesys Wakau recommendation", [])
    await retriever.qdrant.close()

    from app.services.chat_content_service import load_knowledge_documents

    assert report.status == "released"
    assert report.chunks >= len(load_knowledge_documents())  # at least one per file; long files split into several
    assert outcome.status in ("ok", "low_relevance")
    assert outcome.index_version == "portfolio_v1"
