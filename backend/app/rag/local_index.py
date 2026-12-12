"""A throwaway Qdrant index in a local folder, built from the knowledge files.

Lets the answer eval (and demos) run RAG end to end before any Qdrant Cloud
cluster exists: the same ingestion pipeline (real embeddings, eval gate)
writes into ``folder`` with Qdrant's embedded local mode, and a Retriever
reads it back. Costs a fraction of a cent in embeddings.
"""

from __future__ import annotations

from pathlib import Path

from openai import AsyncOpenAI
from qdrant_client import AsyncQdrantClient, QdrantClient

from app.core.config import BACKEND_ROOT, settings
from app.rag.embeddings import openai_dense_encoder_from_settings, sparse_encoder_from_settings
from app.rag.evaluation import load_cases
from app.rag.ingestion import IngestionConfig, IngestionReport, run_ingestion
from app.rag.retriever import OpenAIQueryEncoder, Retriever, RetrieverConfig
from app.rag.vector_store import index_spec_from_settings
from app.services.chat_content_service import load_knowledge_documents


def build_local_index(folder: Path) -> IngestionReport:
    """Index the knowledge files into ``folder`` (embedded Qdrant) through the normal pipeline."""
    client = QdrantClient(path=str(folder))
    try:
        return run_ingestion(
            client,
            load_knowledge_documents(),
            load_cases(BACKEND_ROOT / settings.rag_eval_cases_path),
            openai_dense_encoder_from_settings(),
            sparse_encoder_from_settings(),
            index_spec_from_settings(),
            IngestionConfig.from_settings(),
        )
    finally:
        client.close()  # embedded mode allows one client per folder at a time


def local_retriever(folder: Path) -> Retriever:
    """A Retriever reading the index in ``folder`` (call after build_local_index)."""
    openai_client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=settings.rag_timeout_seconds, max_retries=0)
    return Retriever(
        AsyncQdrantClient(path=str(folder)),
        openai_client,
        OpenAIQueryEncoder(openai_client, settings.embedding_model, settings.embedding_dimensions),
        sparse_encoder_from_settings(),
        RetrieverConfig.from_settings(),
    )
