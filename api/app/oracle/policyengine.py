"""Golden cases of ``magi.coverage_group`` as PolicyEngine-US households, and the comparison.

PolicyEngine is a screening and microsimulation model, not a determination engine (research 05
§A2.3), so a difference is a question for a person, never a verdict. Each case is translated
only when every fact it holds has a faithful counterpart in PolicyEngine's household inputs;
otherwise it is skipped with the reason. The comparison is with the case's expected outcome,
which the golden tests prove our rule gives.

Our groups and PolicyEngine's ``medicaid_category`` are compared by kind: children, pregnancy,
parents and caretakers, the adult group. PolicyEngine's Medicaid variables are yearly, so a
case's monthly income counts twelve times in the year of its benefit month.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import httpx
import yaml

from app.golden import GoldenCase

RULE = "magi.coverage_group"
STATE = "RI"
# Our kinds of income and PolicyEngine's input for each (yearly amounts).
INCOME = {
    "wages": "employment_income",
    "social_security": "social_security",
    "pension_taxable": "taxable_pension_income",
}
# What each side's group is, compared by kind.
OURS = {
    "child": "child",
    "pregnant": "pregnant",
    "parent_caretaker_1931": "parent",
    "other_parent_caretaker": "parent",
    "expansion_adult": "adult",
}
THEIRS = {
    "INFANT": "child",
    "YOUNG_CHILD": "child",
    "OLDER_CHILD": "child",
    "PREGNANT": "pregnant",
    "PARENT": "parent",
    "ADULT": "adult",
}
# PolicyEngine's CHIP categories. Our groups cover a child or a pregnancy whether Title XIX or CHIP
# pays (the split decides funding only: magi.coverage.pregnant_medicaid_fpl_ratio,
# poverty_level_child_fpl_ratio), so a CHIP answer is the same group.
CHIP = {
    "CHILD": "child",
    "CHILD_CCHIP": "child",
    "PREGNANT_STANDARD": "pregnant",
    "PREGNANT_FCEP": "pregnant",
}
# PolicyEngine's groups outside MAGI (42 CFR 435.603(j)): the rule compared decides MAGI groups
# only, so these are "no MAGI group" here. The report still shows PolicyEngine's category.
NOT_MAGI = {"SSI_RECIPIENT", "SENIOR_OR_DISABLED", "MEDICALLY_NEEDY"}
PERSON_FIELDS = {"id", "age", "expects_to_file", "files_jointly_with", "expects_to_be_claimed_by"}
KNOWN_DIVERGENCES = Path(__file__).with_name("known_divergences.yaml")


class UntranslatableError(Exception):
    """The case holds a fact with no faithful counterpart in PolicyEngine. Says which."""


@dataclass(frozen=True)
class Answer:
    """PolicyEngine's answer for the applicant."""

    eligible: bool  # for Medicaid
    category: str  # medicaid_category
    income_level: float | None  # income as a share of the poverty guideline
    chip: str = "NONE"  # chip_category, when not eligible for Medicaid


class Calculator(Protocol):
    def calculate(self, household: dict[str, Any]) -> dict[str, Any]: ...


