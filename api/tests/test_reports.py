"""Reports and metrics (ADR 0012, #332): docs/architecture/reports.md.

Most tests write determinations and periods straight to the database, because a report depends on
the day a decision was recorded, which the services never let anyone choose. The last ones go
through the API. Every record is synthetic, and has no name."""

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.audit import FTI_PURPOSES, Purpose
from app.core.auth import ROLE_PERMISSIONS, ROLE_PURPOSES, Permission, Role
from app.db.temporal import EvidenceSource
from app.models.application import Application, ApplicationFiling, ApplicationStatus
from app.models.audit import AuditEvent
from app.models.determinations import Determination, EligibilitySegment, FtiDetermination
from app.models.facts import PersonFact
from app.models.hearings import (
    HearingChannel,
    HearingDecision,
    HearingOutcome,
    HearingRequest,
    HearingSchedule,
)
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.models.online_application import ApplicationSignature, SignatureLanguage
from app.models.person import Person, PersonDemographic, PersonStatus, SexAtBirth
from app.notices.snap import RHODE_ISLAND
from app.params import ParameterValue
from app.reports import records as records_module
from app.reports.caseload import caseload
from app.reports.compliance import compliance
from app.reports.eligibility_processing import (
    eligibility_processing,
    eligibility_processing_update,
)
from app.reports.fns_366b import TITLES as FNS_TITLES
from app.reports.fns_366b import fns_366b, quarter
from app.reports.performance_indicators import TITLES as PI_TITLES
from app.reports.performance_indicators import performance_indicators
from app.reports.reasons import ESTABLISHED, PROCEDURAL, SUMMARY, procedural
from app.reports.records import RULES, Records
from app.reports.worker import Stop, work
from app.rules import REGISTRY, Outcome, Program
from app.schemas.reports import FormOut, MeasureOut, ProgramOut
from app.services.determinations import REPORTED, conclusions, report_of
from app.services.parameters import load_parameters
from tests import test_ead_applications as ead_applications
from tests import test_ltss_applications as ltss_applications
from tests.auth_helpers import bearer
from tests.db_helpers import DemoMode, verify_all
from tests.figures import reviewed_figures
from tests.test_msp_applications import (
    FILED,
    Mint,
    body,
    decide,
    file,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db

__all__ = ["registered", "reviewed", "worker"]  # fixtures

RULE_OF = {kind: rule for rule, kind in RULES.items()}
PROGRAM_OF = {
    "snap": Program.SNAP,
    "magi": Program.MAGI_MEDICAID,
    "ead": Program.NON_MAGI_MEDICAID,
    "ltss": Program.NON_MAGI_MEDICAID,
    "msp": Program.MSP,
}
NOV, DEC, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)
NOVEMBER = (NOV, date(2026, 11, 30))
FIRST_QUARTER = (date(2026, 10, 1), date(2026, 12, 31))
LATER = datetime(2027, 6, 1, tzinfo=UTC)
DAY = timedelta(days=1)
APPLICATIONS = ("snap_application", "medicaid_application", "medicaid_complete_application")


def at(day: date, hour: int = 12) -> datetime:
    return datetime.combine(day, time(hour), RHODE_ISLAND)


