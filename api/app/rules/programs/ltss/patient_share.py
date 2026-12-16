"""The patient share: post-eligibility treatment of income (Social Security Act 1902(q), 1924(d);
42 CFR 435.725, 435.726; 210-RICR-50-00-8).

Once someone is eligible for long-term services and supports, their gross income, less what
federal law excludes, pays toward the cost of their care after these are kept, in this order
(8.5(C)):

1. **Personal needs:** $75 in a health institution, or a veteran's improved pension of up to
   $90 in its place (8.6(A)(1)), and in one: $85 and half of net earnings from therapeutic
   employment, up to $400 (8.6(A)(2)(a)). Everywhere: court-approved guardianship expenses and
   legal fees up to $125 each a month, a guardian ad litem's fee up to $250 in the month paid,
   legal fees to obtain income up to a third of the settlement, and taxes and other obligations
   a court or taxing authority orders paid (8.6(A)(2)(b)).
   At home, a maintenance allowance of 300% of the SSI rate, and the State's own personal needs
   allowance when income is at or below that (8.6(B)(1), (2)); an increase found at a hearing,
   up to the minimum monthly maintenance needs allowance (8.6(B)(5)(b)); in the I/DD programs,
   earnings up to 300% of the SSI rate besides (8.6(B)(4)). In assisted living, the SSI rate
   plus $332, the $120 personal needs allowance included; above 300% of the SSI rate, 300% of
   it, 85% of that in a double room (8.6(B)(3)).
2. **Community spouse:** the minimum monthly maintenance needs allowance plus shelter costs
   above the housing standard, at most the maximum allowance (unless a court or a hearing
   orders more), less the spouse's own gross income (8.6(C)(1); 1924(d)(2)-(5)). The utility
   standard is the SNAP standard utility allowance, when the spouse pays for utilities.
3. **Family:** with a community spouse, a third of the minimum allowance less the member's
   income, for each family member. 8.6(D)(1) takes a third of the allowance less the member's
   whole income; 1924(d)(1)(C) requires at least a third of the difference, which is never less
   and is used. Without one, the medically needy income limit for the family less its income
   (8.6(D)(2)). 8.6(D) also counts family allowances toward the maximum allowance; the Act
   sets no such limit on them, and none is applied, which favors the person.
4. **Health coverage:** premiums, deductibles and co-payments no one else pays (8.7(A)(1)).
5. **Medical expenses** the person incurred and still owes, already found allowable (8.7(A)(2)),
   with what earlier months couldn't absorb; what this month can't is carried forward
   (8.7(A)(6)).
6. **Home:** for a single person in an institution, likely to return within six months, with no
   one left at home, the costs of keeping it, up to the poverty guideline for one, for six
   months (8.8(A)).

Children under 19 and people working with SSI 1619(b) status pay no share (8.3).

**When it is owed** (8.9(A)(1)): never for months before the month of application (the
retroactive period); at home, not until the month after eligibility is determined; in an
institution, from the month of admission. A month of care cut short by admission, discharge,
death or a move home is prorated by its days of care: the regulation says only that it is
"adjusted" (#222), and prorating favors the person. The first-month reduction of 8.9(A)(1)(c)
is the State's to decide and is not applied.

Judgement calls (#222): therapeutic employment keeps $85 plus half of all net earnings, as
written, not half of what is over $85. Above 300% in assisted living, the allowance is 300% of
the SSI rate (or 85% of it) with nothing more kept, as the State's own allowance stops there.
"""

import calendar
from datetime import date
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation, ParameterValue
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.ltss.income import medically_needy_limit
from app.rules.programs.ltss.transfers import INSTITUTIONS, CareSetting

ZERO = Decimal(0)


class GrossIncomeKind(StrEnum):
    """Income for the patient share: all of it, gross (8.5(B)), with what the law excludes."""

    INCOME = "income"  # anything else, earned or unearned
    VETERAN_PENSION = "veteran_pension"  # reduced improved pension, 38 USC 5503(d); 8.5(B)(5)
    SSI_TEMPORARY = "ssi_temporary"  # SSI kept for a short stay, 1611(e)(1)(E), (G); 8.5(B)(8)
    STATE_SUPPLEMENT = "state_supplement"  # part of the personal needs allowance, 8.5(B)(9)


