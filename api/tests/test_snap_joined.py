"""Someone who joins or leaves the household after it applied (#182):
docs/architecture/snap-changes.md."""

import uuid
from typing import Any

import pytest
from sqlalchemy import func, select

from app.core.audit import AuditAction
from app.models.application import SnapJoined
from app.models.audit import AuditEvent
from app.models.determinations import Determination, EligibilitySegment
from app.models.household import RelationshipType
from app.models.person import IdentifierType
from tests.clock import next_month, today
from tests.test_snap_determinations import (
    FILED,
    PROVED,
    URL,
    Body,
    Family,
    family,
    registered,
)
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

SSN_OF_THE_BABY = "987-41-0192"  # synthetic: a 9xx area with group 01-49 (app.synthetic)


def _join(family: Family, **changes: Any) -> Any:
    url = f"{URL}/{family.application}/joined"
    body = {
        "given_name": "Ola",
        "family_name": family.home["people"][0]["family_name"],
        "birth_date": today().isoformat(),
        "citizenship_status": "us_citizen",
        "disabled": False,
        "eats_together": True,
        "since": today().isoformat(),
        "reported_on": today().isoformat(),
    }
    return family.api.post(url, json=body | changes, headers=family.worker)


def _born(family: Family) -> uuid.UUID:
    """A baby born today, with everything the rules ask of her on record and proved."""
    response = _join(family)
    assert response.status_code == 201, response.text
    baby = uuid.UUID(response.json()["person_id"])
    family.people.add_identifier(baby, IdentifierType.SSN, SSN_OF_THE_BABY, PROVED, today())
    family.facts.record(baby, "snap_disqualification", {"disqualifications": []}, PROVED, today())
    for a in ("ana", "ben"):
        family.graph.relate(family.ids[a], baby, RelationshipType.PARENT, PROVED, today())
    family.session.commit()
    return baby


def _members(shown: Body) -> set[str]:
    """Who takes part."""
    roles = shown["values"]["member_roles"]
    return {p for p, role in roles.items() if role == "member"}


def _subjects(family: Family, shown: Body) -> set[uuid.UUID]:
    row = family.session.get_one(Determination, uuid.UUID(shown["determination_id"]))
    family.session.commit()
    return {row.person_id, *row.other_person_ids}


# -- someone joins --------------------------------------------------------------------------------


def test_a_baby_counts_from_the_month_after_she_is_born(family: Family) -> None:
    first = family.file().complete().determine()
    assert first["outcome"] == "pass"
    baby = _born(family)

    later = family.determine(month=next_month().isoformat())
    assert later["outcome"] == "pass", later["facts_needed"]
    assert str(baby) in _members(later)
    assert len(_members(later)) == len(_members(first)) + 1
    assert baby in _subjects(family, later)
    assert int(later["values"]["monthly_allotment"]) > int(first["values"]["monthly_allotment"])
    segments = family.session.scalars(
        select(EligibilitySegment).where(
            EligibilitySegment.person_id == baby,
            func.upper_inf(EligibilitySegment.recorded_period),
        )
    ).all()
    assert [s.period.lower for s in segments] == [next_month()]
    on_record = family.session.scalars(select(SnapJoined).where(SnapJoined.person_id == baby)).one()
    family.session.commit()
    assert (on_record.since, on_record.reported_on) == (today(), today())


def test_a_decision_for_an_earlier_month_leaves_her_out_completely(family: Family) -> None:
    family.file().complete()
    baby = _born(family)
    shown = family.determine()  # the month of application
    assert shown["outcome"] == "pass"
    assert baby not in _subjects(family, shown)
    assert str(baby) not in str(shown["trace"])


def test_who_joined_is_listed_with_their_name_and_audited(family: Family) -> None:
    family.file()
    response = _join(family)
    assert response.status_code == 201, response.text
    baby = response.json()["person_id"]
    found = family.api.get(f"{URL}/{family.application}/joined", headers=family.worker)
    assert found.status_code == 200, found.text
    (joined,) = found.json()["joined"]
    assert joined == {
        "person_id": baby,
        "given_name": "Ola",
        "family_name": family.home["people"][0]["family_name"],
        "birth_date": today().isoformat(),
        "since": today().isoformat(),
        "reported_on": today().isoformat(),
    }
    events = family.session.scalars(select(AuditEvent).where(AuditEvent.action == AuditAction.READ))
    shown = [e for e in events if uuid.UUID(baby) in e.subject_person_ids]
    family.session.commit()
    assert {e.resource_type for e in shown} >= {"person_name", "person_demographic", "snap_joined"}
    assert "Ola" not in str([e.fields for e in shown])


