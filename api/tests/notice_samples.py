"""Sample SNAP notices (#114): whole notices as people would read them, in each language.

They are for whoever reviews the wording, and ``test_notices.py`` checks that notices still
read exactly like them. After changing a notice on purpose, run
``python -m tests.notice_samples`` in the API container and read what it changed.
"""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from app.models.determinations import Determination
from app.models.restoration import RestorationRecord
from app.notices import Language, in_force, versions
from app.notices.medicaid import MedicaidNotice
from app.notices.snap import Change, Contacts, SnapNotice, decided_on
from app.notices.snap_expiration import SnapExpirationNotice
from app.notices.snap_missed_interview import SnapMissedInterviewNotice
from app.notices.snap_nac import NacContacts, SnapNacNotice
from app.notices.snap_reminder import SnapReminderNotice
from app.notices.snap_restoration import RestorationContacts, SnapRestorationNotice
from app.params import ParameterSet
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.abd.ead_application import EadApplicationFacts, ead_application
from app.rules.programs.ltss.eligibility import LtssApplicationFacts, ltss_application
from app.rules.programs.magi.application import MagiApplicationFacts, magi_application
from app.rules.programs.msp.application import MspApplicationFacts, msp_application
from app.rules.programs.snap.eligibility import SnapEligibilityFacts, snap_eligibility
from app.schemas.notice import NoticeOut
from app.schemas.snap_nac import NacNoticeOut
from app.schemas.snap_restoration import RestorationNoticeOut
from tests.figures import draft_figures, reviewed_figures
from tests.test_snap_eligibility import (
    OUT_OF_MONTHS,
    RESIDENT,
    STUDENT,
    VERIFIED,
    Raw,
    _case,
    _income,
    _owned,
    _person,
    _relation,
    _rent,
)

FOLDER = Path(__file__).resolve().parent / "fixtures/notices"
PARAMS = ParameterSet(reviewed_figures())
WORDING = versions("snap")
MEDICAID_WORDING = versions("medicaid")
CONTACTS = Contacts(
    "401-555-0100",
    "Example Legal Aid (fictional)",
    "401-555-0101",
    "1 Example Way, Providence, RI 02900 (fictional)",
)
RESTORATION_CONTACTS = RestorationContacts("401-555-0100")
NAC_CONTACTS = NacContacts("401-555-0100")


def bill(type: str, amount: object, number: int, **kw: Any) -> Raw:
    """A bill with a record of its own, so that the notice can say which one it is."""
    fact_id = str(uuid.UUID(int=number))
    return _rent(amount, type=type, fact_id=fact_id) | {"for_person": "ana"} | kw


def decided(
    facts: Raw,
    applied: date,
    at: datetime,
    params: ParameterSet = PARAMS,
    month: date | None = None,
) -> Determination:
    """The determination of these facts, made ``at`` this moment (and never stored), for the
    month of application or ``month``."""
    month = month or applied.replace(day=1)
    dates = EvaluationDates(application_date=applied, benefit_month=month)
    subject = SnapEligibilityFacts.model_validate(facts)
    trace = Evaluator(params, dates).evaluate(snap_eligibility, subject)
    return Determination(
        id=uuid.UUID(int=1),
        application_id=uuid.UUID(int=2),
        dates={
            "application_date": applied.isoformat(),
            "benefit_month": month.isoformat(),
        },
        input_snapshot=subject.model_dump(mode="json"),
        outcome=trace.outcome,
        reason_codes=trace.reason_codes(),
        trace=trace.to_dict(),
        draft_parameters=sorted(params.drafts_used),
        created_at=at,
    )


def notice(row: Determination, language: Language, change: Change | None = None) -> NoticeOut:
    names = {p["id"]: f"{p['id'].title()} Synthetic" for p in row.input_snapshot["people"]}
    wording = in_force(WORDING, decided_on(row))
    return SnapNotice(row, names, PARAMS, wording, language, change).out(CONTACTS)


def restoration(
    reason: str,
    *,
    actual: str,
    correct: str,
    restorable: bool,
    lookback_months: int = 12,
    demo: bool = False,
) -> RestorationRecord:
    """A restoration check of November 2026 (and never stored)."""
    restored = str(Decimal(correct) - Decimal(actual)) if restorable else "0"
    return RestorationRecord(
        id=uuid.UUID(int=3),
        application_id=uuid.UUID(int=2),
        person_id=uuid.UUID(int=4),
        benefit_month=date(2026, 11, 1),
        original_determination_id=uuid.UUID(int=1),
        correct_determination_id=uuid.UUID(int=5),
        actual_amount=Decimal(actual),
        correct_amount=Decimal(correct),
        restorable=restorable,
        restored_amount=Decimal(restored),
        reason=reason,
        counted_from=date(2027, 1, 5),
        lookback_months=lookback_months,
        demo=demo,
        created_at=datetime(2027, 1, 5, 15, tzinfo=UTC),
    )


def restoration_notice(row: RestorationRecord, language: Language) -> RestorationNoticeOut:
    wording = in_force(WORDING, row.created_at.date())
    written = SnapRestorationNotice(
        row, wording.month(language, row.benefit_month), "Ana Synthetic", wording, language
    )
    return RestorationNoticeOut(
        restoration_id=row.id,
        application_id=row.application_id,
        language=language,
        wording_version=wording.version,
        draft=wording.draft,
        demo=row.demo,
        dated=row.created_at.date(),
        addressee="Ana Synthetic",
        title=written.title(),
        disclaimers=written.disclaimers(),
        sections=written.sections(),
        contacts=written.contacts(RESTORATION_CONTACTS),
    )


NAC_DATED = date(2027, 1, 5)


def nac_notice(match: dict[str, Any], language: Language) -> NacNoticeOut:
    """The notice of match results about Ben, given on January 5, 2027 (#37)."""
    wording = in_force(WORDING, NAC_DATED)
    due = date(2027, 1, 15)
    written = SnapNacNotice(match, "Ben Synthetic", due, wording, language)
    return NacNoticeOut(
        application_id=uuid.UUID(int=2),
        person_id=uuid.UUID(int=4),
        match_id=match["match_id"],
        language=language,
        wording_version=wording.version,
        draft=wording.draft,
        given=True,
        dated=NAC_DATED,
        respond_by=due,
        addressee="Ana Synthetic",
        title=written.title(),
        disclaimers=written.disclaimers(),
        sections=written.sections(),
        contacts=written.contacts(NAC_CONTACTS),
    )


def _nac_match(*months: str) -> dict[str, Any]:
    return {"match_id": "m-1", "state": "ZZ", "months": list(months), "vulnerable": False}


def _restoration_restored() -> RestorationRecord:
    return restoration("agency_error", actual="668", correct="712", restorable=True)


def _restoration_not_restored() -> RestorationRecord:
    return restoration("household_fault", actual="668", correct="712", restorable=False)


def _restoration_late_action() -> RestorationRecord:
    return restoration("late_on_reported_change", actual="668", correct="712", restorable=True)


def _restoration_disqualification_reversed() -> RestorationRecord:
    return restoration("reversed_disqualification", actual="300", correct="668", restorable=True)


def _restoration_outside_lookback() -> RestorationRecord:
    return restoration(
        "outside_lookback", actual="668", correct="712", restorable=False, lookback_months=12
    )


