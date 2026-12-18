"""Eligibility from MSP, EAD and LTSS decisions (#231): what a decision that passed grants, and
that a later one only ever gives more. Toy rules stand in for the program rules, which give
``period_end`` the same way; the API tests of each program show one real grant."""

import uuid
from datetime import UTC, date, datetime

import pytest
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.golden import repository_parameters
from app.models.application import Application, ApplicationStatus
from app.models.case import CaseStatus
from app.models.person import Person
from app.params import Citation
from app.rules import (
    DERIVED,
    Criterion,
    EvaluationDates,
    Evaluator,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    rule,
)
from app.rules.programs.abd.period import period_end
from app.services.cases import CaseService
from app.services.determinations import DeterminationService
from app.services.ssi_eligibility import SsiEligibility, _gaps, rank

pytestmark = pytest.mark.db

CITE = Citation(source="Test regulation 2.1", url="https://example.org/reg")
APPLIED = date(2026, 11, 4)
NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)
NOW = datetime(2026, 11, 20, tzinfo=UTC)


def month(year: int, number: int) -> date:
    return date(year, number, 1)


class Toy(BaseModel):
    passes: bool
    period_end: date | None


def _registry() -> RuleRegistry:
    registry = RuleRegistry()
    for program in (Program.MSP, Program.NON_MAGI_MEDICAID):

        @rule(
            id=f"toy.{program.value}",
            version=1,
            program=program,
            citation=CITE,
            effective=date(2020, 1, 1),
            relevant_date=RelevantDate.APPLICATION_DATE,
            registry=registry,
        )
        def toy(ctx: RuleContext, facts: Toy) -> Criterion:
            """Toy"""
            if facts.period_end is not None:
                ctx.input("period_end", facts.period_end, DERIVED)
            return ctx.is_true(ctx.input("passes", facts.passes, DERIVED))

    return registry


class Case:
    def __init__(self, session: Session) -> None:
        self.service = DeterminationService(session, _registry())
        self.eligibility = SsiEligibility(self.service)
        self.person = Person()
        session.add(self.person)
        session.flush()
        self.applications: dict[str, uuid.UUID] = {}

    def application(self, name: str = "first") -> uuid.UUID:
        if name not in self.applications:
            row = Application(
                program=Program.MSP,
                applicant_person_id=self.person.id,
                application_date=APPLIED,
                status=ApplicationStatus.SUBMITTED,
                created_by="test-suite",
            )
            self.service.session.add(row)
            self.service.session.flush()
            self.applications[name] = row.id
        return self.applications[name]

    def decide(
        self,
        group: str | None,
        on: date = NOV,
        end: date | None = None,
        *,
        passes: bool = True,
        program: Program = Program.MSP,
        application: str = "first",
    ) -> list[tuple[str, date, date]]:
        row = self.service.determine(
            self.service.registry.select(f"toy.{program.value}", APPLIED),
            Toy(passes=passes, period_end=end or month(on.year + 1, on.month)),
            person_id=self.person.id,
            dates=EvaluationDates(application_date=APPLIED, benefit_month=on),
            evidence_as_of=NOW,
            application_id=self.application(application),
        )
        granted = self.eligibility.grant(row, group)
        self.service.session.commit()  # each decision is a request of its own
        return [(g.eligibility_group, g.start, g.end) for g in granted]

    def on_record(
        self, program: Program = Program.MSP
    ) -> list[tuple[str | None, date | None, date | None]]:
        return [
            (s.eligibility_group, s.period.lower, s.period.upper)
            for s in self.service.segments(self.person.id, program)
        ]


@pytest.fixture
def case(db_session: Session) -> Case:
    return Case(db_session)


def test_a_pass_grants_its_period(case: Case) -> None:
    assert case.decide("slmb") == [("slmb", NOV, month(2027, 11))]
    assert case.on_record() == [("slmb", NOV, month(2027, 11))]


def test_a_decision_that_does_not_pass_grants_nothing(case: Case) -> None:
    assert case.decide("slmb", passes=False) == []
    assert case.decide(None) == []
    assert case.on_record() == []


def test_the_same_decision_again_grants_nothing_more(case: Case) -> None:
    case.decide("slmb")
    assert case.decide("slmb") == []
    assert case.on_record() == [("slmb", NOV, month(2027, 11))]


