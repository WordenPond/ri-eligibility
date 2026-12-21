"""Deciding a SNAP application from the evidence on record (#113), through the API as its own
role. The rules themselves are tested in test_snap_eligibility.py and api/golden/snap/.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

import json
import re
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.audit import Outcome as AuditOutcome
from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.audit import AuditEvent
from app.models.determinations import Determination, EligibilitySegment
from app.models.financial import ExpenseType, Frequency, IncomeType, ResourceType
from app.models.household import LivingArrangement, RelationshipType, ResidenceType
from app.models.person import IdentifierType, Person, SexAtBirth
from app.models.status import (
    DisabilitySource,
    DisabilityType,
    FacilityType,
    ImmigrationStatus,
)
from app.rules import Program
from app.rules.programs.snap.eligibility import PLACES, SnapEligibilityFacts, SsnAnswer
from app.rules.programs.snap.facts import FACTS
from app.services import person as person_module
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, sync_registry
from app.services.financial import FinancialEvidence
from app.services.household import AddressIn, HouseholdGraph
from app.services.parameters import load_parameters
from app.services.person import DemographicsIn, NameIn, PersonService
from app.services.snap_applications import SnapApplicationService
from app.services.snap_determinations import ANSWERS, OTHER_FACTS, SnapDeterminationService
from app.services.status import StatusEvidence
from tests.auth_helpers import bearer
from tests.db_helpers import DemoMode, fti_access
from tests.figures import as_draft, draft_figures, reviewed_figures

pytestmark = pytest.mark.db

URL = "/v1/snap/applications"
FILED = date(2026, 11, 4)
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Mint = Callable[..., str]
Body = dict[str, Any]

# What a worker records from a document or another source, and what the household says later.
PROVED = Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=FILED)
SAID = Provenance(EvidenceSource.SELF_ATTESTED, reported_on=FILED)
# What the household said, and another source contradicts.
DOUBTED = Provenance(EvidenceSource.SELF_ATTESTED, VerificationStatus.DISCREPANT, reported_on=FILED)
NOT_ENROLLED = {"enrollment": "not_enrolled"}


IDS_AND_TIMES = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|\d{4}-\d\d-\d\d[T ][\d:.]+")


def without_ids(written: str) -> str:
    """A log without its ids and times, which can have the digits of any amount in them."""
    return IDS_AND_TIMES.sub("", written)


def _household(ref: str) -> dict[str, Any]:
    """One of the generated synthetic households (python -m app.synthetic)."""
    households = json.loads(FIXTURES.read_text())["households"]
    return next(h for h in households if h["household_ref"] == ref)  # type: ignore[no-any-return]


@pytest.fixture
def registered(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    owner_session.commit()


@pytest.fixture
def reviewed(owner_session: Session, registered: None) -> None:
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()


class Family:
    """A couple and their two children (hh002) on an application filed through the API, and
    what is added to the record afterwards. ``ana`` earns 3,100 a month; ``kim`` is 9."""

    def __init__(self, api: TestClient, session: Session, mint: Mint) -> None:
        self.api, self.session = api, session
        self.worker = bearer(mint(sub="worker-0001"))
        self.auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
        self.home = _household("hh002")
        self.people = PersonService(session)
        self.graph = HouseholdGraph(session)
        self.money = FinancialEvidence(session)
        self.status = StatusEvidence(session)
        self.facts = PersonFactService(session)
        self.application = ""
        self.applied = FILED
        self.ids: dict[str, uuid.UUID] = {}

    def body(self) -> Body:
        refs = ("ana", "ben", "kim", "leo")
        couple = {"kind": "spouse", "a": "ana", "b": "ben"}
        children = [
            {"kind": "parent", "a": a, "b": b} for a in ("ana", "ben") for b in ("kim", "leo")
        ]
        return {
            "application_date": FILED.isoformat(),
            "applicant": "ana",
            "people": [
                {
                    "ref": ref,
                    "given_name": p["given_name"],
                    "family_name": p["family_name"],
                    "birth_date": p["date_of_birth"],
                    "citizenship_status": "us_citizen",
                    "disabled": False,
                }
                for ref, p in zip(refs, self.home["people"], strict=True)
            ],
            "relationships": [couple, *children],
            "living_together": [list(refs)],
            "purchase_and_prepare_together": [list(refs)],
            "income": [
                {"person": "ana", "type": "wages", "amount": "3100.00", "frequency": "monthly"}
            ],
            "expenses": [
                _bill("rent", "1600.00"),
                _bill("dependent_care", "300.00"),
                _bill("heating_cooling", "140.00"),
            ],
            "resources": [{"owner": "ana", "type": "savings", "value": "812.40"}],
        }

    def file(self, **changes: Any) -> "Family":
        sent = self.body() | changes
        response = self.api.post(URL, json=sent, headers=self.worker)
        assert response.status_code == 201, response.text
        self.applied = date.fromisoformat(sent["application_date"])
        created = response.json()
        self.application = created["application_id"]
        self.ids = {p["ref"]: uuid.UUID(p["person_id"]) for p in created["people"]}
        return self

    def answer(self, code: str, attributes: dict[str, Any], *refs: str, **when: Any) -> None:
        """Record a registered fact about each of ``refs`` (everyone when there are none)."""
        for ref in refs or self.ids:
            self.facts.record(
                self.ids[ref],
                code,
                attributes,
                when.get("source", PROVED),
                when.get("valid_from", FILED),
                when.get("valid_to"),
            )
        self.session.commit()

    def at_home(
        self, *refs: str, arrangement: LivingArrangement = LivingArrangement.PRIVATE_RESIDENCE
    ) -> None:
        where = self.home["address"]
        address = self.graph.address(
            AddressIn(where["line1"], where["city"], where["state"], where["zip"])
        )
        for ref in refs or self.ids:
            self.graph.set_residence(
                self.ids[ref], address.id, ResidenceType.HOME, arrangement, PROVED, FILED
            )
        self.session.commit()

    def numbers(self, *refs: str) -> None:
        known = dict(zip(self.ids, self.home["people"], strict=True))
        for ref in refs or self.ids:
            ssn = known[ref]["ssn"]
            self.people.add_identifier(self.ids[ref], IdentifierType.SSN, ssn, PROVED, FILED)
        self.session.commit()

    def verify(self, *kinds: str) -> None:
        """A worker has seen proof of these incomes, bills or resources (of all of them when
        there are none)."""
        for repository, column in (
            (self.money.income, "income_type"),
            (self.money.expenses, "expense_type"),
            (self.money.valuations, "resource_type"),
        ):
            for row in repository.as_of(FILED):  # type: ignore[attr-defined]
                if not kinds or getattr(row, column) in kinds:
                    repository.correct(row.fact_id, PROVED)  # type: ignore[attr-defined]
        self.session.commit()

    def complete(
        self, *verified: str, numbers: tuple[str, ...] = (), interviewed: bool = True
    ) -> "Family":
        """Everything the rules ask of this household, on record and verified (or only these
        kinds of income, bills and resources). ``numbers``: who has one, if not everyone.
        ``interviewed``: whether the household was interviewed too (#45)."""
        self.at_home()
        self.numbers(*numbers)
        self.answer("snap_disqualification", {"disqualifications": []})
        self.answer("student_status", NOT_ENROLLED, "ana", "ben")
        self.answer("snap_household", {"farmworker": False}, "ana")
        if interviewed:
            self.interviewed()
        self.verify(*verified)
        return self

    def interviewed(self, outcome: str = "held", on: date | None = None) -> "Family":
        """The household's interview for this application, recorded about the applicant (#45):
        on the day it applied, unless ``on`` says otherwise."""
        on = on or self.applied
        attributes = {
            "application_id": self.application,
            "outcome": outcome,
            "on": on.isoformat(),
            "method": "telephone",
        }
        self.answer("snap_interview", attributes, "ana", valid_from=self.applied)
        return self

    # -- what the API answers -------------------------------------------------------------

    def determine(self, **how: Any) -> Body:
        url = f"{URL}/{self.application}/determine"
        response = self.api.post(url, json=how or None, headers=self.worker)
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    def needed(self, shown: Body, key: str = "facts_needed") -> set[tuple[str, str | None]]:
        """The open facts, by name and the ref of the person each is about."""
        refs = {str(i): ref for ref, i in self.ids.items()}
        return {(f["fact"], refs[f["person"]] if f["person"] else None) for f in shown[key]}

    def read(self) -> SnapEligibilityFacts:
        """What the rule is given, with the person ids replaced by refs."""
        application, listed = SnapApplicationService(self.session).get(uuid.UUID(self.application))
        service = SnapDeterminationService(self.session)
        now = self.session.scalars(select(func.now())).one()
        found = service.facts(application, [p.person_id for p in listed], now).model_dump_json()
        self.session.commit()
        for ref, i in self.ids.items():
            found = found.replace(str(i), ref)
        return SnapEligibilityFacts.model_validate_json(found)

    def person(self, ref: str) -> Any:
        return next(p for p in self.read().people if p.id == ref)

    def eligible(self) -> dict[str, tuple[date | None, date | None, uuid.UUID]]:
        """Who is eligible for SNAP as recorded now, for how long, and by which determination."""
        refs = {i: ref for ref, i in self.ids.items()}
        rows = self.session.scalars(
            select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
        ).all()
        self.session.commit()
        assert {r.program for r in rows} <= {Program.SNAP}
        return {
            refs[r.person_id]: (r.period.lower, r.period.upper, r.determination_id) for r in rows
        }


def without_requests(open_facts: list[Body]) -> list[Body]:
    """Without what test_snap_answers_facts.py tests: which requests settle each (#124)."""
    return [{k: f[k] for k in ("fact", "person", "fact_id")} for f in open_facts]


def _bill(kind: str, amount: str, paid_by: str = "ana") -> Body:
    return {"type": kind, "amount": amount, "frequency": "monthly", "paid_by": paid_by}


@pytest.fixture
def family(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Family:
    return Family(api, db_session, mint)


@pytest.fixture
def replays(family: Family) -> Iterator[Callable[[Body], None]]:
    """Checks that a determination replays identically and reads back as it was shown."""

    def check(shown: Body) -> None:
        url = f"/v1/determinations/{shown['determination_id']}"
        again = family.api.post(f"{url}/replay", headers=family.auditor)
        assert again.status_code == 200
        assert again.json() == {
            "determination_id": shown["determination_id"],
            "identical": True,
            "outcome": shown["outcome"],
            "original_outcome": shown["outcome"],
            "code_changed": False,
            "differences": [],
        }
        assert family.api.get(url, headers=family.worker).json() == shown

    yield check


# -- an eligible, an ineligible and an incomplete household ------------------------------------


def test_an_eligible_household(family: Family, replays: Callable[[Body], None]) -> None:
    """Worked by hand from the published figures for October 2026:

    gross income        3,100 (limit for four: 3,575)
    earned income       - 620 (20%)
    standard deduction  - 229
    dependent care      - 300  = 1,951
    shelter: 1,600 rent + 874 utility allowance - 975.50 (half of 1,951) = 1,498.50, capped at 769
    net income          1,182 (limit 2,750)
    allotment           1,023 - 355 (30% of 1,182, rounded up) = 668
    filed November 4    668 x 27/30 = 601.20, rounded down
    """
    shown = family.file().complete().determine()
    assert (shown["outcome"], shown["reason_codes"]) == ("pass", [])
    assert (shown["facts_needed"], shown["facts_to_verify"]) == ([], [])
    assert (shown["program"], shown["rule_id"], shown["rule_version"]) == (
        *("snap", "snap.eligibility"),
        1,
    )
    assert shown["application_id"] == family.application
    assert shown["dates"]["application_date"] == "2026-11-04"
    assert shown["dates"]["benefit_month"] == "2026-11-01"

    everyone = [str(i) for i in family.ids.values()]
    values = shown["values"]
    assert values["household"] == everyone
    assert values["member_roles"] == dict.fromkeys(everyone, "member")
    assert values["ineligible_members"] == {}
    assert {k: Decimal(values[k]) for k in ("gross_income", "net_income")} == {
        "gross_income": 3100,
        "net_income": 1182,
    }
    assert Decimal(values["monthly_allotment"]) == 668
    assert Decimal(values["initial_month_allotment"]) == 601
    assert (values["certification_start"], values["certification_months"]) == ("2026-11-01", 12)
    assert (values["certification_end"], values["expedited"]) == ("2027-10-31", False)
    assert not {"facts_needed", "facts_to_verify"} & set(values)

    # Each member is eligible from the day of application to the end of the period.
    until = date(2027, 11, 1)  # exclusive
    granted = (FILED, until, uuid.UUID(shown["determination_id"]))
    assert family.eligible() == dict.fromkeys(family.ids, granted)
    replays(shown)


def test_a_household_over_the_income_limit(family: Family, replays: Callable[[Body], None]) -> None:
    wages = {"person": "ana", "type": "wages", "amount": "9000.00", "frequency": "monthly"}
    shown = family.file(income=[wages]).complete().determine()
    # Over 185% of the poverty line too, so a TANF-funded service would not help and is not
    # asked about.
    assert (shown["outcome"], shown["facts_needed"]) == ("fail", [])
    assert shown["reason_codes"] == ["SNAP-GROSS-OVER", "SNAP-NET-OVER"]
    assert Decimal(shown["values"]["gross_income"]) == 9000
    assert "monthly_allotment" not in shown["values"]
    assert family.eligible() == {}
    replays(shown)


def test_an_application_by_itself_says_what_is_needed(
    family: Family, replays: Callable[[Body], None]
) -> None:
    """Nothing the form left out is taken for an answer, and each round asks only for what the
    answers so far have not settled."""
    family.file()
    everyone = set(family.ids)

    first = family.determine()
    assert (first["outcome"], first["reason_codes"]) == ("unknown", [])
    assert family.needed(first) == {
        ("living_arrangement", "ana"),  # the others live with ana
        ("homeless", None),  # with rent, the homeless shelter deduction could matter (#152)
        *(("disqualifications", p) for p in everyone),
        *(("ssn", p) for p in everyone),
        *(("enrolled_half_time", p) for p in ("ana", "ben")),
        ("migrant_or_seasonal_farmworker", None),
        ("interview", "ana"),  # before it is certified (#45)
    }
    assert {f["fact"] for f in first["facts_needed"]} <= set(FACTS)
    # No figure is given that could turn out wrong. Expedited service rests on the answers given.
    assert set(first["values"]) == {"household", "expedited"}
    assert family.eligible() == {}
    replays(first)

    family.at_home()
    family.numbers("ana", "ben")
    family.answer("ssn_status", {"status": "applied"}, "kim")
    family.answer("snap_household", {"farmworker": False}, "ana")
    second = family.determine()
    assert family.needed(second) == {
        *(("disqualifications", p) for p in everyone),
        *(("enrolled_half_time", p) for p in ("ana", "ben")),
        ("ssn", "leo"),
        ("interview", "ana"),
    }
    assert family.eligible() == {}
    replays(second)

    family.answer("ssn_status", {"status": "good_cause"}, "leo")
    family.answer("snap_disqualification", {"disqualifications": []})
    family.answer("student_status", NOT_ENROLLED, "ana", "ben")
    assert family.needed(family.determine()) == {("interview", "ana")}
    family.interviewed()
    third = family.determine()
    assert (third["outcome"], third["facts_needed"]) == ("pending_verification", [])
    # What they own isn't among them: with the TANF-funded service every household has, no
    # resource limit applies (RICR 1.5.1(A)(7), (H)(1)(a); C19).
    assert family.needed(third, "facts_to_verify") == {("income", "ana"), ("expense", "ana")}
    # Provisional, so nobody is eligible yet.
    assert Decimal(third["values"]["monthly_allotment"]) == 668
    assert family.eligible() == {}
    replays(third)

    # Each fact to verify says which record it is.
    (income,) = [f for f in third["facts_to_verify"] if f["fact"] == "income"]
    (wages,) = family.money.income.as_of(FILED)
    assert income["fact_id"] == str(wages.fact_id)
    family.session.commit()
    family.verify("wages", "heating_cooling", "savings")  # not rent or child care
    last = family.determine()
    assert last["outcome"] == "pass"
    # Good cause for not having applied for a number covers one more month.
    assert last["values"]["members_until"] == {str(family.ids["leo"]): "2026-12-31"}
    assert {ref: period[:2] for ref, period in family.eligible().items()} == {
        **dict.fromkeys(("ana", "ben", "kim"), (FILED, date(2027, 11, 1))),
        "leo": (FILED, date(2027, 1, 1)),
    }
    for shown in (first, second, third, last):  # what was recorded has not changed
        replays(shown)


# -- deciding without what is not verified ------------------------------------------------------


def _amounts(shown: Body) -> dict[str, Decimal]:
    return {
        name.removeprefix("monthly_allotment"): Decimal(value)
        for name, value in shown["values"].items()
        if name.startswith("monthly_allotment")
    }


def test_a_household_may_be_decided_without_a_bill_it_has_not_verified(
    family: Family, replays: Callable[[Body], None]
) -> None:
    """Without the heating bill of test_an_eligible_household, shelter is 1,600 - 975.50 = 625
    over half of 1,951, so 1,326 net: 1,023 - 398 = 625 instead of 668."""
    family.file().complete("wages", "savings")
    waiting = family.determine()
    assert waiting["outcome"] == "pending_verification"
    assert _amounts(waiting) == {"": 668, "_without_unverified": 625}
    assert family.needed(waiting, "facts_to_verify") == {("expense", "ana")}
    assert family.determine(leave_out_unverified=False)["outcome"] == "pending_verification"
    assert family.eligible() == {}

    decided = family.determine(leave_out_unverified=True)
    assert (decided["outcome"], decided["facts_needed"]) == ("pass", [])
    assert _amounts(decided) == {"": 625, "_if_verified": 668}
    assert decided["facts_to_verify"] == waiting["facts_to_verify"]  # still worth proving
    assert {d for _, _, d in family.eligible().values()} == {uuid.UUID(decided["determination_id"])}
    # The choice is part of the record, so it can be explained and replayed.
    chosen = [
        family.session.get_one(Determination, uuid.UUID(shown["determination_id"])).input_snapshot
        for shown in (waiting, decided)
    ]
    assert [c["leave_out_unverified"] for c in chosen] == [False, True]
    family.session.commit()

    family.verify("heating_cooling")
    proved = family.determine(leave_out_unverified=True)  # there is nothing left to leave out
    assert (proved["outcome"], proved["facts_to_verify"]) == ("pass", [])
    assert _amounts(proved) == {"": 668}
    for shown in (waiting, decided, proved):
        replays(shown)


def test_the_rest_of_a_household_may_be_decided_without_a_member_not_yet_verified(
    family: Family, replays: Callable[[Body], None]
) -> None:
    """With Ben: 2,800 - 560 - 229 - 300 = 1,711, less 769 is 942 net; 1,023 - 283 = 740.
    Without him, as in test_only_members_who_can_take_part_become_eligible, 521."""
    body = family.body()
    body["people"][1]["citizenship_status"] = "lawful_permanent_resident"
    wages = body["income"][0] | {"amount": "2800.00"}
    family.file(people=body["people"], income=[wages]).complete()
    ben = family.ids["ben"]
    (status,) = family.status.immigration.as_of(FILED, person_id=ben)
    family.status.immigration.correct(status.fact_id, SAID, status_granted_on=date(2015, 3, 1))
    family.session.commit()
    waiting = family.determine()
    assert (waiting["outcome"], waiting["facts_needed"]) == ("pending_verification", [])
    assert _amounts(waiting) == {"": 740, "_without_unverified": 521}
    assert family.needed(waiting, "facts_to_verify") == {("immigration_status", "ben")}

    decided = family.determine(leave_out_unverified=True)
    assert (decided["outcome"], _amounts(decided)) == ("pass", {"": 521, "_if_verified": 740})
    assert decided["values"]["ineligible_members"] == {str(ben): ["SNAP-NOT-VERIFIED"]}
    assert set(family.eligible()) == {"ana", "kim", "leo"}

    family.status.immigration.correct(status.fact_id, PROVED)
    family.session.commit()
    proved = family.determine()
    assert (proved["outcome"], _amounts(proved)) == ("pass", {"": 740})
    assert set(family.eligible()) == {"ana", "ben", "kim", "leo"}
    for shown in (waiting, decided, proved):
        replays(shown)


def test_an_application_for_a_number_counts_once_it_is_proved(
    family: Family, replays: Callable[[Body], None]
) -> None:
    """Leo has no number yet (7 CFR 273.6(b)(2)(ii)), and like Ben no income, so the amounts are
    those of the test above."""
    wages = family.body()["income"][0] | {"amount": "2800.00"}
    family.file(income=[wages]).complete(numbers=("ana", "ben", "kim"))
    leo = family.ids["leo"]
    family.answer("ssn_status", {"status": "applied"}, "leo", source=SAID)
    (said,) = family.facts.as_of(leo, "ssn_status", FILED)
    family.session.commit()
    waiting = family.determine()
    assert (waiting["outcome"], waiting["facts_needed"]) == ("pending_verification", [])
    assert _amounts(waiting) == {"": 740, "_without_unverified": 521}
    assert without_requests(waiting["facts_to_verify"]) == [
        {"fact": "ssn", "person": str(leo), "fact_id": str(said.fact.fact_id)}
    ]

    decided = family.determine(leave_out_unverified=True)
    assert (decided["outcome"], _amounts(decided)) == ("pass", {"": 521, "_if_verified": 740})
    assert decided["values"]["ineligible_members"] == {str(leo): ["SNAP-NOT-VERIFIED"]}
    assert set(family.eligible()) == {"ana", "ben", "kim"}

    family.facts.correct(said.fact.fact_id, {"status": "applied"}, PROVED)
    family.session.commit()
    proved = family.determine()
    assert (proved["outcome"], _amounts(proved)) == ("pass", {"": 740})
    assert set(family.eligible()) == {"ana", "ben", "kim", "leo"}
    for shown in (waiting, decided, proved):
        replays(shown)

    # With a number on record, what was said before no longer matters.
    family.answer("ssn_status", {"status": "applied"}, "leo", source=SAID)
    family.numbers("leo")
    assert family.person("leo").ssn_record is None
    assert family.determine()["outcome"] == "pass"


def test_a_disqualification_counts_once_it_is_verified(
    family: Family, replays: Callable[[Body], None]
) -> None:
    """A match for Ben, who has no income, so the amounts are those of the two tests above
    (7 CFR 273.2(f)(11)(ii), 273.11(c)(1))."""
    wages = family.body()["income"][0] | {"amount": "2800.00"}
    family.file(income=[wages]).complete()
    ben = family.ids["ben"]
    match = {"disqualifications": ["intentional_program_violation"]}
    asked = Provenance(EvidenceSource.CASEWORKER, VerificationStatus.PENDING, reported_on=FILED)
    family.answer("snap_disqualification", match, "ben", source=asked)
    on_record = family.facts.as_of(ben, "snap_disqualification", FILED)
    (found,) = [f for f in on_record if f.fact.verification_status is VerificationStatus.PENDING]
    family.session.commit()
    waiting = family.determine()
    assert (waiting["outcome"], waiting["facts_needed"]) == ("pending_verification", [])
    assert _amounts(waiting) == {"": 740, "_without_unverified": 740}
    assert without_requests(waiting["facts_to_verify"]) == [
        {"fact": "disqualifications", "person": str(ben), "fact_id": str(found.fact.fact_id)}
    ]
    assert waiting["values"]["ineligible_members"] == {}

    decided = family.determine(leave_out_unverified=True)
    assert (decided["outcome"], _amounts(decided)) == ("pass", {"": 740})
    assert decided["facts_to_verify"] == waiting["facts_to_verify"]
    assert set(family.eligible()) == {"ana", "ben", "kim", "leo"}

    family.facts.correct(found.fact.fact_id, match, PROVED)
    family.session.commit()
    verified = family.determine()
    assert (verified["outcome"], verified["facts_to_verify"]) == ("pass", [])
    assert _amounts(verified) == {"": 521}
    assert verified["values"]["ineligible_members"] == {str(ben): ["SNAP-DISQ-IPV"]}
    for shown in (waiting, decided, verified):
        replays(shown)


def test_income_is_never_left_out(family: Family) -> None:
    family.file().complete("heating_cooling", "savings")
    shown = family.determine(leave_out_unverified=True)
    assert (shown["outcome"], _amounts(shown)) == ("pending_verification", {"": 668})
    assert family.needed(shown, "facts_to_verify") == {("income", "ana")}
    assert family.eligible() == {}


def test_how_to_decide_is_one_yes_or_no(family: Family) -> None:
    family.file()
    url = f"{URL}/{family.application}/determine"
    for body in ({"leave_out_unverified": None}, {"leave_out": True}, []):
        assert family.api.post(url, json=body, headers=family.worker).status_code == 422
    assert family.session.scalar(select(func.count()).select_from(Determination)) == 0


@pytest.mark.parametrize(
    "pay",
    [
        {"amount": "18.50", "frequency": "hourly", "hours_per_week": "30"},
        {"amount": "555.00", "frequency": "weekly"},
    ],
    ids=["hourly", "weekly"],
)
def test_hourly_pay_comes_to_the_same_as_that_pay_by_the_week(family: Family, pay: Body) -> None:
    """$18.50 x 30 hours is $555 a week; x 4.3333 is 2,405 a month (218-RICR-20-00-1 section
    1.6.8(C)(5)). 2,405 - 481 - 229 - 300 = 1,395; shelter at the cap, 769; 626 net;
    1,023 - 188 = 835."""
    family.file(income=[family.body()["income"][0] | pay]).complete()
    shown = family.determine()
    assert shown["outcome"] == "pass"
    figures = ("gross_income", "net_income", "monthly_allotment")
    assert [Decimal(shown["values"][name]) for name in figures] == [2405, 626, 835]


def test_overtime_at_another_rate_is_an_income_of_its_own(family: Family) -> None:
    """$18.50 x 30 and $27.75 x 4 hours are $555 and $111 a week, so 2,405 and 481 a month. The
    work rules go by the hours of both, 34."""
    pay = family.body()["income"][0] | {"frequency": "hourly"}
    usual = pay | {"amount": "18.50", "hours_per_week": "30"}
    overtime = pay | {"amount": "27.75", "hours_per_week": "4"}
    family.file(income=[usual, overtime]).complete()
    shown = family.determine()
    assert (shown["outcome"], Decimal(shown["values"]["gross_income"])) == ("pass", Decimal(2886))
    trace = json.dumps(shown["trace"])
    used = re.findall(r'"name": "weekly_work_hours", "value": "([0-9.]+)"', trace)
    assert {Decimal(hours) for hours in used} == {Decimal(34), Decimal(0)}  # Ben has no job


# -- who can take part ---------------------------------------------------------------------


def test_only_members_who_can_take_part_become_eligible(family: Family) -> None:
    """For three: 2,800 gross - 560 - 217 - 300 = 1,723; shelter at the cap, 769; 954 net;
    808 - 287 = 521."""
    body = family.body()
    body["people"][1]["citizenship_status"] = "undocumented"
    wages = body["income"][0] | {"amount": "2800.00"}
    family.file(people=body["people"], income=[wages]).complete()
    shown = family.determine()
    ben = str(family.ids["ben"])
    assert (shown["outcome"], Decimal(shown["values"]["monthly_allotment"])) == ("pass", 521)
    assert shown["values"]["ineligible_members"] == {ben: ["SNAP-STATUS-INELIGIBLE"]}
    assert shown["values"]["member_roles"][ben] == "excluded_prorate"
    assert set(family.eligible()) == {"ana", "kim", "leo"}


def test_the_applicant_need_not_be_one_of_them(family: Family) -> None:
    body = family.body()
    body["people"][0]["citizenship_status"] = "undocumented"
    family.file(people=body["people"]).complete()
    shown = family.determine()
    assert (shown["outcome"], set(family.eligible())) == ("pass", {"ben", "kim", "leo"})
    row = family.session.get_one(Determination, uuid.UUID(shown["determination_id"]))
    assert row.person_id == family.ids["ana"]
    assert row.other_person_ids == [family.ids[p] for p in ("ben", "kim", "leo")]


# -- deciding again ------------------------------------------------------------------------


def test_a_correction_changes_the_next_determination_and_not_the_last(
    family: Family, replays: Callable[[Body], None]
) -> None:
    first = family.file().complete().determine()
    (wages,) = family.money.income.as_of(FILED)
    family.money.income.correct(wages.fact_id, PROVED, amount=Decimal("2600.00"))
    family.session.commit()
    second = family.determine()
    assert Decimal(first["values"]["gross_income"]) == 3100
    assert Decimal(second["values"]["gross_income"]) == 2600
    assert first["determination_id"] != second["determination_id"]
    replays(first)
    replays(second)


def test_facts_are_those_true_on_the_application_date(family: Family) -> None:
    family.file()
    later, earlier = date(2026, 11, 20), date(2026, 10, 1)
    family.money.income.change(
        family.money.income.as_of(FILED)[0].lineage_id, later, PROVED, amount=Decimal("5000.00")
    )
    family.answer("snap_household", {"farmworker": True}, "ana", valid_from=later)
    family.answer(
        "energy_assistance", {"received": True}, "ana", valid_from=earlier, valid_to=FILED
    )
    family.answer("ssn_status", {"status": "refused"}, "ben", valid_from=earlier)
    facts = family.read()
    assert [i.amount for i in facts.income] == [Decimal("3100.00")]
    assert (facts.circumstances.farmworker, facts.energy_assistance) == (None, None)
    assert facts.people[1].ssn is SsnAnswer.REFUSED  # still true


def test_facts_are_those_known_at_the_recorded_time(family: Family) -> None:
    family.file()
    application, listed = SnapApplicationService(family.session).get(uuid.UUID(family.application))
    people = [p.person_id for p in listed]
    before = family.session.scalars(select(func.now())).one()
    family.session.commit()
    family.at_home()
    family.verify("wages")
    service = SnapDeterminationService(family.session)
    then = service.facts(application, people, before)
    now = service.facts(application, people, datetime.now(UTC))
    homes = [{p.living_arrangement for p in facts.people} for facts in (then, now)]
    assert homes == [{None}, {LivingArrangement.PRIVATE_RESIDENCE}]
    proof = [facts.income[0].verification for facts in (then, now)]
    assert proof == [VerificationStatus.UNVERIFIED, VerificationStatus.VERIFIED]


# -- from evidence to what the rule is given --------------------------------------------------


def test_columns_the_form_does_not_fill_are_not_answers(family: Family) -> None:
    facts = family.file().read()
    for person in facts.people:
        status = person.status
        assert status is not None and status.status is ImmigrationStatus.US_CITIZEN
        assert (status.granted_on, status.qualifying_quarters) == (None, None)
        assert status.military_connection is None  # the column says false
        for record in (person.birth_record, person.lives_with_record, person.eats_with_record):
            assert record is not None and record.fact_id is not None
            assert record.verification is VerificationStatus.UNVERIFIED
        answered = {"id", "birth_date", "status"}
        answered |= {"birth_record", "lives_with_record", "eats_with_record"}
        unanswered = person.model_dump(exclude=answered)
        # Not an answer: what the agency's own records say (#182).
        assert unanswered.pop("takes_part_elsewhere") is False
        assert unanswered.pop("findings") == unanswered.pop("benefits") == []
        assert set(unanswered.values()) == {None}
    assert facts.circumstances.model_dump(exclude={"source", "verification"}) == {
        "fact_id": None,
        "tanf_funded_service": None,
        "farmworker": None,
        "destitute": None,
        "average_expenses": None,
    }
    assert facts.energy_assistance is None


def test_what_is_on_record_about_a_person(family: Family) -> None:
    body = family.body()
    body["people"][1] |= {"citizenship_status": "lawful_permanent_resident", "disabled": True}
    family.file(people=body["people"])
    ben = family.ids["ben"]
    (status,) = family.status.immigration.as_of(FILED, person_id=ben)
    family.status.immigration.correct(
        status.fact_id,
        PROVED,
        status_granted_on=date(2024, 5, 6),
        prior_status=ImmigrationStatus.PAROLEE,
        qualifying_quarters=12,
        military_connection=True,
    )
    family.status.record_disability(
        ben,
        DisabilityType.DISABLED,
        DisabilitySource.VETERANS_AFFAIRS,
        PROVED,
        FILED,
        va_rating_percent=70,
    )
    history = {
        "earlier_statuses": ["asylee"],
        "qualified_since": "2021-02-03",
        "groups": [],
        "military_connection": False,
        "lawfully_residing_on_august_22_1996": False,
    }
    school = {
        "enrollment": "half_time",
        "level": "post_secondary",
        "school_name": "Synthetic College",
        "work_study": True,
    }
    living = {"arrangement": "boarder", "pays_reasonable_board": False, "place": "home"}
    work = {
        "unfit": False,
        "pregnant": False,
        "weekly_hours": "12.5",
        "unpaid_hours": "6",
        "program_hours": "1.5",
        "countable_months": ["2026-09-01"],
        "extension_months": ["2026-10-01"],
    }
    for code, attributes in (
        ("immigration_history", history),
        ("student_status", school),
        ("snap_living_situation", living),
        ("snap_work_status", work),
        ("snap_disqualification", {"disqualifications": ["work_requirement"]}),
        ("disability_benefit", {"benefit": "railroad_disability"}),
        ("disability_benefit", {"benefit": "disability_gpa"}),
        ("ri_works_coverage", {"covered": True}),
    ):
        family.answer(code, attributes, "ben")
    person = family.person("ben")

    assert person.birth_date == date(1986, 10, 21)
    assert person.status.model_dump(exclude={"fact_id"}) == {
        "source": EvidenceSource.DOCUMENT,
        "verification": VerificationStatus.VERIFIED,
        "status": ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT,
        "granted_on": date(2024, 5, 6),
        "prior_status": ImmigrationStatus.PAROLEE,
        "qualifying_quarters": 12,
        "military_connection": True,
    }
    assert person.status.fact_id == status.fact_id
    assert person.conditions.earlier_statuses == [ImmigrationStatus.ASYLEE]
    assert person.conditions.qualified_since == date(2021, 2, 3)
    assert person.conditions.military_connection is False
    assert (person.enrollment.enrollment, person.enrollment.level) == (
        "half_time",
        "post_secondary",
    )
    assert (person.enrollment.work_study, person.enrollment.on_the_job_training) == (True, None)
    assert (person.living.arrangement, person.living.pays_reasonable_board) == ("boarder", False)
    assert (person.living.place, person.living.joins_household) == ("home", None)
    assert (person.work.unfit, person.work.weekly_hours) == (False, Decimal("12.5"))
    assert (person.work.unpaid_hours, person.work.program_hours) == (6, Decimal("1.5"))
    assert person.work.countable_months == [date(2026, 9, 1)]
    assert person.work.extension_months == [date(2026, 10, 1)]
    assert person.work.cares_for_incapacitated is None
    assert (person.disqualifications, person.pregnant) == (["work_requirement"], False)
    assert person.ri_works.covered is True
    assert [(f.determined_by, f.va_rating_percent) for f in person.findings] in (
        [("self_reported", None), ("veterans_affairs", 70)],
        [("veterans_affairs", 70), ("self_reported", None)],
    )
    assert [b.benefit for b in person.benefits] == ["railroad_disability", "disability_gpa"]
    # Each carries its source, whether it was verified, and which record it is.
    for recorded in (
        *(person.conditions, person.enrollment, person.living, person.work),
        *(person.ri_works, person.disqualification_record),
    ):
        assert recorded.verification is VerificationStatus.VERIFIED
        assert recorded.fact_id is not None

    # The name of a school is not needed, so it is not copied into the determination.
    assert "Synthetic College" not in family.read().model_dump_json()
    # Someone else's answers are not theirs.
    assert family.person("ana").enrollment is None


def test_the_latest_answer_counts(family: Family) -> None:
    family.file()
    for answered in ("refused", "applied"):
        family.answer("ssn_status", {"status": answered}, "ana")
    for hours in ("30", "8"):
        family.answer("snap_work_status", {"weekly_hours": hours}, "ana")
    person = family.person("ana")
    assert (person.ssn, person.work.weekly_hours) == (SsnAnswer.APPLIED, Decimal(8))
    family.numbers("ana")  # a number on record is the answer, whatever was said before
    assert family.person("ana").ssn is SsnAnswer.PROVIDED


def test_a_record_made_by_mistake_is_no_answer(family: Family) -> None:
    family.file().complete()
    for records in (family.people.demographics, family.status.immigration):
        (wrong,) = records.as_of(FILED, person_id=family.ids["ben"])
        records.retract(wrong.fact_id)  # type: ignore[attr-defined]
    family.session.commit()
    assert (family.person("ben").birth_date, family.person("ben").status) == (None, None)
    shown = family.determine()
    assert (shown["outcome"], family.needed(shown)) == ("unknown", {("birth_date", "ben")})

    family.people.demographics.record(
        PROVED,
        FILED,
        person_id=family.ids["ben"],
        date_of_birth=date(1986, 10, 21),
        sex_at_birth=SexAtBirth.UNKNOWN,
        preferred_language="und",
    )
    family.session.commit()
    assert family.needed(family.determine()) == {("immigration_status", "ben")}


def test_a_medical_bill_that_does_not_say_whose_it_is(family: Family) -> None:
    """Only an elderly or disabled member's is deducted, so it matters whose it is."""
    body = family.body()
    body["people"][2]["disabled"] = True  # kim
    family.file(people=body["people"], expenses=[*body["expenses"], _bill("medical", "80.00")])
    family.complete()
    family.answer("disability_benefit", {"benefit": "ssi"}, "kim")
    (bill,) = [e for e in family.read().expenses if e.type is ExpenseType.MEDICAL]
    assert bill.for_person is None
    shown = family.determine()
    assert family.needed(shown) == {("medical_expense_is_for", "ana")}
    assert shown["facts_needed"][0]["fact_id"] == str(bill.fact_id)

    family.money.expenses.correct(bill.fact_id, PROVED, for_person_id=family.ids["kim"])
    family.session.commit()
    assert family.determine()["outcome"] == "pass"


def test_a_pregnancy_on_record_for_another_program_counts(family: Family) -> None:
    family.file()
    family.answer("snap_work_status", {"pregnant": False}, "ana", source=DOUBTED)
    ana = family.person("ana")
    assert (ana.pregnant, ana.pregnancy_record.fact_id) == (False, ana.work.fact_id)
    assert ana.pregnancy_record.contradicted
    family.answer("pregnancy", {"expected_due_date": "2027-03-01"}, "ana")
    ana, ben = family.person("ana"), family.person("ben")
    assert (ana.pregnant, ana.pregnancy_record.accepted) == (True, True)
    assert (ben.pregnant, ben.pregnancy_record) == (None, None)


def test_an_older_version_of_a_fact_still_counts(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    family.file()
    get = FACT_TYPES.get
    monkeypatch.setattr(FACT_TYPES, "get", lambda code, version=None: get(code, version or 1))
    family.answer("student_status", {"level": "secondary", "enrollment": "full_time"}, "leo")
    monkeypatch.undo()
    (row,) = family.facts.facts.as_of(FILED, person_id=family.ids["leo"])
    assert row.fact_type_version == 1
    family.session.commit()
    school = family.person("leo").enrollment
    assert (school.level, school.enrollment, school.work_study) == ("secondary", "full_time", None)


@pytest.mark.parametrize(("before", "now"), [(True, True), (False, None)])
def test_a_no_in_the_first_version_of_a_living_situation_is_no_answer(
    family: Family, monkeypatch: pytest.MonkeyPatch, before: bool, now: bool | None
) -> None:
    """It held ``false`` as well when nobody had asked the household (#160)."""
    family.file()
    get = FACT_TYPES.get
    monkeypatch.setattr(FACT_TYPES, "get", lambda code, version=None: get(code, version or 1))
    family.answer(
        "snap_living_situation", {"arrangement": "foster", "joins_household": before}, "leo"
    )
    monkeypatch.undo()
    (row,) = family.facts.facts.as_of(FILED, person_id=family.ids["leo"])
    assert (row.fact_type_version, row.attributes["joins_household"]) == (1, before)
    family.session.commit()
    assert family.person("leo").living.joins_household is now


@pytest.mark.parametrize("facility", list(FacilityType))
def test_a_stay_says_where_someone_is_living(family: Family, facility: FacilityType) -> None:
    """More than the home address does. Only kinds that surely are institutions settle it; the
    others are asked about, and the determination never says which kind it was."""
    family.file().at_home()
    pending = False if facility is FacilityType.CORRECTIONAL else None
    stay = family.status.admit(
        family.ids["ben"],
        facility,
        "Synthetic Facility",
        PROVED,
        date(2026, 10, 1),
        pending_disposition=pending,
    )
    family.session.commit()
    known = {
        FacilityType.NURSING_FACILITY: LivingArrangement.NURSING_FACILITY,
        FacilityType.ICF_IID: LivingArrangement.ICF_IID,
        FacilityType.CORRECTIONAL: LivingArrangement.INCARCERATED,
    }
    place = family.person("ben").stay
    assert place is known.get(facility, LivingArrangement.OTHER)
    assert (place in PLACES) == (facility in known)
    assert family.person("ben").living_arrangement is LivingArrangement.PRIVATE_RESIDENCE
    assert family.person("ana").stay is None
    family.status.discharge(stay, date(2026, 11, 1), PROVED)
    family.session.commit()
    assert family.person("ben").stay is None


def test_income_bills_and_resources(family: Family) -> None:
    family.file(income=[], expenses=[], resources=[])
    ana, ben, kim = (family.ids[p] for p in ("ana", "ben", "kim"))
    money = family.money
    job = money.record_employment(
        ana, "Synthetic Bakery", PROVED, FILED, hours_per_week=Decimal("31.5")
    )
    money.record_income(
        ana, IncomeType.WAGES, Decimal("700"), Frequency.BIWEEKLY, PROVED, FILED, employment=job
    )
    money.record_income(
        ana,
        IncomeType.WAGES,
        Decimal("16"),
        Frequency.HOURLY,
        SAID,
        FILED,
        hours_per_week=Decimal(6),
        employment=job,
    )
    money.record_income(
        ben,
        IncomeType.SELF_EMPLOYMENT,
        Decimal("900"),
        Frequency.MONTHLY,
        SAID,
        FILED,
        business_expenses=Decimal("250"),
    )
    care = money.record_expense(
        ben, ExpenseType.MEDICAL, Decimal("80"), Frequency.MONTHLY, SAID, FILED, for_person_id=kim
    )
    facts = family.read()
    incomes = {(i.person, i.frequency): i for i in facts.income}
    # Hours come from the pay when it has them, and otherwise from the job, whose record is then
    # the one that shows them.
    with_the_job, with_the_pay = (
        incomes["ana", frequency] for frequency in (Frequency.BIWEEKLY, Frequency.HOURLY)
    )
    assert (with_the_job.hours_per_week, with_the_pay.hours_per_week) == (Decimal("31.5"), 6)
    assert with_the_job.hours_record is not None
    assert with_the_job.hours_record.model_dump() == {
        "fact_id": job.fact_id,
        "source": EvidenceSource.DOCUMENT,
        "verification": VerificationStatus.VERIFIED,
    }
    business = incomes["ben", Frequency.MONTHLY]
    assert (business.hours_per_week, business.business_expenses) == (None, Decimal("250.00"))
    assert with_the_pay.hours_record is business.hours_record is None
    assert incomes["ana", Frequency.BIWEEKLY].verification is VerificationStatus.VERIFIED
    (bill,) = facts.expenses
    assert (bill.type, bill.amount, bill.paid_by, bill.for_person, bill.fact_id) == (
        ExpenseType.MEDICAL,
        Decimal("80.00"),
        "ben",
        "kim",
        care.fact_id,
    )


def test_shares_of_what_people_own(family: Family) -> None:
    family.file(resources=[])
    outsider = family.people.create_person(
        SAID, FILED, *_about(_household("hh001")["people"][0])
    ).id
    ana, ben = family.ids["ana"], family.ids["ben"]
    shared = family.money.create_resource(
        ResourceType.VEHICLE,
        Decimal("9000"),
        {ana: Decimal("0.5"), outsider: Decimal("0.25")},
        SAID,
        FILED,
        encumbrance=Decimal("4000"),
    )
    family.money.add_owner(shared.id, ben, Decimal("0.25"), PROVED, FILED, can_access=False)
    mistaken = family.money.create_resource(
        ResourceType.CASH, Decimal("75000"), {ana: Decimal(1)}, SAID, FILED
    )
    family.money.create_resource(
        ResourceType.SAVINGS, Decimal("90000"), {outsider: Decimal(1)}, SAID, FILED
    )
    family.session.commit()
    (wrong,) = family.money.valuations.as_of(FILED, resource_id=mistaken.id)
    family.money.valuations.retract(wrong.fact_id)
    family.session.commit()
    (found,) = family.read().resources
    assert (found.type, found.value, found.owed) == (ResourceType.VEHICLE, 9000, 4000)
    assert [(o.person, o.share, o.can_access, o.verification) for o in found.owners] == [
        ("ana", Decimal("0.5"), True, VerificationStatus.UNVERIFIED),
        ("ben", Decimal("0.25"), False, VerificationStatus.VERIFIED),
    ]


def _about(p: dict[str, Any]) -> tuple[Any, Any]:
    born = date.fromisoformat(p["date_of_birth"])
    return (
        NameIn(p["given_name"], p["family_name"]),
        DemographicsIn(born, SexAtBirth.UNKNOWN),
    )


@pytest.mark.parametrize("descending", [False, True])
def test_relationships_that_matter_to_snap(
    family: Family, monkeypatch: pytest.MonkeyPatch, descending: bool
) -> None:
    """A pair is stored once, from the lower person id to the higher, so check both orders."""
    ids = iter(sorted((uuid.uuid4() for _ in range(5)), reverse=descending))
    monkeypatch.setattr(person_module, "Person", lambda status: Person(id=next(ids), status=status))
    family.file(relationships=[])
    ana, ben, kim, leo = family.ids.values()
    outsider = family.people.create_person(
        SAID, FILED, *_about(_household("hh001")["people"][0])
    ).id
    graph = family.graph
    for person, other, kind in (
        (ana, ben, RelationshipType.SPOUSE),
        (ana, kim, RelationshipType.STEP_PARENT),
        (ben, kim, RelationshipType.ADOPTIVE_PARENT),
        (leo, ana, RelationshipType.CHILD),
        (kim, leo, RelationshipType.SIBLING),
        (outsider, leo, RelationshipType.PARENT),
    ):
        graph.relate(person, other, kind, SAID, FILED)
    control = graph.set_parental_control(leo, ben, DOUBTED, FILED)
    graph.set_parental_control(kim, outsider, SAID, FILED)
    family.session.commit()
    monkeypatch.undo()
    found = family.read().relationships
    assert [(r.kind, r.a, r.b) for r in found] == [
        ("spouse", "ana", "ben"),
        ("parent", "ana", "kim"),
        ("parent", "ana", "leo"),
        ("parent", "ben", "kim"),
        ("parental_control", "ben", "leo"),
    ]
    # Each comes with its own record.
    assert len({r.fact_id for r in found} - {None}) == len(found)
    assert [r.fact_id for r in found if r.contradicted] == [control.fact_id]


def test_facts_about_the_household_are_recorded_about_the_applicant(family: Family) -> None:
    family.file()
    everything = {
        "tanf_funded_service": True,
        "farmworker": False,
        "destitute": False,
        "average_expenses": True,
    }
    family.answer("snap_household", {"farmworker": True}, "ben")
    family.answer("energy_assistance", {"received": True}, "ben")
    family.answer("heating_or_cooling", {"billed": True}, "ben")
    assert family.read().circumstances.farmworker is None
    assert family.read().energy_assistance is family.read().heating_or_cooling is None
    family.answer("snap_household", everything, "ana", source=DOUBTED)
    family.answer("energy_assistance", {"received": False}, "ana")
    family.answer("heating_or_cooling", {"billed": False}, "ana")
    facts = family.read()
    assert {k: getattr(facts.circumstances, k) for k in everything} == everything
    assert facts.circumstances.contradicted and facts.circumstances.fact_id is not None
    assert facts.energy_assistance is not None and facts.energy_assistance.received is False
    assert facts.heating_or_cooling is not None and facts.heating_or_cooling.billed is False


# The records about Ben that the form or a worker made, by the open fact each of them is for.
RECORDS: dict[str, tuple[Callable[[Family], Any], dict[str, Any]]] = {
    "birth_date": (lambda f: f.people.demographics, {}),
    "living_arrangement": (lambda f: f.graph.residences, {}),
    "lives_together": (lambda f: f.graph.living_members, {}),
    "eats_together": (lambda f: f.graph.meal_members, {}),
    "immigration_status": (lambda f: f.status.immigration, {}),
    "enrolled_half_time": (lambda f: f.facts.facts, {"fact_type_code": "student_status"}),
    "disqualifications": (lambda f: f.facts.facts, {"fact_type_code": "snap_disqualification"}),
    "relationship": (lambda f: f.graph.relationships, {"rel_type": RelationshipType.SPOUSE}),
}


# Spouses are one household however they eat, and people who share meals are one whoever they
# are. So each of these is settled only in a family where it makes a difference.
ANAS_CHILDREN = [{"kind": "parent", "a": "ana", "b": child} for child in ("kim", "leo")]
IT_MATTERS: dict[str, dict[str, Any]] = {
    "eats_together": {"relationships": ANAS_CHILDREN},
    "relationship": {
        "relationships": [{"kind": "spouse", "a": "ana", "b": "ben"}, *ANAS_CHILDREN],
        "purchase_and_prepare_together": [["ana", "kim", "leo"], ["ben"]],
    },
}


@pytest.mark.parametrize("fact", RECORDS)
def test_what_another_source_contradicts_is_settled_before_the_decision(
    family: Family, replays: Callable[[Body], None], fact: str
) -> None:
    """7 CFR 273.2(f)(4)(iv). Whichever kind of record it is, and even if it was verified."""
    family.file(**IT_MATTERS.get(fact, {})).complete()
    if fact == "eats_together":  # housemates are asked whether one is the other's boarder
        family.answer("snap_living_situation", {"arrangement": "none"}, "ana", "ben")
    records, which = RECORDS[fact]
    ben = family.ids["ben"]
    about = which if fact == "relationship" else which | {"person_id": ben}
    (record,) = records(family).as_of(FILED, **about)

    def now(how: Provenance) -> Body:
        records(family).correct(record.fact_id, how)
        family.session.commit()
        return family.determine()

    waits = now(DOUBTED)
    assert waits["outcome"] == "pending_verification"
    assert without_requests(waits["facts_to_verify"]) == [
        {"fact": fact, "person": str(ben), "fact_id": str(record.fact_id)}
    ]
    assert (waits["facts_needed"], family.eligible()) == ([], {})
    replays(waits)
    assert now(PROVED)["outcome"] == "pass"


@pytest.mark.parametrize("fact", IT_MATTERS)
def test_nobody_waits_over_what_leaves_the_household_the_same(
    family: Family, replays: Callable[[Body], None], fact: str
) -> None:
    """7 CFR 273.1(b)(1)(i): a married couple who share meals, if one of the two is in doubt."""
    family.file().complete()
    settled = family.determine()
    records, which = RECORDS[fact]
    about = which if fact == "relationship" else which | {"person_id": family.ids["ben"]}
    (record,) = records(family).as_of(FILED, **about)
    records(family).correct(record.fact_id, DOUBTED)
    family.session.commit()
    decided = family.determine()
    assert (settled["outcome"], decided["outcome"]) == ("pass", "pass")
    assert (decided["facts_needed"], decided["facts_to_verify"]) == ([], [])
    assert set(family.eligible()) == set(family.ids)
    replays(decided)


def test_where_someone_stays_outweighs_an_address_in_doubt(family: Family) -> None:
    family.file().complete()
    (home,) = family.graph.residences.as_of(FILED, person_id=family.ids["ben"])
    family.graph.residences.correct(home.fact_id, DOUBTED)
    stay = family.status.admit(
        family.ids["ben"],
        FacilityType.NURSING_FACILITY,
        "Synthetic Facility",
        SAID,
        date(2026, 10, 1),
    )
    family.session.commit()
    place = family.person("ben").place_record
    assert (place.fact_id, place.contradicted) == (stay.fact_id, False)


def test_every_field_of_a_registered_fact_is_read() -> None:
    """A field added to one of these types later has to reach the rule, or be listed here."""
    elsewhere = {
        "student_status": {"school_name"},  # never needed, so never copied
        "snap_work_status": {"pregnant"},  # together with a pregnancy on record
    }
    single = {
        "identity": {"confirmed"},
        "immigration_status_declined": {"declined"},
        "snap_disqualification": {"disqualifications"},
        "ssn_status": {"status"},
    }
    seen = set()
    for kind in FACT_TYPES.all():
        fields = set(kind.model.model_fields)
        if kind.code in ANSWERS:
            read = set(ANSWERS[kind.code].model_fields) | elsewhere.get(kind.code, set())
            assert fields <= read, (kind.code, kind.version)
        elif kind.code in single:
            assert fields == single[kind.code]
        seen.add(kind.code)
    assert set(OTHER_FACTS) == {"pregnancy", *single}
    assert {*ANSWERS, *OTHER_FACTS} <= seen


# -- expedited service before everything is verified (#154) --------------------------------------


def _urgent(
    family: Family, day: date = FILED, *, number: bool = True, unsaid: str | None = None
) -> Family:
    """They have nearly nothing, and only Ana's identity is verified. ``number``: whether they
    gave Social Security numbers, which another record of the same person can't have too.
    ``unsaid``: whose number nobody has given or said anything about yet."""
    pay = {"person": "ana", "type": "wages", "amount": "100.00", "frequency": "monthly"}
    family.file(application_date=day.isoformat(), income=[pay], expenses=[], resources=[])
    if number:
        family.numbers(*(ref for ref in family.ids if ref != unsaid))
    else:
        family.answer("ssn_status", {"status": "applied"}, valid_from=day)
    family.at_home()
    family.answer("snap_disqualification", {"disqualifications": []}, valid_from=day)
    family.answer("student_status", NOT_ENROLLED, "ana", "ben", valid_from=day)
    family.answer("snap_household", {"farmworker": False}, "ana", valid_from=day)
    family.answer("identity", {"confirmed": True}, "ana", valid_from=day)
    family.interviewed()  # on the day it applied (#45)
    return family


def _prove_income(family: Family, day: date = FILED) -> None:
    for row in family.money.income.as_of(day):
        if row.person_id == family.ids["ana"]:
            family.money.income.correct(row.fact_id, PROVED)
    family.session.commit()


def _again(family: Family, day: date = FILED) -> None:
    """Ana applies again. Her new record is recognized as hers."""
    before = family.ids["ana"]
    _urgent(family, day, number=False)
    family.people.merge(before, family.ids["ana"], "the same person")
    family.session.commit()


def test_after_expedited_service_a_number_can_wait_until_the_first_full_month_is_over(
    family: Family,
) -> None:
    """7 CFR 273.2(i)(4)(i)(B); RICR 1.3.9(D)(2) (#185). Ben has given his, Ana not yet."""
    shown = _urgent(family, unsaid="ana").determine()
    ana = str(family.ids["ana"])
    assert shown["values"]["members_until"] == {ana: "2026-12-31"}
    assert ("ssn", "ana") in family.needed(shown, "facts_needed")
    _prove_income(family)
    proved = family.determine()
    assert (proved["outcome"], proved["values"]["members_until"]) == ("pass", {ana: "2026-12-31"})
    assert "postponed_proof_due_by" not in proved["values"]  # a normal certification
    assert family.eligible()["ana"][1] == date(2027, 1, 1)


def test_expedited_benefits_are_for_the_short_period_until_the_proof_is_in(
    family: Family, replays: Callable[[Body], None]
) -> None:
    shown = _urgent(family).determine()
    assert (shown["outcome"], shown["values"]["certification_end"]) == ("pass", "2026-11-30")
    assert family.needed(shown, "facts_to_verify") == {("income", "ana")}
    assert {until for _, until, _ in family.eligible().values()} == {date(2026, 12, 1)}
    replays(shown)

    _prove_income(family)
    proved = family.determine()
    assert (proved["outcome"], proved["facts_to_verify"]) == ("pass", [])
    assert "postponed_proof_due_by" not in proved["values"]
    assert {until for _, until, _ in family.eligible().values()} == {date(2027, 11, 1)}
    assert set(family.eligible()) == set(family.ids)


def test_the_rules_are_told_whom_a_foster_care_payment_is_for(family: Family) -> None:
    family.file(income=[], resources=[])
    ana, ben = family.ids["ana"], family.ids["ben"]
    family.money.record_income(
        ana,
        IncomeType.FOSTER_CARE,
        Decimal(900),
        Frequency.MONTHLY,
        PROVED,
        FILED,
        for_person_id=ben,
    )
    family.session.commit()
    (paid,) = family.read().income
    assert (paid.person, paid.for_person, paid.type) == ("ana", "ben", IncomeType.FOSTER_CARE)


def test_only_the_identity_of_the_applicant_counts(family: Family) -> None:
    pay = {"person": "ana", "type": "wages", "amount": "100.00", "frequency": "monthly"}
    family.file(income=[pay], resources=[]).complete("nothing")
    family.answer("identity", {"confirmed": True}, "ben")
    assert family.read().identity is None
    family.answer("identity", {"confirmed": True}, "ana", source=SAID)
    waits = family.determine()
    assert waits["outcome"] == "pending_verification"
    assert ("identity", "ana") in family.needed(waits, "facts_to_verify")
    assert family.eligible() == {}


@pytest.mark.parametrize("settled", [None, "proved", "denied"])
def test_proof_cannot_be_postponed_again_while_it_is_owed(
    family: Family, settled: str | None
) -> None:
    """7 CFR 273.2(i)(4)(iv). It is owed until that application was decided on proof."""
    assert "postponed_proof_due_by" in _urgent(family).determine()["values"]
    assert family.read().owes_postponed_proof is False  # its own does not count
    if settled:
        _prove_income(family)
        if settled == "denied":
            much = Decimal(9000)
            family.money.record_income(
                family.ids["ana"], IncomeType.WAGES, much, Frequency.MONTHLY, PROVED, FILED
            )
            family.session.commit()
        assert family.determine()["outcome"] == ("pass" if settled == "proved" else "fail")
    _again(family, date(2026, 12, 2))
    assert family.read().owes_postponed_proof is (settled is None)
    shown = family.determine()
    # Approved on proof, the household is still certified: no expedited service (#186).
    assert shown["outcome"] == ("pass" if settled == "denied" else "pending_verification")
    if settled is None:  # certified on proof this time, after which it can be postponed again
        _prove_income(family, date(2026, 12, 2))
        assert family.determine()["outcome"] == "pass"
        _again(family, date(2026, 12, 10))
        assert family.read().owes_postponed_proof is False


def test_someone_elses_earlier_application_does_not_count(family: Family) -> None:
    _urgent(family).determine()
    assert _urgent(family, date(2026, 12, 2), number=False).read().owes_postponed_proof is False


def test_a_demo_decision_is_no_expedited_certification(
    api: TestClient,
    db_session: Session,
    owner_session: Session,
    mint: Mint,
    registered: None,
    demo_mode: DemoMode,
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    family = Family(api, db_session, mint)
    demo = _urgent(family).determine()
    assert (demo["demo"], "postponed_proof_due_by" in demo["values"]) == (True, True)
    _again(family, date(2026, 12, 2))
    assert family.read().owes_postponed_proof is True
    demo_mode(False)
    assert family.read().owes_postponed_proof is False


# -- what a determination may hold, and who may see it --------------------------------------------


def test_nobody_is_named_and_no_number_is_copied(
    family: Family, capsys: pytest.CaptureFixture[str]
) -> None:
    family.file()
    family.complete()
    capsys.readouterr()
    shown = family.determine()
    logged = capsys.readouterr()
    row = family.session.get_one(Determination, uuid.UUID(shown["determination_id"]))
    stored = json.dumps([row.input_snapshot, row.trace, shown])
    people = family.home["people"]
    names = [p[k] for p in people for k in ("given_name", "family_name")]
    numbers = [p["ssn"] for p in people]
    digits = [n.replace("-", "") for n in numbers]
    for private in (*names, *numbers, *digits, *(f'"{ref}"' for ref in family.ids)):
        assert private not in stored, private
        assert private not in logged.out + logged.err
    # The log has identifiers, never an answer, a figure or the decision.
    (event,) = [e for e in map(json.loads, logged.out.splitlines()) if "snap_det" in e["event"]]
    assert (event["application_id"], event["determination_id"]) == (
        family.application,
        shown["determination_id"],
    )
    assert "3100" not in without_ids(logged.out) and '"pass"' not in logged.out


def test_federal_tax_information_is_never_used(
    family: Family, replays: Callable[[Body], None]
) -> None:
    family.file().complete()
    irs = Provenance(EvidenceSource.FDSH_IRS, VerificationStatus.VERIFIED)
    with fti_access():
        family.money.record_income(
            family.ids["ben"], IncomeType.WAGES, Decimal("99999"), Frequency.ANNUALLY, irs, FILED
        )
        family.session.commit()
        service = SnapDeterminationService(family.session)
        row = service.determine(uuid.UUID(family.application))
        family.session.commit()
    stored = json.dumps([row.input_snapshot, row.trace])
    assert "99999" not in stored and "fdsh_irs" not in stored
    assert family.determine()["outcome"] == "pass"


@pytest.mark.parametrize(
    "role", ["applicant", "authorized_representative", "assister", "auditor", "policy_admin"]
)
def test_only_staff_who_decide_cases_may_decide_or_see_one(
    family: Family, mint: Mint, role: str
) -> None:
    shown = family.file().determine()
    other = bearer(mint(sub="other-0001", roles=(role,)))
    decide = f"{URL}/{family.application}/determine"
    see = f"/v1/determinations/{shown['determination_id']}"
    assert family.api.post(decide, headers=other).status_code == 403
    assert family.api.get(see, headers=other).status_code == 403
    assert family.api.post(decide).status_code == family.api.get(see).status_code == 401
    refused = family.session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "other-0001").order_by(AuditEvent.seq)
    ).all()
    assert [(e.outcome, e.fields) for e in refused] == [
        (
            AuditOutcome.DENIED,
            [f"POST {URL}/{{application_id}}/determine", "determination:create"],
        ),
        (
            AuditOutcome.DENIED,
            ["GET /v1/determinations/{determination_id}", "determination:read"],
        ),
    ]
    assert family.session.scalar(select(func.count()).select_from(Determination)) == 1


def test_deciding_and_reading_are_audited(family: Family, mint: Mint) -> None:
    family.file().complete()
    everyone = set(family.ids.values())

    def events(actor: str, action: AuditAction) -> list[AuditEvent]:
        found = family.session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.actor_id == actor,
                AuditEvent.action == action,
                AuditEvent.resource_type.in_(["determination", "eligibility_segment"]),
            )
            .order_by(AuditEvent.seq)
        ).all()
        family.session.commit()
        return list(found)

    shown = family.determine()
    decision = uuid.UUID(shown["determination_id"])
    recorded, *granted = events("worker-0001", AuditAction.CREATE)
    assert (recorded.resource_type, recorded.resource_ids) == ("determination", [decision])
    assert set(recorded.subject_person_ids) == everyone
    assert set(recorded.data_classes) == {"pii", "phi"}
    assert {e.resource_type for e in granted} == {"eligibility_segment"}
    assert {p for e in granted for p in e.subject_person_ids} == everyone
    (seen,) = events("worker-0001", AuditAction.READ)

    supervisor = bearer(mint(sub="supervisor-0001", roles=("supervisor",)))
    url = f"/v1/determinations/{decision}"
    assert family.api.get(url, headers=supervisor).status_code == 200
    (read,) = events("supervisor-0001", AuditAction.READ)
    for event in (seen, read):
        assert event.resource_ids == [decision]
        assert set(event.subject_person_ids) == everyone
        assert set(event.data_classes) == {"pii", "phi"}
        columns = {c.name for c in Determination.__table__.columns}
        assert {"trace", "outcome"} <= set(event.fields or []) <= columns


