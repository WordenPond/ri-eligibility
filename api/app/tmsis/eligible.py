"""The T-MSIS Eligible file (#50): docs/architecture/tmsis.md.

Everyone with Medicaid or an MSP on record, each segment coded as ``coding`` says, in the
fixed-length records of the T-MSIS Data Guide (``layout``). A true full file refresh: every
segment on record, from its first day, in every file. Segments are cut where anything reported
changes (another segment starts or ends, Medicare starts or ends), and records that are the same
on both sides of a cut are joined again.

Only a test file is ever written (FILE-STATUS-INDICATOR ``T``): this refuses to run in
production, and refuses any Social Security number outside the synthetic range, as the NAC does.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
    SexAtBirth,
)
from app.models.status import (
    ImmigrationStatus,
    ImmigrationStatusFact,
    MedicareEntitlement,
    MedicarePart,
)
from app.models.tmsis import MsisCase, MsisId
from app.rules import Program
from app.rules.programs.magi.immigration import ELIGIBLE_FROM_OCTOBER_2026, QUALIFIED
from app.services.audit import default_audit_log
from app.services.cases import CaseService
from app.services.deaths import CODE as DEATH
from app.services.evidence import EvidenceRepository
from app.services.identifiers import is_synthetic_ssn
from app.services.msis_numbers import msis_number
from app.services.person import PersonService
from app.tmsis.coding import ADULT_GROUP, MSP, Coded, Coding, LeftOutError
from app.tmsis.layout import FOREVER, layout, source
from app.tmsis.participation import PersonRecords
from app.tmsis.situational import Situational
from app.tmsis.spans import Span, dates, joined, last_day

PROGRAMS = (Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID)
# Rhode Island's state code, the Census Bureau's ANSI (formerly FIPS) code for the State
# (https://www.census.gov/library/reference/code-lists/ansi.html#states).
STATE = "44"
DATA_DICTIONARY = "v4.0.0"  # the Data Guide's DATA-DICTIONARY-VERSION for version 4
# The Rhode Island Comprehensive Demonstration, project number 11-W-00242/1 (approval of
# 11/28/2025); STC 4.1: "All Medicaid state plan populations are in the demonstration." Type 01,
# 1115 other demonstration: CMS's waiver type guidance names no type for a comprehensive one.
WAIVER = ("11-W-00242/1", "01")
ALTERNATIVE_BENEFIT_PLAN = "06"  # STATE-PLAN-OPTION-TYPE, the adult group's ABP (RI SPA 25-0019)
# The demonstration populations CHIPRA 214 lets a State cover when lawfully residing.
CHIPRA_214 = frozenset({"05", "07", "31"})
SSA = frozenset({EvidenceSource.FDSH_SSA, EvidenceSource.SSA_SVES})
SEX = {SexAtBirth.FEMALE: "F", SexAtBirth.MALE: "M", SexAtBirth.UNKNOWN: "U"}


class EligibleRefusedError(Exception):
    """The file can't be written: production, a real Social Security number, or a month that
    isn't over."""


@dataclass
class EligibleRun:
    """What was written. Counts only: nothing here is about anyone."""

    month: date
    lines: list[str] = field(default_factory=list)
    people: int = 0
    records: Counter[str] = field(default_factory=Counter)
    left_out: Counter[str] = field(default_factory=Counter)  # by reason, segments or people


def _month_end(month: date) -> date:
    following = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return following - timedelta(days=1)


