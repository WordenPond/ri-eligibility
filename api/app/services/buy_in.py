"""The State buy-in exchange: which Medicare Savings Program members the State pays Medicare
premiums for, sent to CMS (#52).

Rhode Island has a Part B buy-in agreement whose coverage group is cash assistance and the
Medicare Savings Programs, and a Part A buy-in agreement, as a Part A buy-in State, not a group
payer (CMS Pub. 100-24 ch. 1 Appendix 1.D, Rev. 7). So:

- **Part B** (agency code ``410``): a QMB, SLMB or QI with Medicare in the month, with its buy-in
  eligibility code (BIEC) ``P``, ``L`` or ``U`` (ch. 4 §4.1.1). CMS accretes SSI recipients itself
  (``1180``), and full Medicaid without an MSP (``M``) is not in Rhode Island's group. QDWI has
  no BIEC and no buy-in: its Part A premium is paid outside the exchange (ch. 2 §2.5.2).
- **Part A** (agency code ``S41``): a QMB whose Part A is not premium-free. SLMB and QI never
  (ch. 1 §1.6.2). Part A records carry no BIEC (ch. 2 §2.7.3.2).

Both read the timeline dual status reads (``app/services/dual_status.py``), death included, and
nothing is stored. Each run compares, for each person whose records changed since ``since`` (the
time of the last exchange), every month from 36 back (the most a State pays for, 42 CFR
407.47(f)(1)) to next month, as on record then and now, and sends what changed:

- coverage that starts and goes on: an **accretion** ``61``, dated the first month covered
  (ch. 2 §2.5.1.2), earlier than the coverage already on record when it moves the start back
  (§2.7.1.1);
- coverage wholly in the past: a **closed period** ``75``, from its first month to its last
  (ch. 3 §3.3.2 item 13; restricted to Part A buy-in States, which Rhode Island is);
- coverage that stops: a **deletion** ``51`` dated the last month covered (ch. 4 §4.7.1 code 50;
  ch. 2 §2.6.1.3), or ``53`` dated the month of death when it stops at a death (ch. 4 p. 37).
  A deletion can't reach back further than CMS takes one: Part A coverage ends with the month CMS
  receives it (42 CFR 406.26(c)(2)), so never before the current month; Part B with the second
  month before (407.48(c)). A death may (ch. 2 §2.7.1.2). Months taken away in the middle of
  coverage that goes on are a deletion and an accretion when that bound allows. A closed period
  already sent is never shortened: CMS takes no deletion on a record that isn't open (20XX);
- a different MSP group while Part B buy-in goes on: a **change** ``99`` with the new BIEC, which
  CMS applies only from now on (ch. 2 §2.5.3.1). A Part B accretion carries no BIEC, since CMS
  rejects one for P, L or U (21XX sub-code C), and the 99 that adds it follows once 7 weekdays
  have passed since the coverage was on record (§2.5.3.1; CMS tip sheet of 2020-09-28: "after
  5-7 business days"; 7 weekdays are 5 business days even with two holidays among them).

That timing assumes the daily exchange the law requires (42 CFR 406.26(a)(1)(i), 407.40(c)(4)).
``biec`` sends a 99 for every Part B record open now, for the first exchange and when a 99 was
rejected ("wait 3 business days and resubmit").

There is no connection to CMS, and there can't be one from this repository: the only client is
``SyntheticCms``. See docs/architecture/buy-in.md.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from functools import partial
from typing import Protocol

from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
)
from app.models.status import MedicarePart
from app.rules.programs.snap.certification import add_months
from app.services.audit import default_audit_log
from app.services.dual_status import DualStatuses, Timeline
from app.services.mma import SEX, MmaReceipt, _char
from app.services.msis_numbers import msis_number
from app.services.person import PersonService

RECORD_LENGTH = 120
# State liability for retroactive Part B premiums is "no greater than 36 months" (42 CFR
# 407.47(f)(1)).
RETRO_MONTHS = 36
# CMS's tip sheet: the 99 "after 5-7 business days" (2020-09-28, p. 4).
BIEC_WAIT_WEEKDAYS = 7
BIEC_LOOKBACK = timedelta(days=14)
BIEC = {"qmb": "P", "slmb": "L", "qi": "U"}


class Agency(StrEnum):
    """Rhode Island's agency codes (ch. 4 §4.2.1). Part B goes first: CMS takes a Part A
    accretion only once Part B buy-in is open (ch. 2 §2.5.3.2)."""

    PART_B = "410"
    PART_A = "S41"


class Transaction(StrEnum):
    ACCRETION = "61"
    DELETION = "51"
    DEATH = "53"
    CLOSED_PERIOD = "75"
    CHANGE = "99"


@dataclass(frozen=True)
class Change:
    """One transaction for one person and agency, before it is a record."""

    transaction: Transaction
    effective: date | None  # None for a 99, whose date is left blank
    stop: date | None = None  # a closed period's last month
    biec: str = ""


Coverage = Sequence[str | None]  # by month: the BIEC (``""`` for Part A), None when not covered


def part_b(timeline: Timeline, person: uuid.UUID, month: date, at: datetime | None) -> str | None:
    """The person's BIEC for ``month`` as on record at ``at``, or None when not in the Part B
    buy-in group: a QMB, SLMB or QI with Medicare Part A or B."""
    group = timeline.msp_group(person, month, at)
    if group not in BIEC or not timeline.medicare_in(person, month, at):
        return None
    return BIEC[group]


def part_a(timeline: Timeline, person: uuid.UUID, month: date, at: datetime | None) -> str | None:
    """``""`` when the State buys the person's Part A for ``month``: a QMB with premium Part A
    (42 CFR 406.26(b))."""
    if timeline.msp_group(person, month, at) != "qmb":
        return None
    premium = any(
        m.part is MedicarePart.A and m.premium_free is False
        for m in timeline.medicare_in(person, month, at)
    )
    return "" if premium else None


COVERAGE: dict[Agency, Callable[[Timeline, uuid.UUID, date, datetime | None], str | None]] = {
    Agency.PART_B: part_b,
    Agency.PART_A: part_a,
}


def changes(
    agency: Agency,
    months: Sequence[date],
    before: Coverage,
    now: Coverage,
    current: date,
    died_in: Callable[[date], bool],
) -> list[Change]:
    """The accretions, closed periods and deletions that make what CMS was told (``before``)
    what is on record ``now``, over ``months`` (consecutive, the last one next month). BIEC
    changes are ``biec_change``'s."""
    last = len(months) - 1
    earliest = current if agency is Agency.PART_A else add_months(current, -2)
    out: list[Change] = []

    def ongoing(coverage: Coverage, at: int) -> bool:
        return all(c is not None for c in coverage[at:])

    i = 0
    while i <= last:
        was, is_ = before[i] is not None, now[i] is not None
        if was == is_:
            i += 1
            continue
        j = i
        while j < last and (before[j + 1] is not None) == was and (now[j + 1] is not None) == is_:
            j += 1
        start, end = months[i], months[j]
        if is_:
            # Coverage CMS wasn't told of: from here on, or for a while in the past.
            joins = j < last and before[j + 1] is not None and now[j + 1] is not None
            if j == last or (joins and ongoing(before, j + 1)):
                out.append(Change(Transaction.ACCRETION, start))
            else:
                out.append(Change(Transaction.CLOSED_PERIOD, start, end))
        elif ongoing(before, i):
            # Months no longer covered, of a record still open: delete from the last month
            # covered, and accrete again when coverage resumes.
            covered_last = add_months(start, -1)
            if j == last and died_in(covered_last):
                out.append(Change(Transaction.DEATH, covered_last))
            elif j == last:
                out.append(Change(Transaction.DELETION, max(covered_last, earliest)))
            elif max(covered_last, earliest) < end:
                out.append(Change(Transaction.DELETION, max(covered_last, earliest)))
                out.append(Change(Transaction.ACCRETION, months[j + 1]))
        i = j + 1
    return out


