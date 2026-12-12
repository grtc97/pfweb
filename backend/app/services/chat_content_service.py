"""Loads the knowledge folder the chatbot answers from (CHAT_CONTENT_DIR)."""

import logging
from pathlib import Path

from app.core.config import BACKEND_ROOT, settings
from app.rag.documents import KnowledgeDocument, assemble_full_text, find_document_files, load_documents

logger = logging.getLogger("webpf")


def resolve_content_dir() -> Path:
    """Resolve CHAT_CONTENT_DIR, treating relative paths as backend-relative."""
    configured = Path(settings.chat_content_dir)
    if configured.is_absolute():
        return configured
    return BACKEND_ROOT / configured


def load_knowledge_documents() -> list[KnowledgeDocument]:
    """Every valid knowledge document, in reading order (bad files are skipped)."""
    return load_documents(resolve_content_dir())


def load_chat_content() -> str:
    """Return all knowledge documents as one markdown text, or "" if there are none.

    Falling back to "" keeps the chatbot running (it will say it lacks the
    information) instead of failing every request.
    """
    return assemble_full_text(load_knowledge_documents())


def chat_content_exists() -> bool:
    """True when the knowledge folder holds at least one markdown file."""
    return bool(find_document_files(resolve_content_dir()))
