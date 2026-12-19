"""Rule framework, evaluator and explanation trace (#22, ADR 0006).

A rule is a typed Python function registered with its id, version, program, legal citation,
effective dates, the date that governs it, and the reason codes it may give:

.. code-block:: python

    @rule(
        id="snap.gross_income_test", version=1, program=Program.SNAP,
        citation=Citation(source="7 CFR 273.9(a)(1)", url="https://www.ecfr.gov/..."),
        effective=date(2008, 10, 1), relevant_date=RelevantDate.BENEFIT_MONTH,
        reasons={"SNAP-GI-01": "Gross income is over the limit"},
    )
    def gross_income_test(ctx: RuleContext, hh: SnapHousehold) -> Criterion:
        "Gross income is at or under the limit"
        income = ctx.input("gross_income", hh.gross_income, hh.income_source, verify=True)
        limit = ctx.parameter("snap.gross_income_limit")
        return ctx.compare(income, "<=", limit, reason_fail="SNAP-GI-01")

The :class:`Evaluator` picks the rule version, and the parameter values, in force on the rule's
**relevant date** (benefit month, application date, renewal date or month of service), never
today's date. Every evaluation returns a :class:`Criterion` tree: each node has an outcome
(pass, fail, unknown or pending verification), the inputs it used with their evidence source,
the parameters with their citations, and reason codes. That tree is the explanation for
notices and hearings; ``to_dict`` gives its stored form.
"""

import hashlib
import importlib
import inspect
import json
import operator
import pkgutil
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, Concatenate, get_type_hints

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation, ParameterSet, ParameterValue, Value, encode_value


class RuleError(Exception):
    """A rule is misdeclared, or cannot be evaluated as asked (a programming error)."""


class Outcome(StrEnum):
    PASS = "pass"  # noqa: S105 (an outcome, not a password)
    FAIL = "fail"
    UNKNOWN = "unknown"  # an input it needs is missing
    PENDING_VERIFICATION = "pending_verification"  # decided only on unverified inputs


class Program(StrEnum):
    MAGI_MEDICAID = "magi_medicaid"
    NON_MAGI_MEDICAID = "non_magi_medicaid"
    MSP = "msp"
    PART_D_LIS = "part_d_lis"
    SNAP = "snap"
    COMMON = "common"  # shared building blocks, such as household size


class RelevantDate(StrEnum):
    """Which date selects a rule's version and its parameters (research 00 §3)."""

    BENEFIT_MONTH = "benefit_month"
    APPLICATION_DATE = "application_date"
    RENEWAL_DATE = "renewal_date"
    SERVICE_MONTH = "service_month"
    # The day the decision is made: what a period granted then lasts (MAGI renewals, #42).
    DECISION_DATE = "decision_date"


MONTHLY = frozenset({RelevantDate.BENEFIT_MONTH, RelevantDate.SERVICE_MONTH})


@dataclass(frozen=True)
class EvaluationDates:
    """The dates a determination is about. Months are given as their first day."""

    benefit_month: date | None = None
    application_date: date | None = None
    renewal_date: date | None = None
    service_month: date | None = None
    decision_date: date | None = None

    def __post_init__(self) -> None:
        for kind in MONTHLY:
            day = getattr(self, kind.value)
            if day is not None and day.day != 1:
                raise RuleError(f"{kind.value} must be the first day of a month, not {day}")

    def get(self, kind: RelevantDate) -> date:
        day: date | None = getattr(self, kind.value)
        if day is None:
            raise RuleError(f"this evaluation has no {kind.value}")
        return day


Day = date  # for annotations inside RuleContext, whose ``date`` method shadows the type


# -- what a rule used ------------------------------------------------------------------

DERIVED = "derived"
LEFT_OUT = "left out until it is verified"
COUNTED = "counted before it is verified"
ACCEPTED = frozenset(
    {
        VerificationStatus.VERIFIED,
        VerificationStatus.REASONABLY_COMPATIBLE,
        VerificationStatus.NOT_REQUIRED,
    }
)


