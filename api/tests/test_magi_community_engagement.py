"""Community engagement on a MAGI application (#46), through the API as its own role: answers
on the application and after it, what the records on file show, and the notices of
noncompliance given. The rules themselves are tested in api/golden/magi/.

Every person here is from the generated synthetic households. Decisions are made today, before
July 2027, so an application filed now is held harmless (CMS SMD #26-006); the rule's clock after
that is in the golden cases.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.models.application import Application
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.household import FilingStatus
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.models.status import DisabilitySource, DisabilityType, FacilityType, MedicarePart
from app.rules import EvaluationDates, Outcome, Program
from app.rules.programs.magi.application import magi_application
from app.rules.programs.magi.community_engagement import (
    EngagementFacts,
    Exclusion,
    Hardship,
    NoticeGiven,
)
from app.services.community_engagement import EngagementReader, _birthday, _registrant, _traced
from app.services.determinations import DeterminationService, conclusions
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.household import HouseholdGraph
from app.services.magi_applications import MagiApplicationService
from app.services.status import StatusEvidence
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_magi_applications import (
    URL,
    alone,
    decided,
    file,
    ids,
    inputs,
    registered,
    reviewed,
)

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("reviewed")]
__all__ = ["registered", "reviewed"]  # fixtures


@pytest.fixture
def clerk(mint: Any) -> dict[str, str]:
    return bearer(mint(sub="worker-0001"))


JANUARY = "2027-01-01"  # the first month community engagement is a condition (435.559(a))
SAID = Provenance(source=EvidenceSource.SELF_ATTESTED)


def january(
    api: TestClient, clerk: dict[str, str], session: Session, created: dict[str, Any]
) -> dict[str, Any]:
    """Decide January 2027 for the father, once he said how he expects to file for 2027 (the
    form asks only about the year of the application) and everything on record is proved."""
    who = uuid.UUID(ids(created)["dad"])
    HouseholdGraph(session).record_filing_intent(
        who, 2027, FilingStatus.SINGLE, SAID, date(2026, 11, 4)
    )
    session.commit()
    verify_all(session)
    [row] = decided(api, clerk, created["application_id"], month=JANUARY)["determinations"]
    return row  # type: ignore[no-any-return]


def engaged(**answers: Any) -> dict[str, Any]:
    """The father alone, with what the application says about his community engagement."""
    return alone(community_engagement=answers)


def test_answers_on_the_application_are_read_for_the_month_before_it(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    """Filed November 4, 2026: October is the month assessed. 30 hours don't show it; filed
    before July 2027, nothing is decided against him for that."""
    created = file(api, clerk, engaged(months=[{"month": "2026-10-01", "work_hours": 30}]))
    row = january(api, clerk, db_session, created)
    assert row["outcome"] == "pass"
    values = row["values"]
    assert values["community_engagement"] == "held_harmless"
    assert values["community_engagement_assessment"] == "application"
    assert values["community_engagement_months"] == ["2026-10-01"]
    assert inputs(row)["hours[2026-10]"] == "30"


def test_answers_after_filing_show_it(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, alone())
    application, who = created["application_id"], ids(created)["dad"]
    answer = {
        "person_id": who,
        "source": "document",
        "months": [{"month": "2026-10-01", "work_hours": 50, "community_service_hours": 30}],
    }
    response = api.post(f"{URL}/{application}/community-engagement", json=answer, headers=clerk)
    assert response.status_code == 204, response.text
    row = january(api, clerk, db_session, created)
    assert row["values"]["community_engagement"] == "shown"
    assert inputs(row)["hours[2026-10]"] == "80"


def test_an_exclusion_answered_later_keeps_what_was_answered_before(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, engaged(exclusions={"seasonal_worker": False}))
    application, who = created["application_id"], ids(created)["dad"]
    answer = {"person_id": who, "source": "self_attested", "exclusions": {"medically_frail": True}}
    response = api.post(f"{URL}/{application}/community-engagement", json=answer, headers=clerk)
    assert response.status_code == 204, response.text
    row = january(api, clerk, db_session, created)
    assert row["values"]["community_engagement"] == "excluded"
    assert row["values"]["community_engagement_excluded_as"] == ["medically_frail"]
    rows = db_session.scalars(
        select(PersonFact).where(
            PersonFact.person_id == uuid.UUID(who),
            PersonFact.fact_type_code == "community_engagement_exclusion",
        )
    ).all()
    newest = max(rows, key=lambda r: cast(datetime, r.recorded_period.lower))
    answered = {k: v for k, v in current_attributes(newest).items() if v is not None}
    assert answered == {"seasonal_worker": False, "medically_frail": True}


def test_an_indian_is_excluded_from_the_application_answer(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, alone(indian_health_eligible=True))
    row = january(api, clerk, db_session, created)
    assert row["values"]["community_engagement_excluded_as"] == ["indian"]


def test_someone_already_in_the_adult_group_is_not_assessed_again_during_the_period(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, alone(indian_health_eligible=False))
    verify_all(db_session)
    first = decided(api, clerk, created["application_id"])
    assert first["granted"]  # November 2026 to November 2027, before the requirement
    row = january(api, clerk, db_session, created)
    assert row["values"]["community_engagement"] == "not_assessed"
    assert row["values"]["community_engagement_assessment"] == "none"


def test_nothing_about_it_is_read_for_a_month_before_2027(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, alone())
    verify_all(db_session)
    [row] = decided(api, clerk, created["application_id"])["determinations"]
    assert "community_engagement" not in row["values"]
    stored = DeterminationService(db_session).replay(uuid.UUID(row["determination_id"]))
    assert stored.identical


def test_what_is_refused(api: TestClient, clerk: dict[str, str], mint: Any) -> None:
    created = file(api, clerk, alone())
    application, who = created["application_id"], ids(created)["dad"]
    path = f"{URL}/{application}/community-engagement"
    stranger = {"person_id": str(uuid.uuid4()), "source": "document"}
    assert api.post(path, json=stranger, headers=clerk).status_code == 404
    unknown = f"{URL}/{uuid.uuid4()}/community-engagement"
    assert api.post(unknown, json=stranger, headers=clerk).status_code == 404
    for month in (
        {"month": "2026-10-02", "work_hours": 80},  # not a month's first day
        {"month": "2026-10-01", "credit_hours": 3},  # credit hours without school part time
        {"month": "2026-10-01", "hardship": ["inpatient", "inpatient"]},
        {"month": "2026-10-01", "work_hours": 745},  # more hours than a month has
    ):
        said = {"person_id": who, "source": "document", "months": [month]}
        assert api.post(path, json=said, headers=clerk).status_code == 422
    twice = {"person_id": who, "source": "document", "months": [{"month": "2026-10-01"}] * 2}
    assert api.post(path, json=twice, headers=clerk).status_code == 422
    auditor = bearer(mint(sub="auditor-0001", roles=["auditor"]))
    said = {"person_id": who, "source": "document"}
    assert api.post(path, json=said, headers=auditor).status_code == 403


def test_the_records_on_file_are_checked_before_anyone_is_asked(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    """42 CFR 435.557(c)(1): disability findings, stays and Medicare on record, and hourly
    pay, without the person saying anything about community engagement."""
    created = file(
        api,
        clerk,
        alone()
        | dict(
            income=[
                {
                    "person": "dad",
                    "type": "wages",
                    "amount": "15.00",
                    "frequency": "hourly",
                    "hours_per_week": "20",
                }
            ]
        ),
    )
    who = uuid.UUID(ids(created)["dad"])
    status = StatusEvidence(db_session)
    status.record_disability(
        who,
        DisabilityType.DISABLED,
        DisabilitySource.VETERANS_AFFAIRS,
        SAID,
        date(2026, 1, 1),
        va_rating_percent=100,
    )
    status.admit(who, FacilityType.HOSPITAL, "Synthetic General", SAID, date(2026, 10, 10))
    status.record_medicare(
        who, MedicarePart.A, SAID, date(2026, 9, 20), date(2026, 9, 30), premium_free=True
    )
    db_session.commit()
    facts = _read(db_session, created["application_id"], date(2027, 1, 1))
    assert facts.exclusions[Exclusion.DISABLED_VETERAN].value is True
    months = {m.month: m for m in facts.months}
    # The 3 months a State may assess at most (435.556(a)(1)), and the 3 before them in which an
    # inmate is deemed (435.553(b)); the rule takes the one Rhode Island assesses.
    assert list(months) == [date(2026, m, 1) for m in range(5, 11)]
    assert Hardship.INPATIENT in months[date(2026, 10, 1)].hardship
    assert months[date(2026, 9, 1)].medicare is True  # for part of the month
    assert months[date(2026, 10, 1)].medicare is False
    assert months[date(2026, 10, 1)].weekly_work_hours is None  # before the income began


def test_frailty_inmates_and_treatment_on_record(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, alone())
    who = uuid.UUID(ids(created)["dad"])
    status = StatusEvidence(db_session)
    status.record_disability(
        who, DisabilityType.DISABLED, DisabilitySource.SSA, SAID, date(2026, 1, 1)
    )
    jail = status.admit(
        who,
        FacilityType.CORRECTIONAL,
        "Synthetic County Jail",
        SAID,
        date(2026, 10, 5),
        pending_disposition=True,
    )
    db_session.commit()
    status.discharge(jail, date(2026, 10, 20), SAID)
    db_session.commit()
    status.admit(
        who, FacilityType.SUBSTANCE_USE_TREATMENT, "Synthetic Recovery", SAID, date(2026, 12, 2)
    )
    facts_service = PersonFactService(db_session)
    facts_service.record(
        who, "snap_work_status", {"complying_with_ri_works": True}, SAID, date(2026, 11, 4)
    )
    facts_service.record(who, "disability_benefit", {"benefit": "ssi"}, SAID, date(2026, 11, 4))
    db_session.commit()
    facts = _read(db_session, created["application_id"], date(2027, 1, 1))
    found = {k for k, v in facts.exclusions.items() if v.value}
    assert found == {
        Exclusion.MEDICALLY_FRAIL,
        Exclusion.TREATMENT_PROGRAM,
        Exclusion.TANF_COMPLIANT,
    }  # out of jail by then
    months = {m.month: m for m in facts.months}
    assert Exclusion.INMATE in months[date(2026, 10, 1)].excluded


def test_a_notice_of_noncompliance_given_is_read_with_its_months(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    """A decision dated after the hold-harmless period, made from the evidence: it asks, and
    the day its notice was given starts the days to answer."""
    created = file(api, clerk, alone())
    application_id = uuid.UUID(created["application_id"])
    who = uuid.UUID(ids(created)["dad"])
    HouseholdGraph(db_session).record_filing_intent(
        who, 2027, FilingStatus.SINGLE, SAID, date(2026, 11, 4)
    )
    db_session.commit()
    verify_all(db_session)
    service = MagiApplicationService(db_session)
    application = db_session.get(Application, application_id)
    assert application is not None
    known_at = db_session.scalars(select(func.now())).one()
    _, facts = service.decision_input(application, [who], known_at, date(2027, 7, 1))
    # Read for a month of any version of the rule, not only of the first (#364).
    assert facts.engagement is not None
    assert facts.engagement[str(who)].person == str(who)
    asking = facts.model_copy(
        update={"applicant": str(who), "engagement": {str(who): EngagementFacts(person=str(who))}}
    )
    row = DeterminationService(db_session).determine(
        magi_application,
        asking,
        person_id=who,
        dates=EvaluationDates(
            application_date=date(2027, 7, 6),
            benefit_month=date(2027, 7, 1),
            decision_date=date(2027, 7, 12),
        ),
        evidence_as_of=known_at,
        application_id=application_id,
        other_person_ids=[who],
    )
    assert row.outcome.value == "unknown"
    assert conclusions(row)["community_engagement_asked"] is True
    db_session.add(
        NoticeDelivery(
            determination_id=row.id,
            person_id=who,
            other_person_ids=[who],
            language="en",
            wording_version=1,
            kind="pending",
            method=DeliveryMethod.BY_MAIL,
            given_on=date(2026, 12, 19),
            created_by="test-suite",
        )
    )
    db_session.commit()
    later = datetime.now(UTC)
    found = EngagementReader(service)._notices(application, who, later)
    assert found == [NoticeGiven(months=[date(2027, 6, 1)], given_on=date(2026, 12, 19))]


def test_a_leap_day_birthday() -> None:
    assert _birthday(date(2008, 2, 29), 19) == date(2027, 2, 28)
    assert _birthday(date(2008, 3, 1), 19) == date(2027, 3, 1)


def _read(session: Session, application_id: str, month: date) -> EngagementFacts:
    service = MagiApplicationService(session)
    application = session.get(Application, uuid.UUID(application_id))
    assert application is not None
    known_at = session.scalars(select(func.now())).one()
    people = [p.person_id for p in service.get(application.id)[1]]
    _, facts = service.decision_input(application, people, known_at, month)
    assert facts.engagement is not None
    [found] = facts.engagement.values()
    return found


def test_a_month_said_again_is_corrected_in_place(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, engaged(months=[{"month": "2026-10-01", "work_hours": 30}]))
    application, who = created["application_id"], ids(created)["dad"]
    again = {
        "person_id": who,
        "source": "document",
        "months": [{"month": "2026-10-01", "work_program_hours": 80}],
    }
    path = f"{URL}/{application}/community-engagement"
    assert api.post(path, json=again, headers=clerk).status_code == 204
    row = january(api, clerk, db_session, created)
    assert row["values"]["community_engagement"] == "shown"
    assert "work_hours[2026-10]" not in inputs(row)  # the month as said now, not added to


def test_a_va_total_disability_benefit_excludes(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    created = file(api, clerk, alone())
    who = uuid.UUID(ids(created)["dad"])
    PersonFactService(db_session).record(
        who, "disability_benefit", {"benefit": "va_total_disability"}, SAID, date(2026, 11, 4)
    )
    db_session.commit()
    facts = _read(db_session, created["application_id"], date(2027, 1, 1))
    assert facts.exclusions[Exclusion.DISABLED_VETERAN].value is True
    assert Exclusion.MEDICALLY_FRAIL not in facts.exclusions


def _snap_trace(person: str, registrant: bool | None) -> dict[str, Any]:
    """A stored SNAP trace with one member's work registration, and its certification."""

    def node(rule: str | None, inputs: list[tuple[str, Any]], *children: Any) -> dict[str, Any]:
        return {
            "rule": {"id": rule} if rule else None,
            "inputs": [{"name": n, "value": v} for n, v in inputs],
            "children": list(children),
        }

    registration = node(
        "snap.work_registration",
        [("person", person)],
        node(None, [("work_registrant", registrant)]),
    )
    return node(
        "snap.eligibility",
        [("certification_end", "2027-04-30")],
        node("snap.work_registration", [("person", "someone else")]),
        registration,
    )


