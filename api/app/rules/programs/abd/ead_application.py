"""An application for Medicaid for elders and adults with disabilities as reported (#231): each
income made a month's income by the SSI method (``app.rules.programs.abd.reported``), then
decided by ``abd.ead_month``."""

from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.status import DisabilitySource
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.ead import RICR, EadFacts, ead_month
from app.rules.programs.abd.income import SsiIncomeFacts, SsiPersonFacts
from app.rules.programs.abd.period import period_end
from app.rules.programs.abd.reported import application_problem, month_income, receives_ssi
from app.rules.programs.abd.resources import SsiResource
from app.rules.programs.abd.verification import AssetData, IncomeData, check_assets, check_income
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.immigration import StatusFacts
from app.rules.programs.medicaid.death import DeathFacts, living
from app.rules.programs.medicaid.renewal import RenewalFacts, renewing, without_renewal
from app.rules.programs.medicaid.status import having_status
from app.rules.programs.snap.reported import ReportedIncome

CONCLUSIONS = ("countable_income", "ead_income_limit", "months_before_application")
LABEL = "Elders and adults with disabilities application"


class EadPerson(BaseModel):
    """Someone applying, or the spouse at home whose income and resources are deemed. ``age`` is
    on the last day of the month decided. ``blind`` and ``disabled``: who found it, if anyone
    did, and whether the record of that is verified."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    age: int | None = Field(default=None, ge=0, le=130)
    blind: DisabilitySource | None = None
    blind_verification: VerificationStatus | None = None
    disabled: DisabilitySource | None = None
    disabled_verification: VerificationStatus | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class EadApplicationFacts(BaseModel):
    """``applicant``: who is decided, one of ``applying`` (both spouses may apply).
    ``spouse_at_home``: the applicant's spouse, living with them, who isn't applying."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    applying: list[Ref] = Field(min_length=1, max_length=2)
    spouse_at_home: Ref | None = None
    people: list[EadPerson] = Field(min_length=1, max_length=2)
    income: list[ReportedIncome] = Field(default_factory=list)
    resources: list[SsiResource] = Field(default_factory=list)
    # What an asset verification system found (#43): see abd.resource_compatibility.
    asset_data: AssetData | None = None
    # What wage data and SSA found (#43): see abd.income_compatibility.
    income_data: IncomeData | None = None
    # The renewal of each person whose month renews a period (#45): see medicaid.renewal_response.
    renewal: dict[Ref, RenewalFacts] | None = None
    # Each applying person's citizenship or immigration status (#43): see medicaid.status. None:
    # decided before it was read, and it decides nothing.
    immigration: dict[Ref, StatusFacts] | None = None
    # A person's death on record (#52): see medicaid.alive. None, or nobody in it: decides nothing.
    death: dict[Ref, DeathFacts] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if problem := application_problem(
            self.applicant,
            self.applying,
            self.spouse_at_home,
            [p.person for p in self.people],
            self.income,
        ):
            raise ValueError(problem)
        return self


@rule(
    id="abd.ead_application",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="20 CFR 416.1111(a), 416.1123(a); R.I. Gen. Laws section 40-8.5-1; "
        "210-RICR-40-05-1 section 1.6.2; 210-RICR-40-05-3 section 3.2(A)",
        url=RICR,
    ),
    effective=date(2026, 6, 19),  # as abd.ead_month
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={},
)
def ead_application(ctx: RuleContext, facts: EadApplicationFacts) -> Criterion:
    """Application for Medicaid for elders and adults with disabilities

    Turns each income the application reports into a month's income by the SSI method, then
    decides whether the person qualifies for Medicaid as an elder or adult with a disability in
    the month, given when they applied. Income counts in the month it is received. Without the
    pay dates, a month is taken to have the fewest payments it can: four weekly payments, two
    biweekly or semimonthly ones. A payment that comes every quarter, half year or year is spread
    over the months between. Business expenses are taken off self-employment income. Resources
    reported are compared with what an asset verification system found, if it was asked
    (``abd.resource_compatibility``).

    A month that renews a period, which what is on record leaves undecided, asks for a renewal
    form (``medicaid.renewal_response``).

    The person also has to be a citizen, a national or a non-citizen with an eligible status
    (``magi.immigration_status``). They are covered while they have time to prove it, and a
    citizen on Medicare, SSI or disability benefits never has to.

    Nobody is eligible for a month after a confirmed death (``medicaid.alive``).
    """
    renewal = (facts.renewal or {}).get(facts.applicant)
    death = (facts.death or {}).get(facts.applicant)
    decided = having_status(ctx, LABEL, _ead(ctx, facts), facts.immigration, facts.applicant)
    return living(ctx, LABEL, renewing(ctx, LABEL, decided, renewal), death)


def _ead(ctx: RuleContext, facts: EadApplicationFacts) -> Criterion:
    counted = [*facts.applying, *([facts.spouse_at_home] if facts.spouse_at_home else [])]
    if facts.income_data is not None:
        return check_income(
            ctx,
            without_renewal(ctx, ead_application),
            facts,
            counted,
            LABEL,
        )
    if facts.asset_data is not None:
        return check_assets(
            ctx,
            without_renewal(ctx, ead_application),
            facts,
            counted,
            LABEL,
        )
    used, items = month_income(ctx, facts.income)
    who = next(p for p in facts.people if p.person == facts.applicant)
    decided = ctx.apply(
        ead_month,
        EadFacts(
            applicant=facts.applicant,
            income=SsiIncomeFacts(
                people=facts.applying,
                income=items,
                person_facts=[
                    SsiPersonFacts(
                        person=p.person,
                        age=p.age,
                        blind=p.blind is not None,
                        disabled=p.disabled is not None,
                    )
                    for p in facts.people
                    if p.person in facts.applying
                ],
                ineligible_spouse=facts.spouse_at_home,
            ),
            resources=facts.resources,
            age=who.age,
            blind=who.blind,
            blind_verification=who.blind_verification,
            disabled=who.disabled,
            disabled_verification=who.disabled_verification,
            receives_ssi=receives_ssi(facts.income, facts.applicant),
            source=who.source,
        ),
    )
    # What was concluded, at the top where a determination shows it.
    for name in CONCLUSIONS:
        if (found := decided.find(name)) is not None:
            ctx.derive(name, lambda v=found.value: v)
    period_end(ctx, "abd.renewal_months")
    if not used:
        return ctx.all_of(LABEL, decided)
    return ctx.all_of(
        LABEL,
        ctx.establish("A month's income", *used),
        decided,
    )
