"""Versioned registry of fact types (ADR 0005: JSONB validated by a registry, never EAV).

A fact type is a Pydantic model registered under a code and an integer version. Versions are
append-only: a changed schema is a new version, and rows keep the version they were written
with, so old facts always validate against the schema they were recorded under.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.facts.classification import SCHEMA_KEY, DataClass, most_restrictive

_CODE = re.compile(r"^[a-z][a-z0-9_]{1,49}$")
Upgrade = Callable[[dict[str, Any]], dict[str, Any]]


class RegistryError(Exception):
    """A fact type definition is invalid (a programming error, raised at import time)."""


class UnknownFactTypeError(LookupError):
    pass


class FactValidationError(ValueError):
    """Attributes do not match the fact type's schema. Messages never echo values."""

    def __init__(self, code: str, version: int, errors: list[str]) -> None:
        self.code, self.version, self.errors = code, version, errors
        super().__init__(f"{code} v{version}: " + "; ".join(errors))


@dataclass(frozen=True)
class FactType:
    code: str
    version: int
    model: type[BaseModel]
    description: str

    @property
    def json_schema(self) -> dict[str, Any]:
        return self.model.model_json_schema()

    @property
    def field_classes(self) -> dict[str, DataClass]:
        props = self.json_schema.get("properties", {})
        return {name: DataClass(props[name][SCHEMA_KEY]) for name in self.model.model_fields}

    @property
    def data_classes(self) -> set[DataClass]:
        return set(self.field_classes.values())

    @property
    def data_class(self) -> DataClass:
        return most_restrictive(self.data_classes)


class FactTypeRegistry:
    def __init__(self) -> None:
        self._types: dict[str, dict[int, FactType]] = {}
        self._upgrades: dict[tuple[str, int], Upgrade] = {}

    def register(
        self, code: str, version: int, model: type[BaseModel], description: str
    ) -> FactType:
        if not _CODE.match(code):
            raise RegistryError(f"invalid fact type code {code!r}")
        versions = self._types.setdefault(code, {})
        expected = max(versions, default=0) + 1
        if version != expected:
            raise RegistryError(f"{code}: next version must be {expected}, got {version}")
        if model.model_config.get("extra") != "forbid":
            raise RegistryError(f"{code} v{version}: model must set extra='forbid'")
        if not model.model_fields:
            raise RegistryError(f"{code} v{version}: model has no fields")
        props = model.model_json_schema().get("properties", {})
        unclassified = sorted(n for n in model.model_fields if SCHEMA_KEY not in props.get(n, {}))
        if unclassified:
            raise RegistryError(
                f"{code} v{version}: fields need a data class (use classified()): "
                + ", ".join(unclassified)
            )
        ft = FactType(code, version, model, description)
        versions[version] = ft
        return ft

    def fact_type(
        self, code: str, version: int, description: str
    ) -> Callable[[type[BaseModel]], type[BaseModel]]:
        """Class decorator form of :meth:`register`."""

        def decorate(model: type[BaseModel]) -> type[BaseModel]:
            self.register(code, version, model, description)
            return model

        return decorate

    def upgrade(self, code: str, version: int) -> Callable[[Upgrade], Upgrade]:
        """Decorator for what turns attributes of the version before into this one, where the
        same value has come to mean something else."""
        self.get(code, version)

        def decorate(convert: Upgrade) -> Upgrade:
            self._upgrades[code, version] = convert
            return convert

        return decorate

    def current(self, code: str, version: int, attributes: dict[str, Any]) -> dict[str, Any]:
        """Stored attributes in the terms of the latest version. What is stored stays as it is."""
        for later in range(version + 1, self.get(code).version + 1):
            if convert := self._upgrades.get((code, later)):
                attributes = convert(attributes)
        return attributes

    def get(self, code: str, version: int | None = None) -> FactType:
        """A specific version, or the latest when ``version`` is None."""
        versions = self._types.get(code)
        if not versions:
            raise UnknownFactTypeError(code)
        chosen = max(versions) if version is None else version
        try:
            return versions[chosen]
        except KeyError:
            raise UnknownFactTypeError(f"{code} v{version}") from None

    def all(self) -> list[FactType]:
        return [ft for code in sorted(self._types) for _, ft in sorted(self._types[code].items())]

    def validate(
        self, code: str, data: dict[str, Any], version: int | None = None
    ) -> tuple[FactType, dict[str, Any]]:
        """Validate ``data``; returns the fact type used and the JSON-ready attributes."""
        ft = self.get(code, version)
        try:
            parsed = ft.model.model_validate(data)
        except ValidationError as exc:
            # Location and message only: never include the input value (it may be PII).
            errors = [
                f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
                for e in exc.errors()
            ]
            raise FactValidationError(ft.code, ft.version, errors) from None
        return ft, parsed.model_dump(mode="json")

    def parse(self, code: str, version: int, attributes: dict[str, Any]) -> BaseModel:
        """Load stored attributes with the exact version they were written under."""
        return self.get(code, version).model.model_validate(attributes)


REGISTRY = FactTypeRegistry()
