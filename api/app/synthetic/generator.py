"""Deterministic generator of synthetic households for tests and demos.

Each archetype is a scenario chosen because it exercises a specific eligibility rule,
especially where Medicaid (MAGI) and SNAP group the same people differently. Names,
streets and SSNs are randomized from a seed; the *structure* of each scenario is fixed so
tests can rely on it.

Usage:
    python -m app.synthetic --seed 20261211 --out tests/fixtures/synthetic/households.json
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.synthetic.schema import (
    Address,
    Expense,
    ExpenseType,
    FilingStatus,
    FixtureSet,
    Frequency,
    Household,
    ImmigrationStatus,
    Income,
    IncomeType,
    LivingArrangement,
    MedicareEntitlement,
    OtherCoverage,
    Person,
    Relationship,
    RelationshipType,
    Resource,
    ResourceType,
    Sex,
    TaxFilingExpectation,
)

GIVEN_FEMALE = ["Ana", "Grace", "Maria", "Linh", "Fatima", "Rose", "Keisha", "Sofia", "Emma"]
GIVEN_MALE = ["Jose", "Michael", "Daniel", "Tuan", "Omar", "James", "Luis", "Kofi", "Noah"]
FAMILY = ["Almeida", "Brennan", "Carvalho", "Doyle", "Nguyen", "Okafor", "Pereira", "Rivera"]
STREETS = ["Example St", "Sample Ave", "Testing Way", "Fixture Ln", "Synthetic Rd", "Demo Ct"]
# (city, ZIP, county): public geography; the street addresses are fictional.
RI_PLACES = [
    ("Providence", "02903", "Providence"),
    ("Pawtucket", "02860", "Providence"),
    ("Woonsocket", "02895", "Providence"),
    ("Cranston", "02920", "Providence"),
    ("Warwick", "02886", "Kent"),
    ("Newport", "02840", "Newport"),
    ("Westerly", "02891", "Washington"),
    ("Bristol", "02809", "Bristol"),
]


def _money(value: str | int) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


@dataclass
class _Ctx:
    rng: random.Random
    ref: date
    used_ssns: set[str] = field(default_factory=set)

    def ssn(self) -> str:
        # 9xx area with group 01-49: never a valid SSN and never a valid ITIN.
        while True:
            value = (
                f"{self.rng.randint(900, 999)}-{self.rng.randint(1, 49):02d}-"
                f"{self.rng.randint(1, 9999):04d}"
            )
            if value not in self.used_ssns:
                self.used_ssns.add(value)
                return value

    def dob(self, age: int) -> date:
        """A birth date making the person exactly `age` years old on the reference date."""
        day = min(self.ref.day, 28)
        latest = date(self.ref.year - age, self.ref.month, day)  # turns `age` on ref date
        earliest = date(self.ref.year - age - 1, self.ref.month, day)  # exclusive bound
        span = (latest - earliest).days
        return date.fromordinal(latest.toordinal() - self.rng.randint(0, span - 1))

    def address(self) -> Address:
        city, zip_code, county = self.rng.choice(RI_PLACES)
        return Address(
            line1=f"{self.rng.randint(10, 999)} {self.rng.choice(STREETS)}",
            city=city,
            zip=zip_code,
            county=county,
        )

    def person(self, ref: str, age: int, sex: Sex, family: str, **kw: object) -> Person:
        given = self.rng.choice(GIVEN_FEMALE if sex is Sex.FEMALE else GIVEN_MALE)
        return Person(
            person_ref=ref,
            given_name=given,
            family_name=family,
            date_of_birth=self.dob(age),
            sex=sex,
            ssn=self.ssn(),
            **kw,
        )


def _parent(parent: str, child: str) -> Relationship:
    return Relationship(from_person=parent, to_person=child, type=RelationshipType.PARENT)


def _spouse(a: str, b: str) -> Relationship:
    return Relationship(from_person=a, to_person=b, type=RelationshipType.SPOUSE)


# --- Archetypes ---------------------------------------------------------------------------


def single_low_wage_adult(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    p1 = c.person(f"{h}-p1", 34, Sex.MALE, fam)
    return Household(
        household_ref=h,
        archetype="single_low_wage_adult",
        description="Single adult working part time; rents an apartment.",
        exercises=["MAGI expansion adult (42 CFR 435.119)", "SNAP basic budget (7 CFR 273.9-10)"],
        address=c.address(),
        people=[p1],
        meal_groups=[[p1.person_ref]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=p1.person_ref,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.SINGLE,
            )
        ],
        income=[
            Income(
                person_ref=p1.person_ref,
                type=IncomeType.WAGES,
                amount=_money(520),
                frequency=Frequency.BIWEEKLY,
                employer="Synthetic Grocery Co",
            )
        ],
        expenses=[
            Expense(
                paid_by=p1.person_ref,
                type=ExpenseType.RENT,
                amount=_money(1150),
                frequency=Frequency.MONTHLY,
            ),
            Expense(
                paid_by=p1.person_ref,
                type=ExpenseType.HEATING_COOLING,
                amount=_money(90),
                frequency=Frequency.MONTHLY,
            ),
        ],
        resources=[Resource(owners=[p1.person_ref], type=ResourceType.CHECKING, value=_money(340))],
    )


def two_parents_two_children(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    p1 = c.person(f"{h}-p1", 38, Sex.FEMALE, fam)
    p2 = c.person(f"{h}-p2", 40, Sex.MALE, fam)
    k1 = c.person(f"{h}-c1", 9, Sex.FEMALE, fam)
    k2 = c.person(f"{h}-c2", 15, Sex.MALE, fam)
    kids = [k1.person_ref, k2.person_ref]
    return Household(
        household_ref=h,
        archetype="two_parents_two_children",
        description="Married couple filing jointly with two children; one earner.",
        exercises=["MAGI parents/caretakers and children", "SNAP mandatory members"],
        address=c.address(),
        people=[p1, p2, k1, k2],
        relationships=[_spouse(p1.person_ref, p2.person_ref)]
        + [_parent(p, k) for p in (p1.person_ref, p2.person_ref) for k in kids]
        + [
            Relationship(
                from_person=k1.person_ref, to_person=k2.person_ref, type=RelationshipType.SIBLING
            )
        ],
        meal_groups=[[p1.person_ref, p2.person_ref, *kids]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=p1.person_ref,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.MARRIED_FILING_JOINTLY,
                joint_filer=p2.person_ref,
                claims_dependents=kids,
            ),
            TaxFilingExpectation(
                person_ref=p2.person_ref,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.MARRIED_FILING_JOINTLY,
                joint_filer=p1.person_ref,
                claims_dependents=kids,
            ),
        ]
        + [
            TaxFilingExpectation(
                person_ref=k,
                tax_year=c.ref.year,
                expects_to_file=False,
                expects_to_be_claimed_by=p1.person_ref,
            )
            for k in kids
        ],
        income=[
            Income(
                person_ref=p2.person_ref,
                type=IncomeType.WAGES,
                amount=_money(3100),
                frequency=Frequency.MONTHLY,
                employer="Synthetic Logistics LLC",
            )
        ],
        expenses=[
            Expense(
                paid_by=p2.person_ref,
                type=ExpenseType.RENT,
                amount=_money(1600),
                frequency=Frequency.MONTHLY,
            ),
            Expense(
                paid_by=p1.person_ref,
                type=ExpenseType.DEPENDENT_CARE,
                amount=_money(300),
                frequency=Frequency.MONTHLY,
            ),
        ],
    )


def multigenerational(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    gm = c.person(f"{h}-p1", 68, Sex.FEMALE, fam)
    mom = c.person(f"{h}-p2", 42, Sex.FEMALE, fam)
    kid = c.person(f"{h}-c1", 12, Sex.MALE, fam)
    return Household(
        household_ref=h,
        archetype="multigenerational",
        description=(
            "Grandmother on Social Security and Medicare, her daughter and grandson. "
            "Grandmother buys and prepares food separately."
        ),
        exercises=[
            "MAGI household per person (42 CFR 435.603(f))",
            "SNAP separate purchase-and-prepare group for an elderly member (7 CFR 273.1)",
            "MSP / Part D LIS screening",
        ],
        address=c.address(),
        people=[gm, mom, kid],
        relationships=[
            _parent(gm.person_ref, mom.person_ref),
            _parent(mom.person_ref, kid.person_ref),
            Relationship(
                from_person=gm.person_ref,
                to_person=kid.person_ref,
                type=RelationshipType.GRANDPARENT,
            ),
        ],
        meal_groups=[[gm.person_ref], [mom.person_ref, kid.person_ref]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=gm.person_ref, tax_year=c.ref.year, expects_to_file=False
            ),
            TaxFilingExpectation(
                person_ref=mom.person_ref,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.HEAD_OF_HOUSEHOLD,
                claims_dependents=[kid.person_ref],
            ),
            TaxFilingExpectation(
                person_ref=kid.person_ref,
                tax_year=c.ref.year,
                expects_to_file=False,
                expects_to_be_claimed_by=mom.person_ref,
            ),
        ],
        income=[
            Income(
                person_ref=gm.person_ref,
                type=IncomeType.SOCIAL_SECURITY_RETIREMENT,
                amount=_money(1240),
                frequency=Frequency.MONTHLY,
            ),
            Income(
                person_ref=mom.person_ref,
                type=IncomeType.WAGES,
                amount=_money(1450),
                frequency=Frequency.BIWEEKLY,
                employer="Synthetic Health Clinic",
            ),
        ],
        resources=[Resource(owners=[gm.person_ref], type=ResourceType.SAVINGS, value=_money(6200))],
        medicare=[
            MedicareEntitlement(
                person_ref=gm.person_ref,
                part_a_start=date(c.ref.year - 3, 6, 1),
                part_b_start=date(c.ref.year - 3, 6, 1),
            )
        ],
    )


def adult_siblings_sharing_food(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    s1 = c.person(f"{h}-p1", 27, Sex.FEMALE, fam)
    s2 = c.person(f"{h}-p2", 24, Sex.MALE, fam)
    return Household(
        household_ref=h,
        archetype="adult_siblings_sharing_food",
        description="Two adult siblings, each filing their own taxes, who shop and cook together.",
        exercises=[
            "One SNAP household (7 CFR 273.1(a))",
            "Two separate MAGI households (42 CFR 435.603(f)(1))",
        ],
        address=c.address(),
        people=[s1, s2],
        relationships=[
            Relationship(
                from_person=s1.person_ref, to_person=s2.person_ref, type=RelationshipType.SIBLING
            )
        ],
        meal_groups=[[s1.person_ref, s2.person_ref]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=p,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.SINGLE,
            )
            for p in (s1.person_ref, s2.person_ref)
        ],
        income=[
            Income(
                person_ref=s1.person_ref,
                type=IncomeType.WAGES,
                amount=_money(1900),
                frequency=Frequency.MONTHLY,
                employer="Synthetic Diner",
            ),
            Income(
                person_ref=s2.person_ref,
                type=IncomeType.UNEMPLOYMENT,
                amount=_money(410),
                frequency=Frequency.WEEKLY,
            ),
        ],
        expenses=[
            Expense(
                paid_by=s1.person_ref,
                type=ExpenseType.RENT,
                amount=_money(1400),
                frequency=Frequency.MONTHLY,
            )
        ],
    )


def elderly_couple_medicare(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    p1 = c.person(f"{h}-p1", 74, Sex.MALE, fam)
    p2 = c.person(f"{h}-p2", 71, Sex.FEMALE, fam)
    both = [p1.person_ref, p2.person_ref]
    return Household(
        household_ref=h,
        archetype="elderly_couple_medicare",
        description="Married couple, both on Medicare, modest Social Security and savings.",
        exercises=["MSP QMB/SLMB/QI with RI disregards", "Part D LIS", "SNAP ESAP"],
        address=c.address(),
        people=[p1, p2],
        relationships=[_spouse(*both)],
        meal_groups=[both],
        income=[
            Income(
                person_ref=p1.person_ref,
                type=IncomeType.SOCIAL_SECURITY_RETIREMENT,
                amount=_money(1380),
                frequency=Frequency.MONTHLY,
            ),
            Income(
                person_ref=p2.person_ref,
                type=IncomeType.SOCIAL_SECURITY_RETIREMENT,
                amount=_money(760),
                frequency=Frequency.MONTHLY,
            ),
        ],
        expenses=[
            Expense(
                paid_by=p1.person_ref,
                type=ExpenseType.PROPERTY_TAX,
                amount=_money(3600),
                frequency=Frequency.ANNUAL,
            ),
            Expense(
                paid_by=p1.person_ref,
                type=ExpenseType.MEDICAL_OUT_OF_POCKET,
                amount=_money(140),
                frequency=Frequency.MONTHLY,
            ),
        ],
        resources=[
            Resource(owners=both, type=ResourceType.HOME, value=_money(310000)),
            Resource(owners=both, type=ResourceType.SAVINGS, value=_money(11200)),
            Resource(owners=[p1.person_ref], type=ResourceType.BURIAL_FUND, value=_money(1500)),
        ],
        medicare=[
            MedicareEntitlement(
                person_ref=p,
                part_a_start=date(c.ref.year - 6, 3, 1),
                part_b_start=date(c.ref.year - 6, 3, 1),
                part_d_enrolled=True,
            )
            for p in both
        ],
    )


def spouse_in_nursing_facility(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    inst = c.person(
        f"{h}-p1",
        82,
        Sex.MALE,
        fam,
        living_arrangement=LivingArrangement.NURSING_FACILITY,
        disabled=True,
    )
    comm = c.person(f"{h}-p2", 79, Sex.FEMALE, fam)
    both = [inst.person_ref, comm.person_ref]
    return Household(
        household_ref=h,
        archetype="spouse_in_nursing_facility",
        description="Institutionalized spouse applying for LTSS; community spouse at home.",
        exercises=[
            "Spousal impoverishment CSRA/MMMNA (SSA 1924)",
            "Post-eligibility treatment of income, PNA",
            "Home equity limit",
        ],
        address=c.address(),
        people=[inst, comm],
        relationships=[_spouse(*both)],
        meal_groups=[[comm.person_ref]],
        income=[
            Income(
                person_ref=inst.person_ref,
                type=IncomeType.SOCIAL_SECURITY_RETIREMENT,
                amount=_money(1900),
                frequency=Frequency.MONTHLY,
            ),
            Income(
                person_ref=inst.person_ref,
                type=IncomeType.PENSION,
                amount=_money(850),
                frequency=Frequency.MONTHLY,
            ),
            Income(
                person_ref=comm.person_ref,
                type=IncomeType.SOCIAL_SECURITY_RETIREMENT,
                amount=_money(980),
                frequency=Frequency.MONTHLY,
            ),
        ],
        resources=[
            Resource(owners=both, type=ResourceType.HOME, value=_money(420000)),
            Resource(owners=both, type=ResourceType.SAVINGS, value=_money(88000)),
            Resource(owners=[comm.person_ref], type=ResourceType.VEHICLE, value=_money(9000)),
        ],
        medicare=[
            MedicareEntitlement(
                person_ref=p,
                part_a_start=date(c.ref.year - 15, 1, 1),
                part_b_start=date(c.ref.year - 15, 1, 1),
                part_d_enrolled=True,
            )
            for p in both
        ],
    )


def mixed_immigration_status(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    mom = c.person(
        f"{h}-p1",
        31,
        Sex.FEMALE,
        fam,
        immigration_status=ImmigrationStatus.LPR_UNDER_5_YEARS,
        pregnant=True,
        expected_children=1,
    )
    dad = c.person(f"{h}-p2", 33, Sex.MALE, fam, immigration_status=ImmigrationStatus.UNDOCUMENTED)
    dad = dad.model_copy(update={"ssn": None})
    kid = c.person(f"{h}-c1", 4, Sex.FEMALE, fam)
    adults = [mom.person_ref, dad.person_ref]
    return Household(
        household_ref=h,
        archetype="mixed_immigration_status",
        description=(
            "Pregnant LPR (<5 years) mother, undocumented father (no SSN, not applying), "
            "US-citizen child."
        ),
        exercises=[
            "Noncitizen eligibility incl. P.L. 119-21 changes (10/1/2026)",
            "Pregnancy counts expected children in household size (435.603(b))",
            "Non-applicant income counting; SNAP ineligible member (7 CFR 273.11)",
        ],
        address=c.address(),
        people=[mom, dad, kid],
        relationships=[_spouse(*adults)] + [_parent(p, kid.person_ref) for p in adults],
        meal_groups=[[*adults, kid.person_ref]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=mom.person_ref,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.MARRIED_FILING_SEPARATELY,
                claims_dependents=[kid.person_ref],
            ),
            TaxFilingExpectation(
                person_ref=dad.person_ref, tax_year=c.ref.year, expects_to_file=False
            ),
            TaxFilingExpectation(
                person_ref=kid.person_ref,
                tax_year=c.ref.year,
                expects_to_file=False,
                expects_to_be_claimed_by=mom.person_ref,
            ),
        ],
        income=[
            Income(
                person_ref=dad.person_ref,
                type=IncomeType.WAGES,
                amount=_money(620),
                frequency=Frequency.WEEKLY,
                employer="Synthetic Construction Inc",
            )
        ],
        expenses=[
            Expense(
                paid_by=dad.person_ref,
                type=ExpenseType.RENT,
                amount=_money(1300),
                frequency=Frequency.MONTHLY,
            )
        ],
    )


def non_custodial_parent(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    mom = c.person(f"{h}-p1", 29, Sex.FEMALE, fam)
    kid = c.person(f"{h}-c1", 7, Sex.MALE, fam)
    # Refs prefixed "external-" name people outside the dwelling (not in `people`).
    outside_parent = "external-noncustodial-father"
    return Household(
        household_ref=h,
        archetype="non_custodial_parent",
        description=(
            "Custodial mother and child; the child's father lives elsewhere and expects to "
            "claim the child as a tax dependent."
        ),
        exercises=[
            "Child claimed by non-custodial parent: MAGI non-filer rule exception "
            "(42 CFR 435.603(f)(2)(iii))",
            "Child support received (SNAP countable; MAGI excluded)",
        ],
        address=c.address(),
        people=[mom, kid],
        relationships=[_parent(mom.person_ref, kid.person_ref)],
        meal_groups=[[mom.person_ref, kid.person_ref]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=mom.person_ref,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.SINGLE,
            ),
            TaxFilingExpectation(
                person_ref=kid.person_ref,
                tax_year=c.ref.year,
                expects_to_file=False,
                expects_to_be_claimed_by=outside_parent,
            ),
        ],
        income=[
            Income(
                person_ref=mom.person_ref,
                type=IncomeType.WAGES,
                amount=_money(1100),
                frequency=Frequency.BIWEEKLY,
                employer="Synthetic Retail Corp",
            ),
            Income(
                person_ref=kid.person_ref,
                type=IncomeType.CHILD_SUPPORT_RECEIVED,
                amount=_money(350),
                frequency=Frequency.MONTHLY,
            ),
        ],
    )


def college_student(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    st = c.person(f"{h}-p1", 20, Sex.FEMALE, fam, full_time_student=True)
    return Household(
        household_ref=h,
        archetype="college_student",
        description="Full-time college student living off campus, working 15 hours/week.",
        exercises=["SNAP student eligibility (7 CFR 273.5)", "MAGI expansion adult"],
        address=c.address(),
        people=[st],
        meal_groups=[[st.person_ref]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=st.person_ref,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.SINGLE,
            )
        ],
        income=[
            Income(
                person_ref=st.person_ref,
                type=IncomeType.WAGES,
                amount=_money(225),
                frequency=Frequency.WEEKLY,
                employer="Synthetic Campus Bookstore",
            )
        ],
        expenses=[
            Expense(
                paid_by=st.person_ref,
                type=ExpenseType.RENT,
                amount=_money(850),
                frequency=Frequency.MONTHLY,
            )
        ],
    )


def self_employed_with_disabled_spouse(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    p1 = c.person(f"{h}-p1", 45, Sex.MALE, fam)
    p2 = c.person(f"{h}-p2", 44, Sex.FEMALE, fam, disabled=True)
    both = [p1.person_ref, p2.person_ref]
    return Household(
        household_ref=h,
        archetype="self_employed_with_disabled_spouse",
        description=(
            "Self-employed spouse with variable income; spouse with a disability receiving SSDI "
            "and in the Medicare 24-month waiting period."
        ),
        exercises=[
            "Self-employment net income (MAGI and SNAP)",
            "SSDI income; Medicare waiting period",
            "SNAP elderly/disabled medical deduction",
        ],
        address=c.address(),
        people=[p1, p2],
        relationships=[_spouse(*both)],
        meal_groups=[both],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=p,
                tax_year=c.ref.year,
                expects_to_file=True,
                filing_status=FilingStatus.MARRIED_FILING_JOINTLY,
                joint_filer=o,
            )
            for p, o in ((p1.person_ref, p2.person_ref), (p2.person_ref, p1.person_ref))
        ],
        income=[
            Income(
                person_ref=p1.person_ref,
                type=IncomeType.SELF_EMPLOYMENT_NET,
                amount=_money(18400),
                frequency=Frequency.ANNUAL,
            ),
            Income(
                person_ref=p2.person_ref,
                type=IncomeType.SOCIAL_SECURITY_DISABILITY,
                amount=_money(1310),
                frequency=Frequency.MONTHLY,
            ),
        ],
        expenses=[
            Expense(
                paid_by=p1.person_ref,
                type=ExpenseType.MORTGAGE,
                amount=_money(1450),
                frequency=Frequency.MONTHLY,
            ),
            Expense(
                paid_by=p2.person_ref,
                type=ExpenseType.MEDICAL_OUT_OF_POCKET,
                amount=_money(210),
                frequency=Frequency.MONTHLY,
            ),
        ],
        other_coverage=[OtherCoverage(person_ref=p1.person_ref, kind="marketplace")],
    )


def homeless_adult(c: _Ctx, h: str) -> Household:
    fam = c.rng.choice(FAMILY)
    p1 = c.person(f"{h}-p1", 52, Sex.MALE, fam)
    return Household(
        household_ref=h,
        archetype="homeless_adult",
        description="Adult experiencing homelessness with no income and no fixed address.",
        exercises=[
            "SNAP expedited service (7 CFR 273.2(i))",
            "Homeless shelter deduction",
            "ABAWD time limit (P.L. 119-21)",
        ],
        address=None,
        people=[p1],
        meal_groups=[[p1.person_ref]],
        tax_filing=[
            TaxFilingExpectation(
                person_ref=p1.person_ref, tax_year=c.ref.year, expects_to_file=False
            )
        ],
    )


ARCHETYPES: list[Callable[[_Ctx, str], Household]] = [
    single_low_wage_adult,
    two_parents_two_children,
    multigenerational,
    adult_siblings_sharing_food,
    elderly_couple_medicare,
    spouse_in_nursing_facility,
    mixed_immigration_status,
    non_custodial_parent,
    college_student,
    self_employed_with_disabled_spouse,
    homeless_adult,
]


def generate(seed: int, reference_date: date, copies: int = 1) -> FixtureSet:
    """Generate `copies` of every archetype, deterministically for a given seed."""
    # Seeded PRNG for reproducible fixtures; not used for anything security-related.
    ctx = _Ctx(rng=random.Random(seed), ref=reference_date)  # noqa: S311
    households: list[Household] = []
    n = 0
    for _ in range(copies):
        for archetype in ARCHETYPES:
            n += 1
            households.append(archetype(ctx, f"hh{n:03d}"))
    return FixtureSet(generator_seed=seed, reference_date=reference_date, households=households)
