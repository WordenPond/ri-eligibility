"""Facts a worker records about a person for the T-MSIS Eligible file (#50):
docs/architecture/tmsis.md#what-a-worker-records.

Contact, the voluntary section 4302 questions, and enrollment the State runs outside
eligibility, each a registered fact type (``app/facts/enrollment.py``) recorded through
``PersonFactService``: valid from the day it starts, ended from the day it stops. Codes CMS lists
(a lock-in's provider type and services) are checked against the Data Guide's lists for the day
the fact starts, so the file never meets a code it can't send.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts import REGISTRY, FactValidationError
from app.models.facts import PersonFact
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.person import PersonService
from app.tmsis.layout import layout

# The fact types a worker records here, and what each is.
RECORDABLE = (
    "phone",
    "race_ethnicity",
    "functional_disability",
    "managed_care_enrollment",
    "health_home",
    "pharmacy_lock_in",
    "money_follows_the_person",
    "demonstration_1115a",
    "hcbs_condition",
    "rhp_category",
)
# Only one at a time: what is reported once a day per person.
ONE_AT_A_TIME = frozenset({"race_ethnicity", "functional_disability", "rhp_category"})


class PersonFactRefusedError(Exception):
    """Refused, with each reason: (kind, location, message). Never the value refused."""

    def __init__(self, problems: list[tuple[str, tuple[str | int, ...], str]]) -> None:
        super().__init__("refused")
        self.problems = problems


class PersonFactNotFoundError(Exception):
    """No fact of this kind with this lineage is in force on the day, for this person."""


@dataclass(frozen=True)
class Recorded:
    row: PersonFact
    attributes: dict[str, Any]


class PersonFacts:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.facts = PersonFactService(session)
        self.people = PersonService(session)

    def record(
        self,
        person_id: uuid.UUID,
        code: str,
        attributes: dict[str, Any],
        valid_from: date,
        valid_to: date | None,
        source: EvidenceSource,
        today: date,
    ) -> PersonFact:
        """Record ``code`` about the person from ``valid_from`` (to ``valid_to``, exclusive).
        A race and ethnicity or disability answer replaces the one in force from that day."""
        self.people.get(person_id)
        clean = self._valid(code, attributes, valid_from, ended=valid_to is not None)
        if valid_to is not None and valid_to <= valid_from:
            raise PersonFactRefusedError(
                [("dates_out_of_order", ("valid_to",), "ends after it starts")]
            )
        if code == "race_ethnicity" and clean["asked_by"] is None:
            raise PersonFactRefusedError(
                [("who_asked", ("attributes", "asked_by"), "Say which program asked")]
            )
        said = Provenance(source=source, reported_on=today)
        if code in ONE_AT_A_TIME:
            for found in self.facts.as_of(person_id, code, valid_from):
                EvidenceRepository(self.session, PersonFact).end(
                    found.fact.lineage_id, valid_from, said
                )
        return self.facts.record(person_id, code, clean, said, valid_from, valid_to)

    def listed(self, person_id: uuid.UUID, code: str) -> list[Recorded]:
        """Every fact of ``code`` as now believed, in force or ended, the earliest first; on this
        person's record and every one merged into it."""
        self.people.get(person_id)
        rows = self.session.scalars(
            select(PersonFact)
            .where(PersonFact.person_id.in_(self.people.records_of(person_id)))
            .where(PersonFact.fact_type_code == code)
            .where(func.upper_inf(PersonFact.recorded_period))
            .where(~func.isempty(PersonFact.valid_period))
            .order_by(func.lower(PersonFact.valid_period), PersonFact.id)
        )
        return [Recorded(row, current_attributes(row)) for row in rows]

    def end(
        self,
        person_id: uuid.UUID,
        code: str,
        lineage_id: uuid.UUID,
        on: date,
        attributes: dict[str, Any] | None,
        today: date,
    ) -> None:
        """It no longer holds from ``on``. ``attributes``: what changes with the end (Money
        Follows the Person: why it ended), recorded first."""
        found = [
            r
            for r in self.listed(person_id, code)
            if r.row.lineage_id == lineage_id and _open_on(r.row, on)
        ]
        if not found:
            raise PersonFactNotFoundError(str(lineage_id))
        said = Provenance(source=EvidenceSource.CASEWORKER, reported_on=today)
        row = found[0].row
        changed = {**found[0].attributes, **(attributes or {})}
        clean = self._valid(code, changed, row.valid_period.lower or on, ended=True)
        repository = EvidenceRepository(self.session, PersonFact)
        if not attributes or row.valid_period.lower == on:  # ended on its first day: never held
            repository.end(row.lineage_id, on, said)
            return
        # What changes with the end, and the end, as one correction.
        version, _ = REGISTRY.validate(code, clean)
        repository.correct(
            row.fact_id, said, valid_to=on, fact_type_version=version.version, attributes=clean
        )

    def _valid(
        self, code: str, attributes: dict[str, Any], on: date, *, ended: bool
    ) -> dict[str, Any]:
        """``attributes`` as the fact type's latest version has them; refused otherwise.
        ``ended``: whether the fact has an end, which Money Follows the Person gives a reason
        for, and only then (MFP-REASON-PARTICIPATION-ENDED requirements 4 and 5)."""
        try:
            _, clean = REGISTRY.validate(code, attributes)
        except FactValidationError as error:
            raise PersonFactRefusedError([("invalid", ("attributes",), str(error))]) from None
        if code == "pharmacy_lock_in":
            self._cms_codes(clean, on)
        if code == "money_follows_the_person":
            reason = clean.get("ended_reason")
            if ended and reason is None:
                raise PersonFactRefusedError(
                    [("why_it_ended", ("attributes", "ended_reason"), "Say why it ended")]
                )
            if not ended and reason is not None:
                raise PersonFactRefusedError(
                    [("ends_with_its_end", ("attributes", "ended_reason"), "Given when it ends")]
                )
        return clean

    def _cms_codes(self, clean: dict[str, Any], on: date) -> None:
        segment = layout()["ELG00009"]
        problems: list[tuple[str, tuple[str | int, ...], str]] = []
        if not segment.element("LOCKIN-PROV-TYPE").allows(clean["provider_type"], on):
            problems.append(
                ("not_a_cms_code", ("attributes", "provider_type"), "Not a CMS provider type")
            )
        services = segment.element("LOCKED-IN-SRVCS")
        for i, service in enumerate(clean["services"]):
            if not services.allows(service, on):
                problems.append(
                    ("not_a_cms_code", ("attributes", "services", i), "Not a CMS type of service")
                )
        if problems:
            raise PersonFactRefusedError(problems)


def _open_on(row: PersonFact, on: date) -> bool:
    lower, upper = row.valid_period.lower, row.valid_period.upper
    return (lower is None or lower <= on) and (upper is None or on < upper)
