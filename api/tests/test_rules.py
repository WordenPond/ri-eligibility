"""Rule framework: version selection by relevant date, outcomes, reasons, trace (#22).

The rules here are toy rules in a private registry with made-up parameters; real program rules
arrive with their phases (#28 onward).
"""

import inspect
import json
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import BaseModel

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation, ParameterError, ParameterSet, ParameterValue, Provenance, Unit
from app.rules import (
    REGISTRY,
    Criterion,
    EvaluationDates,
    Evaluator,
    InputUse,
    OpenFact,
    Outcome,
    Program,
    Recorded,
    RelevantDate,
    RuleContext,
    RuleError,
    RuleRegistry,
    facts_left_out,
    facts_needed,
    facts_to_verify,
    input_model,
    load_rules,
    parameters_used,
    rule,
)

CITE = Citation(source="Test regulation 1.1", url="https://example.org/reg")
SELF = EvidenceSource.SELF_ATTESTED
OCT = date(2025, 10, 1)
SEP = date(2025, 9, 1)


def _param(pid: str, start: date, value: object, end: date | None = None) -> ParameterValue:
    return ParameterValue(
        parameter_id=pid,
        description="test",
        unit=Unit.USD_PER_MONTH,
        start=start,
        end=end,
        value=value,  # type: ignore[arg-type]
        citation=Citation(source=f"Memo {start.year}", url="https://example.org/memo"),
        provenance=Provenance.REVIEWED,
        approved_by="Test reviewer",
    )


PARAMS = ParameterSet(
    [
        _param("toy.limit", date(2020, 1, 1), Decimal("1000"), OCT),
        _param("toy.limit", OCT, Decimal("1200")),
    ]
)


class Household:
    def __init__(
        self,
        income: Decimal | None,
        status: VerificationStatus | None = VerificationStatus.VERIFIED,
        resident: bool | None = True,
    ) -> None:
        self.income = income
        self.status = status
        self.resident = resident
        self.fact_id = uuid.UUID(int=7)


@pytest.fixture
def reg() -> RuleRegistry:
    registry = RuleRegistry()

    @rule(
        id="toy.income",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        until=OCT,
        relevant_date=RelevantDate.BENEFIT_MONTH,
        reasons={"TOY-INC-01": "Income is over the limit"},
        registry=registry,
    )
    def income_v1(ctx: RuleContext, hh: Household) -> Criterion:
        """Income is at or under the limit"""
        income = ctx.input(
            "income", hh.income, SELF, verification=hh.status, verify=True, fact_id=hh.fact_id
        )
        return ctx.compare(income, "<=", ctx.parameter("toy.limit"), reason_fail="TOY-INC-01")

    @rule(
        id="toy.income",
        version=2,
        program=Program.SNAP,
        citation=CITE,
        effective=OCT,
        relevant_date=RelevantDate.BENEFIT_MONTH,
        reasons={"TOY-INC-02": "Income is at or over the limit"},
        registry=registry,
    )
    def income_v2(ctx: RuleContext, hh: Household) -> Criterion:
        """Income is under the limit"""
        income = ctx.input("income", hh.income, SELF, verification=hh.status, verify=True)
        return ctx.compare(income, "<", ctx.parameter("toy.limit"), reason_fail="TOY-INC-02")

    @rule(
        id="toy.resident",
        version=1,
        program=Program.COMMON,
        citation=CITE,
        effective=date(2000, 1, 1),
        relevant_date=RelevantDate.APPLICATION_DATE,
        reasons={"TOY-RES-01": "Not a resident"},
        registry=registry,
    )
    def resident(ctx: RuleContext, hh: Household) -> Criterion:
        """Lives in the state"""
        return ctx.is_true(
            ctx.input("resident", hh.resident, EvidenceSource.CASEWORKER), reason_fail="TOY-RES-01"
        )

    @rule(
        id="toy.eligible",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        reasons={"TOY-ELIG": "Not eligible"},
        registry=registry,
    )
    def eligible(ctx: RuleContext, hh: Household) -> Criterion:
        """Eligible for the toy program"""
        return ctx.all_of(
            "every test passes",
            ctx.apply(income_v1, hh),  # any version's handle: the evaluator picks by date
            ctx.apply(resident, hh),
            reason_fail="TOY-ELIG",
        )

    return registry


def _run(reg: RuleRegistry, rule_id: str, hh: Household, month: date = OCT) -> Criterion:
    dates = EvaluationDates(benefit_month=month, application_date=date(2025, 8, 14))
    evaluator = Evaluator(PARAMS, dates, reg)
    return evaluator.evaluate(reg.select(rule_id, month), hh)


# -- picking the version and parameters by the relevant date -----------------------------