def _family_approved() -> Determination:
    """Filed after the 15th and decided the month after. One parent has until the end of the
    second month to get a Social Security number, the other is barred for two reasons, and a
    third adult and a bill are left out until they are verified. Sam buys food separately."""
    resident = {"status": "lawful_permanent_resident", "granted_on": "2010-01-15"}
    facts = _case(
        _person("ana", birth_date="1960-02-01", ssn="good_cause"),
        _person(
            "ben",
            birth_date="1962-01-01",
            status={"status": "undocumented"},
            disqualifications=["work_requirement"],
        ),
        _person("kim", birth_date="2015-01-01"),
        _person("lee", status=resident | {"verification": "unverified"}),
        {"id": "sam", "birth_date": None, "status": None},
        relationships=[_relation("spouse", "ana", "ben"), _relation("parent", "ana", "kim")],
        purchase_and_prepare_together=[["ana", "ben", "kim", "lee"]],
        income=[_income("ana", "wages", 900), _income("ben", "wages", 400)],
        expenses=[
            _rent(1100),
            bill("dependent_care", 120, 1, **VERIFIED),
            bill("child_support_paid", 80, 2, **VERIFIED),
            bill("medical", 250, 3, verification="unverified"),
        ],
        energy_assistance={"received": False} | VERIFIED,
        leave_out_unverified=True,
    )
    return decided(facts, date(2026, 11, 20), datetime(2026, 12, 14, 2, tzinfo=UTC))


def _recertified() -> Determination:
    """A family of three certified through October 31, 2027 applies again on October 8 (#45):
    approved from November, in full, for another twelve months."""
    facts = _household_of_three(wages=1500) | {"recertifies": "2027-10-31"}
    at = datetime(2027, 10, 20, 15, tzinfo=UTC)
    return decided(facts, date(2027, 10, 8), at, month=date(2027, 11, 1))


NO_WORK_EXEMPTION = {
    "unfit": False,
    "complying_with_ri_works": False,
    "cares_for_incapacitated": False,
    "unemployment_claim": False,
    "other_exemption": False,
    "weekly_hours": 0,
}


def parent_without_work(*others: Raw, income: list[Raw] | None = None, **work: Any) -> Raw:
    """Leo, who has no work and no reason not to register for it unless ``work`` gives one, and
    his daughter Mia, 10: she excepts him from the time limit, but not from registering for
    work. With ``others`` in the household too, and ``income``. Applying again before a period
    that ends October 31, 2027."""
    return _case(
        _person("leo", work=NO_WORK_EXEMPTION | work | VERIFIED),
        _person("mia", birth_date="2017-03-14"),
        *others,
        relationships=[_relation("parent", "leo", "mia")],
        income=income or [],
        expenses=[_rent(700, paid_by="leo")],
        energy_assistance={"received": False} | VERIFIED,
    ) | {"recertifies": "2027-10-31"}


def recertified_on(facts: Raw) -> Determination:
    """Applied again on October 8, 2027 and decided for November on the 20th."""
    at = datetime(2027, 10, 20, 15, tzinfo=UTC)
    return decided(facts, date(2027, 10, 8), at, month=date(2027, 11, 1))


def _recertified_without_work() -> Determination:
    """Leo and his daughter apply again before their period ends: their approval tells Leo of
    the employment and training services there are (7 CFR 273.14(b)(5); #45)."""
    return recertified_on(parent_without_work())


def _recertified_late(ends: date, proved: date) -> Determination:
    """The same family applied again on the 8th of the last month of its period, ``ends``, and
    was asked in writing the next day for proof of its wages, due 15 days later. The proof came
    on ``proved``, after the period ended: the new period's first month is paid from that day
    (7 CFR 273.14(e)(2); RICR 1.7(D)(3)(c); #45)."""
    asked = ends.replace(day=9)
    late = {
        "fact": "income",
        "person": _person("ana")["id"],
        "fact_id": None,
        "asked_on": asked.isoformat(),
        "due_on": (asked + timedelta(days=15)).isoformat(),
        "given_on": proved.isoformat(),
        "missed_on": None,
    }
    facts = _household_of_three(wages=1500) | {
        "recertifies": ends.isoformat(),
        "late_after_period": [late],
    }
    at = datetime.combine(proved + timedelta(days=2), datetime.min.time(), UTC)
    first = ends + timedelta(days=1)
    return decided(facts, ends.replace(day=8), at + timedelta(hours=15), month=first)


def _filed_late_untold() -> Determination:
    """The family of three's period ended on October 31, 2027 without its notice of expiration.
    It applies again on November 12: a new application, but paid for all of November, back to
    the day its new period should have begun (7 CFR 273.14(e)(3); RICR 1.7(D)(3)(d); #45)."""
    facts = _household_of_three(wages=1500) | {"restored_from": "2027-11-01"}
    return decided(facts, date(2027, 11, 12), datetime(2027, 11, 20, 15, tzinfo=UTC))


def _filed_late_untold_earlier() -> Determination:
    """The period ended on January 31, 2028 without its notice of expiration, and the household
    applies again on March 2, within the 30 days: March is paid in full, and February, a month
    before the month of application, is owed as restored benefits (273.14(e)(3); #45)."""
    facts = _household_of_three(wages=1500) | {"restored_from": "2028-02-01"}
    return decided(facts, date(2028, 3, 2), datetime(2028, 3, 9, 15, tzinfo=UTC))


Expiring = tuple[Determination, date, date]  # the decision, the end of its period, the day told


def _expiring_family() -> Expiring:
    """The family of three approved from November 2026 is told on September 1, 2027 that its
    certification period ends October 31 (#45)."""
    approved = decided(
        _household_of_three(wages=1500), date(2026, 11, 4), datetime(2026, 11, 20, 15, tzinfo=UTC)
    )
    return approved, date(2027, 10, 31), date(2027, 9, 1)


def _expiring_esap() -> Expiring:
    """The older couple, approved for 36 months from December 2026 in the Elderly Simplified
    Application Project, get the combined notice of expiration and renewal form on October 1,
    2029, sixty days before their period ends on November 30 (RICR 1.24.9(A); #45)."""
    return _couple_approved(), date(2029, 11, 30), date(2029, 10, 1)


def expiration_notice(sample: Expiring, language: Language) -> NoticeOut:
    row, end, dated = sample
    names = {p["id"]: f"{p['id'].title()} Synthetic" for p in row.input_snapshot["people"]}
    wording = in_force(WORDING, dated)
    written = SnapExpirationNotice(
        row, names, PARAMS, wording, language, end=end, dated=dated, address=CONTACTS.office_address
    )
    return written.out(CONTACTS)


def _couple_approved() -> Determination:
    """An older couple, one of whom cannot take part. They applied so late in the month that
    nothing is paid for it. They are approved for 36 months, in which they report changes."""
    facts = _case(
        _person("ruth", birth_date="1950-01-15"),
        _person("omar", birth_date="1948-03-02", status={"status": "undocumented"}),
        relationships=[_relation("spouse", "ruth", "omar")],
        income=[_income("ruth", "social_security", 1100)],
        expenses=[bill("medical", 60, 1, paid_by="ruth", for_person="ruth", **VERIFIED)],
        energy_assistance={"received": False} | VERIFIED,
    )
    return decided(facts, date(2026, 12, 28), datetime(2027, 1, 5, 15, tzinfo=UTC))


def _status_not_given() -> Determination:
    """A mother and child. The household chose not to give the father's status, which it does
    not have to: he can't take part, and a share of his wages counts (#126)."""
    facts = _case(
        _person("ana"),
        _person("omar", status=None, status_declined={}, ssn=None, disqualifications=None),
        _person("kim", birth_date="2018-03-03"),
        relationships=[
            _relation("spouse", "ana", "omar"),
            _relation("parent", "ana", "kim"),
            _relation("parent", "omar", "kim"),
        ],
        income=[_income("omar", "wages", 1800)],
        expenses=[_rent(900)],
        energy_assistance={"received": False} | VERIFIED,
    )
    return decided(facts, date(2026, 12, 1), datetime(2026, 12, 9, 15, tzinfo=UTC))


def _in_another_household() -> Determination:
    """A mother and child, and her brother, who moved in and still gets SNAP in the household he
    left: he can't take part with them this month, and nothing of his counts (#182)."""
    facts = _case(
        _person("ana"),
        _person("kim", birth_date="2018-03-03"),
        _person("leo", takes_part_elsewhere=True, ssn=None, disqualifications=None),
        relationships=[_relation("parent", "ana", "kim")],
        income=[_income("ana", "wages", 1400), _income("leo", "wages", 900)],
        expenses=[_rent(900)],
        energy_assistance={"received": False} | VERIFIED,
    )
    return decided(facts, date(2026, 12, 1), datetime(2026, 12, 9, 15, tzinfo=UTC))