class Office:
    """Writes what the services would have recorded, on the days a test chooses."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def person(self, born: date | None = None, merged_into: uuid.UUID | None = None) -> uuid.UUID:
        status = PersonStatus.MERGED if merged_into else PersonStatus.ACTIVE
        row = Person(status=status, merged_into_person_id=merged_into)
        self.session.add(row)
        self.session.flush()
        if born is not None:
            self.session.add(
                PersonDemographic(
                    person_id=row.id,
                    date_of_birth=born,
                    sex_at_birth=SexAtBirth.UNKNOWN,
                    source=EvidenceSource.SELF_ATTESTED,
                    valid_period=Range(born, None),
                    fact_id=uuid.uuid4(),
                    lineage_id=uuid.uuid4(),
                    recorded_period=Range(at(date(2026, 1, 1)), None),
                )
            )
        self.session.commit()
        return row.id

    def filing(self, who: uuid.UUID, on: date) -> uuid.UUID:
        row = ApplicationFiling(application_date=on, applicant_person_id=who, created_by="test")
        self.session.add(row)
        self.session.commit()
        return row.id

    def file(
        self, kind: str, on: date, who: uuid.UUID | None = None, filing: uuid.UUID | None = None
    ) -> Application:
        row = Application(
            program=PROGRAM_OF[kind],
            application_date=on,
            applicant_person_id=who or self.person(),
            status=ApplicationStatus.SUBMITTED,
            created_by="test",
            created_at=at(on, 9),
            filing_id=filing,
        )
        self.session.add(row)
        self.session.commit()
        return row

    def decide(
        self,
        application: Application,
        on: date | datetime,
        *codes: str,
        kind: str | None = None,
        outcome: Outcome | None = None,
        month: date | None = None,
        who: uuid.UUID | None = None,
        until: date | None = None,
        demo: bool = False,
        recertifies: date | None = None,
        fti: bool = False,
        trace: dict[str, Any] | None = None,
        late: list[tuple[str, date | None]] | None = None,
    ) -> Determination:
        """A pass, or a fail for ``codes``; with ``until``, one that grants up to that day.
        ``late``: what a SNAP household was late with, and the day it came."""
        kind = kind or {v: k for k, v in PROGRAM_OF.items() if k != "ltss"}[application.program]
        month = month or application.application_date.replace(day=1)
        moment = on if isinstance(on, datetime) else at(on)
        own = "late_after_period" if recertifies else "late_on_day_30"
        came = [{"fact": f, "given_on": d.isoformat() if d else None} for f, d in late or []]
        held = {
            "public_input": {
                "recertifies": recertifies.isoformat() if recertifies else None,
                own: came,
            },
            "public_input_hash": "0" * 64,
            "public_trace": trace or _trace(),
            "public_trace_hash": "0" * 64,
        }
        row = Determination(
            person_id=who or application.applicant_person_id,
            application_id=application.id,
            program=application.program,
            rule_id=RULE_OF[kind],
            rule_version=1,
            dates={
                "benefit_month": month.isoformat(),
                "application_date": application.application_date.isoformat(),
            },
            evidence_as_of=moment,
            params_as_of=moment,
            param_snapshot_hash="0" * 64,
            draft_parameters=["federal.fpl"] if demo else [],
            ruleset_fingerprint="0" * 64,
            input_type="tests.test_reports",
            fti=fti,
            outcome=outcome or (Outcome.FAIL if codes else Outcome.PASS),
            reason_codes=list(codes),
            created_at=moment,
            created_by="test",
            **({} if fti else held),
        )
        self.session.add(row)
        self.session.flush()
        self.session.add(report_of(row, row.public_input or {}, row.public_trace or {}))
        self.session.commit()
        if until is not None:
            self.grant(row, month, until)
        return row

    def grant(
        self,
        row: Determination,
        start: date,
        end: date,
        *,
        since: datetime | None = None,
        closed: datetime | None = None,
        ended_by: Determination | None = None,
    ) -> None:
        self.session.add(
            EligibilitySegment(
                person_id=row.person_id,
                program=row.program,
                period=Range(start, end),
                determination_id=row.id,
                ended_by_determination_id=ended_by.id if ended_by else None,
                recorded_period=Range(since or row.created_at, closed),
            )
        )
        self.session.commit()

    def notify(
        self,
        row: Determination,
        on: date,
        kind: str = "approval",
        representative: uuid.UUID | None = None,
        effective: date | None = None,
    ) -> None:
        self.session.add(
            NoticeDelivery(
                determination_id=row.id,
                person_id=row.person_id,
                language="en",
                wording_version=1,
                kind=kind,
                method=DeliveryMethod.BY_MAIL,
                given_on=on,
                effective_on=effective,
                created_at=at(on, 15),
                created_by="test",
                representative_lineage_id=representative,
            )
        )
        self.session.commit()

    def hearing(
        self,
        kind: str,
        requested: date,
        outcome: str | None = None,
        decided: date | None = None,
        *scheduled: date,
        expedited: bool = False,
        demo: bool = False,
        conference: bool = False,
    ) -> HearingRequest:
        """A request about a decision made the day before it."""
        application = self.file(kind, requested - DAY)
        row = self.decide(application, requested - DAY, "TEST", kind=kind, demo=demo)
        request = HearingRequest(
            program=row.program,
            person_id=row.person_id,
            other_person_ids=[],
            application_id=application.id,
            determination_id=row.id,
            requested_on=requested,
            channel=HearingChannel.PHONE,
            expedited=expedited,
            created_at=at(requested),
            created_by="test",
        )
        self.session.add(request)
        self.session.flush()
        for hour, day in enumerate(scheduled, start=13):
            self.session.add(
                HearingSchedule(
                    hearing_request_id=request.id,
                    scheduled_for=at(day),
                    adjustment_conference=conference,
                    created_at=at(requested, hour),
                    created_by="test",
                )
            )
        if outcome is not None and decided is not None:
            self.session.add(
                HearingDecision(
                    hearing_request_id=request.id,
                    outcome=HearingOutcome(outcome),
                    decided_on=decided,
                    created_at=at(decided),
                    created_by="test",
                )
            )
        self.session.commit()
        return request

    def delay(
        self,
        about: Application | HearingRequest,
        reason: str,
        began: date,
        ended: date | None = None,
        *,
        who: uuid.UUID | None = None,
        recorded: date | None = None,
    ) -> None:
        """A delay the law excuses, about everyone applying unless ``who`` is given."""
        hearing = about if isinstance(about, HearingRequest) else None
        application = about.application_id if isinstance(about, HearingRequest) else about.id
        of = hearing.person_id if hearing else about.applicant_person_id  # type: ignore[union-attr]
        said = {
            "application_id": str(application),
            "hearing_request_id": str(hearing.id) if hearing else None,
            "reason": reason,
            "everyone": hearing is None and who is None,
            "began_on": began.isoformat(),
            "ended_on": ended.isoformat() if ended else None,
        }
        self._fact(who or of, "deadline_delay", said, recorded or began)

    def ask(
        self,
        application: Application,
        asked: date,
        received: date | None = None,
        *,
        who: uuid.UUID | None = None,
        recorded: date | None = None,
    ) -> None:
        """Something asked for to decide it, about everyone applying unless ``who`` is given."""
        said = {
            "application_id": str(application.id),
            "item": "resources",
            "everyone": who is None,
            "asked_on": asked.isoformat(),
            "received_on": received.isoformat() if received else None,
        }
        about = who or application.applicant_person_id
        self._fact(about, "information_request", said, recorded or asked)

    def interview(self, application: Application, outcome: str, on: date) -> None:
        self.session.add(
            PersonFact(
                person_id=application.applicant_person_id,
                fact_type_code="snap_interview",
                fact_type_version=1,
                attributes={
                    "application_id": str(application.id),
                    "outcome": outcome,
                    "on": on.isoformat(),
                    "method": "telephone",
                },
                source=EvidenceSource.CASEWORKER,
                valid_period=Range(on, None),
                fact_id=uuid.uuid4(),
                lineage_id=uuid.uuid4(),
                recorded_period=Range(at(on), None),
            )
        )
        self.session.commit()

    def check(self, application: Application, on: date, month: date) -> None:
        """A data source asked in order to renew the applicant's period that ``month`` renews."""
        said = {
            "application_id": str(application.id),
            "month": month.isoformat(),
            "data": "income",
            "asked_on": on.isoformat(),
        }
        self._fact(application.applicant_person_id, "renewal_check", said, on)

    def found(self, who: uuid.UUID, on: date) -> None:
        """What a data source found, whatever it was asked for."""
        said = {"monthly_amount": "0", "asked_on": on.isoformat()}
        self._fact(who, "income_data", said, on)

    def _fact(
        self, who: uuid.UUID, code: str, said: dict[str, Any], on: date, hour: int = 12
    ) -> None:
        self.session.add(
            PersonFact(
                person_id=who,
                fact_type_code=code,
                fact_type_version=1,
                attributes=said,
                source=EvidenceSource.CASEWORKER,
                valid_period=Range(on, None),
                fact_id=uuid.uuid4(),
                lineage_id=uuid.uuid4(),
                recorded_period=Range(at(on, hour), None),
            )
        )
        self.session.commit()

    # -- the reports ------------------------------------------------------------------------------

    def program(
        self, kind: str, period: tuple[date, date] = NOVEMBER, as_of: datetime = LATER
    ) -> ProgramOut:
        found = caseload(self.session, *period, as_of)
        return next(p for p in found.programs if p.program == kind)

    def fns(self, period: tuple[date, date] = FIRST_QUARTER, as_of: datetime = LATER) -> FormOut:
        return fns_366b(self.session, *period, as_of)

    def pi(self, period: tuple[date, date] = NOVEMBER, as_of: datetime = LATER) -> FormOut:
        return performance_indicators(self.session, *period, as_of)

    def ep(self, period: tuple[date, date] = NOVEMBER, as_of: datetime = LATER) -> FormOut:
        return eligibility_processing(self.session, *period, as_of)

    def measure(
        self,
        name: str,
        kind: str = "snap",
        period: tuple[date, date] = NOVEMBER,
        as_of: datetime = LATER,
    ) -> MeasureOut:
        found = compliance(self.session, *period, as_of).measures
        return next(m for m in found if (m.measure, m.program) == (name, kind))


def _trace(steps: list[dict[str, Any]] | None = None, **concluded: Any) -> dict[str, Any]:
    return _node(
        "Test",
        *(steps or []),
        inputs=[
            {"name": k, "value": v, "source": "derived", "derived_from": []}
            for k, v in concluded.items()
        ],
    )


