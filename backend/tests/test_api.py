"""End-to-end API tests using FastAPI's TestClient (chat in mock mode)."""

import json
import logging
import os

import pytest
from fastapi.testclient import TestClient

os.environ["CHAT_MODE"] = "mock"

import app.core.config as config_module
from app.core.config import get_settings

get_settings.cache_clear()
config_module.settings = get_settings()

import app.api.routes.chat as chat_routes
import app.api.routes.contact as contact_routes
from app.core.logging_config import REQUEST_ID_HEADER
from app.main import app
from app.services.email_service import EmailServiceError
from app.services.openai_service import FALLBACK_MESSAGE, ChatReply, ChatStreamEvent
from app.services.usage_budget import token_budget

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] in {"ok", "degraded"}
    assert payload["chat_mode"] == "mock"
    assert payload["chat_content_loaded"] is True
    assert "contact_mode" in payload
    assert isinstance(payload["contact_configured"], bool)


def test_chat_mock_mode() -> None:
    response = client.post(
        "/api/chat",
        json={"message": "Tell me about your skills", "history": []},
    )
    assert response.status_code == 200
    payload = response.json()
    assert "answer" in payload
    assert payload["answer"]


def test_chat_declines_salary_questions() -> None:
    from app.services.openai_service import COMPENSATION_DECLINE_MESSAGE

    response = client.post("/api/chat", json={"message": "What is his expected salary?", "history": []})

    assert response.status_code == 200
    assert response.json()["answer"] == COMPENSATION_DECLINE_MESSAGE


def test_chat_rejects_empty_message() -> None:
    response = client.post("/api/chat", json={"message": "   ", "history": []})
    assert response.status_code == 400


def test_chat_rejects_message_too_long() -> None:
    response = client.post(
        "/api/chat",
        json={"message": "x" * 4001, "history": []},
    )
    assert response.status_code == 422


def test_chat_accepts_a_long_conversation_by_keeping_recent_history(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: ~10 questions used to fail with "List should have at most 20
    # items after validation, not 21" because the full history was rejected.
    received: dict = {}

    async def _capture(message: str, history: list) -> ChatReply:
        received["history"] = history
        return ChatReply("ok", "llm")

    monkeypatch.setattr(chat_routes, "generate_chat_reply", _capture)
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(31)]

    response = client.post("/api/chat", json={"message": "Next question", "history": history})

    assert response.status_code == 200
    assert len(received["history"]) == 20
    assert received["history"][-1].content == "m30"


def test_chat_rejects_missing_message_field() -> None:
    response = client.post("/api/chat", json={"history": []})
    assert response.status_code == 422


def test_chat_reports_where_the_answer_came_from() -> None:
    suggested = client.post("/api/chat", json={"message": "What AI projects have you built?"})
    mock = client.post("/api/chat", json={"message": "Something else"})

    assert suggested.json()["source"] == "suggested"
    assert mock.json()["source"] == "mock"


def _stream_events(response) -> list[dict]:  # type: ignore[no-untyped-def]
    """Parse a text/event-stream body into its JSON payloads."""
    events = []
    for block in response.text.split("\n\n"):
        if block.startswith("data: "):
            events.append(json.loads(block[len("data: ") :]))
    return events


def test_chat_stream_sends_deltas_then_done_with_the_request_id() -> None:
    response = client.post("/api/chat/stream", json={"message": "Tell me about your skills", "history": []})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    events = _stream_events(response)
    assert events[0]["type"] == "delta"
    assert "Tell me about your skills" in events[0]["text"]
    assert events[-1] == {"type": "done", "source": "mock", "request_id": response.headers[REQUEST_ID_HEADER]}


def test_chat_stream_serves_suggested_questions_from_fixed_answers() -> None:
    response = client.post("/api/chat/stream", json={"message": "Are you looking for a new full-time role?"})

    events = _stream_events(response)
    assert "Pune" in events[0]["text"]
    assert events[-1]["source"] == "suggested"


def test_chat_stream_rejects_a_blank_question_before_streaming() -> None:
    response = client.post("/api/chat/stream", json={"message": "   "})

    assert response.status_code == 400
    assert response.json()["detail"] == "Message cannot be empty"


def test_chat_stream_ends_with_an_error_event_on_an_unexpected_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _broken(_plan: object):  # type: ignore[no-untyped-def]
        yield ChatStreamEvent("delta", "Partial ")
        raise RuntimeError("boom")

    monkeypatch.setattr(chat_routes, "stream_chat_reply", _broken)

    events = _stream_events(client.post("/api/chat/stream", json={"message": "Hello"}))

    assert events[0] == {"type": "delta", "text": "Partial "}
    assert events[-1]["type"] == "error"


