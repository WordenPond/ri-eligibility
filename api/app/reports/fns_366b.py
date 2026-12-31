"""FNS-366B, Program Activity Statement: certification, lines 3 to 6b (#332), and fair hearings,
line 7 (#333).
docs/architecture/reports.md.

Source: the form (10/22) and its instructions (08/25/2022); 7 CFR 272.2(a)(2). An application
counts once, in the quarter of its first approval or denial. Lines 8 to 10 are other systems'.
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.hearings import HearingOutcome
from app.params import ParameterError, ParameterSet
from app.reports import limits
from app.reports.figures import Lines, header
from app.reports.reasons import procedural
from app.reports.records import Concluded, Decision, Records, within
from app.rules.programs.snap.certification import add_months
from app.schemas.reports import FormOut
from app.services.parameters import parameter_set

VERSION = 2  # 2: 7(e) follows a postponement, and 7(f) counts no-shows (#367)
SOURCE = "https://www.fna.usda.gov/form/fns-366B"
# The form's own bands of days past the standard.
BANDS = {"d": (1, 30), "e": (31, 60), "f": (61, 90), "g": (91, None)}
ROWS = {
    "3": "Initial applications",
    "4": "Recertifications",
    "5": "Total",
    "6a": "Expedited service, initial applications",
    "6b": "Expedited service, recertifications",
}
COLUMNS = {
    "a": "approvals",
    "b": "denials",
    "c": "total approved and denied",
    "d": "approved overdue by 1-30 days",
    "e": "approved overdue by 31-60 days",
    "f": "approved overdue by 61-90 days",
    "g": "approved overdue by 91 days or more",
}
TITLES = {
    f"{row}({column})": f"{ROWS[row]}: {COLUMNS[column]}"
    for row in ROWS
    for column in (COLUMNS if row in ("3", "4", "5") else ("a", *BANDS))
} | {
    "7(a)": "Fair hearings: requested",
    "7(b)": "Fair hearings: held",
    "7(c)": "Fair hearings: decisions upheld",
    "7(d)": "Fair hearings: decisions reversed",
    "7(e)": "Fair hearings: decisions overdue",
    "7(f)": "Fair hearings: withdrawn requests",
}
ENDED = (HearingOutcome.WITHDRAWN, HearingOutcome.NO_SHOW)
NO_STANDARD, ONLY_INELIGIBLE = "no_standard", "only_ineligible"
NOT_ISSUED, NO_LATE_RECERTIFICATION = "issuance_not_recorded", "no_late_recertification"
HELD, MODIFIED, NO_SHOWS, POSTPONED = "held", "modified", "no_shows", "postponed"
TEXTS = {
    HELD: "Hearings with a decision on the merits, on the day last scheduled, or the day decided "
    "when none was recorded. An adjustment conference is no hearing.",
    MODIFIED: "The form has no line for a decision that only modified the agency's action: it is "
    "in 7(b), and in neither 7(c) nor 7(d).",
    NO_SHOWS: "Requests withdrawn, and those dismissed because the household did not appear, as "
    "the instructions say. Before no-shows were recorded apart, one could be recorded as dismissed "
    "only, and is not here.",
    POSTPONED: "The limit is extended by as many days as the household had the hearing postponed "
    "(7 CFR 273.15(c)(4)). Withdrawn requests and no-shows are in 7(f) only.",
    NO_STANDARD: "The time limit to compare with is not on record for the day of an application, "
    "or no person has reviewed it.",
    ONLY_INELIGIBLE: "As the instructions say, only denials due to ineligibility. Denials only for "
    "proof not given or an interview missed are left out.",
    NOT_ISSUED: "Applications approved with expedited service. Whether the benefits were received "
    "is not recorded: this system issues none.",
    NO_LATE_RECERTIFICATION: "In Rhode Island an application filed after the certification period "
    "ended is a new initial application (218-RICR-20-00-1 section 1.7(A)(2)), so it is in line 6a.",
}


def quarter(fiscal_year: int, number: int) -> tuple[date, date]:
    """The first and last day of a quarter of a federal fiscal year, which begins on October 1 of
    the year before."""
    first = add_months(date(fiscal_year - 1, 10, 1), 3 * (number - 1))
    return first, add_months(first, 3) - timedelta(days=1)


def fns_366b(session: Session, since: date, until: date, as_of: datetime) -> FormOut:
    records = Records(session, as_of)
    params = parameter_set(session, allow_drafts=get_settings().demo_mode)
    made = [d for d in within(records.at_application, since, until) if d.application.kind == "snap"]
    initial = [d for d in made if d.recertifies is None]
    renewals = [d for d in made if d.recertifies is not None]
    said = records.concluded(d for d in initial if d.passed)
    expedited = [d for d in initial if said.get(d.id, Concluded()).get("expedited") is True]
    lines = Lines(TITLES, TEXTS)
    first = _row(
        lines, "3", initial, lambda d: limits.snap_decision(params, d.application.filed_on)
    )
    second = _row(
        lines,
        "4",
        renewals,
        lambda d: limits.snap_recertification(
            params, d.application.filed_on, d.recertifies or d.application.filed_on
        ),
    )
    for column in COLUMNS:
        one, other = first[column], second[column]
        if one is None or other is None:
            lines.blank(NO_STANDARD, f"5({column})")
        else:
            lines.put(f"5({column})", one + other, ONLY_INELIGIBLE if column in "bc" else None)
    lines.put("6a(a)", len(expedited), NOT_ISSUED)
    _overdue(
        lines, "6a", expedited, lambda d: limits.snap_expedited(params, d.application.filed_on)
    )
    for column in ("a", *BANDS):
        lines.put(f"6b({column})", 0, NO_LATE_RECERTIFICATION)
    _hearings(lines, records, params, since, until)
    return FormOut(
        **header("fns_366b", records, since, until),
        edition="FNS-366B (10/22), instructions of 08/25/2022",
        source=SOURCE,
        version=VERSION,
        **lines.out(),
    )


def _row(
    lines: Lines, row: str, made: list[Decision], due: Callable[[Decision], date]
) -> dict[str, int | None]:
    approved = [d for d in made if d.passed]
    denied = [d for d in made if not d.passed and not procedural(d.reason_codes)]
    lines.put(f"{row}(a)", len(approved))
    lines.put(f"{row}(b)", len(denied), ONLY_INELIGIBLE)
    lines.put(f"{row}(c)", len(approved) + len(denied), ONLY_INELIGIBLE)
    counts: dict[str, int | None] = {
        "a": len(approved),
        "b": len(denied),
        "c": len(approved) + len(denied),
    }
    return counts | _overdue(lines, row, approved, due)


def _overdue(
    lines: Lines, row: str, approved: list[Decision], due: Callable[[Decision], date]
) -> dict[str, int | None]:
    """The bands of days past the standard. All blank when one application's standard isn't on
    record: a band never leaves one out without saying so."""
    try:
        late = [(d.decided_on - due(d)).days for d in approved]
    except ParameterError:
        lines.blank(NO_STANDARD, *(f"{row}({band})" for band in BANDS))
        return dict.fromkeys(BANDS)
    counts: dict[str, int | None] = {}
    for band, (low, high) in BANDS.items():
        n = sum(low <= days and (high is None or days <= high) for days in late)
        counts[band] = n
        lines.put(f"{row}({band})", n)
    return counts


def _hearings(
    lines: Lines, records: Records, params: ParameterSet, since: date, until: date
) -> None:
    """7: fair hearings on SNAP decisions. Upheld and reversed are of those held in the quarter;
    overdue, of the decisions made in it."""
    ours = [h for h in records.hearings if h.kind == "snap"]
    held = [h for h in ours if h.held_on is not None and since <= h.held_on <= until]
    decided = [h for h in ours if h.decided_on is not None and since <= h.decided_on <= until]
    lines.put("7(a)", sum(since <= h.requested_on <= until for h in ours))
    lines.put("7(b)", len(held), HELD)
    lines.put("7(c)", sum(h.outcome is HearingOutcome.UPHELD for h in held))
    lines.put("7(d)", sum(h.outcome is HearingOutcome.REVERSED for h in held), MODIFIED)
    withdrawn = [h for h in decided if h.outcome in ENDED]
    lines.put("7(f)", len(withdrawn), NO_SHOWS)
    try:
        late = sum(
            h.decided_on > limits.snap_postponed(params, h.counts_from, h.delays)
            for h in decided
            if h.decided_on is not None and h.outcome not in ENDED
        )
    except ParameterError:
        lines.blank(NO_STANDARD, "7(e)")
    else:
        lines.put("7(e)", late, POSTPONED)