def _node(
    label: str, *children: dict[str, Any], outcome: str = "pass", inputs: Any = ()
) -> dict[str, Any]:
    return {
        "label": label,
        "outcome": outcome,
        "inputs": list(inputs),
        "children": list(children),
        "rule": None,
    }


def values(form: FormOut) -> dict[str, Any]:
    return {f.line: f.value for f in form.figures}


def lines(form: FormOut, *names: str) -> list[Any]:
    found = values(form)
    return [found[n] for n in names]


def blanks(form: FormOut) -> dict[str, str | None]:
    return {f.line: f.blank for f in form.figures if f.value is None}


@pytest.fixture(scope="module")
def figures() -> list[ParameterValue]:
    """Only those the reports read, so that each test loads a few and not every one there is."""
    needed = {
        "abd.renewal_notice_days",
        "ltss.renewal_notice_days",
        "magi.community_engagement.notice_receipt_days",
        "magi.community_engagement.noncompliance_days",
        "magi.coverage.ages",
        "magi.renewal.notice_days",
        "medicaid.adverse_action_days",
        "medicaid.application_days",
        "medicaid.hearing_decision_days",
        "medicaid.state_application_days",
        "msp.renewal_notice_days",
        "snap.adverse_action.days",
        "snap.application.days",
        "snap.certification.esap_expiration_notice",
        "snap.certification.expiration_notice",
        "snap.certification.complete_within_days",
        "snap.hearing.days",
        "snap.hearing.postponement_days",
        "snap.certification.deadlines",
        "snap.expedited.days",
    }
    return [v for v in reviewed_figures() if v.parameter_id in needed]


@pytest.fixture
def office(db_session: Session, owner_session: Session, figures: list[ParameterValue]) -> Office:
    load_parameters(owner_session, figures)
    owner_session.commit()
    return Office(db_session)


# -- which decisions count ------------------------------------------------------------------------


def _nothing_counted(office: Office, period: tuple[date, date]) -> None:
    for each in caseload(office.session, *period, LATER).programs:
        assert (each.decided, each.approved, each.denied, each.notices_given) == (0, 0, 0, 0)
        assert (each.approval_rate, each.days_to_decide_median, each.renewals.due) == (
            None,
            None,
            0,
        )
    assert not any(values(office.fns(period)).values())
    assert not any(values(office.ep(period)).values())
    updated = eligibility_processing_update(office.session, *period, LATER)
    assert not any(values(updated).values())
    for measure in compliance(office.session, *period, LATER).measures:
        if measure.measure not in APPLICATIONS:  # filed all the same, so still to be decided
            assert (measure.due, measure.not_done, measure.blank) == (0, 0, None), measure
        assert not measure.in_time, measure
        assert not measure.late, measure
    counted = values(office.pi(period))
    for line in ("7a", "8a", "9a", "10a"):
        assert counted[line] == 0, line
    assert counted["12a"] is None


def test_no_report_counts_a_demo_decision(office: Office) -> None:
    """What DEMO MODE decided was never real (docs/architecture/demo-mode.md), whatever the
    outcome, its notice included; the report says how many it left out."""
    for kind in RULE_OF:
        for codes in ((), ("SNAP-NET-OVER",)):
            application = office.file(kind, date(2026, 11, 4))
            row = office.decide(application, date(2026, 11, 20), *codes, kind=kind, demo=True)
            office.notify(row, date(2026, 11, 21))
            office.notify(row, date(2026, 11, 21), "termination", effective=DEC)
            office.notify(row, date(2026, 11, 21), "missed_interview")
        for outcome in (None, "upheld", "withdrawn"):
            office.hearing(kind, date(2026, 8, 20), outcome, date(2026, 11, 12), demo=True)
    _nothing_counted(office, NOVEMBER)
    found = caseload(office.session, *NOVEMBER, LATER)
    assert found.demo_decisions_left_out == 10
    for form in (office.pi(), office.ep()):
        assert form.demo_decisions_left_out == 10
    assert office.fns().demo_decisions_left_out == 10
    # An application with only demo decisions is still to be decided. (EAD and LTSS ones are told
    # apart by the answers recorded with them, which these have none of.)
    waiting = {p.program: p.applications_waiting for p in found.programs}
    assert waiting == {"snap": 5, "magi": 5, "ead": 10, "ltss": 0, "msp": 5}
    assert lines(office.pi(), "11a") == [20]


def test_demo_decisions_left_out_are_those_of_the_period(office: Office) -> None:
    application = office.file("snap", date(2026, 10, 30))
    for on in (date(2026, 10, 31), NOV, date(2026, 11, 30), DEC):
        office.decide(application, on, demo=True)
    assert caseload(office.session, *NOVEMBER, LATER).demo_decisions_left_out == 2
    early = caseload(office.session, *NOVEMBER, at(date(2026, 11, 15)))
    assert early.demo_decisions_left_out == 1


def test_a_real_decision_beside_a_demo_counts_by_itself(office: Office) -> None:
    application = office.file("msp", date(2026, 11, 4))
    office.decide(application, date(2026, 11, 5), demo=True)
    office.decide(application, date(2026, 11, 14), "MSP-INCOME-OVER")
    found = office.program("msp")
    assert (found.decided, found.denied, found.days_to_decide_median) == (1, 1, 10.0)


def test_a_report_counts_only_what_was_recorded_by_as_of(office: Office) -> None:
    application = office.file("msp", date(2026, 11, 4))
    row = office.decide(application, date(2026, 11, 10))
    office.notify(row, date(2026, 11, 12))
    before = office.program("msp", as_of=at(date(2026, 11, 9)))
    assert (before.applications_filed, before.applications_waiting, before.decided) == (1, 1, 0)
    between = office.program("msp", as_of=at(date(2026, 11, 11)))
    assert (between.applications_waiting, between.decided, between.notices_given) == (0, 1, 0)
    assert office.program("msp").notices_given == 1
    assert office.program("msp", as_of=at(date(2026, 11, 3))).applications_filed == 0


def test_a_day_is_a_day_in_rhode_island(office: Office) -> None:
    """Decided at 11:30 p.m. on November 30 in Rhode Island: December 1 in UTC."""
    application = office.file("msp", date(2026, 11, 30))
    office.decide(application, datetime(2026, 12, 1, 4, 30, tzinfo=UTC))
    found = office.program("msp")
    assert (found.decided, found.days_to_decide_median) == (1, 0.0)
    assert office.program("msp", (DEC, date(2026, 12, 31))).decided == 0


