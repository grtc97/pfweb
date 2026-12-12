"""Tests for the fixed small-talk replies (app/services/small_talk.py)."""

import pytest

from app.services.small_talk import GOODBYE_REPLY, GREETING_REPLY, THANKS_REPLY, normalize, small_talk_reply


@pytest.mark.parametrize(
    ("message", "reply"),
    [
        ("hi", GREETING_REPLY),
        ("Hello!!", GREETING_REPLY),
        ("hey there 👋", GREETING_REPLY),
        ("Good morning", GREETING_REPLY),
        ("Who are you?", GREETING_REPLY),
        ("what can you do", GREETING_REPLY),
        ("Thanks!", THANKS_REPLY),
        ("thank you so much", THANKS_REPLY),
        ("ok", THANKS_REPLY),
        ("Bye", GOODBYE_REPLY),
        ("see you", GOODBYE_REPLY),
    ],
)
def test_small_talk_gets_a_fixed_reply(message: str, reply: str) -> None:
    assert small_talk_reply(message) == reply


@pytest.mark.parametrize(
    "message",
    ["hi, what projects has he built?", "Thanks, and does he know AWS?", "Who is Ganesh?", "Help me hire him", ""],
)
def test_real_questions_are_not_small_talk(message: str) -> None:
    assert small_talk_reply(message) is None


def test_normalize() -> None:
    assert normalize("  Hello,   THERE!! ") == "hello there"
