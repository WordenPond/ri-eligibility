"""Data classification for fact attributes (drives encryption, access, logging, export)."""

from enum import StrEnum
from typing import Any

from pydantic import Field


class DataClass(StrEnum):
    """Ordered from least to most restricted (see :data:`SENSITIVITY`)."""

    PUBLIC = "public"
    PII = "pii"  # personally identifiable information
    PHI = "phi"  # protected health information (HIPAA)
    SSA = "ssa"  # data from SSA under a computer matching agreement
    FTI = "fti"  # federal tax information (IRS Pub 1075)
    CFR42_PART2 = "42cfr2"  # substance use disorder records (42 CFR Part 2)


SENSITIVITY = {dc: rank for rank, dc in enumerate(DataClass)}
SCHEMA_KEY = "x-data-class"


def classified(data_class: DataClass, default: Any = ..., **kwargs: Any) -> Any:
    """A Pydantic ``Field`` tagged with its data class (required on every fact attribute)."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra[SCHEMA_KEY] = data_class.value
    return Field(default, json_schema_extra=extra, **kwargs)


def most_restrictive(classes: set[DataClass]) -> DataClass:
    return max(classes, key=SENSITIVITY.__getitem__, default=DataClass.PUBLIC)
