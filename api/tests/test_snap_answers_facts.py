"""Every fact a SNAP decision can ask for is settled by the requests that the decision names for it
(#124), or is known not to be recordable yet. Each case brings about the question, follows
``answer_with`` or ``record_actions``, and decides again."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.financial import Frequency, IncomeType
from app.models.status import DisabilitySource, DisabilityType, FacilityType
from app.rules.programs.snap.facts import FACTS
from app.schemas.snap_answers import MEDICAID_ONLY, RecordKind
from app.services.snap_open_facts import NO_DECISION_READS, NO_REQUEST, REQUESTS
from tests.snap_answers_helpers import FILED, PROOF, SAID, Worker
from tests.test_snap_determinations import PROVED, Body, Mint, registered, reviewed
from tests.test_snap_determinations import SAID as REPORTED

__all__ = ["registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db
Setup = Callable[[Worker], Any]


@pytest.fixture
def worker(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Worker:
    return Worker(api, db_session, mint)


def _income(kind: str, amount: str, frequency: str = "monthly", person: str = "ana") -> Body:
    return {"person": person, "type": kind, "amount": amount, "frequency": frequency}


def _bill(kind: str, amount: str, frequency: str = "monthly") -> Body:
    return {"type": kind, "amount": amount, "frequency": frequency, "paid_by": "ana"}


def family(**changes: Any) -> Setup:
    """The couple with two children, with everything else on record and verified."""
    return lambda worker: worker.file(**changes).complete()


def alone(born: str | None = None, ana: Body | None = None, **changes: Any) -> Setup:
    """Ana by herself. At her age the work rules apply, and no child excepts her from them."""

    def setup(worker: Worker) -> None:
        body = worker.body()
        (form,) = [p for p in body["people"] if p["ref"] == "ana"]
        just = {
            # The State's clock for the time limit began in September, and the first three
            # months are nobody's last.
            "application_date": "2026-12-01",
            "people": [form | ({"birth_date": born} if born else {}) | (ana or {})],
            "relationships": [],
            "living_together": [["ana"]],
            "purchase_and_prepare_together": [["ana"]],
            "income": [],
            "expenses": [],
            "resources": [],
        }
        worker.file(**just | changes)
        worker.answer_everything()
        for income in worker.records("income"):
            worker.act(income, "verify")

    return setup


def student(setup: Setup, **answers: Any) -> Setup:
    def enrolled(worker: Worker) -> None:
        setup(worker)
        everything = {"enrollment": "half_time", "level": "post_secondary"} | answers
        said("student-status", "ana", everything, PROOF)(worker)

    return enrolled


def doubted(what: str, setup: Setup | None = None, ref: str | None = "ben", **which: Any) -> Setup:
    """Another source contradicts a record of this kind."""

    def contradict(worker: Worker) -> None:
        (setup or family())(worker)
        worker.act(worker.record(what, ref, **which), "contradict")

    return contradict


def then(setup: Setup, *more: Setup) -> Setup:
    def both(worker: Worker) -> None:
        for step in (setup, *more):
            step(worker)

    return both


def said(request: str, about: str | None, answers: Body, how: Body = SAID) -> Setup:
    def say(worker: Worker) -> None:
        current = worker.records(request, about)
        version = {"version": current[0]["version"]} if current else {}
        worker.say(request, about, answers, how, **version)

    return say


def person(ref: str, **changes: Any) -> Setup:
    """The family, with something else on the form about one of them."""

    def setup(worker: Worker) -> None:
        people = [p | (changes if p["ref"] == ref else {}) for p in worker.body()["people"]]
        worker.file(people=people).complete()

    return setup


def living_as(arrangement: str) -> Setup:
    """Ben lives with Ana in this way, and eats with her."""

    def setup(worker: Worker) -> None:
        people = [p for p in worker.body()["people"] if p["ref"] in ("ana", "ben")]
        both = [["ana", "ben"]]
        worker.file(
            people=people,
            relationships=[],
            living_together=both,
            purchase_and_prepare_together=both,
        )
        worker.answer_everything()
        worker.say("living-situation", "ana", {"arrangement": "none"}, PROOF)
        worker.say("living-situation", "ben", {"arrangement": arrangement}, PROOF)

    return setup


def two(*, married: bool, meals: list[list[str]]) -> Setup:
    """Ana and Ben without the children, through whom they would be one household anyway."""

    def setup(worker: Worker) -> None:
        body = worker.body()
        worker.file(
            people=[p for p in body["people"] if p["ref"] in ("ana", "ben")],
            relationships=[r for r in body["relationships"] if married and r["kind"] == "spouse"],
            living_together=[["ana", "ben"]],
            purchase_and_prepare_together=meals,
            income=[_income("wages", "1200.00")],
        )
        worker.answer_everything()
        for ref in ("ana", "ben"):
            worker.say("student-status", ref, {"enrollment": "not_enrolled"})
        worker.verify()
        for ref in ("ana", "ben"):
            worker.say("living-situation", ref, {"arrangement": "none"}, PROOF)

    return setup


def no_address(worker: Worker) -> None:
    """Ana lives in a home, and nobody has said whether it is her own."""
    worker.file(expenses=[_bill("rent", "50.00")])
    worker.numbers()
    worker.answer("snap_disqualification", {"disqualifications": []})
    worker.answer("student_status", {"enrollment": "not_enrolled"}, "ana", "ben")
    worker.answer("snap_household", {"farmworker": False}, "ana")
    worker.verify()
    worker.say("living-situation", "ana", {"arrangement": "none", "place": "home"}, PROOF)


def urgent(worker: Worker) -> None:
    """The family has nearly nothing, and has not proved anything yet."""
    worker.file(income=[_income("wages", "100.00")], resources=[])
    worker.answer_everything()
    for ref in ("ana", "ben"):
        worker.say("student-status", ref, {"enrollment": "not_enrolled"})
    for ref in worker.ids:
        worker.say("living-situation", ref, {"arrangement": "none"})


def form_only(worker: Worker) -> None:
    worker.file()


def applied_for_number(worker: Worker) -> None:
    worker.file().complete(numbers=("ana", "kim", "leo"))
    worker.say("ssn", "ben", {"status": "applied"})


def finding(worker: Worker) -> None:
    family()(worker)
    worker.status.record_disability(
        worker.ids["ben"], DisabilityType.DISABLED, DisabilitySource.SSA, REPORTED, FILED
    )
    worker.session.commit()


def hourly(worker: Worker) -> None:
    """Pay by the hour, with the weekly hours not verified yet."""
    family(income=[])(worker)
    ana = worker.ids["ana"]
    rate, how = Decimal("18.00"), Frequency.HOURLY
    hours = {"hours_per_week": Decimal(25)}
    worker.money.record_income(ana, IncomeType.WAGES, rate, how, REPORTED, FILED, **hours)
    worker.session.commit()


def stay(worker: Worker, kind: FacilityType = FacilityType.NURSING_FACILITY) -> None:
    family()(worker)
    worker.status.admit(worker.ids["ben"], kind, "Synthetic Facility", PROVED, FILED)
    worker.session.commit()


def stay_somewhere(worker: Worker) -> None:
    """What the facility is like does not show whether its residents can take part."""
    stay(worker, FacilityType.ASSISTED_LIVING)


# Within 130% for the three who are left (2,960) once Ben is barred.
MODEST = [_income("wages", "2000.00")]


def barred(setup: Setup) -> Setup:
    """Every household has the TANF-funded service, which lifts the resource limit (RICR
    1.5.1(A)(7), (H)(1)(a); C19), unless it is barred. Ben's intentional program violation, proved,
    bars it (RICR 1.4(G)(1)(a)), so what the household owns matters again. Their income has to be
    ``MODEST`` for that to decide anything."""
    ipv = {"disqualifications": ["intentional_program_violation"]}

    def match(worker: Worker) -> None:
        setup(worker)
        version = worker.record("disqualifications", "ben")["version"]
        (found,) = worker.say(
            "disqualifications", "ben", ipv, PROOF | {"verified": False}, version=version
        )
        worker.act(found, "verify")

    return match


def half_of_the_savings(worker: Worker) -> None:
    owned = [{"owner": "ana", "type": "savings", "value": "5000.00"}]
    barred(family(income=MODEST, resources=owned))(worker)
    savings = worker.record("resources")
    half = {"person_id": str(worker.ids["ana"]), "share": "0.5", "can_access": True}
    worker.say("resources", savings["record_id"], {"owners": [half]}, version=savings["version"])


HISTORY = {
    "earlier_statuses": [],
    "qualified_since": "2015-03-01",
    "groups": [],
    "military_connection": False,
    "lawfully_residing_on_august_22_1996": False,
}
BORN_1929 = "1929-05-01"  # 65 or older on August 22, 1996
RESIDENT = {"citizenship_status": "lawful_permanent_resident"}
resident = alone(ana=RESIDENT)
# Little enough that being destitute would bring the benefit sooner.
little = family(income=[_income("wages", "1000.00")], expenses=[], resources=[])
no_hours = alone(income=[_income("wages", "900.00")])
quarterly_bill = [_bill("rent", "900.00"), _bill("water_sewer", "240.00", "quarterly")]
over = [_income("wages", "4000.00")]
# Over 185% for four (5,088), where the TANF-funded service every household has can't lift the
# limits (C19). Only everyone receiving assistance can (7 CFR 273.2(j)(2)(i)).
beyond = [_income("wages", "5500.00")]
grant = [_income("wages", "4900.00"), _income("tanf", "300.00")]  # 5,200, and a benefit if covered
elderly = person("ben", birth_date="1951-03-04")
ssi = family(income=[_income("wages", "1500.00"), _income("ssi", "500.00", person="ben")])
friends = two(married=False, meals=[["ana", "ben"]])
couple = two(married=True, meals=[["ana"], ["ben"]])  # one household only because of that
VERIFY, NOT_YET, GRANT = "verify", "not yet", "ri-works-coverage"
WORK, SCHOOL, STATUS, PAST = (
    *("work-status", "student-status"),
    *("immigration-status", "immigration-history"),
)
# For each fact: what raises the question, and the request and the answers that settle it. Or
# VERIFY, when there is proof of what is on record.
CASES: list[tuple[str, Setup, str, Body]] = [
    ("identity", urgent, "identity", {"confirmed": True}),
    ("identity", then(urgent, said("identity", "ana", {"confirmed": True})), VERIFY, {}),
    ("birth_date", doubted("birth-date"), "birth-date", {"birth_date": "1988-02-03"}),
    ("birth_date", doubted("birth-date"), VERIFY, {}),
    ("homeless", no_address, "home", {"living_arrangement": "homeless"}),
    ("living_arrangement", form_only, "home", {"living_arrangement": "homeless"}),
    (
        "living_arrangement",
        form_only,
        "living-situation",
        {"arrangement": "none", "place": "exempt_facility"},
    ),
    ("living_arrangement", doubted("home"), VERIFY, {}),
    ("living_arrangement", doubted("stay", stay), VERIFY, {}),
    ("living_arrangement", doubted("stay", stay), "rule-out", {}),
    (
        "living_arrangement",
        stay_somewhere,
        "living-situation",
        {"arrangement": "none", "place": "exempt_facility"},
    ),
    (
        "arrangement",
        doubted(
            "living-situation",
            then(family(), said("living-situation", "ben", {"arrangement": "none"})),
        ),
        "living-situation",
        {"arrangement": "foster"},
    ),
    (
        "pays_reasonable_board",
        living_as("boarder"),
        "living-situation",
        {"pays_reasonable_board": True},
    ),
    ("joins_household", living_as("foster"), "living-situation", {"joins_household": False}),
    ("lives_together", doubted("lives-together"), "lives-together", {"together": False}),
    ("lives_together", doubted("lives-together"), VERIFY, {}),
    ("eats_together", doubted("eats-together", friends), "eats-together", {"together": True}),
    ("eats_together", doubted("eats-together", friends), VERIFY, {}),
    (
        "relationship",
        doubted("relationships", couple, kind="spouse"),
        "relationships",
        {"kind": "none"},
    ),
    ("relationship", doubted("relationships", couple, kind="spouse"), VERIFY, {}),
    ("migrant_or_seasonal_farmworker", form_only, "household", {"farmworker": False}),
    (
        "destitute_migrant",
        then(little, said("household", None, {"farmworker": True})),
        "household",
        {"destitute": False},
    ),
    (
        "average_expenses",
        family(expenses=quarterly_bill),
        "household",
        {"average_expenses": True},
    ),
    ("receives_tanf", family(income=grant), "ri-works-coverage", {"covered": True}),
    ("disqualifications", form_only, "disqualifications", {"disqualifications": []}),
    ("disqualifications", doubted("disqualifications"), VERIFY, {}),
    ("ssn", form_only, "ssn", {"status": "refused"}),
    ("ssn", applied_for_number, VERIFY, {}),
    ("immigration_status", doubted(STATUS), STATUS, {"status": "us_national"}),
    ("immigration_status", doubted(STATUS), VERIFY, {}),
    ("immigration_status", doubted(STATUS), "status-declined", {"declined": True}),
    ("work_quarters", resident, STATUS, {"qualifying_quarters": 40}),
    ("qualified_since", resident, STATUS, {"granted_on": "2015-03-01"}),
    ("qualified_since", resident, PAST, HISTORY),
    ("earlier_statuses", resident, PAST, HISTORY),
    ("earlier_statuses", resident, STATUS, {"prior_status": "refugee"}),
    ("military_connection", resident, PAST, HISTORY),
    ("military_connection", resident, STATUS, {"military_connection": True}),
    ("exempt_groups", resident, PAST, HISTORY),
    (
        "lawfully_residing_on_august_22_1996",
        alone(BORN_1929, ana=RESIDENT),
        PAST,
        HISTORY | {"qualified_since": "none", "lawfully_residing_on_august_22_1996": True},
    ),
    (
        "disability_benefit",
        person("ben", disabled=True),
        "disability-benefits",
        {"benefit": "none"},
    ),
    ("disability_finding", finding, VERIFY, {}),
    ("disability_finding", finding, "disability-benefits", {"benefit": "railroad_disability"}),
    ("disability_finding", finding, "rule-out", {}),
    (
        "reported_disabled",
        doubted(
            "disability-benefits",
            then(
                person("ben", disabled=True),
                said("disability-benefits", "ben", {"benefit": "none"}),
            ),
        ),
        "disability-benefits",
        {"benefit": "ssi"},
    ),
    (
        "receives_ssi",
        doubted("income", ssi, type="ssi"),
        "income",
        {"type": "ssi", "amount": "0", "frequency": "monthly"},
    ),
    ("receives_ssi", doubted("income", ssi, type="ssi"), VERIFY, {}),
    ("enrolled_half_time", form_only, SCHOOL, {"enrollment": "not_enrolled"}),
    (
        "in_elementary_or_high_school",
        family(income=[*over, _income("wages", "200.00", person="leo")]),
        SCHOOL,
        {"enrollment": "full_time", "level": "secondary"},
    ),
    (
        "in_school_or_training_half_time",
        alone(),
        SCHOOL,
        {"enrollment": "half_time", "level": "secondary"},
    ),
    ("work_study", student(alone()), SCHOOL, {"work_study": False}),
    ("on_the_job_training", student(alone()), SCHOOL, {"on_the_job_training": False}),
    (
        "training_program_placement",
        student(alone()),
        SCHOOL,
        {"training_program_placement": False},
    ),
    ("adequate_child_care", student(family()), SCHOOL, {"adequate_child_care": True}),
    ("weekly_work_hours", no_hours, WORK, {"weekly_hours": "10"}),
    (
        "weekly_work_hours",
        no_hours,
        "income",
        {"type": "wages", "amount": "15.00", "frequency": "hourly", "hours_per_week": "12"},
    ),
    *(
        (fact, alone(), WORK, {answer: value})
        for fact, answer, value in (
            ("unfit", "unfit", False),
            ("pregnant", "pregnant", False),
            ("indian", "indian", False),
            ("waived_area", "waived_area", False),
            ("workfare", "workfare", False),
            ("unpaid_work_hours", "unpaid_hours", "0"),
            ("work_program_hours", "program_hours", "0"),
            ("complying_with_tanf_work", "complying_with_ri_works", False),
            ("cares_for_incapacitated", "cares_for_incapacitated", False),
            ("unemployment_compensation", "unemployment_claim", False),
            ("treatment_program", "other_exemption", False),
            ("countable_months_used", "countable_months", []),
            ("worked_80_hours_in_30_days", "worked_80_hours_in_30_days", False),
            ("lost_regaining_work", "lost_regaining_work", False),
        )
    ),
    (
        "weekly_earnings",
        doubted("income", alone(income=[_income("wages", "1500.00")]), "ana"),
        VERIFY,
        {},
    ),
    (
        "weekly_earnings",
        doubted("income", alone(income=[_income("wages", "1500.00")]), "ana"),
        "income",
        {"type": "wages", "amount": "1600.00", "frequency": "monthly"},
    ),
    ("income", doubted("income", ref="ana"), VERIFY, {}),
    (
        "income",
        doubted("income", ref="ana"),
        "income",
        {"type": "wages", "amount": "2900.00", "frequency": "monthly"},
    ),
    ("hours_per_week", hourly, VERIFY, {}),
    (
        "hours_per_week",
        hourly,
        "income",
        {"type": "wages", "amount": "18.00", "frequency": "hourly", "hours_per_week": "30"},
    ),
    (
        "business_expenses",
        family(income=[_income("self_employment", "1500.00")]),
        "income",
        {"business_expenses": "200.00"},
    ),
    (
        "business_expenses",
        family(income=[_income("rental", "900.00")]),
        "income",
        {"business_expenses": "200.00"},
    ),
    (
        "monthly_amount",
        family(income=[_income("alimony_received", "900.00", "quarterly")]),
        "income",
        {"frequency": "monthly", "amount": "300.00"},
    ),
    (
        "monthly_amount",
        family(expenses=[_bill("rent", "900.00"), _bill("dependent_care", "80.00", "one_time")]),
        "expenses",
        {"frequency": "monthly", "amount": "80.00"},
    ),
    ("expense", doubted("expenses", ref="ana", type="rent"), VERIFY, {}),
    (
        "expense",
        doubted("expenses", ref="ana", type="rent"),
        "expenses",
        {"type": "rent", "amount": "0", "frequency": "monthly"},
    ),
    (
        "utility_kind",
        family(expenses=[_bill("other_utility", "40.00")]),
        "expenses",
        {"type": "water_sewer"},
    ),
    (
        "heating_or_cooling_billed",
        family(expenses=[_bill("rent", "900.00"), _bill("electric", "60.00")]),
        "heating-or-cooling",
        {"billed": True},
    ),
    (
        "resource",
        barred(doubted("resources", family(income=MODEST), ref=None)),
        "resources",
        {"value": "700.00", "owed": "0"},
    ),
    ("resource_ownership", half_of_the_savings, "resources", {"value": "5000.00", "owed": "0"}),
    (
        "resource_use",
        barred(
            family(
                income=MODEST,
                resources=[{"owner": "ana", "type": "other_real_property", "value": "9000.00"}],
            )
        ),
        "resources",
        {"use": "produces_income", "value": "9000.00", "owed": "0"},  # #183
    ),
]


def with_elderly_member(fact: str) -> Setup:
    """Ben is 75, and no bill brings the utility allowance."""

    def setup(worker: Worker) -> None:
        people = [
            p | ({"birth_date": "1951-03-04"} if p["ref"] == "ben" else {})
            for p in worker.body()["people"]
        ]
        worker.file(people=people, expenses=[_bill("rent", "900.00"), _bill("medical", "90.00")])
        worker.complete()

    assert fact in FACTS
    return setup


def not_interviewed(worker: Worker) -> None:
    """Everything else on record and verified, but nobody has interviewed the household yet."""
    worker.file().complete(interviewed=False)


INTERVIEWED = {"outcome": "held", "on": "2026-11-20", "method": "telephone"}
CASES += [("interview", not_interviewed, "interview", INTERVIEWED)]

CASES += [
    (fact, with_elderly_member(fact), request, answers)
    for fact, request, answers in (
        ("energy_assistance_received", "energy-assistance", {"received": True}),
        ("medical_expense_is_for", "expenses", {"for_person_id": "ben"}),
    )
]


def _open(worker: Worker, shown: Body, fact: str) -> list[Body]:
    return [f for f in (*shown["facts_needed"], *shown["facts_to_verify"]) if f["fact"] == fact]


@pytest.mark.parametrize(
    ("fact", "setup", "way", "answers"),
    CASES,
    ids=[f"{n:02}-{c[0]}-{c[2].replace(' ', '-')}" for n, c in enumerate(CASES)],
)
def test_each_fact_is_settled_by_the_request_named_for_it(
    worker: Worker, fact: str, setup: Setup, way: str, answers: Body
) -> None:
    setup(worker)
    shown = worker.determine()
    entry, *_ = _open(worker, shown, fact)
    records = {r["record_id"]: r for r in worker.records()}
    if way == NOT_YET:
        assert entry["not_recordable_yet"] is True
        assert (entry["answer_with"], entry["record_actions"]) == ([], [])
        return
    assert entry["not_recordable_yet"] is False
    if way in (VERIFY, "rule-out"):
        assert way in entry["record_actions"]
        worker.act(records[entry["fact_id"]], way)
    else:
        (named,) = [a for a in entry["answer_with"] if a["request"] == way]
        record = records.get(named["record_id"])
        assert (record is None) or record["kind"] == way
        more = {"version": record["version"]} if record else {}
        if way == "relationships" and record:
            answers = record["answers"] | answers
        if way == "resources" and record:
            owners = record["answers"]["owners"]
            answers = answers | {"owners": [o | {"can_access": True} for o in owners]}
        if answers.get("for_person_id"):
            answers = {"for_person_id": str(worker.ids[answers["for_person_id"]])}
        about = record["record_id"] if way in ("income", "expenses", "resources") else None
        how = SAID if way == "interview" else PROOF  # the worker's own record, without proof
        worker.say(way, about or named["person_id"], answers, how, **more)
    again = _open(worker, worker.determine(), fact)
    assert (fact, entry["person"]) not in {(f["fact"], f["person"]) for f in again}


def test_every_fact_and_every_request_is_covered() -> None:
    """A new fact has to be given its requests, and a case here."""
    assert set(REQUESTS) == set(FACTS)
    covered = {(fact, way) for fact, _, way, _ in CASES if way not in (VERIFY, "rule-out")}
    named = {(fact, str(request)) for fact, all_of in REQUESTS.items() for request in all_of}
    not_yet = {(fact, NOT_YET) for fact, all_of in REQUESTS.items() if not all_of}
    assert covered == named | not_yet
    assert {request for all_of in REQUESTS.values() for request in all_of} == (
        set(RecordKind) - NO_REQUEST - MEDICAID_ONLY - NO_DECISION_READS
    )


@pytest.mark.parametrize("covered", [True, False])
@pytest.mark.parametrize("known_by", ["grant", "coverage", "another source"])
@pytest.mark.parametrize("same_home", [True, False])
def test_a_grant_outside_the_household_is_settled_for_the_person_it_may_cover(
    worker: Worker, same_home: bool, known_by: str, covered: bool
) -> None:
    """Ben eats separately or lives elsewhere, and an RI Works grant is on record for him. Ana is
    over the limits unless it covers her too, so she is asked, and the answer is recorded for
    her and not for him (7 CFR 273.2(j)(2)(i))."""
    people = [p for p in worker.body()["people"] if p["ref"] in ("ana", "ben")]
    apart = [["ana"], ["ben"]]
    wages = _income("wages", "4000.00")
    grant = [_income("tanf", "300.00", person="ben")] if known_by == "grant" else []
    worker.file(
        people=people,
        relationships=[],
        living_together=[["ana", "ben"]] if same_home else apart,
        purchase_and_prepare_together=apart,
        income=[wages, *grant],
        expenses=[],
        resources=[],
    )
    worker.answer_everything()
    worker.say("household", None, {"tanf_funded_service": False})
    for ref in ("ana", "ben"):
        worker.say("living-situation", ref, {"arrangement": "none"}, PROOF)
        worker.say("student-status", ref, {"enrollment": "not_enrolled"})
    worker.act(worker.record("income", "ana"), "verify")
    if known_by != "grant":
        (his,) = worker.say(GRANT, "ben", {"covered": known_by == "coverage"}, PROOF)
        if known_by == "another source":
            worker.act(his, "contradict")
    before = worker.records(GRANT, "ben")

    ana = str(worker.ids["ana"])
    shown = worker.determine()
    assert shown["outcome"] == "unknown"
    (asked,) = [f for f in shown["facts_needed"] if f["fact"] == "receives_tanf"]
    assert (asked["person"], asked["fact_id"], asked["record_actions"]) == (ana, None, [])
    assert asked["answer_with"] == [{"request": GRANT, "person_id": ana, "record_id": None}]
    (record,) = worker.say(GRANT, ana, {"covered": covered}, PROOF)
    assert (record["person_id"], worker.records(GRANT, "ben")) == (ana, before)
    last = worker.determine()
    assert not _open(worker, last, "receives_tanf")
    assert last["outcome"] == ("pass" if covered else "fail")


def test_what_is_contradicted_about_the_applicant_is_settled_on_their_own_record(
    worker: Worker,
) -> None:
    """Proof that Ben eats with Ana doesn't settle what another source says about her. The
    decision waits and names her record, and nobody is turned down meanwhile."""
    friends(worker)
    worker.act(worker.record("eats-together", "ana"), "contradict")
    worker.act(worker.record("eats-together", "ben"), "verify")
    (asked,) = _open(worker, worker.determine(), "eats_together")
    ana = worker.record("eats-together", "ana")
    assert (asked["person"], asked["fact_id"]) == (ana["person_id"], ana["record_id"])
    assert (ana["verification"], asked["record_actions"][0]) == ("discrepant", "verify")
    worker.act(ana, "verify")
    last = worker.determine()
    assert (last["outcome"], _open(worker, last, "eats_together")) == ("pass", [])


@pytest.mark.parametrize("proof", [False, True])
def test_whose_proof_it_is_does_not_change_the_decision(worker: Worker, proof: bool) -> None:
    """That Ana eats alone was proved, and then Ben eats with her after all."""
    friends(worker)
    version = worker.record("eats-together", "ana")["version"]
    worker.say("eats-together", "ana", {"together": False}, PROOF, version=version)
    version = worker.record("eats-together", "ben")["version"]
    how = PROOF if proof else SAID
    worker.say("eats-together", "ben", {"together": True}, how, version=version)
    last = worker.determine()
    assert (last["outcome"], last["values"]["snap_household_size"]) == ("pass", 2)


def test_a_grant_that_another_source_knows_of_is_settled_on_its_record(worker: Worker) -> None:
    """Over 185%, the TANF-funded service every household has can't help (C19), so whether RI Works
    covers everyone decides it."""
    family(income=beyond)(worker)
    worker.say("household", None, {"tanf_funded_service": False})
    (said_no,) = worker.say(GRANT, "ben", {"covered": False})
    worker.act(said_no, "contradict")
    shown = worker.determine()
    asked = {f["person"]: f for f in _open(worker, shown, "receives_tanf")}
    ben = asked.pop(str(worker.ids["ben"]))
    assert ben in shown["facts_to_verify"]
    assert (ben["fact_id"], ben["record_actions"][0]) == (said_no["record_id"], "verify")
    assert ben["answer_with"] == [
        {"request": GRANT, "person_id": ben["person"], "record_id": said_no["record_id"]}
    ]
    assert asked.keys() == {str(worker.ids[ref]) for ref in ("ana", "kim", "leo")}
    worker.act(worker.record(GRANT, "ben"), "verify")  # there is none, so nobody is asked
    last = worker.determine()
    assert (last["outcome"], _open(worker, last, "receives_tanf")) == ("fail", [])


# -- a report that can't be proved yet, beside proof of something else ------------------------


def _only(shown: Body, worker: Worker) -> tuple[set[str], set[str]]:
    """What is open about Ana: what nobody has answered, and what has to be verified. Without
    proof of her identity, which would only bring the decision sooner."""
    return tuple(  # type: ignore[return-value]
        {f["fact"] for f in shown[key] if f["person"] == str(worker.ids["ana"])} - {"identity"}
        for key in ("facts_needed", "facts_to_verify")
    )


SETTLED = {
    "pregnant": False,
    "indian": False,
    "waived_area": False,
    "workfare": False,
    "unpaid_hours": "0",
    "complying_with_ri_works": False,
    "cares_for_incapacitated": False,
    "unemployment_claim": False,
    "other_exemption": False,
    "countable_months": ["2026-09-01", "2026-10-01", "2026-11-01"],
    "worked_80_hours_in_30_days": False,
    "lost_regaining_work": False,
    "extension_months": [],
}
UNABLE = {"unfit": True}


def with_ben(ana: Body | None = None) -> Setup:
    """Ana and Ben, who is past the age of the work rules. He can be decided without her."""

    def setup(worker: Worker) -> None:
        forms = {p["ref"]: p for p in worker.body()["people"]}
        both = [["ana", "ben"]]
        people = [forms["ana"] | (ana or {}), forms["ben"] | {"birth_date": "1958-03-04"}]
        spouses = [r for r in worker.body()["relationships"] if r["kind"] == "spouse"]
        assert len(spouses) == 1
        together = {"living_together": both, "purchase_and_prepare_together": both}
        alone(people=people, relationships=spouses, **together)(worker)
        worker.say("energy-assistance", None, {"received": False})

    return setup


def _without_ana(worker: Worker, fact: str) -> None:
    """The 30 days are over: Ben gets a decision, and Ana can still bring her proof."""
    waits = worker.determine()
    assert waits["outcome"] == "pending_verification"
    assert {f["fact"] for f in waits["facts_needed"]} <= {"identity"}
    assert fact in _only(waits, worker)[1]
    decided = worker.determine(leave_out_unverified=True)
    assert (decided["outcome"], decided["facts_needed"]) == ("pass", [])
    assert Decimal(decided["values"]["monthly_allotment"]) > 0
    assert list(decided["values"]["ineligible_members"]) == [str(worker.ids["ana"])]
    assert fact in _only(decided, worker)[1]


def test_hours_that_cannot_be_proved_yet_do_not_block_a_decision(worker: Worker) -> None:
    """10 hours of work are proved, which is not enough. 12 in a program are only reported. The
    decision asked for those, so the report goes on record and waits for its proof."""
    with_ben()(worker)
    worker.say("student-status", "ana", {"enrollment": "not_enrolled"})
    (proved,) = worker.say(WORK, "ana", SETTLED | {"unfit": False, "weekly_hours": "10"}, PROOF)
    for leave_out in (False, True):  # an answer that is missing can't be left out
        asks = worker.determine(leave_out_unverified=leave_out)
        assert asks["outcome"] == "unknown"
        assert _only(asks, worker) == ({"work_program_hours"}, set())

    (record,) = worker.say(WORK, "ana", {"program_hours": "12"})
    assert (record["verification"], record["source"]) == ("unverified", "self_attested")
    assert record["answers"] == proved["answers"] | {"program_hours": "12"}
    assert {"weekly_hours", "countable_months"} <= set(record["proved"])
    _without_ana(worker, "work_program_hours")

    (record,) = worker.say(WORK, "ana", {"program_hours": "12"}, PROOF)  # and nothing else
    assert (record["verification"], record["proved"]) == ("verified", [])
    last = worker.determine()
    assert (last["outcome"], last["values"]["ineligible_members"]) == ("pass", {})


@pytest.mark.parametrize(("ref", "answer"), [("ana", "unpaid_hours"), ("ben", "program_hours")])
def test_only_what_was_asked_of_someone_may_wait_for_proof(
    worker: Worker, ref: str, answer: str
) -> None:
    """The decision asks for Ana's hours in a program. That is no reason to put in doubt what is
    proved about Ben, or to add another answer about Ana."""
    with_ben()(worker)
    worker.say("student-status", "ana", {"enrollment": "not_enrolled"})
    worker.say(WORK, "ben", UNABLE, PROOF)
    worker.say(WORK, "ana", SETTLED | {"unfit": False, "weekly_hours": "10"}, PROOF)
    assert _only(worker.determine(), worker)[0] == {"work_program_hours"}
    before = worker.record(WORK, ref)
    error = worker.refused(WORK, ref, {answer: "12"}, status=409, version=before["version"])
    assert error == ("proof_on_record", ["body", "answers", answer])
    assert worker.record(WORK, ref) == before


def test_a_report_that_is_taken_back_leaves_the_proof(worker: Worker) -> None:
    """By herself, Ana would get nothing without her hours, so the application keeps waiting
    (snap-determination.md). A report that is taken back is no "no": it is asked for again."""
    alone()(worker)
    worker.say("student-status", "ana", {"enrollment": "not_enrolled"})
    worker.say(WORK, "ana", SETTLED | {"unfit": False, "weekly_hours": "10"}, PROOF)
    worker.determine()
    (record,) = worker.say(WORK, "ana", {"program_hours": "12"})
    for leave_out in (False, True):
        assert worker.determine(leave_out_unverified=leave_out)["outcome"] == "pending_verification"
    (back,) = worker.say(WORK, "ana", {"program_hours": None}, version=record["version"])
    assert (back["verification"], back["source"]) == ("verified", "document")
    asks = worker.determine()
    assert (asks["outcome"], _only(asks, worker)) == ("unknown", ({"work_program_hours"}, set()))


def test_proof_of_something_else_is_enough_once_the_report_is_taken_back(worker: Worker) -> None:
    """Ana's hours in a program wait for their proof when she proves that she can't work. That
    alone lifts the time limit, so the report must not cost her the decision."""
    alone()(worker)
    worker.say("student-status", "ana", {"enrollment": "not_enrolled"})
    worker.say(WORK, "ana", SETTLED | {"unfit": False, "weekly_hours": "10"}, PROOF)
    worker.determine()
    (record,) = worker.say(WORK, "ana", {"program_hours": "12"})
    (record,) = worker.say(WORK, "ana", {"unfit": True}, PROOF, version=record["version"])
    assert (record["verification"], "unfit" in record["proved"]) == ("unverified", True)
    # Proof of being unfit is enough by itself, beside hours that still wait for theirs (#155).
    assert worker.determine()["outcome"] == "pass"
    (record,) = worker.say(WORK, "ana", {"program_hours": None}, version=record["version"])
    assert (record["verification"], record["source"]) == ("verified", "document")
    assert worker.determine()["outcome"] == "pass"
    # The proof is newer than the decision that asked for the hours, so they don't undo it.
    error = worker.refused(WORK, "ana", {"workfare": True}, status=409, version=record["version"])
    assert error == ("proof_on_record", ["body", "answers", "workfare"])


def test_proof_that_is_enough_is_not_put_in_doubt(worker: Worker) -> None:
    """Being unfit for work is proved and settles it. Hours without proof are refused, unless
    the worker chooses to record them anyway. Even then the decision does not wait for them,
    because what is proved is enough by itself (#155)."""
    alone()(worker)
    worker.say("student-status", "ana", {"enrollment": "not_enrolled"})
    (record,) = worker.say(WORK, "ana", UNABLE, PROOF)
    assert worker.determine()["outcome"] == "pass"
    error = worker.refused(WORK, "ana", {"weekly_hours": "5"}, status=409)
    assert error == ("proof_on_record", ["body", "answers", "weekly_hours"])
    assert worker.determine()["outcome"] == "pass"
    (record,) = worker.say(WORK, "ana", {"weekly_hours": "5"}, wait_for_proof=True)
    assert (record["verification"], record["proved"]) == ("unverified", ["unfit"])
    assert worker.determine()["outcome"] == "pass"


@pytest.mark.parametrize(
    "answer", ["work_study", "on_the_job_training", "training_program_placement"]
)
def test_school_answers_never_wait_for_proof(worker: Worker, answer: str) -> None:
    """Enrollment is proved, and work study is only reported: the rules take that on the
    household's word, so it is recorded beside the proof and settles the question."""
    student(alone())(worker)
    worker.say(WORK, "ana", UNABLE | {"unfit": False}, PROOF)
    (record,) = worker.say("student-status", "ana", {answer: True})
    assert (record["verification"], record["without_proof"]) == ("verified", [answer])
    shown = worker.determine()
    assert (shown["outcome"], shown["facts_to_verify"]) == ("pass", [])


@pytest.mark.parametrize("enrollment", ["full_time", "not_enrolled"])
def test_enrollment_that_cannot_be_proved_does_not_block_a_decision(
    worker: Worker, enrollment: str
) -> None:
    """Work study is proved, and what she says about her enrollment changes. With or without the
    30 days, nothing about school is left open, and neither answer is lost."""
    student(alone(), work_study=True)(worker)
    worker.say(WORK, "ana", UNABLE, PROOF)
    level = {"level": "secondary" if enrollment == "full_time" else None}
    version = worker.record("student-status", "ana")["version"]
    said = {"enrollment": enrollment} | level
    (record,) = worker.say("student-status", "ana", said, version=version)
    assert said.items() <= record["answers"].items()
    assert (record["verification"], record["answers"]["work_study"]) == ("verified", True)
    assert "enrollment" in record["without_proof"]
    for leave_out in (False, True):
        shown = worker.determine(leave_out_unverified=leave_out)
        assert (shown["outcome"], _only(shown, worker)) == ("pass", (set(), set()))


def test_quarters_of_work_that_cannot_be_proved_yet(worker: Worker) -> None:
    """The same for a permanent resident whose status is proved."""
    with_ben(RESIDENT)(worker)
    worker.say("student-status", "ana", {"enrollment": "not_enrolled"})
    worker.say(WORK, "ana", UNABLE, PROOF)
    recent = HISTORY | {"qualified_since": "2025-03-01"}
    worker.say(PAST, "ana", recent, PROOF)
    worker.act(worker.record(STATUS, "ana"), "verify")
    assert _only(worker.determine(), worker) == ({"work_quarters"}, set())
    (record,) = worker.say(STATUS, "ana", {"qualifying_quarters": 44})
    assert (record["verification"], record["proved"]) == ("unverified", ["status"])
    # What waits is the quarters. The status is proved, and nothing says otherwise (#155).
    _without_ana(worker, "work_quarters")
    for leave_out in (False, True):
        shown = worker.determine(leave_out_unverified=leave_out)
        assert "immigration_status" not in _only(shown, worker)[1]
    (record,) = worker.say(STATUS, "ana", {"qualifying_quarters": 44}, PROOF)
    assert record["verification"] == "verified"
    last = worker.determine()
    assert (last["outcome"], last["values"]["ineligible_members"]) == ("pass", {})
