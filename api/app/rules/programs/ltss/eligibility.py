"""Eligibility for Medicaid long-term services and supports by the SSI method (#231):
210-RICR-50-00-1 sections 1.7 to 1.9.

Two rules. ``ltss.otherwise_eligible`` decides one month on everything but transfers of assets:
- **Need:** a level of care, found by the State's assessment, that fits the setting sought
  (section 1.8(A)(3)(b)). The assessment establishes the need of section 1.7(A)(2)(a)(3).
  - Nursing facility care, and home and community based services in its place, need the "high"
    or "highest" level (section 1.9(A)(2)(b)(4)).
  - An intermediate care facility needs the ICF/IID level.
  - A long-term hospital needs the hospital level.
- **SSI recipients:** their income and resources are not looked at again (section
  1.9(A)(1)(b), (c)).
- **Everyone else:** `ltss.income` and the LTSS resource test (`abd.countable_resources`,
  `standard: ltss`, with the community spouse's allowance).
- **MAGI first:** a new applicant under 65 without Medicare is first checked for the MAGI adult
  group (section 1.9(A)(2)(c)(1)), which has no resource test. That group is decided by
  ``magi.application``: its decision for the month is an input here. Without one, failing the SSI
  method leaves such a person undecided, never denied; when it found them outside the adult
  group, the SSI method decides. A month before the month of application is always decided by
  the SSI method, since the MAGI groups have no retroactive coverage (section 1.9(A)(2)(d)).

``ltss.application`` takes the application as reported and decides a month given the
application date: the month of application and later, or, if the applicant asked for it, up to
``ltss.retroactive_months`` before it. Then transfers of assets: the penalty period
(`ltss.transfer_penalty`) starts on the first day of the earliest month, from the first month
asked for, that passes ``ltss.otherwise_eligible``. A month passes the transfer test when the
penalty has ended by its last day. For a month covered, the patient share
(``ltss.patient_share``, ``share_facts``) is shown beside the decision, never changing it. In the
MAGI adult group it is nothing, since the post-eligibility treatment of income doesn't apply
(section 1.9(A)(2)(b)(1)). It is left open while that group isn't decided, and while the answers
it needs are missing.

When both spouses seek long-term services and supports, together or apart, neither is the spouse at
home (210-RICR-50-00-8 section 8.4(A)(13); 50-00-6 section 6.5.2(A)): each is a unit of one, with
no deeming (40-00-3 section 3.5.3(A)(3)) and no allowance for the other. Each one's own resources
count against the limit for one person, and half of what the two own together: SSI presumes that an
account of two people who both apply belongs to them in equal shares (20 CFR 416.1208(c)(3)), and
Rhode Island may not be stricter (42 CFR 435.601(b)), so its presumption that all of a joint
account is the applicant's (40-00-3 section 3.6.5(A)(2)(b)) isn't used between them. A penalty for
assets either gave away is divided between them from the month the other became eligible (50-00-6
section 6.6.1(E)(2); 1917(c)(4)).
"""

import calendar
import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import DERIVED, Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, SsiIncomeItem
from app.rules.programs.abd.period import period_end
from app.rules.programs.abd.reported import income_problem, month_income, receives_ssi
from app.rules.programs.abd.resources import (
    ResourceStandard,
    SsiResource,
    SsiResourceFacts,
    countable_resources,
)
from app.rules.programs.abd.verification import AssetData, IncomeData, check_assets, check_income
from app.rules.programs.ltss.income import LtssIncomeFacts, ltss_income
from app.rules.programs.ltss.patient_share import PatientShareFacts, patient_share
from app.rules.programs.ltss.share_facts import ShareFacts, open_because, share_input
from app.rules.programs.ltss.transfers import (
    CareSetting,
    Transfer,
    TransferFacts,
    plus_months,
    transfer_penalty,
)
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.immigration import StatusFacts
from app.rules.programs.magi.retroactive import months_before
from app.rules.programs.medicaid.death import DeathFacts, living
from app.rules.programs.medicaid.renewal import RenewalFacts, renewing, without_renewal
from app.rules.programs.medicaid.status import having_status
from app.rules.programs.snap.reported import ReportedIncome

