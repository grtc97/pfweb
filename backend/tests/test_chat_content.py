"""Checks on the chatbot's knowledge file (backend/app/content/chatcontent.md).

The chatbot's content is deliberately independent of the website's content
(frontend/public/content/websitecontent.md): either can be edited without
affecting the other.
"""

from app.core.config import BACKEND_ROOT, settings

CHAT_CONTENT = (BACKEND_ROOT / settings.chat_content_path).read_text(encoding="utf-8")
WEBSITE_CONTENT_PATH = BACKEND_ROOT.parent / "frontend" / "public" / "content" / "websitecontent.md"


def test_chatbot_reads_its_own_file_not_the_website_content() -> None:
    chat_path = (BACKEND_ROOT / settings.chat_content_path).resolve()

    assert chat_path.name == "chatcontent.md"
    assert chat_path.parent == (BACKEND_ROOT / "app" / "content").resolve()
    assert chat_path != WEBSITE_CONTENT_PATH.resolve()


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