class GrossIncome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: GrossIncomeKind = GrossIncomeKind.INCOME
    monthly_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class CommunitySpouse(BaseModel):
    """The spouse at home. ``shelter_costs``: monthly rent or mortgage (principal and interest),
    property taxes, homeowner's insurance and condominium or cooperative charges for the home
    (8.6(C)(1)(b)); ``pays_utilities``: the spouse pays for heat, electricity, water, sewer or
    telephone (8.4(A)(16)); ``ordered_allowance``: an allowance a court or a hearing ordered."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    gross_income: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    shelter_costs: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    pays_utilities: bool = False
    ordered_allowance: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class FamilyMember(BaseModel):
    """A child, parent or sibling under 19 living at home whom the person, their spouse or the
    couple claim as a tax dependent (8.4(A)(6)), and their monthly gross income."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    gross_income: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class HomeMaintenance(BaseModel):
    """A single person's home while they are in an institution (8.8(A)(1)). ``month_of_stay``
    counts the months of the continuous stay, the first being 1."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    monthly_costs: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    return_certified: bool  # a physician certifies a likely return home within six months
    someone_at_home: bool  # a spouse or a dependent lived there at admission
    month_of_stay: int = Field(ge=1)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class HcbsHousehold(StrEnum):
    """Where someone receiving home and community based services lives (8.6(B)(2), (3))."""

    OWN = "own"
    ANOTHERS = "anothers"
    ASSISTED_LIVING = "assisted_living"  # a Medicaid-certified assisted living residence


class Exemption(StrEnum):
    """People who pay no share of the cost of care (8.3(A))."""

    UNDER_19 = "under_19"
    SSI_1619B = "ssi_1619b"  # working, with SSI 1619(b) status


class SpecialNeeds(BaseModel):
    """Additions to the personal needs allowance (8.6(A)(2)), monthly.

    ``therapeutic_earnings``: gross earnings from therapeutic employment under a written plan,
    in an institution, and ``therapeutic_deductions`` the FICA, transportation, work expenses and
    income taxes withheld from them. ``guardianship``, ``guardianship_legal``: court-approved
    expenses and legal fees of a court-appointed guardian or conservator; ``guardian_ad_litem``
    a fee paid this month. ``settlement_legal_fee`` and ``settlement``: a legal fee for obtaining
    income or resources, and what was obtained. ``ordered``: taxes and obligations (support, say)
    a court or taxing authority orders paid this month."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    therapeutic_earnings: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    therapeutic_deductions: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    guardianship: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    guardianship_legal: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    guardian_ad_litem: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    settlement_legal_fee: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    settlement: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    ordered: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class Timing(BaseModel):
    """When the share is owed (8.9(A)(1)). ``application_month``: the month the application was
    filed; ``determined_on``: the day eligibility was determined (home care);
    ``admitted_on``: the day of admission (an institution); ``days_of_care``: the days of
    long-term care in a month cut short, if it was."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    application_month: date | None = None
    determined_on: date | None = None
    admitted_on: date | None = None
    days_of_care: int | None = Field(default=None, ge=0, le=31)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


STATE_PNA = {
    HcbsHousehold.OWN: "hcbs_own_household",
    HcbsHousehold.ANOTHERS: "hcbs_household_of_another",
}
CENT = Decimal("0.01")


class PatientShareFacts(BaseModel):
    """One person receiving long-term services and supports, in a month."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    setting: CareSetting
    hcbs_household: HcbsHousehold = HcbsHousehold.OWN
    double_room: bool = False  # assisted living
    exemption: Exemption | None = None
    income: list[GrossIncome] = Field(default_factory=list)
    community_spouse: CommunitySpouse | None = None
    family: list[FamilyMember] = Field(default_factory=list)
    health_coverage_costs: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    medical_expenses: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    medical_carried_over: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    home: HomeMaintenance | None = None
    special: SpecialNeeds | None = None
    idd_earnings: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    hearing_increase: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    timing: Timing | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


def _sum(*values: Decimal) -> Decimal:
    return sum(values, ZERO)