def test_a_snap_work_registrant_is_found_in_the_snap_decision() -> None:
    trace = _snap_trace("p1", True)
    assert _registrant(trace, "p1") is True
    assert _registrant(_snap_trace("p1", False), "p1") is False
    assert _registrant(trace, "p2") is None
    assert _traced(trace, "certification_end") == "2027-04-30"
    assert _traced(trace, "nothing") is None


def test_an_approved_snap_decision_excludes_a_work_registrant(
    api: TestClient, clerk: dict[str, str], db_session: Session
) -> None:
    """42 CFR 435.554(c)(7): in a household getting SNAP, and not exempt from its work rules."""
    created = file(api, clerk, alone())
    who = uuid.UUID(ids(created)["dad"])
    now = db_session.scalars(select(func.now())).one()
    db_session.add(
        Determination(
            person_id=who,
            other_person_ids=[who],
            program=Program.SNAP,
            rule_id="snap.eligibility",
            rule_version=1,
            dates={"benefit_month": "2026-11-01", "application_date": "2026-11-04"},
            evidence_as_of=now,
            params_as_of=now,
            param_snapshot_hash="0" * 64,
            draft_parameters=[],
            ruleset_fingerprint="0" * 64,
            input_type="SnapEligibilityFacts",
            outcome=Outcome.PASS,
            reason_codes=[],
            public_input={},
            public_input_hash="0" * 64,
            public_trace=_snap_trace(str(who), True),
            public_trace_hash="0" * 64,
            created_by="test-suite",
        )
    )
    db_session.commit()
    facts = _read(db_session, created["application_id"], date(2027, 1, 1))
    assert facts.exclusions[Exclusion.SNAP_WORK_REGISTRANT].value is True
    months = {m.month: m for m in facts.months}
    assert Exclusion.SNAP_WORK_REGISTRANT not in months[date(2026, 10, 1)].excluded  # before it
