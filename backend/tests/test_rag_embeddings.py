"""Tests for the dense and sparse encoders (app/rag/embeddings.py). No real API calls."""

import socket
from pathlib import Path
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


def test_bm25_loads_from_the_repository_without_network_or_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("BM25 tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    encoder = FastEmbedSparseEncoder("Qdrant/bm25", str(tmp_path))

    # "the", "of" and "a" are stop words, so only one term is left in each text.
    assert len(encoder.embed_query("the chatbot").indices) == 1
    assert len(encoder.embed_documents(["a chatbot of the"])[0].indices) == 1
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


def test_bm25_fails_clearly_when_its_word_list_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(embeddings, "BM25_FILES_DIR", tmp_path)

    with pytest.raises(EmbeddingError, match="stop-word list not found"):
        FastEmbedSparseEncoder("Qdrant/bm25").embed_query("q")


def test_other_sparse_models_are_never_downloaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    load = MagicMock(return_value=_FakeFastEmbedModel())
    monkeypatch.setattr("fastembed.SparseTextEmbedding", load)

    FastEmbedSparseEncoder("other/model", str(tmp_path)).embed_query("q")

    load.assert_called_once_with(
        "other/model", cache_dir=str(tmp_path), local_files_only=True, specific_model_path=None
    )


def test_sparse_encoder_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embeddings.settings, "fastembed_cache_dir", "/tmp/cache")

    encoder = embeddings.sparse_encoder_from_settings()

    assert (encoder.model_name, encoder.cache_dir) == (embeddings.settings.sparse_model, "/tmp/cache")
