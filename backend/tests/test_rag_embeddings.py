"""Tests for the dense and sparse encoders (app/rag/embeddings.py). No real API calls."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import numpy as np
import pytest
from openai import APIConnectionError
from qdrant_client import models

from app.rag import embeddings
from app.rag.embeddings import (
    EmbeddingError,
    EmbeddingNotConfiguredError,
    FastEmbedSparseEncoder,
    OpenAIDenseEncoder,
    batched,
    estimate_embedding_cost_usd,
)


def _response(vectors: list[list[float]], tokens: int, reverse: bool = False) -> SimpleNamespace:
    data = [SimpleNamespace(index=index, embedding=vector) for index, vector in enumerate(vectors)]
    return SimpleNamespace(data=list(reversed(data)) if reverse else data, usage=SimpleNamespace(total_tokens=tokens))


def _encoder(client: MagicMock, dimensions: int = 2, batch_size: int = 2) -> OpenAIDenseEncoder:
    return OpenAIDenseEncoder(client=client, model="emb", dimensions=dimensions, batch_size=batch_size)


def test_batched() -> None:
    assert batched(["a", "b", "c"], 2) == [["a", "b"], ["c"]]
    with pytest.raises(ValueError):
        batched(["a"], 0)


def test_cost_estimate_uses_the_illustrative_price() -> None:
    assert estimate_embedding_cost_usd(1_000_000) == pytest.approx(0.02)


def test_dense_encoder_batches_orders_and_counts_tokens() -> None:
    client = MagicMock()
    client.embeddings.create.side_effect = [
        _response([[1.0, 0.0], [0.0, 1.0]], tokens=5, reverse=True),
        _response([[0.5, 0.5]], tokens=3),
    ]
    encoder = _encoder(client)

    vectors = encoder.embed(["a", "b", "c"])

    assert vectors == [[1.0, 0.0], [0.0, 1.0], [0.5, 0.5]]
    assert encoder.tokens_used == 8
    first_call = client.embeddings.create.call_args_list[0].kwargs
    assert first_call == {"model": "emb", "input": ["a", "b"], "dimensions": 2}


def test_dense_encoder_wraps_api_errors() -> None:
    client = MagicMock()
    request = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    client.embeddings.create.side_effect = APIConnectionError(request=request)

    with pytest.raises(EmbeddingError, match="embedding request failed"):
        _encoder(client).embed(["a"])


def test_dense_encoder_rejects_missing_vectors() -> None:
    client = MagicMock()
    client.embeddings.create.return_value = _response([[1.0, 0.0]], tokens=1)

    with pytest.raises(EmbeddingError, match="asked for 2"):
        _encoder(client).embed(["a", "b"])


def test_dense_encoder_rejects_wrong_dimensions() -> None:
    client = MagicMock()
    client.embeddings.create.return_value = _response([[1.0, 0.0, 0.0]], tokens=1)

    with pytest.raises(EmbeddingError, match="2-dimension"):
        _encoder(client).embed(["a"])


def test_dense_encoder_from_settings_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embeddings.settings, "openai_api_key", "")

    with pytest.raises(EmbeddingNotConfiguredError):
        embeddings.openai_dense_encoder_from_settings()


def test_dense_encoder_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embeddings.settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(embeddings.settings, "embedding_dimensions", 256)

    encoder = embeddings.openai_dense_encoder_from_settings()

    assert (encoder.model, encoder.dimensions) == (embeddings.settings.embedding_model, 256)


class _FakeFastEmbedModel:
    def embed(self, texts: list[str]) -> list[SimpleNamespace]:
        return [SimpleNamespace(indices=np.array([1, 7]), values=np.array([0.5, 1.5])) for _ in texts]

    def query_embed(self, text: str) -> list[SimpleNamespace]:
        return [SimpleNamespace(indices=np.array([7]), values=np.array([1.0]))]


def test_sparse_encoder_converts_fastembed_output() -> None:
    encoder = FastEmbedSparseEncoder("Qdrant/bm25")
    encoder._model = _FakeFastEmbedModel()  # type: ignore[assignment]

    assert encoder.embed_documents(["a", "b"]) == [models.SparseVector(indices=[1, 7], values=[0.5, 1.5])] * 2
    assert encoder.embed_query("q") == models.SparseVector(indices=[7], values=[1.0])


def test_sparse_encoder_reports_load_failures() -> None:
    encoder = FastEmbedSparseEncoder("no-such/model")

    with pytest.raises(EmbeddingError, match="could not load sparse model"):
        encoder.embed_query("q")


def test_sparse_encoder_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embeddings.settings, "fastembed_cache_dir", "/tmp/cache")

    encoder = embeddings.sparse_encoder_from_settings()

    assert (encoder.model_name, encoder.cache_dir) == (embeddings.settings.sparse_model, "/tmp/cache")
