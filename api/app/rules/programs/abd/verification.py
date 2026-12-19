"""Reasonable compatibility of resources under the SSI method (#43): Social Security Act section
1940; 42 CFR 435.948(a), 435.952(c).

An application for MSP, EAD or LTSS reports its resources; until they are proved, a decision on
them waits. The State asks an asset verification system (AVS) what financial institutions hold for
the people whose resources count. ``check_assets`` decides the application twice: on the
resources as reported, and with the accounts the AVS found in place of the deposit accounts
reported. When both decisions agree, the difference doesn't change eligibility, and the resources
reported are accepted as reasonably compatible (435.952(c)(1)): the application is decided again
with them so taken. When they disagree, the resources wait for documents (435.952(c)(2)), and a
worker records them with ``resource-proof``.

A statement that already makes someone ineligible stands, whatever the data says, as for MAGI
income (210-RICR-30-00-5.9(B)(2)). Neither the State nor CMS gives a figure by which resources may
differ and still be compatible, so none is used; no reasonable explanation is listed for
resources either, and no number of days to send the documents, so a decision waits for them
rather than denying. These readings are for the State to confirm.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol, cast

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.financial import Frequency, IncomeType
from app.params import Citation
from app.rules import (
    ACCEPTED,
    DERIVED,
    Criterion,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    RuleDef,
    rule,
)
from app.rules.programs.abd.resources import SsiResource, SsiResourceKind
from app.rules.programs.magi.household import Ref
from app.rules.programs.snap.reported import ReportedIncome

NOT_COMPATIBLE = "ABD-RESOURCES-NOT-COMPATIBLE"
NONE = "none"
# What financial institutions hold, and so what an AVS reports (1940(a)(1), (b)(1)(A)).
DEPOSITS = frozenset(
    {SsiResourceKind.CHECKING, SsiResourceKind.SAVINGS, SsiResourceKind.CERTIFICATE_OF_DEPOSIT}
)


class AccountFound(BaseModel):
    """One account the AVS found, with the people on the application it names as owners."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    owners: list[Ref] = Field(min_length=1, max_length=2)
    balance: Decimal = Field(ge=0, max_digits=14, decimal_places=2)


class AssetData(BaseModel):
    """What the AVS found: ``asked``, the people it was asked about; ``accounts``, every account
    it found for any of them, each once."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    asked: list[Ref] = Field(min_length=1)
    accounts: list[AccountFound] = Field(default_factory=list)
    source: EvidenceSource = EvidenceSource.AVS


class CompatibilityFacts(BaseModel):
    """Whether the person would be eligible on what the application reports, and on what
    electronic sources found in its place."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    eligible_as_reported: bool
    eligible_on_data: bool
    # The group decided either way, where a program has several (MSP): eligible for another
    # group is a different decision.
    group_as_reported: str | None = None
    group_on_data: str | None = None
    data_source: EvidenceSource = EvidenceSource.AVS
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="abd.resource_compatibility",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act section 1940; 42 CFR 435.948(a), 435.952(c)",
        url="https://www.ecfr.gov/current/title-42/section-435.952",
    ),
    # 435.952 as it applies to assets (89 FR 22780, effective 2024-06-03), in force under
    # P.L. 119-21 (CIB 11/18/2025, Appendix F).
    effective=date(2024, 6, 3),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={NOT_COMPATIBLE: "The resources reported and the accounts found differ too much"},
)
def resource_compatibility(ctx: RuleContext, facts: CompatibilityFacts) -> Criterion:
    """Reasonable compatibility of resources

    The resources an application reports are checked against the accounts that banks and other
    financial institutions report through the asset verification system. They are reasonably
    compatible when the person would be eligible either way, for the same Medicare Savings
    Program, or ineligible either way: the difference doesn't change the decision. A statement
    that already makes the person ineligible stands. Otherwise documents that prove the resources
    are needed, such as bank statements.
    """
    return _same(ctx, facts, NOT_COMPATIBLE)


def _same(ctx: RuleContext, facts: CompatibilityFacts, reason: str) -> Criterion:
    said = ctx.input("eligible_as_reported", facts.eligible_as_reported, facts.source)
    found = ctx.input("eligible_on_data", facts.eligible_on_data, facts.data_source)
    if facts.group_as_reported is None and facts.group_on_data is None:
        same = ctx.derive("difference_changes_nothing", lambda s, d: not s or d, said, found)
    else:
        # No group is an answer, "none", not a missing fact.
        group = ctx.input("group_as_reported", facts.group_as_reported or NONE, facts.source)
        other = ctx.input("group_on_data", facts.group_on_data or NONE, facts.data_source)
        same = ctx.derive(
            "difference_changes_nothing",
            lambda s, d, g, o: not s or (d and g == o),
            said,
            found,
            group,
            other,
        )
    return ctx.is_true(same, label="The difference doesn't change eligibility", reason_fail=reason)


