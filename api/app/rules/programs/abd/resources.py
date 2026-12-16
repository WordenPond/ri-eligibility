"""The resource test under the SSI method, in the community, for an applicant or a couple who both
apply (#38).

Countable resources are what the applicant, or a couple who both apply, own on the first of the
month and could use for support, at equity value, less the exclusions of 20 CFR 416 subpart L as
210-RICR-40-00-3 sections 3.6 and 3.7 apply them in the community. Where the State's and the
federal texts differ, or the State's text can be read two ways, the reading that favors the
applicant is used and both are cited: the State may be less restrictive than SSI, never more
(42 CFR 435.601(b)).

It also counts annuities and trusts, the federally mandated exclusions of section 3.8, the
resources deemed from a spouse or parents who aren't applying (210-RICR-40-05-1 section 1.11.7),
the resource test for long-term services and supports (210-RICR-50-00-6 section 6.5) with the
community spouse's allowance, and the resources Part D Extra Help counts (20 CFR 418.3405).
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation, ParameterValue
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
    LTSS = "ltss"  # long-term services and supports, 210-RICR-50-00-6 section 6.5
    LIS = "lis"  # Part D Extra Help, 42 CFR 423.773; 20 CFR 418 subpart D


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
    # LTSS only: up to an amount, kept in a separate account for repairs that let the person keep
    # receiving care at home (RICR 3.7.4(A)(9)).
    HOME_REPAIR_SET_ASIDE = "home_repair_set_aside"


class AnnuityPhase(StrEnum):
    ACCUMULATION = "accumulation"  # still being paid into
    PAYOUT = "payout"  # paying out


class TrustException(StrEnum):
    """Trusts for a person with a disability that federal law sets apart (1917(d)(4))."""

    SPECIAL_NEEDS = "special_needs"  # 1917(d)(4)(A): under 65 when established
    POOLED = "pooled"  # 1917(d)(4)(C): an account in a nonprofit's pooled trust


class TrustAccess(StrEnum):
    """What the terms of a trust funded by others let the applicant have (50-00-6 6.11.3(D))."""

    MUST_PAY_BASIC_NEEDS = "must_pay_basic_needs"  # the trustee must pay for basic needs
    MAY_WITHDRAW = "may_withdraw"  # the beneficiary may withdraw for basic needs
    TRUSTEE_DISCRETION = "trustee_discretion"
    PROHIBITED = "prohibited"


class FederalExclusion(StrEnum):
    """Resources excluded by federal laws other than the Social Security Act (210-RICR-40-00-3
    section 3.8; 20 CFR 416.1236). How each is treated is in ``abd.resources.federal_*``."""

    AGENT_ORANGE = "agent_orange"
    BLOOD_PRODUCT_SETTLEMENT = "blood_product_settlement"
    NATIONAL_SERVICE_VOLUNTEER = "national_service_volunteer"
    INDIVIDUAL_DEVELOPMENT_ACCOUNT = "individual_development_account"
    JAPANESE_ALEUTIAN_RESTITUTION = "japanese_aleutian_restitution"
    JENSEN_SETTLEMENT = "jensen_settlement"
    LIHEAP = "liheap"
    NAZI_PERSECUTION = "nazi_persecution"
    RADIATION_EXPOSURE_COMPENSATION = "radiation_exposure_compensation"
    PROPERTY_UPKEEP_SET_ASIDE = "property_upkeep_set_aside"
    FEDERAL_RELOCATION = "federal_relocation"
    RICKY_RAY = "ricky_ray"
    TITLE_IV_STUDENT_AID = "title_iv_student_aid"
    OTHER_EDUCATIONAL_AID = "other_educational_aid"
    COVERDELL_DISTRIBUTION = "coverdell_distribution"
    VA_EDUCATIONAL_ASSISTANCE = "va_educational_assistance"
    PASS_STUDENT_AID = "pass_student_aid"  # noqa: S105 (an exclusion, not a password)
    TRADE_ACT_TRAINING = "trade_act_training"
    TUITION_PROGRAM_BENEFICIARY = "tuition_program_beneficiary"
    TRIBAL_TRUST_LAND = "tribal_trust_land"
    TRIBAL_PER_CAPITA = "tribal_per_capita"
    TRIBAL_SETTLEMENT = "tribal_settlement"
    UGMA_UTMA_CUSTODIAL = "ugma_utma_custodial"
    VETERANS_CHILDREN_BIRTH_DEFECTS = "veterans_children_birth_defects"
    VIETNAMESE_COMMANDO = "vietnamese_commando"
    ADOPTION_ASSISTANCE = "adoption_assistance"
    ALASKA_NATIVE_CLAIMS = "alaska_native_claims"
    APPEAL_PAYMENT = "appeal_payment"
    CLINICAL_TRIAL = "clinical_trial"
    COBELL_SETTLEMENT = "cobell_settlement"
    CRIME_VICTIM = "crime_victim"
    FEDERAL_DISASTER_ASSISTANCE = "federal_disaster_assistance"
    STATE_DISASTER_ASSISTANCE = "state_disaster_assistance"
    FILIPINO_VETERANS_EQUITY = "filipino_veterans_equity"
    FOSTER_CARE = "foster_care"
    GIFT_TO_CHILD_LIFE_THREATENING = "gift_to_child_life_threatening"
    CASH_GIFT = "cash_gift"
    ZADROGA = "zadroga"
    KINSHIP = "kinship"
    HOMESTEAD_SALE_PROCEEDS = "homestead_sale_proceeds"
    REPRESENTATIVE_PAYEE_MISUSE = "representative_payee_misuse"
    STATE_VETERANS_ANNUITY = "state_veterans_annuity"


class SsiResource(BaseModel):
    """One resource, as owned at the first moment of the month (RICR 3.7.2(A)(1)).

    ``value`` is the equity value: what it would sell for, less debts against it (RICR
    3.7.2(A)(4)(a)). For life insurance it is the cash surrender value, and for a retirement fund
    what can be withdrawn now, less penalties. ``owners`` are the people applying who own it;
    ``other_owners`` counts the owners who are not applying, and ``share`` is the part the people
    applying own when the title or deed says so.

    An annuity needs its phase and whether it can be surrendered, cashed in, sold or assigned
    (true when the contract is silent, RICR 3.6.5(A)(2)(a)(1)); an annuity the applicant or spouse
    doesn't own is unavailable and isn't listed. A trust needs whether it was funded with the
    applicant's or spouse's own assets; such a trust, whether it is revocable and, if not, how
    much of the principal could be paid to or for the applicant (``trust_payable``); a trust
    funded by others, what its terms let the applicant have (``trust_access``). Funds excluded by
    a federal law other than the Social Security Act name it in ``federal_exclusion``, with
    ``kept_identifiable`` when the exclusion needs them kept apart, and ``received_in`` when it
    lasts some months. ``value`` of funds with a yearly cap is what is left of what was received
    this calendar year."""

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
    annuity_phase: AnnuityPhase | None = None
    can_be_surrendered: bool | None = None
    trust_own_assets: bool | None = None
    trust_revocable: bool | None = None
    trust_exception: TrustException | None = None
    trust_payable: Decimal | None = Field(default=None, ge=0)
    trust_access: TrustAccess | None = None
    federal_exclusion: FederalExclusion | None = None
    kept_identifiable: bool | None = None
    # LTSS: a spouse, or a child under 21 or blind or disabled, lives in the home (1917(f)(2)).
    spouse_or_dependent_lives_there: bool = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus | None = None

    @model_validator(mode="after")
    def _owners(self) -> "SsiResource":
        if len(set(self.owners)) != len(self.owners):
            raise ValueError("an owner is listed twice")
        return self


class SsiResourceFacts(BaseModel):
    """The applicant, or both spouses of a couple who both apply, their resources on the first of
    the month, and the coverage group whose standard applies.

    Deeming (210-RICR-40-05-1 section 1.11.7): ``ineligible_spouse`` lives with the applicant and
    isn't applying; ``ineligible_parents`` are the parents an applicant child under 18
    (``applicant_age``) lives with, and ``children_sharing_deemed_resources`` how many eligible
    children share what is deemed from them. Their resources are in ``resources``.

    LTSS (210-RICR-50-00-6 section 6.5): one applicant. ``community_spouse`` is the spouse who
    isn't receiving or applying for LTSS, whose resources are in ``resources`` too.
    ``couple_total_at_continuous_start`` is the couple's countable resources when continuous LTSS
    in a health institution began, if it did before the application; ``csra_ordered`` an
    allowance set by a court or a fair hearing; ``ltc_partnership_disregard`` the benefits a
    qualified long-term care partnership policy has paid."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    people: list[Ref] = Field(min_length=1, max_length=2)
    standard: ResourceStandard
    resources: list[SsiResource] = Field(default_factory=list)
    ineligible_spouse: Ref | None = None
    ineligible_parents: list[Ref] = Field(default_factory=list, max_length=2)
    applicant_age: int | None = Field(default=None, ge=0, le=130)
    children_sharing_deemed_resources: int = Field(default=1, ge=1)
    community_spouse: Ref | None = None
    couple_total_at_continuous_start: Decimal | None = Field(default=None, ge=0)
    csra_ordered: Decimal | None = Field(default=None, ge=0)
    ltc_partnership_disregard: Decimal = Field(default=Decimal(0), ge=0)

    @property
    def others(self) -> list[Ref]:
        """The people who aren't applying but whose resources are counted."""
        spouse = self.ineligible_spouse or self.community_spouse
        return [spouse] if spouse else list(self.ineligible_parents)

    @model_validator(mode="after")
    def _known_people(self) -> "SsiResourceFacts":
        if len(set(self.people)) != len(self.people):
            raise ValueError("a couple is two different people")
        if self.others and len(self.people) != 1:
            raise ValueError("resources are deemed or allocated to one applicant")
        if (
            sum(map(bool, (self.ineligible_spouse, self.ineligible_parents, self.community_spouse)))
            > 1
        ):
            raise ValueError("resources are deemed from a spouse or from parents, not both")
        ltss = self.standard is ResourceStandard.LTSS
        if ltss and (len(self.people) != 1 or self.ineligible_spouse or self.ineligible_parents):
            raise ValueError("LTSS resources are for one applicant, with a community spouse")
        if self.community_spouse and not ltss:
            raise ValueError("a community spouse is for LTSS")
        if set(self.people) & set(self.others):
            raise ValueError("someone applying is not also a spouse or parent who isn't")
        owners = {o for r in self.resources for o in r.owners}
        unknown = sorted(owners - set(self.people) - set(self.others))
        if unknown:
            raise ValueError(f"a resource of someone who is not applying: {', '.join(unknown)}")
        return self