def household(case: GoldenCase) -> dict[str, Any]:
    """The case as a ``POST /us/calculate`` body, asking for the applicant's eligibility,
    category and income level. Raises ``UntranslatableError``."""
    if case.rule != RULE:
        raise UntranslatableError(f"rule {case.rule}")
    facts = case.input
    extra = set(facts) - {"income", "medicare"}
    if extra:
        raise UntranslatableError(", ".join(sorted(extra)))
    income = facts["income"]
    if income.get("tax_year"):
        raise UntranslatableError("tax_year")
    found = income["household"]
    people: list[dict[str, Any]] = found["people"]
    applicant: str = found["applicant"]
    ids = [p["id"] for p in people]
    year = _year(case)

    out: dict[str, dict[str, Any]] = {}
    for p in people:
        unknown = set(p) - PERSON_FIELDS - {"expected_children"}
        if unknown:
            raise UntranslatableError(", ".join(sorted(unknown)))
        if p.get("age") is None:
            raise UntranslatableError("age unknown")
        person: dict[str, Any] = {"age": {year: int(p["age"])}}
        if p.get("expected_children"):
            person["is_pregnant"] = {year: True}
            person["current_pregnancies"] = {year: int(p["expected_children"])}
        out[p["id"]] = person
    for item in income.get("income", []):
        kind = INCOME.get(item["kind"])
        if kind is None:
            raise UntranslatableError(f"income {item['kind']}")
        if item.get("monthly_amount") is None:
            raise UntranslatableError("income frequency")
        yearly = Decimal(str(item["monthly_amount"])) * 12
        target = out[item["person"]]
        target[kind] = {year: float(yearly + Decimal(str(target.get(kind, {}).get(year, 0))))}
    if facts.get("medicare"):
        out[applicant]["medicare_enrolled"] = {year: True}
    out[applicant] |= {
        "is_medicaid_eligible": {year: None},
        "medicaid_category": {year: None},
        "medicaid_income_level": {year: None},
        "chip_category": {year: None},
    }

    together = found.get("living_together") or []
    if len(people) > 1 and not any(set(group) == set(ids) for group in together):
        raise UntranslatableError("not everyone in one home")
    everyone = {"members": ids}
    return {
        "household": {
            "people": out,
            "tax_units": _tax_units(people, found.get("relationships") or [], year),
            "marital_units": _marital_units(ids, found.get("relationships") or []),
            "families": {"family": everyone},
            "spm_units": {"spm_unit": everyone},
            "households": {"household": everyone | {"state_name": {year: STATE}}},
        }
    }


def _year(case: GoldenCase) -> str:
    """The year of the case's benefit month: PolicyEngine's Medicaid variables are yearly."""
    month = case.dates.benefit_month
    if month is None:
        raise UntranslatableError("no benefit month")
    return str(month.year)


def _tax_units(
    people: list[dict[str, Any]], relationships: Iterable[Mapping[str, str]], year: str
) -> dict[str, dict[str, Any]]:
    """A unit for each filer, joint filers together, with whoever they claim; everyone else
    on their own. A unit with a spouse in it says the spouses live together (everyone does, or
    the case is not translated): a spouse living with someone is in their household however
    they file (42 CFR 435.603(f)(4)), which PolicyEngine reads from ``cohabitating_spouses``."""
    spouses = {who for r in relationships if r["kind"] == "spouse" for who in (r["a"], r["b"])}
    head: dict[str, str] = {}
    for p in people:
        joint = p.get("files_jointly_with")
        head[p["id"]] = min(p["id"], joint) if joint else p["id"]
    for p in people:
        claimer = p.get("expects_to_be_claimed_by")
        if claimer:
            head[p["id"]] = head[claimer]
    units: dict[str, list[str]] = {}
    for p in people:
        units.setdefault(f"tax_unit_{head[p['id']]}", []).append(p["id"])
    return {
        name: {"members": members}
        | ({"cohabitating_spouses": {year: True}} if spouses & set(members) else {})
        for name, members in units.items()
    }


def _marital_units(ids: list[str], relationships: Iterable[Mapping[str, str]]) -> dict[str, Any]:
    paired: dict[str, str] = {}
    for r in relationships:
        if r["kind"] == "spouse":
            paired[r["a"]], paired[r["b"]] = r["b"], r["a"]
    units: dict[str, dict[str, list[str]]] = {}
    for person in ids:
        members = sorted({person, paired.get(person, person)})
        units[f"marital_unit_{members[0]}"] = {"members": members}
    return units


def answer(result: dict[str, Any], case: GoldenCase) -> Answer:
    """The applicant's answer in a ``/us/calculate`` result."""
    year = _year(case)
    applicant = case.input["income"]["household"]["applicant"]
    person = result["people"][applicant]
    level = person["medicaid_income_level"][year]
    return Answer(
        eligible=bool(person["is_medicaid_eligible"][year]),
        category=str(person["medicaid_category"][year]),
        income_level=None if level is None else float(level),
        chip=str(person["chip_category"][year]),
    )


@dataclass(frozen=True)
class Comparison:
    case: str
    ours: str  # "fail", or the kind of group
    theirs: str
    category: str  # PolicyEngine's own medicaid_category, and its CHIP category if any
    known: str | None  # why the difference is expected, when it is on the list
    income_level: float | None

    @property
    def agrees(self) -> bool:
        return self.ours == self.theirs