@pytest.mark.parametrize(
    ("month", "income", "version", "outcome", "reason"),
    [
        (SEP, "1000", 1, Outcome.PASS, None),  # v1: at the limit passes (<=), limit 1000
        (SEP, "1000.01", 1, Outcome.FAIL, "TOY-INC-01"),
        (OCT, "1199.99", 2, Outcome.PASS, None),  # v2 from October: limit 1200, strictly under
        (OCT, "1200", 2, Outcome.FAIL, "TOY-INC-02"),
    ],
)
def test_the_benefit_month_selects_rule_version_and_parameters(
    reg: RuleRegistry, month: date, income: str, version: int, outcome: Outcome, reason: str | None
) -> None:
    trace = _run(reg, "toy.income", Household(Decimal(income)), month)
    assert trace.rule is not None
    assert (trace.rule.version, trace.rule.on, trace.outcome) == (version, month, outcome)
    assert trace.reason_codes() == ([reason] if reason else [])
    [used] = parameters_used(trace)
    assert used.value == (Decimal("1000") if month == SEP else Decimal("1200"))
    assert used.citation.source == ("Memo 2020" if month == SEP else "Memo 2025")


def test_a_sub_rule_uses_its_own_relevant_date(reg: RuleRegistry) -> None:
    trace = _run(reg, "toy.eligible", Household(Decimal("1")))
    combined = trace.children[0]
    income, resident = combined.children
    assert income.rule is not None and resident.rule is not None
    assert (income.rule.id, income.rule.version, income.rule.on) == ("toy.income", 2, OCT)
    assert (resident.rule.relevant_date, resident.rule.on) == (
        RelevantDate.APPLICATION_DATE,
        date(2025, 8, 14),
    )
    assert trace.outcome is Outcome.PASS


# -- outcomes ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hh", "outcome", "reasons"),
    [
        (Household(Decimal("5")), Outcome.PASS, []),
        (Household(Decimal("5000")), Outcome.FAIL, ["TOY-ELIG", "TOY-INC-02"]),
        (Household(Decimal("5"), resident=False), Outcome.FAIL, ["TOY-ELIG", "TOY-RES-01"]),
        (Household(None), Outcome.UNKNOWN, []),
        (Household(Decimal("5"), resident=None), Outcome.UNKNOWN, []),
        (Household(Decimal("5"), VerificationStatus.PENDING), Outcome.PENDING_VERIFICATION, []),
        (Household(Decimal("5"), VerificationStatus.UNVERIFIED), Outcome.PENDING_VERIFICATION, []),
        (Household(Decimal("5"), None), Outcome.PENDING_VERIFICATION, []),
        (Household(Decimal("5"), VerificationStatus.REASONABLY_COMPATIBLE), Outcome.PASS, []),
        (Household(Decimal("5"), VerificationStatus.NOT_REQUIRED), Outcome.PASS, []),
        # Unverified income that would fail is still only provisional; residency fails outright.
        (
            Household(Decimal("5000"), VerificationStatus.DISCREPANT),
            Outcome.PENDING_VERIFICATION,
            [],
        ),
        (Household(None, resident=False), Outcome.FAIL, ["TOY-ELIG", "TOY-RES-01"]),
    ],
)
def test_outcomes_and_reason_codes(
    reg: RuleRegistry, hh: Household, outcome: Outcome, reasons: list[str]
) -> None:
    trace = _run(reg, "toy.eligible", hh)
    assert trace.outcome is outcome
    assert trace.reason_codes() == reasons


ALL, ANY = "all", "any"
P, F, U, V = Outcome.PASS, Outcome.FAIL, Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION


@pytest.mark.parametrize(
    ("kind", "children", "expected"),
    [
        (ALL, [P, P], P),
        (ALL, [P, V], V),
        (ALL, [V, U], U),
        (ALL, [U, F], F),
        (ALL, [P, F], F),
        (ANY, [F, F], F),
        (ANY, [F, U], U),
        (ANY, [U, V], V),
        (ANY, [V, P], P),
        (ANY, [F, P], P),
    ],
)
def test_combining_outcomes(
    reg: RuleRegistry, kind: str, children: list[Outcome], expected: Outcome
) -> None:
    ctx = RuleContext(
        Evaluator(PARAMS, EvaluationDates(), reg), reg.select("toy.eligible", OCT), OCT
    )
    nodes = [Criterion(str(i), o) for i, o in enumerate(children)]
    combined = (ctx.all_of if kind == ALL else ctx.any_of)("x", *nodes, reason_fail="TOY-ELIG")
    assert combined.outcome is expected
    assert combined.reason_code == ("TOY-ELIG" if expected is F else None)
    with pytest.raises(RuleError, match="at least one criterion"):
        ctx.all_of("empty")


