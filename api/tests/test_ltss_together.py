"""Long-term care asked for on the one application (#42), what is left open and answered later,
and couples who both need care, through the API as its own role.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.temporal import VerificationStatus
from app.models.application import Application
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import Expense
from app.reports.records import Records
from app.services.person_case import kinds_of
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_one_application import (
    FILED,
    SNAP,
    Body,
    Mint,
    _person,
    file,
    household,
    refusals,
    reviewed,
    worker,
)

__all__ = ["reviewed", "worker"]  # fixtures

pytestmark = pytest.mark.db

LTSS = "/v1/ltss/applications"
MEDICARE = {"part_a": "premium_free", "part_b": True}
HIGHEST = {"level": "highest", "assessed_by": "eohhs", "assessed_on": "2026-10-20"}


def care(**changes: Any) -> Body:
    return {
        "setting": "nursing_facility",
        "level_of_care": HIGHEST,
        "medical_expenses": "0",
        "transfers": [],
    } | changes


def someone(ref: str, n: int, **answers: Any) -> Body:
    return _person(ref, n, birth_date="1945-02-10", medicare=MEDICARE) | answers


def ann(**changes: Any) -> Body:
    """Ann, 81, alone, asks for care in a nursing facility."""
    person = someone("ann", 1, applying_for=["ltss"], ltss=care(**changes.pop("ltss", {})))
    return (
        household(
            applicant="ann",
            people=[person],
            relationships=[],
            living_together=[],
            income=[pension("ann", "1500.00")],
            resources=[{"owners": ["ann"], "type": "checking", "value": "3000.00"}],
            snap=None,
        )
        | changes
    )


def pension(who: str, amount: str) -> Body:
    return {"person": who, "type": "social_security", "amount": amount, "frequency": "monthly"}


def couple(*, bo: Body | None = None, ann_ltss: Body | None = None, **changes: Any) -> Body:
    """Ann in a nursing facility and Bo, who lives elsewhere: ``bo`` is his care, if he asks."""
    people = [
        someone("ann", 1, applying_for=["ltss"], ltss=care(**(ann_ltss or {}))),
        someone("bo", 3, applying_for=["ltss"], ltss=bo)
        if bo
        else _person("bo", 3, birth_date="1945-02-10"),
    ]
    return ann(
        people=people,
        relationships=[{"kind": "spouse", "a": "ann", "b": "bo"}],
        income=[pension("ann", "1500.00"), pension("bo", "1200.00")],
        **changes,
    )


def applications(filed: Body, kind: str = "ltss") -> dict[str, str]:
    """The applications of a kind, by the ref of their applicant."""
    refs = {p["person_id"]: p["ref"] for p in filed["people"]}
    return {
        refs[a["applicant"]]: a["application_id"]
        for a in filed["applications"]
        if a["kind"] == kind
    }


def decide(api: TestClient, worker: dict[str, str], application: str, **how: Any) -> Body:
    response = api.post(f"{LTSS}/{application}/determine", json=how or None, headers=worker)
    assert response.status_code == 201, response.text
    [decided] = response.json()["determinations"]
    return decided  # type: ignore[no-any-return]


def taken(session: Session, decided: Body) -> Body:
    row = session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    return row.input_snapshot


def open_facts(session: Session, decided: Body) -> set[str]:
    row = session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None

    def walk(node: Body) -> set[str]:
        here = {i["name"] for i in node["inputs"] if i["value"] is None}
        return here.union(*(walk(c) for c in node["children"]))

    return walk(row.trace)


def answer(api: TestClient, worker: dict[str, str], application: str, **said: Any) -> Any:
    body = {"proof": "document"} | said
    return api.post(f"{LTSS}/{application}/answers", json=body, headers=worker)


# -- filing -------------------------------------------------------------------------------


def test_it_is_filed_with_the_others_and_decided_as_ltss(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    filed = file(api, worker, ann())
    assert [(a["kind"], a["waiting"]) for a in filed["applications"]] == [("ltss", [])]
    application = applications(filed)["ann"]
    assert decide(api, worker, application)["outcome"] == "pending_verification"
    verify_all(db_session)
    response = api.post(f"{LTSS}/{application}/determine", headers=worker).json()
    assert response["determinations"][0]["outcome"] == "pass"
    assert [g["eligibility_group"] for g in response["granted"]] == ["ltss"]


def test_ead_and_ltss_asked_by_one_person_are_told_apart(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = ann()
    body["people"][0]["applying_for"] = ["ead", "ltss"]
    filed = file(api, worker, body)
    assert [a["kind"] for a in filed["applications"]] == ["ead", "ltss"]
    read = api.get(f"/v1/applications/{filed['filing_id']}", headers=worker).json()
    assert [a["kind"] for a in read["applications"]] == ["ead", "ltss"]
    ead, ltss = (a["application_id"] for a in filed["applications"])
    for url, mine, other in (("ead", ead, ltss), ("ltss", ltss, ead)):
        assert api.get(f"/v1/{url}/applications/{mine}", headers=worker).status_code == 200
        assert api.get(f"/v1/{url}/applications/{other}", headers=worker).status_code == 404
        listed = api.get(f"/v1/{url}/applications", headers=worker).json()["applications"]
        assert [a["application_id"] for a in listed] == [mine]
    rows = list(db_session.scalars(select(Application)))
    assert {str(k): v for k, v in kinds_of(db_session, rows).items()} == {ead: "ead", ltss: "ltss"}
    now = rows[0].created_at
    reported = Records(db_session, now).applications
    assert {str(k): v.kind for k, v in reported.items()} == {ead: "ead", ltss: "ltss"}


def test_the_costs_snap_asks_about_are_not_its_own(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """SNAP's medical costs are counted its own way, and may be weekly: neither added to this
    application's own, nor in the way of deciding it."""
    costs = [
        {"type": "medical", "amount": "500.00", "frequency": "weekly", "paid_by": "ann"},
        {"type": "rent", "amount": "900.00", "frequency": "monthly", "paid_by": "ann"},
    ]
    share = {
        "ssi_1619b": False,
        "dependent_family": False,
        "facility": {"name": "Synthetic Care Center", "admitted_on": "2026-10-05"},
        "expenses": [{"person": "ann", "type": "health_insurance_premium", "amount": "20.00"}],
    }
    snap = SNAP | {"expenses": costs, "purchase_and_prepare_together": [["ann"]]}
    body = ann(snap=snap, ltss={"medical_expenses": "35.00", "share": share})
    filed = file(api, worker, body)
    decided = decide(api, worker, applications(filed)["ann"])
    said = taken(db_session, decided)
    assert said["medical_expenses"] == "35.00"
    assert said["share"]["health_coverage_costs"] == "20.00"
    assert said["share"]["home"] is None
    assert len(list(db_session.scalars(select(Expense)))) == 2


