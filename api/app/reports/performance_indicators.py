"""CMS Medicaid and CHIP Performance Indicators 5 and 7 to 12 (#332): docs/architecture/reports.md.

Source: the Data Dictionary (effective June 2026) and the Compendium of State Questions and CMS
Answers (2025-09-30); Social Security Act 1902(a)(6), (a)(75); 42 CFR 431.16, 435.562. Indicators 1
to 3 (call centers) and 6 (account transfers) are other systems'.

"Any sub-indicator that cannot be reported always should be left blank and never filled with a
zero value."
"""

import uuid
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.params import ParameterError
from app.reports.figures import Lines, header, middle
from app.reports.reasons import procedural
from app.reports.records import KINDS, Decision, Records, within
from app.rules import REGISTRY, Program
from app.rules.programs.magi.community_engagement import (
    ADULT,
    NOT_SHOWN,
    RESULT,
    magi_community_engagement,
)
from app.rules.programs.snap.certification import add_months
from app.schemas.reports import FormOut
from app.services.parameters import parameter_set
from app.services.ssi_applications import age_on

VERSION = 1
SOURCE = "https://www.medicaid.gov/medicaid/downloads/performance-indicators-datadictionary.pdf"
MEDICAID_KINDS = tuple(kind for kind in KINDS if kind != "snap")
# The dictionary's bands of days from receipt, both ends included. Someone decided on day 30 is
# in 12k: its title says "less than 30 days", its definition "within 30 days".
MAGI_BANDS = {"12f": (0, 0), "12g": (1, 7), "12h": (8, 30), "12i": (31, 45), "12j": (46, None)}
OTHER_BANDS = {"12k": (0, 30), "12l": (31, 60), "12m": (61, 90), "12n": (91, None)}
TITLES = {
    "5a": "Total applications received",
    "5b": "Applications received by Medicaid agency",
    "5c": "Online applications received by Medicaid agency",
    "5d": "Mail applications received by Medicaid agency",
    "5e": "In-person applications received by Medicaid agency",
    "5f": "Phone applications received by Medicaid agency",
    "5g": "Other applications received by Medicaid agency",
    "5h": "Applications received by CHIP agency",
    "5i": "Online applications received by CHIP agency",
    "5j": "Mail applications received by CHIP agency",
    "5k": "In-person applications received by CHIP agency",
    "5l": "Phone applications received by CHIP agency",
    "5m": "Other applications received by CHIP agency",
    "5n": "Applications received by SBM",
    "7a": "Number of renewals up for annual redetermination",
    "7b": "Medicaid MAGI renewals",
    "7c": "Medicaid non-MAGI renewals",
    "7d": "CHIP renewals",
    "7e": "Renewals of unknown type",
    "8a": "Total Medicaid enrollees",
    "8b": "Total MAGI enrollees",
    "8c": "MAGI child enrollees",
    "8d": "MAGI adult enrollees",
    "8e": "Total non-MAGI enrollees",
    "8f": "Non-MAGI child enrollees",
    "8g": "Non-MAGI adult enrollees",
    "8h": "Total CHIP enrollees",
    "9a": "Total Medicaid eligible",
    "9b": "Medicaid MAGI eligibility determinations",
    "9c": "Medicaid non-MAGI eligibility determinations",
    "9d": "Medicaid eligibility determined at application",
    "9e": "Medicaid eligibility at application under MAGI rules",
    "9f": "Medicaid eligibility at application under non-MAGI rules",
    "9g": "Medicaid eligibility determined at annual renewal",
    "9h": "Medicaid eligible via administrative determination",
    "9i": "Medicaid eligible via other method",
    "9j": "Total CHIP eligible",
    "9k": "Determined CHIP eligible at application",
    "9l": "Determined CHIP eligible at annual renewal",
    "9m": "All others determined CHIP eligible",
    "9n": "Eligible at application, a specified excluded individual (community engagement)",
    "9o": "Eligible at application, community engagement shown or a mandatory exception",
    "9p": "Eligible at application, a short-term hardship exception (community engagement)",
    "10a": "Total Medicaid ineligible",
    "10b": "Medicaid determination: ineligibility established",
    "10c": "Medicaid determination: eligibility cannot be established",
    "10d": "Medicaid determination: ineligible at application",
    "10e": "Medicaid determination: ineligible at annual renewal",
    "10f": "Medicaid determination: ineligible via other application type",
    "10g": "Total CHIP ineligible",
    "10h": "CHIP determination: ineligibility established",
    "10i": "CHIP determination: eligibility cannot be established",
    "10j": "CHIP determination: ineligible at application",
    "10k": "CHIP determination: ineligible at annual renewal",
    "10l": "CHIP determination: ineligible via other application type",
    "10m": "Ineligible at application, community engagement requirement not met",
    "10n": "Ineligible at application, procedural reasons (community engagement)",
    "10o": "Ineligible at application, all other reasons",
    "11a": "Number pending at Medicaid agency",
    "11b": "Pending at Medicaid agency type",
    "11c": "Number pending at CHIP agency",
    "11d": "Pending at separate CHIP agency type",
    "12a": "Median processing time: all Medicaid determinations",
    "12b": "Median processing time: MAGI determinations",
    "12c": "Median processing time: non-MAGI determinations",
    "12d": "Median processing time: direct application",
    "12e": "Median processing time: transfer application from FFM",
    "12f": "MAGI determinations: less than 24 hours",
    "12g": "MAGI determinations: 24 hours to 7 days",
    "12h": "MAGI determinations: 8 to 30 days",
    "12i": "MAGI determinations: 31 to 45 days",
    "12j": "MAGI determinations: more than 45 days",
    "12k": "Non-MAGI determinations: less than 30 days",
    "12l": "Non-MAGI determinations: 31 to 60 days",
    "12m": "Non-MAGI determinations: 61 to 90 days",
    "12n": "Non-MAGI determinations: more than 90 days",
    "12o": "Median processing time: separate CHIP agency",
    "12p": "Median processing time, CHIP: direct application",
    "12q": "Median processing time, CHIP: transfer application from FFM",
    "12r": "CHIP applications: less than 24 hours",
    "12s": "CHIP applications: 24 hours to 7 days",
    "12t": "CHIP applications: 8 to 30 days",
    "12u": "CHIP applications: 31 to 45 days",
    "12v": "CHIP applications: more than 45 days",
}
CHIP_INCLUDED, CHIP_NOT_SEPARATE = "chip_included", "chip_not_separate"
OURS_ONLY, MARKETPLACE, CHANNEL = "ours_only", "marketplace", "channel_not_recorded"
NOT_APPROVED, NO_TRANSFERS = "no_administrative_determinations", "no_transfers"
NO_CHIP_AGENCY, OTHERS = "no_chip_agency", "decided_again"
AGES, HOURS, MIXED = "age_not_known", "hours_not_recorded", "applications_and_individuals"
CE_NOT_YET, CE_FTI, CE_WHY = "ce_not_in_effect", "ce_not_readable", "ce_reason_not_recorded"
TEXTS = {
    CHIP_INCLUDED: "Includes anyone whose coverage is funded by CHIP (title XXI): no decision "
    "records how coverage is funded.",
    CHIP_NOT_SEPARATE: "No decision records whether coverage is funded by CHIP (title XXI).",
    OURS_ONLY: "Only applications this system received. Those the state-based marketplace received "
    "are missing.",
    MARKETPLACE: "The state-based marketplace's applications are not in this system.",
    CHANNEL: "How an application that a worker or assister entered arrived is not recorded.",
    NO_CHIP_AGENCY: "Not applicable: there is no separate CHIP agency; CMS asks to leave it blank.",
    NOT_APPROVED: "Not applicable: only for states with CMS's approval for targeted enrollment.",
    NO_TRANSFERS: "Not applicable: a state with its own marketplace gets no transfers from the "
    "federal one.",
    OTHERS: "Determinations made again outside a renewal, such as after a change in circumstances.",
    AGES: "Someone's birth date, or the age until which someone is a child, is not on record or "
    "not reviewed.",
    HOURS: "The day an application was received is recorded, not the hour: decided the same day "
    "counts as less than 24 hours.",
    MIXED: "Applications pending are counted by application, renewals by individual.",
    CE_NOT_YET: "The community engagement requirement is not in effect in this month.",
    CE_FTI: "A decision to count used federal tax information, and a report may not read why.",
    CE_WHY: "Why community engagement was not shown is not recorded: whether the person was found "
    "not to meet it, or did not answer.",
}
CHIP_LINES = ("7d", "8h", *(f"9{x}" for x in "jklm"), *(f"10{x}" for x in "ghijkl"))


