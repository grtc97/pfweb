"""Tests for parsing and loading knowledge documents (app/rag/documents.py)."""

import logging
from pathlib import Path

import pytest

from app.rag.documents import (
    DEFAULT_ORDER,
    DocumentError,
    KnowledgeDocument,
    assemble_full_text,
    build_document,
    find_document_files,
    load_documents,
    parse_frontmatter,
)

VALID = """---
id: jetsynthesys
type: experience
section: Experience
title: JetSynthesys
url: /experience#experience
order: 32
updated: 2026-12-12
---

## JetSynthesys
Data Scientist
"""


def _doc(doc_id: str, section: str, order: int = DEFAULT_ORDER, body: str = "Body") -> str:
    return f"---\nid: {doc_id}\ntype: t\nsection: {section}\ntitle: {doc_id}\norder: {order}\n---\n{body}\n"


def test_parse_frontmatter_splits_fields_and_body() -> None:
    meta, body = parse_frontmatter("---\nID: a\n# a comment\n\ntitle: x: y\n---\n\nHello\n")

    assert meta == {"id": "a", "title": "x: y"}
    assert body == "Hello"


def test_parse_frontmatter_accepts_windows_line_endings() -> None:
    meta, body = parse_frontmatter("---\r\nid: a\r\n---\r\nHello\r\n")

    assert meta == {"id": "a"}
    assert body == "Hello"


@pytest.mark.parametrize(
    "text",
    ["No frontmatter here", "---\nid: a\n", "---\nnot a pair\n---\nBody", "---\n: empty key\n---\nBody"],
)
def test_parse_frontmatter_rejects_malformed_blocks(text: str) -> None:
    with pytest.raises(DocumentError):
        parse_frontmatter(text)


def test_build_document_reads_every_field() -> None:
    document = build_document(VALID, "experience/02-jetsynthesys.md")

    assert document == KnowledgeDocument(
        doc_id="jetsynthesys",
        doc_type="experience",
        section="Experience",
        title="JetSynthesys",
        body="## JetSynthesys\nData Scientist",
        source_path="experience/02-jetsynthesys.md",
        url="/experience#experience",
        order=32,
        updated="2026-12-12",
    )


def test_build_document_defaults_optional_fields() -> None:
    document = build_document("---\nid: a\ntype: t\nsection: S\ntitle: T\n---\nBody", "a.md")

    assert (document.url, document.order, document.updated) == ("", DEFAULT_ORDER, "")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("---\nid: a\ntype: t\nsection: S\n---\nBody", "title"),
        ("---\nid: Bad_Id\ntype: t\nsection: S\ntitle: T\n---\nBody", "lowercase"),
        ("---\nid: a\ntype: t\nsection: S\ntitle: T\n---\n", "no text"),
        ("---\nid: a\ntype: t\nsection: S\ntitle: T\norder: first\n---\nBody", "whole number"),
    ],
)
def test_build_document_rejects_invalid_documents(text: str, message: str) -> None:
    with pytest.raises(DocumentError, match=message):
        build_document(text, "a.md")


def test_find_document_files_skips_underscore_names_and_folders(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("x", encoding="utf-8")
    (tmp_path / "_draft.md").write_text("x", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    (tmp_path / "_drafts").mkdir()
    (tmp_path / "_drafts" / "b.md").write_text("x", encoding="utf-8")
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "c.md").write_text("x", encoding="utf-8")

    found = [path.relative_to(tmp_path).as_posix() for path in find_document_files(tmp_path)]

    assert found == ["a.md", "projects/c.md"]


def test_find_document_files_handles_missing_folder(tmp_path: Path) -> None:
    assert find_document_files(tmp_path / "missing") == []


def test_load_documents_sorts_by_order_then_path(tmp_path: Path) -> None:
    (tmp_path / "z.md").write_text(_doc("z", "S", order=1), encoding="utf-8")
    (tmp_path / "b.md").write_text(_doc("b", "S"), encoding="utf-8")
    (tmp_path / "a.md").write_text(_doc("a", "S"), encoding="utf-8")

    assert [document.doc_id for document in load_documents(tmp_path)] == ["z", "a", "b"]


def test_load_documents_skips_bad_files_and_repeated_ids(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / "a.md").write_text(_doc("same", "S"), encoding="utf-8")
    (tmp_path / "b.md").write_text(_doc("same", "S"), encoding="utf-8")
    (tmp_path / "c.md").write_text("no frontmatter", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="webpf"):
        documents = load_documents(tmp_path)

    assert [document.source_path for document in documents] == ["a.md"]
    assert "already used by a.md" in caplog.text
    assert "Skipping knowledge file c.md" in caplog.text


def test_load_documents_handles_missing_folder(tmp_path: Path) -> None:
    assert load_documents(tmp_path / "missing") == []


def test_assemble_full_text_adds_a_heading_per_section() -> None:
    documents = [
        build_document(_doc("a", "Experience", body="A"), "a.md"),
        build_document(_doc("b", "Experience", body="B"), "b.md"),
        build_document(_doc("c", "Projects", body="C"), "c.md"),
    ]

    assert assemble_full_text(documents) == "# Experience\n\nA\n\nB\n\n# Projects\n\nC"
    assert assemble_full_text([]) == ""
