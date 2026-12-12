"""The chatbot's knowledge base: one markdown file per topic, with a small frontmatter block.

Each file in the knowledge folder looks like::

    ---
    id: jetsynthesys
    type: experience
    section: Experience
    title: JetSynthesys
    url: /experience#experience
    order: 32
    updated: 2026-12-12
    ---

    ## JetSynthesys
    Data Scientist ...

``id``, ``type``, ``section`` and ``title`` are required; ``url``, ``order`` and
``updated`` are optional. A file that can't be read or parsed is skipped with a
warning, so one bad file never takes the whole chatbot down.

The same documents feed both answer modes: the vector index (RAG), and the
full-content prompt used as a fallback when the vector store is unavailable.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("webpf")

REQUIRED_FIELDS = ("id", "type", "section", "title")
DEFAULT_ORDER = 1000
# Files whose name starts with "_" are notes or drafts, never loaded.
IGNORED_PREFIX = "_"

_FRONTMATTER_PATTERN = re.compile(r"\A---[ \t]*\n(?P<meta>.*?)\n---[ \t]*(?:\n|\Z)(?P<body>.*)\Z", re.DOTALL)
_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class DocumentError(ValueError):
    """A knowledge file is malformed (bad frontmatter or a missing field)."""


@dataclass(frozen=True)
class KnowledgeDocument:
    """One topic of the knowledge base (a project, a job, the skills list, ...)."""

    doc_id: str
    doc_type: str
    section: str
    title: str
    body: str
    source_path: str
    url: str = ""
    order: int = DEFAULT_ORDER
    updated: str = ""


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Split ``---``-fenced ``key: value`` lines from the markdown body.

    Only flat ``key: value`` pairs are supported (no nesting or lists), which
    keeps the format dependency-free. Raises DocumentError when the block is
    missing or a line isn't ``key: value``.
    """
    match = _FRONTMATTER_PATTERN.match(text.replace("\r\n", "\n"))
    if not match:
        raise DocumentError("missing frontmatter block (--- ... ---) at the top of the file")
    meta: dict[str, str] = {}
    for line_number, raw_line in enumerate(match.group("meta").splitlines(), start=2):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition(":")
        if not separator or not key.strip():
            raise DocumentError(f"line {line_number} is not 'key: value': {raw_line!r}")
        meta[key.strip().lower()] = value.strip()
    return meta, match.group("body").strip()


def _parse_order(raw: str | None) -> int:
    """Read the optional ``order`` field: missing sorts last, a non-number is an error."""
    if not raw:
        return DEFAULT_ORDER
    try:
        return int(raw)
    except ValueError as exc:
        raise DocumentError(f"order must be a whole number, got {raw!r}") from exc


def build_document(text: str, source_path: str) -> KnowledgeDocument:
    """Turn one file's text into a KnowledgeDocument, validating its fields."""
    meta, body = parse_frontmatter(text)
    missing = [name for name in REQUIRED_FIELDS if not meta.get(name)]
    if missing:
        raise DocumentError(f"missing required field(s): {', '.join(missing)}")
    if not _ID_PATTERN.match(meta["id"]):
        raise DocumentError(f"id must be lowercase letters, digits and hyphens, got {meta['id']!r}")
    if not body:
        raise DocumentError("the document has no text after the frontmatter")
    return KnowledgeDocument(
        doc_id=meta["id"],
        doc_type=meta["type"],
        section=meta["section"],
        title=meta["title"],
        body=body,
        source_path=source_path,
        url=meta.get("url", ""),
        order=_parse_order(meta.get("order")),
        updated=meta.get("updated", ""),
    )


def find_document_files(folder: Path) -> list[Path]:
    """All ``*.md`` files under ``folder`` (recursively), skipping ``_``-prefixed ones."""
    if not folder.is_dir():
        return []
    return sorted(
        path
        for path in folder.rglob("*.md")
        if path.is_file() and not any(part.startswith(IGNORED_PREFIX) for part in path.relative_to(folder).parts)
    )


def _read_document(path: Path, folder: Path) -> KnowledgeDocument | None:
    """Read and parse one file; log and return None when it is unusable."""
    relative = path.relative_to(folder).as_posix()
    try:
        return build_document(path.read_text(encoding="utf-8"), relative)
    except (OSError, UnicodeDecodeError):
        logger.exception("Could not read knowledge file %s", relative)
    except DocumentError as exc:
        logger.warning("Skipping knowledge file %s: %s", relative, exc)
    return None


def load_documents(folder: Path) -> list[KnowledgeDocument]:
    """Load every valid document in ``folder``, sorted by ``order`` then path.

    Unusable files and repeated ids are skipped with a warning; an empty or
    missing folder returns an empty list.
    """
    if not folder.is_dir():
        logger.warning("Knowledge folder not found at %s", folder)
        return []
    documents: list[KnowledgeDocument] = []
    seen_ids: dict[str, str] = {}
    for path in find_document_files(folder):
        document = _read_document(path, folder)
        if document is None:
            continue
        if document.doc_id in seen_ids:
            logger.warning(
                "Skipping knowledge file %s: id %r is already used by %s",
                document.source_path,
                document.doc_id,
                seen_ids[document.doc_id],
            )
            continue
        seen_ids[document.doc_id] = document.source_path
        documents.append(document)
    return sorted(documents, key=lambda doc: (doc.order, doc.source_path))


def assemble_full_text(documents: list[KnowledgeDocument]) -> str:
    """Join documents into one markdown text, adding a ``# Section`` heading per section.

    This is the full-content prompt (CAG) used when retrieval is off or the
    vector store is down. Documents must already be in reading order.
    """
    blocks: list[str] = []
    current_section: str | None = None
    for document in documents:
        if document.section != current_section:
            blocks.append(f"# {document.section}")
            current_section = document.section
        blocks.append(document.body)
    return "\n\n".join(blocks)
