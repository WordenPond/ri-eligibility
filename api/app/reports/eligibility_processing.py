"""CMS Medicaid and CHIP Eligibility Processing Data Report, the monthly report (#333):
docs/architecture/reports.md.

Source: the Data Report Specifications, version 5 (June 2026); OMB 0938-1148, CMS-10398 #66;
Social Security Act 1902(a)(6), (a)(75); 42 CFR 435.562. Everything is as of the last day of the
month: "States should not make corrections to reflect work completed after the last day of the
month". The update of the same report (section III) says what became, in the three months after, of
the renewals still pending then.
"""

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy.orm import Session

from app.reports.engagement import begins, engaged
from app.reports.figures import Lines, header
from app.reports.reasons import procedural
from app.reports.records import ONE_DAY, Begun, Decision, Due, Records
from app.rules.programs.magi.community_engagement import NOT_ANSWERED, NOT_MET, NOT_SHOWN
from app.rules.programs.snap.certification import add_months
from app.schemas.reports import FormOut

# 2: metrics 12 and 13 are counted (#364). 3: 4, 6 and 7 are, and 5 leaves out renewals nobody has
# begun (#365).
VERSION = 3
SOURCE = "https://www.medicaid.gov/resources-for-states/downloads/ep-data-specs-v5.pdf"
PENDING_DAYS = 90  # the form's own: hearings "pending more than 90 days", expedited ones too
UPDATED_AFTER_MONTHS = 3  # the form's own: "as of" three full months after the month
TITLES = {
    "1": "Applications pending from before the unwinding period",
    "2": "Of metric 1, completed",
    "3": "Of metric 1, still pending",
    "4": "Beneficiaries for whom a renewal was initiated",
    "5": "Beneficiaries due for a renewal",
    "5a": "Renewed and retained in Medicaid or CHIP",
    "5a(1)": "Renewed on an ex parte basis",
    "5a(2)": "Renewed using a renewal form",
    "5b": "Determined ineligible for Medicaid or CHIP",
    "5c": "Disenrolled for procedural reasons",
    "5d": "Renewal not completed",
    "6": "Month in which the renewals due were initiated",
    "7": "Renewals initiated and due, not yet completed",
    "8": "Medicaid fair hearings pending more than 90 days",
    "9": "Of metric 5a, specified excluded individuals (community engagement)",
    "10": "Of metric 5a, community engagement shown or a mandatory exception",
    "11": "Of metric 5a, a short-term hardship exception (community engagement)",
    "12": "Of metric 5b, community engagement requirement not met",
    "13": "Of metric 5c, procedural reasons after a notice of noncompliance",
}
UNWINDING, INITIATED, PERHAPS = (
    "no_unwinding_applications",
    "initiation_not_recorded",
    "initiation_not_known",
)
NONE_DUE, SEVERAL = "no_renewals_due", "several_months"
ACTION = "final_action_not_recorded"
CE_NOT_YET, CE_FTI, CE_WHY = "ce_not_in_effect", "ce_not_readable", "ce_reason_not_recorded"
TEXTS = {
    UNWINDING: "Not applicable: only for applications received from March 1, 2020 until the "
    "State's unwinding period began.",
    INITIATED: "When a renewal to count was begun is not known: a data source was asked about the "
    "person before it was recorded which renewal a check was for.",
    PERHAPS: "Includes renewals that may not have been begun, which this metric leaves out: a data "
    "source was asked about the person before it was recorded which renewal a check was for.",
    NONE_DUE: "No renewal that was begun was due in the month.",
    ACTION: "Pending until the hearing decision. Whether the agency then acted on a decision for "
    "the household is not recorded.",
    CE_NOT_YET: "The community engagement requirement is not in effect in this month.",
    CE_FTI: "A decision to count used federal tax information, and a report may not read why.",
    CE_WHY: "A decision to count is for a month before July 2027, from which it is recorded why "
    "community engagement was not shown: the person was found not to meet it, or did not answer.",
}
CE_LINES = ("9", "10", "11", "12", "13")
Result = Literal["ex_parte", "form", "pending", "ineligible", "procedural"]
# Someone with two kinds of Medicaid due is one beneficiary: retained if either is renewed, and
# otherwise pending while either is.
ORDER: tuple[Result, ...] = ("form", "ex_parte", "pending", "ineligible", "procedural")