def test_two_records_of_one_person_are_one_person(office: Office) -> None:
    """Merged, even twice over, they are enrolled once."""
    kept = office.person(date(1990, 5, 1))
    second = office.person(merged_into=kept)
    third = office.person(merged_into=second)
    for who in (kept, third):
        application = office.file("magi", date(2026, 11, 4), who)
        office.decide(application, date(2026, 11, 10), until=date(2027, 11, 1))
    assert lines(office.pi(), "8a", "8b", "8d") == [1, 1, 1]


# -- caseload -------------------------------------------------------------------------------------


def test_an_empty_period_has_no_rate_and_no_median(office: Office) -> None:
    _nothing_counted(office, NOVEMBER)
    found = office.program("snap")
    assert (found.unit, office.program("magi").unit) == ("household", "individual")
    assert found.renewals.in_time_rate is None
    assert found.days_to_decide_longest is None and found.days_to_notice_median is None


def test_approvals_denials_and_processing_time(office: Office) -> None:
    for days, codes in (
        (4, ()),
        (10, ()),
        (31, ("SNAP-NET-OVER",)),
        (20, ("SNAP-PROOF-NOT-GIVEN",)),
    ):
        filed = date(2026, 11, 28) - timedelta(days=days)
        office.decide(office.file("snap", filed), date(2026, 11, 28), *codes)
    office.file("snap", date(2026, 11, 30))  # waits
    office.file("snap", DEC)  # not in the period
    found = office.program("snap")
    assert (found.applications_filed, found.applications_waiting) == (4, 1)
    assert (found.decided, found.approved, found.denied, found.denied_procedural) == (4, 2, 2, 1)
    assert found.approval_rate == 0.5
    assert (found.days_to_decide_median, found.days_to_decide_longest) == (15.0, 31)
    assert office.program("magi").decided == 0


def test_an_application_counts_once_when_first_decided(office: Office) -> None:
    """Undecided first, then approved, then changed: decided on the day of the approval."""
    application = office.file("snap", date(2026, 11, 2))
    office.decide(application, date(2026, 11, 3), outcome=Outcome.UNKNOWN)
    office.decide(application, date(2026, 11, 12))
    office.decide(application, date(2026, 11, 20), "SNAP-NET-OVER", month=DEC)
    found = office.program("snap")
    assert (found.decided, found.approved, found.days_to_decide_median) == (1, 1, 10.0)


def test_a_month_before_the_application_is_not_its_decision(office: Office) -> None:
    """Retroactive coverage denied first, then the month of application approved."""
    application = office.file("magi", date(2026, 11, 2))
    september = date(2026, 9, 1)
    office.decide(application, date(2026, 11, 5), "MAGI-RETRO-NO-SERVICES", month=september)
    assert office.program("magi").denied == 1  # until there is another
    office.decide(application, date(2026, 11, 9))
    found = office.program("magi")
    assert (found.decided, found.approved, found.days_to_decide_median) == (1, 1, 7.0)
    assert lines(office.pi(), "9a", "9d", "10a", "12b") == [1, 1, 0, 7.0]


def test_each_person_on_a_medicaid_application_is_decided(office: Office) -> None:
    application = office.file("magi", date(2026, 11, 2))
    office.decide(application, date(2026, 11, 5))
    child = office.person()
    waiting = office.decide(application, date(2026, 11, 5), who=child, outcome=Outcome.UNKNOWN)
    found = office.program("magi")
    # The application still waits: someone on it has no decision.
    assert (found.decided, found.applications_waiting) == (1, 1)
    office.decide(application, date(2026, 11, 9), "MAGI-INCOME-OVER", who=waiting.person_id)
    found = office.program("magi")
    assert (found.decided, found.denied, found.applications_waiting) == (2, 1, 0)


def test_from_the_decision_to_its_notice(office: Office) -> None:
    """The first time the household was given the decision's own notice. A representative's copy
    and the notice of expiration are not it."""
    decided = date(2026, 11, 10)
    rows = [office.decide(office.file("snap", date(2026, 11, 2)), decided) for _ in range(4)]
    office.notify(rows[0], decided + 1 * DAY)
    office.notify(rows[0], decided + 9 * DAY)
    office.notify(rows[1], decided + 4 * DAY)
    office.notify(rows[2], decided, representative=uuid.uuid4())
    office.notify(rows[3], decided, kind="expiration")
    found = office.program("snap")
    assert (found.notices_given, found.days_to_notice_median) == (2, 2.5)


def test_ead_and_ltss_are_told_apart_by_the_answers_filed_with_them(
    api: TestClient, worker: dict[str, str], registered: None, db_session: Session
) -> None:
    """They are one program, and nobody decided these yet."""
    ltss_applications.file(api, worker, ltss_applications.body())
    ead_applications.file(api, worker, ead_applications.body())
    ead_applications.file(api, worker, ead_applications.body())
    today = datetime.now(RHODE_ISLAND)
    found = caseload(db_session, date(2026, 11, 1), date(2026, 11, 30), today)
    waiting = {p.program: p.applications_waiting for p in found.programs}
    assert waiting == {"snap": 0, "magi": 0, "ead": 2, "ltss": 1, "msp": 0}


# -- renewals -------------------------------------------------------------------------------------


def _due(office: Office, kind: str = "msp", end: date = DEC) -> tuple[Application, Determination]:
    """Someone whose period ends the day before ``end``."""
    application = office.file(kind, date(2025, 12, 4))
    return application, office.decide(application, date(2025, 12, 10), until=end)


def test_renewals_in_time_late_and_not_decided(office: Office) -> None:
    renewed, _ = _due(office)
    office.decide(renewed, date(2026, 11, 30), month=DEC, until=date(2027, 12, 1))
    ended, _ = _due(office)
    office.decide(ended, date(2026, 11, 12), "MSP-INCOME-OVER", month=DEC)
    late, _ = _due(office)
    office.decide(late, DEC, month=DEC, until=date(2027, 12, 1))
    _due(office)
    _due(office, end=JAN)  # another month
    found = office.program("msp").renewals
    assert (found.due, found.renewed_in_time, found.ended_in_time) == (4, 1, 1)
    assert (found.decided_late, found.not_decided, found.in_time_rate) == (1, 1, 0.5)
    pi = office.pi()
    assert lines(pi, "7a", "7b", "7c", "9g", "10e") == [4, 0, 4, 1, 1]
    # On November 30, two were due and not decided.
    assert lines(pi, "11a", "11b") == [2, "A"]


def test_a_period_a_decision_cut_short_does_not_come_due(office: Office) -> None:
    application, row = _due(office, end=JAN)
    ending = office.decide(application, date(2026, 11, 5), "MSP-INCOME-OVER", month=DEC)
    held = office.session.scalars(select(EligibilitySegment)).one()
    held.recorded_period = Range(row.created_at, at(date(2026, 11, 20)))
    office.session.commit()
    office.grant(row, date(2025, 12, 1), DEC, since=at(date(2026, 11, 20)), ended_by=ending)
    assert office.program("msp").renewals.due == 0
    assert office.program("msp", (DEC, date(2026, 12, 31))).renewals.due == 0
    # Before that was recorded, it was due at its term.
    before = office.program("msp", (DEC, date(2026, 12, 31)), at(date(2026, 11, 10)))
    assert before.renewals.due == 1