class Recorded(BaseModel):
    """A fact as evidence holds it: where it came from and whether it has been verified."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fact_id: uuid.UUID | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    # The answers on a record that holds several that are proved, by name and with what proves
    # them, while the record as a whole is not verified (7 CFR 273.2(f)(1)-(3) verify items).
    # Left out of a snapshot while empty, so one made before is the same.
    proved: tuple[tuple[str, EvidenceSource], ...] = Field(default=(), exclude_if=lambda p: not p)

    @property
    def accepted(self) -> bool:
        return self.verification in ACCEPTED

    def of(self, *answers: str) -> "Recorded":
        """The record of these answers: verified if each of them is proved, although the
        record as a whole is not. Otherwise the record as it is."""
        proved = dict(self.proved)
        if self.accepted or not answers or not all(a in proved for a in answers):
            return self
        sources = {proved[a] for a in answers}
        return Recorded(
            fact_id=self.fact_id,
            source=sources.pop() if len(sources) == 1 else self.source,
            verification=VerificationStatus.VERIFIED,
        )

    @property
    def contradicted(self) -> bool:
        """Another source says otherwise."""
        return self.verification is VerificationStatus.DISCREPANT


@dataclass(frozen=True)
class InputUse:
    """A value a rule read, where it came from, and whether it still needs verifying."""

    name: str
    value: Any
    source: str  # an EvidenceSource value, or "derived"
    verification: VerificationStatus | None = None
    verify: bool = False  # the rule needs this verified before it can decide
    fact_id: uuid.UUID | None = None
    derived_from: tuple["InputUse", ...] = ()

    @property
    def missing(self) -> bool:
        return self.value is None

    @property
    def unverified(self) -> bool:
        if self.derived_from:
            return any(d.unverified for d in self.derived_from)
        return self.verify and self.verification not in ACCEPTED

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": _json(self.value),
            "source": self.source,
            "verification": self.verification.value if self.verification else None,
            "verify": self.verify,
            "fact_id": str(self.fact_id) if self.fact_id else None,
            "derived_from": [d.name for d in self.derived_from],
        }


@dataclass(frozen=True)
class RuleRef:
    """Which rule version produced a node, and the date that selected it."""

    id: str
    version: int
    program: Program
    citation: Citation
    relevant_date: RelevantDate
    on: date

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "program": self.program.value,
            "citation": {"source": self.citation.source, "url": str(self.citation.url)},
            "relevant_date": self.relevant_date.value,
            "on": self.on.isoformat(),
        }


@dataclass(frozen=True)
class Criterion:
    """One node of the explanation: what was tested, the outcome, and what it rested on."""

    label: str
    outcome: Outcome
    reason_code: str | None = None
    inputs: tuple[InputUse, ...] = ()
    parameters: tuple[ParameterValue, ...] = ()
    children: tuple["Criterion", ...] = ()
    rule: RuleRef | None = None
    detail: str | None = None  # e.g. "1200 <= 1580"
    would_fail: bool = False  # still to be verified, and what is on record fails it

    def walk(self) -> Iterator["Criterion"]:
        yield self
        for child in self.children:
            yield from child.walk()

    def find(self, name: str) -> "InputUse | None":
        """The value named ``name`` that this step or any step under it read or derived."""
        return next((i for n in self.walk() for i in n.inputs if i.name == name), None)

    def reason_codes(self) -> list[str]:
        """Reason codes of the steps that led to the overall outcome, in tree order.

        Only steps that agree with the outcome are followed. A step that failed inside one
        that passed anyway (an alternative that was not needed, say) explains nothing.
        """
        own = [self.reason_code] if self.reason_code else []
        below = [
            code for c in self.children if c.outcome is self.outcome for code in c.reason_codes()
        ]
        return list(dict.fromkeys(own + below))

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "outcome": self.outcome.value,
            "reason_code": self.reason_code,
            "detail": self.detail,
            "rule": self.rule.to_dict() if self.rule else None,
            "inputs": [i.to_dict() for i in self.inputs],
            "parameters": [p.canonical() for p in self.parameters],
            "children": [c.to_dict() for c in self.children],
        }


def _json(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Decimal | dict):
        return encode_value(value)
    if isinstance(value, list | tuple):
        return [_json(v) for v in value]
    return value


# -- combining outcomes (fail beats unknown beats pending beats pass, and the reverse) ----

_ALL_ORDER = (Outcome.FAIL, Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION, Outcome.PASS)
_ANY_ORDER = (Outcome.PASS, Outcome.PENDING_VERIFICATION, Outcome.UNKNOWN, Outcome.FAIL)


def _combine(order: tuple[Outcome, ...], outcomes: list[Outcome]) -> Outcome:
    if not outcomes:
        raise RuleError("a combination needs at least one criterion")
    return next(o for o in order if o in outcomes)


OPERATORS: Mapping[str, Callable[[Any, Any], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}

Operand = InputUse | ParameterValue | Decimal | int | bool | str | date | None


# -- rules and the registry -------------------------------------------------------------


@dataclass(frozen=True)
class RuleDef[**P]:
    id: str
    version: int
    program: Program
    title: str
    citation: Citation
    effective: date
    until: date | None
    relevant_date: RelevantDate
    reasons: Mapping[str, str]
    func: Callable[Concatenate["RuleContext", P], Criterion] = field(compare=False)

    def applies_on(self, day: date) -> bool:
        return self.effective <= day and (self.until is None or day < self.until)

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "program": self.program.value,
            "title": self.title,
            "citation": {"source": self.citation.source, "url": str(self.citation.url)},
            "effective": self.effective.isoformat(),
            "until": self.until.isoformat() if self.until else None,
            "relevant_date": self.relevant_date.value,
            "reasons": dict(sorted(self.reasons.items())),
            # The logic too: a changed body under the same version must not go unnoticed.
            "source_sha256": hashlib.sha256(inspect.getsource(self.func).encode()).hexdigest(),
        }


class RuleRegistry:
    """Every rule version, by id. Versions of one rule may not overlap in time."""

    def __init__(self) -> None:
        self._rules: dict[str, list[RuleDef[Any]]] = {}
        self._reasons: dict[str, str] = {}

    def register(self, rule_def: RuleDef[Any]) -> None:
        versions = self._rules.setdefault(rule_def.id, [])
        for other in versions:
            if other.version == rule_def.version:
                raise RuleError(f"{rule_def.id} v{rule_def.version} is already registered")
            if other.program is not rule_def.program:
                raise RuleError(f"{rule_def.id}: every version must belong to one program")
            if _overlaps(other, rule_def):
                raise RuleError(
                    f"{rule_def.id} v{rule_def.version} overlaps v{other.version} in time"
                )
        for code, text in rule_def.reasons.items():
            if self._reasons.get(code, text) != text:
                raise RuleError(f"reason code {code} already means something else")
        self._reasons.update(rule_def.reasons)
        versions.append(rule_def)
        versions.sort(key=lambda r: r.effective)

    def select(self, rule_id: str, on: date) -> RuleDef[Any]:
        for version in self.versions(rule_id):
            if version.applies_on(on):
                return version
        raise RuleError(f"{rule_id} has no version in force on {on.isoformat()}")

    def versions(self, rule_id: str) -> list[RuleDef[Any]]:
        versions = self._rules.get(rule_id)
        if not versions:
            raise RuleError(f"unknown rule {rule_id}")
        return list(versions)

    def all(self) -> list[RuleDef[Any]]:
        return [v for rid in sorted(self._rules) for v in self._rules[rid]]

    def reasons(self) -> dict[str, str]:
        return dict(sorted(self._reasons.items()))

    def fingerprint(self) -> str:
        """Identifies the rule set: every declaration and the source code of every rule body."""
        text = json.dumps([r.describe() for r in self.all()], sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()


def _overlaps(a: RuleDef[Any], b: RuleDef[Any]) -> bool:
    a_end = a.until or date.max
    b_end = b.until or date.max
    return a.effective < b_end and b.effective < a_end


REGISTRY = RuleRegistry()


def rule[**P](
    *,
    id: str,
    version: int,
    program: Program,
    citation: Citation,
    effective: date,
    relevant_date: RelevantDate,
    reasons: Mapping[str, str] | None = None,
    until: date | None = None,
    registry: RuleRegistry = REGISTRY,
) -> Callable[[Callable[Concatenate["RuleContext", P], Criterion]], RuleDef[P]]:
    """Declare and register a rule version. Its docstring's first line is its title."""

    def wrap(func: Callable[Concatenate["RuleContext", P], Criterion]) -> RuleDef[P]:
        lines = (func.__doc__ or "").strip().splitlines()
        title = lines[0].strip() if lines else ""
        if not title:
            raise RuleError(f"{id}: a rule needs a docstring; its first line is the title")
        if version < 1:
            raise RuleError(f"{id}: versions start at 1")
        if until is not None and until <= effective:
            raise RuleError(f"{id} v{version}: until must be after effective")
        rule_def = RuleDef(
            id=id,
            version=version,
            program=program,
            title=title,
            citation=citation,
            effective=effective,
            until=until,
            relevant_date=relevant_date,
            reasons=dict(reasons or {}),
            func=func,
        )
        registry.register(rule_def)
        return rule_def

    return wrap


