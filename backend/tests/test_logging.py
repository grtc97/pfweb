"""Tests for structured logging and request IDs (app/core/logging_config.py)."""

import json
import logging
import os

import pytest
from fastapi.testclient import TestClient

os.environ["CHAT_MODE"] = "mock"

from app.core.logging_config import (
    REQUEST_ID_HEADER,
    JsonFormatter,
    RequestIdFilter,
    choose_request_id,
    request_id_var,
    resolve_log_format,
)
from app.main import app

client = TestClient(app)


def _record(message: str = "hello", **extra: object) -> logging.LogRecord:
    record = logging.makeLogRecord({"name": "webpf", "levelname": "INFO", "msg": message, **extra})
    RequestIdFilter().filter(record)
    return record


def test_json_formatter_writes_one_json_object_with_extra_fields() -> None:
    token = request_id_var.set("abc123")
    try:
        line = JsonFormatter().format(_record("chat answered", status=200, duration_ms=12.5))
    finally:
        request_id_var.reset(token)

    payload = json.loads(line)
    assert payload["message"] == "chat answered"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "webpf"
    assert payload["request_id"] == "abc123"
    assert payload["status"] == 200
    assert payload["duration_ms"] == 12.5
    assert payload["time"].endswith("+00:00")


def test_json_formatter_includes_the_exception() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = _record("failed", exc_info=sys.exc_info())

    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in payload["exception"]


@pytest.mark.parametrize(
    ("configured", "environment", "expected"),
    [
        ("", "production", "json"),
        ("", "development", "text"),
        ("text", "production", "text"),
        ("JSON", "development", "json"),
        ("nonsense", "development", "text"),
    ],
)
def test_log_format_defaults_to_json_only_in_production(configured: str, environment: str, expected: str) -> None:
    assert resolve_log_format(configured, environment) == expected


def test_incoming_request_ids_are_reused_only_when_safe() -> None:
    assert choose_request_id("req-123_abc.9") == "req-123_abc.9"
    for unsafe in ["", None, "has space", "a" * 65, "x\nInjected: header"]:
        generated = choose_request_id(unsafe)
        assert generated != unsafe
        assert len(generated) == 32


def test_every_response_carries_a_request_id_header() -> None:
    first = client.get("/api/health").headers[REQUEST_ID_HEADER]
    second = client.get("/api/health").headers[REQUEST_ID_HEADER]

    assert len(first) == 32
    assert first != second


def test_a_safe_incoming_request_id_is_echoed_back() -> None:
    response = client.get("/api/health", headers={REQUEST_ID_HEADER: "trace-42"})

    assert response.headers[REQUEST_ID_HEADER] == "trace-42"


def test_each_request_logs_one_summary_line_without_the_query_string(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="webpf.access"):
        client.get("/api/health?secret=should-not-be-logged", headers={REQUEST_ID_HEADER: "trace-7"})

    records = [record for record in caplog.records if record.name == "webpf.access"]
    assert len(records) == 1
    record = records[0]
    assert record.__dict__["method"] == "GET"
    assert record.__dict__["path"] == "/api/health"
    assert record.__dict__["status"] == 200
    assert record.__dict__["duration_ms"] >= 0
    assert "secret" not in record.getMessage()
    assert "secret" not in str(record.__dict__["path"])
