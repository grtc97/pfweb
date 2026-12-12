"""Tests for splitting knowledge documents into chunks (app/rag/chunking.py)."""

import pytest

from app.rag.chunking import (
    build_header,
    chunk_document,
    chunk_documents,
    pack_paragraphs,
    slugify,
    split_paragraphs,
    split_sections,
)
from app.services.chat_content_service import load_knowledge_documents
from tests.rag_fakes import make_document

LONG_BODY = (
    """Intro line about the project.

## Architecture
The router sends each message to an artifact.

### Routing
"""
    + "\n".join(f"- Rule {number}: " + "x" * 60 for number in range(12))
    + """

## Results
Costs fell sharply.
"""
)


def test_short_document_is_one_chunk_with_a_contextual_header() -> None:
    document = make_document("wakau", "## Wakau\nShort-video recommendations.", section="Projects")

    [chunk] = chunk_document(document)

    assert chunk.chunk_id == "wakau#0"
    assert chunk.header == "Ganesh R > Projects > Wakau"
    assert chunk.text == document.body
    assert chunk.embed_text.startswith("Ganesh R > Projects > Wakau\n\n## Wakau")


def test_long_document_splits_at_headings_and_keeps_the_heading_path() -> None:
    chunks = chunk_document(make_document("finance-bot", LONG_BODY), max_chars=400)

    paths = [chunk.heading_path for chunk in chunks]
    assert paths[0] == ()
    assert ("Architecture",) in paths
    assert ("Architecture", "Routing") in paths
    assert paths[-1] == ("Results",)
    assert all(len(chunk.text) <= 400 for chunk in chunks)
    routing = [chunk for chunk in chunks if chunk.heading_path == ("Architecture", "Routing")]
    assert len(routing) > 1
    assert routing[0].header == "Ganesh R > Projects > Finance Bot > Architecture > Routing"
    assert [chunk.part for chunk in routing] == list(range(len(routing)))


def test_split_pieces_overlap_by_one_paragraph() -> None:
    chunks = chunk_document(make_document("finance-bot", LONG_BODY), max_chars=400)
    routing = [chunk for chunk in chunks if chunk.heading_path == ("Architecture", "Routing")]

    last_line_of_first = routing[0].text.splitlines()[-1]
    assert routing[1].text.splitlines()[0] == last_line_of_first


def test_chunk_ids_are_stable_and_unique() -> None:
    document = make_document("finance-bot", LONG_BODY)

    first = chunk_document(document, max_chars=400)
    second = chunk_document(document, max_chars=400)

    assert [chunk.chunk_id for chunk in first] == [chunk.chunk_id for chunk in second]
    assert [chunk.point_id for chunk in first] == [chunk.point_id for chunk in second]
    assert len({chunk.chunk_id for chunk in first}) == len(first)


def test_repeated_headings_get_distinct_ids() -> None:
    body = "## Notes\n" + "a" * 250 + "\n\n## Notes\n" + "b" * 250
    chunks = chunk_document(make_document("doc", body), max_chars=300)

    assert [chunk.chunk_id for chunk in chunks] == ["doc/notes#0", "doc/notes~1#0"]


def test_heading_that_repeats_the_doc_id_is_left_out_of_the_chunk_id() -> None:
    body = "## Wakau\n" + "w" * 250 + "\n\n## Results\n" + "r" * 250
    chunks = chunk_document(make_document("wakau", body), max_chars=300)

    assert [chunk.chunk_id for chunk in chunks] == ["wakau#0", "wakau/results#0"]


def test_content_hash_changes_only_when_text_changes() -> None:
    original = chunk_document(make_document("doc", "Same text."))[0]
    same = chunk_document(make_document("doc", "Same text."))[0]
    edited = chunk_document(make_document("doc", "Edited text."))[0]

    assert original.content_hash == same.content_hash
    assert original.content_hash != edited.content_hash


def test_payload_holds_what_answers_and_filters_need() -> None:
    chunk = chunk_document(make_document("wakau", "Body"))[0]

    payload = chunk.payload()

    assert payload["doc_id"] == "wakau"
    assert payload["type"] == "project"
    assert payload["url"] == "/projects#wakau"
    assert payload["text"] == "Body"
    assert payload["content_hash"] == chunk.content_hash


def test_oversized_paragraph_is_split_into_lines() -> None:
    body = "\n".join(f"Key {number}: " + "v" * 80 for number in range(8))
    chunks = chunk_document(make_document("doc", body), max_chars=250)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 250 for chunk in chunks)


def test_max_chars_has_a_floor() -> None:
    with pytest.raises(ValueError):
        chunk_document(make_document("doc", "Body"), max_chars=50)


def test_split_sections_keeps_text_before_the_first_heading() -> None:
    sections = split_sections("Lead\n\n## A\nOne\n### B\nTwo\n## C\nThree")

    assert [section.heading_path for section in sections] == [(), ("A",), ("A", "B"), ("C",)]
    assert sections[2].text == "### B\nTwo"


def test_split_paragraphs_separates_list_items_and_blank_lines() -> None:
    assert split_paragraphs("Intro\n- one\n- two\n\nOutro\ncontinued") == [
        "Intro",
        "- one",
        "- two",
        "Outro\ncontinued",
    ]


def test_pack_paragraphs_never_splits_a_paragraph() -> None:
    assert pack_paragraphs(["x" * 50, "y" * 500, "z" * 50], max_chars=100) == ["x" * 50, "y" * 500, "z" * 50]


def test_build_header_skips_repeated_titles() -> None:
    document = make_document("wakau", "Body", section="Projects")

    assert build_header(document, ("Wakau", "Results")) == "Ganesh R > Projects > Wakau > Results"


def test_slugify() -> None:
    assert slugify("Software Engineering & Cloud") == "software-engineering-cloud"
    assert slugify("!!!") == "section"


def test_real_knowledge_files_chunk_cleanly() -> None:
    documents = load_knowledge_documents()
    chunks = chunk_documents(documents)

    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)
    assert {chunk.doc_id for chunk in chunks} == {document.doc_id for document in documents}
    assert all(chunk.header.startswith("Ganesh R > ") for chunk in chunks)