INCOME_NOT_COMPATIBLE = "ABD-INCOME-NOT-COMPATIBLE"
# What the sources report: wages (state wage data, The Work Number) and SSA's benefits.
COVERED = frozenset({IncomeType.WAGES, IncomeType.SOCIAL_SECURITY, IncomeType.SSI})


class IncomeFoundFor(BaseModel):
    """What the sources found for one person, a month: wages, and SSA's Social Security and SSI
    (0 when they found none)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    wages: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    wage_source: EvidenceSource = EvidenceSource.SWICA
    social_security: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    ssi: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)


class IncomeData(BaseModel):
    """What electronic sources found about each person they were asked about."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    people: list[IncomeFoundFor] = Field(min_length=1)
    benefit_source: EvidenceSource = EvidenceSource.SSA_SVES


@rule(
    id="abd.income_compatibility",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.948(a), 435.952(c)",
        url="https://www.ecfr.gov/current/title-42/section-435.952",
    ),
    effective=date(2014, 1, 1),  # 435.952(c) as published at 77 FR 17144, in force from 2014
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={INCOME_NOT_COMPATIBLE: "The income reported and the income found differ too much"},
)
def income_compatibility(ctx: RuleContext, facts: CompatibilityFacts) -> Criterion:
    """Reasonable compatibility of income

    The wages, Social Security and SSI an application reports are checked against what the
    State's wage data and the Social Security Administration report. They are reasonably
    compatible when the person would be eligible either way, for the same Medicare Savings
    Program, or ineligible either way: the difference doesn't change the decision. A statement
    that already makes the person ineligible stands. Otherwise documents that prove the income
    are needed, such as pay stubs or an award letter.
    """
    return _same(ctx, facts, INCOME_NOT_COMPATIBLE)


class WithData(Protocol):
    """An application's facts: what it reports and what electronic sources found."""

    @property
    def resources(self) -> list[SsiResource]: ...

    @property
    def asset_data(self) -> AssetData | None: ...

    @property
    def income(self) -> list[ReportedIncome]: ...

    @property
    def income_data(self) -> IncomeData | None: ...


def _eligible(decided: Criterion) -> bool:
    """Whether a decision passes, or would once what it waits for is proved as it stands."""
    return decided.outcome is Outcome.PASS or (
        decided.outcome is Outcome.PENDING_VERIFICATION and not decided.would_fail
    )


def _lift(ctx: RuleContext, decided: Criterion) -> None:
    """What ``decided`` concluded, at the top where a determination shows it."""
    for used in decided.inputs:
        if used.source == DERIVED and not used.derived_from:
            ctx.derive(used.name, lambda v=used.value: v)


@dataclass(frozen=True)
class _Comparison[F: BaseModel]:
    """What one comparison needs: the facts without the data (``said``), the same with what was
    found in place of what was reported (``on_data``), and with what was reported taken as
    reasonably compatible (``accepted``)."""

    rule: RuleDef[[CompatibilityFacts]]
    title: str
    said: F
    on_data: F
    accepted: F
    data_source: EvidenceSource
    source: EvidenceSource
    group: str | None = None  # the conclusion naming the group decided, if there are several


def _group(decided: Criterion, name: str | None) -> str | None:
    found = decided.find(name) if name else None
    return None if found is None or found.value is None else str(found.value)


def _compare[F: BaseModel](
    ctx: RuleContext,
    decide: Callable[[F], Criterion],
    label: str,
    c: _Comparison[F],
    applies: bool,
) -> Criterion:
    """Decide on what was reported. When that waits for proof and ``applies``, decide again on
    what was found: the same decision either way accepts what was reported, decided a third
    time on it; otherwise the first decision stands, with the comparison beside it."""
    decided = decide(c.said)
    if decided.outcome is not Outcome.PENDING_VERIFICATION or not applies:
        _lift(ctx, decided)
        return ctx.all_of(label, decided)
    found = decide(c.on_data)
    compatible = ctx.apply(
        c.rule,
        CompatibilityFacts(
            eligible_as_reported=_eligible(decided),
            eligible_on_data=_eligible(found),
            group_as_reported=_group(decided, c.group),
            group_on_data=_group(found, c.group),
            data_source=c.data_source,
            source=c.source,
        ),
    )
    if compatible.outcome is not Outcome.PASS:
        _lift(ctx, decided)
        before = ctx.alongside(f"{c.title}, before proof", compatible)
        return ctx.all_of(label, before, decided)
    again = decide(c.accepted)
    _lift(ctx, again)
    return ctx.all_of(label, compatible, again)