def test_a_period_that_went_on_until_the_notice_came_due_at_its_term(office: Office) -> None:
    """42 CFR 431.211: the notice came too late, so coverage went on a month (continue_until)."""
    application, row = _due(office)
    ending = office.decide(application, date(2026, 11, 25), "MSP-INCOME-OVER", month=DEC)
    held = office.session.scalars(select(EligibilitySegment)).one()
    held.recorded_period = Range(row.created_at, at(date(2026, 11, 26)))
    office.session.commit()
    office.grant(row, date(2025, 12, 1), JAN, since=at(date(2026, 11, 26)), ended_by=ending)
    found = office.program("msp").renewals
    assert (found.due, found.ended_in_time) == (1, 1)
    assert office.program("msp", (DEC, date(2026, 12, 31))).renewals.due == 0


def test_a_retroactive_month_is_not_a_period_to_renew(office: Office) -> None:
    application = office.file("magi", date(2026, 12, 4))
    office.decide(application, date(2026, 12, 6), month=NOV, until=DEC)
    assert office.program("magi").renewals.due == 0


def test_a_snap_period_is_due_once_for_the_household(office: Office) -> None:
    """Members whose months end apart; recertified on an application of its own."""
    application, row = _due(office, "snap")
    member = office.person()
    office.session.add(
        EligibilitySegment(
            person_id=member,
            program=Program.SNAP,
            period=Range(date(2025, 12, 1), NOV),
            determination_id=row.id,
            recorded_period=Range(row.created_at, None),
        )
    )
    office.session.commit()
    assert office.program("snap").renewals.due == 1
    assert office.program("snap", (date(2026, 10, 1), date(2026, 10, 31))).renewals.due == 0
    again = office.file("snap", date(2026, 11, 9), application.applicant_person_id)
    office.decide(again, date(2026, 11, 20), month=DEC, recertifies=date(2026, 11, 30))
    found = office.program("snap").renewals
    assert (found.due, found.renewed_in_time) == (1, 1)
    # SNAP is no renewal of Medicaid's.
    assert lines(office.pi(), "7a", "11a") == [0, 0]


# -- FNS-366B -------------------------------------------------------------------------------------


def test_quarters_of_a_federal_fiscal_year() -> None:
    assert quarter(2027, 1) == FIRST_QUARTER
    assert quarter(2027, 2) == (date(2027, 1, 1), date(2027, 3, 31))
    assert quarter(2027, 4) == (date(2027, 7, 1), date(2027, 9, 30))


@pytest.mark.parametrize(
    ("days", "band"),
    [(30, None), (31, "d"), (60, "d"), (61, "e"), (90, "e"), (91, "f"), (120, "f"), (121, "g")],
)
def test_the_bands_begin_the_day_after_the_30_days(
    office: Office, days: int, band: str | None
) -> None:
    """The form's: 1-30, 31-60, 61-90 and 91 or more days past day 30."""
    decided = date(2027, 3, 30)
    application = office.file("snap", decided - timedelta(days=days))
    office.decide(application, decided)
    found = values(office.fns(quarter(2027, 2)))
    assert {b: found[f"3({b})"] for b in "defg"} == {b: int(b == band) for b in "defg"}
    assert {b: found[f"5({b})"] for b in "defg"} == {b: int(b == band) for b in "defg"}
    assert found["3(a)"] == found["5(a)"] == found["5(c)"] == 1


def test_the_instructions_two_examples(office: Office) -> None:
    """Approved 43 days after filing: line 3(d). Expedited, approved after 73: 6a(f), and by its
    own 30-day standard 3(e): each line item is determined independently."""
    office.decide(office.file("snap", date(2026, 11, 2)), date(2026, 12, 15))
    found = values(office.fns())
    assert (found["3(d)"], found["6a(a)"]) == (1, 0)
    application = office.file("snap", date(2026, 11, 2))
    office.decide(application, date(2027, 1, 14), trace=_trace(expedited=True))
    found = values(office.fns(quarter(2027, 2)))
    assert (found["6a(a)"], found["6a(f)"], found["3(e)"]) == (1, 1, 1)


@pytest.mark.parametrize(("days", "late"), [(7, 0), (8, 1)])
def test_expedited_service_is_late_after_the_seventh_day(
    office: Office, days: int, late: int
) -> None:
    application = office.file("snap", date(2026, 11, 2))
    trace = _trace(expedited=True)
    office.decide(application, date(2026, 11, 2) + timedelta(days=days), trace=trace)
    assert lines(office.fns(), "6a(a)", "6a(d)", "3(d)") == [1, late, 0]


def test_denials_are_only_for_ineligibility(office: Office) -> None:
    """The instructions: "only ... denied due to ineligibility". A late denial is in no band."""
    filed, decided = date(2026, 10, 5), date(2026, 12, 20)
    denied_expedited = office.file("snap", filed)
    office.decide(denied_expedited, decided, "SNAP-NET-OVER", trace=_trace(expedited=True))
    office.decide(office.file("snap", filed), decided, "SNAP-PROOF-NOT-GIVEN")
    office.decide(office.file("snap", filed), decided, "SNAP-INTERVIEW-MISSED")
    form = office.fns()
    assert lines(form, "3(a)", "3(b)", "3(c)", "3(e)", "6a(a)") == [0, 1, 1, 0, 0]
    note = next(f.note for f in form.figures if f.line == "3(b)")
    assert note is not None and "ineligibility" in form.explanations[note]


def _recertified(office: Office, filed: date, decided: date) -> None:
    application = office.file("snap", filed)
    office.decide(application, decided, month=DEC, recertifies=date(2026, 11, 30))


@pytest.mark.parametrize(
    ("filed", "decided", "late"),
    [
        (date(2026, 11, 15), date(2026, 11, 30), 0),  # by the 15th: the period's end
        (date(2026, 11, 15), DEC, 1),
        (date(2026, 11, 16), date(2026, 12, 16), 0),  # after it: 30 days
        (date(2026, 11, 16), date(2026, 12, 17), 1),
    ],
)
def test_when_a_recertification_is_late(
    office: Office, filed: date, decided: date, late: int
) -> None:
    """7 CFR 273.14(c)(2), (d)(2) and (e)(1)."""
    _recertified(office, filed, decided)
    assert lines(office.fns(), "4(a)", "4(d)", "5(d)", "3(a)") == [1, late, late, 0]
    assert lines(office.fns(), "6b(a)", "6b(g)") == [0, 0]


