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
from datetime import date
from decimal import Decimal
from typing import Protocol, cast

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import (
    ACCEPTED,
    DERIVED,
    Criterion,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    rule,
)
from app.rules.programs.abd.resources import SsiResource, SsiResourceKind
from app.rules.programs.magi.household import Ref

NOT_COMPATIBLE = "ABD-RESOURCES-NOT-COMPATIBLE"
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


class ResourceCompatibilityFacts(BaseModel):
    """Whether the person would be eligible on the resources as reported, and on the accounts
    the AVS found in place of the deposit accounts reported."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    eligible_as_reported: bool
    eligible_on_data: bool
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
def resource_compatibility(ctx: RuleContext, facts: ResourceCompatibilityFacts) -> Criterion:
    """Reasonable compatibility of resources

    The resources an application reports are checked against the accounts that banks and other
    financial institutions report through the asset verification system. They are reasonably
    compatible when the person would be eligible either way, or ineligible either way: the
    difference doesn't change the decision. A statement that already makes the person ineligible
    stands. Otherwise documents that prove the resources are needed, such as bank statements.
    """
    said = ctx.input("eligible_as_reported", facts.eligible_as_reported, facts.source)
    found = ctx.input("eligible_on_data", facts.eligible_on_data, facts.data_source)
    same = ctx.derive("difference_changes_nothing", lambda s, d: not s or d, said, found)
    return ctx.is_true(
        same, label="The difference doesn't change eligibility", reason_fail=NOT_COMPATIBLE
    )


class WithResources(Protocol):
    """An application's facts: its resources and what the AVS found."""

    @property
    def resources(self) -> list[SsiResource]: ...

    @property
    def asset_data(self) -> AssetData | None: ...


def _eligible(decided: Criterion) -> bool:
    """Whether a decision passes, or would once what it waits for is proved as it stands."""
    return decided.outcome is Outcome.PASS or (
        decided.outcome is Outcome.PENDING_VERIFICATION and not decided.would_fail
    )


def _on_data(resources: list[SsiResource], data: AssetData) -> list[SsiResource]:
    """The resources with the accounts found in place of the deposit accounts reported."""
    kept = [r for r in resources if r.kind not in DEPOSITS]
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
    return kept + found


def _lift(ctx: RuleContext, decided: Criterion) -> None:
    """What ``decided`` concluded, at the top where a determination shows it."""
    for used in decided.inputs:
        if used.source == DERIVED and not used.derived_from:
            ctx.derive(used.name, lambda v=used.value: v)


def check_assets[F: BaseModel](
    ctx: RuleContext,
    decide: Callable[[F], Criterion],
    facts: F,
    counted: list[Ref],
    label: str,
) -> Criterion:
    """Decide ``facts`` with ``decide`` (the application's own rule, applied), comparing its
    resources with what the AVS found when the decision waits for them. ``counted``: the people
    whose resources count; unless the AVS was asked about each, nothing is compared. Only deposit
    accounts reported and not proved are compared, and taken as compatible: the AVS says nothing
    about a house or a car. Accounts found that weren't reported at all change nothing here."""
    held = cast(WithResources, facts)
    data = held.asset_data
    assert data is not None  # noqa: S101 (called only with data)
    said = facts.model_copy(update={"asset_data": None})
    decided = decide(said)
    unproved = [r for r in held.resources if r.kind in DEPOSITS and r.verification not in ACCEPTED]
    if (
        decided.outcome is not Outcome.PENDING_VERIFICATION
        or not unproved
        or not set(counted) <= set(data.asked)
    ):
        _lift(ctx, decided)
        return ctx.all_of(label, decided)
    on_data = decide(said.model_copy(update={"resources": _on_data(held.resources, data)}))
    compatible = ctx.apply(
        resource_compatibility,
        ResourceCompatibilityFacts(
            eligible_as_reported=_eligible(decided),
            eligible_on_data=_eligible(on_data),
            data_source=data.source,
            source=unproved[0].source,
        ),
    )
    if compatible.outcome is not Outcome.PASS:
        _lift(ctx, decided)
        before = ctx.alongside("Reasonable compatibility of resources, before proof", compatible)
        return ctx.all_of(label, before, decided)
    taken = [
        r.model_copy(update={"verification": VerificationStatus.REASONABLY_COMPATIBLE})
        if r in unproved
        else r
        for r in held.resources
    ]
    again = decide(said.model_copy(update={"resources": taken}))
    _lift(ctx, again)
    return ctx.all_of(label, compatible, again)
