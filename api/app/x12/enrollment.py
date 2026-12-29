"""The X12 834 files Rhode Island sends its managed care plans (#51): docs/architecture/x12-834.md.

Every file follows the State's own companion guide (Rhode Island Medicaid HIPAA Companion Guide,
EOHHS/Gainwell, PR0055 version 3.17, 04/16/2021, section 10), segment by segment:

- ``rite_care_roster`` and ``rite_care_daily``: RIte Care's monthly full roster and its daily
  adds, changes and deletes (section 10.4);
- ``expansion_payment`` and ``expansion_adjustment``: Medicaid Expansion's monthly payment file
  and the adjustment file later in the month (section 10.2);
- ``rhp_payment`` and ``rhp_adjustment``: the same for Rhody Health Partners (section 10.1);
- ``rite_smiles``: the RIte Smiles dental plan's monthly roster (section 10.3).

A person is a member of a plan while their ``managed_care_enrollment`` fact names it and they have
Medicaid in the program the plan's file is for (210-RICR-30-05-2 sections 2.18 to 2.21, 2.35,
2.55 to 2.58). What can't be sent correctly is left out and counted by a reason in ``REASONS``,
never guessed at. Only test files are written: never in production, never a real SSN.
"""

import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.household import Address, Residence, ResidenceType
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
    SexAtBirth,
)
from app.models.status import MedicareEntitlement, MedicarePart
from app.models.tmsis import MsisId
from app.models.x12 import ManagedCarePlan, X12Interchange, X12Member
from app.params import ParameterError, ParameterSet, UnreviewedParameterError
from app.rules import Program
from app.services.audit import default_audit_log
from app.services.cases import CaseService
from app.services.evidence import EvidenceRepository
from app.services.facts import asked_by_medicaid, current_attributes
from app.services.identifiers import is_synthetic_ssn
from app.services.parameters import parameter_set
from app.services.person import PersonService
from app.tmsis.coding import ADULT_GROUP, NOT_LTSS, Coded, Coding, LeftOutError
from app.tmsis.coding import REASONS as TMSIS_REASONS
from app.tmsis.eligible import PROGRAMS
from app.tmsis.layout import FOREVER
from app.x12.edi import EdiError, Parties, envelope, plain, segment, sendable

Population = Literal["rite_care", "expansion", "rhp", "rite_smiles"]


@dataclass(frozen=True)
class Kind:
    """One of the guide's files: whose, monthly or daily, changes or a full roster, and whether
    it carries the capitation payment."""

    population: Population
    monthly: bool
    changes: bool
    payment: bool

    @property
    def family(self) -> str:
        """The files that tell one plan the same thing: a change file sends what changed since
        the last file of its family."""
        return self.population

    @property
    def line(self) -> str:
        return "DEN" if self.population == "rite_smiles" else "HMO"


KINDS: dict[str, Kind] = {
    "rite_care_roster": Kind("rite_care", True, False, False),
    "rite_care_daily": Kind("rite_care", False, True, False),
    "expansion_payment": Kind("expansion", True, False, True),
    "expansion_adjustment": Kind("expansion", True, True, True),
    "rhp_payment": Kind("rhp", True, False, True),
    "rhp_adjustment": Kind("rhp", True, True, True),
    "rite_smiles": Kind("rite_smiles", True, False, False),
}

# Why a member isn't sent: the 834's own reasons, and T-MSIS's, met coding the segments.
REASONS: dict[str, str] = {
    **TMSIS_REASONS,
    "plan_type_without_834": "a kind of plan the State sends no 834 for",
    "msp_only": "a Medicare Savings Program only, which no plan covers",
    "ltss": "long-term services and supports, outside managed care (210-RICR-30-05-2 § 2.34)",
    "not_in_a_managed_care_program": "Medicaid in no program this file is for",
    "born_before_rite_smiles": "born before RIte Smiles began (210-RICR-30-05-2 § 2.58(A)(1))",
    "sex_needed": "a rate cell by sex, and no sex at birth on record",
    "no_rate_cell": "an age no rate cell covers",
    "rhp_category_unknown": "no Rhody Health Partners category on record",
    "not_sendable": "a name or address with a character an 834 can't carry (an X12 separator)",
    "no_dental_pay_level": "RIte Smiles pay levels aren't published: sent without HD04",
    "no_certified_rate": "no certified capitation rate for the month: sent without AMT",
    "race_not_asked_by_medicaid": "race and ethnicity that Medicaid isn't on record as having "
    "asked for: sent as unknown",
}
# Members counted but still sent: everything else on their record goes out.
SENT_ANYWAY = frozenset({"no_dental_pay_level", "no_certified_rate", "race_not_asked_by_medicaid"})