def test_nothing_is_saved_when_the_disclosure_cannot_be_recorded(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    family.file().complete()

    def refuse(*_: Any, **__: Any) -> None:
        raise RuntimeError("audit log unavailable")

    monkeypatch.setattr("app.services.audit.AuditLog.record_disclosure", refuse)
    with pytest.raises(RuntimeError, match="audit log unavailable"):
        family.determine()
    assert family.session.scalar(select(func.count()).select_from(Determination)) == 0
    assert family.eligible() == {}


# -- when nothing can be decided --------------------------------------------------------------


def _refused(family: Family, code: str) -> str:
    response = family.api.post(f"{URL}/{family.application}/determine", headers=family.worker)
    assert response.status_code == 409, response.text
    (problem,) = response.json()["detail"]
    assert (problem["type"], problem["loc"]) == (code, ["path", "application_id"])
    assert set(problem) == {"type", "loc", "msg"}
    assert family.session.scalar(select(func.count()).select_from(Determination)) == 0
    family.session.commit()
    return str(problem["msg"])


def test_unknown_ids_are_not_found(family: Family) -> None:
    missing = uuid.uuid4()
    response = family.api.post(f"{URL}/{missing}/determine", headers=family.worker)
    assert (response.status_code, response.json()) == (404, {"detail": "application not found"})
    response = family.api.get(f"/v1/determinations/{missing}", headers=family.worker)
    assert (response.status_code, response.json()) == (404, {"detail": "determination not found"})


def test_nothing_is_decided_with_figures_nobody_has_reviewed(
    api: TestClient, db_session: Session, owner_session: Session, mint: Mint, registered: None
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    family = Family(api, db_session, mint).file()
    assert "review" in _refused(family, "parameters_not_reviewed")


def _used(step: Body) -> Iterator[Body]:
    yield from step["parameters"]
    for child in step["children"]:
        yield from _used(child)


def test_demo_mode_decides_with_them_and_says_so_for_good(
    api: TestClient,
    db_session: Session,
    owner_session: Session,
    mint: Mint,
    registered: None,
    demo_mode: DemoMode,
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    family = Family(api, db_session, mint).file().complete()
    demo = family.determine()
    assert (demo["outcome"], demo["demo"]) == ("pass", True)
    assert Decimal(demo["values"]["monthly_allotment"]) == 668
    assert {f["provenance"] for f in _used(demo["trace"])} == {"llm-draft"}
    shown = {f["parameter_id"] for f in _used(demo["trace"])}
    # The explanation leaves these two out, because they only told what did not apply.
    unseen = {"snap.work.registration", "snap.federal_minimum_wage"}
    assert demo["draft_parameters"] == sorted(shown | unseen)
    assert family.eligible() == {}  # it was approved, but not for real

    # Once a person has reviewed them, a decision is real. The earlier one never becomes so.
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()
    real = family.determine()
    assert (real["outcome"], real["demo"], real["draft_parameters"]) == ("pass", False, [])
    assert real["values"] == demo["values"]
    assert set(family.eligible()) == set(family.ids)
    demo_mode(False)
    url = f"/v1/determinations/{demo['determination_id']}"
    assert api.get(url, headers=family.worker).json() == demo


def test_one_figure_that_nobody_has_reviewed_is_enough_for_a_demo(
    family: Family, owner_session: Session, demo_mode: DemoMode
) -> None:
    one = "snap.federal_minimum_wage"  # not shown in the explanation
    values = [as_draft(v) if v.parameter_id == one else v for v in reviewed_figures()]
    load_parameters(owner_session, values)
    owner_session.commit()
    shown = family.file().complete().determine()
    assert (shown["outcome"], shown["demo"], shown["draft_parameters"]) == ("pass", True, [one])
    assert family.eligible() == {}


def test_nothing_is_decided_for_a_month_before_the_rules(family: Family) -> None:
    body = family.body()
    family.file(application_date="2026-10-30", people=body["people"])
    assert _refused(family, "rules_not_in_force").endswith("October 2026")


def test_nothing_is_decided_once_a_person_was_merged_into_another(family: Family) -> None:
    family.file()
    survivor = family.people.create_person(SAID, FILED, *_about(_household("hh002")["people"][1]))
    family.session.commit()
    family.people.merge(family.ids["ben"], survivor.id, "the same person")
    family.session.commit()
    _refused(family, "person_merged")
    family.people.unmerge(family.ids["ben"], "not the same person after all")
    family.session.commit()
    assert family.determine()["outcome"] == "unknown"


def test_one_application_is_decided_once_at_a_time(family: Family, owner_session: Session) -> None:
    family.file()
    lock = func.hashtextextended(family.application, 0)
    owner_session.execute(select(func.pg_advisory_xact_lock(lock)))
    _refused(family, "already_being_decided")
    owner_session.rollback()
    assert family.determine()["outcome"] == "unknown"


def test_a_figure_that_is_missing_is_an_error_and_not_a_refusal(
    family: Family, owner_session: Session
) -> None:
    """Deployed without one of the figures: nothing a worker can do about it."""
    family.file()
    kept = [v for v in reviewed_figures() if v.parameter_id != "snap.household.ages"]
    load_parameters(owner_session, kept)
    owner_session.commit()
    with pytest.raises(Exception, match=r"snap\.household\.ages"):
        family.determine()
    assert family.session.scalar(select(func.count()).select_from(Determination)) == 0


def test_the_recorded_time_is_that_of_the_transaction(family: Family) -> None:
    before = datetime.now(UTC) - timedelta(seconds=1)
    shown = family.file().determine()
    row = family.session.get_one(Determination, uuid.UUID(shown["determination_id"]))
    assert before < row.evidence_as_of <= row.created_at
    assert row.evidence_as_of <= row.params_as_of
    assert row.application_id == uuid.UUID(family.application)
    assert row.created_by == "worker-0001"