class EligibleFile:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.cases = CaseService(session)
        self.coding = Coding(session)
        self.disclosed: list[Base] = []

    def write(self, month: date, today: date, sequence: int = 1) -> EligibleRun:
        """The file for the reporting period ``month``, made ``today``; ``sequence``: how many
        files for that month this is (SEQUENCE-NUMBER)."""
        if get_settings().is_production:
            raise EligibleRefusedError("only a test file is written, never in production")
        first, last = month.replace(day=1), _month_end(month)
        if today < last:
            raise EligibleRefusedError("the reporting period isn't over")
        if not 1 <= sequence <= 9999:
            raise EligibleRefusedError("the sequence number is from 1 to 9999")
        run = EligibleRun(first)
        body: list[tuple[str, dict[str, Any]]] = []
        for survivor, segments in self._by_person(last).items():
            try:
                body += self._person(survivor, segments, today, last, run)
            except LeftOutError as out:
                run.left_out[out.reason] += 1
        if self.disclosed:
            # Each row once, though a case number, say, is in many records.
            once = list({(type(r).__name__, r.id): r for r in self.disclosed}.values())  # type: ignore[attr-defined]
            default_audit_log().record_disclosure(self.session, once)
        kinds = layout()
        numbers: Counter[str] = Counter()
        for record_id, values in body:
            numbers[record_id] += 1
            values = {"SUBMITTING-STATE": STATE, "RECORD-NUMBER": numbers[record_id], **values}
            run.lines.append(kinds[record_id].record(values, last))
        run.records = numbers
        header: dict[str, str | int | date | None] = {
            "DATA-DICTIONARY-VERSION": DATA_DICTIONARY,
            "SUBMISSION-TRANSACTION-TYPE": "C",
            "FILE-ENCODING-SPECIFICATION": "FLF",
            "DATA-MAPPING-DOCUMENT-VERSION": source()[1],
            "FILE-NAME": "ELIGIBLE",
            "SUBMITTING-STATE": STATE,
            "DATE-FILE-CREATED": today,
            "START-OF-TIME-PERIOD": first,
            "END-OF-TIME-PERIOD": last,
            "FILE-STATUS-INDICATOR": "T",
            "SSN-INDICATOR": "0",
            "TOT-REC-CNT": len(run.lines),
            "FILE-SUBMISSION-METHOD": "01",
            "SEQUENCE-NUMBER": str(sequence),
        }
        run.lines.insert(0, kinds["ELG00001"].record(header, last))
        return run

    # -- who is in it ----------------------------------------------------------------------

    def _by_person(self, last: date) -> dict[uuid.UUID, list[EligibilitySegment]]:
        """Every segment on record that began by the end of the period, by the record each
        person's records were merged into."""
        rows = self.session.scalars(
            select(EligibilitySegment)
            .where(
                EligibilitySegment.program.in_(PROGRAMS),
                func.upper_inf(EligibilitySegment.recorded_period),
                func.lower(EligibilitySegment.period) <= last,
            )
            .order_by(EligibilitySegment.person_id, func.lower(EligibilitySegment.period))
        )
        found: dict[uuid.UUID, list[EligibilitySegment]] = {}
        for row in rows:
            found.setdefault(self.people.resolve(row.person_id).id, []).append(row)
        return dict(sorted(found.items()))

    def _coded(
        self, survivor: uuid.UUID, segments: list[EligibilitySegment], run: EligibleRun
    ) -> list[Coded]:
        coded = []
        for segment in segments:
            row = self.session.get(Determination, segment.determination_id)
            assert row is not None  # noqa: S101 (a foreign key)
            case = (
                self.cases.of_application(row.application_id, survivor)
                if row.application_id is not None
                else None
            )
            try:
                if case is None:
                    raise LeftOutError("no_case")
                coded.append(self.coding.coded(segment, row, case.id))
            except LeftOutError as out:
                run.left_out[out.reason] += 1
        return coded

    # -- one person ------------------------------------------------------------------------

    def _person(
        self,
        survivor: uuid.UUID,
        segments: list[EligibilitySegment],
        today: date,
        last: date,
        run: EligibleRun,
    ) -> list[tuple[str, dict[str, Any]]]:
        """The person's records, or ``LeftOutError`` before anything is revealed or numbered."""
        coded = self._coded(survivor, segments, run)
        if not coded:
            return []
        records = self.people.records_of(survivor)
        names = self.people.names.as_of(
            today, where=(PersonName.person_id == survivor,), name_use=NameUse.LEGAL
        )
        born = self.people.demographics.as_of(
            today, where=(PersonDemographic.person_id == survivor,)
        )
        if not names or not born:
            raise LeftOutError("no_name_or_birth_date")
        medicare = self.coding.status.medicare.during(
            min(c.start for c in coded),
            max((c.end or FOREVER) for c in coded),
            where=(
                MedicareEntitlement.person_id.in_(records),
                MedicareEntitlement.part.in_((MedicarePart.A, MedicarePart.B)),
            ),
        )
        ssn = self._identifier(survivor, IdentifierType.SSN, today)
        mbi = self._identifier(survivor, IdentifierType.MEDICARE_MBI, today)
        stretches = []
        statuses: list[ImmigrationStatusFact] = []
        for start, end, active, on_medicare in _stretches(coded, medicare):
            rows = _determinants(active, on_medicare)
            primary, dual = rows[0][0], rows[0][1] != "00"
            if dual and mbi is None:
                raise LeftOutError("no_medicare_number")
            found, status = self._status(survivor, start, today, primary, last)
            statuses.append(found)
            stretches.append((start, end, rows, status, dual, found))
        # Everyone reported: now the numbers are read, and the person and cases numbered.
        number = self.people.reveal_identifier(ssn) if ssn is not None else None
        if number is not None and not is_synthetic_ssn(number):
            raise EligibleRefusedError("only synthetic Social Security numbers are written")
        medicare_number = self.people.reveal_identifier(mbi) if mbi is not None else None
        msis = self._msis(survivor)
        more = PersonRecords(self.session).records(msis, records, stretches[0][0], last, coded)
        self.disclosed += more.disclosed
        run.left_out.update(more.left_out)
        demographics: list[Span] = []
        determinants: list[Span] = []
        adult: list[Span] = []
        covered: list[Span] = []
        situational = Situational(self.session, self.coding)
        for start, end, rows, status, dual, found in stretches:
            primary = rows[0][0]
            variable = situational.variable(primary, start, end, records, found) | {
                "SSN": number,
                "SSN-VERIFICATION-FLAG": _ssn_flag(ssn),
                **status,
                "HOUSEHOLD-SIZE": f"{min(primary.household_size, 8):02d}",
                "PREGNANCY-IND": "1" if primary.pregnant else None,
                "MEDICARE-BENEFICIARY-IDENTIFIER": medicare_number if dual else None,
                "CHIP-CODE": primary.chip,
                "ELIGIBLE-FEDERAL-POVERTY-LEVEL-PERCENTAGE": primary.percent_fpl,
            }
            demographics.append(Span(start, end, tuple(variable.items())))
            for c, dual_code, restricted, first in rows:
                values = {
                    "MSIS-CASE-NUM": self._case(c.case_id),
                    "DUAL-ELIGIBLE-CODE": dual_code,
                    "PRIMARY-ELIGIBILITY-GROUP-IND": first,
                    "ELIGIBILITY-GROUP": c.group,
                    "LEVEL-OF-CARE-STATUS": c.level_of_care,
                    "SSI-IND": "1" if c.ssi else None,
                    "SSI-STATUS": "001" if c.ssi else None,
                    "STATE-SPEC-ELIG-GROUP": c.state_group,
                    "RESTRICTED-BENEFITS-CODE": restricted,
                    "INCOME-STANDARD-CODE": c.income_standard,
                    **situational.determinant(c, start, end, records),
                }
                determinants.append(Span(start, end, tuple(values.items())))
            if any(c.group in ADULT_GROUP for c, *_ in rows):
                adult.append(Span(start, end, ()))
            covered.append(Span(start, end, ()))
        legal, demographic = names[0], born[0]
        died = self._death(records, demographic.date_of_birth, today)
        self.disclosed += [legal, demographic, *statuses, *situational.disclosed, *died]
        self.disclosed += [r for r in (ssn, mbi) if r is not None]
        out: list[tuple[str, dict[str, Any]]] = [
            (
                "ELG00002",
                {
                    "MSIS-IDENTIFICATION-NUM": msis,
                    "ELIGIBLE-FIRST-NAME": legal.given_name[:30],
                    "ELIGIBLE-LAST-NAME": legal.family_name[:30],
                    "ELIGIBLE-MIDDLE-INIT": (legal.middle_name or "")[:1] or None,
                    "SEX": SEX[demographic.sex_at_birth],
                    "DATE-OF-BIRTH": demographic.date_of_birth,
                    "DATE-OF-DEATH": died[0].valid_period.lower if died else None,
                    "PRIMARY-DEMOGRAPHIC-ELEMENT-EFF-DATE": stretches[0][0],
                    "PRIMARY-DEMOGRAPHIC-ELEMENT-END-DATE": FOREVER,
                },
            )
        ]
        dated: tuple[tuple[str, list[Span], str, dict[str, str]], ...] = (
            ("ELG00003", demographics, "VARIABLE-DEMOGRAPHIC-ELEMENT", {}),
            ("ELG00005", determinants, "ELIGIBILITY-DETERMINANT", {}),
            (
                "ELG00011",
                adult,
                "STATE-PLAN-OPTION",
                {"STATE-PLAN-OPTION-TYPE": ALTERNATIVE_BENEFIT_PLAN},
            ),
            (
                "ELG00012",
                covered,
                "WAIVER-ENROLLMENT",
                {"WAIVER-ID": WAIVER[0], "WAIVER-TYPE": WAIVER[1]},
            ),
            ("ELG00021", covered, "ENROLLMENT", {"ENROLLMENT-TYPE": "1"}),
        )
        # A segment a decision ended says why, on the record that ends with it (requirement 4:
        # not when it ends after the reporting period).
        ending: dict[tuple[Any, ...], Coded] = {
            (self._case(c.case_id), c.group, c.end): c for c in coded if c.end is not None
        }
        for record_id, spans, prefix, fixed in dated:
            for s in joined(spans):
                values = {"MSIS-IDENTIFICATION-NUM": msis, **fixed, **dict(s.values)}
                key = (values.get("MSIS-CASE-NUM"), values.get("ELIGIBILITY-GROUP"), s.end)
                ended = ending.get(key)
                if record_id == "ELG00005" and ended is not None and last_day(s.end) < last:
                    values |= situational.termination(ended)
                out.append((record_id, values | dates(s, prefix)))
        for old in self._old_numbers(records - {survivor}):
            out.append(
                (
                    "ELG00022",
                    {
                        "MSIS-IDENTIFICATION-NUM": msis,
                        "ELG-IDENTIFIER-TYPE": "2",
                        "ELG-IDENTIFIER-EFF-DATE": old.assigned_at.date(),
                        "ELG-IDENTIFIER-END-DATE": FOREVER,
                        "ELG-IDENTIFIER": old.number,
                        "REASON-FOR-CHANGE": "MERGE",
                    },
                )
            )
        run.people += 1
        return out + more.records

    def _status(
        self, survivor: uuid.UUID, start: date, today: date, primary: Coded, last: date
    ) -> tuple[ImmigrationStatusFact, dict[str, Any]]:
        """Citizenship and immigration status for a stretch, as on record on its first day or,
        if nothing was then, today."""
        status = self.coding.status
        found = status.immigration_status(survivor, start) or status.immigration_status(
            survivor, today
        )
        if found is None:
            raise LeftOutError("status_not_reportable")
        verified = "0" if found.verification_status is VerificationStatus.VERIFIED else "1"
        if found.status is ImmigrationStatus.US_CITIZEN:
            values = {"CITIZENSHIP-IND": "1", "CITIZENSHIP-VERIFICATION-FLAG": verified}
            return found, values | {"IMMIGRATION-STATUS": "8"}
        if found.status is ImmigrationStatus.US_NATIONAL:
            return found, {"CITIZENSHIP-IND": "2", "IMMIGRATION-STATUS": "8"}
        code = _immigration_code(found, primary, last)
        return found, noncitizen(code, verified, found.military_connection)

    # -- numbers ---------------------------------------------------------------------------

    def _death(self, records: set[uuid.UUID], born: date | None, today: date) -> list[PersonFact]:
        """The death on record (#52), once, on a day from birth to the day the file is made
        (DATE-OF-DEATH requirements 3, 4 and 5). One retracted as reported in error is gone."""
        rows = EvidenceRepository(self.session, PersonFact).as_of(
            date.max, where=(PersonFact.person_id.in_(records),), fact_type_code=DEATH
        )
        days = sorted(
            ((r.valid_period.lower, r) for r in rows if r.valid_period.lower is not None),
            key=lambda pair: pair[0],
        )
        return [row for day, row in days[:1] if (born is None or born <= day) and day <= today]

    def _identifier(
        self, person: uuid.UUID, kind: IdentifierType, today: date
    ) -> PersonIdentifier | None:
        rows = self.people.identifiers.as_of(
            today, where=(PersonIdentifier.person_id == person,), id_type=kind
        )
        return rows[0] if rows else None

    def _msis(self, person: uuid.UUID) -> str:
        """The person's MSIS identification number, given the first time they are reported."""
        row = msis_number(self.session, person)
        self.disclosed.append(row)
        return row.number

    def _case(self, case_id: uuid.UUID) -> str:
        """The case's MSIS case number, given the first time it is reported."""
        self.session.execute(
            insert(MsisCase)
            .values(case_id=case_id)
            .on_conflict_do_nothing(index_elements=["case_id"])
        )
        row = self.session.scalars(select(MsisCase).where(MsisCase.case_id == case_id)).one()
        self.disclosed.append(row)
        return row.number

    def _old_numbers(self, merged: set[uuid.UUID]) -> list[MsisId]:
        """The numbers records merged into this one were reported under, if any."""
        if not merged:
            return []
        return list(
            self.session.scalars(
                select(MsisId).where(MsisId.person_id.in_(merged)).order_by(MsisId.assigned_at)
            )
        )


