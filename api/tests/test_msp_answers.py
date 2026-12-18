"""Answers recorded on a Medicare Savings Program application after it was filed: a person's
Medicare, and the income and resources of an Extra Help lead that came without them.
Docs: docs/architecture/msp-application.md#answers-after-filing.
"""

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.audit import AuditEvent
from app.models.facts import PersonFact
from app.models.financial import Income
from app.models.status import MedicareEntitlement, MedicarePart
from tests.auth_helpers import bearer
from tests.test_lis_leads import lead, take
from tests.test_msp_applications import (  # noqa: F401 (fixtures)
    URL,
    Mint,
    _person,
    body,
    decide,
    file,
    inputs,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db


def answers(api: TestClient, worker: dict[str, str], application: str) -> dict[str, Any]:  # noqa: F811
    response = api.get(f"{URL}/{application}/answers", headers=worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def medicare(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    application: str,
    person: str,
    status: int = 200,
    **said: Any,
) -> dict[str, Any]:
    response = api.post(
        f"{URL}/{application}/people/{person}/medicare",
        json={"proof": "self_attested"} | said,
        headers=worker,
    )
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def test_part_a_nobody_answered_is_recorded_and_decided_on(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    created = file(api, worker, body(people=[_person("ann", 0, part_a=None, part_b=None)]))
    application = created["application_id"]
    ann = created["people"][0]["person_id"]
    [person] = answers(api, worker, application)["people"]
    assert (person["part_a"], person["part_b"], person["applying"]) == (None, None, True)
    [decided] = decide(api, worker, application, month="2026-12-01")
    assert decided["outcome"] == "unknown"

    shown = medicare(
        api, worker, application, ann, part_a="premium_free", part_b=True, proof="cms_data"
    )
    assert (shown["people"][0]["part_a"], shown["people"][0]["part_b"]) == ("premium_free", True)
    rows = db_session.scalars(select(MedicareEntitlement)).all()
    assert {(r.part, r.source, r.verification_status) for r in rows} == {
        (MedicarePart.A, EvidenceSource.CMS_MMA, VerificationStatus.VERIFIED),
        (MedicarePart.B, EvidenceSource.CMS_MMA, VerificationStatus.VERIFIED),
    }
    assert all(r.valid_period.lower == date(2026, 11, 4) for r in rows)
    [decided] = decide(api, worker, application, month="2026-12-01")
    assert inputs(decided)["part_a"] is True
    assert decided["values"]["msp_group"] == "qmb"


def test_no_part_a_and_buying_it_after_work(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    created = file(api, worker, body(people=[_person("ann", 0, part_a=None, part_b=None)]))
    application, ann = created["application_id"], created["people"][0]["person_id"]
    # Buying Part A needs someone without it.
    refused = medicare(api, worker, application, ann, 409, may_buy_part_a_after_work=True)
    assert refused["detail"][0]["type"] == "answers_conflict"
    shown = medicare(api, worker, application, ann, part_a="none", may_buy_part_a_after_work=False)
    assert shown["people"][0]["part_a"] == "none"
    assert shown["people"][0]["may_buy_part_a_after_work"] is False
    [decided] = decide(api, worker, application, month="2026-12-01")
    assert decided["outcome"] == "fail"
    assert "MSP-NO-MEDICARE" in decided["reason_codes"]
    # The earlier answers stay in the history: one fact, corrected.
    versions = db_session.scalars(select(PersonFact).where(PersonFact.person_id == ann)).all()
    assert len({v.fact_id for v in versions}) == 1 and len(versions) == 2
    # Part A found later replaces the "no", and buying it no longer applies.
    shown = medicare(api, worker, application, ann, part_a="bought", proof="document")
    assert shown["people"][0]["part_a"] == "bought"
    assert shown["people"][0]["may_buy_part_a_after_work"] is None


def test_an_answer_against_a_medicare_record_is_refused(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
    db_session: Session,
) -> None:
    created = file(api, worker, body())  # Part A premium-free and Part B
    application, ann = created["application_id"], created["people"][0]["person_id"]
    before = db_session.scalar(select(func.count()).select_from(PersonFact))
    for said, where in (({"part_a": "none"}, "part_a"), ({"part_b": False}, "part_b")):
        refused = medicare(api, worker, application, ann, 409, **said)
        assert refused["detail"][0] == {
            "type": "on_record",
            "loc": ["body", where],
            "msg": refused["detail"][0]["msg"],
        }
    assert db_session.scalar(select(func.count()).select_from(PersonFact)) == before
    # Part B for drugs alone needs Part B, which is on record here.
    shown = medicare(api, worker, application, ann, part_b_immunosuppressive_only=True)
    assert shown["people"][0]["part_b_immunosuppressive_only"] is True


def test_part_b_for_drugs_alone_needs_part_b(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
) -> None:
    created = file(api, worker, body(people=[_person("ann", 0, part_b=None)]))
    application, ann = created["application_id"], created["people"][0]["person_id"]
    refused = medicare(api, worker, application, ann, 409, part_b_immunosuppressive_only=True)
    assert refused["detail"][0]["type"] == "answers_conflict"
    shown = medicare(api, worker, application, ann, part_b=True, part_b_immunosuppressive_only=True)
    assert shown["people"][0]["part_b"] is True


@pytest.mark.parametrize(
    ("said", "code"),
    [
        ({}, "nothing_answered"),
        ({"part_b": False, "part_b_immunosuppressive_only": True}, "answers_conflict"),
        ({"part_a": "bought", "may_buy_part_a_after_work": True}, "answers_conflict"),
        ({"part_a": "maybe"}, "literal_error"),
    ],
)
def test_answers_that_contradict_themselves_are_refused(
    said: dict[str, Any],
    code: str,
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
) -> None:
    created = file(api, worker, body())
    application, ann = created["application_id"], created["people"][0]["person_id"]
    refused = medicare(api, worker, application, ann, 422, **said)
    assert code in {e["type"] for e in refused["detail"]}


def test_someone_not_on_it_or_an_unknown_application(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
) -> None:
    created = file(api, worker, body())
    application = created["application_id"]
    other = file(api, worker, body())["people"][0]["person_id"]
    medicare(api, worker, application, other, 404, part_b=True)
    unknown = "00000000-0000-4000-8000-000000000000"
    medicare(api, worker, unknown, other, 404, part_b=True)
    assert api.get(f"{URL}/{unknown}/answers", headers=worker).status_code == 404


def test_figures_of_a_lead_without_them(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    done = take(db_session, lead(stopped_at_question_3=True))
    application = str(done.application_id)
    shown = answers(api, worker, application)
    assert shown["figures_reported"] is False
    applicant = shown["people"][0]["person_id"]
    medicare(api, worker, application, applicant, part_a="premium_free", proof="cms_data")
    [decided] = decide(api, worker, application, month="2026-10-01")
    assert decided["outcome"] == "unknown"

    said = {
        "income": [
            {
                "person": "applicant",
                "type": "social_security",
                "amount": "1100.00",
                "frequency": "monthly",
            }
        ],
        "resources": [{"owners": ["applicant"], "type": "savings", "value": "30000.00"}],
        "proof": "document",
    }
    response = api.post(f"{URL}/{application}/figures", json=said, headers=worker)
    assert response.status_code == 200, response.text
    assert response.json()["figures_reported"] is True
    [income] = db_session.scalars(select(Income)).all()
    assert (income.source, income.verification_status) == (
        EvidenceSource.DOCUMENT,
        VerificationStatus.VERIFIED,
    )
    [decided] = decide(api, worker, application, month="2026-10-01")
    # Resources over every group's limit, as the person said at question 3.
    assert decided["outcome"] == "fail"
    # Recorded once: a second time is a change.
    again = api.post(f"{URL}/{application}/figures", json=said, headers=worker)
    assert again.status_code == 409
    assert again.json()["detail"][0]["type"] == "figures_on_record"


@pytest.mark.parametrize(
    ("changes", "status", "code"),
    [
        (
            {
                "income": [
                    {"person": "bo", "type": "wages", "amount": "1.00", "frequency": "monthly"}
                ]
            },
            409,
            "unknown_ref",
        ),
        ({"resources": [{"owners": ["bo"], "type": "cash", "value": "1.00"}]}, 409, "unknown_ref"),
        (
            {
                "resources": [
                    {"owners": ["applicant", "applicant"], "type": "cash", "value": "1.00"}
                ]
            },
            422,
            "same_person",
        ),
        (
            {
                "income": [
                    {
                        "person": "applicant",
                        "type": "rental",
                        "amount": "1.00",
                        "frequency": "monthly",
                    }
                ]
            },
            422,
            "not_taken_yet",
        ),
    ],
)
def test_figures_that_cant_be_recorded(
    changes: dict[str, Any],
    status: int,
    code: str,
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
    db_session: Session,
) -> None:
    done = take(db_session, lead(stopped_at_question_3=True))
    said = {"income": [], "resources": [], "proof": "self_attested"} | changes
    response = api.post(f"{URL}/{done.application_id}/figures", json=said, headers=worker)
    assert response.status_code == status, response.text
    assert code in {e["type"] for e in response.json()["detail"]}
    assert answers(api, worker, str(done.application_id))["figures_reported"] is False


def test_figures_of_an_application_that_has_them_are_a_change(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
) -> None:
    application = file(api, worker, body())["application_id"]
    response = api.post(
        f"{URL}/{application}/figures",
        json={"income": [], "resources": [], "proof": "self_attested"},
        headers=worker,
    )
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "figures_on_record"


def test_only_staff_who_record_evidence_and_every_read_is_audited(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    mint: Mint,
    registered: None,  # noqa: F811
    db_session: Session,
) -> None:
    created = file(api, worker, body())
    application, ann = created["application_id"], created["people"][0]["person_id"]
    assister = bearer(mint(sub="assister-0001", roles=["assister"]))
    assert api.get(f"{URL}/{application}/answers", headers=assister).status_code == 403
    refused = api.post(
        f"{URL}/{application}/people/{ann}/medicare",
        json={"part_b": True, "proof": "self_attested"},
        headers=assister,
    )
    assert refused.status_code == 403
    answers(api, worker, application)
    shown = db_session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "medicare_entitlement")
    ).all()
    assert any(e.fields == ["part", "premium_free"] for e in shown)


def test_part_a_the_person_said_is_proved_and_an_answer_on_record_changes_nothing(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
    db_session: Session,
) -> None:
    created = file(api, worker, body())  # Part A premium-free and Part B, as said
    application, ann = created["application_id"], created["people"][0]["person_id"]
    facts = db_session.scalar(select(func.count()).select_from(PersonFact))
    medicare(api, worker, application, ann, part_b=True)  # on record already
    assert db_session.scalar(select(func.count()).select_from(PersonFact)) == facts
    medicare(api, worker, application, ann, part_a="premium_free", proof="cms_data")
    [current] = db_session.scalars(
        select(MedicareEntitlement).where(
            MedicareEntitlement.part == MedicarePart.A,
            func.upper_inf(MedicareEntitlement.recorded_period),
        )
    ).all()
    assert (current.source, current.verification_status) == (
        EvidenceSource.CMS_MMA,
        VerificationStatus.VERIFIED,
    )
    versions = db_session.scalars(
        select(MedicareEntitlement).where(MedicareEntitlement.fact_id == current.fact_id)
    ).all()
    assert len(versions) == 2  # what the person said stays in the history


def test_what_was_proved_is_never_lost(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    registered: None,  # noqa: F811
    db_session: Session,
) -> None:
    created = file(api, worker, body())  # Part A premium-free and Part B, as said
    application, ann = created["application_id"], created["people"][0]["person_id"]

    def current(part: MedicarePart) -> MedicareEntitlement:
        return db_session.scalars(
            select(MedicareEntitlement).where(
                MedicareEntitlement.part == part,
                func.upper_inf(MedicareEntitlement.recorded_period),
            )
        ).one()

    # Proof of Part B the person said they had.
    medicare(api, worker, application, ann, part_b=True, proof="cms_data")
    assert current(MedicarePart.B).verification_status == VerificationStatus.VERIFIED
    medicare(api, worker, application, ann, part_a="premium_free", proof="document")
    versions = db_session.scalar(select(func.count()).select_from(MedicareEntitlement))
    # Saying it again, or less, changes nothing proved.
    medicare(api, worker, application, ann, part_a="premium_free", part_b=True)
    refused = medicare(api, worker, application, ann, 409, part_a="bought")
    assert refused["detail"][0]["type"] == "on_record"
    assert db_session.scalar(select(func.count()).select_from(MedicareEntitlement)) == versions
    db_session.expire_all()
    assert current(MedicarePart.B).verification_status == VerificationStatus.VERIFIED
    # Other proof may correct it.
    shown = medicare(api, worker, application, ann, part_a="bought", proof="cms_data")
    assert shown["people"][0]["part_a"] == "bought"