def month_of(first: date) -> tuple[date, date]:
    return first, add_months(first, 1) - timedelta(days=1)


def performance_indicators(session: Session, since: date, until: date, as_of: datetime) -> FormOut:
    records = Records(session, as_of)
    lines = Lines(TITLES, TEXTS)
    lines.blank(CHIP_NOT_SEPARATE, *CHIP_LINES)
    _applications(lines, records, since, until)
    _renewals(lines, records, since, until)
    _enrollment(lines, session, records, until)
    counted = _Counted(records, since, until)
    _eligible(lines, counted)
    _ineligible(lines, counted)
    _community_engagement(lines, records, counted, since)
    _pending(lines, records, until)
    _processing_time(lines, records, counted)
    return FormOut(
        **header("performance_indicators", records, since, until),
        edition="Data Dictionary effective June 2026; questions and answers of 2025-09-30",
        source=SOURCE,
        version=VERSION,
        **lines.out(),
    )


def _magi(program: Program) -> bool:
    return program is Program.MAGI_MEDICAID


def _applications(lines: Lines, records: Records, since: date, until: date) -> None:
    """5: applications, not people, when received. Programs asked for together are one
    application."""
    received = {
        a.filing: a.online
        for a in records.applications.values()
        if a.kind in MEDICAID_KINDS and since <= a.filed_on <= until
    }
    lines.put("5a", len(received), OURS_ONLY)
    lines.put("5b", len(received))
    lines.blank(CHANNEL, *(f"5{x}" for x in "defg"))
    lines.put("5c", sum(received.values()), OURS_ONLY)
    lines.blank(NO_CHIP_AGENCY, *(f"5{x}" for x in "hijklm"))
    lines.blank(MARKETPLACE, "5n")


