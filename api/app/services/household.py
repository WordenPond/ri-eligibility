"""The household graph: record and read the facts program units are derived from.

Callers own the transaction. Constraint violations that represent a real-world conflict
(e.g. a child claimed by two taxpayers) raise :class:`GraphConflictError` with a plain
explanation; the caller must roll back and resolve the conflicting facts.
"""

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import NoReturn

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.logging import get_logger
from app.models.household import (
    INVERSE,
    Address,
    FilingStatus,
    LivingArrangement,
    LivingGroup,
    LivingGroupMember,
    MealGroup,
    MealGroupMember,
    ParentalControl,
    Relationship,
    RelationshipType,
    Residence,
    ResidenceType,
    TaxDependentClaim,
    TaxFilingIntent,
    category_of,
)
from app.services.audit import audit_rows
from app.services.evidence import EvidenceRepository, Provenance

log = get_logger(__name__)


class GraphError(ValueError):
    """Input that can never be valid (rejected before touching the database)."""


class GraphConflictError(Exception):
    """The new fact conflicts with an existing one. Roll back, then resolve the conflict."""


# Constraint name -> explanation. Anything else propagates as IntegrityError.
_CONFLICTS = {
    "ex_relationship_one_per_pair_category": "these people already have a relationship of "
    "this kind for an overlapping period",
    "ex_residence_one_per_type": "the person already has a residence of this type for an "
    "overlapping period",
    "ex_living_group_member_one_group_per_person": "the person is already in a living group "
    "for an overlapping period",
    "ex_meal_group_member_one_group_per_person": "the person is already in a meal group for "
    "an overlapping period",
    "ex_parental_control_one_per_pair": "this parental-control fact already exists for an "
    "overlapping period",
    "ex_tax_filing_intent_one_per_year": "the person already has a filing intent for this tax year",
    "ex_tax_dependent_claim_one_claimant_per_year": "the dependent is already claimed by "
    "another taxpayer for this tax year",
}


@dataclass(frozen=True)
class RelatedPerson:
    """A relationship seen from one person: ``person`` is the ``rel_type`` of the viewer."""

    person_id: uuid.UUID
    rel_type: RelationshipType
    fact: Relationship


@dataclass(frozen=True)
class AddressIn:
    line1: str
    city: str
    state: str
    zip5: str
    line2: str | None = None
    zip4: str | None = None
    county_fips: str | None = None
    usps_validated: bool = False


_SUFFIXES = {
    "STREET": "ST",
    "AVENUE": "AVE",
    "ROAD": "RD",
    "DRIVE": "DR",
    "LANE": "LN",
    "COURT": "CT",
    "PLACE": "PL",
    "BOULEVARD": "BLVD",
    "TERRACE": "TER",
    "CIRCLE": "CIR",
    "APARTMENT": "APT",
    "NORTH": "N",
    "SOUTH": "S",
    "EAST": "E",
    "WEST": "W",
}


def _norm_line(value: str) -> str:
    words = re.sub(r"[^\w\s#]", " ", value.upper()).split()
    return " ".join(_SUFFIXES.get(w, w) for w in words)


def normalize_address(a: AddressIn) -> AddressIn:
    """Canonical form for de-duplication (USPS-style abbreviations, upper case)."""
    state = a.state.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", state):
        raise GraphError("state must be a 2-letter code")
    zip5 = a.zip5.strip()
    if not re.fullmatch(r"\d{5}", zip5):
        raise GraphError("zip5 must be 5 digits")
    zip4 = a.zip4.strip() if a.zip4 else None
    if zip4 is not None and not re.fullmatch(r"\d{4}", zip4):
        raise GraphError("zip4 must be 4 digits")
    line1 = _norm_line(a.line1)
    city = _norm_line(a.city)
    if not line1 or not city:
        raise GraphError("line1 and city are required")
    line2 = _norm_line(a.line2) if a.line2 else None
    return AddressIn(
        line1=line1,
        line2=line2 or None,
        city=city,
        state=state,
        zip5=zip5,
        zip4=zip4,
        county_fips=a.county_fips,
        usps_validated=a.usps_validated,
    )