def _stretches(
    coded: list[Coded], medicare: list[MedicareEntitlement]
) -> list[tuple[date, date | None, list[Coded], bool]]:
    """Each stretch over which the same segments are in force and Medicare doesn't change: its
    start, end, segments (full benefits before an MSP, other Medicaid before MAGI, as the
    primary group) and whether the person has Medicare Part A or B then."""
    cuts = {c.start for c in coded} | {c.end for c in coded if c.end is not None}
    for m in medicare:
        cuts |= {d for d in (m.valid_period.lower, m.valid_period.upper) if d is not None}
    points = sorted(cuts)
    out = []
    for start, end in zip(points, [*points[1:], None], strict=True):
        active = [c for c in coded if c.start <= start and (c.end is None or c.end > start)]
        if not active:
            continue
        on = any(start in m.valid_period for m in medicare)
        active.sort(key=lambda c: (c.msp is not None, c.segment.program is Program.MAGI_MEDICAID))
        out.append((start, end, active, on))
    return out


def _determinants(active: list[Coded], medicare: bool) -> list[tuple[Coded, str, str, str]]:
    """The ELIGIBILITY-DETERMINANTS records of one stretch, the primary one first: each one's
    segment, DUAL-ELIGIBLE-CODE, RESTRICTED-BENEFITS-CODE and PRIMARY-ELIGIBILITY-GROUP-IND.

    A partial dual is reported in the MSP group with restricted benefits (3); a QMB or SLMB who
    also has full Medicaid in the MSP group with full benefits (1, QMB Plus or SLMB Plus), with
    the full-benefit group beside it; any other full-benefit dual with code 08. Only the primary
    record carries a dual code (DUAL-ELIGIBLE-CODE requirement 5)."""
    full: list[Coded] = []
    for c in active:
        # Records merged into one can bring the same group, on the same case, twice.
        if c.msp is None and all(_same(c) != _same(f) for f in full):
            full.append(c)
    msp = next((c for c in active if c.msp is not None), None)
    if msp is not None:
        _, partial, plus = MSP[str(msp.msp)]
        if not full:
            return [(msp, partial, "3", "1")]
        if plus is None:
            raise LeftOutError("msp_with_full_medicaid")
        return [(msp, plus, "1", "1"), *[(c, "00", c.restricted, "0") for c in full]]
    if medicare and full[0].restricted != "1":
        raise LeftOutError("adult_group_with_medicare")
    first = (full[0], "08" if medicare else "00", full[0].restricted, "1")
    return [first, *[(c, "00", c.restricted, "0") for c in full[1:]]]