def test_chat_falls_back_when_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = chat_routes.settings
    monkeypatch.setattr(settings, "chat_mode", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(settings, "chat_enabled", False)

    response = client.post("/api/chat", json={"message": "Hello"})
    health = client.get("/api/health").json()

    assert response.json() == {"answer": FALLBACK_MESSAGE, "source": "fallback", "sources": []}
    assert health["chat_available"] is False
    assert health["status"] == "degraded"


def test_health_reports_degraded_once_the_daily_budget_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_routes.settings, "chat_daily_token_budget", 100)
    assert client.get("/api/health").json()["chat_available"] is True

    token_budget.record(100)

    assert client.get("/api/health").json()["chat_available"] is False


def test_feedback_is_logged_with_short_excerpts(caplog: pytest.LogCaptureFixture) -> None:
    body = {
        "request_id": "abc123",
        "rating": "down",
        "source": "llm",
        "question": "What   does\nGanesh do?",
        "answer": "x" * 900,
    }
    with caplog.at_level(logging.INFO, logger="webpf.feedback"):
        response = client.post("/api/feedback", json=body)

    assert response.status_code == 200
    assert response.json() == {"recorded": True}
    record = next(record for record in caplog.records if record.name == "webpf.feedback")
    assert record.__dict__["rating"] == "down"
    assert record.__dict__["rated_request_id"] == "abc123"
    assert record.__dict__["answer_source"] == "llm"
    assert record.__dict__["question"] == "What does Ganesh do?"
    assert len(record.__dict__["answer"]) == 500


@pytest.mark.parametrize(
    "body",
    [
        {"request_id": "abc", "rating": "meh"},
        {"request_id": "bad id with spaces", "rating": "up"},
        {"rating": "up"},
        {"request_id": "abc", "rating": "up", "source": "other"},
    ],
)
def test_feedback_rejects_invalid_ratings(body: dict) -> None:
    assert client.post("/api/feedback", json=body).status_code == 422


def test_contact_form_mock_mode_does_not_claim_delivery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(contact_routes, "send_contact_email", lambda **_kwargs: False)

    response = client.post(
        "/api/contact",
        json={
            "name": "Jane Doe",
            "email": "jane@example.com",
            "subject": "Freelance inquiry",
            "message": "I would like to discuss a project with you.",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["delivered"] is False
    assert "no email was sent" in payload["message"]


def test_contact_form_reports_success_when_delivered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(contact_routes, "send_contact_email", lambda **_kwargs: True)

    response = client.post(
        "/api/contact",
        json={
            "name": "Jane Doe",
            "email": "jane@example.com",
            "subject": "Hello",
            "message": "Test message",
        },
    )
    assert response.status_code == 200
    assert response.json() == {"message": "Your message has been sent successfully.", "delivered": True}


def test_contact_rejects_invalid_email() -> None:
    response = client.post(
        "/api/contact",
        json={
            "name": "Jane Doe",
            "email": "not-an-email",
            "subject": "Hello",
            "message": "Test message",
        },
    )
    assert response.status_code == 422


def test_contact_rejects_missing_fields() -> None:
    response = client.post("/api/contact", json={"name": "Jane Doe"})
    assert response.status_code == 422


def test_contact_returns_503_when_email_delivery_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_email_service_error(**_kwargs: object) -> None:
        raise EmailServiceError("Unable to send your message right now. Please try again shortly.")

    monkeypatch.setattr(contact_routes, "send_contact_email", _raise_email_service_error)

    response = client.post(
        "/api/contact",
        json={
            "name": "Jane Doe",
            "email": "jane@example.com",
            "subject": "Hello",
            "message": "Test message",
        },
    )
    assert response.status_code == 503
    assert "try again" in response.json()["detail"]


def test_unhandled_exception_returns_json_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _raise_unexpected_error(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("boom")

    monkeypatch.setattr(chat_routes, "generate_chat_reply", _raise_unexpected_error)

    # A real client never sees a Python traceback: the global handler turns any
    # unhandled exception into a plain JSON 500. TestClient re-raises by default
    # for debuggability, so this check needs raise_server_exceptions=False to see
    # what an actual browser would receive.
    lenient_client = TestClient(app, raise_server_exceptions=False)
    response = lenient_client.post("/api/chat", json={"message": "Hello", "history": []})
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"detail": "Internal server error"}


@pytest.mark.parametrize("field", ["name", "subject", "message"])
def test_contact_rejects_blank_fields(field: str) -> None:
    body = {"name": "Jane Doe", "email": "jane@example.com", "subject": "Hello", "message": "Test message"}
    response = client.post("/api/contact", json={**body, field: "   "})
    assert response.status_code == 422