def test_reason_codes_come_only_from_nodes_that_agree_with_the_outcome(reg: RuleRegistry) -> None:
    ctx = RuleContext(Evaluator(PARAMS, EvaluationDates(), reg), reg.select("toy.income", OCT), OCT)
    over = ctx.compare(5, ">", 9, reason_fail="TOY-INC-02")  # fails, with a code
    under = ctx.compare(5, "<", 9)
    either = ctx.any_of("either", over, under)
    assert (over.outcome, either.outcome) == (Outcome.FAIL, Outcome.PASS)
    assert either.reason_codes() == []  # the failed alternative does not explain a pass
    both = ctx.all_of("both", over, under)
    assert both.reason_codes() == ["TOY-INC-02"]
    # Nor does it explain a denial for something else, however deep it is.
    other = Criterion("other", Outcome.FAIL, "TOY-OTHER")
    assert ctx.all_of("denied", ctx.all_of("settled", either), other).reason_codes() == [
        "TOY-OTHER"
    ]


def test_comparisons_and_derived_values(reg: RuleRegistry) -> None:
    ctx = RuleContext(
        Evaluator(PARAMS, EvaluationDates(), reg), reg.select("toy.eligible", OCT), OCT
    )
    wages = ctx.input(
        "wages", Decimal("300"), SELF, verification=VerificationStatus.VERIFIED, verify=True
    )
    tips = ctx.input("tips", Decimal("20"), SELF, verify=True)  # unverified
    total = ctx.derive("total", lambda a, b: a + b, wages, tips)
    assert (total.value, total.source, total.unverified) == (Decimal("320"), "derived", True)
    assert ctx.compare(total, ">", 100).outcome is Outcome.PENDING_VERIFICATION
    assert ctx.compare(wages, "==", Decimal("300")).detail == "300 == 300"
    for op, expected in (("<", F), ("<=", P), (">", F), (">=", P), ("==", P), ("!=", F)):
        assert ctx.compare(wages, op, 300).outcome is expected, op
    gone = ctx.derive("gone", lambda a: a * 12, ctx.input("missing", None, SELF))
    assert gone.value is None
    unknown = ctx.compare(gone, "<", 1, label="custom label")
    assert (unknown.outcome, unknown.label, unknown.detail) == (U, "custom label", "missing input")
    assert ctx.compare(date(2025, 1, 1), "<", OCT).label == "2025-01-01 < 2025-10-01"
    with pytest.raises(RuleError, match="unknown operator =~"):
        ctx.compare(wages, "=~", 1)
    with pytest.raises(RuleError, match="not a yes/no value"):
        ctx.is_true(wages)
    with pytest.raises(RuleError, match="reason code NOPE is not declared"):
        ctx.compare(wages, "<", 1, reason_fail="NOPE")
    assert ctx.compare(wages, ">", 1, reason_pass="TOY-ELIG").reason_code == "TOY-ELIG"
    ctx.input("wages", Decimal("300"), SELF, verification=VerificationStatus.VERIFIED, verify=True)
    with pytest.raises(RuleError, match="input wages recorded twice with different values"):
        ctx.input("wages", Decimal("301"), SELF)


# -- the stored explanation -------------------------------------------------------------


# -- open facts and provisional steps -------------------------------------------------------

P, F, U, V = Outcome.PASS, Outcome.FAIL, Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION


def _context(reg: RuleRegistry) -> RuleContext:
    evaluator = Evaluator(PARAMS, EvaluationDates(benefit_month=SEP), reg)
    return RuleContext(evaluator, reg.select("toy.income", SEP), SEP)


MISSING, TO_VERIFY = "rests on facts still missing", "rests on facts still to be verified"


@pytest.mark.parametrize(
    ("basis", "steps", "result", "detail"),
    [
        ([], P, P, None),
        ([P, P], F, F, None),
        ([P], U, U, None),
        ([P, U], P, U, MISSING),
        ([U, V], F, U, MISSING),
        ([V], F, V, TO_VERIFY),
        ([V], P, V, TO_VERIFY),
        ([V], U, U, TO_VERIFY),
    ],
)
def test_steps_resting_on_open_facts_decide_nothing(
    reg: RuleRegistry, basis: list[Outcome], steps: Outcome, result: Outcome, detail: str | None
) -> None:
    worked_out = Criterion("Limit", steps, "TOY-INC-01" if steps is F else None)
    node = _context(reg).resting_on("Budget", [Criterion("basis", b) for b in basis], worked_out)
    assert (node.label, node.outcome, node.detail) == ("Budget", result, detail)
    assert node.children == (worked_out,)
    # A denial worked out on an assumption gives no reason for a notice.
    assert node.reason_codes() == (["TOY-INC-01"] if result is F else [])