def _renewals(lines: Lines, records: Records, since: date, until: date) -> None:
    """7: individuals whose period ends in the month, whatever was decided, limited benefits
    included."""
    due = [d for d in records.dues if d.kind != "snap" and since <= d.last_day <= until]
    magi = {d.person for d in due if _magi(d.program)}
    other = {d.person for d in due if not _magi(d.program)}
    lines.put("7a", len(magi) + len(other))
    lines.put("7b", len(magi), CHIP_INCLUDED)
    lines.put("7c", len(other))
    lines.put("7e", 0)


def _enrollment(lines: Lines, session: Session, records: Records, last: date) -> None:
    """8: individuals with comprehensive benefits on the last day of the month, each once. The
    Medicare Savings Programs are limited benefits, so they don't count. Someone in a non-MAGI
    group and a MAGI one counts in the first."""
    covered = records.covered(last)
    other = covered[Program.NON_MAGI_MEDICAID]
    magi = covered[Program.MAGI_MEDICAID] - other
    lines.put("8a", len(magi) + len(other), CHIP_INCLUDED)
    lines.put("8b", len(magi), CHIP_INCLUDED)
    lines.put("8e", len(other))
    born = records.born(magi | other)
    try:
        params = parameter_set(session, allow_drafts=get_settings().demo_mode)
        under = int(params.get("magi.coverage.ages", last).number("child_under"))
    except ParameterError:
        lines.blank(AGES, "8c", "8d", "8f", "8g")
        return
    for people, (child, adult), note in (
        (magi, ("8c", "8d"), CHIP_INCLUDED),
        (other, ("8f", "8g"), None),
    ):
        if people - born.keys():
            lines.blank(AGES, child, adult)
            continue
        children = sum(age_on(born[p], last) < under for p in people)
        lines.put(child, children, note)
        lines.put(adult, len(people) - children, note)


