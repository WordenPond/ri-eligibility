"""FNS-366B, Program Activity Statement: the certification lines, 3 to 6b (#332).
docs/architecture/reports.md.

Source: the form (10/22) and its instructions (08/25/2022); 7 CFR 272.2(a)(2). An application
counts once, in the quarter of its first approval or denial. Line 7 (hearings) is #333's; lines 8
to 10 are other systems'.
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.params import ParameterError, ParameterSet
from app.reports.figures import Lines, header
from app.reports.reasons import procedural
from app.reports.records import Decision, Records, within
from app.rules.programs.snap.certification import add_months
from app.schemas.reports import FormOut
from app.services.parameters import parameter_set

VERSION = 1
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
}
NO_STANDARD, ONLY_INELIGIBLE = "no_standard", "only_ineligible"
NOT_ISSUED, NO_LATE_RECERTIFICATION = "issuance_not_recorded", "no_late_recertification"
TEXTS = {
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
    expedited = [
        d
        for d in initial
        if d.passed and records.concluded([d]).get(d.id, {}).get("expedited") is True
    ]
    lines = Lines(TITLES, TEXTS)
    first = _row(lines, "3", initial, lambda d: _decide_by(params, d))
    second = _row(lines, "4", renewals, lambda d: _recertify_by(params, d))
    for column in COLUMNS:
        one, other = first[column], second[column]
        if one is None or other is None:
            lines.blank(NO_STANDARD, f"5({column})")
        else:
            lines.put(f"5({column})", one + other, ONLY_INELIGIBLE if column in "bc" else None)
    lines.put("6a(a)", len(expedited), NOT_ISSUED)
    _overdue(lines, "6a", expedited, lambda d: _expedite_by(params, d))
    for column in ("a", *BANDS):
        lines.put(f"6b({column})", 0, NO_LATE_RECERTIFICATION)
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


def _decide_by(params: ParameterSet, d: Decision) -> date:
    """30 days from filing (7 CFR 273.2(g)(1)), expedited or not: line 6a has its own standard,
    and each line is "determined independent of the other line item entries"."""
    filed = d.application.filed_on
    days = params.get("snap.application.days", filed).number("decide_within")
    return filed + timedelta(days=int(days))


def _expedite_by(params: ParameterSet, d: Decision) -> date:
    """The seventh calendar day after filing (7 CFR 273.2(i)(3)(i))."""
    filed = d.application.filed_on
    return filed + timedelta(days=int(params.get("snap.expedited.days", filed).number()))


def _recertify_by(params: ParameterSet, d: Decision) -> date:
    """The end of the certification period, for a household that applied by the 15th of its last
    month (7 CFR 273.14(c)(2), (d)(2)); 30 days from filing for one that applied later in it
    (273.14(e)(1))."""
    assert d.recertifies is not None  # noqa: S101 (only recertifications are asked)
    filed, end = d.application.filed_on, d.recertifies
    by = int(params.get("snap.certification.deadlines", filed).number("apply_again_by_day"))
    return end if filed <= end.replace(day=by) else _decide_by(params, d)