# -- evaluating -------------------------------------------------------------------------


class RuleContext:
    """What a rule body uses to read inputs and parameters and to build its criteria."""

    def __init__(self, evaluator: "Evaluator", rule_def: RuleDef[Any], on: date) -> None:
        self._evaluator = evaluator
        self.rule = rule_def
        self.on = on
        self._inputs: dict[str, InputUse] = {}
        self._parameters: dict[str, ParameterValue] = {}

    def input(
        self,
        name: str,
        value: Any,
        source: EvidenceSource | str,
        *,
        verification: VerificationStatus | None = None,
        verify: bool = False,
        fact_id: uuid.UUID | None = None,
    ) -> InputUse:
        """Record an input. ``value=None`` means it is missing; ``verify=True`` means the rule
        may only decide provisionally until its verification is accepted.

        A rule about one person records them as the input ``person``. An input about one of
        several people is named ``name[person]``. ``facts_needed`` reports whom a fact is
        about from either."""
        used = InputUse(name, value, str(source), verification, verify, fact_id)
        return self._record(used)

    def answer(
        self,
        name: str,
        value: Any,
        source: EvidenceSource | str,
        evidence: Mapping[str, Recorded],
        *,
        helps: bool | None,
    ) -> InputUse:
        """Record an answer that has to be verified before it can help someone. ``evidence`` has
        the record it comes from, by name; an answer without one is taken as given. So is one
        that does not help (``helps``), unless another source contradicts it."""
        record = evidence.get(name)
        if record is None:
            return self.input(name, value, source)
        return self.input(
            name,
            value,
            record.source,
            verification=record.verification,
            verify=bool(helps) or record.contradicted,
            fact_id=record.fact_id,
        )

    def date(self, kind: RelevantDate) -> date:
        """Another date of this evaluation (the benefit month for a rule keyed to the
        application date, say). Raises ``RuleError`` when the evaluation has none."""
        return self._evaluator.dates.get(kind)

    def derive(self, name: str, value: Callable[..., Any], *sources: InputUse) -> InputUse:
        """A value computed from inputs; missing if any input is missing."""
        result = None if any(s.missing for s in sources) else value(*(s.value for s in sources))
        return self._record(InputUse(name, result, DERIVED, derived_from=tuple(sources)))

    def _record(self, used: InputUse) -> InputUse:
        if self._inputs.get(used.name, used) != used:
            raise RuleError(
                f"{self.rule.id}: input {used.name} recorded twice with different values"
            )
        self._inputs[used.name] = used
        return used

    def parameter(self, parameter_id: str) -> ParameterValue:
        """The parameter in force on this rule's relevant date, recorded with its citation."""
        found = self._evaluator.params.get(parameter_id, self.on)
        self._parameters[parameter_id] = found
        return found

    def parameter_if_any(self, parameter_id: str) -> ParameterValue | None:
        """Like ``parameter``, but ``None`` when it has no value on this rule's relevant date:
        for a figure that only some periods have."""
        if not self._evaluator.params.holds(parameter_id, self.on):
            return None
        return self.parameter(parameter_id)

    def compare(
        self,
        left: Operand,
        op: str,
        right: Operand,
        *,
        label: str | None = None,
        reason_fail: str | None = None,
        reason_pass: str | None = None,
    ) -> Criterion:
        if op not in OPERATORS:
            raise RuleError(f"{self.rule.id}: unknown operator {op}")
        lv, rv = _value_of(left), _value_of(right)
        inputs = tuple(x for x in (left, right) if isinstance(x, InputUse))
        params = tuple(x for x in (left, right) if isinstance(x, ParameterValue))
        text = label or f"{_name(left)} {op} {_name(right)}"
        if lv is None or rv is None:
            return Criterion(text, Outcome.UNKNOWN, None, inputs, params, detail="missing input")
        passed = OPERATORS[op](lv, rv)
        return self._decided(
            text, passed, reason_fail, reason_pass, inputs, params, f"{_json(lv)} {op} {_json(rv)}"
        )

    def is_true(
        self,
        fact: InputUse,
        *,
        label: str | None = None,
        reason_fail: str | None = None,
        reason_pass: str | None = None,
    ) -> Criterion:
        text = label or fact.name
        if fact.missing:
            return Criterion(text, Outcome.UNKNOWN, None, (fact,), detail="missing input")
        if not isinstance(fact.value, bool):
            raise RuleError(f"{self.rule.id}: {fact.name} is not a yes/no value")
        return self._decided(text, fact.value, reason_fail, reason_pass, (fact,), (), None)

    def _decided(
        self,
        text: str,
        passed: bool,
        reason_fail: str | None,
        reason_pass: str | None,
        inputs: tuple[InputUse, ...],
        params: tuple[ParameterValue, ...],
        detail: str | None,
    ) -> Criterion:
        reason = self._reason(reason_pass if passed else reason_fail)
        outcome = Outcome.PASS if passed else Outcome.FAIL
        if any(i.unverified for i in inputs):
            # Decided on unverified data: provisional either way until verification arrives,
            # so it gives no reason code (reason codes explain decisions, and drive notices).
            outcome, reason = self._evaluator.while_unverified, None
        would_fail = outcome is Outcome.PENDING_VERIFICATION and not passed
        return Criterion(
            text, outcome, reason, inputs, params, detail=detail, would_fail=would_fail
        )

    def establish(self, label: str, *values: InputUse) -> Criterion:
        """A step that establishes values rather than deciding (a household, a family size).

        It passes when every value is known, is unknown when any is missing, and is pending
        while any rests on unverified data. Later rules read the values with ``find``.
        """
        if not values:
            raise RuleError(f"{self.rule.id}: establish needs at least one value")
        missing = [v.name for v in values if v.missing]
        if missing:
            detail = "missing " + ", ".join(missing)
            return Criterion(label, Outcome.UNKNOWN, None, values, detail=detail)
        unverified = any(v.unverified for v in values)
        outcome = self._evaluator.while_unverified if unverified else Outcome.PASS
        return Criterion(label, outcome, None, values)

    def all_of(self, label: str, *criteria: Criterion, reason_fail: str | None = None) -> Criterion:
        outcome = _combine(_ALL_ORDER, [c.outcome for c in criteria])
        reason = self._reason(reason_fail) if outcome is Outcome.FAIL else None
        would_fail = outcome is Outcome.PENDING_VERIFICATION and any(c.would_fail for c in criteria)
        return Criterion(label, outcome, reason, children=criteria, would_fail=would_fail)

    def any_of(self, label: str, *criteria: Criterion, reason_fail: str | None = None) -> Criterion:
        """One of the steps is enough. One that only waits for verification is too, so nothing
        more has to be asked, unless what is on record fails it: then the others matter."""
        outcome = _combine(
            _ANY_ORDER, [Outcome.FAIL if c.would_fail else c.outcome for c in criteria]
        )
        would_fail = outcome is Outcome.FAIL and any(c.would_fail for c in criteria)
        if would_fail:
            outcome = Outcome.PENDING_VERIFICATION
        reason = self._reason(reason_fail) if outcome is Outcome.FAIL else None
        return Criterion(label, outcome, reason, children=criteria, would_fail=would_fail)

    def resting_on(self, label: str, basis: Iterable[Criterion], *criteria: Criterion) -> Criterion:
        """Steps worked out from what ``basis`` established.

        While part of the basis is unknown or unverified, the steps used an assumption in its
        place. They are still shown, and still say which facts they would need, but they decide
        nothing: the result is unknown or pending verification, like the basis.
        """
        worked_out = self.all_of(label, *criteria)
        weakest = _combine(_ALL_ORDER, [Outcome.PASS, *(b.outcome for b in basis)])
        if weakest is Outcome.PASS:
            return worked_out
        if weakest is Outcome.FAIL:
            raise RuleError(f"{self.rule.id}: a step cannot rest on a criterion that failed")
        unknown = Outcome.UNKNOWN in (weakest, worked_out.outcome)
        return replace(
            worked_out,
            outcome=Outcome.UNKNOWN if unknown else Outcome.PENDING_VERIFICATION,
            reason_code=None,
            detail="rests on facts still missing"
            if weakest is Outcome.UNKNOWN
            else "rests on facts still to be verified",
            would_fail=not unknown
            and (worked_out.would_fail or worked_out.outcome is Outcome.FAIL),
        )

    def alongside(self, label: str, *criteria: Criterion) -> Criterion:
        """Steps shown beside a decision that they do not affect, whatever their outcome."""
        detail = "does not affect the decision"
        return Criterion(label, Outcome.PASS, children=criteria, detail=detail)

    def until_verified(self, label: str, claim: Criterion) -> Criterion:
        """``claim`` rests on something not verified yet, and the rule goes on without it: a
        bill is not deducted, say. The claim stays in the explanation but decides nothing.
        ``facts_left_out`` lists what would have to be verified."""
        return Criterion(label, Outcome.PASS, children=(claim,), detail=LEFT_OUT)

    def before_verified(self, label: str, claim: Criterion) -> Criterion:
        """The opposite: the law lets the rule go by ``claim`` for now, although something in it is
        not verified yet. What that is has to be kept as open by the rule itself."""
        if claim.outcome not in (Outcome.PASS, Outcome.PENDING_VERIFICATION):
            raise RuleError(f"{self.rule.id}: {label} is not only unverified")
        return Criterion(label, Outcome.PASS, children=(claim,), detail=COUNTED)

    def apply[**Q](self, rule_def: RuleDef[Q], *args: Q.args, **kwargs: Q.kwargs) -> Criterion:
        """Evaluate another rule (the version in force on *its* relevant date) as a child."""
        return self._evaluator.evaluate(rule_def, *args, **kwargs)

    def apply_in_month[**Q](
        self, month: Day, rule_def: RuleDef[Q], *args: Q.args, **kwargs: Q.kwargs
    ) -> Criterion:
        """Evaluate another rule as a child for another month: the benefit month, and the month of
        service if there is one, move to ``month``; the other dates are kept. For a rule that
        looks back at earlier months, such as when a penalty starts or what a patient share
        carries forward. The figures come from the same parameters, so a determination still
        reproduces."""
        evaluator = self._evaluator
        served = month if evaluator.dates.service_month is not None else None
        dates = replace(evaluator.dates, benefit_month=month, service_month=served)
        other = Evaluator(
            evaluator.params,
            dates,
            evaluator.registry,
            while_unverified=evaluator.while_unverified,
        )
        return other.evaluate(rule_def, *args, **kwargs)

    def apply_verified_only[**Q](
        self, rule_def: RuleDef[Q], *args: Q.args, **kwargs: Q.kwargs
    ) -> Criterion:
        """Evaluate another rule on what is verified only: a step that rests on anything else
        fails. So the rule fails if nothing but verification could make it pass, and is unknown
        while an answer nobody has given could. Its reason codes are not for a notice: nothing
        was decided against what the person reported."""
        return self._evaluator.verified_only().evaluate(rule_def, *args, **kwargs)

    def _reason(self, code: str | None) -> str | None:
        if code is not None and code not in self.rule.reasons:
            raise RuleError(f"{self.rule.id}: reason code {code} is not declared by the rule")
        return code

    def finish(self, result: Criterion) -> Criterion:
        if not isinstance(result, Criterion):
            raise RuleError(f"{self.rule.id} must return a Criterion")
        return Criterion(
            label=self.rule.title,
            outcome=result.outcome,
            reason_code=None,
            inputs=tuple(self._inputs.values()),
            parameters=tuple(self._parameters.values()),
            children=(result,),
            rule=RuleRef(
                id=self.rule.id,
                version=self.rule.version,
                program=self.rule.program,
                citation=self.rule.citation,
                relevant_date=self.rule.relevant_date,
                on=self.on,
            ),
            would_fail=result.would_fail,
        )


