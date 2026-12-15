"""The resource test under the SSI method, in the community, for an applicant or a couple who both
apply (#38).

Countable resources are what the applicant, or a couple who both apply, own on the first of the
month and could use for support, at equity value, less the exclusions of 20 CFR 416 subpart L as
210-RICR-40-00-3 sections 3.6 and 3.7 apply them in the community. Where the State's and the
federal texts differ, or the State's text can be read two ways, the reading that favors the
applicant is used and both are cited: the State may be less restrictive than SSI, never more
(42 CFR 435.601(b)). Trusts, annuities, the federally mandated exclusions of section 3.8, deeming
and LTSS are #201.
"""

from collections import defaultdict
from datetime import date
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import Ref

CITE = Citation(
    source="20 CFR 416.1201-416.1235; 210-RICR-40-00-3 sections 3.2.8, 3.6, 3.7",
    url="https://rules.sos.ri.gov/regulations/part/210-40-00-3",
)
CENT = Decimal("0.01")
ZERO = Decimal(0)
OVER = "ABD-RES-OVER"


class ResourceStandard(StrEnum):
    """The coverage group whose resource standard applies."""

    EAD = "ead"  # elders and adults with disabilities, 210-RICR-40-05-1
    MEDICALLY_NEEDY = "medically_needy"  # community medically needy, 210-RICR-40-05-2
    MSP = "msp"  # QMB, SLMB and QI, 210-RICR-40-05-1 section 1.7.2(A)(1)-(3)
    QDWI = "qdwi"  # qualified disabled and working individuals, section 1.7.2(A)(4)


class SsiResourceKind(StrEnum):
    CASH = "cash"
    CHECKING = "checking"
    SAVINGS = "savings"
    CERTIFICATE_OF_DEPOSIT = "certificate_of_deposit"
    STOCKS_BONDS = "stocks_bonds"
    HEALTH_SAVINGS_ACCOUNT = "health_savings_account"
    RETIREMENT_ACCOUNT = "retirement_account"
    HOME = "home"
    OTHER_REAL_PROPERTY = "other_real_property"
    VEHICLE = "vehicle"
    LIFE_INSURANCE = "life_insurance"  # with a cash surrender value
    TERM_OR_BURIAL_INSURANCE = "term_or_burial_insurance"
    BURIAL_FUND = "burial_fund"  # includes a revocable burial contract
    BURIAL_SPACE = "burial_space"
    IRREVOCABLE_BURIAL_CONTRACT = "irrevocable_burial_contract"
    HOUSEHOLD_GOODS_PERSONAL_EFFECTS = "household_goods_personal_effects"
    EDUCATION_FUND = "education_fund"  # 529 or Coverdell account
    ABLE_ACCOUNT = "able_account"
    ANNUITY = "annuity"
    TRUST = "trust"
    OTHER = "other"


class RetirementAccess(StrEnum):
    """What the owner of a retirement fund can draw from it (210-RICR-40-00-3 3.6.5(A)(2)(g))."""

    LUMP_SUM_AVAILABLE = "lump_sum_available"  # counted
    REQUIRES_LEAVING_JOB = "requires_leaving_job"  # excluded
    NO_PAYOUT_AVAILABLE = "no_payout_available"  # excluded
    PERIODIC_BY_LIFE_EXPECTANCY = "periodic_by_life_expectancy"  # excluded; payments are income


class PropertyUse(StrEnum):
    """What real property other than the home is used for."""

    BUSINESS = "business"  # excluded whatever its value, RICR 3.6.5(A)(1)(b)
    INCOME_PRODUCING = "income_producing"  # 416.1222; RICR 3.6.5(A)(1)(c)
    OTHER = "other"  # counted