def address_key(a: AddressIn) -> str:
    """De-duplication key; ZIP+4 and county are attributes, not identity."""
    return "|".join([a.line1, a.line2 or "", a.city, a.state, a.zip5])


class HouseholdGraph:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.relationships = EvidenceRepository(session, Relationship)
        self.residences = EvidenceRepository(session, Residence)
        self.living_members = EvidenceRepository(session, LivingGroupMember)
        self.meal_members = EvidenceRepository(session, MealGroupMember)
        self.parental_controls = EvidenceRepository(session, ParentalControl)
        self.filing_intents = EvidenceRepository(session, TaxFilingIntent)
        self.dependent_claims = EvidenceRepository(session, TaxDependentClaim)

    @staticmethod
    def _conflicts(exc: IntegrityError) -> NoReturn:
        message = str(exc.orig)
        for constraint, explanation in _CONFLICTS.items():
            if constraint in message:
                raise GraphConflictError(explanation) from exc
        raise exc

    # -- relationships ------------------------------------------------------------------

    def relate(
        self,
        person_id: uuid.UUID,
        other_id: uuid.UUID,
        rel_type: RelationshipType,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
    ) -> Relationship:
        """Record "``person`` is the ``rel_type`` of ``other``" (stored canonically)."""
        if person_id == other_id:
            raise GraphError("a person cannot be related to themselves")
        if person_id < other_id:
            from_id, to_id, stored = person_id, other_id, rel_type
        else:
            from_id, to_id, stored = other_id, person_id, INVERSE[rel_type]
        try:
            row = self.relationships.record(
                provenance,
                valid_from,
                valid_to,
                from_person_id=from_id,
                to_person_id=to_id,
                rel_type=stored,
                rel_category=category_of(stored),
            )
        except IntegrityError as exc:
            self._conflicts(exc)
        log.info("relationship_recorded", fact_id=str(row.fact_id))
        return row

    def relationships_of(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> list[RelatedPerson]:
        """Everyone related to ``person`` on ``on``, typed from ``person``'s point of view.

        ``RelatedPerson(q, PARENT)`` means q is the parent of the person.
        """
        rel_to = Relationship.to_person_id
        rows = self.relationships.as_of(
            on,
            known_at,
            where=[or_(Relationship.from_person_id == person_id, rel_to == person_id)],
        )
        related: list[RelatedPerson] = []
        for row in rows:
            if row.to_person_id == person_id:  # row says: from is <type> of person
                related.append(RelatedPerson(row.from_person_id, row.rel_type, row))
            else:  # row says: person is <type> of to, so to is <inverse> of person
                related.append(RelatedPerson(row.to_person_id, INVERSE[row.rel_type], row))
        return related

    def relationship_between(
        self, person_id: uuid.UUID, other_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> set[RelationshipType]:
        """How ``person`` relates to ``other``: the set of types for "person is the X of other"."""
        return {
            INVERSE[r.rel_type]
            for r in self.relationships_of(person_id, on, known_at)
            if r.person_id == other_id
        }

    # -- addresses and residence --------------------------------------------------------

    def address(self, raw: AddressIn) -> Address:
        """Find or create the canonical address (addresses are shared and immutable)."""
        norm = normalize_address(raw)
        key = address_key(norm)
        # Asked with the owner's rights: an address is shared, and one already on record for
        # people the caller may not see is still the same address (#20). Only its id is learned.
        found = self.session.scalar(select(func.rie_address_id(key)))
        if found is not None:
            existing = self.session.get(Address, found)
            if existing is not None:
                return existing
            # Not theirs to read yet: what they said, under the id it is recorded with. It is
            # theirs to read once someone they may see lives there.
            return Address(
                id=found,
                line1=norm.line1,
                line2=norm.line2,
                city=norm.city,
                state=norm.state,
                zip5=norm.zip5,
                zip4=norm.zip4,
                county_fips=norm.county_fips,
                usps_validated=norm.usps_validated,
                normalized_key=key,
            )
        row = Address(
            line1=norm.line1,
            line2=norm.line2,
            city=norm.city,
            state=norm.state,
            zip5=norm.zip5,
            zip4=norm.zip4,
            county_fips=norm.county_fips,
            usps_validated=norm.usps_validated,
            normalized_key=key,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def set_residence(
        self,
        person_id: uuid.UUID,
        address_id: uuid.UUID | None,
        residence_type: ResidenceType,
        living_arrangement: LivingArrangement,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
    ) -> Residence:
        if address_id is None and not (
            residence_type is ResidenceType.HOME
            and living_arrangement is LivingArrangement.HOMELESS
        ):
            raise GraphError("only a homeless home residence may omit the address")
        try:
            return self.residences.record(
                provenance,
                valid_from,
                valid_to,
                person_id=person_id,
                address_id=address_id,
                residence_type=residence_type,
                living_arrangement=living_arrangement,
            )
        except IntegrityError as exc:
            self._conflicts(exc)

    def home(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> Residence | None:
        rows = self.residences.as_of(
            on, known_at, person_id=person_id, residence_type=ResidenceType.HOME
        )
        return rows[0] if rows else None

    # -- living and meal groups ---------------------------------------------------------

    def form_living_group(
        self, members: Iterable[uuid.UUID], provenance: Provenance, valid_from: date
    ) -> LivingGroup:
        group = LivingGroup()
        self.session.add(group)
        self.session.flush()
        for person_id in members:
            self.join_living_group(group.id, person_id, provenance, valid_from)
        return group

    def join_living_group(
        self,
        group_id: uuid.UUID,
        person_id: uuid.UUID,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
    ) -> LivingGroupMember:
        try:
            return self.living_members.record(
                provenance, valid_from, valid_to, living_group_id=group_id, person_id=person_id
            )
        except IntegrityError as exc:
            self._conflicts(exc)

    def form_meal_group(
        self, members: Iterable[uuid.UUID], provenance: Provenance, valid_from: date
    ) -> MealGroup:
        group = MealGroup()
        self.session.add(group)
        self.session.flush()
        for person_id in members:
            self.join_meal_group(group.id, person_id, provenance, valid_from)
        return group

    def join_meal_group(
        self,
        group_id: uuid.UUID,
        person_id: uuid.UUID,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
    ) -> MealGroupMember:
        try:
            return self.meal_members.record(
                provenance, valid_from, valid_to, meal_group_id=group_id, person_id=person_id
            )
        except IntegrityError as exc:
            self._conflicts(exc)

    def leave_group(
        self,
        membership: LivingGroupMember | MealGroupMember,
        effective: date,
        provenance: Provenance,
    ) -> None:
        repo = (
            self.living_members if isinstance(membership, LivingGroupMember) else self.meal_members
        )
        repo.end(membership.lineage_id, effective, provenance)

    def co_residents(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> set[uuid.UUID]:
        """People living with ``person`` on ``on``: same living group, or the same home
        address (a homeless residence has no address and so implies no co-residence)."""
        together: set[uuid.UUID] = set()
        for m in self.living_members.as_of(on, known_at, person_id=person_id):
            together |= {
                x.person_id
                for x in self.living_members.as_of(on, known_at, living_group_id=m.living_group_id)
            }
        home = self.home(person_id, on, known_at)
        if home is not None and home.address_id is not None:
            together |= {
                r.person_id
                for r in self.residences.as_of(
                    on, known_at, address_id=home.address_id, residence_type=ResidenceType.HOME
                )
            }
        together.discard(person_id)
        return together

    def meal_group_of(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> set[uuid.UUID]:
        """Everyone (including ``person``) who purchases and prepares meals with them."""
        memberships = self.meal_members.as_of(on, known_at, person_id=person_id)
        if not memberships:
            return {person_id}
        return {
            m.person_id
            for m in self.meal_members.as_of(
                on, known_at, meal_group_id=memberships[0].meal_group_id
            )
        }

    def set_parental_control(
        self,
        child_id: uuid.UUID,
        controller_id: uuid.UUID,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
    ) -> ParentalControl:
        if child_id == controller_id:
            raise GraphError("a person cannot be under their own parental control")
        try:
            return self.parental_controls.record(
                provenance,
                valid_from,
                valid_to,
                child_person_id=child_id,
                controlling_person_id=controller_id,
            )
        except IntegrityError as exc:
            self._conflicts(exc)

    def controllers_of(
        self, child_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> set[uuid.UUID]:
        return {
            r.controlling_person_id
            for r in self.parental_controls.as_of(on, known_at, child_person_id=child_id)
        }

    # -- tax facts ----------------------------------------------------------------------

    def record_filing_intent(
        self,
        person_id: uuid.UUID,
        tax_year: int,
        filing_status: FilingStatus | None,
        provenance: Provenance,
        valid_from: date,
        *,
        joint_filer_id: uuid.UUID | None = None,
    ) -> TaxFilingIntent:
        """``filing_status=None`` records that the person does not expect to file."""
        joint = filing_status is FilingStatus.MARRIED_FILING_JOINTLY
        if joint != (joint_filer_id is not None):
            raise GraphError("a joint filer is required exactly when filing jointly")
        if joint_filer_id == person_id:
            raise GraphError("a person cannot file jointly with themselves")
        try:
            return self.filing_intents.record(
                provenance,
                valid_from,
                person_id=person_id,
                tax_year=tax_year,
                expects_to_file=filing_status is not None,
                filing_status=filing_status,
                joint_filer_person_id=joint_filer_id,
            )
        except IntegrityError as exc:
            self._conflicts(exc)

    def file_jointly(
        self,
        person_id: uuid.UUID,
        spouse_id: uuid.UUID,
        tax_year: int,
        provenance: Provenance,
        valid_from: date,
    ) -> tuple[TaxFilingIntent, TaxFilingIntent]:
        """Record both spouses' intent to file one joint return (kept consistent)."""
        status = FilingStatus.MARRIED_FILING_JOINTLY
        return (
            self.record_filing_intent(
                person_id, tax_year, status, provenance, valid_from, joint_filer_id=spouse_id
            ),
            self.record_filing_intent(
                spouse_id, tax_year, status, provenance, valid_from, joint_filer_id=person_id
            ),
        )

    def filing_intent(
        self, person_id: uuid.UUID, tax_year: int, on: date, known_at: datetime | None = None
    ) -> TaxFilingIntent | None:
        rows = self.filing_intents.as_of(on, known_at, person_id=person_id, tax_year=tax_year)
        return rows[0] if rows else None

    def claim_dependent(
        self,
        claimant_id: uuid.UUID,
        dependent_id: uuid.UUID,
        tax_year: int,
        provenance: Provenance,
        valid_from: date,
        *,
        expected: bool = True,
        claimed_on_last_return: bool = False,
    ) -> TaxDependentClaim:
        if claimant_id == dependent_id:
            raise GraphError("a person cannot claim themselves as a dependent")
        try:
            return self.dependent_claims.record(
                provenance,
                valid_from,
                claimant_person_id=claimant_id,
                dependent_person_id=dependent_id,
                tax_year=tax_year,
                expected=expected,
                claimed_on_last_return=claimed_on_last_return,
            )
        except IntegrityError as exc:
            self._conflicts(exc)

    def dependents_of(
        self, claimant_id: uuid.UUID, tax_year: int, on: date, known_at: datetime | None = None
    ) -> set[uuid.UUID]:
        return {
            c.dependent_person_id
            for c in self.dependent_claims.as_of(
                on, known_at, claimant_person_id=claimant_id, tax_year=tax_year
            )
        }

    def claimant_of(
        self, dependent_id: uuid.UUID, tax_year: int, on: date, known_at: datetime | None = None
    ) -> uuid.UUID | None:
        rows = self.dependent_claims.as_of(
            on,
            known_at,
            where=[
                and_(
                    TaxDependentClaim.dependent_person_id == dependent_id,
                    TaxDependentClaim.tax_year == tax_year,
                )
            ],
        )
        return rows[0].claimant_person_id if rows else None