def _value_of(operand: Operand) -> Any:
    if isinstance(operand, InputUse | ParameterValue):
        return operand.value
    return operand


def _name(operand: Operand) -> str:
    if isinstance(operand, InputUse):
        return operand.name
    if isinstance(operand, ParameterValue):
        return operand.parameter_id
    return str(_json(operand))


class Evaluator:
    """Evaluates rules for one set of dates against one set of parameter values."""

    def __init__(
        self,
        params: ParameterSet,
        dates: EvaluationDates,
        registry: RuleRegistry = REGISTRY,
        *,
        while_unverified: Outcome = Outcome.PENDING_VERIFICATION,
    ) -> None:
        self.params = params
        self.dates = dates
        self.registry = registry
        self.while_unverified = while_unverified  # what a step on unverified data comes to

    def verified_only(self) -> "Evaluator":
        """The same, but a step that rests on unverified data fails."""
        return Evaluator(self.params, self.dates, self.registry, while_unverified=Outcome.FAIL)

    def evaluate[**Q](self, rule_def: RuleDef[Q], *args: Q.args, **kwargs: Q.kwargs) -> Criterion:
        on = self.dates.get(rule_def.relevant_date)
        version = self.registry.select(rule_def.id, on)
        ctx = RuleContext(self, version, on)
        return ctx.finish(version.func(ctx, *args, **kwargs))


