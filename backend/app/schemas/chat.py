"""Request/response models for the chat API."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

# Only the most recent messages are useful to the model (and they cost tokens),
# so longer histories are trimmed instead of rejected.
MAX_HISTORY_MESSAGES = 20


class ChatMessage(BaseModel):
    """One earlier turn of the conversation."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    """A new question plus recent history (capped to limit token cost)."""

    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessage] = Field(default_factory=list)

    @field_validator("history", mode="before")
    @classmethod
    def keep_recent_history(cls, value: object) -> object:
        """Keep only the last MAX_HISTORY_MESSAGES items.

        Rejecting long histories made a long conversation fail with
        "List should have at most 20 items" after about 10 questions.
        """
        if isinstance(value, list) and len(value) > MAX_HISTORY_MESSAGES:
            return value[-MAX_HISTORY_MESSAGES:]
        return value


AnswerSource = Literal["llm", "suggested", "guard", "fallback", "mock", "abstain", "small_talk"]


class SourceRef(BaseModel):
    """A retrieved source the answer may cite as [number] (RAG mode only)."""

    number: int
    title: str
    section: str
    url: str


class ChatResponse(BaseModel):
    """The assistant's answer, where it came from, and the sources it could cite."""

    answer: str
    source: AnswerSource = "llm"
    sources: list[SourceRef] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    """A visitor's thumbs up/down on one answer.

    ``request_id`` is the answer's ``X-Request-ID``, which links the rating to
    that request's log lines (source, model, tokens). The question and answer
    are optional and cut to a short length before they are logged.
    """

    request_id: str = Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")
    rating: Literal["up", "down"]
    source: AnswerSource | None = None
    question: str = Field(default="", max_length=4000)
    answer: str = Field(default="", max_length=8000)


class FeedbackResponse(BaseModel):
    """Acknowledgement that the rating was recorded."""

    recorded: bool = True