@dataclass(frozen=True)
class Report:
    model_version: str
    compared: list[Comparison]
    skipped: list[tuple[str, str]]  # case and why

    def unexplained(self) -> list[Comparison]:
        return [c for c in self.compared if not c.agrees and c.known is None]

    def markdown(self) -> str:
        agree = sum(1 for c in self.compared if c.agrees)
        lines = [
            "# PolicyEngine-US oracle report",
            "",
            f"PolicyEngine-US {self.model_version}, run unmodified in its own container. "
            "It is a screening model: a difference is a question for a person, never a verdict.",
            "",
            f"- {len(self.compared)} cases compared: {agree} agree, "
            f"{len(self.compared) - agree - len(self.unexplained())} differ as expected, "
            f"{len(self.unexplained())} differ unexplained",
            f"- {len(self.skipped)} cases skipped",
            "",
        ]
        differ = [c for c in self.compared if not c.agrees]
        if differ:
            lines += [
                "| Case | Ours | PolicyEngine | Its category | Income / FPL | Known |",
                "|---|---|---|---|---|---|",
            ]
            for c in differ:
                level = "" if c.income_level is None else f"{c.income_level:.2f}"
                lines.append(
                    f"| {c.case} | {c.ours} | {c.theirs} | {c.category} | {level} "
                    f"| {c.known or ''} |"
                )
            lines.append("")
        if self.skipped:
            lines += ["Skipped:", ""]
            lines += [f"- {case}: {why}" for case, why in self.skipped]
            lines.append("")
        return "\n".join(lines)


def ours(case: GoldenCase) -> str | None:
    """The kind of group the case expects, ``fail``, or None when it expects no answer."""
    outcome = case.expect.outcome.value
    if outcome == "fail":
        return "fail"
    if outcome != "pass":
        return None
    group = str((case.expect.values or {}).get("coverage_group"))
    return OURS.get(group, group)


def theirs(found: Answer) -> str:
    """The kind of MAGI group PolicyEngine finds, Medicaid's first and then CHIP's, or ``fail``."""
    if found.eligible and found.category not in NOT_MAGI:
        return THEIRS.get(found.category, found.category.lower())
    return CHIP.get(found.chip, "fail")


def known_divergences(path: Path = KNOWN_DIVERGENCES) -> dict[str, str]:
    """Case id to why PolicyEngine is expected to differ there."""
    listed = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return {entry["case"]: entry["why"] for entry in listed}


def compare(
    cases: Iterable[GoldenCase], calculator: Calculator, known: Mapping[str, str]
) -> Report:
    compared: list[Comparison] = []
    skipped: list[tuple[str, str]] = []
    version = "unknown"
    for case in cases:
        if case.rule != RULE:
            continue
        expected = ours(case)
        if expected is None:
            skipped.append((case.id, f"expects {case.expect.outcome.value}"))
            continue
        try:
            body = household(case)
        except UntranslatableError as why:
            skipped.append((case.id, str(why)))
            continue
        response = calculator.calculate(body)
        version = str((response.get("policyengine_bundle") or {}).get("model_version", version))
        found = answer(response["result"], case)
        compared.append(
            Comparison(
                case.id,
                expected,
                theirs(found),
                found.category if found.chip == "NONE" else f"{found.category}, CHIP {found.chip}",
                known.get(case.id),
                found.income_level,
            )
        )
    return Report(version, compared, skipped)


class OracleError(Exception):
    """PolicyEngine could not be asked, or refused. The message names no person."""


@dataclass
class HttpCalculator:
    """The container, over HTTP only."""

    url: str
    timeout: float = 120.0

    def calculate(self, household: dict[str, Any]) -> dict[str, Any]:
        try:
            response = httpx.post(
                f"{self.url.rstrip('/')}/us/calculate", json=household, timeout=self.timeout
            )
        except httpx.HTTPError as exc:
            raise OracleError(f"PolicyEngine could not be reached: {type(exc).__name__}") from exc
        body: dict[str, Any] = response.json()
        if response.status_code != 200 or body.get("status") != "ok":
            raise OracleError(f"PolicyEngine refused: {json.dumps(body.get('errors'))[:500]}")
        return body