def input_model(rule_def: RuleDef[Any]) -> type[BaseModel]:
    """The Pydantic model a top-level rule takes: exactly one argument after the context.

    Top-level rules (the ones determinations and golden cases run) take a single model, so
    their input can be stored, replayed and written down as a test case.
    """
    names = list(inspect.signature(rule_def.func).parameters)[1:]
    hints = get_type_hints(rule_def.func)
    model = hints.get(names[0]) if len(names) == 1 else None
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        raise RuleError(f"{rule_def.id}: a top-level rule takes one Pydantic model")
    return model


def load_rules(package: str = "app.rules.programs") -> list[str]:
    """Import every module under ``package`` so its rules register; returns the module names."""
    root = importlib.import_module(package)
    names = [info.name for info in pkgutil.walk_packages(root.__path__, prefix=f"{package}.")]
    for name in names:
        importlib.import_module(name)
    return names


@dataclass(frozen=True)
class OpenFact:
    """A fact that keeps a rule from deciding: missing, or still to be verified."""

    fact: str  # the input's name
    person: str | None  # the id of the person it is about, when it is about one
    fact_id: uuid.UUID | None  # the evidence row to verify; None when nothing is recorded
    # Another source says otherwise, so it may turn out to be more than was reported.
    contradicted: bool = field(default=False, compare=False)

    def to_dict(self) -> dict[str, str | None]:
        fact_id = str(self.fact_id) if self.fact_id else None
        return {"fact": self.fact, "person": self.person, "fact_id": fact_id}


