"""ORM models. Import every model module here so Alembic sees the full metadata."""

from app.models.person import (
    IdentifierType,
    IdentityLink,
    MatchMethod,
    NameUse,
    Person,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
    PersonStatus,
    SexAtBirth,
)

__all__ = [
    "IdentifierType",
    "IdentityLink",
    "MatchMethod",
    "NameUse",
    "Person",
    "PersonDemographic",
    "PersonIdentifier",
    "PersonName",
    "PersonStatus",
    "SexAtBirth",
]