def _homeless() -> Determination:
    """Someone without a home who pays a little for a place to sleep: the homeless shelter
    deduction comes off the income (#152)."""
    facts = _case(
        _person("ana", living_arrangement="homeless"),
        income=[_income("ana", "unemployment", 600)],
        expenses=[_rent(60, **VERIFIED)],
    )
    return decided(facts, date(2026, 12, 1), datetime(2026, 12, 9, 15, tzinfo=UTC))


def _before_proof(applied: date, *people: Raw, **kw: Any) -> Determination:
    """Nearly no money, and only the identity is verified so far."""
    facts = _case(
        *people,
        income=[_income("ana", "wages", 100, verification="unverified")],
        resources=[_owned("cash", 40, verification="unverified", fact_id=str(uuid.UUID(int=9)))],
        identity=VERIFIED,
        **kw,
    )
    return decided(facts, applied, datetime(2026, 11, applied.day + 2, 15, tzinfo=UTC))


def _one_month_before_proof() -> Determination:
    """Someone alone who applied early in the month, and has not given a number yet."""
    return _before_proof(date(2026, 11, 9), _person("ana", ssn=None))


def _two_months_before_proof() -> Determination:
    """A parent and child who applied late in the month. The State has a match in the
    disqualification records to check, which the notice doesn't name."""
    match = {"disqualifications": ["fleeing_felon"], "disqualification_record": {}}
    return _before_proof(
        date(2026, 11, 20),
        _person("ana", **match),
        _person("kim", birth_date="2015-01-01"),
        relationships=[_relation("parent", "ana", "kim")],
    )


def _family_denied() -> Determination:
    """Over the income limits, also the higher one for a household that was authorized a service
    paid for with TANF money, and over the resource limit. One member is an ineligible student
    and one is ineligible for their immigration status."""
    facts = _case(
        _person("ana"),
        _person("ben", birth_date="2006-05-05", enrollment=STUDENT, work={"unfit": False}),
        _person("omar", status={"status": "undocumented"}),
        _person("kim", birth_date="2015-01-01"),
        relationships=[
            _relation("spouse", "ana", "omar"),
            _relation("parent", "ana", "ben"),
            _relation("parent", "ana", "kim"),
        ],
        income=[_income("ana", "wages", 5200), _income("omar", "wages", 600)],
        expenses=[_rent(900)],
        resources=[_owned("savings", 8200.5)],
        circumstances={"farmworker": False, "tanf_funded_service": True},
        energy_assistance={"received": False} | VERIFIED,
    )
    return decided(facts, date(2026, 12, 1), datetime(2026, 12, 9, 15, tzinfo=UTC))


def _denied_whatever_is_proved() -> Determination:
    """Over the net income limit with or without the medical bill that nobody has proved. Her
    2,700 is over 200% for one (2,660), so the TANF-funded service every household has can't lift
    the limits (C19)."""
    facts = _case(
        _person("ruth", birth_date="1956-01-15"),
        income=[_income("ruth", "social_security", 2700)],
        expenses=[
            _rent(900, paid_by="ruth"),
            bill("medical", 100, 1, paid_by="ruth", for_person="ruth", verification="unverified"),
        ],
        circumstances={"farmworker": False, "tanf_funded_service": False},
        energy_assistance={"received": False} | VERIFIED,
    )
    return decided(facts, date(2026, 12, 1), datetime(2026, 12, 9, 15, tzinfo=UTC))


def _nobody_can_take_part() -> Determination:
    """Nobody in the household can take part, for one reason or several."""
    barred = ["intentional_program_violation", "fleeing_felon", "felony_not_in_compliance"]
    facts = _case(
        _person("ana", disqualifications=barred, ssn="refused"),
        _person("ben", work=OUT_OF_MONTHS, pregnant=False),
        _person(
            "lee",
            status=RESIDENT | {"qualifying_quarters": 8},
            conditions={"earlier_statuses": [], "military_connection": False} | VERIFIED,
            benefits=[{"benefit": "none"} | VERIFIED],
        ),
        relationships=[_relation("spouse", "ana", "ben")],
    )
    return decided(facts, date(2026, 12, 1), datetime(2026, 12, 9, 15, tzinfo=UTC))


def _minimum_in_demo_mode() -> Determination:
    """Someone alone, who applied on the 1st and gets the minimum benefit. Decided in DEMO MODE."""
    facts = _case(
        _person("ruth", birth_date="1950-01-15"),
        income=[_income("ruth", "social_security", 1500)],
        energy_assistance={"received": False} | VERIFIED,
    )
    drafts = ParameterSet(draft_figures(), allow_drafts=True)
    return decided(facts, date(2026, 12, 1), datetime(2026, 12, 9, 15, tzinfo=UTC), drafts)


def _household_of_three(*, wages: int, ben: Raw | None = None, **more: Any) -> Raw:
    """Two parents, one of whom works, and their child."""
    return _case(
        _person("ana"),
        _person("ben", **(ben or {})),
        _person("kim", birth_date="2015-01-01"),
        relationships=[
            _relation("spouse", "ana", "ben"),
            _relation("parent", "ana", "kim"),
            _relation("parent", "ben", "kim"),
        ],
        income=[_income("ana", "wages", wages)],
        expenses=[_rent(900)],
        energy_assistance={"received": False} | VERIFIED,
        **more,
    )


APPLIED = date(2026, 11, 2)
APPROVED_AT = datetime(2026, 11, 9, 15, tzinfo=UTC)
AGAIN_AT = datetime(2026, 12, 14, 15, tzinfo=UTC)
YEAR_END = date(2027, 10, 31)


def _reduced() -> tuple[Determination, Change]:
    """They earn more than was on record, and one parent turns out to be barred."""
    before = decided(_household_of_three(wages=1500), APPLIED, APPROVED_AT)
    barred = {"disqualifications": ["intentional_program_violation"]}
    row = decided(_household_of_three(wages=2100, ben=barred), APPLIED, AGAIN_AT)
    return row, Change("reduction", before, date(2027, 1, 1), YEAR_END, YEAR_END, waits=True)


def _ended() -> tuple[Determination, Change]:
    """They earn more than the limits."""
    before = decided(_household_of_three(wages=1500), APPLIED, APPROVED_AT)
    row = decided(_household_of_three(wages=6200), APPLIED, AGAIN_AT)
    return row, Change("termination", before, date(2027, 1, 1), YEAR_END, YEAR_END, waits=True)


def _raised() -> tuple[Determination, Change]:
    """They earn less than was on record."""
    before = decided(_household_of_three(wages=2100), APPLIED, APPROVED_AT)
    row = decided(_household_of_three(wages=1500), APPLIED, AGAIN_AT)
    return row, Change("change", before, date(2027, 1, 1), YEAR_END, YEAR_END)


def _longer() -> tuple[Determination, Change]:
    """Someone of 70 doesn't have the job that was on record. So the certification period is 36
    months, not 12."""

    def alone(*income: Raw) -> Raw:
        return _case(
            _person("ruth", birth_date="1956-01-15"),
            income=[*income],
            energy_assistance={"received": False} | VERIFIED,
        )

    before = decided(alone(_income("ruth", "wages", 1100)), APPLIED, APPROVED_AT)
    row = decided(alone(_income("ruth", "social_security", 900)), APPLIED, AGAIN_AT)
    return row, Change(
        "reduction", before, date(2027, 1, 1), date(2029, 10, 31), YEAR_END, waits=True
    )