def _compatible[T: BaseModel](items: list[T], unproved: list[T]) -> list[T]:
    return [
        i.model_copy(update={"verification": VerificationStatus.REASONABLY_COMPATIBLE})
        if i in unproved
        else i
        for i in items
    ]


def check_assets[F: BaseModel](
    ctx: RuleContext,
    decide: Callable[[F], Criterion],
    facts: F,
    counted: list[Ref],
    label: str,
    group: str | None = None,
) -> Criterion:
    """Decide ``facts`` with ``decide`` (the application's own rule, applied), comparing its
    resources with what the AVS found when the decision waits for them. ``counted``: the people
    whose resources count; unless the AVS was asked about each, nothing is compared. Only deposit
    accounts reported and not proved are compared, and taken as compatible: the AVS says nothing
    about a house or a car. Accounts found that weren't reported at all change nothing here."""
    held = cast(WithData, facts)
    data = held.asset_data
    assert data is not None  # noqa: S101 (called only with data)
    said = facts.model_copy(update={"asset_data": None})
    unproved = [r for r in held.resources if r.kind in DEPOSITS and r.verification not in ACCEPTED]
    kept = [r for r in held.resources if r.kind not in DEPOSITS]
    found = [
        SsiResource(
            owners=a.owners,
            kind=SsiResourceKind.CHECKING,
            value=a.balance,
            source=data.source,
            verification=VerificationStatus.VERIFIED,
        )
        for a in data.accounts
    ]
    comparison = _Comparison(
        rule=resource_compatibility,
        title="Reasonable compatibility of resources",
        said=said,
        on_data=said.model_copy(update={"resources": kept + found}),
        accepted=said.model_copy(update={"resources": _compatible(held.resources, unproved)}),
        data_source=data.source,
        source=unproved[0].source if unproved else EvidenceSource.SELF_ATTESTED,
        group=group,
    )
    applies = bool(unproved) and set(counted) <= set(data.asked)
    return _compare(ctx, decide, label, comparison, applies)


def check_income[F: BaseModel](
    ctx: RuleContext,
    decide: Callable[[F], Criterion],
    facts: F,
    counted: list[Ref],
    label: str,
    group: str | None = None,
) -> Criterion:
    """Decide ``facts`` with ``decide``, comparing the wages and the Social Security and SSI
    reported with what electronic sources found when the decision waits for them. ``counted``:
    the people whose income counts; unless the sources were asked about each, nothing is
    compared. Other income isn't: the sources say nothing about a pension or support."""
    held = cast(WithData, facts)
    data = held.income_data
    assert data is not None  # noqa: S101 (called only with data)
    said = facts.model_copy(update={"income_data": None})
    asked = {p.person for p in data.people}
    unproved = [
        i
        for i in held.income
        if i.person in asked and i.type in COVERED and i.verification not in ACCEPTED
    ]
    kept = [i for i in held.income if not (i.person in asked and i.type in COVERED)]
    comparison = _Comparison(
        rule=income_compatibility,
        title="Reasonable compatibility of income",
        said=said,
        on_data=said.model_copy(update={"income": kept + _income_found(data)}),
        accepted=said.model_copy(update={"income": _compatible(held.income, unproved)}),
        data_source=data.benefit_source,
        source=unproved[0].source if unproved else EvidenceSource.SELF_ATTESTED,
        group=group,
    )
    applies = bool(unproved) and set(counted) <= asked
    return _compare(ctx, decide, label, comparison, applies)


def _income_found(data: IncomeData) -> list[ReportedIncome]:
    """What the sources found, as monthly income."""
    found: list[ReportedIncome] = []
    for p in data.people:
        for kind, amount, source in (
            (IncomeType.WAGES, p.wages, p.wage_source),
            (IncomeType.SOCIAL_SECURITY, p.social_security, data.benefit_source),
            (IncomeType.SSI, p.ssi, data.benefit_source),
        ):
            if amount:
                found.append(
                    ReportedIncome(
                        person=p.person,
                        type=kind,
                        amount=amount,
                        frequency=Frequency.MONTHLY,
                        source=source,
                        verification=VerificationStatus.VERIFIED,
                    )
                )
    return found