# Who sends: the State's MMIS (sections 10.1 to 10.4, loop 1000A N1 and the outbound envelope).
SPONSOR_NAME = "Rhode Island Medicaid Management Information System"
SPONSOR_FEIN = "05-6000522"
SPONSOR_ID = "056000522"  # ISA06 and GS02: "Rhode Island will send FEIN 056000522"
# The State's fiscal agent, as the guide names it in loop 1000C (N101 TV).
TPA_NAME = "EDS"
TPA_FEIN = "75-2548221"

# Maintenance types (INS03, HD01) and reasons (INS04), as section 10.4 lists them. Rhode Island's
# own assignment and closure reason codes aren't published, so adds and deletes say "AI" (no
# reason given), as MassHealth's 834 does (decision of 2026-12-24).
ADD, CHANGE, DELETE, CANCEL, VERIFY = "021", "001", "024", "002", "030"
NO_REASON, NEW_ID, NEW_PAY_LEVEL, NEW_ADDRESS, AUDIT = "AI", "25", "33", "43", "XN"

# Section 10.4, loop 2100A DMG05: Rhode Island's race codes and the ethnicity codes it sends.
RACE = {
    "white": "C",
    "black": "B",
    "american_indian_alaska_native": "I",
    **dict.fromkeys(
        ("asian_indian", "chinese", "filipino", "japanese", "korean", "vietnamese", "other_asian"),
        "A",
    ),
    "native_hawaiian": "J",
    **dict.fromkeys(("guamanian_chamorro", "samoan", "other_pacific_islander"), "P"),
}
RACE_UNKNOWN = "7"
ETHNICITY = {
    "not_hispanic": "2186-5",
    "mexican": "2148-5",
    "puerto_rican": "2180-8",
    "cuban": "2182-4",
    "other_hispanic": "2135-2",
}
# Appendix E: the State's language codes, for the languages a person's record can name.
LANGUAGE = {"en": "eng", "es": "spa", "pt": "por", "fr": "fre", "ht": "hat", "zh": "chi"}
SEX = {SexAtBirth.FEMALE: "F", SexAtBirth.MALE: "M", SexAtBirth.UNKNOWN: "U"}
CELL = re.compile(
    r"(?P<who>[a-z]+)_(?:(?P<under>under)_(?P<below>\d+)|(?P<low>\d+)_(?P<high>\d+|up))"
)


class NotSentError(Exception):
    """Not in the file. ``reason`` is one of ``REASONS``."""

    def __init__(self, reason: str) -> None:
        assert reason in REASONS  # noqa: S101 (a closed list, counted by the run)
        super().__init__(reason)
        self.reason = reason


class X12RefusedError(Exception):
    """The file can't be written: production, a real SSN, an unknown plan or kind, a draft figure
    outside DEMO mode, or a value X12 can't carry."""


@dataclass
class Member:
    """One stretch of one person's enrollment in the plan, in one program."""

    person: uuid.UUID
    records: set[uuid.UUID]
    start: date
    end: date | None  # the day after it ends
    population: Population
    coded: Coded
    pay_level: str | None = None
    amount: Decimal | None = None
    address: Address | None = None

    def covers(self, day: date) -> bool:
        return self.start <= day and (self.end is None or day < self.end)


@dataclass
class X12Run:
    kind: str
    lines: list[str] = field(default_factory=list)
    members: int = 0
    transactions: Counter[str] = field(default_factory=Counter)
    left_out: Counter[str] = field(default_factory=Counter)
    control_number: int = 0


