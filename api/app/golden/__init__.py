"""Golden test cases: expected outcomes written down by policy reviewers (#25).

A case file is YAML under ``api/golden/``. It names a rule, the dates, the input the rule
takes (its Pydantic model, as YAML) and what policy says must happen, with the source of
that expectation:

.. code-block:: yaml

    rule: snap.gross_income_test            # default for every case in this file
    cases:
      - name: Household of three just under the gross limit
        dates: {benefit_month: 2026-01-01, application_date: 2025-12-15}
        input: {size: 3, gross_monthly_income: 2700}
        parameters: {}                      # optional overrides, by parameter id
        expect:
          outcome: pass                     # pass | fail | unknown | pending_verification
          reason_codes: []                  # exactly these, in any order
          criteria: {"Gross income test": pass}   # optional: any labelled step
        source:
          kind: worked_example              # regulation | policy_manual | worked_example | reviewer
          reference: SNAP policy manual, example 4
          url: https://example.org/manual
        provenance: reviewed                # or llm-draft
        approved_by: Policy reviewer        # required when reviewed

Numbers are read as ``Decimal``, never ``float``. Running a case never touches the database:
the rule is evaluated against the repository's parameter files (drafts allowed, and reported).
"""

import dataclasses
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.params import (
    DecimalLoader,
    ParameterSet,
    ParameterValue,
    Provenance,
    decode_value,
    load_tree,
)
from app.rules import (
    REGISTRY,
    Criterion,
    EvaluationDates,
    Evaluator,
    Outcome,
    RuleError,
    RuleRegistry,
    input_model,
    parameters_used,
)

GOLDEN_DIR = Path(__file__).resolve().parents[2] / "golden"
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class GoldenError(Exception):
    """A case file is invalid, or a case cannot be run."""


class SourceKind(StrEnum):
    REGULATION = "regulation"  # an example or rule text in law or regulation
    POLICY_MANUAL = "policy_manual"  # the State's manual or a federal handbook
    WORKED_EXAMPLE = "worked_example"  # an official worked example or training case
    REVIEWER = "reviewer"  # a policy reviewer's own reading of the rules


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: SourceKind
    reference: NonEmpty
    url: HttpUrl | None = None


class Expectation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Outcome
    reason_codes: list[str] = Field(default_factory=list)
    criteria: dict[str, Outcome] = Field(default_factory=dict)
    values: dict[str, Any] = Field(default_factory=dict)  # values the rule established