class _Counted:
    """The final determinations of the month, each once: at application, at renewal, or other.

    Someone found ineligible under one kind of Medicaid who was found eligible for another in the
    month, or has it on its last day, is not ineligible: "Only individuals found ineligible for all
    Medicaid programs (including a limited benefit program) should be counted" (questions and
    answers on 9 and 10, 17)."""

    def __init__(self, records: Records, since: date, until: date) -> None:
        first = {d.id for d in records.at_application}
        renewal = {d.decision.id for d in records.dues if d.decision is not None}
        made = [
            d
            for d in within(records.final, since, until)
            if d.application.kind in MEDICAID_KINDS
            # A month before the application is part of the decision at application.
            and (d.id in first or d.month >= d.application.filed_on.replace(day=1))
        ]
        passed = {(d.person, d.application.kind) for d in made if d.passed}
        covered = records.covered(until)

        def has_another(d: Decision) -> bool:
            return any(p == d.person and kind != d.application.kind for p, kind in passed) or any(
                d.person in people for program, people in covered.items() if program != d.program
            )

        self.eligible = [d for d in made if d.passed]
        self.ineligible = [d for d in made if not d.passed and not has_another(d)]
        self.first, self.renewal = first, renewal - first

    def at_application(self, made: list[Decision]) -> list[Decision]:
        return [d for d in made if d.id in self.first]

    def at_renewal(self, made: list[Decision]) -> list[Decision]:
        return [d for d in made if d.id in self.renewal]


def _eligible(lines: Lines, counted: _Counted) -> None:
    made = counted.eligible
    first, renewed = counted.at_application(made), counted.at_renewal(made)
    lines.put("9a", len(made), CHIP_INCLUDED)
    lines.put("9b", sum(_magi(d.program) for d in made), CHIP_INCLUDED)
    lines.put("9c", sum(not _magi(d.program) for d in made))
    lines.put("9d", len(first), CHIP_INCLUDED)
    lines.put("9e", sum(_magi(d.program) for d in first), CHIP_INCLUDED)
    lines.put("9f", sum(not _magi(d.program) for d in first))
    lines.put("9g", len(renewed), CHIP_INCLUDED)
    lines.blank(NOT_APPROVED, "9h")
    lines.put("9i", len(made) - len(first) - len(renewed), OTHERS)


def _ineligible(lines: Lines, counted: _Counted) -> None:
    made = counted.ineligible
    first, renewed = counted.at_application(made), counted.at_renewal(made)
    unknown = sum(procedural(d.reason_codes) for d in made)
    lines.put("10a", len(made))
    lines.put("10b", len(made) - unknown)
    lines.put("10c", unknown)
    lines.put("10d", len(first))
    lines.put("10e", len(renewed))
    lines.put("10f", len(made) - len(first) - len(renewed), OTHERS)


