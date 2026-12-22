"""Sign-ins linked to people (#20): docs/architecture/account-links.md."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.account_link import LinkKind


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