def _early_then(wages: int) -> tuple[Determination, Change]:
    """They got benefits before everything was verified. Now it is, and they earn this much."""
    before = _before_proof(date(2026, 11, 9), _person("ana"))
    row = decided(
        _case(
            _person("ana"),
            income=[_income("ana", "wages", wages)],
            energy_assistance={"received": False} | VERIFIED,
        ),
        date(2026, 11, 9),
        datetime(2026, 12, 3, 15, tzinfo=UTC),
    )
    approved = row.outcome is Outcome.PASS
    end = date(2027, 10, 31) if approved else date(2026, 11, 30)
    kind: Literal["reduction", "termination"] = "reduction" if approved else "termination"
    return row, Change(kind, before, date(2026, 12, 1), end, date(2026, 11, 30))


# What a later decision changes for a household that was approved before.
def _pending_answers_and_proof() -> Determination:
    """Filed on November 2 and not decided on December 1: nobody has said whether Ana has a
    Social Security number, and her wages wait for proof (#159)."""
    facts = _case(
        _person("ana", ssn=None),
        _person("ben"),
        relationships=[_relation("spouse", "ana", "ben")],
        income=[_income("ana", "wages", 900) | {"verification": "unverified"}],
        energy_assistance={"received": False} | VERIFIED,
    )
    return decided(facts, APPLIED, datetime(2026, 12, 1, 15, tzinfo=UTC))


def _pending_on_us() -> Determination:
    """Only the State is still checking something: a match in the disqualification records that
    another source contradicts. The household has nothing to do (#159)."""
    doubted = {"disqualification_record": {"verification": "discrepant"}}
    facts = _case(
        _person("ana", disqualifications=["intentional_program_violation"], **doubted),
        income=[_income("ana", "wages", 900)],
        energy_assistance={"received": False} | VERIFIED,
    )
    return decided(facts, APPLIED, datetime(2026, 12, 1, 15, tzinfo=UTC))


def _farmworker_time_limit() -> Determination:
    """A farmworker alone who travels for work, so reports changes, and works 25 hours a week for
    less than 30 hours at the minimum wage: under the time limit, Ana has to report working fewer
    than 20 hours (#133)."""
    facts = _case(
        _person("ana", work={"weekly_hours": 25, "unfit": False} | VERIFIED),
        income=[_income("ana", "wages", 600)],
        energy_assistance={"received": False} | VERIFIED,
        circumstances={"farmworker": True},
    )
    return decided(facts, date(2026, 11, 3), datetime(2026, 11, 20, 15, tzinfo=UTC))


def _approved_after_a_late_answer() -> Determination:
    """Asked on November 9 to prove her wages by November 24, Ana brought the proof on December 10,
    after day 30. She is approved from December, and nothing is paid for November (#132)."""
    wages = str(uuid.UUID(int=132))
    facts = _case(
        _person("ana"),
        income=[_income("ana", "wages", 900) | {"fact_id": wages}],
        energy_assistance={"received": False} | VERIFIED,
        late_on_day_30=[
            {
                "fact": "income",
                "person": "ana",
                "fact_id": wages,
                "asked_on": "2026-11-09",
                "due_on": "2026-11-24",
                "given_on": "2026-12-10",
            }
        ],
    )
    return decided(facts, APPLIED, datetime(2026, 12, 14, 15, tzinfo=UTC))


def _denied_proof_not_given() -> Determination:
    """Asked on December 1 to prove her wages by December 16, Ana did not, and day 60 has passed.
    A worker confirmed that, and the application is denied for it (#159)."""
    wages = str(uuid.UUID(int=159))
    facts = _case(
        _person("ana"),
        income=[_income("ana", "wages", 900) | {"verification": "unverified", "fact_id": wages}],
        energy_assistance={"received": False} | VERIFIED,
        leave_out_unverified=True,
        not_given=[
            {
                "fact": "income",
                "person": "ana",
                "fact_id": wages,
                "asked_on": "2026-12-01",
                "due_on": "2026-12-16",
            }
        ],
    )
    return decided(facts, APPLIED, datetime(2027, 1, 5, 15, tzinfo=UTC))


HELD = {"source": "caseworker", "verification": "verified"}


def _denied_interview_missed() -> Determination:
    """Ana missed her interview on November 5 and was told the next day that setting a new time
    was hers to do. She did not get in touch, and once day 60 was over a worker confirmed it
    (#45)."""
    facts = _case(
        _person("ana"),
        income=[_income("ana", "wages", 900)],
        energy_assistance={"received": False} | VERIFIED,
        interview={"missed_on": "2026-11-05"},
        interview_missed={"missed_on": "2026-11-05", "notice_given_on": "2026-11-06"},
    )
    return decided(facts, APPLIED, datetime(2027, 1, 4, 15, tzinfo=UTC))


def _approved_after_a_missed_interview() -> Determination:
    """Ana missed her interview on November 5, was told the next day, and was interviewed only on
    December 7, after day 30. She is approved from December, and nothing is paid for November."""
    facts = _case(
        _person("ana"),
        income=[_income("ana", "wages", 900)],
        energy_assistance={"received": False} | VERIFIED,
        interview={"held_on": "2026-12-07", "held": HELD},
        late_on_day_30=[
            {
                "fact": "interview",
                "person": "ana",
                "asked_on": "2026-11-06",
                "due_on": "2026-11-21",
                "given_on": "2026-12-07",
                "missed_on": "2026-11-05",
            }
        ],
    )
    return decided(facts, APPLIED, datetime(2026, 12, 8, 15, tzinfo=UTC))


# The decision a notice of missed interview is written from, the interview missed, the day it is
# written, the day to get in touch by, from when the application can be denied, and day 30 if the
# month of application is at stake (#45).
Missing = tuple[Determination, date, date, date, date, date | None]


def _missed_ana() -> Missing:
    """Ana applied on November 2, missed her interview on November 5 and is told the next day."""
    facts = _case(
        _person("ana"),
        income=[_income("ana", "wages", 900)],
        energy_assistance={"received": False} | VERIFIED,
        interview={"missed_on": "2026-11-05"},
    )
    row = decided(facts, APPLIED, datetime(2026, 11, 5, 20, tzinfo=UTC))
    # 15 days to get in touch, then day 60 (January 1) is over too.
    told, due, deny_on = date(2026, 11, 6), date(2026, 11, 21), date(2027, 1, 2)
    return row, date(2026, 11, 5), told, due, deny_on, date(2026, 12, 2)


def _reminding_farmworker() -> Expiring:
    """The farmworker approved from November 2026 for 24 months gets the reminder letter on
    October 15, 2027, in the 12th month of the period that ends October 31, 2028 (RICR
    1.13.1(A)(1)(e); #45)."""
    return _farmworker_time_limit(), date(2028, 10, 31), date(2027, 10, 15)


def reminder_notice(sample: Expiring, language: Language) -> NoticeOut:
    row, end, dated = sample
    names = {p["id"]: f"{p['id'].title()} Synthetic" for p in row.input_snapshot["people"]}
    written = SnapReminderNotice(
        row, names, PARAMS, in_force(WORDING, dated), language, end=end, dated=dated
    )
    return written.out(CONTACTS)


def missed_interview_notice(sample: Missing, language: Language) -> NoticeOut:
    row, missed_on, dated, due, deny_on, day_30 = sample
    names = {p["id"]: f"{p['id'].title()} Synthetic" for p in row.input_snapshot["people"]}
    written = SnapMissedInterviewNotice(
        row,
        names,
        PARAMS,
        in_force(WORDING, dated),
        language,
        missed_on=missed_on,
        dated=dated,
        due=due,
        deny_on=deny_on,
        day_30=day_30,
    )
    return written.out(CONTACTS)


# -- Medicaid: MSP, EAD and LTSS (#44) ------------------------------------------------------
ANN = uuid.UUID(int=4)
MEDICAID_RULES: dict[str, Any] = {
    "msp": (msp_application, MspApplicationFacts),
    "ead": (ead_application, EadApplicationFacts),
    "ltss": (ltss_application, LtssApplicationFacts),
    "magi": (magi_application, MagiApplicationFacts),
}


