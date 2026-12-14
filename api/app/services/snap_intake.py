"""Whom the SNAP intake form asks (#125): docs/architecture/snap-intake-form.md."""

from datetime import date

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.params import ParameterError
from app.schemas.snap_application_v2 import AgeRange, SnapIntakeAges
from app.services.parameters import parameter_set


def intake_ages(session: Session, applied: date) -> SnapIntakeAges | None:
    """The ages of the SNAP rules in force in the month of application, or ``None`` when one can't
    be used: there is none yet, or nobody has reviewed it. Then the form asks everyone, because an
    answer too many does no harm and one too few leaves a question open."""
    params = parameter_set(session, allow_drafts=get_settings().demo_mode)
    month = applied.replace(day=1)

    def age(parameter_id: str, key: str) -> int:
        return int(params.get(parameter_id, month).number(key))

    student, limit = "snap.student.limits", "snap.abawd.limits"
    try:
        return SnapIntakeAges(
            student=AgeRange(start=age(student, "exempt_under"), under=age(student, "exempt_from")),
            time_limit=AgeRange(
                start=age(limit, "subject_from"), under=age(limit, "subject_under")
            ),
            no_time_limit_with_child_under=age(limit, "child_under"),
            child_care=AgeRange(
                start=age(student, "dependent_under"),
                under=age(student, "dependent_without_care_under"),
            ),
            student_earnings_under=age("snap.child_earnings", "excluded_under"),
            elderly_from=age("snap.household.ages", "elderly_from"),
        )
    except ParameterError:
        return None