RICR = "https://rules.sos.ri.gov/regulations/part/210-50-00-1"
NO_LEVEL = "LTSS-NO-LEVEL-OF-CARE"
NOT_THIS_MONTH = "LTSS-NOT-THIS-MONTH"
IN_PENALTY = "LTSS-IN-PENALTY"
MAGI_RULE = "magi.application"
AGE = 65
ZERO = Decimal(0)


class LevelOfCare(StrEnum):
    """The level of care the State's assessment found (210-RICR-50-00-1 sections 1.4, 1.8)."""

    HIGHEST = "highest"  # nursing facility level
    HIGH = "high"  # nursing facility level
    PREVENTIVE = "preventive"  # preventive services only, not an institutional level
    ICF_IID = "icf_iid"  # intermediate care facility, found by BHDDH
    LONG_TERM_HOSPITAL = "long_term_hospital"


FITS = {
    CareSetting.NURSING_FACILITY: {LevelOfCare.HIGHEST, LevelOfCare.HIGH},
    CareSetting.HOME_AND_COMMUNITY: {LevelOfCare.HIGHEST, LevelOfCare.HIGH},
    CareSetting.ICF_IDD: {LevelOfCare.ICF_IID},
    CareSetting.LONG_TERM_HOSPITAL: {LevelOfCare.LONG_TERM_HOSPITAL},
}


