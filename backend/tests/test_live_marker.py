"""Checks that the ``live`` marker keeps paid API calls out of normal runs."""

import pytest

from tests.conftest import LIVE_SKIP_REASON, live_tests_enabled


def test_live_marker_is_registered(pytestconfig: pytest.Config) -> None:
    markers = pytestconfig.getini("markers")
    assert any(marker.startswith("live:") for marker in markers)


def test_live_tests_follow_the_environment_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert live_tests_enabled() is False

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert live_tests_enabled() is True


def test_live_tests_are_skipped_without_a_key(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    pytester.makeconftest(
        "from tests_conftest_under_test import *\nfrom tests_conftest_under_test import pytest_collection_modifyitems\n"
    )
    import inspect

    import tests.conftest as real_conftest

    pytester.makepyfile(tests_conftest_under_test=inspect.getsource(real_conftest))
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\nmarkers =\n    live: real API\n")
    pytester.makepyfile(
        test_sample="""
import pytest

@pytest.mark.live
def test_calls_real_api():
    raise AssertionError("must not run without a key")

def test_offline():
    assert True
"""
    )

    result = pytester.runpytest("-rs", plugins=[])
    result.assert_outcomes(passed=1, skipped=1)
    result.stdout.fnmatch_lines([f"*{LIVE_SKIP_REASON}*"])