def weekdays_after(moment: datetime, days: int) -> datetime:
    """``days`` weekdays after ``moment``, at the same time of day."""
    at = moment
    while days:
        at += timedelta(days=1)
        if at.weekday() < 5:
            days -= 1
    return at


def biec_change(
    before: Coverage, now: Coverage, since: datetime, until: datetime, recorded: datetime | None
) -> Change | None:
    """The 99 due for the Part B record open now, if any. ``recorded`` is when the open
    coverage's first month came to be covered on record: its 99 is due 7 weekdays after, the
    accretion having gone out with no BIEC. A record whose 99 went out before gets another when
    its group changed since ``since``; one still waiting for its first gets nothing, since that
    one will carry the group as it is then."""
    group = now[-1]
    if group is None or before[-1] is None or recorded is None:
        return None  # no open record, or its accretion goes out now
    due = weekdays_after(recorded, BIEC_WAIT_WEEKDAYS)
    if since < due <= until or (due <= since and before[-1] != group):
        return Change(Transaction.CHANGE, None, biec=group)
    return None


@dataclass(frozen=True)
class BuyInRecord:
    """A detail record (ch. 3 §3.3.2): 120 positions."""

    person_id: uuid.UUID  # never sent: the agency client ID is the MSIS number
    agency: Agency
    change: Change
    mbi: str
    family_name: str
    suffix: str | None
    given_name: str
    middle_name: str | None
    sex: str
    date_of_birth: date
    ssn: str | None
    client_id: str

    def line(self) -> str:
        surname = self.family_name + (f" {self.suffix}" if self.suffix else "")
        c = self.change
        return _fixed(
            _char(self.mbi, 12),  # 1-12: the MBI is accepted (§3.3.2 item 1)
            _name(surname, 24),  # 13-36
            _name(self.given_name, 15),  # 37-51
            _name((self.middle_name or " ")[0], 1),  # 52
            self.sex,  # 53: M, F or blank
            f"{self.date_of_birth:%Y%m%d}",  # 54-61
            _char(self.ssn or "", 9),  # 62-70: blank if unknown
            _char(c.biec, 2),  # 71-72: Part B only; 72 reserved
            self.agency.value,  # 73-75
            c.transaction.value,  # 76-77
            " " * 5,  # 78-82
            f"{c.effective:%Y%m}" if c.effective else " " * 6,  # 83-88
            f"{c.stop:%Y%m}" if c.stop else " " * 6,  # 89-94: a 75's stop date
            " " * 6,  # 95-100
            _char(self.client_id, 20),  # 101-120
        )


