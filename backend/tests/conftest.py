"""Shared pytest setup.

Tests marked ``@pytest.mark.live`` call a real paid API (OpenAI). They are
skipped unless the ``OPENAI_API_KEY`` environment variable is set, so the
default run (locally and in CI) stays offline and free. The key in
``backend/.env`` does not count: export it in the shell to opt in, e.g.
``OPENAI_API_KEY=sk-... python -m pytest -m live``.
"""

import logging
import os

import pytest

# Keep tests away from real services and production behaviour, whatever
# backend/.env contains: environment variables win over .env in
# pydantic-settings, and this runs before any test module imports the app.
# Without it, a local run with real keys in .env would use the real Upstash
# rate-limit counters, send traces to Langfuse and switch the chat into RAG mode.
TEST_ENV_OVERRIDES = {
    "RAG_ENABLED": "false",
    "REDIS_URL": "",
    "QDRANT_URL": "",
    "QDRANT_API_KEY": "",
    "LANGFUSE_PUBLIC_KEY": "",
    "LANGFUSE_SECRET_KEY": "",
    "LANGFUSE_HOST": "",
    "CLIENT_IP_HEADER": "",
    "TRUSTED_PROXY_HOPS": "0",
    "GEMINI_API_KEY": "",
}
os.environ.update(TEST_ENV_OVERRIDES)

# Enables the ``pytester`` fixture used by test_live_marker.py.
pytest_plugins = ["pytester"]

logger = logging.getLogger("webpf.tests")

LIVE_SKIP_REASON = "live test: set the OPENAI_API_KEY environment variable to run it"


def live_tests_enabled() -> bool:
    """True when a real API key is available in the environment."""
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip every ``live``-marked test when no API key is set."""
    if live_tests_enabled():
        return
    skip_live = pytest.mark.skip(reason=LIVE_SKIP_REASON)
    skipped = 0
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
            skipped += 1
    if skipped:
        logger.info("Skipped %d live test(s): OPENAI_API_KEY not set", skipped)


@pytest.fixture(autouse=True)
def _fresh_token_budget() -> None:
    """Start every test with unused daily token budgets.

    Imported here, not at module level, so test modules can set CHAT_MODE and
    reload settings before the app is first imported.
    """
    from app.services.usage_budget import gemini_budget, token_budget

    token_budget.reset()
    gemini_budget.reset()
    gemini_budget.attach_store(None)  # the startup tests connect it to a fake Redis