class Dates(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    benefit_month: date | None = None
    application_date: date | None = None
    renewal_date: date | None = None
    decision_date: date | None = None
    service_month: date | None = None

    def evaluation(self) -> EvaluationDates:
        try:
            return EvaluationDates(**self.model_dump())
        except RuleError as exc:
            raise ValueError(str(exc)) from exc


class GoldenCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: NonEmpty
    rule: NonEmpty
    dates: Dates
    input: dict[str, Any]
    parameters: dict[str, Any] = Field(default_factory=dict)
    expect: Expectation
    source: Source
    provenance: Provenance
    approved_by: NonEmpty | None = None
    file: str = ""  # set by the loader: the file the case came from

    @model_validator(mode="after")
    def _checked(self) -> Self:
        self.dates.evaluation()
        if self.provenance is Provenance.REVIEWED and not self.approved_by:
            raise ValueError("a reviewed case needs approved_by")
        if self.provenance is Provenance.LLM_DRAFT and self.approved_by:
            raise ValueError("an llm-draft case cannot be approved; mark it reviewed instead")
        return self

    @property
    def id(self) -> str:
        return f"{self.file}::{self.name}"


class CaseFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule: NonEmpty | None = None
    cases: list[dict[str, Any]] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _shared(cls, raw: Any) -> Any:
        # Keys starting "x-" hold shared YAML anchors (a family used by several cases).
        if isinstance(raw, dict):
            return {k: v for k, v in raw.items() if not str(k).startswith("x-")}
        return raw


def parse_file(path: Path, root: Path) -> list[GoldenCase]:
    path, root = path.resolve(), root.resolve()
    name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
    try:
        raw = yaml.load(path.read_text(encoding="utf-8"), Loader=DecimalLoader)  # noqa: S506 (SafeLoader)
        case_file = CaseFile.model_validate(raw)
        cases = [
            GoldenCase.model_validate({"rule": case_file.rule, **entry, "file": name})
            for entry in case_file.cases
        ]
    except (yaml.YAMLError, ValidationError) as exc:
        raise GoldenError(f"{name}: {exc}") from exc
    seen = [c.name for c in cases]
    if len(set(seen)) != len(seen):
        raise GoldenError(f"{name}: case names must be unique within a file")
    return cases


def load_cases(root: Path = GOLDEN_DIR, paths: Iterable[Path] = ()) -> list[GoldenCase]:
    """The cases in ``paths`` (files or folders), or every ``*.yaml`` under ``root``."""
    files: list[Path] = []
    for path in list(paths) or [root]:
        files.extend(sorted(path.rglob("*.yaml")) if path.is_dir() else [path])
    problems: list[str] = []
    cases: list[GoldenCase] = []
    for path in files:
        try:
            cases.extend(parse_file(path, root))
        except GoldenError as exc:
            problems.append(str(exc))
    if problems:
        raise GoldenError("\n".join(problems))
    return cases


@dataclass(frozen=True)
class CaseResult:
    case: GoldenCase
    mismatches: list[str]
    trace: Criterion | None = None
    drafts_used: list[str] = dataclasses.field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.mismatches


def _with_overrides(params: ParameterSet, overrides: Mapping[str, Any]) -> ParameterSet:
    held = {v.parameter_id for v in params.values()}
    unknown = sorted(set(overrides) - held)
    if unknown:
        raise GoldenError(f"unknown parameter {', '.join(unknown)}")
    values: list[ParameterValue] = []
    for v in params.values():
        if v.parameter_id in overrides:
            raw = overrides[v.parameter_id]
            if isinstance(raw, dict):  # keys are text, as in parameter files
                raw = {str(k): item for k, item in raw.items()}
            v = dataclasses.replace(v, value=decode_value(v.unit, raw))
        values.append(v)
    return ParameterSet(values, allow_drafts=True)


def _comparable(value: Any) -> Any:
    """A value in one plain form, so YAML (Decimal numbers) compares with what a rule derived."""
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int | Decimal):
        return format(Decimal(value).normalize(), "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _comparable(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, set | frozenset):
        return sorted((_comparable(v) for v in value), key=str)
    if isinstance(value, list | tuple):
        return [_comparable(v) for v in value]
    return str(value)


def run_case(
    case: GoldenCase, params: ParameterSet, registry: RuleRegistry = REGISTRY
) -> CaseResult:
    """Evaluate one case; the mismatches name what differed from the expectation."""
    try:
        dates = case.dates.evaluation()
        rule_def = registry.versions(case.rule)[0]
        subject = input_model(rule_def).model_validate(case.input)
        trace = Evaluator(_with_overrides(params, case.parameters), dates, registry).evaluate(
            rule_def, subject
        )
    except (RuleError, GoldenError, ValidationError) as exc:
        return CaseResult(case, [f"could not run: {exc}"])
    except LookupError as exc:  # a rule looked up something the case does not have
        return CaseResult(case, [f"could not run: {type(exc).__name__}: {exc}"])
    mismatches: list[str] = []
    expect = case.expect
    if trace.outcome is not expect.outcome:
        mismatches.append(f"outcome: expected {expect.outcome}, got {trace.outcome}")
    codes = trace.reason_codes()
    if sorted(codes) != sorted(expect.reason_codes):
        mismatches.append(f"reason codes: expected {sorted(expect.reason_codes)}, got {codes}")
    for label, outcome in expect.criteria.items():
        found = [n.outcome for n in trace.walk() if n.label == label]
        if not found:
            mismatches.append(f"criterion {label!r}: not in the explanation")
        elif any(o is not outcome for o in found):
            got = ", ".join(sorted({o.value for o in found}))
            mismatches.append(f"criterion {label!r}: expected {outcome}, got {got}")
    for name, wanted in expect.values.items():
        found_value = trace.find(name)
        if found_value is None:
            mismatches.append(f"value {name!r}: not in the explanation")
        elif _comparable(found_value.value) != _comparable(wanted):
            mismatches.append(
                f"value {name!r}: expected {_comparable(wanted)!r}, "
                f"got {_comparable(found_value.value)!r}"
            )
    drafts = sorted(
        {p.parameter_id for p in parameters_used(trace) if p.provenance is Provenance.LLM_DRAFT}
    )
    return CaseResult(case, mismatches, trace, drafts)


def repository_parameters() -> ParameterSet:
    """The repository's parameter files, drafts allowed (golden cases check rule logic)."""
    return ParameterSet.from_files(load_tree(), allow_drafts=True)


def run_all(
    cases: Iterable[GoldenCase],
    params: ParameterSet | None = None,
    registry: RuleRegistry = REGISTRY,
) -> list[CaseResult]:
    held = params if params is not None else repository_parameters()
    return [run_case(case, held, registry) for case in cases]


__all__ = [
    "GOLDEN_DIR",
    "CaseResult",
    "Expectation",
    "GoldenCase",
    "GoldenError",
    "Source",
    "SourceKind",
    "load_cases",
    "parse_file",
    "repository_parameters",
    "run_all",
    "run_case",
]
