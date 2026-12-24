"""CMS Medicaid and CHIP Eligibility Processing Data Report, the monthly report (#333):
docs/architecture/reports.md.

Source: the Data Report Specifications, version 5 (June 2026); OMB 0938-1148, CMS-10398 #66;
Social Security Act 1902(a)(6), (a)(75); 42 CFR 435.562. Everything is as of the last day of the
month: "States should not make corrections to reflect work completed after the last day of the
month". The later update of renewals still pending then (section III) is #334's.
"""

import uuid
from collections import defaultdict
from datetime import date, datetime
from typing import Literal

from sqlalchemy.orm import Session

from app.reports.engagement import begins, engaged
from app.reports.figures import Lines, header
from app.reports.reasons import procedural
from app.reports.records import Decision, Due, Records
from app.rules.programs.magi.community_engagement import NOT_ANSWERED, NOT_MET, NOT_SHOWN
from app.schemas.reports import FormOut

VERSION = 2  # 2: metrics 12 and 13 are counted (#364)
SOURCE = "https://www.medicaid.gov/resources-for-states/downloads/ep-data-specs-v5.pdf"
PENDING_DAYS = 90  # the form's own: hearings "pending more than 90 days", expedited ones too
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
UNWINDING, INITIATED, NOT_STARTED = (
    "no_unwinding_applications",
    "initiation_not_recorded",
    "not_started",
)
ACTION = "final_action_not_recorded"
CE_NOT_YET, CE_FTI, CE_WHY = "ce_not_in_effect", "ce_not_readable", "ce_reason_not_recorded"
TEXTS = {
    UNWINDING: "Not applicable: only for applications received from March 1, 2020 until the "
    "State's unwinding period began.",
    INITIATED: "When the agency first began a renewal is not recorded, only its decisions and "
    "notices.",
    NOT_STARTED: "Includes renewals nobody has started, which this metric leaves out: that a "
    "renewal was begun is not recorded.",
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


def eligibility_processing(session: Session, since: date, until: date, as_of: datetime) -> FormOut:
    records = Records(session, as_of)
    lines = Lines(TITLES, TEXTS)
    lines.blank(UNWINDING, "1", "2", "3")
    lines.blank(INITIATED, "4", "6", "7")
    results = _results(records, since, until)
    count = {name: sum(r == name for r, _ in results) for name in ORDER}
    lines.put("5", len(results))
    lines.put("5a", count["ex_parte"] + count["form"])
    lines.put("5a(1)", count["ex_parte"])
    lines.put("5a(2)", count["form"])
    lines.put("5b", count["ineligible"])
    lines.put("5c", count["procedural"])
    lines.put("5d", count["pending"], NOT_STARTED)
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
        **header("eligibility_processing", records, since, until),
        edition="Data Report Specifications, version 5 (June 2026)",
        source=SOURCE,
        version=VERSION,
        **lines.out(),
    )


def _results(records: Records, since: date, until: date) -> list[tuple[Result, Decision | None]]:
    """What became of each beneficiary's renewal by the end of the month it was due in, and the
    decision that says so."""
    people: dict[uuid.UUID, list[tuple[Result, Decision | None]]] = defaultdict(list)
    for due in records.dues:
        if due.kind != "snap" and since <= due.last_day <= until:
            people[due.person].append(_result(records, due, until))
    return [min(each, key=lambda r: ORDER.index(r[0])) for each in people.values()]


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
    ended = ends is not None and ends[0] <= last and ends[1] <= due.month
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