def test_her_answers_are_dated_from_the_day_she_joined(family: Family) -> None:
    family.file()
    baby = _join(family).json()["person_id"]
    url = f"{URL}/{family.application}/people/{baby}/ssn"
    said = {"answers": {"status": "applied"}, "reported_on": today().isoformat()}
    response = family.api.post(url, json=said, headers=family.worker)
    assert response.status_code == 200, response.text
    (record,) = response.json()["records"]
    assert (record["valid_from"], record["counts"]) == (today().isoformat(), False)

    on_record = family.api.get(f"{URL}/{family.application}/records", headers=family.worker)
    assert baby not in {r["person_id"] for r in on_record.json()["records"]}
    url = f"{URL}/{family.application}/records?on={today().isoformat()}"
    on_the_day = family.api.get(url, headers=family.worker)
    assert on_the_day.status_code == 200, on_the_day.text
    kinds = {r["kind"] for r in on_the_day.json()["records"] if r["person_id"] == baby}
    assert {"birth-date", "ssn", "immigration-status", "lives-together", "eats-together"} <= kinds


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"since": FILED.isoformat(), "birth_date": "2026-01-01"}, "change_not_after_application"),
        ({"since": "2026-10-01", "birth_date": "2026-01-01"}, "change_not_after_application"),
        ({"birth_date": next_month}, "born_after_joining"),  # worked out when the test runs
        ({"reported_on": FILED.isoformat()}, "reported_before_joining"),
        ({"given_name": None}, "missing"),
        ({"person_id": str(uuid.uuid4())}, "answers_conflict"),
    ],
)
def test_what_can_not_be_so_is_refused(
    family: Family, changes: dict[str, Any], problem: str
) -> None:
    family.file()
    changes = {k: v().isoformat() if callable(v) else v for k, v in changes.items()}
    response = _join(family, **changes)
    assert response.status_code == 422, response.text
    assert problem in response.text
    assert family.session.scalar(select(func.count()).select_from(SnapJoined)) == 0
    family.session.commit()


def test_someone_on_the_application_can_not_join_it_again(family: Family) -> None:
    family.file()
    who = {"person_id": str(family.ids["ben"]), "since": today().isoformat()}
    response = family.api.post(
        f"{URL}/{family.application}/joined",
        json={"eats_together": True, "reported_on": today().isoformat(), **who},
        headers=family.worker,
    )
    assert response.status_code == 422
    assert "already_on_application" in response.text
    nobody = {**who, "person_id": str(uuid.uuid4())}
    response = family.api.post(
        f"{URL}/{family.application}/joined",
        json={"eats_together": True, "reported_on": today().isoformat(), **nobody},
        headers=family.worker,
    )
    assert response.status_code == 422
    assert "person_not_found" in response.text


# -- someone leaves -------------------------------------------------------------------------------


def _leaves(family: Family, ref: str) -> None:
    on_record = family.api.get(f"{URL}/{family.application}/records", headers=family.worker)
    versions = {
        r["kind"]: r["version"]
        for r in on_record.json()["records"]
        if r["person_id"] == str(family.ids[ref])
    }
    for what in ("lives-together", "eats-together"):
        url = f"{URL}/{family.application}/people/{family.ids[ref]}/{what}"
        said = {
            "answers": {"together": False},
            "reported_on": today().isoformat(),
            "changed_on": today().isoformat(),
            "version": versions[what],
        }
        response = family.api.post(url, json=said, headers=family.worker)
        assert response.status_code == 200, response.text


def test_someone_who_leaves_is_out_from_the_month_after(family: Family) -> None:
    first = family.file().complete().determine()
    assert str(family.ids["ben"]) in _members(first)
    _leaves(family, "ben")
    # Without his part of the family, Ana's pay is over the limit for three, so this is asked.
    family.answer("snap_household", {"farmworker": False, "tanf_funded_service": True}, "ana")
    later = family.determine(month=next_month().isoformat())
    refs = {str(i): r for r, i in family.ids.items()}
    assert later["outcome"] == "pass", [
        (f["fact"], refs.get(f["person"], f["person"])) for f in later["facts_needed"]
    ]
    assert str(family.ids["ben"]) not in later["values"]["member_roles"]
    assert len(_members(later)) == len(_members(first)) - 1


# -- someone who takes part elsewhere -------------------------------------------------------------


def test_someone_still_certified_in_another_household_does_not_take_part_here(
    family: Family,
) -> None:
    other = Family(family.api, family.session, lambda **_: "")
    other.worker = family.worker
    other.file().at_home()
    # Their numbers would be the same as the first family's, since both come from one fixture.
    applied = {"status": "applied"}
    other.answer("ssn_status", applied)
    other.answer("snap_disqualification", {"disqualifications": []})
    other.answer("student_status", {"enrollment": "not_enrolled"}, "ana", "ben")
    other.answer("snap_household", {"farmworker": False}, "ana")
    other.interviewed()
    other.verify()
    approved = other.determine()
    assert approved["outcome"] == "pass", approved["facts_needed"]
    leo = other.ids["ben"]  # an adult, who moves in with the first family

    first = family.file().complete().determine()
    response = _join(
        family,
        person_id=str(leo),
        **dict.fromkeys(
            ("given_name", "family_name", "birth_date", "citizenship_status", "disabled")
        ),
    )
    assert response.status_code == 201, response.text
    # Someone unrelated lives with them now, so how each of them lives there is asked.
    for who in (family.ids["ana"], family.ids["ben"], leo):
        url = f"{URL}/{family.application}/people/{who}/living-situation"
        said = {"answers": {"arrangement": "none"}, "reported_on": today().isoformat()}
        response = family.api.post(url, json=said, headers=family.worker)
        assert response.status_code == 200, response.text
    later = family.determine(month=next_month().isoformat())
    refs = {str(i): r for r, i in family.ids.items()} | {str(leo): "newcomer"}
    assert later["outcome"] == "pass", [
        (f["fact"], refs.get(f["person"], f["person"])) for f in later["facts_needed"]
    ]
    assert later["values"]["member_roles"][str(leo)] == "nonmember"  # nothing of theirs counts
    assert "SNAP-IN-ANOTHER-HOUSEHOLD" in later["values"]["ineligible_members"][str(leo)]
    assert later["values"]["monthly_allotment"] == first["values"]["monthly_allotment"]