def outcomes_day(since: date) -> date:
    """The day the update of a month's report is as of: the last of the third month after it."""
    return add_months(since, UPDATED_AFTER_MONTHS + 1) - timedelta(days=1)


def eligibility_processing(session: Session, since: date, until: date, as_of: datetime) -> FormOut:
    return _report("eligibility_processing", session, since, until, as_of)


def eligibility_processing_update(
    session: Session, since: date, until: date, as_of: datetime
) -> FormOut:
    """The month's report again, with what became of the renewals that were pending (metric 5 and 9
    to 13). The other metrics are as of the end of the month, as before."""
    return _report(
        "eligibility_processing_update", session, since, until, as_of, outcomes_day(since)
    )


def _report(
    name: str,
    session: Session,
    since: date,
    until: date,
    as_of: datetime,
    outcomes_on: date | None = None,
) -> FormOut:
    records = Records(session, as_of)
    texts = dict(TEXTS)
    lines = Lines(TITLES, texts)
    lines.blank(UNWINDING, "1", "2", "3")
    _initiated(lines, records, since, until)
    renewals = _renewals(records, until)
    due = _beneficiaries(r for r in renewals if r.due.last_day >= since)
    results = [(r.result, r.decision) for r in due]
    if outcomes_on is not None:
        theirs: dict[uuid.UUID, list[Renewal]] = defaultdict(list)
        for r in renewals:
            if r.due.last_day >= since:
                theirs[r.due.person].append(r)
        results = [
            _outcome(records, theirs[r.due.person], outcomes_on)
            if r.result == "pending"
            else (r.result, r.decision)
            for r in due
        ]
    unsure = PERHAPS if any(r.begun.by(until) is None for r in due) else None
    count = {name: sum(r == name for r, _ in results) for name in ORDER}
    lines.put("5", len(results), unsure)
    lines.put("5a", count["ex_parte"] + count["form"])
    lines.put("5a(1)", count["ex_parte"])
    lines.put("5a(2)", count["form"])
    lines.put("5b", count["ineligible"])
    lines.put("5c", count["procedural"])
    lines.put("5d", count["pending"], unsure)
    _month_initiated(lines, texts, due)
    _backlog(lines, records, renewals, until)
    lines.put(
        "8",
        sum(
            h.kind != "snap"
            and (until - h.requested_on).days > PENDING_DAYS
            and (h.decided_on is None or h.decided_on > until)
            for h in records.hearings
        ),
        ACTION,
    )
    _community_engagement(lines, records, results, since)
    return FormOut(
        **header(name, records, since, until),
        edition="Data Report Specifications, version 5 (June 2026)",
        source=SOURCE,
        version=VERSION,
        **lines.out(),
    )


@dataclass(frozen=True)
class Renewal:
    """A renewal due by the end of the month and what became of it by then, with the decision
    that says so."""

    due: Due
    begun: Begun
    result: Result
    decision: Decision | None


def _renewals(records: Records, until: date) -> list[Renewal]:
    """Every renewal due by the end of the month, but for those nobody had begun by then: metrics
    5 and 7 leave them out "regardless of the month the individual's renewal is due"."""
    found = []
    for due in records.dues:
        if due.kind != "snap" and due.last_day <= until:
            begun = records.begun(due)
            if begun.by(until) is not False:
                found.append(Renewal(due, begun, *_result(records, due, until)))
    return found


def _beneficiaries(renewals: Iterable[Renewal]) -> list[Renewal]:
    """One renewal for each beneficiary, the one that says what became of them (``ORDER``)."""
    people: dict[uuid.UUID, list[Renewal]] = defaultdict(list)
    for r in renewals:
        people[r.due.person].append(r)
    return [min(each, key=lambda r: ORDER.index(r.result)) for each in people.values()]


def _outcome(
    records: Records, renewals: list[Renewal], last: date
) -> tuple[Result, Decision | None]:
    """What became of a beneficiary whose renewal was pending: the first outcome, looked for day by
    day until ``last``. What came after it changes nothing: neither a form sent back once coverage
    ended nor a change in circumstances is an update (section III.C.2)."""
    day = renewals[0].due.month
    while True:
        [found] = _beneficiaries(
            Renewal(r.due, r.begun, *_result(records, r.due, day)) for r in renewals
        )
        if found.result != "pending" or day >= last:
            return found.result, found.decision
        day += ONE_DAY