def test_without_a_period_end_nothing_is_granted(case: Case, db_session: Session) -> None:
    row = case.service.determine(
        case.service.registry.select("toy.msp", APPLIED),
        Toy(passes=True, period_end=None),
        person_id=case.person.id,
        dates=EvaluationDates(application_date=APPLIED, benefit_month=NOV),
        evidence_as_of=NOW,
        application_id=case.application(),
    )
    assert case.eligibility.grant(row, "qmb") == []


def test_a_better_group_replaces_a_lesser_one_from_then_on(case: Case) -> None:
    case.decide("slmb")
    # QMB from December, until the renewal the SLMB period set.
    assert case.decide("qmb", DEC) == [("qmb", DEC, month(2027, 11))]
    assert case.on_record() == [("slmb", NOV, DEC), ("qmb", DEC, month(2027, 11))]


def test_a_lesser_group_never_replaces_a_better_one(case: Case) -> None:
    case.decide("qmb")
    assert case.decide("slmb", DEC) == []
    assert case.on_record() == [("qmb", NOV, month(2027, 11))]


def test_a_lesser_group_fills_only_the_months_not_covered(case: Case) -> None:
    case.decide("qmb", DEC, month(2027, 3))
    # SLMB from November to the renewal it sets: only November is not covered by QMB, and the
    # months after QMB's period are.
    assert case.decide("slmb", NOV, month(2027, 11)) == [
        ("slmb", NOV, DEC),
        ("slmb", month(2027, 3), month(2027, 11)),
    ]


def test_a_retroactive_month_is_a_period_of_its_own(case: Case) -> None:
    case.decide("slmb")
    assert case.decide("slmb", month(2026, 9), month(2026, 10)) == [
        ("slmb", month(2026, 9), month(2026, 10))
    ]
    # The month of application still sets the renewal for a later month.
    assert case.decide("qmb", month(2027, 2)) == [("qmb", month(2027, 2), month(2027, 11))]


def test_a_month_after_the_period_starts_a_new_one(case: Case) -> None:
    case.decide("slmb", NOV, month(2027, 2))
    assert case.decide("qmb", month(2027, 3)) == [("qmb", month(2027, 3), month(2028, 3))]


def test_a_qi_period_sets_no_renewal_for_another_group(case: Case) -> None:
    case.decide("qi", NOV, month(2027, 1))
    assert case.decide("slmb", DEC) == [("slmb", DEC, month(2027, 12))]


def test_another_application_sets_no_renewal_but_isnt_replaced_by_less(case: Case) -> None:
    case.decide("ltss", NOV, program=Program.NON_MAGI_MEDICAID, application="other")
    assert case.decide("ead", DEC, program=Program.NON_MAGI_MEDICAID) == [
        ("ead", month(2027, 11), month(2027, 12))
    ]
    assert case.on_record(Program.NON_MAGI_MEDICAID) == [
        ("ltss", NOV, month(2027, 11)),
        ("ead", month(2027, 11), month(2027, 12)),
    ]


def test_ltss_replaces_ead(case: Case) -> None:
    case.decide("ead", program=Program.NON_MAGI_MEDICAID)
    assert case.decide("ltss", DEC, program=Program.NON_MAGI_MEDICAID) == [
        ("ltss", DEC, month(2027, 11))
    ]


# -- continuity across renewals (#45, ADR 0008) ------------------------------------------------


def test_a_pass_opens_a_case(case: Case) -> None:
    case.decide("slmb")
    cases = CaseService(case.service.session)
    opened = cases.open_for(case.person.id, Program.MSP)
    assert opened is not None
    assert opened.status == CaseStatus.OPEN
    assert opened.opened_from_application_id == case.application()
    assert opened.renewal_due_date == month(2027, 11)
    assert cases.of_application(case.application(), case.person.id).id == opened.id


def test_a_decision_that_grants_nothing_opens_no_case(case: Case) -> None:
    case.decide("slmb", passes=False)
    cases = CaseService(case.service.session)
    assert cases.open_for(case.person.id, Program.MSP) is None


