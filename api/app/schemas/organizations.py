"""Organizations and their members (#20): docs/architecture/organizations.md."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.organization import ORGANIZATION_CODE


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class OrganizationIn(_Model):
    """``code``: a short id, set once: lower-case letters, digits and hyphens."""

    code: Annotated[str, StringConstraints(pattern=ORGANIZATION_CODE)]
    name: Name


class RenameIn(_Model):
    name: Name


class OrganizationOut(_Model):
    id: uuid.UUID
    code: str
    name: str
    active: bool
    deactivated_at: datetime | None
    members: int  # who belongs now


class OrganizationListOut(_Model):
    organizations: list[OrganizationOut]


class MemberIn(_Model):
    subject: str = Field(min_length=1, max_length=200)  # someone who has signed in


class MemberOut(_Model):
    id: uuid.UUID
    subject: str
    username: str | None
    started_at: datetime
    ended_at: datetime | None


class MemberListOut(_Model):
    members: list[MemberOut]


class OrganizationRefOut(_Model):
    id: uuid.UUID
    name: str


class UserOut(_Model):
    subject: str
    username: str | None
    organization: OrganizationRefOut | None


class UserListOut(_Model):
    users: list[UserOut]