def medicaid(
    program: str,
    facts: Raw,
    applied: date,
    month: date,
    at: datetime,
    params: ParameterSet = PARAMS,
) -> Determination:
    """The determination of an MSP, EAD, LTSS or MAGI application for ``month``, made ``at``
    this moment (and never stored). The applicant is Ann."""
    rule_def, model = MEDICAID_RULES[program]
    dates = EvaluationDates(
        application_date=applied,
        benefit_month=month,
        service_month=month if program == "ltss" else None,
        decision_date=at.date(),
    )
    trace = Evaluator(params, dates).evaluate(rule_def, model.model_validate(facts))
    return Determination(
        id=uuid.UUID(int=1),
        application_id=uuid.UUID(int=2),
        person_id=ANN,
        other_person_ids=[ANN],
        rule_id=rule_def.id,
        dates={k: v.isoformat() for k, v in dates.__dict__.items() if v is not None},
        input_snapshot=model.model_validate(facts).model_dump(mode="json"),
        outcome=trace.outcome,
        reason_codes=trace.reason_codes(),
        trace=trace.to_dict(),
        draft_parameters=sorted(params.drafts_used),
        created_at=at,
    )


def medicaid_notice(
    row: Determination,
    language: Language,
    change: Change | None = None,
    renewed: Determination | None = None,
    representative: str | None = None,
) -> NoticeOut:
    wording = in_force(MEDICAID_WORDING, decided_on(row))
    names = {str(ANN): "Ann Synthetic"}
    written = MedicaidNotice(row, names, PARAMS, wording, language, change, renewed, representative)
    return written.out(CONTACTS)


def _msp(income: int | None = None, **person: Any) -> Raw:
    return {
        "applicant": "ann",
        "applying": ["ann"],
        "people": [{"person": "ann", "part_a": True} | person],
        "income": []
        if income is None
        else [
            {
                "person": "ann",
                "type": "social_security",
                "amount": income,
                "frequency": "monthly",
                "verification": "verified",
            }
        ],
    }


LTSS_ANN: Raw = {
    "applicant": "ann",
    "setting": "nursing_facility",
    "level_of_care": "highest",
    "born": "1946-05-01",
    "medicare": True,
    "income": [
        {
            "person": "ann",
            "type": "pension",
            "amount": 2000,
            "frequency": "monthly",
            "verification": "verified",
        }
    ],
    "resources": [
        {"owners": ["ann"], "kind": "savings", "value": 3000, "verification": "verified"}
    ],
    "share": {
        "ssi_1619b": False,
        "dependent_family": False,
        "health_coverage_costs": 200,
        "admitted_on": "2026-11-01",
    },
}
DEC_3, DEC, DEC_14 = date(2026, 12, 3), date(2026, 12, 1), datetime(2026, 12, 14, 15, tzinfo=UTC)


def _msp_qmb() -> Determination:
    """Ann has Part A and no income: QMB, from the month after the application."""
    return medicaid("msp", _msp(), DEC_3, date(2027, 1, 1), DEC_14)


def _msp_retroactive() -> Determination:
    """Ann's Social Security of $1,500 is in SLMB's range, which reaches back to September."""
    return medicaid("msp", _msp(1500), DEC_3, date(2026, 9, 1), DEC_14)


def _msp_denied() -> Determination:
    """Ann's Social Security of $3,000 is over every program's limit."""
    return medicaid("msp", _msp(3000), DEC_3, DEC, DEC_14)


def _msp_no_part_a() -> Determination:
    """Ann has no Part A and too much income for QDWI."""
    return medicaid("msp", _msp(3000, part_a=False), DEC_3, DEC, DEC_14)


def _ead_approved() -> Determination:
    """Ann is 67, with Social Security of $1,000."""
    facts = {
        "applicant": "ann",
        "applying": ["ann"],
        "people": [{"person": "ann", "age": 67}],
        "income": [
            {
                "person": "ann",
                "type": "social_security",
                "amount": 1000,
                "frequency": "monthly",
                "verification": "verified",
            }
        ],
    }
    return medicaid("ead", facts, DEC_3, DEC, DEC_14)


def _ead_denied() -> Determination:
    """Ann is 55, not blind, with no finding of a disability, and $3,000 in savings."""
    facts = {
        "applicant": "ann",
        "applying": ["ann"],
        "people": [{"person": "ann", "age": 55}],
        "resources": [
            {"owners": ["ann"], "kind": "savings", "value": 9000, "verification": "verified"}
        ],
    }
    return medicaid("ead", facts, DEC_3, DEC, DEC_14)


def _ltss_with_share() -> Determination:
    """Ann is in a nursing facility since November 1, with a pension of $2,000 and $200 a month of
    health insurance."""
    return medicaid("ltss", LTSS_ANN, DEC_3, DEC, DEC_14)


def _ltss_medical_bills() -> Determination:
    """Ann's medical bills of $2,500 a month are more than her income: January, with what
    December left over."""
    facts = LTSS_ANN | {"medical_expenses": 2500}
    return medicaid("ltss", facts, DEC_3, date(2027, 1, 1), DEC_14)


def _ltss_share_open() -> Determination:
    """Ann is 60, without Medicare: the MAGI adult group comes first, and has no share."""
    facts = LTSS_ANN | {"born": "1966-06-01", "medicare": False}
    return medicaid("ltss", facts, DEC_3, DEC, DEC_14)


def _ltss_in_penalty() -> Determination:
    """Ann gave $30,000 to her nephew in March 2025."""
    facts = LTSS_ANN | {"transfers": [{"transferred_on": "2025-03-10", "equity_value": 30000}]}
    return medicaid("ltss", facts, DEC_3, DEC, DEC_14)


def _ead_in_demo_mode() -> Determination:
    """As ``_ead_approved``, decided in DEMO MODE with figures that nobody has reviewed."""
    row = _ead_approved()
    drafts = ParameterSet(draft_figures(), allow_drafts=True)
    return medicaid("ead", row.input_snapshot, DEC_3, DEC, DEC_14, drafts)


NOV_3, NOV, NOV_14 = date(2026, 10, 3), date(2026, 11, 1), datetime(2026, 11, 20, 15, tzinfo=UTC)


def _msp_reduced() -> tuple[Determination, Change]:
    """Ann had no income and was approved for QMB from November. A later decision for the same
    month finds her Social Security now in SLMB's range instead: a lesser group, starting 15 days
    (#44, ``medicaid.adverse_action_days``) after the decision, the first of the month after that.

    QMB's own Rhode Island income disregard (``msp.income_disregard_fpl``) reaches further than
    SLMB's own range for one person at the month of application, so no income level moves someone
    from QMB to SLMB for the same month under the rule as it stands; this sample instead reuses
    the real, rule-evaluated conclusions of a genuine SLMB approval (``_msp_retroactive``, a
    retroactive month, where QMB is never offered) to show the wording of a reduction between two
    real MSP groups. The notice-writing mechanism only reads a decision's own conclusions and
    reason codes; it does not re-derive which group fits an income, so this is a faithful exercise
    of it."""
    before = medicaid("msp", _msp(), NOV_3, NOV, NOV_14)
    donor = medicaid("msp", _msp(1500), NOV_3, date(2026, 9, 1), NOV_14)  # a real SLMB approval
    renewed = date(2027, 11, 1)  # twelve months from November, as a month of application would
    trace = {
        **donor.trace,
        "inputs": [
            {**i, "value": renewed.isoformat()} if i["name"] == "period_end" else i
            for i in donor.trace["inputs"]
        ],
    }
    row = Determination(
        id=donor.id,
        application_id=donor.application_id,
        person_id=donor.person_id,
        other_person_ids=donor.other_person_ids,
        rule_id=donor.rule_id,
        dates={**donor.dates, "benefit_month": NOV.isoformat()},
        input_snapshot=donor.input_snapshot,
        outcome=donor.outcome,
        reason_codes=donor.reason_codes,
        trace=trace,
        draft_parameters=donor.draft_parameters,
        created_at=donor.created_at,
    )
    return row, Change("reduction", before, date(2027, 1, 1), renewed, renewed, waits=True)


