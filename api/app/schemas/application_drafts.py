"""Applications saved to finish later (#42): docs/architecture/application-drafts.md."""

import json
import uuid
from datetime import date, datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.models.application_draft import DraftForm

# What a form's draft may hold, as JSON: far more than any household needs, and a guard against a
# request that would fill the database. Not a policy figure.
MAX_CONTENT_CHARS = 512 * 1024


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DraftNameIn(_Model):
    """A person's name as typed so far, possibly blank: what the list of drafts shows."""

    given_name: str = Field(max_length=100)
    family_name: str = Field(max_length=100)


class DraftIn(_Model):
    """A save. ``version``: the one it was opened at, or 0 for a draft never saved.
    ``content``: what the form holds, as the form's own JSON; the API never reads it. ``names``
    and ``application_date`` are said apart from it, for the list."""

    form: DraftForm
    version: int = Field(ge=0)
    application_date: date | None = None
    names: list[DraftNameIn] = Field(max_length=20)
    content: dict[str, Any]

    @model_validator(mode="after")
    def _not_too_large(self) -> Self:
        if len(json_text(self.content)) > MAX_CONTENT_CHARS:
            raise PydanticCustomError("too_large", "Too much to save")
        return self


def json_text(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


class DraftSavedOut(_Model):
    submission_key: uuid.UUID
    version: int
    saved_at: datetime


class DraftSummaryOut(_Model):
    """A draft still open. ``saved_by_you``: whether the latest save was the caller's own; who
    else saved it is never said by name."""

    submission_key: uuid.UUID
    form: DraftForm
    version: int
    application_date: date | None
    names: list[DraftNameIn]
    created_at: datetime
    saved_at: datetime
    saved_by_you: bool


class DraftOut(DraftSummaryOut):
    content: dict[str, Any]


class DraftListOut(_Model):
    drafts: list[DraftSummaryOut]  # the oldest application date first, then undated