@pytest.mark.usefixtures("empty_stores")
def test_without_a_reviewed_time_limit_the_bands_are_blank(db_session: Session) -> None:
    office = Office(db_session)  # no figures loaded
    office.decide(office.file("snap", date(2026, 11, 2)), date(2026, 12, 20))
    form = office.fns()
    assert lines(form, "3(a)", "4(d)", "5(a)") == [1, 0, 1]
    assert blanks(form) == dict.fromkeys(
        [f"{row}({band})" for row in ("3", "5") for band in "defg"], "no_standard"
    )
    assert "no_standard" in form.explanations


# -- CMS Performance Indicators -------------------------------------------------------------------


def test_applications_asked_for_together_are_one(office: Office) -> None:
    who = office.person()
    together = office.filing(who, date(2026, 11, 4))
    for kind in ("snap", "magi", "msp"):
        office.file(kind, date(2026, 11, 4), who, together)
    office.file("ead", date(2026, 11, 30))
    office.file("snap", date(2026, 11, 5))
    office.file("magi", DEC)
    assert lines(office.pi(), "5a", "5b", "5c", "11a") == [2, 2, 0, 2]
    office.session.add(
        ApplicationSignature(
            filing_id=together,
            person_id=who,
            signed_name="Test Signer",
            attestation="1",
            language=SignatureLanguage.EN,
            signed_by="test",
        )
    )
    office.session.commit()
    assert lines(office.pi(), "5a", "5c") == [2, 1]


def test_enrollment_counts_people_with_comprehensive_benefits_once(office: Office) -> None:
    """On the last day of the month. MSP is a limited benefit; someone with both counts as
    non-MAGI; 19 is an adult."""
    nineteen, eighteen = date(2007, 11, 30), date(2007, 12, 1)
    both = office.person(nineteen)
    for kind, who in (
        ("magi", both),
        ("ead", both),
        ("magi", office.person(eighteen)),
        ("magi", office.person(nineteen)),
        ("ead", office.person(eighteen)),
        ("msp", office.person(nineteen)),
    ):
        application = office.file(kind, date(2026, 11, 4), who)
        office.decide(application, date(2026, 11, 9), until=date(2027, 11, 1))
    found = lines(office.pi(), "8a", "8b", "8c", "8d", "8e", "8f", "8g")
    assert found == [4, 2, 1, 1, 2, 1, 1]
    # Not yet recorded on the 5th.
    assert lines(office.pi(as_of=at(date(2026, 11, 5))), "8a") == [0]


def test_enrollment_without_an_age_is_blank_by_age_only(office: Office) -> None:
    application = office.file("magi", date(2026, 11, 4))
    office.decide(application, date(2026, 11, 9), until=date(2027, 11, 1))
    form = office.pi()
    assert lines(form, "8b", "8c", "8d", "8f", "8g") == [1, None, None, 0, 0]
    assert blanks(form)["8c"] == "age_not_known"


@pytest.mark.usefixtures("empty_stores")
def test_without_a_reviewed_age_nobody_is_a_child_or_an_adult(db_session: Session) -> None:
    form = Office(db_session).pi()
    assert {blanks(form)[line] for line in ("8c", "8d", "8f", "8g")} == {"age_not_known"}
    assert values(form)["8a"] == 0


def test_coverage_goes_on_while_its_renewal_is_not_decided(office: Office) -> None:
    """42 CFR 435.930(b), until a decision against it whose notice was given."""
    application, _ = _due(office, "ead", NOV)
    assert lines(office.pi(), "8a", "8e") == [1, 1]
    row = office.decide(application, date(2026, 11, 10), "ABD-RES-OVER", month=NOV)
    assert lines(office.pi(), "8e") == [1]
    office.notify(row, date(2026, 11, 12), "termination")
    assert lines(office.pi(), "8e") == [0]
    assert lines(office.pi(as_of=at(date(2026, 11, 11))), "8e") == [1]


def test_coverage_renewed_from_the_end_of_its_period_counts_once(office: Office) -> None:
    """Or with no end at all, which is never due."""
    application, _ = _due(office, "ead", NOV)
    renewed = office.decide(application, date(2026, 10, 20), month=NOV)
    office.grant(renewed, NOV, date(2027, 11, 1))
    office.session.add(
        EligibilitySegment(
            person_id=office.person(),
            program=Program.NON_MAGI_MEDICAID,
            period=Range(NOV, None),
            determination_id=renewed.id,
            recorded_period=Range(renewed.created_at, None),
        )
    )
    office.session.commit()
    assert lines(office.pi(), "7c", "8e") == [0, 2]


def test_determinations_at_application_renewal_and_other(office: Office) -> None:
    first = office.file("magi", date(2026, 11, 2))
    office.decide(first, date(2026, 11, 5), until=date(2027, 11, 1))
    office.decide(first, date(2026, 11, 25), month=DEC)  # a change in circumstances
    old, _ = _due(office, "ead")
    office.decide(old, date(2026, 11, 20), month=DEC, until=date(2027, 12, 1))
    form = office.pi()
    assert lines(form, "9a", "9b", "9c", "9d", "9e", "9f", "9g", "9i") == [3, 2, 1, 1, 1, 0, 1, 1]
    denied = office.file("ead", date(2026, 11, 2))
    office.decide(denied, date(2026, 11, 6), "ABD-RES-OVER")
    lost, _ = _due(office, "ead")
    office.decide(lost, date(2026, 11, 20), "MEDICAID-RENEWAL-NOT-ANSWERED", month=DEC)
    office.decide(old, date(2026, 11, 28), "ABD-RES-OVER", month=JAN)
    form = office.pi()
    # The last has coverage until its notice, but of the same program: still found ineligible.
    assert lines(form, "10a", "10b", "10c", "10d", "10e", "10f") == [3, 2, 1, 1, 1, 1]
    assert lines(form, "9a") == [3]


def test_ineligible_only_when_for_every_kind_of_medicaid(office: Office) -> None:
    """Denied MAGI, then given a Medicare Savings Program; or denied one with MAGI on record."""
    who = office.person()
    office.decide(office.file("magi", date(2026, 11, 2), who), date(2026, 11, 5), "MAGI-NO-GROUP")
    assert lines(office.pi(), "10a", "10d") == [1, 1]
    office.decide(office.file("msp", date(2026, 11, 2), who), date(2026, 11, 9))
    form = office.pi()
    assert lines(form, "10a", "9a", "9f") == [0, 1, 1]
    # So the denial has no processing time either.
    assert lines(form, "12a", "12b", "12c") == [7.0, None, 7.0]
    covered = office.person()
    had = office.file("magi", date(2026, 10, 2), covered)
    office.decide(had, date(2026, 10, 5), until=date(2027, 10, 1))
    again = office.file("ead", date(2026, 11, 2), covered)
    office.decide(again, date(2026, 11, 5), "ABD-RES-OVER")
    assert lines(office.pi(), "10a") == [0]