def _msp_ended() -> tuple[Determination, Change]:
    """Ann had no income and was approved for QMB from November. Her Social Security of $3,000
    reported in a later decision is over every program's limit."""
    before = medicaid("msp", _msp(), NOV_3, NOV, NOV_14)
    row = medicaid("msp", _msp(3000), NOV_3, NOV, NOV_14)
    return row, Change(
        "termination", before, date(2027, 1, 1), date(2027, 11, 1), date(2027, 11, 1), waits=True
    )


RENEWAL_FILED, RENEWAL = date(2026, 11, 4), date(2027, 11, 1)
JAN_2027 = date(2027, 1, 1)


def _msp_working(verification: str, **renewal: Any) -> Raw:
    """Ann works, and has savings: SLMB in the month of application (#45's samples). Wages, not
    Social Security, whose January increase a 2027 month would need (msp.coverage_group)."""
    facts: Raw = {
        "applicant": "ann",
        "applying": ["ann"],
        "people": [{"person": "ann", "part_a": True}],
        "income": [
            {
                "person": "ann",
                "type": "wages",
                "amount": 3100,
                "frequency": "monthly",
                "verification": verification,
            }
        ],
        "resources": [
            {"owners": ["ann"], "kind": "savings", "value": 2400, "verification": verification}
        ],
    }
    if renewal:
        facts["renewal"] = {"ann": {"period_end": RENEWAL.isoformat()} | renewal}
    return facts


def _msp_period() -> Determination:
    """The decision that granted the period being renewed: SLMB from November 2026."""
    return medicaid("msp", _msp_working("verified"), RENEWAL_FILED, NOV, NOV_14)


def _msp_renewal_form() -> tuple[Determination, Determination]:
    """Ann's renewal, decided in September 2027: she reported her wages and savings changed, and
    nothing proves it yet, so the decision asks for a renewal form (42 CFR 435.916(a)(3))."""
    at = datetime(2027, 9, 15, 15, tzinfo=UTC)
    row = medicaid("msp", _msp_working("unverified", forms=[]), RENEWAL_FILED, RENEWAL, at)
    return row, _msp_period()


def _ltss_renewal_form() -> tuple[Determination, Determination]:
    """Ann's long-term care, up for renewal in December 2027: her income is now over the limit, and
    nobody has said yet what her medical expenses are (#42)."""
    due = date(2027, 12, 1)
    facts = LTSS_ANN | {
        "income": [LTSS_ANN["income"][0] | {"amount": 14000}],
        "medical_expenses": None,
        "renewal": {"ann": {"period_end": due.isoformat(), "forms": []}},
    }
    row = medicaid("ltss", facts, DEC_3, due, datetime(2027, 10, 15, 15, tzinfo=UTC))
    return row, _ltss_with_share()


def _msp_renewal_not_answered() -> tuple[Determination, Change]:
    """Decided again on October 20, after the 30 days of the form given September 15 with the
    proof still missing: the renewal fails, and SLMB ends with the period on November 1."""
    at = datetime(2027, 10, 20, 15, tzinfo=UTC)
    facts = _msp_working("unverified", forms=["2027-09-15"])
    row = medicaid("msp", facts, RENEWAL_FILED, RENEWAL, at)
    return row, Change("termination", _msp_period(), RENEWAL, RENEWAL, RENEWAL, waits=True)


def _msp_deceased() -> tuple[Determination, Change]:
    """Ann's death on December 20, 2026, confirmed by a death certificate, is recorded on
    January 5: January is decided at once, and SLMB ends from it, with no notice period
    (42 CFR 431.213(a), #52)."""
    at = datetime(2027, 1, 5, 15, tzinfo=UTC)
    death = {"died_on": "2026-12-20", "source": "document", "verification": "verified"}
    facts = _msp_working("verified") | {"death": {"ann": death}}
    row = medicaid("msp", facts, RENEWAL_FILED, JAN_2027, at)
    return row, Change("termination", _msp_period(), JAN_2027, RENEWAL, RENEWAL, waits=True)


def _magi_adult(wages: int, age: int = 40, medicare: bool = False) -> Raw:
    """Ann alone, who expects to file taxes, with ``wages`` a month."""
    return {
        "applicant": "ann",
        "medicare": {"ann": medicare},
        "income": {
            "household": {
                "applicant": "ann",
                "people": [{"id": "ann", "age": age, "expects_to_file": True}],
            },
            "income": [{"person": "ann", "kind": "wages", "monthly_amount": wages}],
        },
    }


def _magi_approved() -> Determination:
    """Ann is 40, without Medicare, and earns $1,330 a month: the adult group, decided in 2026,
    so for 12 months."""
    return medicaid("magi", _magi_adult(1330), DEC_3, DEC, DEC_14)


def _magi_child() -> Determination:
    """Ann is 7. Her father earns $4,000 a month for the three of them: the children's group,
    with 12 months of continuous eligibility."""
    family = {
        "people": [
            {"id": "dad", "age": 41, "expects_to_file": True, "files_jointly_with": "mom"},
            {"id": "mom", "age": 39, "expects_to_file": True, "files_jointly_with": "dad"},
            {"id": "ann", "age": 7, "expects_to_file": False, "expects_to_be_claimed_by": "dad"},
        ],
        "relationships": [
            {"kind": "spouse", "a": "dad", "b": "mom"},
            {"kind": "parent", "a": "dad", "b": "ann"},
            {"kind": "parent", "a": "mom", "b": "ann"},
        ],
        "living_together": [["dad", "mom", "ann"]],
    }
    facts = {
        "applicant": "ann",
        "income": {
            "household": {"applicant": "ann", **family},
            "income": [{"person": "dad", "kind": "wages", "monthly_amount": 4000}],
        },
    }
    return medicaid("magi", facts, DEC_3, DEC, DEC_14)


def _magi_parent(wages: int) -> Determination:
    """Ann is 30 and lives with her son of 5, whom she claims, earning ``wages`` a month."""
    facts = {
        "applicant": "ann",
        "medicare": {"ann": False},
        "income": {
            "household": {
                "applicant": "ann",
                "people": [
                    {"id": "ann", "age": 30, "expects_to_file": True},
                    {
                        "id": "son",
                        "age": 5,
                        "expects_to_file": False,
                        "expects_to_be_claimed_by": "ann",
                    },
                ],
                "relationships": [{"kind": "parent", "a": "ann", "b": "son"}],
                "living_together": [["ann", "son"]],
            },
            "income": [{"person": "ann", "kind": "wages", "monthly_amount": wages}],
        },
    }
    return medicaid("magi", facts, DEC_3, DEC, DEC_14)


def _magi_pregnant() -> Determination:
    """Ann is 28, expects a child, and earns $4,600 a month: over the adult group's limit, in the
    group for pregnant people with the 5% disregard. Her family size counts the expected child."""
    facts = {
        "applicant": "ann",
        "medicare": {"ann": False},
        "income": {
            "household": {
                "applicant": "ann",
                "people": [
                    {"id": "ann", "age": 28, "expects_to_file": True, "expected_children": 1}
                ],
            },
            "income": [{"person": "ann", "kind": "wages", "monthly_amount": 4600}],
        },
    }
    return medicaid("magi", facts, DEC_3, DEC, DEC_14)