@pytest.mark.parametrize(
    ("change", "where", "code"),
    [
        ({"ltss": None}, ["ltss"], "answer_needed"),
        ({"applying_for": ["ead"]}, ["ltss"], "not_asked"),
        (
            {"ltss": care(retroactive_from="2026-09-02")},
            ["ltss", "retroactive_from"],
            "first_day",
        ),
        (
            {"ltss": care(level_of_care={"level": "icf_iid", "assessed_by": "eohhs"})},
            ["ltss", "level_of_care", "assessed_by"],
            "answers_conflict",
        ),
        (
            {
                "ltss": care(
                    transfers=[
                        {"by": "zed", "transferred_on": "2025-01-02", "equity_value": "1.00"}
                    ]
                )
            },
            ["ltss", "transfers", 0, "by"],
            "unknown_ref",
        ),
    ],
)
def test_what_is_refused_points_at_the_persons_answers(
    api: TestClient, worker: dict[str, str], change: Body, where: list[Any], code: str
) -> None:
    body = ann()
    body["people"][0] |= change
    assert (code, ["people", 0, *where]) in refusals(api, worker, body)


def test_what_they_own_is_needed(api: TestClient, worker: dict[str, str]) -> None:
    assert refusals(api, worker, ann(resources=None)) == [("answer_needed", ["resources"])]