@pytest.mark.parametrize(
    ("days", "magi", "other"),
    [
        (0, "12f", "12k"),
        (1, "12g", "12k"),
        (7, "12g", "12k"),
        (8, "12h", "12k"),
        (30, "12h", "12k"),
        (31, "12i", "12l"),
        (45, "12i", "12l"),
        (46, "12j", "12l"),
        (60, "12j", "12l"),
        (61, "12j", "12m"),
        (90, "12j", "12m"),
        (91, "12j", "12n"),
    ],
)
def test_every_day_is_in_one_band(office: Office, days: int, magi: str, other: str) -> None:
    decided = date(2026, 11, 20)
    for kind in ("magi", "ead"):
        office.decide(office.file(kind, decided - timedelta(days=days)), decided)
    found = values(office.pi())
    counted = {f"12{x}" for x in "fghijklmn" if found[f"12{x}"]}
    assert counted == {magi, other}
    assert (found["12a"], found["12b"], found["12c"], found["12d"]) == (days, days, days, days)


def test_a_non_magi_decision_after_a_magi_one_is_timed_from_it(office: Office) -> None:
    who = office.person()
    together = office.filing(who, date(2026, 11, 2))
    magi = office.file("magi", date(2026, 11, 2), who, together)
    office.decide(magi, date(2026, 11, 12), "MAGI-NO-GROUP")
    ead = office.file("ead", date(2026, 11, 2), who, together)
    office.decide(ead, date(2026, 11, 15))
    assert lines(office.pi(), "12c", "12k") == [3.0, 1]


def test_what_cannot_be_measured_is_blank_with_its_reason(office: Office) -> None:
    form = office.pi()
    assert [f.line for f in form.figures] == list(PI_TITLES)
    empty = blanks(form)
    for line in ("5d", "5n", "7d", "8h", "9h", "9m", "10g", "11c", "12e", "12v", "9n", "10o"):
        assert empty[line] in form.explanations, line
    assert set(empty) - {"12a", "12b", "12c", "12d"} == {k for k, why in empty.items() if why}
    used = {x for f in form.figures for x in (f.blank, f.note) if x}
    assert used == set(form.explanations)
    assert [f.line for f in office.fns().figures] == list(FNS_TITLES)


JANUARY = (JAN, date(2027, 1, 31))


def _engaged(result: str, *months: dict[str, Any]) -> dict[str, Any]:
    return _trace(list(months), coverage_group="expansion_adult", community_engagement=result)


def test_community_engagement_from_2027(office: Office) -> None:
    hardship = _node("hardship_offered")
    hours = _node("hours_of_engagement")
    failed = _node("hours_of_engagement", outcome="fail")
    for trace in (
        _engaged("excluded"),
        _engaged("shown", _node("Month 2026-12", hours)),
        _engaged("shown", _node("Month 2026-12", hardship, hours)),
        _engaged("shown", _node("Month 2026-12", failed, hardship)),
        _engaged("held_harmless"),
        _trace(coverage_group="child"),
    ):
        office.decide(office.file("magi", JAN), date(2027, 1, 9), trace=trace)
    over = office.file("magi", JAN)
    office.decide(over, date(2027, 1, 9), "MAGI-INCOME-OVER")
    unproved = office.file("magi", JAN)
    office.decide(unproved, date(2027, 1, 9), "MAGI-INCOME-NOT-VERIFIED")
    found = lines(office.pi(JANUARY), "9n", "9o", "9p", "10m", "10n", "10o")
    assert found == [1, 2, 1, 0, 0, 1]
    # Not shown: whether not met or not answered isn't recorded, so neither line is guessed.
    office.decide(office.file("magi", JAN), date(2027, 1, 9), "MAGI-CE-NOT-SHOWN")
    form = office.pi(JANUARY)
    assert lines(form, "10m", "10n", "10o", "10c") == [None, None, 1, 2]
    assert blanks(form)["10m"] == "ce_reason_not_recorded"


def test_community_engagement_not_met_and_not_answered_at_application(office: Office) -> None:
    """10m, 10n and 10o (#364). Beside an established reason, not answered is not the reason."""
    for codes in (
        ["MAGI-CE-NOT-MET"],
        ["MAGI-CE-NOT-ANSWERED"],
        ["MAGI-CE-NOT-ANSWERED"],
        ["MAGI-CE-NOT-ANSWERED", "MAGI-IMMIGRATION-STATUS"],
        ["MAGI-INCOME-NOT-VERIFIED"],
    ):
        office.decide(office.file("magi", JAN), date(2027, 1, 9), *codes)
    form = office.pi(JANUARY)
    assert lines(form, "10m", "10n", "10o") == [1, 2, 1]
    assert lines(form, "10b", "10c") == [2, 3]
    assert not {"10m", "10n"} & {k for k, why in blanks(form).items() if why}


def test_a_report_never_reads_a_trace_with_federal_tax_information(office: Office) -> None:
    """One such decision leaves the lines that need it blank; the others still count it."""
    office.decide(office.file("magi", JAN), date(2027, 1, 9), fti=True)
    form = office.pi(JANUARY)
    assert lines(form, "9a", "9n", "9o", "9p") == [1, None, None, None]
    assert blanks(form)["9n"] == "ce_not_readable"
    assert office.session.scalars(select(FtiDetermination)).all() == []


# -- reasons --------------------------------------------------------------------------------------


def test_every_reason_code_is_in_one_list() -> None:
    """A new reason code has to be put in one, or the denials it explains are miscounted."""
    ours = ("SNAP", "MSP", "ABD", "LTSS", "MAGI", "MEDICAID")
    declared = {c for r in REGISTRY.all() for c in r.reasons if c.split("-")[0] in ours}
    assert declared <= PROCEDURAL | ESTABLISHED | SUMMARY, sorted(
        declared - PROCEDURAL - ESTABLISHED - SUMMARY
    )
    assert declared >= PROCEDURAL | ESTABLISHED | SUMMARY, sorted(
        (PROCEDURAL | ESTABLISHED | SUMMARY) - declared
    )
    assert not PROCEDURAL & ESTABLISHED and not SUMMARY & (PROCEDURAL | ESTABLISHED)


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        (["SNAP-PROOF-NOT-GIVEN"], True),
        (["SNAP-PROOF-NOT-GIVEN", "SNAP-NET-OVER"], False),
        (["SNAP-HH-NO-ELIGIBLE-MEMBER", "SNAP-PROOF-NOT-GIVEN"], True),
        (["SNAP-HH-NO-ELIGIBLE-MEMBER"], False),
        ([], False),
    ],
)
def test_one_established_reason_establishes_ineligibility(codes: list[str], expected: bool) -> None:
    assert procedural(codes) is expected


# -- through the API ------------------------------------------------------------------------------

