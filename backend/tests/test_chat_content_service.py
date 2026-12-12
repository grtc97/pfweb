"""Tests for loading the chatbot knowledge folder."""

from pathlib import Path

import pytest

from app.services import chat_content_service

DOC = "---\nid: {doc_id}\ntype: profile\nsection: {section}\ntitle: T\norder: {order}\n---\n\n{body}\n"


def _point_at(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    monkeypatch.setattr(chat_content_service.settings, "chat_content_dir", str(path))


def _write(folder: Path, name: str, doc_id: str, section: str, order: int, body: str) -> None:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DOC.format(doc_id=doc_id, section=section, order=order, body=body), encoding="utf-8")


def test_loads_documents_in_order_with_section_headings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _write(tmp_path, "b.md", "second", "About", 20, "Second body")
    _write(tmp_path, "sub/a.md", "first", "About", 10, "First body")
    _write(tmp_path, "c.md", "third", "Contact", 30, "Third body")
    _point_at(monkeypatch, tmp_path)

    assert chat_content_service.load_chat_content() == (
        "# About\n\nFirst body\n\nSecond body\n\n# Contact\n\nThird body"
    )
    assert chat_content_service.chat_content_exists() is True


def test_missing_folder_falls_back_to_empty(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _point_at(monkeypatch, tmp_path / "missing")

    assert chat_content_service.load_chat_content() == ""
    assert chat_content_service.chat_content_exists() is False


def test_unreadable_file_is_skipped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _write(tmp_path, "good.md", "good", "About", 10, "Good body")
    (tmp_path / "binary.md").write_bytes(b"\xff\xfe\xfa invalid utf-8")
    _point_at(monkeypatch, tmp_path)

    assert chat_content_service.load_chat_content() == "# About\n\nGood body"


def test_relative_dir_is_backend_relative(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_content_service.settings, "chat_content_dir", "app/content/knowledge")

    assert chat_content_service.resolve_content_dir() == chat_content_service.BACKEND_ROOT / "app/content/knowledge"