def _community_engagement(lines: Lines, records: Records, counted: _Counted, since: date) -> None:
    """9n to 9p and 10m to 10o: determinations at application, from the month the requirement
    takes effect (42 CFR 435.559(a))."""
    begins = REGISTRY.versions(magi_community_engagement.id)[0].effective
    if since < begins:
        lines.blank(CE_NOT_YET, "9n", "9o", "9p", "10m", "10n", "10o")
        return
    eligible = [d for d in counted.at_application(counted.eligible) if _magi(d.program)]
    if any(d.fti for d in eligible):
        lines.blank(CE_FTI, "9n", "9o", "9p")
    else:
        found = records.concluded(eligible)
        how = [_engaged(found[d.id]) for d in eligible]
        for line, way in (("9n", "excluded"), ("9o", "shown"), ("9p", "hardship")):
            lines.put(line, how.count(way))
    denied = counted.at_application(counted.ineligible)
    not_shown = [d for d in denied if NOT_SHOWN in d.reason_codes]
    if not_shown:
        lines.blank(CE_WHY, "10m", "10n")
    else:
        lines.put("10m", 0)
        lines.put("10n", 0)
    lines.put(
        "10o",
        sum(NOT_SHOWN not in d.reason_codes and not procedural(d.reason_codes) for d in denied),
    )


def _engaged(found: dict[str, Any]) -> str | None:
    """How someone placed in the adult group met community engagement: ``excluded``, ``shown``
    (or deemed by a mandatory exception), or ``hardship`` when a month counts only by a short-term
    hardship exception. None for anyone else, and for someone held harmless."""
    if found.get("coverage_group") != ADULT or found.get(RESULT) not in ("excluded", "shown"):
        return None
    if found[RESULT] == "excluded":
        return "excluded"
    for node in _walk(found["trace"]):
        if node["label"].startswith("Month ") and node["outcome"] == "pass":
            ways = {c["label"] for c in node["children"] if c["outcome"] == "pass"}
            if ways == {"hardship_offered"}:
                return "hardship"
    return "shown"


def _walk(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield node
    for child in node["children"]:
        yield from _walk(child)


def _pending(lines: Lines, records: Records, last: date) -> None:
    """11: applications received and not decided, and renewals due and not decided, at the end of
    the month."""
    applications = {a.filing for a in records.waiting(last) if a.kind in MEDICAID_KINDS}
    renewals = {
        (d.person, d.program, d.month)
        for d in records.dues
        if d.kind != "snap"
        and d.last_day <= last
        and (d.decision is None or d.decision.decided_on > last)
        # Covered from then on by a decision on another month: nothing is outstanding.
        and not records.granted_from(d, last)
    }
    lines.put("11a", len(applications) + len(renewals), MIXED)
    lines.put("11b", "A")
    lines.blank(NO_CHIP_AGENCY, "11c", "11d")


def _processing_time(lines: Lines, records: Records, counted: _Counted) -> None:
    """12: calendar days from receipt to the determination at application, for each person, as
    counted in 9d and 10d."""
    made = counted.at_application(counted.eligible + counted.ineligible)
    magi_on: dict[tuple[uuid.UUID, uuid.UUID], date] = {
        (d.application.filing, d.person): d.decided_on
        for d in records.at_application
        if _magi(d.program)
    }

    def days(d: Decision) -> int:
        """From receipt; for a non-MAGI decision after a MAGI one on the same filing, from that
        one (questions and answers on 12, 3)."""
        before = magi_on.get((d.application.filing, d.person))
        if not _magi(d.program) and before is not None and before <= d.decided_on:
            return (d.decided_on - before).days
        return d.days

    magi = [days(d) for d in made if _magi(d.program)]
    other = [days(d) for d in made if not _magi(d.program)]
    lines.put("12a", middle(magi + other))
    lines.put("12b", middle(magi))
    lines.put("12c", middle(other))
    lines.put("12d", middle(magi + other))
    lines.blank(NO_TRANSFERS, "12e")
    for bands, taken in ((MAGI_BANDS, magi), (OTHER_BANDS, other)):
        for line, (low, high) in bands.items():
            n = sum(low <= t and (high is None or t <= high) for t in taken)
            lines.put(line, n, HOURS if line in ("12f", "12g") else None)
    lines.blank(NO_CHIP_AGENCY, *(f"12{x}" for x in "opqrstuv"))