def _magi_tax_family() -> Determination:
    """Ann is 10 and lives with her mother, who earns $6,000 a month; her father, who lives apart
    and earns $1,000, claims her. Her mother's household is over every limit, so her father's tax
    family's income decides instead (42 CFR 435.603(i))."""
    facts = {
        "applicant": "ann",
        "income": {
            "household": {
                "applicant": "ann",
                "people": [
                    {"id": "mom", "age": 38, "expects_to_file": True},
                    {"id": "dad", "age": 40, "expects_to_file": True},
                    {
                        "id": "ann",
                        "age": 10,
                        "expects_to_file": False,
                        "expects_to_be_claimed_by": "dad",
                        "claimed_by_non_custodial_parent": True,
                    },
                ],
                "relationships": [
                    {"kind": "parent", "a": "mom", "b": "ann"},
                    {"kind": "parent", "a": "dad", "b": "ann"},
                ],
                "living_together": [["mom", "ann"], ["dad"]],
            },
            "income": [
                {"person": "mom", "kind": "wages", "monthly_amount": 6000},
                {"person": "dad", "kind": "wages", "monthly_amount": 1000},
            ],
        },
    }
    return medicaid("magi", facts, DEC_3, DEC, DEC_14)


def _magi_denied_income() -> Determination:
    """Ann is 40 and earns $3,000 a month, over the adult group's limit."""
    return medicaid("magi", _magi_adult(3000), DEC_3, DEC, DEC_14)


def _magi_no_group() -> Determination:
    """Ann is 70 and has Medicare: in no MAGI group. The notice says what else she can ask for."""
    return medicaid("magi", _magi_adult(900, age=70, medicare=True), DEC_3, DEC, DEC_14)


def _magi_ended() -> tuple[Determination, Change]:
    """Ann was approved in the adult group from November. A later decision for the same month
    finds her wages of $3,000 a month over the limit."""
    before = medicaid("magi", _magi_adult(1330), NOV_3, NOV, NOV_14)
    row = medicaid("magi", _magi_adult(3000), NOV_3, NOV, NOV_14)
    return row, Change(
        "termination", before, date(2027, 1, 1), date(2027, 11, 1), date(2027, 11, 1), waits=True
    )


# Community engagement (#46), from January 1, 2027. Ann applies July 6, 2027, after the
# hold-harmless period, and earns $900 a month.
JUL_6, JUL, JUL_12 = date(2027, 7, 6), date(2027, 7, 1), datetime(2027, 7, 12, 15, tzinfo=UTC)


def _magi_engaged(**engagement: Any) -> Raw:
    """Ann in the adult group from 2027, with what is on record about her community
    engagement."""
    return _magi_adult(900) | {
        "renewal_exempt": {"ann": False},
        "engagement": {"ann": {"person": "ann", **engagement}},
    }


def _magi_ce_shown() -> Determination:
    """Ann worked 85 hours in June, the month before she applied."""
    return medicaid(
        "magi",
        _magi_engaged(months=[{"month": "2027-06-01", "work_hours": 85}]),
        JUL_6,
        JUL,
        JUL_12,
    )


def _magi_ce_excluded() -> Determination:
    """Ann is a former foster youth: the requirement does not apply to her."""
    excluded = {"former_foster_youth": {"value": True}}
    return medicaid("magi", _magi_engaged(exclusions=excluded), JUL_6, JUL, JUL_12)


def _magi_ce_held_harmless() -> Determination:
    """Ann applied June 15, 2027, and nothing on record shows May: approved, held harmless."""
    at = datetime(2027, 7, 1, 15, tzinfo=UTC)
    return medicaid("magi", _magi_engaged(), date(2027, 6, 15), date(2027, 6, 1), at)


def _magi_ce_pending() -> Determination:
    """Nothing on record shows June: the application waits, and this is the notice of
    noncompliance."""
    return medicaid("magi", _magi_engaged(), JUL_6, JUL, JUL_12)


def _magi_ce_denied() -> Determination:
    """The notice of noncompliance was given July 12; decided August 20, nothing was sent."""
    return _magi_ce_after_the_days()


def _magi_ce_after_the_days(**engagement: Any) -> Determination:
    given = [{"months": ["2027-06-01"], "given_on": "2027-07-12"}]
    at = datetime(2027, 8, 20, 15, tzinfo=UTC)
    return medicaid("magi", _magi_engaged(notices=given, **engagement), JUL_6, JUL, at)


def _magi_ce_not_met() -> Determination:
    """The same, but Ann had answered for June: 40 hours of work and 10 of community service."""
    june = {"month": "2027-06-01", "work_hours": 40, "community_service_hours": 10}
    return _magi_ce_after_the_days(months=[june])


def _magi_ce_not_shown() -> Determination:
    """Ann joined the adult group in June 2027 from a parents' group. Decided August 20, after
    the days to answer: for a month before July it isn't told whether it was not met or not
    answered."""
    enrolled = {"start": "2027-04-01", "end": "2028-04-01", "group": "parent_caretaker_1931"}
    given = [{"months": ["2027-04-01", "2027-05-01"], "given_on": "2027-07-05"}]
    at = datetime(2027, 8, 20, 15, tzinfo=UTC)
    facts = _magi_engaged(enrollment=enrolled, notices=given)
    return medicaid("magi", facts, date(2027, 4, 6), date(2027, 6, 1), at)


def _magi_ce_renewal() -> Determination:
    """Ann's period from July 2027 is due for renewal in January 2028, and nothing on record
    shows any month of it: her coverage continues while she answers."""
    enrolled = {"start": "2027-07-01", "end": "2028-01-01", "group": "expansion_adult"}
    at = datetime(2027, 12, 1, 15, tzinfo=UTC)
    return medicaid("magi", _magi_engaged(enrollment=enrolled), JUL_6, date(2028, 1, 1), at)


def _magi_ce_renewal_form() -> tuple[Determination, Determination]:
    """The same renewal, but Ann also reported that her wages changed, and nothing proves it yet:
    one notice is the renewal form and the notice of noncompliance."""
    before = _magi_ce_shown()
    enrolled = {"start": "2027-07-01", "end": "2028-01-01", "group": "expansion_adult"}
    facts = _magi_engaged(enrollment=enrolled)
    facts["income"]["income"][0]["verification"] = "unverified"
    facts["renewal"] = {"ann": {"period_end": "2028-01-01", "forms": []}}
    at = datetime(2027, 12, 1, 15, tzinfo=UTC)
    return medicaid("magi", facts, JUL_6, date(2028, 1, 1), at), before


def _magi_ce_not_assessed() -> Determination:
    """Ann's period in the adult group began in July 2027; September is decided again during it,
    and isn't assessed until renewal."""
    enrolled = {"start": "2027-07-01", "end": "2028-01-01", "group": "expansion_adult"}
    at = datetime(2027, 8, 20, 15, tzinfo=UTC)
    return medicaid("magi", _magi_engaged(enrollment=enrolled), JUL_6, date(2027, 9, 1), at)


MEDICAID_SAMPLES: dict[str, Callable[[], Determination]] = {
    "medicaid-msp-qmb": _msp_qmb,
    "medicaid-msp-retroactive-month": _msp_retroactive,
    "medicaid-msp-denied-income": _msp_denied,
    "medicaid-msp-denied-no-part-a": _msp_no_part_a,
    "medicaid-ead-approved": _ead_approved,
    "medicaid-ead-denied": _ead_denied,
    "medicaid-ead-demo-mode": _ead_in_demo_mode,
    "medicaid-ltss-share": _ltss_with_share,
    "medicaid-ltss-medical-bills": _ltss_medical_bills,
    "medicaid-ltss-share-open": _ltss_share_open,
    "medicaid-ltss-in-penalty": _ltss_in_penalty,
    "medicaid-magi-adult": _magi_approved,
    "medicaid-magi-child": _magi_child,
    "medicaid-magi-parent": lambda: _magi_parent(1800),  # 100% FPL for two: section 1931
    "medicaid-magi-other-parent": lambda: _magi_parent(2160),  # 120%: over 1931's limit
    "medicaid-magi-pregnant": _magi_pregnant,
    "medicaid-magi-tax-family": _magi_tax_family,
    "medicaid-magi-denied-income": _magi_denied_income,
    "medicaid-magi-denied-no-group": _magi_no_group,
    "medicaid-magi-ce-shown": _magi_ce_shown,
    "medicaid-magi-ce-excluded": _magi_ce_excluded,
    "medicaid-magi-ce-held-harmless": _magi_ce_held_harmless,
    "medicaid-magi-ce-noncompliance": _magi_ce_pending,
    "medicaid-magi-ce-denied": _magi_ce_denied,
    "medicaid-magi-ce-denied-not-met": _magi_ce_not_met,
    "medicaid-magi-ce-denied-not-shown": _magi_ce_not_shown,
    "medicaid-magi-ce-renewal": _magi_ce_renewal,
    "medicaid-magi-ce-not-assessed": _magi_ce_not_assessed,
}