READS = (
    "/v1/reports/caseload",
    "/v1/reports/fns-366b?fiscal_year=2026&quarter=1",
    "/v1/reports/performance-indicators?year=2026&month=1",
    "/v1/reports/compliance",
    "/v1/reports/eligibility-processing?year=2026&month=1",
    "/v1/reports/eligibility-processing-update?year=2026&month=1",
)


@pytest.fixture
def supervisor(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="supervisor-0001", roles=("supervisor",)))


def worked() -> int:
    """What the ``reports`` worker does: count every report waiting."""
    return work(Stop(), once=True)


def counted(api: TestClient, who: dict[str, str], url: str) -> httpx.Response:
    """Ask for a report, let the worker count it, and read it."""
    asked = api.post(url, headers=who)
    assert asked.status_code == 202, asked.text
    worked()
    return api.get(url, headers=who)


def test_only_supervisors_run_reports(api: TestClient, mint: Mint, db_session: Session) -> None:
    allowed = {role for role, perms in ROLE_PERMISSIONS.items() if Permission.REPORT_RUN in perms}
    assert allowed == {Role.SUPERVISOR}
    assert {r for r, why in ROLE_PURPOSES.items() if Purpose.REPORTING in why} == {Role.SUPERVISOR}
    assert Purpose.REPORTING not in FTI_PURPOSES
    for url in READS:
        assert (api.get(url).status_code, api.post(url).status_code) == (401, 401)
        for role in Role:
            who = bearer(mint(sub=f"{role}-0001", roles=(role.value,)))
            ok = role is Role.SUPERVISOR
            # Nothing was counted yet: a supervisor is told so, anyone else is refused.
            assert api.get(url, headers=who).status_code == (204 if ok else 403), (url, role)
            assert api.post(url, headers=who).status_code == (202 if ok else 403), (url, role)


def test_a_read_is_recorded_for_reporting_with_nobody_in_it(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    """Whatever purpose the request came with, so a report can never see tax information."""
    asked = supervisor | {"X-Purpose-Of-Use": "eligibility_determination"}
    for url in READS:
        shown = counted(api, asked, url)
        assert shown.status_code == 200, shown.text
        assert "not a State or federal filing" in shown.json()["disclaimer"].replace("This is ", "")
    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "report").order_by(AuditEvent.seq)
    ).all()
    assert [e.fields for e in events] == [
        ["caseload"],
        ["fns_366b"],
        ["performance_indicators"],
        ["compliance"],
        ["eligibility_processing"],
        ["eligibility_processing_update"],
    ]
    for event in events:
        assert (event.actor_id, event.purpose) == ("supervisor-0001", Purpose.REPORTING)
        assert (event.subject_person_ids, event.resource_ids) == ([], [])


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("caseload?since=2026-02-01&until=2026-01-01", "since_after_until"),
        ("caseload?since=2026-01-01&until=2026-06-01", "period_too_long"),
        ("caseload?since=2999-01-01&until=2999-01-02", "period_not_over"),
        ("caseload?as_of=2026-01-01T00:00:00", "as_of_needs_offset"),
        ("caseload?as_of=2999-01-01T00:00:00Z", "as_of_in_future"),
        ("fns-366b?fiscal_year=2099&quarter=1", "period_not_over"),
        ("performance-indicators?year=2099&month=1", "period_not_over"),
        # November isn't over in Rhode Island until 5:00 a.m. UTC.
        ("performance-indicators?year=2025&month=11&as_of=2025-12-01T04:59:59Z", "period_not_over"),
    ],
)
def test_a_period_that_cannot_be_reported_is_refused(
    api: TestClient, supervisor: dict[str, str], db_session: Session, url: str, code: str
) -> None:
    for asked in (api.get, api.post):
        refused = asked(f"/v1/reports/{url}", headers=supervisor)
        assert (refused.status_code, refused.json()["detail"]) == (422, code)


def test_a_past_period_as_of_a_moment(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    url = "/v1/reports/performance-indicators?year=2025&month=11&as_of=2025-12-01T05:00:00Z"
    shown = counted(api, supervisor, url).json()
    assert (shown["since"], shown["until"]) == ("2025-11-01", "2025-11-30")
    assert shown["as_of"].startswith("2025-12-01")
    ranged = "/v1/reports/caseload?since=2025-11-01&as_of=2026-01-01T12:00:00Z"
    assert counted(api, supervisor, ranged).json()["until"] == "2025-11-30"


def test_every_report_is_labeled_in_demo_mode(
    api: TestClient, supervisor: dict[str, str], db_session: Session, demo_mode: DemoMode
) -> None:
    for on in (True, False):
        demo_mode(on)
        for url in READS:
            assert counted(api, supervisor, url).json()["demo"] is on


def test_an_application_decided_through_the_api(
    api: TestClient,
    worker: dict[str, str],
    supervisor: dict[str, str],
    reviewed: None,
    db_session: Session,
) -> None:
    """The services write what the reports read. Nothing that names the person comes back."""
    said = body()
    filed = file(api, worker, said)
    today = datetime.now(RHODE_ISLAND).date()
    since = (today - timedelta(days=60)).isoformat()
    url = f"/v1/reports/caseload?since={since}&until={today.isoformat()}"

    def msp() -> dict[str, Any]:
        shown = counted(api, supervisor, url)
        assert shown.status_code == 200, shown.text
        for private in (filed["application_id"], said["people"][0]["family_name"]):
            assert private not in shown.text
        return next(p for p in shown.json()["programs"] if p["program"] == "msp")

    assert (msp()["applications_waiting"], msp()["decided"]) == (1, 0)
    verify_all(db_session)
    [decided] = decide(api, worker, filed["application_id"], month="2026-12-01")
    assert decided["outcome"] == "pass"
    found = msp()
    assert (found["decided"], found["approved"], found["applications_waiting"]) == (1, 1, 0)
    assert found["days_to_decide_longest"] == (today - FILED).days


# -- what a report reads of each decision (docs/architecture/load-test.md) ----------------------


def test_what_was_concluded_is_what_the_whole_trace_says(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What a rule concluded is read some decisions at a time. It has to be what ``conclusions``
    reads from the trace, as far as reports read it (``REPORTED``), for every decision asked
    about."""
    monkeypatch.setattr(records_module, "AT_ONCE", 1)
    for month in ("2026-11-01", "2026-12-01"):
        decide(api, worker, file(api, worker, body())["application_id"], month=month)
    records = Records(db_session, datetime.now(UTC))
    rows = {r.id: r for r in db_session.scalars(select(Determination))}
    assert len(records.decisions) == len(rows) == 2
    assert records.concluded(records.decisions) == {
        i: {k: v for k, v in conclusions(r).items() if k in REPORTED} for i, r in rows.items()
    }
    assert records.traces(records.decisions) == {i: r.trace for i, r in rows.items()}
    assert all(conclusions(r) for r in rows.values())

    secret = [replace(d, fti=True) for d in records.decisions]
    assert records.concluded(secret) == records.traces(secret) == {}