def without_deeming(facts: SsiResourceFacts) -> SsiResourceFacts:
    """The applicant's own resources only, for groups whose rules deem none. A resource owned with
    the spouse or parents keeps the applicant's share."""
    kept = []
    for r in facts.resources:
        mine = [o for o in r.owners if o in facts.people]
        if mine:
            others = r.other_owners + len(r.owners) - len(mine)
            kept.append(r.model_copy(update={"owners": mine, "other_owners": others}))
    return facts.model_copy(
        update={
            "resources": kept,
            "ineligible_spouse": None,
            "ineligible_parents": [],
            "children_sharing_deemed_resources": 1,
        }
    )


def _months_after(month: date, received: date) -> int:
    return (month.year - received.year) * 12 + month.month - received.month


ACCOUNTS = frozenset(
    {
        SsiResourceKind.CASH,
        SsiResourceKind.CHECKING,
        SsiResourceKind.SAVINGS,
        SsiResourceKind.CERTIFICATE_OF_DEPOSIT,
    }
)
# Part D Extra Help counts liquid resources and real property other than the home (20 CFR
# 418.3405): life insurance (since 2010), vehicles and other personal property are not counted.
NOT_COUNTED_FOR_LIS = frozenset(
    {
        SsiResourceKind.VEHICLE,
        SsiResourceKind.LIFE_INSURANCE,
        SsiResourceKind.TERM_OR_BURIAL_INSURANCE,
        SsiResourceKind.HOUSEHOLD_GOODS_PERSONAL_EFFECTS,
        SsiResourceKind.BURIAL_SPACE,
        SsiResourceKind.IRREVOCABLE_BURIAL_CONTRACT,
    }
)


