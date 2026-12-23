"""Sign-ins linked to people (#20): docs/architecture/account-links.md."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.account_link import LinkKind
from app.models.notices import DeliveryMethod
from app.notices import Language
from app.rules import Program
from app.schemas.notice import NoticeKind, NoticeOut


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LinkIssueIn(_Model):
    kind: LinkKind
    # For a representative: the designation they act under (its lineage, as listed).
    representative: uuid.UUID | None = None


class LinkOut(_Model):
    """A link as staff see it: never the code, never the sign-in."""

    link_id: uuid.UUID
    person_id: uuid.UUID
    kind: LinkKind
    representative: uuid.UUID | None
    issued_at: datetime
    expires_at: datetime
    linked: bool
    linked_at: datetime | None
    ended_at: datetime | None


class LinkIssuedOut(LinkOut):
    code: str  # shown this once; only a keyed digest of it is kept


class LinksOut(_Model):
    links: list[LinkOut]


class LinkClaimIn(_Model):
    code: str = Field(min_length=1, max_length=40)


class MyPersonOut(_Model):
    person_id: uuid.UUID
    kind: LinkKind
    given_name: str | None
    family_name: str | None


class MyPeopleOut(_Model):
    people: list[MyPersonOut]


class MyNoticeOut(_Model):
    """A notice given about someone (#42): which, when and how; never what it says."""

    notice_id: uuid.UUID  # the record of its giving
    determination_id: uuid.UUID
    program: Program
    kind: NoticeKind
    language: Language
    method: DeliveryMethod
    given_on: date
    effective_on: date | None  # from when what it changes takes effect
    copy_for_representative: bool  # the copy given to an authorized representative
    demo: bool  # decided in DEMO MODE


class MyNoticesOut(_Model):
    notices: list[MyNoticeOut]


class MyNoticeTextOut(_Model):
    given: MyNoticeOut
    notice: NoticeOut