def _same(c: Coded) -> tuple[Any, ...]:
    """What a segment is reported as, apart from its dates."""
    return (c.group, c.state_group, c.case_id, c.restricted, c.level_of_care, c.ssi)


def _ssn_flag(row: PersonIdentifier | None) -> str:
    """SSN-VERIFICATION-FLAG: verified by SSA (1), waiting on SSA (2), or not verified (0)."""
    if row is not None and row.verification_status is VerificationStatus.VERIFIED:
        return "1" if row.source in SSA else "0"
    if row is not None and row.verification_status is VerificationStatus.PENDING:
        return "2"
    return "0"


# IMMIGRATION-STATUS values for which VETERAN-IND must be filled (ELG.003.039, requirement 4).
VETERAN_REQUIRED = frozenset({"2", "3", "4"})


def noncitizen(code: str, verified: str, military_connection: bool | None) -> dict[str, str]:
    """ELG00003's status elements for a noncitizen with IMMIGRATION-STATUS ``code``. A military
    connection may be a veteran's spouse or child (8 U.S.C. 1613(b)(2)), so it doesn't say
    whether they are the veteran, and nobody may have said at all: VETERAN-IND is "0" only on a
    no. Where it is required, a record without it is left out, never guessed at."""
    values = {
        "CITIZENSHIP-IND": "0",
        "IMMIGRATION-STATUS": code,
        "IMMIGRATION-VERIFICATION-FLAG": verified,
    }
    if military_connection is False:
        return values | {"VETERAN-IND": "0"}
    if code in VETERAN_REQUIRED:
        raise LeftOutError("veteran_unknown")
    return values


def _immigration_code(found: ImmigrationStatusFact, primary: Coded, last: date) -> str:
    """IMMIGRATION-STATUS for a noncitizen: an eligible noncitizen (4, from October 1, 2026), a
    qualified alien (1, until then), or lawfully residing under CHIPRA 214 (2), for a child or
    pregnant person in a group it covers."""
    element = layout()["ELG00003"].element("IMMIGRATION-STATUS")
    if found.status in ELIGIBLE_FROM_OCTOBER_2026 and element.allows("4", last):
        return "4"
    if found.status in QUALIFIED and element.allows("1", last):
        return "1"
    if found.status is not ImmigrationStatus.UNDOCUMENTED and primary.group in CHIPRA_214:
        return "2"
    raise LeftOutError("status_not_reportable")
