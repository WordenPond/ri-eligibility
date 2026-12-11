"""Shared column types."""

from enum import StrEnum

from sqlalchemy import Enum


def str_enum[E: StrEnum](cls: type[E], length: int = 30) -> Enum:
    """A VARCHAR column holding a StrEnum's *values*, validated on the way in."""
    return Enum(
        cls,
        native_enum=False,
        length=length,
        validate_strings=True,
        values_callable=lambda e: [m.value for m in e],
    )