@dataclass(frozen=True)
class BuyInFile:
    """One agency's input file (ch. 3 §3.3): header, details, trailer."""

    agency: Agency
    created_on: date
    records: tuple[BuyInRecord, ...]

    def lines(self) -> list[str]:
        """Always ``TEST``: only the synthetic CMS exists (positions 1-4, ch. 3 §3.3.1). The bill
        month "may be determined by adding two months to the current calendar month" (§3.3.3)."""
        header = _fixed("TEST", " ", f"{self.created_on:%Y%m%d}", " " * 59, self.agency, "H")
        bill = add_months(self.created_on.replace(day=1), 2)
        trailer = _fixed(
            " " * 72, self.agency, "T", " " * 5, f"{bill:%Y%m}", " ", f"{len(self.records):07d}"
        )
        return [header, *(r.line() for r in self.records), trailer]


def _name(value: str, width: int) -> str:
    """Upper case, with no periods; apostrophes and hyphens stay (ch. 3 §3.3.2 items 2-3)."""
    return _char(value.replace(".", "").upper(), width)


def _fixed(*fields: str) -> str:
    line = "".join(fields)
    if len(line) > RECORD_LENGTH:  # pragma: no cover - every field is cut to its width
        raise ValueError("a buy-in record is 120 positions")
    return line.ljust(RECORD_LENGTH)