@rule(
    id="ltss.patient_share",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(q), 1924(d); 42 CFR 435.725, 435.726; 210-RICR-50-00-8",
        url="https://rules.sos.ri.gov/regulations/part/210-50-00-8",
    ),
    effective=date(2026, 1, 1),
    relevant_date=RelevantDate.SERVICE_MONTH,
    reasons={},
)
def patient_share(ctx: RuleContext, facts: PatientShareFacts) -> Criterion:
    """Patient share of the cost of care

    What a person receiving long-term services and supports pays toward their care each month:
    their gross income, less a personal needs allowance (or, at home, a maintenance allowance),
    an allowance for a spouse at home and for dependent family, health insurance costs, medical
    bills they still owe, and for a few months the costs of keeping their home.
    """
    institution = facts.setting in INSTITUTIONS
    if facts.exemption is not None:
        why = ctx.input("exemption", facts.exemption.value, facts.source)
        none = ctx.derive("patient_share", lambda _: ZERO, why)
        return ctx.establish("Patient share of the cost of care", why, none)
    pna = ctx.parameter("ltss.personal_needs_allowance")
    items = [
        ctx.input(f"income_{n}_{i.kind.value}", i.monthly_amount, i.source)
        for n, i in enumerate(facts.income, 1)
    ]
    gross = ctx.derive("gross_income", _sum, *items)
    pension_cap = pna.number("veteran_pension")
    pension = _sum(
        *(i.monthly_amount for i in facts.income if i.kind is GrossIncomeKind.VETERAN_PENSION)
    )
    other_excluded = _sum(
        *(
            i.monthly_amount
            for i in facts.income
            if i.kind in (GrossIncomeKind.SSI_TEMPORARY, GrossIncomeKind.STATE_SUPPLEMENT)
        )
    )
    excluded = ctx.derive(
        "excluded_income", lambda *_: min(pension, pension_cap) + other_excluded, *items
    )
    counted = gross.value - excluded.value
    steps: list[InputUse] = []

    fbr = ctx.parameter("abd.income.federal_benefit_rate").number("individual")
    minimum = ctx.parameter("federal.spousal_impoverishment.minimum_monthly_maintenance_needs")
    minimum_mmna = minimum.number("contiguous")
    if institution:
        # 8.6(A)(1)(b): the veteran keeps the pension in place of the $75.
        needs = ZERO if pension else pna.number("institution")
    else:
        maintenance = fbr * ctx.parameter("ltss.hcbs_maintenance_fbr").number()
        needs = _home_needs(ctx, facts, fbr, maintenance, counted, pna)
        if facts.idd_earnings:
            earned = ctx.input("idd_earnings", facts.idd_earnings, facts.source)
            steps.append(ctx.derive("idd_allowance", lambda e: min(e, maintenance), earned))
        if facts.hearing_increase:
            raised = ctx.input("hearing_increase", facts.hearing_increase, facts.source)
            steps.append(ctx.derive("hearing_allowance", lambda h: min(h, minimum_mmna), raised))
    steps.insert(0, ctx.derive("personal_needs_allowance", lambda: needs))
    if facts.special is not None:
        steps.append(_special(ctx, facts.special, institution))

    spouse = facts.community_spouse
    if spouse is not None:
        housing = ctx.parameter("federal.spousal_impoverishment.housing_allowance").number(
            "contiguous"
        )
        maximum = ctx.parameter(
            "federal.spousal_impoverishment.maximum_monthly_maintenance_needs"
        ).number()
        utilities = (
            ctx.parameter("snap.deduction.amounts").number("standard_utility_allowance")
            if spouse.pays_utilities
            else ZERO
        )
        shelter = ctx.input("spouse_shelter_costs", spouse.shelter_costs, spouse.source)
        spouse_income = ctx.input("spouse_gross_income", spouse.gross_income, spouse.source)
        excess = ctx.derive(
            "excess_shelter_allowance", lambda s: max(s + utilities - housing, ZERO), shelter
        )
        needs_basis = ctx.derive(
            "spouse_maintenance_needs", lambda e: min(minimum_mmna + e, maximum), excess
        )
        ordered = spouse.ordered_allowance
        steps.append(
            ctx.derive(
                "spousal_allowance",
                lambda b, i: max(b - i, ordered or ZERO, ZERO),
                needs_basis,
                spouse_income,
            )
        )
    family_incomes = [
        ctx.input(f"family_{n}_income", m.gross_income, m.source)
        for n, m in enumerate(facts.family, 1)
    ]
    divisor = ctx.parameter("ltss.family_allowance_divisor").number()
    if facts.family and spouse is not None:
        steps.append(
            ctx.derive(
                "family_allowance",
                lambda *incomes: _sum(*(max(minimum_mmna - i, ZERO) / divisor for i in incomes)),
                *family_incomes,
            )
        )
    elif facts.family:
        size = len(facts.family) + (0 if institution else 1)
        limit = medically_needy_limit(ctx, size)
        steps.append(
            ctx.derive(
                "family_allowance",
                lambda *incomes: max(limit - _sum(*incomes), ZERO),
                *family_incomes,
            )
        )
    steps.append(ctx.input("health_coverage_costs", facts.health_coverage_costs, facts.source))
    # 8.7(A)(6): medical expenses use what income is left, and the rest carries forward.
    left = ctx.derive(
        "income_left_for_medical_expenses",
        lambda g, x, *kept: max(g - x - _sum(*kept), ZERO),
        gross,
        excluded,
        *steps,
    )
    medical = ctx.derive(
        "medical_expenses_total",
        lambda m, c: m + c,
        ctx.input("medical_expenses", facts.medical_expenses, facts.source),
        ctx.input("medical_carried_over", facts.medical_carried_over, facts.source),
    )
    carried = ctx.derive(
        "medical_expenses_carried_forward", lambda m, r: max(m - r, ZERO), medical, left
    )
    steps.append(medical)
    home = facts.home
    if home is not None and institution and spouse is None:
        fpl = ctx.parameter("federal.fpl.first_person_annual").number("contiguous")
        share = ctx.parameter("ltss.home_maintenance_fpl").number()
        months = ctx.parameter("ltss.home_maintenance_months").number()
        allowed = (
            home.return_certified and not home.someone_at_home and home.month_of_stay <= months
        )
        costs = ctx.input("home_costs", home.monthly_costs, home.source)
        steps.append(
            ctx.derive(
                "home_maintenance_allowance",
                lambda c: min(c, fpl / 12 * share) if allowed else ZERO,
                costs,
            )
        )
    monthly = ctx.derive(
        "monthly_share",
        lambda g, x, *kept: max(g - x - _sum(*kept), ZERO).quantize(CENT),
        gross,
        excluded,
        *steps,
    )
    owed = _owed(ctx, facts, institution, monthly)
    return ctx.establish(
        "Patient share of the cost of care", gross, excluded, *steps, carried, monthly, owed
    )


