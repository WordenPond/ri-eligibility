"""A notice as the API shows it (#114): docs/architecture/snap-notice.md."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel

from app.notices import Language


class SourceOut(BaseModel):
    """The law or regulation a statement rests on."""

    source: str
    url: str


class LineOut(BaseModel):
    """A line of a table, such as a month and its amount."""

    label: str
    value: str


class PassageOut(BaseModel):
    """One statement, with a list or a table under it if it has one."""

    text: str
    items: list[str] = []
    lines: list[LineOut] = []
    reason_code: str | None = None  # the reason it explains
    sources: list[SourceOut]


class SectionOut(BaseModel):
    id: str  # the same in every language
    heading: str
    passages: list[PassageOut]


class ContactOut(BaseModel):
    label: str
    name: str | None = None
    phone: str


class NoticeOut(BaseModel):
    """``contacts`` is whom to call today. Everything else follows from the determination, and
    stays the same."""

    determination_id: uuid.UUID
    application_id: uuid.UUID
    kind: Literal["approval", "denial"]
    language: Language
    wording_version: int
    draft: bool  # nobody has reviewed the wording
    demo: bool  # made in DEMO MODE, with a figure that nobody had reviewed
    dated: date  # the day of the decision in Rhode Island
    addressee: str
    title: str
    disclaimers: list[str]  # always shown with the notice
    sections: list[SectionOut]
    contacts: list[ContactOut]
