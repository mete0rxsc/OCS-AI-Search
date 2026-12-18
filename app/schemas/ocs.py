from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OCSQueryRequest(BaseModel):
    """Fields sent by an OCS AnswererWrapper data mapping."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    title: str = Field(min_length=1, max_length=20_000)
    options: object = ""
    question_type: object = Field(default="", alias="type")
    images: object = None
    suggestion_title: str | None = Field(default=None, max_length=20_000)
    suggestion_options: object = None

    @field_validator("title")
    @classmethod
    def title_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title must contain non-whitespace text")
        return value.strip()


class OCSAnswerData(BaseModel):
    answer: str
    tags: list[str] = Field(default_factory=lambda: ["AI"])


class OCSSuccessResponse(BaseModel):
    code: int = 0
    data: OCSAnswerData


class OCSErrorResponse(BaseModel):
    code: int = 1
    message: str