def _initiated(lines: Lines, records: Records, since: date, until: date) -> None:
    """4: each beneficiary with a renewal initiated in the month, whenever it is due."""
    certain: set[uuid.UUID] = set()
    unsure: set[uuid.UUID] = set()
    for due in records.dues:
        if due.kind == "snap":
            continue
        inside = {d is not None and since <= d <= until for d in records.begun(due).days}
        if inside == {True}:
            certain.add(due.person)
        elif True in inside:
            unsure.add(due.person)
    if unsure - certain:
        lines.blank(INITIATED, "4")
    else:
        lines.put("4", len(certain))


def _month_initiated(lines: Lines, texts: dict[str, str], due: list[Renewal]) -> None:
    """6: the month the renewals due were initiated in. The form takes one; when they were in
    several, it is the month most were, the earliest of equals, and the note gives them all."""
    if not due:
        lines.blank(NONE_DUE, "6")
        return
    months: Counter[str] = Counter()
    for r in due:
        said = {f"{d:%Y-%m}" if d is not None else None for d in r.begun.days}
        [month, *others] = said
        if month is None or others:
            lines.blank(INITIATED, "6")
            return
        months[month] += 1
    most = min(months, key=lambda m: (-months[m], m))
    if len(months) > 1:
        each = ", ".join(f"{m} ({n})" for m, n in sorted(months.items()))
        texts[SEVERAL] = (
            f"The renewals due were begun in more than one month: {each}. The value is the month "
            "most were."
        )
    lines.put("6", most, SEVERAL if len(months) > 1 else None)


def _backlog(lines: Lines, records: Records, renewals: list[Renewal], until: date) -> None:
    """7: the beneficiaries whose renewal was begun and due, in this month or any before, and is
    not completed. One whose month a decision on another month covers has nothing outstanding."""
    months: dict[date, list[Renewal]] = defaultdict(list)
    for r in renewals:
        months[r.due.month].append(r)
    pending = [
        r
        for each in months.values()
        for r in _beneficiaries(each)
        if r.result == "pending" and not records.granted_from(r.due, until)
    ]
    unsure = any(r.begun.by(until) is None for r in pending)
    lines.put("7", len({r.due.person for r in pending}), PERHAPS if unsure else None)


def _result(records: Records, due: Due, last: date) -> tuple[Result, Decision | None]:
    decision = records.latest(due, last)
    if decision is None:
        return "pending", None
    if decision.passed or records.elsewhere(due, last):
        asked = any(on <= decision.decided_on for on in records.forms(due))
        return ("form" if asked else "ex_parte"), decision
    if not procedural(decision.reason_codes):
        return "ineligible", decision
    # For want of the form: only once the coverage has ended, which takes the notice.
    ends = records.ends.get(decision.id)
    ended = ends is not None and ends[0] <= last and ends[1] <= last + ONE_DAY
    return ("procedural" if ended else "pending"), decision


def _community_engagement(
    lines: Lines, records: Records, results: list[tuple[Result, Decision | None]], since: date
) -> None:
    """9 to 13, from the month the requirement takes effect (42 CFR 435.559(a))."""
    if since < begins():
        lines.blank(CE_NOT_YET, *CE_LINES)
        return
    renewed = [d for r, d in results if d is not None and d.passed and d.application.kind == "magi"]
    if any(d.fti for d in renewed):
        lines.blank(CE_FTI, "9", "10", "11")
    else:
        found = records.concluded(renewed)
        how = [engaged(found[d.id]) for d in renewed]
        for line, way in (("9", "excluded"), ("10", "shown"), ("11", "hardship")):
            lines.put(line, how.count(way))
    if any(
        d is not None and r in ("ineligible", "procedural") and NOT_SHOWN in d.reason_codes
        for r, d in results
    ):
        lines.blank(CE_WHY, "12", "13")
    else:
        for line, result, code in (
            ("12", "ineligible", NOT_MET),
            ("13", "procedural", NOT_ANSWERED),
        ):
            lines.put(
                line,
                sum(d is not None and r == result and code in d.reason_codes for r, d in results),
            )