class LtssFacts(BaseModel):
    """One applicant for long-term services and supports, in a month. ``level_of_care``: what
    the State's assessment found, if it has, and ``level_verification`` whether the record of it
    is verified. ``age`` on the last day of the month; ``medicare``: enrolled in Part A or B.
    ``income`` is the applicant's own, and ``resources`` the couple's when there is a community
    spouse. ``medical_expenses``: allowable medical expenses in the month, for a spend-down, or
    ``None`` while nobody has said.
    ``magi_adult_group``: whether the applicant's MAGI decision for the month (the determination
    ``magi_determination``) placed them in the adult group, or ``None`` without one; with
    ``magi_proved`` false when that decision is still pending verification.
    ``before_application``: the month is before the month of application."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    setting: CareSetting
    level_of_care: LevelOfCare | None = None
    level_verification: VerificationStatus | None = None
    age: int | None = Field(default=None, ge=0, le=130)
    medicare: bool | None = None
    receives_ssi: bool | None = None
    income: SsiIncomeFacts
    medical_expenses: Decimal | None = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    resources: SsiResourceFacts
    magi_adult_group: bool | None = None
    magi_determination: uuid.UUID | None = None
    magi_proved: bool = True
    before_application: bool = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _one_applicant(self) -> Self:
        if self.income.people != [self.applicant] or self.resources.people != [self.applicant]:
            raise ValueError("the applicant is the one person whose income and resources count")
        if self.resources.standard is not ResourceStandard.LTSS:
            raise ValueError("long-term services and supports use the LTSS resource standard")
        return self


@rule(
    id="ltss.otherwise_eligible",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(a)(10)(A)(ii)(V), 1924; 42 CFR 435.236, 435.603(j); "
        "210-RICR-50-00-1 sections 1.7(A)(2), 1.8(A)(3), 1.9(A)(1) to (3)",
        url=RICR,
    ),
    effective=date(2026, 1, 1),  # as ltss.income
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={NO_LEVEL: "The level of care found is not the one this care needs"},
)
def otherwise_eligible(ctx: RuleContext, facts: LtssFacts) -> Criterion:
    """Long-term services and supports, transfers of assets aside

    The State's assessment has to find the level of care the setting needs: high or highest for
    a nursing facility or for care at home in its place, the ICF/IID level for an intermediate
    care facility, the hospital level for a long-term hospital. Someone receiving SSI qualifies
    on that alone. Anyone else also has to meet the income and resource tests for long-term
    care. A new applicant under 65 without Medicare is first considered for the MAGI adult
    group, which has no resource test, as decided on their MAGI application: until that is
    decided, failing these tests leaves them undecided. A month before the month of application
    is decided by these tests alone, since the MAGI groups don't cover earlier months.
    """
    source = facts.source
    verification = facts.level_verification
    level = ctx.input(
        "level_of_care",
        facts.level_of_care,
        source,
        verification=verification,
        verify=verification is not None,
    )
    fits = ctx.derive("level_fits_setting", lambda found: found in FITS[facts.setting], level)
    need = ctx.is_true(fits, label="The level of care the setting needs", reason_fail=NO_LEVEL)
    ssi = ctx.input("receives_ssi", facts.receives_ssi, source)
    on_ssi = ctx.is_true(ssi, label="Receives SSI")
    if on_ssi.outcome is Outcome.PASS:
        return ctx.all_of("Long-term services and supports", need, on_ssi)
    income = ctx.apply(
        ltss_income,
        LtssIncomeFacts(
            setting=facts.setting,
            income=facts.income,
            medical_expenses=facts.medical_expenses,
            source=source,
        ),
    )
    resources = ctx.apply(countable_resources, facts.resources)
    ssi_method = ctx.all_of("Income and resources by the SSI method", income, resources)
    age = ctx.input("age", facts.age, source)
    medicare = ctx.input("medicare", facts.medicare, source)
    # 65 or older, Medicare, or a month before the application settles it whatever the rest is.
    if facts.before_application:
        earlier = ctx.input("month_before_application", True, DERIVED)
        magi_first = ctx.derive("magi_adult_group_first", lambda _: False, earlier)
    elif age.value is not None and age.value >= AGE:
        magi_first = ctx.derive("magi_adult_group_first", lambda _: False, age)
    elif medicare.value is True:
        magi_first = ctx.derive("magi_adult_group_first", lambda _: False, medicare)
    else:
        magi_first = ctx.derive(
            "magi_adult_group_first", lambda a, m: a < AGE and not m, age, medicare
        )
    if magi_first.value is False:
        return ctx.all_of("Long-term services and supports", need, ssi_method)
    if facts.magi_adult_group is None:
        # No MAGI decision for the month: open, so a failure here denies nobody.
        magi = ctx.input("magi_adult_group", None, "not decided by these rules")
    else:
        magi = ctx.input(
            "magi_adult_group",
            facts.magi_adult_group,
            MAGI_RULE,
            verification=None if facts.magi_proved else VerificationStatus.PENDING,
            verify=not facts.magi_proved,
            fact_id=facts.magi_determination,
        )
    return ctx.all_of(
        "Long-term services and supports",
        need,
        ctx.any_of(
            "By the SSI method, or the MAGI adult group first",
            ssi_method,
            ctx.all_of(
                "The MAGI adult group",
                ctx.is_true(magi_first, label="Under 65 without Medicare"),
                ctx.is_true(magi, label="Eligible for the MAGI adult group"),
            ),
        ),
    )


class MagiDecided(BaseModel):
    """The applicant's MAGI decision for a month: whether it placed them in the adult group, and
    whether that is ``proved`` or still pending verification."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    month: date
    adult_group: bool
    proved: bool = True
    determination_id: uuid.UUID