def _home_needs(
    ctx: RuleContext,
    facts: PatientShareFacts,
    fbr: Decimal,
    maintenance: Decimal,
    counted: Decimal,
    pna: ParameterValue,
) -> Decimal:
    """What someone at home keeps for their needs (8.6(B)(1)-(3))."""
    within = counted <= maintenance
    if facts.hcbs_household is HcbsHousehold.ASSISTED_LIVING:
        living = ctx.parameter("ltss.assisted_living")
        if within:
            # 8.6(B)(3)(b)(1): room and board (the rate plus $332, less $120) and the $120.
            kept = living.number("personal_needs")
            return fbr + living.number("room_and_board_addition") - kept + kept
        double = ctx.parameter("ltss.assisted_living_double_room").number()
        return maintenance * double if facts.double_room else maintenance
    state = pna.number(STATE_PNA[facts.hcbs_household])
    # 8.6(B)(2): only with income at or below 300% of the SSI rate (income less exclusions).
    return maintenance + (state if within else ZERO)


def _special(ctx: RuleContext, special: SpecialNeeds, institution: bool) -> InputUse:
    """Additions to the personal needs allowance (8.6(A)(2))."""
    caps = ctx.parameter("ltss.special_allowances")
    divisors = ctx.parameter("ltss.special_allowance_divisors")
    earned = ctx.input("therapeutic_earnings", special.therapeutic_earnings, special.source)
    withheld = ctx.input("therapeutic_deductions", special.therapeutic_deductions, special.source)

    def therapeutic(e: Decimal, w: Decimal) -> Decimal:
        net = max(e - w, ZERO)
        if not institution or not e:
            return ZERO
        kept = caps.number("therapeutic_base") + net / divisors.number("therapeutic_earnings")
        return min(kept, caps.number("therapeutic_max"))

    fees = [
        ctx.input(name, getattr(special, name), special.source)
        for name in ("guardianship", "guardianship_legal", "guardian_ad_litem")
    ]
    fee = ctx.input("settlement_legal_fee", special.settlement_legal_fee, special.source)
    won = ctx.input("settlement", special.settlement, special.source)
    ordered = ctx.input("ordered", special.ordered, special.source)

    def total(
        e: Decimal,
        w: Decimal,
        g: Decimal,
        gl: Decimal,
        ad: Decimal,
        f: Decimal,
        s: Decimal,
        o: Decimal,
    ) -> Decimal:
        return (
            therapeutic(e, w)
            + min(g, caps.number("guardianship_max"))
            + min(gl, caps.number("guardianship_legal_max"))
            + min(ad, caps.number("guardian_ad_litem_max"))
            + min(f, s / divisors.number("settlement"))
            + o
        )

    return ctx.derive("special_allowances", total, earned, withheld, *fees, fee, won, ordered)


def _owed(
    ctx: RuleContext, facts: PatientShareFacts, institution: bool, monthly: InputUse
) -> InputUse:
    """The share owed for the month of service (8.9(A)(1))."""
    month = ctx.date(RelevantDate.SERVICE_MONTH)
    timing = facts.timing
    if timing is None:
        return ctx.derive("patient_share", lambda m: m, monthly)

    applied, admitted, determined = (
        None if day is None else day.replace(day=1)
        for day in (timing.application_month, timing.admitted_on, timing.determined_on)
    )
    retro = applied is not None and month < applied
    if institution:
        before = admitted is not None and month < admitted
    else:
        before = determined is not None and month <= determined
    days = calendar.monthrange(month.year, month.month)[1]
    care = timing.days_of_care

    def owed(m: Decimal) -> Decimal:
        if retro or before:
            return ZERO
        if care is None or care >= days:
            return m
        return (m * care / days).quantize(CENT, rounding=ROUND_DOWN)

    used = ctx.input("timing", timing.model_dump(mode="json", exclude={"source"}), timing.source)
    return ctx.derive("patient_share", lambda m, _: owed(m), monthly, used)
