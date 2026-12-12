"""Split knowledge documents into retrieval chunks.

Rules (from the plan's "structure-aware chunking"):

- A document that fits in ``max_chars`` stays one chunk: one job, one project.
- A longer document is split at its ``##``/``###`` headings, so each chunk
  covers one idea. A section that is still too long is split between
  paragraphs (blank lines or list items), carrying the last paragraph over
  as overlap so no fact is cut off from its context.
- Every chunk gets a short contextual header (owner, section, title and
  heading path) that is embedded together with the text. It turns a chunk
  like "Data Scientist, 2021 – 2022" into something that still makes sense
  on its own.

Chunk ids are stable (document id + heading path + part number), so an
unchanged chunk keeps its id and content hash across runs and its vectors
can be reused instead of paying for new embeddings.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, replace

from app.rag.documents import KnowledgeDocument

# Owner name used in every chunk header, so "he" in a chunk is unambiguous.
KNOWLEDGE_OWNER = "Ganesh R"
DEFAULT_MAX_CHARS = 1500
# Fixed namespace so the same chunk id always maps to the same Qdrant point id.
_POINT_ID_NAMESPACE = uuid.UUID("5d0f8c5e-3b7a-4f7e-9a51-2c6f0c1e7a40")
_HEADING_PATTERN = re.compile(r"^(#{2,6})\s+(.+?)\s*#*\s*$")
_LIST_ITEM_PATTERN = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


@dataclass(frozen=True)
class Chunk:
    """One retrievable piece of a document, with everything stored alongside it."""

    chunk_id: str
    doc_id: str
    doc_type: str
    section: str
    title: str
    url: str
    updated: str
    heading_path: tuple[str, ...]
    part: int
    header: str
    text: str

    @property
    def embed_text(self) -> str:
        """What gets embedded: the contextual header, then the chunk text."""
        return f"{self.header}\n\n{self.text}"

    @property
    def content_hash(self) -> str:
        """Changes whenever the embedded text changes (decides re-embedding)."""
        return hashlib.sha256(self.embed_text.encode("utf-8")).hexdigest()

    @property
    def point_id(self) -> str:
        """Deterministic Qdrant point id (UUID) derived from the chunk id."""
        return str(uuid.uuid5(_POINT_ID_NAMESPACE, self.chunk_id))

    def payload(self) -> dict[str, object]:
        """Fields stored with the vectors in Qdrant (shown as sources, used for filters)."""
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "type": self.doc_type,
            "section": self.section,
            "title": self.title,
            "url": self.url,
            "updated": self.updated,
            "heading_path": list(self.heading_path),
            "part": self.part,
            "header": self.header,
            "text": self.text,
            "content_hash": self.content_hash,
        }


@dataclass(frozen=True)
class _Section:
    """A run of body lines under one heading path."""

    heading_path: tuple[str, ...]
    text: str


def slugify(text: str) -> str:
    """Lowercase, hyphen-separated form of a heading, for chunk ids."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


def build_header(document: KnowledgeDocument, heading_path: tuple[str, ...]) -> str:
    """The contextual header embedded with a chunk, e.g. "Ganesh R > Experience > JetSynthesys"."""
    parts = [KNOWLEDGE_OWNER, document.section, document.title]
    for heading in heading_path:
        if heading.casefold() not in (part.casefold() for part in parts):
            parts.append(heading)
    return " > ".join(parts)


def split_sections(body: str) -> list[_Section]:
    """Split markdown at ``##``-or-deeper headings, keeping each heading with its text.

    Text before the first heading forms its own section with an empty path.
    """
    sections: list[_Section] = []
    path: list[tuple[int, str]] = []
    lines: list[str] = []

    def flush() -> None:
        text = "\n".join(lines).strip()
        if text:
            sections.append(_Section(tuple(title for _, title in path), text))
        lines.clear()

    for line in body.splitlines():
        match = _HEADING_PATTERN.match(line)
        if match:
            flush()
            level = len(match.group(1))
            path = [(lvl, title) for lvl, title in path if lvl < level]
            path.append((level, match.group(2)))
        lines.append(line)
    flush()
    return sections


