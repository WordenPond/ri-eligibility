"""Fact-type registry: typed, versioned, classified JSONB attributes (#16)."""

from app.facts import enrollment as _enrollment_types  # noqa: F401  (registers T-MSIS types)
from app.facts import types as _builtin_types  # noqa: F401  (registers built-in types)
from app.facts.classification import DataClass, classified, most_restrictive
from app.facts.registry import (
    REGISTRY,
    FactType,
    FactTypeRegistry,
    FactValidationError,
    RegistryError,
    UnknownFactTypeError,
)

__all__ = [
    "REGISTRY",
    "DataClass",
    "FactType",
    "FactTypeRegistry",
    "FactValidationError",
    "RegistryError",
    "UnknownFactTypeError",
    "classified",
    "most_restrictive",
]
