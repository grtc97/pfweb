"""Tests for live retrieval (app/rag/retriever.py) on an in-memory async Qdrant with fake encoders."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from openai import APIConnectionError
from qdrant_client import AsyncQdrantClient, models

from app.rag import retriever as retriever_module
from app.rag.chunking import chunk_documents
from app.rag.embeddings import EmbeddingError
from app.rag.ingestion import build_points
from app.rag.retrieval import RetrievedChunk, cosine_similarity, to_retrieved_chunks
from app.rag.retriever import (
    OpenAIQueryEncoder,
    Retriever,
    RetrieverConfig,
    best_relevance,
    get_retriever,
    reset_retriever,
    to_sources,
)
from app.rag.vector_store import build_sparse_vectors_config, build_vectors_config
from app.schemas.chat import ChatMessage
from tests.rag_fakes import DIMENSIONS, DOCUMENTS, FakeDenseEncoder, FakeSparseEncoder

CONFIG = RetrieverConfig(
    alias="portfolio",
    context_chunks=2,
    prefetch_limit=10,
    min_relevance=0.2,
    timeout_seconds=2,
    rewrite_model="rewrite-model",
    rewrite_timeout_seconds=1,
)


class FakeQueryEncoder:
    """Async wrapper over the fake dense encoder; can be told to fail or stall."""

    def __init__(self, error: Exception | None = None, delay: float = 0) -> None:
        self.inner = FakeDenseEncoder()
        self.tokens_used = 0
        self.error, self.delay = error, delay

    async def embed_query(self, text: str) -> list[float]:
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.inner.embed([text])[0]


def _chat_client(text: str = "rewritten query") -> SimpleNamespace:
    async def create(**_kwargs: object) -> object:
        message = SimpleNamespace(content=text)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=SimpleNamespace(total_tokens=7))

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest_asyncio.fixture
async def qdrant() -> AsyncIterator[AsyncQdrantClient]:
    client = AsyncQdrantClient(location=":memory:")
    await client.create_collection(
        "portfolio_v1",
        vectors_config=build_vectors_config(DIMENSIONS),
        sparse_vectors_config=build_sparse_vectors_config(),
    )
    chunks = chunk_documents(DOCUMENTS)
    texts = [chunk.embed_text for chunk in chunks]
    ids = [chunk.chunk_id for chunk in chunks]
    dense = dict(zip(ids, FakeDenseEncoder().embed(texts), strict=True))
    sparse = dict(zip(ids, FakeSparseEncoder().embed_documents(texts), strict=True))
    await client.upsert("portfolio_v1", points=build_points(chunks, {}, dense, sparse))
    await client.update_collection_aliases(
        change_aliases_operations=[
            models.CreateAliasOperation(
                create_alias=models.CreateAlias(collection_name="portfolio_v1", alias_name="portfolio")
            )
        ]
    )
    yield client
    await client.close()


def _retriever(
    qdrant: AsyncQdrantClient, dense: FakeQueryEncoder | None = None, config: RetrieverConfig = CONFIG
) -> Retriever:
    return Retriever(qdrant, _chat_client(), dense or FakeQueryEncoder(), FakeSparseEncoder(), config)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_relevant_question_returns_numbered_sources(qdrant: AsyncQdrantClient) -> None:
    outcome = await _retriever(qdrant).retrieve("Finance chatbot with WACC calculators", [])

    assert outcome.status == "ok"
    assert outcome.sources[0].doc_id == "finance-bot"
    assert [source.number for source in outcome.sources] == [1, 2]
    assert outcome.sources[0].url == "/projects#finance-bot"
    assert "WACC" in outcome.sources[0].text
    assert outcome.relevance is not None and outcome.relevance > 0.2
    assert outcome.rewrite == "original"


@pytest.mark.asyncio
async def test_unrelated_question_is_low_relevance(qdrant: AsyncQdrantClient) -> None:
    strict = replace(CONFIG, min_relevance=0.99)

    outcome = await _retriever(qdrant, config=strict).retrieve("sourdough bread recipe", [])

    assert outcome.status == "low_relevance"
    assert outcome.sources == ()


@pytest.mark.asyncio
async def test_follow_up_is_rewritten_before_searching(qdrant: AsyncQdrantClient) -> None:
    history = [ChatMessage(role="user", content="Tell me about the finance chatbot")]

    outcome = await _retriever(qdrant).retrieve("And the calculators?", history)

    assert (outcome.query, outcome.rewrite, outcome.rewrite_tokens) == ("rewritten query", "rewritten", 7)


@pytest.mark.asyncio
async def test_slow_retrieval_times_out_as_unavailable(qdrant: AsyncQdrantClient) -> None:
    slow = replace(CONFIG, timeout_seconds=0.01)

    outcome = await _retriever(qdrant, FakeQueryEncoder(delay=0.5), slow).retrieve("WACC", [])

    assert (outcome.status, outcome.reason) == ("unavailable", "timeout")


@pytest.mark.asyncio
async def test_embedding_failure_is_unavailable(qdrant: AsyncQdrantClient) -> None:
    outcome = await _retriever(qdrant, FakeQueryEncoder(error=EmbeddingError("down"))).retrieve("WACC", [])

    assert (outcome.status, outcome.reason) == ("unavailable", "EmbeddingError")


@pytest.mark.asyncio
async def test_missing_alias_is_unavailable(qdrant: AsyncQdrantClient) -> None:
    outcome = await _retriever(qdrant, config=replace(CONFIG, alias="nothing")).retrieve("WACC", [])

    assert (outcome.status, outcome.reason) == ("unavailable", "VectorStoreError")


@pytest.mark.asyncio
async def test_index_ready(qdrant: AsyncQdrantClient) -> None:
    assert await _retriever(qdrant).index_ready() is True
    assert await _retriever(qdrant, config=replace(CONFIG, alias="nothing")).index_ready() is False


def test_warm_up_survives_a_model_load_failure() -> None:
    class BrokenSparse(FakeSparseEncoder):
        def embed_query(self, text: str) -> models.SparseVector:
            raise EmbeddingError("no model")

    Retriever(None, None, FakeQueryEncoder(), BrokenSparse(), CONFIG).warm_up()  # type: ignore[arg-type]


def test_log_fields_have_no_question_text() -> None:
    outcome = retriever_module.RetrievalOutcome(status="ok", query="secret question", relevance=0.51234)

    fields = outcome.log_fields()

    assert "secret question" not in str(fields)
    assert fields["retrieval_relevance"] == 0.512


def test_to_sources_and_best_relevance() -> None:
    hits = [
        RetrievedChunk(
            1, 0.5, "a#0", "a", {"title": "A", "section": "S", "url": "/a", "header": "H", "text": "T"}, 0.4
        ),
        RetrievedChunk(2, 0.3, "b#0", "b", {}, None),
    ]

    sources = to_sources(hits)

    assert sources[0].public() == {"number": 1, "title": "A", "section": "S", "url": "/a"}
    assert sources[1].title == ""
    assert best_relevance(hits) == 0.4
    assert best_relevance([]) is None


def test_cosine_similarity() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_to_retrieved_chunks_skips_similarity_without_vectors() -> None:
    point = models.ScoredPoint(
        id=1, version=0, score=0.5, payload={"doc_id": "a"}, vector={"dense": [[1.0, 0.0]]}
    )  # a multi-vector, not a plain one

    [hit] = to_retrieved_chunks([point], [1.0, 0.0])

    assert hit.dense_similarity is None


class _Embeddings:
    def __init__(self, result: object = None, error: Exception | None = None) -> None:
        self.result, self.error = result, error

    async def create(self, **_kwargs: object) -> object:
        if self.error:
            raise self.error
        return self.result


def _embeddings_client(result: object = None, error: Exception | None = None) -> SimpleNamespace:
    return SimpleNamespace(embeddings=_Embeddings(result, error))


@pytest.mark.asyncio
async def test_openai_query_encoder() -> None:
    response = SimpleNamespace(data=[SimpleNamespace(embedding=[0.1, 0.2])], usage=SimpleNamespace(total_tokens=3))
    encoder = OpenAIQueryEncoder(_embeddings_client(response), "emb", 2)  # type: ignore[arg-type]

    assert await encoder.embed_query("q") == [0.1, 0.2]
    assert encoder.tokens_used == 3


@pytest.mark.asyncio
async def test_openai_query_encoder_errors() -> None:
    error = APIConnectionError(request=httpx.Request("POST", "https://api.openai.com/v1/embeddings"))
    wrong_size = SimpleNamespace(data=[SimpleNamespace(embedding=[0.1])], usage=None)

    with pytest.raises(EmbeddingError):
        await OpenAIQueryEncoder(_embeddings_client(error=error), "emb", 2).embed_query("q")  # type: ignore[arg-type]
    with pytest.raises(EmbeddingError):
        await OpenAIQueryEncoder(_embeddings_client(wrong_size), "emb", 2).embed_query("q")  # type: ignore[arg-type]


def test_get_retriever_needs_qdrant(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_retriever()
    monkeypatch.setattr(retriever_module.settings, "qdrant_url", "")
    assert get_retriever() is None

    monkeypatch.setattr(retriever_module.settings, "qdrant_url", "https://example.cloud.qdrant.io:6333")
    monkeypatch.setattr(retriever_module.settings, "openai_api_key", "sk-test")
    built = get_retriever()
    assert built is not None
    assert get_retriever() is built  # built once, then reused
    assert built.config == RetrieverConfig.from_settings()
    reset_retriever()


# --- tracing and index version ---------------------------------------------------


class _Recorder:
    """A fake Langfuse observation that records child span names and their updates."""

    def __init__(self, log: list[tuple[str, dict[str, object]]], name: str = "chat") -> None:
        self.log, self.name = log, name

    def start_observation(self, **fields: object) -> "_Recorder":
        self.log.append((str(fields["name"]), dict(fields)))
        return _Recorder(self.log, str(fields["name"]))

    def update(self, **fields: object) -> "_Recorder":
        self.log.append((f"{self.name}:update", dict(fields)))
        return self

    def end(self) -> "_Recorder":
        return self


@pytest.mark.asyncio
async def test_retrieval_steps_are_traced(qdrant: AsyncQdrantClient) -> None:
    from app.core.tracing import ChatTrace

    log: list[tuple[str, dict[str, object]]] = []
    history = [ChatMessage(role="user", content="Tell me about the finance chatbot")]

    outcome = await _retriever(qdrant).retrieve("And the calculators?", history, ChatTrace(_Recorder(log), "t"))

    names = [name for name, _ in log if ":" not in name]
    assert names == ["rewrite-query", "embed-query", "hybrid-search"]
    search_output = next(fields["output"] for name, fields in log if name == "hybrid-search:update")
    assert [hit["rank"] for hit in search_output] == [1, 2]  # type: ignore[union-attr]
    assert outcome.query == "rewritten query"  # what was searched is what the rewrite span recorded
    assert outcome.index_version == "portfolio_v1"


@pytest.mark.asyncio
async def test_index_version_is_cached_and_tolerates_errors(qdrant: AsyncQdrantClient) -> None:
    retriever = _retriever(qdrant)

    assert await retriever.index_version() == "portfolio_v1"
    await qdrant.update_collection_aliases(
        change_aliases_operations=[models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name="portfolio"))]
    )
    assert await retriever.index_version() == "portfolio_v1"  # cached for a minute

    broken = _retriever(qdrant)
    broken.qdrant = None  # type: ignore[assignment]
    assert await broken.index_version() is None