# -- couples ------------------------------------------------------------------------------


def test_a_spouse_who_lives_elsewhere_is_the_spouse_at_home(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    joint = [{"owners": ["ann", "bo"], "type": "checking", "value": "30000.00"}]
    filed = file(api, worker, couple(resources=joint))
    [application] = applications(filed).values()
    said = taken(db_session, decided := decide(api, worker, application))
    assert said["community_spouse"] is not None and said["spouse_applying"] is None
    assert decided["outcome"] == "pending_verification"  # the allowance covers it


def test_when_both_ask_each_is_decided_alone_on_their_share(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """210-RICR-50-00-8 section 8.4(A)(13): neither is the spouse at home. Ann's half of the
    joint account and her own are within the limit; Bo's are not."""
    owned = [
        {"owners": ["ann", "bo"], "type": "checking", "value": "6000.00"},
        {"owners": ["ann"], "type": "savings", "value": "900.00"},
        {"owners": ["bo"], "type": "savings", "value": "1500.00"},
    ]
    filed = file(api, worker, couple(bo=care(setting="home_and_community"), resources=owned))
    mine = applications(filed)
    assert set(mine) == {"ann", "bo"}
    hers, his = decide(api, worker, mine["ann"]), decide(api, worker, mine["bo"])
    for decided in (hers, his):
        said = taken(db_session, decided)
        assert said["community_spouse"] is None and said["spouse_applying"] is not None
        assert {i["person"] for i in said["income"]} == {said["applicant"]}
    # Each of them has one record of answers, not one for each application.
    answers = select(PersonFact).where(PersonFact.fact_type_code == "ltss_answers")
    assert len(list(db_session.scalars(answers))) == 2
    verify_all(db_session)
    assert decide(api, worker, mine["ann"])["outcome"] == "pass"
    assert decide(api, worker, mine["bo"])["outcome"] == "fail"


def test_a_penalty_is_shared_once_both_are_eligible(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """210-RICR-50-00-6 section 6.6.1(E)(2)."""
    gift = {"by": "bo", "transferred_on": "2025-03-10", "equity_value": "60000.00"}
    filed = file(api, worker, couple(bo=care(transfers=[gift])))
    mine = applications(filed)
    whole = decide(api, worker, mine["ann"])
    assert taken(db_session, whole)["spouse_eligible_from"] is None
    shared = decide(api, worker, mine["bo"])
    assert taken(db_session, shared)["spouse_eligible_from"] == "2026-11-01"
    again = decide(api, worker, mine["ann"])
    ends = [date.fromisoformat(d["values"]["penalty_end"]) for d in (whole, shared, again)]
    assert ends[1] == ends[2] < ends[0]


def test_what_one_of_them_cant_say_is_open_for_both(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    filed = file(api, worker, couple(bo=care(transfers=None)))
    decided = decide(api, worker, applications(filed)["ann"])
    assert decided["outcome"] == "unknown"
    assert "assets_given_away" in open_facts(db_session, decided)


def test_a_couple_keep_one_home_and_only_when_admitted_the_same_day(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """210-RICR-50-00-8 section 8.8(A)(1)(d), (2)(a)."""

    def share(admitted: str, home: Body | None) -> Body:
        facility = {"name": "Synthetic Care Center", "admitted_on": admitted}
        rent = [{"person": "ann", "type": "rent", "amount": "400.00"}] if home else []
        common = {"ssi_1619b": False, "dependent_family": False}
        return common | {"facility": facility, "expenses": rent, "home": home}

    kept = {"return_certified": True, "someone_at_home": False}
    for admitted, left_behind in (("2026-10-05", False), ("2026-10-20", True)):
        hers = {"share": share("2026-10-05", kept)}
        filed = file(api, worker, couple(ann_ltss=hers, bo=care(share=share(admitted, None))))
        said = taken(db_session, decide(api, worker, applications(filed)["ann"]))
        assert said["share"]["home"]["someone_at_home"] is left_behind
        assert said["share"]["home"]["monthly_costs"] == "400.00"
    his = share("2026-10-05", kept) | {"expenses": []}
    both = couple(ann_ltss={"share": share("2026-10-05", kept)}, bo=care(share=his))
    where = ["people", 1, "ltss", "share", "home"]
    assert ("answers_conflict", where) in refusals(api, worker, both)


@pytest.mark.parametrize("open_", ["ssi_1619b", "dependent_family", "return_certified"])
def test_a_share_with_one_answer_missing_is_open_and_the_rest_is_kept(
    api: TestClient, worker: dict[str, str], db_session: Session, open_: str
) -> None:
    home = {"return_certified": True, "someone_at_home": False}
    share: Body = {
        "ssi_1619b": False,
        "dependent_family": False,
        "facility": {"name": "Synthetic Care Center", "admitted_on": "2026-10-05"},
        "expenses": [{"person": "ann", "type": "rent", "amount": "400.00"}],
        "home": home,
    }
    (home if open_ in home else share)[open_] = None
    filed = file(api, worker, ann(ltss={"share": share}))
    application = applications(filed)["ann"]
    assert taken(db_session, decide(api, worker, application))["share"] is None
    [fact] = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "ltss_answers")
    )
    assert fact.attributes["home_costs"] == "400.00"
    assert not fact.attributes["share_answered"] and fact.attributes["someone_at_home"] is False


def test_each_lists_only_what_they_gave_away_themselves(
    api: TestClient, worker: dict[str, str]
) -> None:
    gift = {"by": "bo", "transferred_on": "2025-03-10", "equity_value": "60000.00"}
    body = couple(ann_ltss={"transfers": [gift]}, bo=care())
    where = ["people", 0, "ltss", "transfers", 0, "by"]
    assert ("answers_conflict", where) in refusals(api, worker, body)


# -- left open, and answered after filing ---------------------------------------------------


def test_what_nobody_said_stays_open_until_a_worker_answers_it(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    filed = file(
        api, worker, ann(ltss={"level_of_care": None, "medical_expenses": None, "transfers": None})
    )
    application = applications(filed)["ann"]
    decided = decide(api, worker, application)
    assert decided["outcome"] == "unknown"
    assert {"level_of_care", "assets_given_away"} <= open_facts(db_session, decided)
    # Income within the limit has nothing to spend down, so the expenses hold nothing up.
    assert "medical_expenses" not in open_facts(db_session, decided)

    shown = api.get(f"{LTSS}/{application}/answers", headers=worker).json()
    assert shown["spouse"] is None
    unanswered = ("level_of_care", "medical_expenses", "transfers")
    assert [shown[k] for k in unanswered] == [None, None, None]

    said = answer(
        api, worker, application, level_of_care=HIGHEST, medical_expenses="12.00", transfers=[]
    )
    assert said.status_code == 200, said.text
    now = said.json()
    assert (now["level_of_care"], now["level_verified"]) == ("highest", True)
    assert (now["medical_expenses"], now["transfers"]) == ("12.00", [])
    decided = decide(api, worker, application)
    assert decided["outcome"] == "pending_verification"  # income and resources wait for proof
    assert open_facts(db_session, decided) == set()


def test_expenses_not_said_matter_to_someone_with_income_to_spend(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = ann(ltss={"medical_expenses": None}, income=[pension("ann", "30000.00")])
    decided = decide(api, worker, applications(file(api, worker, body))["ann"])
    assert "medical_expenses" in open_facts(db_session, decided)


def test_a_level_of_care_is_proved_only_by_the_assessment(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    application = applications(file(api, worker, ann()))["ann"]
    said = answer(api, worker, application, level_of_care=HIGHEST, proof="self_attested")
    assert said.json()["level_verified"] is False
    assert answer(api, worker, application, level_of_care=HIGHEST).json()["level_verified"] is True
    lower = {"level": "preventive", "assessed_by": "eohhs"}
    refused = answer(api, worker, application, level_of_care=lower, proof="self_attested")
    assert refused.status_code == 409
    assert refused.json()["detail"][0]["type"] == "on_record"
    level = select(PersonFact).where(PersonFact.fact_type_code == "level_of_care")
    current = [r for r in db_session.scalars(level) if r.recorded_period.upper is None]
    assert [r.verification_status for r in current] == [VerificationStatus.VERIFIED]


def test_the_setting_medicare_and_share_can_be_answered_later(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = ann()
    body["people"][0]["medicare"] = {}
    application = applications(file(api, worker, body))["ann"]
    share = {"ssi_1619b": False, "dependent_family": False, "living": "own", "expenses": []}
    said = answer(
        api,
        worker,
        application,
        setting="home_and_community",
        part_a="bought",
        part_b=True,
        share=share,
        transfers=[{"by": "ann", "transferred_on": "2025-03-10", "equity_value": "10.00"}],
    )
    assert said.status_code == 200, said.text
    now = said.json()
    assert (now["setting"], now["share_answered"]) == ("home_and_community", True)
    assert (now["part_a"], now["part_b"], len(now["transfers"])) == ("bought", True, 1)
    facts = taken(db_session, decide(api, worker, application))
    assert (facts["medicare"], facts["share"]["hcbs_household"]) == (True, "own")
    # Another setting asks other questions about the share.
    refused = answer(api, worker, application, setting="nursing_facility")
    assert refused.json()["detail"][0]["loc"] == ["body", "share"]
    facility = {"name": "Synthetic Care Center", "admitted_on": "2026-10-05"}
    moved = share | {"living": None, "facility": facility}
    said = answer(api, worker, application, setting="nursing_facility", share=moved)
    assert said.json()["setting"] == "nursing_facility"
    refused = answer(api, worker, application, share=moved)
    assert refused.json()["detail"][0]["loc"] == ["body", "share", "facility"]


@pytest.mark.parametrize(
    ("said", "code", "loc"),
    [
        ({"part_a": "none"}, "on_record", ["body", "part_a"]),
        ({"part_b": False}, "on_record", ["body", "part_b"]),
        ({"medical_expenses": "5.00"}, "on_record", ["body", "medical_expenses"]),
        (
            {"transfers": [{"by": "z", "transferred_on": "2025-01-02", "equity_value": "1.00"}]},
            "unknown_ref",
            ["body", "transfers", "0", "by"],
        ),
        (
            {"transfers": [{"by": "ann", "transferred_on": FILED[:8] + "05", "equity_value": "1"}]},
            "date_after_application",
            ["body", "transfers", "0", "transferred_on"],
        ),
        (
            {
                "share": {"ssi_1619b": False, "dependent_family": False, "expenses": []}
                | {"living": "own"}
            },
            "answers_conflict",
            ["body", "share", "living"],
        ),
    ],
)
def test_an_answer_against_the_record_is_refused_and_nothing_is_kept(
    api: TestClient,
    worker: dict[str, str],
    db_session: Session,
    said: Body,
    code: str,
    loc: list[str],
) -> None:
    application = applications(file(api, worker, ann()))["ann"]
    before = api.get(f"{LTSS}/{application}/answers", headers=worker).json()
    refused = answer(api, worker, application, level_of_care=HIGHEST, **said)
    assert refused.status_code == 409, refused.text
    [problem] = refused.json()["detail"]
    assert (problem["type"], problem["loc"]) == (code, loc)
    assert api.get(f"{LTSS}/{application}/answers", headers=worker).json() == before


def test_the_answers_of_its_own_application(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """Filed by itself, the costs are on record as expenses, and are answered there."""
    from tests.test_ltss_applications import body, share

    said = body(medical_expenses=None, transfers=None, medicare={"part_a": "none", "part_b": False})
    created = api.post(LTSS, json=said, headers=worker).json()
    application = created["application_id"]
    shown = api.get(f"{LTSS}/{application}/answers", headers=worker).json()
    assert (shown["medical_expenses"], shown["transfers"]) == (None, None)
    assert (shown["part_a"], shown["part_b"]) == ("none", False)
    assert (
        answer(api, worker, application, medical_expenses="40.00", part_b=True).json()[
            "medical_expenses"
        ]
        == "40.00"
    )
    assert taken(db_session, decide(api, worker, application))["medical_expenses"] == "40.00"
    assert answer(api, worker, application, share=share()).json()["share_answered"] is True
    refused = answer(api, worker, application, share=share(facility=None))
    assert refused.json()["detail"][0]["loc"] == ["body", "share"]


def test_a_reason_found_later_ends_the_penalty(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """The State finds after filing that a gift was not made to qualify: no penalty
    (210-RICR-50-00-6 section 6.6(B)(1)). The reason can be taken back."""
    gift = {"by": "ann", "transferred_on": "2025-03-10", "equity_value": "60000.00"}
    application = applications(file(api, worker, ann(ltss={"transfers": [gift]})))["ann"]
    verify_all(db_session)
    assert decide(api, worker, application)["outcome"] == "fail"
    [shown] = api.get(f"{LTSS}/{application}/answers", headers=worker).json()["transfers"]
    assert (shown["transferred_on"], shown["equity_value"]) == ("2025-03-10", "60000.00")
    assert shown["exemption"] is None
    for reason, outcome in (("not_to_qualify", "pass"), (None, "fail")):
        found = {"transfer": shown["id"], "exemption": reason}
        said = answer(api, worker, application, exemptions=[found])
        assert said.status_code == 200, said.text
        [now] = said.json()["transfers"]
        assert now == shown | {"exemption": reason, "exemption_verified": reason is not None}
        assert decide(api, worker, application)["outcome"] == outcome
    unknown = [{"transfer": str(uuid.uuid4()), "exemption": None}]
    refused = answer(api, worker, application, exemptions=unknown)
    assert refused.json()["detail"][0]["loc"] == ["body", "exemptions", "0", "transfer"]


def test_a_reason_the_applicant_gives_waits_for_proof(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """The burden of proof is the applicant's (210-RICR-50-00-6 section 6.6.2(A)): a reason they
    give neither grants long-term care on their word nor counts against them."""
    gift = {
        "by": "ann",
        "transferred_on": "2025-03-10",
        "equity_value": "60000.00",
        "exemption": "to_blind_or_disabled_child",
    }
    application = applications(file(api, worker, ann(ltss={"transfers": [gift]})))["ann"]
    [shown] = api.get(f"{LTSS}/{application}/answers", headers=worker).json()["transfers"]
    assert (shown["exemption"], shown["exemption_verified"]) == (gift["exemption"], False)
    [transfer] = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "asset_transfer")
    ).all()
    assert transfer.verification_status is VerificationStatus.UNVERIFIED
    said = decide(api, worker, application)
    assert said["outcome"] == "pending_verification"
    assert "transfer_1_exempt" in str(said)
    found = {"transfer": shown["id"], "exemption": gift["exemption"]}
    [proved] = answer(api, worker, application, exemptions=[found]).json()["transfers"]
    assert proved == shown | {"exemption_verified": True}
    verify_all(db_session)
    assert decide(api, worker, application)["outcome"] == "pass"


def test_who_may_answer_and_what_is_no_answer(
    api: TestClient, worker: dict[str, str], mint: Mint
) -> None:
    application = applications(file(api, worker, ann()))["ann"]
    assert answer(api, worker, application).json()["detail"][0]["type"] == "nothing_answered"
    assert answer(api, worker, str(uuid.uuid4()), transfers=[]).status_code == 404
    bhddh = {"level": "high", "assessed_by": "bhddh"}
    assert answer(api, worker, application, level_of_care=bhddh).status_code == 422
    assister = bearer(mint(roles=["assister"], sub="assister-0001"))
    assert answer(api, assister, application, transfers=[]).status_code == 403


def test_a_spouse_is_shown_as_they_count(api: TestClient, worker: dict[str, str]) -> None:
    for bo, shown in ((None, "at_home"), (care(), "applying")):
        application = applications(file(api, worker, couple(bo=bo)))["ann"]
        got = api.get(f"{LTSS}/{application}/answers", headers=worker).json()
        assert got["spouse"] == shown