def facts_needed(trace: Criterion) -> list[OpenFact]:
    """The missing inputs that keep ``trace`` unknown, in tree order.

    Only undecided steps are followed, so a fact that could not change the result is not asked
    for: an alternative that already passed, or a test that already failed, settles its step.
    Nor is a value that another step works out: what it is worked out from is asked instead.
    """
    return _open_facts(trace, (Outcome.UNKNOWN,), lambda i: i.missing)


def facts_to_verify(trace: Criterion) -> list[OpenFact]:
    """The unverified inputs that keep ``trace`` from being final, in tree order. One nobody
    has answered is needed before it can be verified, so ``facts_needed`` has it instead."""
    undecided = (Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION)

    def unverified(used: InputUse) -> bool:
        return not used.missing and used.verify and used.verification not in ACCEPTED

    return _open_facts(trace, undecided, unverified)


def facts_left_out(trace: Criterion) -> list[OpenFact]:
    """The unverified inputs that ``until_verified`` steps go on without, in tree order."""
    claims = (c for node in trace.walk() if node.detail == LEFT_OUT for c in node.children)
    return list(dict.fromkeys(f for claim in claims for f in facts_to_verify(claim)))


def _open_facts(
    trace: Criterion, undecided: tuple[Outcome, ...], is_open: Callable[[InputUse], bool]
) -> list[OpenFact]:
    found: dict[OpenFact, None] = {}
    worked_out: set[tuple[str, str | None]] = set()

    def visit(node: Criterion, person: str | None) -> None:
        if node.outcome not in undecided:
            return
        if node.rule is not None:
            person = next((str(i.value) for i in node.inputs if i.name == "person"), person)
        for child in node.children:
            visit(child, person)
        if not node.children:
            for used in node.inputs:
                collect(used, person)

    def collect(used: InputUse, person: str | None) -> bool:
        """Note the open inputs ``used`` rests on, or else ``used`` itself. Whether any was."""
        name, _, key = used.name.partition("[")
        key = key.rstrip("]")  # a person's id, or the number of an item in a list
        about = key if key and not key.isdigit() else person
        # What a value about someone is worked out from is about them too, unless it says whom.
        if any([collect(source, about) for source in used.derived_from]):
            worked_out.add((name, about))
            return True
        # A conclusion derived from no input at all is nobody's to answer: the steps it was
        # drawn from say what is open.
        conclusion = used.source == DERIVED and not used.derived_from
        if conclusion or not is_open(used):
            return False
        contradicted = used.verification is VerificationStatus.DISCREPANT
        found.setdefault(OpenFact(name, about, used.fact_id, contradicted))
        return True

    visit(trace, None)
    return [f for f in found if (f.fact, f.person) not in worked_out]


def parameters_used(trace: Criterion) -> list[ParameterValue]:
    """Every parameter value the trace relied on, once each."""
    seen: dict[tuple[str, date], ParameterValue] = {}
    for node in trace.walk():
        for p in node.parameters:
            seen.setdefault((p.parameter_id, p.start), p)
    return list(seen.values())


__all__ = [
    "ACCEPTED",
    "DERIVED",
    "REGISTRY",
    "Criterion",
    "EvaluationDates",
    "Evaluator",
    "InputUse",
    "OpenFact",
    "Outcome",
    "Program",
    "Recorded",
    "RelevantDate",
    "RuleContext",
    "RuleDef",
    "RuleError",
    "RuleRef",
    "RuleRegistry",
    "Value",
    "facts_left_out",
    "facts_needed",
    "facts_to_verify",
    "input_model",
    "load_rules",
    "parameters_used",
    "rule",
]