class LtssApplicationFacts(BaseModel):
    """An application for long-term services and supports as reported, decided for a month.
    ``community_spouse``: the applicant's spouse, who isn't applying, whose resources count
    with the applicant's. ``retroactive_from``: the first month before the month of application
    that the applicant asks to cover, if any. ``transfers``: assets the applicant or their spouse
    gave away or sold. ``born``: the applicant's birth date, for their age in each month.
    ``share``: what the patient share needs, if the application answered it, and
    ``spouse_income`` the community spouse's income, for it. ``magi``: the applicant's MAGI
    decisions, at most one a month. ``spouse_applying``: a spouse who seeks long-term care too, and
    so is no community spouse, and ``spouse_eligible_from`` the first month they were found
    eligible but for a penalty. ``medical_expenses`` and ``transfers`` are ``None`` while nobody
    has said: never taken for none."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    community_spouse: Ref | None = None
    spouse_applying: Ref | None = None
    spouse_eligible_from: date | None = None
    setting: CareSetting
    level_of_care: LevelOfCare | None = None
    level_verification: VerificationStatus | None = None
    born: date | None = None
    medicare: bool | None = None
    income: list[ReportedIncome] = Field(default_factory=list)
    medical_expenses: Decimal | None = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    resources: list[SsiResource] = Field(default_factory=list)
    transfers: list[Transfer] | None = Field(default_factory=list)
    retroactive_from: date | None = None
    share: ShareFacts | None = None
    spouse_income: list[ReportedIncome] = Field(default_factory=list)
    magi: list[MagiDecided] = Field(default_factory=list)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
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
        if self.community_spouse == self.applicant:
            raise ValueError("the community spouse isn't the applicant")
        if self.spouse_applying is not None and (
            self.community_spouse is not None or self.spouse_applying == self.applicant
        ):
            raise ValueError("a spouse who applies too is someone else, and no community spouse")
        if problem := income_problem(self.income, {self.applicant}):
            raise ValueError(problem)
        spouse = {self.community_spouse} if self.community_spouse else set()
        if self.spouse_income and (problem := income_problem(self.spouse_income, spouse)):
            raise ValueError(f"the community spouse's income: {problem}")
        if self.retroactive_from is not None and self.retroactive_from.day != 1:
            raise ValueError("retroactive_from is the first day of a month")
        months = [m.month for m in self.magi]
        if any(m.day != 1 for m in months) or len(set(months)) != len(months):
            raise ValueError("a MAGI decision is for a month, and one a month")
        return self


def _last_day(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def age_at_end(born: date | None, month: date) -> int | None:
    """Age on the last day of the month."""
    if born is None:
        return None
    last = _last_day(month)
    return last.year - born.year - ((last.month, last.day) < (born.month, born.day))


def _own_resources(facts: LtssApplicationFacts) -> list[SsiResource]:
    """What counts for the applicant. When their spouse applies too, only what is the
    applicant's: all of what they own alone, and half of what the two own together."""
    spouse = facts.spouse_applying
    if spouse is None:
        return facts.resources
    own = []
    for r in facts.resources:
        if facts.applicant not in r.owners:
            continue
        if spouse in r.owners:
            half = (Decimal(1) if r.share is None else r.share) / 2
            r = r.model_copy(
                update={
                    "owners": [facts.applicant],
                    "other_owners": r.other_owners + 1,
                    "share": half,
                }
            )
        own.append(r)
    return own


def _month_facts(
    facts: LtssApplicationFacts, income: SsiIncomeFacts, month: date, applied: date
) -> LtssFacts:
    magi = next((m for m in facts.magi if m.month == month), None)
    return LtssFacts(
        applicant=facts.applicant,
        setting=facts.setting,
        level_of_care=facts.level_of_care,
        level_verification=facts.level_verification,
        age=age_at_end(facts.born, month),
        medicare=facts.medicare,
        receives_ssi=receives_ssi(facts.income, facts.applicant),
        income=income,
        medical_expenses=facts.medical_expenses,
        resources=SsiResourceFacts(
            people=[facts.applicant],
            standard=ResourceStandard.LTSS,
            resources=_own_resources(facts),
            community_spouse=facts.community_spouse,
        ),
        magi_adult_group=magi.adult_group if magi else None,
        magi_determination=magi.determination_id if magi else None,
        magi_proved=magi.proved if magi else True,
        before_application=month < applied,
        source=facts.source,
    )


CONCLUSIONS = ("countable_income", "penalty_end")
LTSS_LABEL = "Long-term services and supports for the month"
MEDICAL_OPEN = "the medical expenses a month, which nobody has said yet"
MAGI_OPEN = "the MAGI adult group, which has no patient share, isn't decided yet"