def test_a_step_cannot_rest_on_a_failure(reg: RuleRegistry) -> None:
    with pytest.raises(RuleError, match="cannot rest on a criterion that failed"):
        _context(reg).resting_on("Budget", [Criterion("basis", F)], Criterion("x", P))


def test_a_step_shown_alongside_a_decision_has_no_part_in_it(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    failed = ctx.compare(5, ">", 9, reason_fail="TOY-INC-01")
    unknown = ctx.is_true(ctx.input("cash", None, SELF))
    unverified = ctx.is_true(ctx.input("rent", True, SELF, verify=True))
    beside = ctx.alongside("Expedited service", failed, unknown, unverified)
    assert (beside.outcome, beside.detail) == (P, "does not affect the decision")
    assert beside.children == (failed, unknown, unverified)
    whole = ctx.all_of("Eligible", ctx.is_true(ctx.input("resident", True, SELF)), beside)
    assert whole.outcome is P
    assert (whole.reason_codes(), facts_needed(whole), facts_to_verify(whole)) == ([], [], [])
    assert whole.find("cash") is not None  # it is still there to be read


@pytest.mark.parametrize(
    ("others", "outcome"),
    [
        ([], V),  # it could still turn out to be a yes
        ([F], V),
        ([U], U),  # but another answer could be enough without it, so that is asked too
        ([F, U], U),
        ([V], V),
        ([U, V], V),
        ([U, P], P),
    ],
)
def test_an_alternative_that_fails_as_recorded_does_not_hide_an_open_one(
    reg: RuleRegistry, others: list[Outcome], outcome: Outcome
) -> None:
    ctx = _context(reg)
    no = ctx.is_true(ctx.input("unfit", False, SELF, verify=True))
    assert (no.outcome, no.would_fail) == (V, True)
    rest = [Criterion(str(n), o) for n, o in enumerate(others)]
    either = ctx.any_of("Either", no, *rest, reason_fail="TOY-INC-01")
    assert (either.outcome, either.reason_code) == (outcome, None)
    assert either.would_fail is (outcome is V and V not in others)


def test_a_step_that_fails_as_recorded_says_so_until_something_else_settles_it(
    reg: RuleRegistry,
) -> None:
    ctx = _context(reg)
    no = ctx.compare(ctx.input("hours", 5, SELF, verify=True), ">=", 20)
    yes = ctx.compare(ctx.input("pay", 5, SELF, verify=True), ">=", 2)
    passed, failed, unknown, waits = (Criterion(o.value, o) for o in (P, F, U, V))
    assert (no.would_fail, yes.would_fail, failed.would_fail) == (True, False, False)
    for steps, would_fail in (
        ([no, passed], True),
        ([yes, no], True),
        ([yes, passed], False),
        ([no, failed], False),  # it fails
        ([no, unknown], False),  # what is missing comes first
    ):
        assert ctx.all_of("All", *steps).would_fail is would_fail
    for basis, step, would_fail in (
        (waits, failed, True),
        (waits, no, True),
        (waits, passed, False),
        (unknown, failed, False),
    ):
        assert ctx.resting_on("Rests", [basis], step).would_fail is would_fail
    assert (ctx.finish(no).would_fail, ctx.finish(yes).would_fail) == (True, False)


def test_a_rule_can_go_by_what_is_verified_only(reg: RuleRegistry) -> None:
    def toy(id: str) -> Any:
        return rule(
            id=id,
            version=1,
            program=Program.SNAP,
            citation=CITE,
            effective=date(2020, 1, 1),
            relevant_date=RelevantDate.BENEFIT_MONTH,
            registry=reg,
        )

    @toy("toy.exempt")
    def exempt(ctx: RuleContext, unfit: VerificationStatus, pregnant: bool | None) -> Criterion:
        """Exempt"""
        used = ctx.input("unfit", True, SELF, verification=unfit, verify=True)
        expecting = ctx.is_true(ctx.input("pregnant", pregnant, SELF))
        return ctx.any_of("Either", ctx.is_true(used), expecting)

    @toy("toy.member")
    def member(ctx: RuleContext, unfit: VerificationStatus, pregnant: bool | None) -> Criterion:
        """Member"""
        return ctx.apply(exempt, unfit, pregnant)

    claimed, proved = VerificationStatus.UNVERIFIED, VerificationStatus.VERIFIED
    ctx = _context(reg)
    for pregnant, outcome in ((None, U), (False, F), (True, P)):
        assert ctx.apply(member, claimed, pregnant).outcome is (P if pregnant else V)
        strict = ctx.apply_verified_only(member, claimed, pregnant)  # and the rules it applies
        assert strict.outcome is outcome
        assert facts_needed(strict) == ([OpenFact("pregnant", None, None)] if outcome is U else [])
        assert ctx.apply_verified_only(member, proved, pregnant).outcome is P
    # Nothing else in the rule that asks is judged that way.
    rent = ctx.input("rent", 900, SELF, verify=True)
    assert ctx.establish("Rent", rent).outcome is V
    strict_ctx = RuleContext(
        Evaluator(PARAMS, EvaluationDates(), reg).verified_only(), ctx.rule, ctx.on
    )
    assert strict_ctx.establish("Rent", rent).outcome is F


def test_a_value_another_step_works_out_is_not_asked_for(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    born = ctx.input("birth_date[kim]", None, SELF)
    age = ctx.derive("age[kim]", lambda b: 2026 - b.year, born)
    ages = ctx.establish("Ages", age)
    # A rule that is given the age reads it as an input of its own, and finds it missing too.
    given = Criterion("Household", U, inputs=(InputUse("age[kim]", None, "self_attested"),))
    for steps in ((ages, given), (given, ages)):
        assert facts_needed(ctx.all_of("Both", *steps)) == [OpenFact("birth_date", "kim", None)]
    # Someone else's age is another matter.
    ben = Criterion("Household", U, inputs=(InputUse("age[ben]", None, "self_attested"),))
    assert facts_needed(ctx.all_of("Both", ages, ben)) == [
        OpenFact("birth_date", "kim", None),
        OpenFact("age", "ben", None),
    ]


def test_every_source_of_a_value_that_is_open_is_asked_for(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    hours, rate = ctx.input("hours", None, SELF), ctx.input("rate", None, SELF)
    known = ctx.input("weeks", 4, SELF)
    pay = ctx.derive("pay", lambda h, r, w: h * r * w, hours, rate, known)
    assert facts_needed(ctx.establish("Pay", pay)) == [
        OpenFact("hours", None, None),
        OpenFact("rate", None, None),
    ]


def test_a_fact_nobody_has_given_is_needed_and_not_to_be_verified(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    missing = ctx.input("wages", None, SELF, verify=True)
    reported = ctx.input("rent", Decimal(5), SELF, verify=True, fact_id=uuid.UUID(int=2))
    both = ctx.establish("Both", missing, reported)
    assert facts_needed(both) == [OpenFact("wages", None, None)]
    assert facts_to_verify(both) == [OpenFact("rent", None, uuid.UUID(int=2))]


def test_only_what_needs_proof_and_has_none_is_to_be_verified(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    reported, proved = VerificationStatus.UNVERIFIED, VerificationStatus.VERIFIED
    wages = ctx.input("wages", 9, SELF, verification=reported, verify=True)
    pension = ctx.input("pension", 9, SELF, verification=proved, verify=True)
    rent = ctx.input("rent", 9, SELF, verification=reported)
    budget = ctx.establish("Budget", wages, pension, rent)
    assert budget.outcome is Outcome.PENDING_VERIFICATION
    assert facts_to_verify(budget) == [OpenFact("wages", None, None)]


def test_what_is_not_verified_can_be_left_out_without_holding_up_the_rest(
    reg: RuleRegistry,
) -> None:
    ctx = _context(reg)
    reported = VerificationStatus.UNVERIFIED

    def bill(name: str, value: object, number: int) -> Criterion:
        fact = uuid.UUID(int=number)
        used = ctx.input(name, value, SELF, verification=reported, verify=True, fact_id=fact)
        return ctx.establish(name, used)

    rent, doctor, unknown = bill("rent", 900, 1), bill("doctor", 80, 2), bill("heat", None, 3)
    both = ctx.all_of("Doctor and heat", doctor, unknown)
    left_out = ctx.until_verified("Not deducted until it is verified", both)
    assert (left_out.outcome, left_out.children) == (P, (both,))
    whole = ctx.all_of("Bills", left_out, rent)
    assert whole.outcome is Outcome.PENDING_VERIFICATION
    assert facts_to_verify(whole) == [OpenFact("rent", None, uuid.UUID(int=1))]
    # What was left out is listed apart, and only what there is to verify about it.
    assert facts_left_out(whole) == [OpenFact("doctor", None, uuid.UUID(int=2))]
    assert facts_needed(whole) == []
    twice = ctx.all_of("Twice", left_out, left_out)
    assert (twice.outcome, facts_left_out(twice)) == (P, facts_left_out(whole))
    assert facts_left_out(rent) == []


def test_only_what_lacks_nothing_but_proof_can_count_before_it_is_verified(
    reg: RuleRegistry,
) -> None:
    ctx = _context(reg)
    unverified = VerificationStatus.UNVERIFIED
    pay = ctx.establish("pay", ctx.input("pay", 100, SELF, verification=unverified, verify=True))
    counted = ctx.before_verified("Counted for now", pay)
    assert (counted.outcome, counted.children) == (P, (pay,))
    assert facts_left_out(counted) == []  # it is the opposite of leaving it out
    for value in (None, False):
        claim = ctx.is_true(ctx.input(f"claim[{value}]", value, SELF))
        with pytest.raises(RuleError, match="Counted for now is not only unverified"):
            ctx.before_verified("Counted for now", claim)


@pytest.mark.parametrize(
    ("status", "contradicted"),
    [(VerificationStatus.UNVERIFIED, False), (VerificationStatus.DISCREPANT, True)],
)
def test_an_open_fact_says_whether_another_source_contradicts_it(
    reg: RuleRegistry, status: VerificationStatus, contradicted: bool
) -> None:
    ctx = _context(reg)
    used = ctx.input("rent", 900, SELF, verification=status, verify=True)
    (fact,) = facts_to_verify(ctx.establish("Rent", used))
    assert fact.contradicted is contradicted
    # It is the same fact either way, and stored the same.
    assert fact == OpenFact("rent", None, None)
    assert fact.to_dict() == {"fact": "rent", "person": None, "fact_id": None}


@pytest.mark.parametrize("status", VerificationStatus)
def test_a_record_is_contradicted_only_when_another_source_says_otherwise(
    status: VerificationStatus,
) -> None:
    record = Recorded(verification=status)
    assert record.contradicted is (status is VerificationStatus.DISCREPANT)
    assert not (record.contradicted and record.accepted)


def test_what_a_value_about_someone_is_worked_out_from_is_about_them_too(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    born = ctx.input("birth_date", None, SELF)
    lives_with = ctx.input("home[ben]", None, SELF)
    age = ctx.derive("age[kim]", lambda b, h: 2026 - b.year, born, lives_with)
    assert facts_needed(ctx.is_true(age)) == [
        OpenFact("birth_date", "kim", None),
        OpenFact("home", "ben", None),  # unless it says itself whom it is about
    ]


def test_a_value_worked_out_in_two_steps_asks_for_the_fact_behind_it(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    born = ctx.input("birth_date", None, SELF)
    age = ctx.derive("age", lambda b: 2026 - b.year, born)
    elderly = ctx.derive("elderly", lambda a: a >= 60, age)
    assert facts_needed(ctx.is_true(elderly)) == [OpenFact("birth_date", None, None)]


def test_only_facts_that_could_change_the_result_are_needed(reg: RuleRegistry) -> None:
    ctx = _context(reg)
    hours = ctx.input("hours", None, SELF)
    student = ctx.is_true(ctx.input("student[kim]", None, SELF))
    works = ctx.is_true(ctx.derive("works_enough", lambda h: h >= 20, hours))
    yes = ctx.is_true(ctx.input("exempt", True, SELF))
    no = ctx.is_true(ctx.input("resident", False, SELF))
    undecided = ctx.any_of("Either", no, student, works)
    assert facts_needed(undecided) == [
        OpenFact("student", "kim", None),
        OpenFact("hours", None, None),
    ]
    assert facts_needed(ctx.any_of("Settled by the exemption", yes, student, works)) == []
    assert facts_needed(ctx.all_of("Settled by the failure", no, student, works)) == []
    # A value that cannot be worked out from known inputs is itself what is needed, once.
    proof = ctx.derive("disabled", lambda r: None, ctx.input("reported", True, SELF))
    assert facts_needed(ctx.all_of("Both", ctx.is_true(proof), ctx.establish("x", proof))) == [
        OpenFact("disabled", None, None)
    ]
    # A conclusion drawn from other steps is nobody's to answer.
    concluded = ctx.is_true(ctx.derive("registers", lambda: None))
    assert concluded.outcome is U
    assert facts_needed(ctx.any_of("Registers", student, concluded)) == [
        OpenFact("student", "kim", None)
    ]
    # One of several items is not a person.
    item = ctx.establish("Income", ctx.input("income[0]", None, SELF))
    assert facts_needed(item) == [OpenFact("income", None, None)]


def test_facts_are_about_the_person_of_the_rule_that_reads_them() -> None:
    registry = RuleRegistry()

    class Member(BaseModel):
        person: str
        income: Decimal | None
        status: VerificationStatus

    def declare(id: str) -> object:
        return rule(
            id=id,
            version=1,
            program=Program.SNAP,
            citation=CITE,
            effective=date(2020, 1, 1),
            relevant_date=RelevantDate.BENEFIT_MONTH,
            registry=registry,
        )

    def wages(ctx: RuleContext, m: Member) -> Criterion:
        """Wages are known"""
        used = ctx.input(
            "wages", m.income, SELF, verification=m.status, verify=True, fact_id=uuid.UUID(int=1)
        )
        return ctx.establish("Wages", used)

    inner = declare("toy.wages")(wages)  # type: ignore[operator]

    def member(ctx: RuleContext, m: Member) -> Criterion:
        """One member"""
        ctx.input("person", m.person, SELF)
        return ctx.apply(inner, m)

    outer = declare("toy.member")(member)  # type: ignore[operator]

    class Family(BaseModel):
        members: list[Member]

    def family(ctx: RuleContext, f: Family) -> Criterion:
        """Everyone"""
        return ctx.all_of("Everyone", *(ctx.apply(outer, m) for m in f.members))

    whole = declare("toy.family")(family)  # type: ignore[operator]
    unverified, verified = VerificationStatus.UNVERIFIED, VerificationStatus.VERIFIED
    ann = Member(person="ann", income=None, status=verified)
    bob = Member(person="bob", income=Decimal(5), status=unverified)
    cam = Member(person="cam", income=Decimal(5), status=verified)
    evaluator = Evaluator(PARAMS, EvaluationDates(benefit_month=SEP), registry)
    trace = evaluator.evaluate(whole, Family(members=[ann, bob, cam]))
    needed, to_verify = facts_needed(trace), facts_to_verify(trace)
    assert needed == [OpenFact("wages", "ann", uuid.UUID(int=1))]
    assert to_verify == [OpenFact("wages", "bob", uuid.UUID(int=1))]
    assert to_verify[0].to_dict() == {
        "fact": "wages",
        "person": "bob",
        "fact_id": str(uuid.UUID(int=1)),
    }
    assert OpenFact("wages", None, None).to_dict()["fact_id"] is None
    only_verifying = evaluator.evaluate(whole, Family(members=[bob, cam]))
    assert only_verifying.outcome is V
    assert (facts_needed(only_verifying), facts_to_verify(only_verifying)) == ([], to_verify)
    settled = evaluator.evaluate(whole, Family(members=[cam]))
    assert (facts_needed(settled), facts_to_verify(settled)) == ([], [])


def test_the_trace_serializes_with_inputs_sources_and_citations(reg: RuleRegistry) -> None:
    trace = _run(reg, "toy.income", Household(Decimal("1250.50")))
    stored = json.loads(json.dumps(trace.to_dict()))
    assert stored["label"] == "Income is under the limit"
    assert stored["outcome"] == "fail"
    assert stored["rule"] == {
        "id": "toy.income",
        "version": 2,
        "program": "snap",
        "citation": {"source": "Test regulation 1.1", "url": "https://example.org/reg"},
        "relevant_date": "benefit_month",
        "on": "2025-10-01",
    }
    assert stored["inputs"] == [
        {
            "name": "income",
            "value": "1250.50",
            "source": "self_attested",
            "verification": "verified",
            "verify": True,
            "fact_id": None,
            "derived_from": [],
        }
    ]
    assert [p["value"] for p in stored["parameters"]] == ["1200"]
    assert stored["parameters"][0]["citation"]["source"] == "Memo 2025"
    [leaf] = stored["children"]
    assert (leaf["label"], leaf["detail"], leaf["reason_code"]) == (
        "income < toy.limit",
        "1250.50 < 1200",
        "TOY-INC-02",
    )
    v1 = _run(reg, "toy.income", Household(Decimal("1")), SEP).to_dict()
    assert v1["inputs"][0]["fact_id"] == str(uuid.UUID(int=7))


def test_json_forms_of_input_values(reg: RuleRegistry) -> None:
    from app.rules import _json

    assert _json(date(2025, 1, 2)) == "2025-01-02"
    assert _json(uuid.UUID(int=1)) == "00000000-0000-0000-0000-000000000001"
    assert _json(SELF) == "self_attested"
    assert _json({"b": Decimal("1.0")}) == {"b": "1.0"}
    assert _json((Decimal("2"), date(2025, 1, 1))) == ["2", "2025-01-01"]
    assert _json(True) is True


# -- declaring rules --------------------------------------------------------------------


def _declare(registry: RuleRegistry, **overrides: object) -> None:
    spec: dict[str, object] = {
        "id": "toy.x",
        "version": 1,
        "program": Program.SNAP,
        "citation": CITE,
        "effective": date(2020, 1, 1),
        "relevant_date": RelevantDate.BENEFIT_MONTH,
        "registry": registry,
    }
    spec.update(overrides)
    doc = spec.pop("doc", "A test rule")

    def body(ctx: RuleContext) -> Criterion:
        return Criterion("x", Outcome.PASS)

    body.__doc__ = doc  # type: ignore[assignment]
    rule(**spec)(body)  # type: ignore[arg-type]


def test_declaration_errors() -> None:
    registry = RuleRegistry()
    _declare(registry, until=date(2021, 1, 1), reasons={"X-1": "One meaning"})
    cases: list[tuple[dict[str, object], str]] = [
        ({}, "toy.x v1 is already registered"),
        ({"version": 2, "effective": date(2020, 6, 1)}, "v2 overlaps v1 in time"),
        ({"version": 2, "effective": date(2021, 1, 1), "program": Program.MSP}, "one program"),
        ({"id": "toy.y", "doc": None}, "needs a docstring"),
        ({"id": "toy.y", "doc": "   "}, "needs a docstring"),
        ({"id": "toy.y", "version": 0}, "versions start at 1"),
        ({"id": "toy.y", "until": date(2019, 1, 1)}, "until must be after effective"),
        ({"id": "toy.y", "reasons": {"X-1": "Another meaning"}}, "X-1 already means"),
    ]
    for overrides, message in cases:
        with pytest.raises(RuleError, match=message):
            _declare(registry, **overrides)
    _declare(registry, version=2, effective=date(2021, 1, 1))  # adjacent, not overlapping
    _declare(registry, id="toy.z", reasons={"X-1": "One meaning"})  # same code, same meaning
    assert [(r.id, r.version) for r in registry.all()] == [("toy.x", 1), ("toy.x", 2), ("toy.z", 1)]
    assert registry.reasons() == {"X-1": "One meaning"}
    with pytest.raises(RuleError, match=r"unknown rule toy\.nope"):
        registry.select("toy.nope", OCT)
    with pytest.raises(RuleError, match=r"toy\.x has no version in force on 2019-12-31"):
        registry.select("toy.x", date(2019, 12, 31))


def test_fingerprint_tracks_declarations() -> None:
    a, b, c = RuleRegistry(), RuleRegistry(), RuleRegistry()
    _declare(a)
    _declare(b)
    _declare(c, citation=Citation(source="Other", url="https://example.org/o"))
    assert a.fingerprint() == b.fingerprint() != c.fingerprint()


def test_evaluation_errors(reg: RuleRegistry) -> None:
    with pytest.raises(RuleError, match="benefit_month must be the first day of a month"):
        EvaluationDates(benefit_month=date(2025, 10, 2))
    with pytest.raises(RuleError, match="service_month must be the first day"):
        EvaluationDates(service_month=date(2025, 10, 31))
    no_application = Evaluator(PARAMS, EvaluationDates(benefit_month=OCT), reg)
    with pytest.raises(RuleError, match="this evaluation has no application_date"):
        no_application.evaluate(reg.select("toy.resident", OCT), Household(Decimal("1")))
    drafts = ParameterSet(
        [
            ParameterValue(
                "toy.limit", "d", Unit.USD, OCT, None, Decimal("1"), CITE, Provenance.LLM_DRAFT
            )
        ]
    )
    with pytest.raises(ParameterError, match="unreviewed llm-draft"):
        Evaluator(drafts, EvaluationDates(benefit_month=OCT), reg).evaluate(
            reg.select("toy.income", OCT), Household(Decimal("1"))
        )

    registry = RuleRegistry()

    @rule(
        id="toy.bad",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.RENEWAL_DATE,
        registry=registry,
    )
    def bad(ctx: RuleContext) -> Criterion:
        """Returns the wrong thing"""
        return "pass"  # type: ignore[return-value]

    with pytest.raises(RuleError, match=r"toy\.bad must return a Criterion"):
        Evaluator(PARAMS, EvaluationDates(renewal_date=OCT), registry).evaluate(bad)


def test_every_program_rule_is_cited_described_and_takes_one_model() -> None:
    """The rules in app/rules/programs meet the bar for the manual and for determinations."""
    load_rules()
    rules = REGISTRY.all()
    assert "magi.household" in {r.id for r in rules}
    official = {
        "www.ecfr.gov",
        "www.govinfo.gov",
        "www.medicaid.gov",
        "rules.sos.ri.gov",
        "www.law.cornell.edu",
    }
    for r in rules:
        assert r.citation.url.host in official, r.id
        assert r.title and inspect.getdoc(r.func).count("\n") >= 2, r.id  # title and a description
        assert issubclass(input_model(r), BaseModel), r.id
    assert isinstance(InputUse("x", 1, "derived").to_dict(), dict)