def split_paragraphs(text: str) -> list[str]:
    """Paragraphs of a section: blank-line separated blocks, with each list item on its own."""
    paragraphs: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        starts_item = bool(_LIST_ITEM_PATTERN.match(line))
        if (not line.strip() or starts_item) and current:
            paragraphs.append("\n".join(current).strip())
            current = []
        if line.strip():
            current.append(line)
    if current:
        paragraphs.append("\n".join(current).strip())
    return [paragraph for paragraph in paragraphs if paragraph]


def pack_paragraphs(paragraphs: list[str], max_chars: int) -> list[str]:
    """Group paragraphs into pieces of at most ``max_chars``, repeating the last one as overlap.

    A single paragraph longer than ``max_chars`` becomes its own piece rather
    than being cut mid-sentence.
    """
    pieces: list[str] = []
    current: list[str] = []
    for paragraph in paragraphs:
        candidate = "\n".join([*current, paragraph])
        if current and len(candidate) > max_chars:
            pieces.append("\n".join(current))
            overlap = current[-1]
            current = [overlap, paragraph] if len(overlap) + len(paragraph) < max_chars else [paragraph]
        else:
            current.append(paragraph)
    if current:
        pieces.append("\n".join(current))
    return pieces


def _make_chunk(document: KnowledgeDocument, heading_path: tuple[str, ...], part: int, text: str) -> Chunk:
    """Build a Chunk with its stable id and contextual header."""
    # A heading that repeats the document id (e.g. "## JetSynthesys") adds nothing to the id.
    id_parts = [document.doc_id, *(slug for heading in heading_path if (slug := slugify(heading)) != document.doc_id)]
    return Chunk(
        chunk_id=f"{'/'.join(id_parts)}#{part}",
        doc_id=document.doc_id,
        doc_type=document.doc_type,
        section=document.section,
        title=document.title,
        url=document.url,
        updated=document.updated,
        heading_path=heading_path,
        part=part,
        header=build_header(document, heading_path),
        text=text,
    )


def _fit_paragraphs(paragraphs: list[str], max_chars: int) -> list[str]:
    """Break any paragraph longer than ``max_chars`` into its lines (e.g. long "Key: value" blocks)."""
    fitted: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            fitted.extend(line for line in paragraph.splitlines() if line.strip())
        else:
            fitted.append(paragraph)
    return fitted


def chunk_document(document: KnowledgeDocument, max_chars: int = DEFAULT_MAX_CHARS) -> list[Chunk]:
    """Split one document into chunks (one chunk when it already fits)."""
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200")
    if len(document.body) <= max_chars:
        return [_make_chunk(document, (), 0, document.body)]
    chunks: list[Chunk] = []
    for section in split_sections(document.body):
        if len(section.text) <= max_chars:
            pieces = [section.text]
        else:
            pieces = pack_paragraphs(_fit_paragraphs(split_paragraphs(section.text), max_chars), max_chars)
        chunks.extend(_make_chunk(document, section.heading_path, part, piece) for part, piece in enumerate(pieces))
    return _dedupe_ids(chunks)


def _dedupe_ids(chunks: list[Chunk]) -> list[Chunk]:
    """Make chunk ids unique when two sections share a heading path (e.g. repeated headings)."""
    seen: dict[str, int] = {}
    unique: list[Chunk] = []
    for chunk in chunks:
        count = seen.get(chunk.chunk_id, 0)
        seen[chunk.chunk_id] = count + 1
        if count:
            base, _, part = chunk.chunk_id.rpartition("#")
            chunk = replace(chunk, chunk_id=f"{base}~{count}#{part}")
        unique.append(chunk)
    return unique


def chunk_documents(documents: list[KnowledgeDocument], max_chars: int = DEFAULT_MAX_CHARS) -> list[Chunk]:
    """Chunk every document, keeping reading order."""
    return [chunk for document in documents for chunk in chunk_document(document, max_chars)]
