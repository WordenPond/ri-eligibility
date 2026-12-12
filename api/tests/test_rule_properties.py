"""Property-based tests (Hypothesis) of the rule framework and the golden-case format (#25).

Examples are generated, not hand-picked; the profile in conftest makes them the same on every
run. ``never_better`` is the monotonicity check program rules reuse, for example "more income
never makes a household more eligible".
"""

import operator
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel

from app.db.temporal import EvidenceSource
from app.golden import parse_file
from app.params import Citation, ParameterSet
from app.rules import (
    Criterion,
    EvaluationDates,
    Evaluator,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    rule,
)

CITE = Citation(source="Test regulation 1.1", url="https://example.org/reg")
DATES = EvaluationDates(benefit_month=date(2026, 1, 1))
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq}
amounts = st.decimals(min_value=-(10**9), max_value=10**9, places=2, allow_nan=False)
outcomes = st.sampled_from(list(Outcome))
# How good an outcome is for the person: a better one is never caused by more income.
RANK = {Outcome.FAIL: 0, Outcome.UNKNOWN: 1, Outcome.PENDING_VERIFICATION: 2, Outcome.PASS: 3}


class Pair(BaseModel):
    left: Decimal | None
    op: str
    right: Decimal | None


class Combination(BaseModel):
    outcomes: list[Outcome]
    any: bool


class Income(BaseModel):
    monthly: Decimal
    size: int


REGISTRY = RuleRegistry()
_declared = {
    "program": Program.SNAP,
    "citation": CITE,
    "effective": date(2020, 1, 1),
    "relevant_date": RelevantDate.BENEFIT_MONTH,
    "registry": REGISTRY,
}


@rule(id="prop.compare", version=1, **_declared)  # type: ignore[arg-type]
def compare(ctx: RuleContext, p: Pair) -> Criterion:
    """Compares two amounts"""
    left = ctx.input("left", p.left, EvidenceSource.SELF_ATTESTED)
    return ctx.compare(left, p.op, p.right)


@rule(id="prop.combine", version=1, **_declared)  # type: ignore[arg-type]
def combine(ctx: RuleContext, c: Combination) -> Criterion:
    """Combines outcomes"""
    parts = [Criterion(f"part {i}", o) for i, o in enumerate(c.outcomes)]
    return (ctx.any_of if c.any else ctx.all_of)("combined", *parts)


@rule(id="prop.income", version=1, reasons={"P-1": "Too much income"}, **_declared)  # type: ignore[arg-type]
def income_test(ctx: RuleContext, i: Income) -> Criterion:
    """A tiered income test: the limit grows with household size"""
    income = ctx.input("monthly", i.monthly, EvidenceSource.SELF_ATTESTED)
    limit = Decimal(1000) + Decimal(350) * (i.size - 1)
    return ctx.compare(income, "<=", limit, reason_fail="P-1")


def _evaluate(rule_def: object, subject: BaseModel) -> Criterion:
    return Evaluator(ParameterSet([]), DATES, REGISTRY).evaluate(rule_def, subject)  # type: ignore[arg-type]


def never_better(evaluate: Callable[[Decimal], Outcome], lower: Decimal, higher: Decimal) -> None:
    """Monotonicity: the outcome for ``higher`` is never better than for ``lower``."""
    assert lower <= higher
    assert RANK[evaluate(higher)] <= RANK[evaluate(lower)], (lower, higher)


@given(left=amounts, right=amounts, op=st.sampled_from(sorted(OPS)))
def test_compare_agrees_with_arithmetic(left: Decimal, right: Decimal, op: str) -> None:
    trace = _evaluate(compare, Pair(left=left, op=op, right=right))
    assert trace.outcome is (Outcome.PASS if OPS[op](left, right) else Outcome.FAIL)


@given(value=amounts, op=st.sampled_from(sorted(OPS)), missing_left=st.booleans())
def test_a_missing_amount_is_never_decided(value: Decimal, op: str, missing_left: bool) -> None:
    pair = (
        Pair(left=None, op=op, right=value) if missing_left else Pair(left=value, op=op, right=None)
    )
    assert _evaluate(compare, pair).outcome is Outcome.UNKNOWN


@given(parts=st.lists(outcomes, min_size=1, max_size=6), data=st.data())
def test_combining_ignores_order_and_follows_its_rules(
    parts: list[Outcome], data: st.DataObject
) -> None:
    shuffled = data.draw(st.permutations(parts))
    for any_ in (False, True):
        result = _evaluate(combine, Combination(outcomes=parts, any=any_)).outcome
        again = _evaluate(combine, Combination(outcomes=shuffled, any=any_)).outcome
        assert result is again
        assert result in parts
    every = _evaluate(combine, Combination(outcomes=parts, any=False)).outcome
    some = _evaluate(combine, Combination(outcomes=parts, any=True)).outcome
    assert (every is Outcome.FAIL) == (Outcome.FAIL in parts)
    assert (every is Outcome.PASS) == all(p is Outcome.PASS for p in parts)
    assert (some is Outcome.PASS) == (Outcome.PASS in parts)
    assert (some is Outcome.FAIL) == all(p is Outcome.FAIL for p in parts)
    assert RANK[every] <= RANK[some]  # "all of" is never better than "any of"


@given(
    amounts_=st.tuples(
        st.decimals(min_value=0, max_value=10**6, places=2),
        st.decimals(min_value=0, max_value=10**6, places=2),
    ),
    size=st.integers(min_value=1, max_value=12),
)
def test_more_income_never_makes_a_household_more_eligible(
    amounts_: tuple[Decimal, Decimal], size: int
) -> None:
    lower, higher = sorted(amounts_)
    never_better(
        lambda monthly: _evaluate(income_test, Income(monthly=monthly, size=size)).outcome,
        lower,
        higher,
    )


@given(
    monthly=st.decimals(min_value=0, max_value=10**6, places=2),
    size=st.integers(min_value=1, max_value=11),
)
def test_a_larger_household_never_makes_the_same_income_less_eligible(
    monthly: Decimal, size: int
) -> None:
    smaller = _evaluate(income_test, Income(monthly=monthly, size=size)).outcome
    larger = _evaluate(income_test, Income(monthly=monthly, size=size + 1)).outcome
    assert RANK[larger] >= RANK[smaller]


@given(
    expected=outcomes,
    codes=st.lists(st.from_regex(r"[A-Z]{2,4}-[0-9]{2}", fullmatch=True), max_size=3, unique=True),
    income=st.decimals(min_value=0, max_value=10**7, places=2),
    name=st.text(alphabet=st.characters(categories=["L", "N", "Zs"]), min_size=1, max_size=40)
    .map(str.strip)
    .filter(bool),
)
def test_case_files_round_trip_exactly(
    tmp_path_factory: object, expected: Outcome, codes: list[str], income: Decimal, name: str
) -> None:
    root = Path(tmp_path_factory.mktemp("cases"))  # type: ignore[attr-defined]
    document = {
        "rule": "prop.income",
        "cases": [
            {
                "name": name,
                "dates": {"benefit_month": "2026-01-01"},
                "input": {"monthly": str(income), "size": 2},
                "expect": {"outcome": expected.value, "reason_codes": codes},
                "source": {"kind": "reviewer", "reference": "Property test"},
                "provenance": "llm-draft",
            }
        ],
    }
    path = root / "case.yaml"
    path.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")
    (case,) = parse_file(path, root)
    assert (case.name, case.expect.outcome, case.expect.reason_codes) == (name, expected, codes)
    assert Decimal(case.input["monthly"]) == income