def _share(
    ctx: RuleContext,
    facts: LtssApplicationFacts,
    share: ShareFacts,
    this: Criterion,
    income: list[SsiIncomeItem],
    month: date,
) -> Criterion:
    """The patient share for the month of service, with what earlier months since the month
    of application carry forward of medical expenses."""
    first = this.find("magi_adult_group_first")
    if first is not None and first.value is not False:
        magi = this.find("magi_adult_group")
        if first.value is True and magi is not None and magi.value is True:
            # Section 1.9(A)(2)(b)(1): the post-eligibility treatment of income doesn't apply.
            none = ctx.derive("patient_share", lambda: ZERO)
            return ctx.establish("No patient share in the MAGI adult group", none)
        if magi is None or magi.value is not False:
            return ctx.establish("Patient share", ctx.input("patient_share", None, MAGI_OPEN))
    if (why := open_because(share, facts.setting)) is not None:
        return ctx.establish("Patient share", ctx.input("patient_share", None, why))
    medical = facts.medical_expenses
    if medical is None:
        return ctx.establish("Patient share", ctx.input("patient_share", None, MEDICAL_OPEN))
    spouse: list[SsiIncomeItem] | None = None
    if facts.community_spouse is not None:
        _, spouse = month_income(ctx, facts.spouse_income, "spouse_income")

    def facts_for(day: date, carried: Decimal) -> PatientShareFacts:
        return share_input(
            share,
            setting=facts.setting,
            month=day,
            application_date=ctx.on,
            age=age_at_end(facts.born, day),
            income=income,
            spouse_income=spouse,
            medical_expenses=medical,
            carried=carried,
        )

    earlier: list[Criterion] = []
    carried = ZERO
    day = ctx.on.replace(day=1)
    while day < month:
        earlier.append(ctx.apply_in_month(day, patient_share, facts_for(day, carried)))
        forward = earlier[-1].find("medical_expenses_carried_forward")
        carried = forward.value if forward is not None else ZERO
        day = plus_months(day, 1)
    this_month = ctx.apply(patient_share, facts_for(month, carried))
    # What was worked out, at the top where a determination shows it.
    for name in ("patient_share", "medical_expenses_carried_forward"):
        if (found := this_month.find(name)) is not None:
            ctx.derive(name, lambda v=found.value: v)
    if not earlier:
        return this_month
    return ctx.all_of(
        "Patient share",
        this_month,
        ctx.alongside("Medical expenses carried forward from earlier months", *earlier),
    )


@rule(
    id="ltss.application",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(a)(34), 1917(c); 20 CFR 416.1111(a), 416.1123(a); "
        "42 CFR 435.915; 210-RICR-50-00-1 sections 1.9(A)(1)(d), (2)(d), (3)(d); "
        "210-RICR-50-00-6 section 6.6.1",
        url=RICR,
    ),
    # Every month it can reach back to falls under ltss.otherwise_eligible (from 2026-01-01).
    effective=date(2026, 6, 19),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={
        NOT_THIS_MONTH: "A month before the application that wasn't asked for or is out of reach",
        IN_PENALTY: "The month is in the penalty period for transferred assets",
    },
)
def ltss_application(ctx: RuleContext, facts: LtssApplicationFacts) -> Criterion:
    """Application for long-term services and supports

    Turns each income the application reports into a month's income by the SSI method, as for
    other Medicaid for elders and adults with disabilities, then decides the month given when the
    person applied. Coverage can start in the month of application, or up to three months before
    it (two for applications from January 2027) when the person asks for those months. If the
    person or their spouse gave assets away in the five years before applying, long-term care
    isn't paid until the penalty period ends. It starts in the first month, from the earliest
    asked for, in which the person qualifies otherwise. For a month that is covered, when the
    application answered what it needs, the patient share is shown beside the decision without
    changing it, with any medical expenses carried forward since the month of application.
    Resources reported are compared with what an asset verification system found, if it was
    asked (``abd.resource_compatibility``). When both spouses apply, each one is decided alone, on
    their own income, what they own and half of what the two own together.

    A month that renews a period, which what is on record leaves undecided, asks for a renewal
    form (``medicaid.renewal_response``).

    The person also has to be a citizen, a national or a non-citizen with an eligible status
    (``magi.immigration_status``). They are covered while they have time to prove it, and a
    citizen on Medicare, SSI or disability benefits never has to.

    Nobody is eligible for a month after a confirmed death (``medicaid.alive``).
    """
    renewal = (facts.renewal or {}).get(facts.applicant)
    death = (facts.death or {}).get(facts.applicant)
    decided = having_status(ctx, LTSS_LABEL, _ltss(ctx, facts), facts.immigration, facts.applicant)
    return living(ctx, LTSS_LABEL, renewing(ctx, LTSS_LABEL, decided, renewal), death)