def test_a_pass_that_grants_nothing_does_not_call_case_service(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lesser group's decision can pass (outcome PASS) and still grant nothing (a better group
    already covers the exact same period) — ``CaseService`` must not be called at all then, not
    merely called harmlessly."""
    case.decide("qmb")
    called = []
    monkeypatch.setattr(CaseService, "continue_or_open", lambda self, **kw: called.append(kw) or kw)
    assert case.decide("slmb", NOV, month(2027, 11)) == []  # the same period QMB already covers
    assert called == []


def test_a_better_group_from_another_application_continues_the_same_case(case: Case) -> None:
    """A renewal is another application for the same person; its case is the one already open,
    not a new one, whichever group it decides (ADR 0008: one case per person per program)."""
    case.decide("slmb")
    cases = CaseService(case.service.session)
    first = cases.open_for(case.person.id, Program.MSP)
    assert first is not None

    case.decide("qmb", DEC, application="renewal")
    renewed = cases.open_for(case.person.id, Program.MSP)
    assert renewed is not None
    assert renewed.id == first.id
    assert renewed.renewal_due_date == month(2027, 12)
    assert cases.of_application(case.application("renewal"), case.person.id).id == first.id


def test_a_decision_on_the_same_application_that_grants_nothing_more_does_not_touch_the_case(
    case: Case,
) -> None:
    case.decide("slmb")
    cases = CaseService(case.service.session)
    first = cases.open_for(case.person.id, Program.MSP)
    assert first is not None

    assert case.decide("slmb") == []  # the same decision again grants nothing more
    unchanged = cases.open_for(case.person.id, Program.MSP)
    assert unchanged is not None
    assert unchanged.renewal_due_date == first.renewal_due_date


def test_ead_and_ltss_share_one_case(case: Case) -> None:
    """EAD and LTSS are ranked within the same program, Program.NON_MAGI_MEDICAID (one replaces
    the other, never both); they open one case, not two."""
    case.decide("ead", program=Program.NON_MAGI_MEDICAID)
    cases = CaseService(case.service.session)
    first = cases.open_for(case.person.id, Program.NON_MAGI_MEDICAID)
    assert first is not None

    case.decide("ltss", DEC, program=Program.NON_MAGI_MEDICAID)
    still = cases.open_for(case.person.id, Program.NON_MAGI_MEDICAID)
    assert still is not None
    assert still.id == first.id


def test_an_unknown_group_outranks_every_other() -> None:
    assert rank(Program.MSP, "qmb") < rank(Program.MSP, "other")
    assert rank(Program.MSP, None) == len(("qdwi", "qi", "slmb", "qmb"))


@pytest.mark.parametrize(
    ("taken", "gaps"),
    [
        ([], [(1, 9)]),
        ([(1, None)], []),
        ([(1, 3)], [(3, 9)]),
        ([(2, 3), (5, 6)], [(1, 2), (3, 5), (6, 9)]),
        ([(5, 12)], [(1, 5)]),
        ([(1, 9)], []),
        ([(2, 4), (3, 5)], [(1, 2), (5, 9)]),
        ([(2, 6), (3, 4)], [(1, 2), (6, 9)]),
    ],
)
def test_gaps(taken: list[tuple[int, int | None]], gaps: list[tuple[int, int]]) -> None:
    def day(n: int) -> date:
        return date(2026, 1, n)

    found = _gaps(day(1), day(9), [(day(a), None if b is None else day(b)) for a, b in taken])
    assert found == [(day(a), day(b)) for a, b in gaps]


@pytest.mark.parametrize(
    ("on", "filed", "until", "end"),
    [
        (NOV, None, None, month(2027, 11)),
        (month(2026, 9), None, None, month(2026, 10)),  # before the application: one month
        (month(2026, 9), month(2026, 8), None, month(2027, 9)),  # filed earlier: not before
        (NOV, None, month(2027, 1), month(2027, 1)),  # QI: the end of the year
        (NOV, None, month(2028, 1), month(2027, 11)),
    ],
)
def test_period_end(on: date, filed: date | None, until: date | None, end: date) -> None:
    registry = RuleRegistry()

    @rule(
        id="toy.period",
        version=1,
        program=Program.MSP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.APPLICATION_DATE,
        registry=registry,
    )
    def toy(ctx: RuleContext, _: None) -> Criterion:
        """Toy"""
        return ctx.establish(
            "Period", period_end(ctx, "msp.renewal_months", filed=filed, until=until)
        )

    dates = EvaluationDates(application_date=APPLIED, benefit_month=on)
    decided = Evaluator(repository_parameters(), dates, registry).evaluate(toy, None)
    found = decided.find("period_end")
    assert found is not None and found.value == end
