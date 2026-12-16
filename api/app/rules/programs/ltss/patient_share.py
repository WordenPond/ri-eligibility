"""The patient share: post-eligibility treatment of income (Social Security Act 1902(q), 1924(d);
42 CFR 435.725, 435.726; 210-RICR-50-00-8).

Once someone is eligible for long-term services and supports, their gross income, less what
federal law excludes, pays toward the cost of their care after these are kept, in this order
(8.5(C)):

1. **Personal needs:** $75 in a health institution, or a veteran's improved pension of up to
   $90 in its place (8.6(A)(1)). At home, a maintenance allowance of 300% of the SSI rate, and
   the State's own personal needs allowance when gross income is at or below that (8.6(B)(1),
   (2)).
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
5. **Medical expenses** the person incurred and still owes, already found allowable (8.7(A)(2)).
6. **Home:** for a single person in an institution, likely to return within six months, with no
   one left at home, the costs of keeping it, up to the poverty guideline for one, for six
   months (8.8(A)).

Not yet (#223): guardianship and legal fees and therapeutic employment (8.6(A)(2)), assisted living
and I/DD allowances (8.6(B)(3), (4)), and carrying medical expenses over to later months
(8.7(A)(6)).
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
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
    """Where someone receiving home and community based services lives (8.6(B)(2))."""

    OWN = "own"
    ANOTHERS = "anothers"


STATE_PNA = {
    HcbsHousehold.OWN: "hcbs_own_household",
    HcbsHousehold.ANOTHERS: "hcbs_household_of_another",
}


class PatientShareFacts(BaseModel):
    """One person receiving long-term services and supports, in a month."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    setting: CareSetting
    hcbs_household: HcbsHousehold = HcbsHousehold.OWN
    income: list[GrossIncome] = Field(default_factory=list)
    community_spouse: CommunitySpouse | None = None
    family: list[FamilyMember] = Field(default_factory=list)
    health_coverage_costs: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    medical_expenses: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    home: HomeMaintenance | None = None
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
    steps: list[InputUse] = [gross, excluded]

    fbr = ctx.parameter("abd.income.federal_benefit_rate").number("individual")
    if institution:
        # 8.6(A)(1)(b): the veteran keeps the pension in place of the $75.
        needs = ZERO if pension else pna.number("institution")
    else:
        maintenance = fbr * ctx.parameter("ltss.hcbs_maintenance_fbr").number()
        state = pna.number(STATE_PNA[facts.hcbs_household])
        # 8.6(B)(2): only with income at or below 300% of the SSI rate (income less exclusions).
        counted = gross.value - excluded.value
        needs = maintenance + (state if counted <= maintenance else ZERO)
    steps.append(ctx.derive("personal_needs_allowance", lambda: needs))

    minimum = ctx.parameter("federal.spousal_impoverishment.minimum_monthly_maintenance_needs")
    minimum_mmna = minimum.number("contiguous")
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
    steps.append(ctx.input("medical_expenses", facts.medical_expenses, facts.source))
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
    share_value = ctx.derive(
        "patient_share",
        lambda g, x, *kept: max(g - x - _sum(*kept), ZERO).quantize(Decimal("0.01")),
        *steps,
    )
    return ctx.establish("Patient share of the cost of care", *steps, share_value)