def _ltss(ctx: RuleContext, facts: LtssApplicationFacts) -> Criterion:
    if facts.income_data is not None:
        # Only the applicant's income decides; the spouse's is for the patient share.
        return check_income(
            ctx,
            without_renewal(ctx, ltss_application),
            facts,
            [facts.applicant],
            LTSS_LABEL,
        )
    if facts.asset_data is not None:
        counted = [facts.applicant, *([facts.community_spouse] if facts.community_spouse else [])]
        return check_assets(
            ctx,
            without_renewal(ctx, ltss_application),
            facts,
            counted,
            LTSS_LABEL,
        )
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    used, items = month_income(ctx, facts.income)
    income = SsiIncomeFacts(people=[facts.applicant], income=items)
    steps: list[Criterion] = []
    if used:
        steps.append(ctx.establish("A month's income", *used))
    if facts.spouse_applying is not None:
        both = ctx.input("spouse_also_applying", True, facts.source)
        steps.append(ctx.establish("Both spouses apply, and each is decided alone", both))
    applied = ctx.on.replace(day=1)
    first = applied
    back = months_before(month, ctx.on)
    if back > 0 or facts.retroactive_from is not None:
        reach = int(ctx.parameter("ltss.retroactive_months").number())
        earliest = plus_months(applied, -reach)
        asked = facts.retroactive_from
        first = max(asked, earliest) if asked is not None and asked < applied else applied
    if back > 0:
        before = ctx.input("months_before_application", back, DERIVED)
        steps.append(
            ctx.compare(
                before,
                "<=",
                months_before(first, ctx.on),
                label="A month before the application that was asked for, within reach",
                reason_fail=NOT_THIS_MONTH,
            )
        )
        if steps[-1].outcome is Outcome.FAIL:
            return ctx.all_of(LTSS_LABEL, *steps)
    this = ctx.apply(otherwise_eligible, _month_facts(facts, income, month, applied))
    steps.append(this)
    if facts.transfers is None:
        unsaid = ctx.input("assets_given_away", None, facts.source)
        steps.append(ctx.establish("Transfers of assets", unsaid))
    elif facts.transfers:
        start = None
        day = first
        while day <= month:
            decided = (
                this
                if day == month
                else ctx.apply_in_month(
                    day, otherwise_eligible, _month_facts(facts, income, day, applied)
                )
            )
            if decided.outcome in (Outcome.PASS, Outcome.PENDING_VERIFICATION):
                start = day
                break
            if decided.outcome is Outcome.UNKNOWN:
                break
            day = plus_months(day, 1)
        penalty = ctx.apply(
            transfer_penalty,
            TransferFacts(
                setting=facts.setting,
                transfers=facts.transfers,
                otherwise_eligible_from=start,
                spouse_eligible_from=facts.spouse_eligible_from,
                source=facts.source,
            ),
        )
        end = penalty.find("penalty_end")
        if end is None:
            steps.append(penalty)
        else:
            steps.append(
                ctx.any_of(
                    "Transfers of assets",
                    penalty,
                    ctx.compare(
                        end,
                        "<=",
                        _last_day(month),
                        label="The penalty period ended by the end of the month",
                    ),
                    reason_fail=IN_PENALTY,
                )
            )
            # A penalty that is over says nothing about a reason nobody has proved yet.
            steps.extend(
                step
                for step in penalty.walk()
                if step.outcome is Outcome.PENDING_VERIFICATION and not step.children
            )
    decided = ctx.all_of(LTSS_LABEL, *steps)
    paid = decided.outcome in (Outcome.PASS, Outcome.PENDING_VERIFICATION)
    if facts.share is not None and paid:
        share = _share(ctx, facts, facts.share, this, items, month)
        steps.append(ctx.alongside("Patient share, beside the decision", share))
    # What was concluded, at the top where a determination shows it.
    for name in CONCLUSIONS:
        found = next((f for step in steps if (f := step.find(name)) is not None), None)
        if found is not None:
            ctx.derive(name, lambda v=found.value: v)
    period_end(ctx, "ltss.renewal_months")
    return ctx.all_of(LTSS_LABEL, *steps)