class BuyInClient(Protocol):
    def submit_buy_in(self, file: BuyInFile) -> MmaReceipt: ...


@dataclass(frozen=True)
class BuyInSummary:
    """What was sent, in counts only: this is what may be logged and printed."""

    month: date
    sent: dict[str, int]  # by agency and transaction, e.g. "410-61"
    left_out: int  # not sent: no Medicare number, legal name or date of birth


# What leaves for CMS (ch. 3 §3.3.2). Field names only, never values.
DISCLOSED: Sequence[str] = (
    "given_name",
    "family_name",
    "middle_name",
    "suffix",
    "sex_at_birth",
    "date_of_birth",
    "value_ciphertext",
    "eligibility_group",
    "part",
    "premium_free",
    "number",
)


class BuyInExchange:
    def __init__(
        self, session: Session, client: BuyInClient, people: PersonService | None = None
    ) -> None:
        self.session = session
        self.client = client
        self.people = people or PersonService(session)
        self.duals = DualStatuses(session, self.people)

    def daily(self, since: datetime, until: datetime) -> BuyInSummary:
        """What changed on record since ``since``, the time of the last exchange, up to
        ``until``, now."""
        months = self._months(until)
        # A 99 falls due with nothing new on record: whoever's coverage was recorded within the
        # 7 weekdays before ``since`` may have one due (7 weekdays span at most 9 days).
        people = sorted(self.duals.changed_since(since - BIEC_LOOKBACK))
        timeline = self.duals.timeline(people, months[0], add_months(months[-1], 1))
        found: dict[Agency, list[tuple[uuid.UUID, Change]]] = {a: [] for a in Agency}
        for person in people:
            for agency, covered in COVERAGE.items():
                before = [covered(timeline, person, m, since) for m in months]
                now = [covered(timeline, person, m, None) for m in months]
                died = partial(timeline.died_in, person)
                for c in changes(agency, months, before, now, months[-2], died):
                    found[agency].append((person, c))
                if agency is Agency.PART_B:
                    start = _open_since(now)
                    recorded = (
                        _covered_from(timeline, person, months[start], until)
                        if start is not None
                        else None
                    )
                    change = biec_change(before, now, since, until, recorded)
                    if change is not None:
                        found[agency].append((person, change))
        return self._send(until.date(), found, timeline)

    def biec(self, until: datetime) -> BuyInSummary:
        """A 99 with the group as it is now for every Part B record open now."""
        months = self._months(until)
        people = sorted(self.duals.people_in(months[-1]))
        timeline = self.duals.timeline(people, months[-1], add_months(months[-1], 1))
        found: dict[Agency, list[tuple[uuid.UUID, Change]]] = {a: [] for a in Agency}
        for person in people:
            group = part_b(timeline, person, months[-1], None)
            if group is not None:
                found[Agency.PART_B].append((person, Change(Transaction.CHANGE, None, biec=group)))
        return self._send(until.date(), found, timeline)

    def _months(self, until: datetime) -> list[date]:
        """From ``RETRO_MONTHS`` before the current month to next month."""
        current = until.date().replace(day=1)
        return [add_months(current, n) for n in range(-RETRO_MONTHS, 2)]

    def _send(
        self,
        on: date,
        found: dict[Agency, list[tuple[uuid.UUID, Change]]],
        timeline: Timeline,
    ) -> BuyInSummary:
        """Write the records, send each agency's file (Part B first), and record what was
        disclosed. Numbers are decrypted through ``reveal_identifier``, which records that too."""
        ids = sorted({p for listed in found.values() for p, _ in listed})
        names = {
            n.person_id: n
            for n in self.people.names.as_of(
                on, where=(PersonName.person_id.in_(ids),), name_use=NameUse.LEGAL
            )
        }
        births = {
            d.person_id: d
            for d in self.people.demographics.as_of(
                on, where=(PersonDemographic.person_id.in_(ids),)
            )
        }
        kinds = (IdentifierType.SSN, IdentifierType.MEDICARE_MBI)
        numbers = {
            (i.person_id, i.id_type): i
            for i in self.people.identifiers.as_of(
                on,
                where=(PersonIdentifier.person_id.in_(ids), PersonIdentifier.id_type.in_(kinds)),
            )
        }
        revealed: dict[uuid.UUID, str] = {}

        def reveal(person: uuid.UUID, kind: IdentifierType) -> str | None:
            row = numbers.get((person, kind))
            if row is None:
                return None
            if row.id not in revealed:
                revealed[row.id] = self.people.reveal_identifier(row)
            return revealed[row.id]

        disclosed: dict[uuid.UUID, Base] = {}
        sent: dict[str, int] = {}
        left_out: set[uuid.UUID] = set()
        for agency in Agency:
            records: list[BuyInRecord] = []
            for person, change in sorted(found[agency], key=_order):
                name, birth = names.get(person), births.get(person)
                mbi = reveal(person, IdentifierType.MEDICARE_MBI)
                # The Medicare number, surname, given name and date of birth are what CMS
                # matches an accretion on (ch. 3 §3.4.1).
                if name is None or birth is None or mbi is None:
                    left_out.add(person)
                    continue
                client = msis_number(self.session, person)
                records.append(
                    BuyInRecord(
                        person_id=person,
                        agency=agency,
                        change=change,
                        mbi=mbi,
                        family_name=name.family_name,
                        suffix=name.suffix,
                        given_name=name.given_name,
                        middle_name=name.middle_name,
                        sex=SEX.get(birth.sex_at_birth, " "),
                        date_of_birth=birth.date_of_birth,
                        ssn=reveal(person, IdentifierType.SSN),
                        client_id=client.number,
                    )
                )
                key = f"{agency.value}-{change.transaction.value}"
                sent[key] = sent.get(key, 0) + 1
                used = [
                    name,
                    birth,
                    client,
                    *(r for r in (numbers.get((person, k)) for k in kinds) if r is not None),
                    *timeline.segments.get(person, []),
                    *timeline.medicare.get(person, []),
                ]
                disclosed |= {r.id: r for r in used}  # type: ignore[attr-defined]
            if records:  # a day with nothing to send needs no file (85 FR 25571)
                self.client.submit_buy_in(BuyInFile(agency, on, tuple(records)))
        default_audit_log().record_disclosure(self.session, list(disclosed.values()), DISCLOSED)
        return BuyInSummary(on.replace(day=1), sent, len(left_out))


def _order(found: tuple[uuid.UUID, Change]) -> tuple[str, date, str]:
    """By person, then in the order the changes happened, a 99 last."""
    person, change = found
    return (str(person), change.effective or date.max, change.transaction.value)


def _open_since(coverage: Coverage) -> int | None:
    """Where the coverage open at the end began, or None when it isn't open."""
    if coverage[-1] is None:
        return None
    at = len(coverage) - 1
    while at > 0 and coverage[at - 1] is not None:
        at -= 1
    return at


def _covered_from(
    timeline: Timeline, person: uuid.UUID, month: date, until: datetime
) -> datetime | None:
    """The last time, up to ``until``, that Part B buy-in for ``month`` came to be on record."""
    rows: list[Base] = [
        *timeline.segments.get(person, []),
        *timeline.medicare.get(person, []),
        *timeline.deaths.get(person, []),
    ]
    times = sorted(
        {
            t
            for r in rows
            for t in (r.recorded_period.lower, r.recorded_period.upper)  # type: ignore[attr-defined]
            if t is not None and t <= until
        }
    )
    came: datetime | None = None
    covered = False
    for t in times:
        now = part_b(timeline, person, month, t) is not None
        if now and not covered:
            came = t
        covered = now
    return came