class TimeLimitedFunds(StrEnum):
    """Funds left out for some months after the month they are received, while kept apart."""

    RETROACTIVE_SSI_OR_SOCIAL_SECURITY = "retroactive_ssi_or_social_security"
    REPLACING_EXCLUDED_RESOURCE = "replacing_excluded_resource"
    TAX_REFUND = "tax_refund"
    VICTIMS_COMPENSATION = "victims_compensation"
    RELOCATION = "relocation"
    LAST_ILLNESS_AND_BURIAL = "last_illness_and_burial"


class SsiResource(BaseModel):
    """One resource, as owned at the first moment of the month (RICR 3.7.2(A)(1)).

    ``value`` is the equity value: what it would sell for, less debts against it (RICR
    3.7.2(A)(4)(a)). For life insurance it is the cash surrender value, and for a retirement fund
    what can be withdrawn now, less penalties. ``owners`` are the people applying who own it;
    ``other_owners`` counts the owners who are not applying, and ``share`` is the part the people
    applying own when the title or deed says so."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    owners: list[Ref] = Field(min_length=1, max_length=2)
    kind: SsiResourceKind
    value: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    other_owners: int = Field(default=0, ge=0)
    share: Decimal | None = Field(default=None, gt=0, le=1)
    # A co-owner whose consent is needed can't be found or refuses (RICR 3.6.5(A)(2)(c)(4),
    # 3.7.2(A)(4)(b)): the resource is unavailable.
    co_owner_blocks_sale: bool = False
    principal_residence: bool | None = None  # home: lived in, or away with intent to return
    use: PropertyUse | None = None  # other real property
    annual_net_income: Decimal | None = Field(default=None, ge=0)  # income-producing property
    used_for_transportation: bool | None = None  # vehicle
    face_value: Decimal | None = Field(default=None, ge=0)  # life insurance
    insured: Ref | None = None  # life insurance: whose life; the first owner if not given
    retirement_access: RetirementAccess | None = None
    time_limited: TimeLimitedFunds | None = None
    received_in: date | None = None  # month the time-limited funds were received
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus | None = None

    @model_validator(mode="after")
    def _owners(self) -> "SsiResource":
        if len(set(self.owners)) != len(self.owners):
            raise ValueError("an owner is listed twice")
        return self


class SsiResourceFacts(BaseModel):
    """The applicant, or both spouses of a couple who both apply, their resources on the first of
    the month, and the coverage group whose standard applies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    people: list[Ref] = Field(min_length=1, max_length=2)
    standard: ResourceStandard
    resources: list[SsiResource] = Field(default_factory=list)

    @model_validator(mode="after")
    def _known_people(self) -> "SsiResourceFacts":
        if len(set(self.people)) != len(self.people):
            raise ValueError("a couple is two different people")
        owners = {o for r in self.resources for o in r.owners}
        unknown = sorted(owners - set(self.people))
        if unknown:
            raise ValueError(f"a resource of someone who is not applying: {', '.join(unknown)}")
        return self


def _months_after(month: date, received: date) -> int:
    return (month.year - received.year) * 12 + month.month - received.month


