"""SNAP recertification (7 CFR 273.14; 218-RICR-20-00-1 section 1.7; #45): an application filed
before the household's certification period ends is decided for the month after that period,
which is not an initial month, and the new period starts then.
docs/architecture/snap-recertification.md
"""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select

from app.models.determinations import Determination, EligibilitySegment
from app.services.cases import CaseService
from tests.test_snap_changes import _refused
from tests.test_snap_determinations import (
    URL,
    Body,
    Family,
    _again,
    _prove_income,
    family,
    registered,
    reviewed,
)
from tests.test_snap_notice_api import _notice, _section

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

AGAIN = date(2026, 12, 2)  # Ana applies again while certified until October 31, 2027
ENDS = date(2027, 10, 31)
NEW = date(2027, 11, 1)


def _recertifying(family: Family) -> str:
    """The household is approved from November 2026, then applies again on December 2."""
    first = family.file().complete().determine()
    assert (first["outcome"], first["values"]["certification_end"]) == ("pass", ENDS.isoformat())
    _again(family, AGAIN)
    _prove_income(family, AGAIN)
    return str(first["application_id"])


def _segments(family: Family) -> set[tuple[str, date, date | None]]:
    """Ana's eligibility as recorded now: by which application, from when, until when."""
    people = CaseService(family.session).people.records_of(family.ids["ana"])
    rows = family.session.execute(
        select(Determination.application_id, EligibilitySegment.period)
        .join(Determination, Determination.id == EligibilitySegment.determination_id)
        .where(
            EligibilitySegment.person_id.in_(people),
            func.upper_inf(EligibilitySegment.recorded_period),
        )
    )
    found = {(str(app), period.lower, period.upper) for app, period in rows}
    family.session.commit()
    return found


def test_a_recertification_is_decided_for_the_month_after_the_period_in_full(
    family: Family,
) -> None:
    """RICR 1.7(A)(1)(b)(2): filed before the period ends and eligible for the first month after
    it, that month is not an initial month, so it is not prorated. RICR 1.7(B): it is decided on
    the circumstances expected then, and the new period starts with it."""
    first = _recertifying(family)
    shown = family.determine()
    assert shown["outcome"] == "pass"
    assert shown["dates"]["benefit_month"] == NEW.isoformat()
    values = shown["values"]
    assert (values["certification_start"], values["certification_end"]) == (
        NEW.isoformat(),
        "2028-10-31",
    )
    assert "initial_month_allotment" not in values  # not an initial month: nothing prorated
    assert "expedited" not in values  # 273.14(f)
    # The first period is kept as it was; the new one starts when it ends, with no gap.
    found = _segments(family)
    assert any(app == first and upper == NEW for app, _, upper in found)
    assert (family.application, NEW, date(2028, 11, 1)) in found
    case = CaseService(family.session).of_application(
        uuid.UUID(family.application), family.ids["ana"]
    )
    assert case is not None and case.renewal_due_date == date(2028, 10, 31)


def test_a_month_before_the_new_period_is_not_for_a_recertification(family: Family) -> None:
    """The months before it are the period it renews: decided on the application before."""
    _recertifying(family)
    assert _refused(family, date(2026, 12, 1)) == "before_new_period"
    assert _refused(family, date(2027, 10, 1)) == "before_new_period"


def test_its_notice_says_the_benefits_go_on_without_a_break(family: Family) -> None:
    """273.14(d)(2): approved by the end of the period, the household takes part the month
    after. No word of a prorated first month."""
    _recertifying(family)
    shown = family.determine()
    out = _notice(family, shown)
    decision = _section(out, "decision")[0]["text"]
    assert "approved your household again" in decision
    assert "December 2, 2026" in decision and "October 31, 2027" in decision
    benefits = _section(out, "benefits")
    lines = [line["label"] for passage in benefits for line in passage["lines"]]
    assert lines == ["Each month from November 2027 to October 2028"]
    assert not any("applied on" in passage["text"] for passage in benefits)  # nothing prorated


def test_an_application_filed_after_the_period_is_an_application_of_its_own(
    family: Family,
) -> None:
    """RICR 1.7(A)(2): no grace period. Someone else's period is no recertification either."""
    family.file().complete().determine()
    family.file(application_date=AGAIN.isoformat())  # records of other people: not recognized
    response = family.api.post(f"{URL}/{family.application}/determine", headers=family.worker)
    shown: Body = response.json()
    assert shown["dates"]["benefit_month"] == "2026-12-01"