@dataclass
class _Tally:
    """What one group of people own, as it is counted together."""

    people: list[str]
    exclude_pensions: bool = False  # a spouse's or parent's pension funds (416.1202)
    counted: Decimal = ZERO
    homes: list[Decimal] = field(default_factory=list)
    vehicles: list[tuple[Decimal, bool]] = field(default_factory=list)
    income_producing: Decimal = ZERO
    face: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    cash_value: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    burial: Decimal = ZERO
    capped: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    repair: Decimal = ZERO


class _Counter:
    """Counts resources for one determination: the parameters, the notes and what is needed."""

    def __init__(self, ctx: RuleContext, standard: ResourceStandard) -> None:
        self.ctx = ctx
        self.standard = standard
        self.treatment = ctx.parameter("abd.resources.treatment")
        self.amounts = ctx.parameter("abd.resources.exclusions")
        self.months = ctx.parameter("abd.resources.time_limited_months")
        self.rate = ctx.parameter("abd.resources.income_producing_return").number()
        self.notes: list[str] = []
        self.needed: set[str] = set()
        self._federal: dict[str, ParameterValue] = {}
        self.applicants: list[str] = []
        self.home_equity = ZERO

    def federal(self, name: str) -> ParameterValue:
        if name not in self._federal:
            self._federal[name] = self.ctx.parameter(f"abd.resources.{name}")
        return self._federal[name]

    def item(self, t: _Tally, item: SsiResource) -> None:
        whose = " and ".join(item.owners)
        label = f"{whose} {item.kind.value} {item.value}"
        notes, needed = self.notes, self.needed
        if item.co_owner_blocks_sale:
            notes.append(f"{label}: not available, a co-owner blocks its sale")
            return
        mine = sum(o in t.people for o in item.owners)
        ltss = self.standard is ResourceStandard.LTSS
        # The State divides a joint account equally among its owners (3.6.5(A)(2)(b)) but also
        # says an account held in common is wholly available (3.7.2(A)(4)(b)(1)); SSI presumes
        # it all belongs to the claimant (416.1208(c)). Equal shares favor the applicant. For
        # LTSS an account's full value counts unless a title or deed shows otherwise
        # (3.6.5(A)(2)(b)).
        if item.share is not None:
            part = item.share * mine / len(item.owners)
        elif ltss and item.kind in ACCOUNTS and item.other_owners:
            part = Decimal(1)
            notes.append(f"{label}: a joint account, all of it for LTSS")
        else:
            part = Decimal(mine) / (len(item.owners) + item.other_owners)
        value = (item.value * part).quantize(CENT, rounding=ROUND_DOWN)
        if item.federal_exclusion is not None and self._federally_excluded(t, item, value, label):
            return
        limited = item.time_limited
        if limited is TimeLimitedFunds.HOME_REPAIR_SET_ASIDE:
            # LTSS only, for a year (RICR 3.7.4(A)(9)); otherwise counted as what it is.
            if ltss:
                if item.received_in is None:
                    needed.add(f"when {whose} set the home repair funds aside")
                    return
                after = _months_after(self.ctx.on, item.received_in)
                if after < self.months.number(limited.value):
                    t.repair += value
                    return
        elif limited is not None:
            if item.received_in is None:
                needed.add(f"when {whose} received the {limited.value} funds")
                return
            if _months_after(self.ctx.on, item.received_in) <= self.months.number(limited.value):
                notes.append(f"{label}: {limited.value.replace('_', ' ')}, not counted")
                return
        if self.standard is ResourceStandard.LIS:
            if item.kind in NOT_COUNTED_FOR_LIS:
                notes.append(f"{label}: not counted for Extra Help")
                return
            if item.kind is SsiResourceKind.BURIAL_FUND:
                # Counted, and the Extra Help limit includes the burial allowance.
                t.counted += value
                notes.append(f"{label}: counted {value}")
                return
        how = self.treatment.text(item.kind.value)
        if how == "excluded":
            notes.append(f"{label}: not counted")
        elif how == "counted":
            t.counted += value
            notes.append(f"{label}: counted {value}")
        elif how == "annuity":
            # RICR 3.6.5(A)(2)(a): an annuity that can be surrendered, cashed in or assigned is
            # revocable and counts, in its accumulation phase; one in its payout phase that can
            # only be commuted is excluded. One that can't be turned into cash isn't a resource
            # (416.1201(a)).
            if item.annuity_phase is None or item.can_be_surrendered is None:
                needed.add(f"the phase of {whose}'s annuity and whether it can be surrendered")
            elif item.can_be_surrendered:
                t.counted += value
                notes.append(f"{label}: can be cashed in, counted {value}")
            else:
                notes.append(
                    f"{label}: {item.annuity_phase.value}, can't be cashed in, not counted"
                )
        elif how == "trust":
            self._trust(t, item, value, label, whose)
        elif how == "retirement":
            if t.exclude_pensions and not set(item.owners) & set(self.applicants):
                notes.append(f"{label}: pension funds of a spouse or parent, not counted")
            elif item.retirement_access is None:
                needed.add(f"what {whose} can draw from the retirement fund")
            elif item.retirement_access is RetirementAccess.LUMP_SUM_AVAILABLE:
                t.counted += value
                notes.append(f"{label}: counted {value}")
            else:
                notes.append(f"{label}: not counted, {item.retirement_access.value}")
        elif how == "home":
            if ltss and item.spouse_or_dependent_lives_there:
                # 1917(f)(2); 50-00-6 6.5.3(B)(1)(a)(5): whatever its equity.
                notes.append(f"{label}: a spouse or dependent lives there, not counted")
            elif item.principal_residence is None:
                needed.add(f"whether {whose} lives in the home or means to return to it")
            elif not item.principal_residence:
                t.counted += value
                notes.append(f"{label}: not the home, counted {value}")
            elif ltss and value > self.home_equity:
                # 1917(f)(1); 50-00-6 6.5.3(B)(1): over the equity limit the home is not excluded.
                t.counted += value
                notes.append(f"{label}: equity over {self.home_equity}, counted {value}")
            else:
                t.homes.append(value)
        elif how == "real_property":
            if item.use is None:
                needed.add(f"what {whose}'s other real property is used for")
            elif item.use is PropertyUse.BUSINESS:
                notes.append(f"{label}: business property, not counted")
            elif item.use is PropertyUse.OTHER:
                t.counted += value
                notes.append(f"{label}: counted {value}")
            elif item.annual_net_income is None:
                needed.add(f"the net annual income of {whose}'s property")
            elif item.annual_net_income >= self.rate * min(
                value, self.amounts.number("income_producing_property")
            ):
                t.income_producing += value
            else:
                t.counted += value
                notes.append(f"{label}: produces too little income, counted {value}")
        elif how == "vehicle":
            if item.used_for_transportation is None:
                needed.add(f"whether {whose}'s vehicle is used for transportation")
            else:
                t.vehicles.append((value, item.used_for_transportation))
        elif how == "life_insurance":
            if item.face_value is None:
                needed.add(f"the face value of {whose}'s life insurance")
            else:
                on = item.insured or item.owners[0]
                t.face[on] += item.face_value
                t.cash_value[on] += value
        elif how == "burial_fund":
            t.burial += value
        else:  # irrevocable_burial; every treatment is checked in tests/test_abd_resources.py
            over = max(value - self.amounts.number("irrevocable_burial_contract"), ZERO)
            t.counted += over
            notes.append(f"{label}: counted {over}")

    def _federally_excluded(self, t: _Tally, item: SsiResource, value: Decimal, label: str) -> bool:
        """Whether a federal exclusion leaves the item out (210-RICR-40-00-3 section 3.8)."""
        key = item.federal_exclusion
        assert key is not None  # noqa: S101
        whose = " and ".join(item.owners)
        if self.federal("federal_exclusions").text(key.value) == "identifiable":
            if item.kept_identifiable is None:
                self.needed.add(f"whether {whose}'s {key.value} funds are kept apart")
                return True
            if not item.kept_identifiable:
                self.notes.append(f"{label}: {key.value} not kept apart, counted as what it is")
                return False
        months = self.federal("federal_exclusion_months").value
        assert isinstance(months, dict)  # noqa: S101 (a table)
        if key.value in months:
            if item.received_in is None:
                self.needed.add(f"when {whose} received the {key.value} funds")
                return True
            if _months_after(self.ctx.on, item.received_in) > Decimal(months[key.value]):
                self.notes.append(f"{label}: {key.value} kept too long, counted as what it is")
                return False
        caps = self.federal("federal_exclusion_yearly_caps").value
        assert isinstance(caps, dict)  # noqa: S101 (a table)
        if key.value in caps:
            room = max(Decimal(caps[key.value]) - t.capped[key.value], ZERO)
            excluded = min(room, value)
            t.capped[key.value] += excluded
            t.counted += value - excluded
            self.notes.append(f"{label}: {key.value}, {excluded} not counted")
            return True
        self.notes.append(f"{label}: {key.value}, not counted")
        return True

    def _trust(self, t: _Tally, item: SsiResource, value: Decimal, label: str, whose: str) -> None:
        """A trust (1917(d), 1613(e); 416.1201; 50-00-6 sections 6.11.2, 6.11.3)."""
        if item.trust_exception is not None:
            self.notes.append(f"{label}: {item.trust_exception.value} trust, not counted")
        elif item.trust_own_assets is None:
            self.needed.add(f"whether {whose}'s trust was funded with their own assets")
        elif item.trust_own_assets:
            if item.trust_revocable is None:
                self.needed.add(f"whether {whose}'s trust can be revoked")
            elif item.trust_revocable:
                t.counted += value
                self.notes.append(f"{label}: revocable, counted {value}")
            elif item.trust_payable is None:
                self.needed.add(f"how much of {whose}'s trust could be paid to or for them")
            else:
                paid = min(item.trust_payable, value)
                t.counted += paid
                self.notes.append(f"{label}: irrevocable, what could be paid counted, {paid}")
        elif item.trust_access is None:
            self.needed.add(f"what the terms of {whose}'s trust let them have")
        elif item.trust_access in (TrustAccess.MUST_PAY_BASIC_NEEDS, TrustAccess.MAY_WITHDRAW):
            t.counted += value
            self.notes.append(f"{label}: available for basic needs, counted {value}")
        else:
            self.notes.append(f"{label}: {item.trust_access.value}, not counted")

    def finish(self, t: _Tally, *, home_taken: bool, vehicle_taken: bool) -> tuple[bool, bool]:
        """Apply what is excluded once or up to an amount; return whether a home and a vehicle
        were excluded."""
        notes, amounts = self.notes, self.amounts
        # One home, and one vehicle used for transportation, are excluded whatever their value;
        # when there are more, the most valuable is excluded, as is most to the applicant's
        # advantage.
        homes = sorted(t.homes, reverse=True)
        if homes and not home_taken:
            notes.append(f"home {homes[0]}: not counted")
            homes, home_taken = homes[1:], True
        for other in homes:
            t.counted += other
            notes.append(f"another home {other}: counted")
        vehicles = sorted(t.vehicles, key=lambda v: (v[1], v[0]), reverse=True)
        if vehicles and vehicles[0][1] and not vehicle_taken:
            notes.append(f"vehicle {vehicles[0][0]}: used for transportation, not counted")
            vehicles, vehicle_taken = vehicles[1:], True
        # The equity over the amount of each other vehicle counts (RICR 3.6.5(A)(1)(d)): read for
        # each vehicle rather than for all together, which favors the applicant; SSI counts all
        # of it.
        for equity, _ in vehicles:
            over = max(equity - amounts.number("other_vehicle"), ZERO)
            t.counted += over
            notes.append(f"another vehicle {equity}: counted {over}")
        over = max(t.income_producing - amounts.number("income_producing_property"), ZERO)
        if t.income_producing:
            t.counted += over
            notes.append(f"property producing income {t.income_producing}: counted {over}")
        # Life insurance (RICR 3.6.5(A)(1)(h)(3)): the State's limit and its counting of only the
        # cash value over it are more generous than SSI's $1,500 (416.1230), and are used.
        face_limit = amounts.number("life_insurance_face_value")
        excluded_face = ZERO
        for on in sorted(t.face):
            if t.face[on] <= face_limit:
                notes.append(f"life insurance on {on}, face value {t.face[on]}: not counted")
                if on in t.people:
                    excluded_face += t.face[on]
            else:
                over = max(t.cash_value[on] - face_limit, ZERO)
                t.counted += over
                notes.append(
                    f"life insurance on {on}, cash value {t.cash_value[on]}: counted {over}"
                )
        # Burial funds: an amount per person, less excluded life insurance on their lives
        # (416.1231(b)(5); RICR 3.6.5(A)(1)(f)(1)). A couple's amounts are pooled, as the State's
        # "$3,000 for a couple" says, which favors them.
        if t.burial:
            per_person = amounts.number(
                "burial_fund_per_person_medically_needy"
                if self.standard is ResourceStandard.MEDICALLY_NEEDY
                else "burial_fund_per_person"
            )
            allowed = max(per_person * len(t.people) - excluded_face, ZERO)
            over = max(t.burial - allowed, ZERO)
            t.counted += over
            notes.append(f"burial funds {t.burial}: counted {over}")
        if t.repair:
            # RICR 3.7.4(A)(9): up to an amount, for a year.
            over = max(t.repair - amounts.number("home_repair_set_aside"), ZERO)
            t.counted += over
            notes.append(f"home repair set-aside {t.repair}: counted {over}")
        return home_taken, vehicle_taken