@rule(
    id="abd.countable_resources",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=CITE,
    effective=date(2026, 3, 19),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={OVER: "Countable resources are over the limit"},
)
def countable_resources(ctx: RuleContext, facts: SsiResourceFacts) -> Criterion:
    """Resource test under the SSI method

    Resources are what a person owns on the first of the month and could turn into cash for
    their support, counted at what they would sell for less what is owed on them. Some are left
    out whatever they are worth: the home someone lives in, one vehicle used to get around,
    household goods and personal effects, burial spaces, business property, and savings for
    education or in an ABLE account. Some are left out up to an amount: burial funds, an
    irrevocable burial contract, life insurance with a small face value, and property that
    produces income. Some payments, such as a back payment of Social Security or a tax refund,
    are left out for some months after they arrive. A jointly owned resource counts for the
    applicant's share, and not at all when a co-owner blocks its sale. A couple who both apply
    have their resources counted together against the couple's limit. Where the State's and the
    federal rules differ, the reading that favors the applicant is used.
    """
    treatment = ctx.parameter("abd.resources.treatment")
    amounts = ctx.parameter("abd.resources.exclusions")
    months = ctx.parameter("abd.resources.time_limited_months")
    rate = ctx.parameter("abd.resources.income_producing_return").number()
    limits = ctx.parameter(
        "abd.resources.limits"
        if facts.standard in (ResourceStandard.EAD, ResourceStandard.MEDICALLY_NEEDY)
        else "msp.resource_limits"
    )
    who = ctx.input("people", list(facts.people), "derived")
    standard = ctx.input("standard", facts.standard.value, "derived")
    items: list[InputUse] = [who, standard]
    notes: list[str] = []
    needed: set[str] = set()
    counted = ZERO
    homes: list[Decimal] = []
    vehicles: list[tuple[Decimal, bool]] = []
    income_producing = ZERO
    face: dict[str, Decimal] = defaultdict(lambda: ZERO)
    cash_value: dict[str, Decimal] = defaultdict(lambda: ZERO)
    burial = ZERO
    for n, item in enumerate(facts.resources):
        items.append(
            ctx.input(
                f"resources[{n}]",
                {"owners": list(item.owners), "kind": item.kind.value, "value": item.value},
                item.source,
                verification=item.verification,
                verify=item.verification is not None,
            )
        )
        whose = " and ".join(item.owners)
        label = f"{whose} {item.kind.value} {item.value}"
        if item.co_owner_blocks_sale:
            notes.append(f"{label}: not available, a co-owner blocks its sale")
            continue
        # The State divides a joint account equally among its owners (3.6.5(A)(2)(b)) but also
        # says an account held in common is wholly available (3.7.2(A)(4)(b)(1)); SSI presumes
        # it all belongs to the claimant (416.1208(c)). Equal shares favor the applicant.
        if item.share is not None:
            part = item.share
        else:
            part = Decimal(len(item.owners)) / (len(item.owners) + item.other_owners)
        value = (item.value * part).quantize(CENT, rounding=ROUND_DOWN)
        if item.time_limited is not None:
            if item.received_in is None:
                needed.add(f"when {whose} received the {item.time_limited.value} funds")
                continue
            after = _months_after(ctx.on, item.received_in)
            if after <= months.number(item.time_limited.value):
                notes.append(f"{label}: {item.time_limited.value.replace('_', ' ')}, not counted")
                continue
        how = treatment.text(item.kind.value)
        if how == "excluded":
            notes.append(f"{label}: not counted")
        elif how == "not_yet":
            needed.add(f"how to count {whose}'s {item.kind.value} (#201)")
        elif how == "counted":
            counted += value
            notes.append(f"{label}: counted {value}")
        elif how == "retirement":
            if item.retirement_access is None:
                needed.add(f"what {whose} can draw from the retirement fund")
            elif item.retirement_access is RetirementAccess.LUMP_SUM_AVAILABLE:
                counted += value
                notes.append(f"{label}: counted {value}")
            else:
                notes.append(f"{label}: not counted, {item.retirement_access.value}")
        elif how == "home":
            if item.principal_residence is None:
                needed.add(f"whether {whose} lives in the home or means to return to it")
            elif item.principal_residence:
                homes.append(value)
            else:
                counted += value
                notes.append(f"{label}: not the home, counted {value}")
        elif how == "real_property":
            if item.use is None:
                needed.add(f"what {whose}'s other real property is used for")
            elif item.use is PropertyUse.BUSINESS:
                notes.append(f"{label}: business property, not counted")
            elif item.use is PropertyUse.OTHER:
                counted += value
                notes.append(f"{label}: counted {value}")
            elif item.annual_net_income is None:
                needed.add(f"the net annual income of {whose}'s property")
            elif item.annual_net_income >= rate * min(
                value, amounts.number("income_producing_property")
            ):
                income_producing += value
            else:
                counted += value
                notes.append(f"{label}: produces too little income, counted {value}")
        elif how == "vehicle":
            if item.used_for_transportation is None:
                needed.add(f"whether {whose}'s vehicle is used for transportation")
            else:
                vehicles.append((value, item.used_for_transportation))
        elif how == "life_insurance":
            if item.face_value is None:
                needed.add(f"the face value of {whose}'s life insurance")
            else:
                on = item.insured or item.owners[0]
                face[on] += item.face_value
                cash_value[on] += value
        elif how == "burial_fund":
            burial += value
        else:  # irrevocable_burial; every treatment is checked in tests/test_abd_resources.py
            over = max(value - amounts.number("irrevocable_burial_contract"), ZERO)
            counted += over
            notes.append(f"{label}: counted {over}")

    if needed:
        missing = ctx.derive("facts_needed", lambda *_: sorted(needed), *items)
        unknown = ctx.derive("countable_resources", lambda *_: None, *items)
        return ctx.establish("Countable resources (SSI method)", unknown, missing)

    # One home, and one vehicle used for transportation, are excluded whatever their value; when
    # there are more, the most valuable is excluded, as is most to the applicant's advantage.
    if homes:
        homes.sort(reverse=True)
        notes.append(f"home {homes[0]}: not counted")
        for other in homes[1:]:
            counted += other
            notes.append(f"another home {other}: counted")
    vehicles.sort(key=lambda v: (v[1], v[0]), reverse=True)
    if vehicles and vehicles[0][1]:
        notes.append(f"vehicle {vehicles[0][0]}: used for transportation, not counted")
        vehicles = vehicles[1:]
    # The equity over the amount of each other vehicle counts (RICR 3.6.5(A)(1)(d)): read for
    # each vehicle rather than for all together, which favors the applicant; SSI counts all of it.
    for equity, _ in vehicles:
        over = max(equity - amounts.number("other_vehicle"), ZERO)
        counted += over
        notes.append(f"another vehicle {equity}: counted {over}")
    over = max(income_producing - amounts.number("income_producing_property"), ZERO)
    if income_producing:
        counted += over
        notes.append(f"property producing income {income_producing}: counted {over}")
    # Life insurance (RICR 3.6.5(A)(1)(h)(3)): the State's limit and its counting of only the cash
    # value over it are more generous than SSI's $1,500 (416.1230), and are used.
    face_limit = amounts.number("life_insurance_face_value")
    excluded_face = ZERO
    for on in sorted(face):
        if face[on] <= face_limit:
            notes.append(f"life insurance on {on}, face value {face[on]}: not counted")
            if on in facts.people:
                excluded_face += face[on]
        else:
            over = max(cash_value[on] - face_limit, ZERO)
            counted += over
            notes.append(f"life insurance on {on}, cash value {cash_value[on]}: counted {over}")
    # Burial funds: an amount per person applying, less excluded life insurance on their lives
    # (416.1231(b)(5); RICR 3.6.5(A)(1)(f)(1)). A couple's amounts are pooled, as the State's
    # "$3,000 for a couple" says, which favors them.
    if burial:
        per_person = amounts.number(
            "burial_fund_per_person_medically_needy"
            if facts.standard is ResourceStandard.MEDICALLY_NEEDY
            else "burial_fund_per_person"
        )
        allowed = max(per_person * len(facts.people) - excluded_face, ZERO)
        over = max(burial - allowed, ZERO)
        counted += over
        notes.append(f"burial funds {burial}: counted {over}")

    size = "couple" if len(facts.people) == 2 else "individual"
    limit = limits.number(f"{facts.standard.value}_{size}")
    total = ctx.derive("countable_resources", lambda *_: counted, *items)
    explained = ctx.derive("resources_explained", lambda *_: notes, *items)
    return ctx.all_of(
        "Resource test (SSI method)",
        ctx.establish("Countable resources (SSI method)", total, explained),
        ctx.compare(
            total,
            "<=",
            limit,
            label=f"Countable resources at or below the {size} limit",
            reason_fail=OVER,
        ),
    )
