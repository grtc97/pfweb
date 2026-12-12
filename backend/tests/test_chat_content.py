"""Checks on the chatbot's real knowledge folder (backend/app/content/knowledge/).

The chatbot's content is deliberately independent of the website's content:
either can be edited without affecting the other.
"""

import re

from app.core.config import BACKEND_ROOT, settings
from app.rag.documents import find_document_files
from app.services.chat_content_service import load_chat_content, load_knowledge_documents, resolve_content_dir

CHAT_CONTENT = load_chat_content()
DOCUMENTS = load_knowledge_documents()
PROJECTS_SOURCE = BACKEND_ROOT.parent / "frontend" / "src" / "content" / "projects.ts"
# Site pages and on-page anchors a document's url may point to.
SITE_PAGES = {"/", "/experience", "/projects", "/contact"}
EXPERIENCE_ANCHORS = {"experience", "skills", "education", "honors"}


def test_chatbot_reads_its_own_folder_not_the_website_content() -> None:
    content_dir = resolve_content_dir().resolve()

    assert settings.chat_content_dir == "app/content/knowledge"
    assert content_dir == (BACKEND_ROOT / "app" / "content" / "knowledge").resolve()


def test_every_knowledge_file_loads() -> None:
    # A file that fails to parse is skipped at runtime; here it must fail loudly.
    assert len(DOCUMENTS) == len(find_document_files(resolve_content_dir()))


def test_document_ids_are_unique() -> None:
    ids = [document.doc_id for document in DOCUMENTS]

    assert len(ids) == len(set(ids))


def test_every_document_links_to_a_real_page() -> None:
    for document in DOCUMENTS:
        page, _, anchor = document.url.partition("#")
        assert page in SITE_PAGES, document.source_path
        if page == "/experience":
            assert anchor in EXPERIENCE_ANCHORS, document.source_path


def test_project_links_match_project_cards_on_the_site() -> None:
    if not PROJECTS_SOURCE.exists():
        return  # frontend source not present (backend-only checkout)
    card_ids = set(re.findall(r"^\s*id: '([a-z0-9-]+)'", PROJECTS_SOURCE.read_text(encoding="utf-8"), flags=re.M))
    for document in DOCUMENTS:
        if document.doc_type == "project":
            assert document.url == f"/projects#{document.doc_id}"
            assert document.doc_id in card_ids, document.source_path


def test_chat_content_covers_the_full_time_job_search() -> None:
    assert "# Job Search" in CHAT_CONTENT
    for fact in ["full-time", "Pune", "remote", "join immediately", "No notice period"]:
        assert fact in CHAT_CONTENT, fact


def test_chat_content_says_freelancing_has_ended() -> None:
    lowered = CHAT_CONTENT.lower()

    assert "no longer taking freelance" in lowered
    assert "available for freelance projects" not in lowered
    assert "looking for freelance" not in lowered


def test_chat_content_has_no_salary_figures() -> None:
    lowered = CHAT_CONTENT.lower()

    for figure_hint in ["lpa", "lakh", "ctc", "₹", "inr", "per annum"]:
        assert figure_hint not in lowered, figure_hint


def test_chat_content_covers_projects_experience_education_and_skills() -> None:
    for section in ["# Experience", "# Projects", "# Technical Skills", "# Education", "# Honors-Awards", "# Contact"]:
        assert section in CHAT_CONTENT, section
    assert "Zero Token Architecture Finance Chatbot" in CHAT_CONTENT
    assert "Wakau" in CHAT_CONTENT