def _limits(ctx: RuleContext, standard: ResourceStandard) -> ParameterValue:
    if standard in (ResourceStandard.EAD, ResourceStandard.MEDICALLY_NEEDY):
        return ctx.parameter("abd.resources.limits")
    if standard is ResourceStandard.LTSS:
        return ctx.parameter("ltss.resource_limit")
    if standard is ResourceStandard.LIS:
        return ctx.parameter("lis.resource_limits")
    return ctx.parameter("msp.resource_limits")


def _limit(limits: ParameterValue, standard: ResourceStandard, couple: bool) -> Decimal:
    if standard is ResourceStandard.LTSS:
        return limits.number()
    if standard is ResourceStandard.LIS:
        return limits.number("couple" if couple else "individual")
    return limits.number(f"{standard.value}_{'couple' if couple else 'individual'}")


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
    are left out for some months after they arrive, and payments that other federal laws exclude
    are left out as those laws say. A jointly owned resource counts for the applicant's share,
    and not at all when a co-owner blocks its sale. A couple who both apply have their resources
    counted together against the couple's limit.

    An annuity counts if it can be cashed in. A trust funded with the person's own money counts
    if it can be revoked, and otherwise for what could be paid to them; a trust funded by others
    counts only if its terms make it available for basic needs; trusts for people with
    disabilities that federal law sets apart don't count.

    The resources of a spouse at home who isn't applying are counted with the applicant's against
    the couple's limit. A parent's resources over the parent's own limit are deemed to a child,
    shared among the children who apply.

    For long-term services and supports, a joint account counts in full, the home counts if its
    equity is over a limit unless a spouse or dependent lives there, and a spouse at home keeps
    half the couple's resources, within a minimum and a maximum, before the rest is compared with
    the applicant's limit. Where the State's and the federal rules differ, the reading that
    favors the applicant is used.
    """
    counter = _Counter(ctx, facts.standard)
    counter.applicants = list(facts.people)
    if facts.standard is ResourceStandard.LTSS:
        counter.home_equity = ctx.parameter("ltss.home_equity_limit").number()
    limits = _limits(ctx, facts.standard)
    who = ctx.input("people", list(facts.people), "derived")
    standard = ctx.input("standard", facts.standard.value, "derived")
    items: list[InputUse] = [who, standard]
    if facts.others:
        items.append(ctx.input("not_applying", list(facts.others), "derived"))
    for name in (
        "applicant_age",
        "children_sharing_deemed_resources",
        "couple_total_at_continuous_start",
        "csra_ordered",
        "ltc_partnership_disregard",
    ):
        given = getattr(facts, name)
        if given not in (None, 1, ZERO) or (name == "applicant_age" and given is not None):
            items.append(ctx.input(name, given, EvidenceSource.SELF_ATTESTED))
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
    notes, needed = counter.notes, counter.needed
    parents = list(facts.ineligible_parents)
    if parents:
        if facts.applicant_age is None:
            needed.add(f"{facts.people[0]}'s age")
        elif facts.applicant_age >= 18:
            notes.append(f"{facts.people[0]} is 18 or older: no parent's resources deemed")
            parents = []
    together = list(facts.people)
    spouse = facts.ineligible_spouse or facts.community_spouse
    if spouse:
        together.append(spouse)
    own = _Tally(together, exclude_pensions=facts.ineligible_spouse is not None)
    for item in facts.resources:
        if set(item.owners) & set(together):
            counter.item(own, item)
    deemed = ZERO
    if not needed:
        home, vehicle = counter.finish(own, home_taken=False, vehicle_taken=False)
        if parents:
            # 416.1202(b); RICR 1.11.7(A)(3): each counted with their own exclusions, but one
            # home and one vehicle for the family; the child's own are excluded first, which
            # favors the child. Only what is over the parents' limit is deemed, shared equally.
            theirs = _Tally(parents, exclude_pensions=True)
            for item in facts.resources:
                if not set(item.owners) & set(together):
                    counter.item(theirs, item)
            counter.finish(theirs, home_taken=home, vehicle_taken=vehicle)
            parents_limit = _limit(limits, facts.standard, len(parents) == 2)
            over = max(theirs.counted - parents_limit, ZERO)
            deemed = (over / facts.children_sharing_deemed_resources).quantize(
                CENT, rounding=ROUND_DOWN
            )
            notes.append(
                f"parents' resources {theirs.counted}, over {parents_limit}: {deemed} deemed"
            )
    if needed:
        missing = ctx.derive("facts_needed", lambda *_: sorted(needed), *items)
        unknown = ctx.derive("countable_resources", lambda *_: None, *items)
        return ctx.establish("Countable resources (SSI method)", unknown, missing)

    counted = own.counted + deemed
    extra: list[InputUse] = []
    if facts.standard is ResourceStandard.LTSS:
        if facts.community_spouse:
            # 1924(c); 50-00-6 6.5.2(D): half the couple's resources when continuous LTSS began,
            # within the community spouse resource standard, or more if a court or hearing says.
            spousal = ctx.parameter("ltss.community_spouse_resource_standard")
            basis = facts.couple_total_at_continuous_start
            share = ((counted if basis is None else basis) / 2).quantize(CENT, rounding=ROUND_DOWN)
            allowance = max(spousal.number("minimum"), min(share, spousal.number("maximum")))
            if facts.csra_ordered is not None:
                allowance = max(allowance, facts.csra_ordered)
            notes.append(f"couple's resources {counted}: {allowance} kept by the spouse")
            extra.append(ctx.derive("community_spouse_allowance", lambda *_: allowance, *items))
            counted = max(counted - allowance, ZERO)
        if facts.ltc_partnership_disregard:
            # 50-00-6 6.5.3(B)(4): after the spouse's allowance, which favors the applicant.
            notes.append(f"long-term care partnership benefits {facts.ltc_partnership_disregard}")
            counted = max(counted - facts.ltc_partnership_disregard, ZERO)
    if parents:
        extra.append(ctx.derive("deemed_resources", lambda *_: deemed, *items))
    couple = facts.standard is not ResourceStandard.LTSS and (
        len(facts.people) == 2 or facts.ineligible_spouse is not None
    )
    size = "couple" if couple else "individual"
    limit = _limit(limits, facts.standard, couple)
    total = ctx.derive("countable_resources", lambda *_: counted, *items)
    explained = ctx.derive("resources_explained", lambda *_: notes, *items)
    return ctx.all_of(
        "Resource test (SSI method)",
        ctx.establish("Countable resources (SSI method)", total, explained, *extra),
        ctx.compare(
            total,
            "<=",
            limit,
            label=f"Countable resources at or below the {size} limit",
            reason_fail=OVER,
        ),
    )