def _month_after(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def age_on(born: date, day: date) -> int:
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def pay_level(table: dict[str, Any], who: str, age: int) -> str | None:
    """The code of the rate cell for ``who`` (a sex, ``m`` or ``f``, or a category) at ``age``.
    A cell named ``mf`` is for either sex; ``under_1`` is below 1; ``45_up`` is 45 and older."""
    for key, code in table.items():
        cell = CELL.fullmatch(key)
        if cell is None:
            continue
        either = cell["who"] == "mf" and who in ("m", "f", "mf")
        if cell["who"] != who and not either:
            continue
        if cell["under"]:
            fits = age < int(cell["below"])
        else:
            fits = age >= int(cell["low"]) and (cell["high"] == "up" or age <= int(cell["high"]))
        if fits:
            return str(code)
    return None


class EnrollmentFile:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.cases = CaseService(session)
        self.coding = Coding(session)
        self.facts = EvidenceRepository(session, PersonFact)
        self.residences = EvidenceRepository(session, Residence)
        self.disclosed: list[Base] = []
        # Members the file can't send correctly: never told they're gone, only counted.
        self.held: set[uuid.UUID] = set()
        self._figures: ParameterSet | None = None

    @property
    def figures(self) -> ParameterSet:
        if self._figures is None:
            self._figures = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        return self._figures

    # -- the file ---------------------------------------------------------------------------

    def write(self, kind_name: str, plan_id: str, covers: date, made: datetime) -> X12Run:
        """The ``kind_name`` file for the plan numbered ``plan_id``: for the day ``covers``, or
        its month for a monthly file; made at ``made``, Rhode Island time."""
        if get_settings().is_production:
            raise X12RefusedError("only a test file is written, never in production")
        kind = KINDS.get(kind_name)
        if kind is None:
            raise X12RefusedError(f"no such 834 file: {kind_name}")
        plan = self.session.scalars(
            select(ManagedCarePlan).where(ManagedCarePlan.plan_id == plan_id)
        ).one_or_none()
        if plan is None:
            raise X12RefusedError("no managed care plan with that number")
        if kind.monthly:
            covers = covers.replace(day=1)
        run = X12Run(kind_name)
        first = covers.replace(day=1)
        until = _month_after(covers) if kind.monthly else covers + timedelta(days=1)
        try:
            members = self._members(plan, kind, covers, until, first, run)
            sent = self._sent(plan, kind) if kind.changes else {}
            body, rows = self._body(kind, members, sent, covers, run)
        except UnreviewedParameterError as draft:
            raise X12RefusedError(str(draft)) from None
        interchange = X12Interchange(plan_id=plan.id, kind=kind_name, covers=covers)
        self.session.add(interchange)
        self.session.flush()
        self.session.refresh(interchange)
        for row in rows:
            row.interchange_id = interchange.id
        self.session.add_all(rows)
        parties = Parties(SPONSOR_ID, plan.trading_partner_id)
        try:
            header = [
                segment(
                    "BGN",
                    "00",
                    f"{covers:%Y%m%d}",
                    f"{made:%Y%m%d}",
                    f"{made:%H%M}",
                    None,
                    None,
                    None,
                    "2" if kind.changes else "4",
                ),
                segment("N1", "P5", SPONSOR_NAME, "FI", SPONSOR_FEIN),
                segment("N1", "IN", plan.name, "FI", plan.fein),
                segment("N1", "TV", TPA_NAME, "FI", TPA_FEIN),
            ]
            run.lines = envelope(header + body, parties, interchange.control_number, made)
        except EdiError as bad:
            raise X12RefusedError(str(bad)) from None
        run.control_number = interchange.control_number
        if self.disclosed:
            once = list({(type(r).__name__, r.id): r for r in self.disclosed}.values())  # type: ignore[attr-defined]
            default_audit_log().record_disclosure(self.session, once)
        return run

    # -- who is in it -----------------------------------------------------------------------

    def _members(
        self,
        plan: ManagedCarePlan,
        kind: Kind,
        covers: date,
        until: date,
        first: date,
        run: X12Run,
    ) -> list[Member]:
        """Every stretch of enrollment in the plan, in the file's program, over the file's day or
        month, with its pay level and payment."""
        enrolled: dict[uuid.UUID, list[PersonFact]] = {}
        for row in self.facts.during(covers, until, fact_type_code="managed_care_enrollment"):
            if current_attributes(row)["plan_id"] == plan.plan_id:
                enrolled.setdefault(self.people.resolve(row.person_id).id, []).append(row)
        members: list[Member] = []
        for survivor, facts in sorted(enrolled.items()):
            try:
                found = self._stretches(survivor, facts, kind, covers, until, run)
            except NotSentError as out:
                run.left_out[out.reason] += 1
                self.held.add(survivor)
                continue
            for member in found:
                try:
                    self._priced(member, kind, first, run)
                    self._address(member, covers)
                    self._sendable(member)
                except NotSentError as out:
                    run.left_out[out.reason] += 1
                    self.held.add(survivor)
                    continue
                members.append(member)
        return members

    def _sendable(self, member: Member) -> None:
        legal = self._legal(member.person)
        place = member.address
        if not sendable(
            *(plain(v) for v in (legal.family_name, legal.given_name, legal.middle_name or "")),
            *(
                (plain(place.line1), plain(place.line2 or ""), plain(place.city))
                if place is not None
                else ()
            ),
        ):
            raise NotSentError("not_sendable")

    def _stretches(
        self,
        survivor: uuid.UUID,
        facts: list[PersonFact],
        kind: Kind,
        covers: date,
        until: date,
        run: X12Run,
    ) -> list[Member]:
        records = self.people.records_of(survivor)
        born = self._born(survivor)
        out: list[Member] = []
        found: list[Member] = []
        segments = self.session.scalars(
            select(EligibilitySegment)
            .where(
                EligibilitySegment.person_id.in_(records),
                EligibilitySegment.program.in_(PROGRAMS),
                func.upper_inf(EligibilitySegment.recorded_period),
                func.lower(EligibilitySegment.period) < until,
            )
            .order_by(func.lower(EligibilitySegment.period))
        )
        coded = [c for s in segments if (c := self._coded(survivor, s, run)) is not None]
        for fact in facts:
            said = current_attributes(fact)
            enrolled_from = fact.valid_period.lower or date.min
            enrolled_until = fact.valid_period.upper
            for c in coded:
                start = max(enrolled_from, c.start)
                ends = min(enrolled_until or FOREVER, c.end or FOREVER)
                if ends <= start or ends <= covers or start >= until:
                    continue
                population = self._population(said["plan_type"], c, records, born, start, run)
                if population is None or population != kind.population:
                    continue
                self.disclosed.append(fact)
                end = None if ends == FOREVER else ends
                found.append(Member(survivor, records, start, end, population, c))
        # Stretches that meet are one: an enrollment recorded again from the day the last ended.
        for member in sorted(found, key=lambda m: m.start):
            if out and out[-1].end == member.start:
                out[-1].end = member.end
            else:
                out.append(member)
        return out

    def _coded(
        self, survivor: uuid.UUID, segment_row: EligibilitySegment, run: X12Run
    ) -> Coded | None:
        decision = self.session.get(Determination, segment_row.determination_id)
        assert decision is not None  # noqa: S101 (a foreign key)
        case = (
            self.cases.of_application(decision.application_id, survivor)
            if decision.application_id is not None
            else None
        )
        try:
            if case is None:
                raise LeftOutError("no_case")
            return self.coding.coded(segment_row, decision, case.id)
        except LeftOutError as out:
            run.left_out[out.reason] += 1
            return None

    def _born(self, survivor: uuid.UUID) -> PersonDemographic:
        found = self.people.demographics.as_of(
            date.max, where=(PersonDemographic.person_id == survivor,)
        )
        if not found or found[0].date_of_birth is None:
            raise NotSentError("no_name_or_birth_date")
        return found[0]

    def _population(
        self,
        plan_type: str,
        c: Coded,
        records: set[uuid.UUID],
        born: PersonDemographic,
        on: date,
        run: X12Run,
    ) -> Population | None:
        """Which managed care program the segment puts the person in, under the plan they chose.
        RIte Smiles: children born from its first day with Medicaid (210-RICR-30-05-2 §§ 2.55 to
        2.58). RIte Care: the MAGI groups other than the adult group (§ 2.35). Medicaid Expansion:
        the adult group. Rhody Health Partners: adults with disabilities, 21 to 64, without
        Medicare (§§ 2.18, 2.19). Long-term care is outside managed care (§ 2.34)."""
        reason: str | None = None
        population: Population | None = None
        if c.segment.program is Program.MSP:
            reason = "msp_only"
        elif plan_type == "dental_pahp":
            cutoff = date.fromisoformat(
                str(self.figures.get("x12_834.rite_smiles_born_from", on).value)
            )
            if born.date_of_birth is not None and born.date_of_birth >= cutoff:
                population = "rite_smiles"
            else:
                reason = "born_before_rite_smiles"
        elif plan_type != "comprehensive_mco":
            reason = "plan_type_without_834"
        elif c.level_of_care != NOT_LTSS:
            reason = "ltss"
        elif c.group in ADULT_GROUP:
            population = "expansion"
        elif c.income_standard == "01":
            population = "rite_care"
        elif self._rhp(c, records, born, on):
            population = "rhp"
        else:
            reason = "not_in_a_managed_care_program"
        if reason is not None:
            run.left_out[reason] += 1
        return population

    def _rhp(self, c: Coded, records: set[uuid.UUID], born: PersonDemographic, on: date) -> bool:
        assert born.date_of_birth is not None  # noqa: S101 (checked by _born)
        if not 21 <= age_on(born.date_of_birth, on) <= 64 or not self.coding.disabled(c.segment):
            return False
        medicare = self.coding.status.medicare.during(
            c.start,
            c.end or FOREVER,
            where=(
                MedicareEntitlement.person_id.in_(records),
                MedicareEntitlement.part.in_((MedicarePart.A, MedicarePart.B)),
            ),
        )
        return not medicare

    def _priced(self, member: Member, kind: Kind, first: date, run: X12Run) -> None:
        """The member's pay level, by age on the first day of the month (decision of
        2026-12-24), and for a payment file the month's capitation rate."""
        born = self._born(member.person)
        assert born.date_of_birth is not None  # noqa: S101 (checked by _born)
        on = max(first, member.start.replace(day=1))
        age = age_on(born.date_of_birth, on)
        sex = {SexAtBirth.FEMALE: "f", SexAtBirth.MALE: "m"}.get(born.sex_at_birth)
        if member.population == "rite_smiles":
            run.left_out["no_dental_pay_level"] += 1
            return
        if member.population == "rhp":
            member.pay_level = self._rhp_level(member, on, age)
        else:
            table = self.figures.get(f"x12_834.{member.population}_pay_level", on).value
            assert isinstance(table, dict)  # noqa: S101 (a keyed parameter)
            member.pay_level = pay_level(table, sex or "mf", age)
            if member.pay_level is None:
                needs_sex = sex is None and pay_level(table, "m", age) is not None
                raise NotSentError("sex_needed" if needs_sex else "no_rate_cell")
        if kind.payment:
            try:
                rates = self.figures.get("x12_834.capitation_rate", on).value
            except UnreviewedParameterError:
                raise
            except ParameterError:  # no rate certified for the month
                run.left_out["no_certified_rate"] += 1
                return
            assert isinstance(rates, dict)  # noqa: S101 (a keyed parameter)
            rate = rates.get(member.pay_level.lower())
            if rate is None:
                run.left_out["no_certified_rate"] += 1
                return
            member.amount = Decimal(str(rate))

    def _rhp_level(self, member: Member, on: date, age: int) -> str:
        found = self.facts.as_of(
            on, where=(PersonFact.person_id.in_(member.records),), fact_type_code="rhp_category"
        )
        if not found:
            raise NotSentError("rhp_category_unknown")
        self.disclosed.append(found[0])
        category = current_attributes(found[0])["category"]
        table = self.figures.get("x12_834.rhp_pay_level", on).value
        assert isinstance(table, dict)  # noqa: S101 (a keyed parameter)
        if category != "other":
            return str(table[category])
        level = pay_level(table, "other", age)
        if level is None:
            raise NotSentError("no_rate_cell")
        return level

    # -- what changed -----------------------------------------------------------------------

    def _sent(self, plan: ManagedCarePlan, kind: Kind) -> dict[uuid.UUID, X12Member]:
        """What the plan was last told about each person, by files of the same family."""
        family = [name for name, k in KINDS.items() if k.family == kind.family]
        rows = self.session.scalars(
            select(X12Member)
            .join(X12Interchange, X12Interchange.id == X12Member.interchange_id)
            .where(X12Interchange.plan_id == plan.id, X12Interchange.kind.in_(family))
            .order_by(X12Interchange.control_number, X12Member.id)
        )
        last: dict[uuid.UUID, X12Member] = {}
        for row in rows:
            last[self.people.resolve(row.person_id).id] = row
        return last

    # -- the member loops -------------------------------------------------------------------

    def _body(
        self,
        kind: Kind,
        members: list[Member],
        sent: dict[uuid.UUID, X12Member],
        covers: date,
        run: X12Run,
    ) -> tuple[list[str], list[X12Member]]:
        body: list[str] = []
        rows: list[X12Member] = []
        current: dict[uuid.UUID, Member] = {}
        for member in members:
            if not kind.changes or member.covers(covers) or kind.monthly:
                current.setdefault(member.person, member)
        if not kind.changes:
            for member in members:
                body += self._loop(kind, member, VERIFY, AUDIT, VERIFY, run)
                rows.append(self._row(member, VERIFY))
            return body, rows
        for person, member in current.items():
            before = sent.get(person)
            if before is None or before.maintenance in (DELETE, CANCEL):
                body += self._loop(kind, member, ADD, NO_REASON, ADD, run)
                rows.append(self._row(member, ADD))
                continue
            if kind.payment:
                continue  # an adjustment file sends adds and terms (sections 10.1, 10.2)
            msis = self._msis(person)
            changes: list[tuple[str, str | None]] = []
            if before.msis_number != msis:
                changes.append((NEW_ID, None))
            if before.pay_level != member.pay_level:
                changes.append((NEW_PAY_LEVEL, before.pay_level))
            address = member.address.id if member.address is not None else None
            if before.address_id != address:
                changes.append((NEW_ADDRESS, None))
            for reason, old_level in changes:
                # A new pay level from the month it applies; anything else from the file's day.
                day = covers.replace(day=1) if reason == NEW_PAY_LEVEL else covers
                body += self._loop(
                    kind,
                    member,
                    CHANGE,
                    reason,
                    CHANGE,
                    run,
                    old_level=old_level,
                    prior=before,
                    effective=max(member.start, day),
                )
            if changes:
                rows.append(self._row(member, CHANGE))
        for person, before in sent.items():
            if person in current or person in self.held or before.maintenance in (DELETE, CANCEL):
                continue
            try:
                legal = self._legal(person)
                names = (legal.family_name, legal.given_name, legal.middle_name or "")
                if not sendable(*(plain(v) for v in names)):
                    raise NotSentError("not_sendable")
            except NotSentError as out:
                run.left_out[out.reason] += 1
                continue
            body += self._ended(kind, person, before, covers, run)
            rows.append(
                X12Member(
                    person_id=person,
                    maintenance=DELETE,
                    pay_level=before.pay_level,
                    starts=before.starts,
                    ends=before.ends,
                    msis_number=before.msis_number,
                    address_id=before.address_id,
                )
            )
        return body, rows

    def _ended(
        self, kind: Kind, person: uuid.UUID, before: X12Member, covers: date, run: X12Run
    ) -> list[str]:
        """A member the plan has and the file no longer covers: a delete from the day after
        their last, or, when none of the stretch it was told about stands, a cancellation."""
        records = self.people.records_of(person)
        still = self.facts.during(
            before.starts,
            covers,
            where=(PersonFact.person_id.in_(records),),
            fact_type_code="managed_care_enrollment",
        )
        stop = max((f.valid_period.upper or covers for f in still), default=None)
        cancel = stop is None or stop <= before.starts
        run.transactions[CANCEL if cancel else DELETE] += 1
        stopped = before.starts if cancel else min(stop or covers, covers)
        last_day = stopped - timedelta(days=1) if not cancel else stopped
        out = [
            segment("INS", "Y", "18", DELETE, NO_REASON, "A", None, None, "FT"),
            segment("REF", "0F", before.msis_number[2:]),
        ]
        if kind.population == "rite_care" and before.pay_level:
            out.append(segment("REF", "1L", before.pay_level))
        if not kind.payment:
            out.append(segment("DTP", "357", "D8", f"{last_day:%Y%m%d}"))
        out += self._name(person, before.msis_number)
        if cancel:
            out += [
                segment("HD", CANCEL, None, kind.line),
                segment("DTP", "348", "D8", f"{before.starts:%Y%m%d}"),
                segment("DTP", "349", "D8", f"{(before.ends or before.starts):%Y%m%d}"),
            ]
        else:
            out += [
                segment("HD", DELETE, None, kind.line),
                segment("DTP", "349", "D8", f"{last_day:%Y%m%d}"),
            ]
        return out

    def _loop(
        self,
        kind: Kind,
        member: Member,
        maintenance: str,
        reason: str,
        coverage: str,
        run: X12Run,
        *,
        old_level: str | None = None,
        prior: X12Member | None = None,
        effective: date | None = None,
    ) -> list[str]:
        """One member's INS loop, as section 10.4 (RIte Care) or 10.1 to 10.3 (the others)."""
        run.members += 1
        run.transactions[maintenance if maintenance != CHANGE else f"{CHANGE}-{reason}"] += 1
        msis = self._msis(member.person)
        medicaid_id = msis[2:]  # the ten digits: "10 character MMIS Medicaid Identification Number"
        out = [segment("INS", "Y", "18", maintenance, reason, "A", None, None, "FT")]
        out.append(segment("REF", "0F", medicaid_id))
        if kind.population == "rite_care" and member.pay_level is not None:
            out.append(segment("REF", "1L", member.pay_level))
        if reason == NEW_ID and prior is not None:
            out.append(segment("REF", "Q4", prior.msis_number[2:]))
        ssn = self._ssn(member.person)
        if ssn is not None:
            out.append(segment("REF", "ZZ", ssn))
        if kind.population == "rite_care" and kind.changes:
            qualifier = {ADD: "356", CHANGE: "303"}.get(maintenance, "357")
            day = effective or member.start
            out.append(segment("DTP", qualifier, "D8", f"{day:%Y%m%d}"))
        out += self._name(member.person, msis, member, self._race(member, run))
        level = member.pay_level if kind.population in ("expansion", "rhp") else old_level
        out.append(segment("HD", coverage, None, kind.line, level))
        if coverage == CHANGE:
            out.append(segment("DTP", "303", "D8", f"{(effective or member.start):%Y%m%d}"))
        else:
            out.append(segment("DTP", "348", "D8", f"{member.start:%Y%m%d}"))
            if member.end is not None and coverage != ADD:
                out.append(segment("DTP", "349", "D8", f"{member.end - timedelta(days=1):%Y%m%d}"))
        if kind.payment and member.amount is not None:
            out.append(segment("AMT", "P3", f"{member.amount:.2f}"))
        if kind.population == "rite_care" and maintenance == ADD and member.coded.pregnant:
            # Section 10.4 loop 2750: a member added while pregnant.
            out += [
                segment("LS", "2700"),
                segment("LX", "1"),
                segment("N1", "75", "Pregnant"),
                segment("REF", "ZZ", "1"),
                segment("LE", "2700"),
            ]
        return out

    def _name(
        self,
        person: uuid.UUID,
        msis: str,
        member: Member | None = None,
        race: list[str] | None = None,
    ) -> list[str]:
        """Loop 2100A: name and Medicaid ID; then, for a member being sent in full, telephone,
        address, demographics and language."""
        legal = self._legal(person)
        self.disclosed.append(legal)
        out = [
            segment(
                "NM1",
                "IL",
                "1",
                plain(legal.family_name)[:30],
                plain(legal.given_name)[:30],
                plain(legal.middle_name or "")[:25] or None,
                None,
                None,
                "ZZ",
                msis[2:],
            )
        ]
        if member is None:
            return out
        phone = self.facts.as_of(
            date.max, where=(PersonFact.person_id.in_(member.records),), fact_type_code="phone"
        )
        if phone:
            self.disclosed.append(phone[0])
            out.append(segment("PER", "IP", None, "TE", current_attributes(phone[0])["number"]))
        if member.address is not None:
            line2 = member.address.line2 if member.address.line2 != member.address.line1 else None
            out.append(
                segment("N3", plain(member.address.line1)[:30], plain(line2 or "")[:55] or None)
            )
            zip_code = member.address.zip5 + (member.address.zip4 or "")
            out.append(
                segment("N4", plain(member.address.city)[:25], member.address.state, zip_code)
            )
        born = self._born(person)
        self.disclosed.append(born)
        out.append(
            segment(
                "DMG",
                "D8",
                f"{born.date_of_birth:%Y%m%d}",
                SEX[born.sex_at_birth],
                None,
                race,
            )
        )
        language = LANGUAGE.get(born.preferred_language)
        if language is not None:
            out.append(segment("LUI", "LE", language))
        return out

    def _race(self, member: Member, run: X12Run) -> list[str]:
        """DMG05: the first race given, Rhode Island's code for it, and the ethnicity; "7"
        (blank or unknown) with no ethnicity when nothing was said, or they chose not to say.
        Only an answer Medicaid asked for goes to a plan (decision of 2026-12-29)."""
        found = self.facts.as_of(
            date.max,
            where=(PersonFact.person_id.in_(member.records),),
            fact_type_code="race_ethnicity",
        )
        said = asked_by_medicaid(found)
        if said is not None:
            self.disclosed.append(said)
        elif found:
            run.left_out["race_not_asked_by_medicaid"] += 1
        answer = current_attributes(said) if said is not None else {}
        races = [RACE[r] for r in answer.get("race") or [] if r in RACE]
        ethnicities = [ETHNICITY[e] for e in answer.get("ethnicity") or [] if e in ETHNICITY]
        return [races[0] if races else RACE_UNKNOWN, "RET", ethnicities[0] if ethnicities else ""]

    def _legal(self, person: uuid.UUID) -> PersonName:
        names = self.people.names.as_of(
            date.max, where=(PersonName.person_id == person,), name_use=NameUse.LEGAL
        )
        if not names:
            raise NotSentError("no_name_or_birth_date")
        return names[0]

    def _address(self, member: Member, covers: date) -> None:
        homes = self.residences.as_of(
            max(covers, member.start),
            where=(Residence.person_id.in_(member.records),),
            residence_type=ResidenceType.HOME,
        )
        if homes and homes[0].address_id is not None:
            self.disclosed.append(homes[0])
            member.address = self.session.get(Address, homes[0].address_id)
            if member.address is not None:
                self.disclosed.append(member.address)

    def _ssn(self, person: uuid.UUID) -> str | None:
        rows = self.people.identifiers.as_of(
            date.max, where=(PersonIdentifier.person_id == person,), id_type=IdentifierType.SSN
        )
        if not rows:
            return None
        number = self.people.reveal_identifier(rows[0])
        if not is_synthetic_ssn(number):
            raise X12RefusedError("only synthetic Social Security numbers are written")
        return number

    def _msis(self, person: uuid.UUID) -> str:
        """The person's MSIS number, the State's ID for them (given the first time they are
        reported anywhere, as in T-MSIS)."""
        self.session.execute(
            insert(MsisId)
            .values(person_id=person)
            .on_conflict_do_nothing(index_elements=["person_id"])
        )
        row = self.session.scalars(select(MsisId).where(MsisId.person_id == person)).one()
        self.disclosed.append(row)
        return row.number

    def _row(self, member: Member, maintenance: str) -> X12Member:
        return X12Member(
            person_id=member.person,
            maintenance=maintenance,
            pay_level=member.pay_level,
            starts=member.start,
            ends=member.end,
            msis_number=self._msis(member.person),
            address_id=member.address.id if member.address is not None else None,
        )