CHANGES: dict[str, Callable[[], tuple[Determination, Change]]] = {
    "change-more": _raised,
    "reduction-family": _reduced,
    "reduction-longer-period": _longer,
    "reduction-after-early-approval": lambda: _early_then(1500),
    "termination-after-early-approval": lambda: _early_then(6200),
    "termination-family": _ended,
}
EXPIRATIONS: dict[str, Callable[[], Expiring]] = {
    "expiration-family": _expiring_family,
    "expiration-esap": _expiring_esap,
}
MISSED_INTERVIEWS: dict[str, Callable[[], Missing]] = {"missed-interview": _missed_ana}
REMINDERS: dict[str, Callable[[], Expiring]] = {"migrant-reminder": _reminding_farmworker}
MEDICAID_CHANGES: dict[str, Callable[[], tuple[Determination, Change]]] = {
    "medicaid-msp-reduction": _msp_reduced,
    "medicaid-msp-termination": _msp_ended,
    "medicaid-magi-termination": _magi_ended,
    "medicaid-msp-renewal-not-answered": _msp_renewal_not_answered,
    "medicaid-msp-deceased": _msp_deceased,
}
# A renewal form, with the decision that granted the period it renews (#45).
MEDICAID_RENEWALS: dict[str, Callable[[], tuple[Determination, Determination]]] = {
    "medicaid-msp-renewal-form": _msp_renewal_form,
    "medicaid-magi-ce-renewal-form": _magi_ce_renewal_form,
    "medicaid-ltss-renewal-form": _ltss_renewal_form,
}
# The copy an authorized representative gets (#42; 42 CFR 435.923(b)(3)), made-up names.
REPRESENTATIVE = "Rowan Example, Synthetic Legal Aid"
MEDICAID_COPIES: dict[str, Callable[[], tuple[Determination, Change]]] = {
    "medicaid-msp-termination-representative-copy": _msp_ended,
}
SAMPLES = {
    "approval-before-proof-one-month": _one_month_before_proof,
    "approval-before-proof-two-months": _two_months_before_proof,
    "approval-demo-mode": _minimum_in_demo_mode,
    "approval-family": _family_approved,
    "approval-recertification": _recertified,
    "approval-recertification-without-work": _recertified_without_work,
    "approval-filed-late-untold": _filed_late_untold,
    "approval-filed-late-untold-earlier": _filed_late_untold_earlier,
    "approval-recertification-late": lambda: _recertified_late(
        date(2027, 10, 31), date(2027, 11, 10)
    ),
    # February has 28 days: 30 days after January 31 is March 2, so the proof can come after it.
    "approval-recertification-late-next-month": lambda: _recertified_late(
        date(2027, 1, 31), date(2027, 3, 1)
    ),
    "approval-homeless": _homeless,
    "approval-in-another-household": _in_another_household,
    "approval-month-not-paid": _approved_after_a_late_answer,
    "approval-farmworker-time-limit": _farmworker_time_limit,
    "approval-older-couple": _couple_approved,
    "approval-status-not-given": _status_not_given,
    "denial-family": _family_denied,
    "denial-bill-not-counted": _denied_whatever_is_proved,
    "denial-nobody-eligible": _nobody_can_take_part,
    "denial-proof-not-given": _denied_proof_not_given,
    "denial-interview-missed": _denied_interview_missed,
    "approval-after-missed-interview": _approved_after_a_missed_interview,
    "pending-answers-and-proof": _pending_answers_and_proof,
    "pending-on-us": _pending_on_us,
}
# Restoration checks (#171) are written from a RestorationRecord, never a Determination.
RESTORATIONS: dict[str, Callable[[], RestorationRecord]] = {
    "restoration-restored": _restoration_restored,
    "restoration-not-restored": _restoration_not_restored,
    "restoration-late-action": _restoration_late_action,
    "restoration-disqualification-reversed": _restoration_disqualification_reversed,
    "restoration-outside-lookback": _restoration_outside_lookback,
}


# Notices of match results from the National Accuracy Clearinghouse (#37), from one match.
NAC_MATCHES: dict[str, Callable[[], dict[str, Any]]] = {
    "nac-match-two-months": lambda: _nac_match("2026-11-01", "2026-12-01"),
    "nac-match-one-month": lambda: _nac_match("2026-12-01"),
}


def as_text(out: NoticeOut | RestorationNoticeOut | NacNoticeOut) -> str:
    """The notice as plain text. The statements' sources are left out."""

    def lines() -> Iterator[str]:
        yield from (out.title.upper(), "", out.dated.isoformat(), out.addressee, "")
        yield from out.disclaimers
        for section in out.sections:
            yield from ("", section.heading.upper())
            for passage in section.passages:
                yield from ("", passage.text)
                yield from (f"  - {item}" for item in passage.items)
                yield from (f"  {line.label + ' ':.<74} {line.value}" for line in passage.lines)
        yield ""
        yield from (
            ": ".join(part for part in (c.label, c.name, c.phone) if part) for c in out.contacts
        )

    return "\n".join(lines()) + "\n"


def written(sample: str, language: Language) -> str:
    if sample in MEDICAID_SAMPLES:
        return as_text(medicaid_notice(MEDICAID_SAMPLES[sample](), language))
    if sample in MEDICAID_CHANGES:
        row, change = MEDICAID_CHANGES[sample]()
        return as_text(medicaid_notice(row, language, change))
    if sample in MEDICAID_RENEWALS:
        row, renewed = MEDICAID_RENEWALS[sample]()
        return as_text(medicaid_notice(row, language, renewed=renewed))
    if sample in MEDICAID_COPIES:
        row, change = MEDICAID_COPIES[sample]()
        return as_text(medicaid_notice(row, language, change, representative=REPRESENTATIVE))
    if sample in SAMPLES:
        return as_text(notice(SAMPLES[sample](), language))
    if sample in EXPIRATIONS:
        return as_text(expiration_notice(EXPIRATIONS[sample](), language))
    if sample in MISSED_INTERVIEWS:
        return as_text(missed_interview_notice(MISSED_INTERVIEWS[sample](), language))
    if sample in REMINDERS:
        return as_text(reminder_notice(REMINDERS[sample](), language))
    if sample in RESTORATIONS:
        return as_text(restoration_notice(RESTORATIONS[sample](), language))
    if sample in NAC_MATCHES:
        return as_text(nac_notice(NAC_MATCHES[sample](), language))
    row, change = CHANGES[sample]()
    return as_text(notice(row, language, change))


def path(sample: str, language: Language) -> Path:
    return FOLDER / f"{sample}.{language.value}.txt"


if __name__ == "__main__":  # pragma: no cover
    FOLDER.mkdir(exist_ok=True)
    for sample in (
        *SAMPLES,
        *CHANGES,
        *EXPIRATIONS,
        *MISSED_INTERVIEWS,
        *REMINDERS,
        *RESTORATIONS,
        *MEDICAID_SAMPLES,
        *MEDICAID_CHANGES,
        *MEDICAID_RENEWALS,
        *MEDICAID_COPIES,
        *NAC_MATCHES,
    ):
        for language in Language:
            path(sample, language).write_text(written(sample, language), encoding="utf-8")
