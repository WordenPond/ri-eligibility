"""Generic person facts validated against the fact-type registry, and registry sync."""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.facts import REGISTRY, FactType, FactTypeRegistry
from app.models.facts import FactTypeRecord, PersonFact
from app.services.evidence import EvidenceRepository, Provenance

log = get_logger(__name__)


class RegistryDriftError(Exception):
    """A registered version in the database differs from the code. Versions are immutable:
    register a new version instead of editing an existing one."""


@dataclass(frozen=True)
class SyncResult:
    added: list[str]
    unchanged: int


def sync_registry(session: Session, registry: FactTypeRegistry = REGISTRY) -> SyncResult:
    """Insert fact-type versions missing from the database; fail on any drift."""
    stored = {(r.code, r.version): r for r in session.scalars(select(FactTypeRecord))}
    added: list[str] = []
    unchanged = 0
    for ft in registry.all():
        existing = stored.get((ft.code, ft.version))
        classes = sorted(dc.value for dc in ft.data_classes)
        if existing is None:
            session.add(
                FactTypeRecord(
                    code=ft.code,
                    version=ft.version,
                    description=ft.description,
                    json_schema=ft.json_schema,
                    data_classes=classes,
                )
            )
            added.append(f"{ft.code} v{ft.version}")
        elif existing.json_schema != ft.json_schema or sorted(existing.data_classes) != classes:
            raise RegistryDriftError(f"{ft.code} v{ft.version} differs from the database")
        else:
            unchanged += 1
    session.flush()
    if added:
        log.info("fact_types_registered", added=added)
    return SyncResult(added, unchanged)


def current_attributes(row: PersonFact) -> dict[str, Any]:
    """What a fact says, in the terms of the latest version of its type."""
    return REGISTRY.current(row.fact_type_code, row.fact_type_version, row.attributes)


def asked_by_medicaid(answers: Iterable[PersonFact]) -> PersonFact | None:
    """The latest of these race and ethnicity answers that Medicaid is on record as having asked
    for. One only SNAP asked for, or that doesn't say who did, may not go to just anyone
    (7 CFR 272.1(c)(1); decision of 2026-12-29)."""
    asked = [r for r in answers if "medicaid" in (current_attributes(r).get("asked_by") or [])]
    return max(
        asked,
        key=lambda r: (r.valid_period.lower or date.min, r.recorded_period.lower, r.id),
        default=None,
    )


@dataclass(frozen=True)
class TypedFact:
    fact: PersonFact
    fact_type: FactType
    value: BaseModel


class PersonFactService:
    def __init__(self, session: Session, registry: FactTypeRegistry = REGISTRY) -> None:
        self.session = session
        self.registry = registry
        self.facts = EvidenceRepository(session, PersonFact)

    def record(
        self,
        person_id: uuid.UUID,
        code: str,
        attributes: dict[str, Any],
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
    ) -> PersonFact:
        """Validate against the latest version of ``code`` and record."""
        ft, clean = self.registry.validate(code, attributes)
        return self.facts.record(
            provenance,
            valid_from,
            valid_to,
            person_id=person_id,
            fact_type_code=ft.code,
            fact_type_version=ft.version,
            attributes=clean,
        )

    def correct(
        self, fact_id: uuid.UUID, attributes: dict[str, Any], provenance: Provenance
    ) -> PersonFact:
        """Replace a fact's attributes, re-validated against the latest version."""
        current = self.facts.current(fact_id)
        ft, clean = self.registry.validate(current.fact_type_code, attributes)
        return self.facts.correct(
            fact_id, provenance, fact_type_version=ft.version, attributes=clean
        )

    def as_of(
        self, person_id: uuid.UUID, code: str, on: date, known_at: datetime | None = None
    ) -> list[TypedFact]:
        """Facts of ``code`` true on ``on``, each parsed with the version it was written in."""
        return [
            TypedFact(
                row,
                self.registry.get(row.fact_type_code, row.fact_type_version),
                self.registry.parse(row.fact_type_code, row.fact_type_version, row.attributes),
            )
            for row in self.facts.as_of(on, known_at, person_id=person_id, fact_type_code=code)
        ]
