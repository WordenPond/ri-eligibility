"""Fact types the T-MSIS Eligible file reports beyond eligibility (#50): docs/architecture/tmsis.md.

Contact, the voluntary demographic questions of section 4302 of the Affordable Care Act, and
enrollment the State's Medicaid program runs outside eligibility (managed care plans, health homes,
pharmacy lock-in, Money Follows the Person, CMMI models, home and community-based services
target groups). Each is recorded by a worker, about the person, valid over the days it holds.

Values are spelled out here, never T-MSIS codes: ``app/tmsis/participation.py`` turns them into
codes, so a registered version doesn't change when CMS's lists do. A question nobody answered is
``None``, never a "no".
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.facts.classification import DataClass, classified
from app.facts.registry import REGISTRY

# Free text that goes into a fixed-length file: no pipe or asterisk, the file's separators.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^|*]+$")]


@REGISTRY.fact_type(
    "phone",
    1,
    "A telephone number to reach the person, and what kind it is. Asked on the application "
    "(42 CFR 435.907) and reported as ELIGIBLE-PHONE-NUM with the home address in the T-MSIS "
    "Eligible file (ELG00004).",
)
class PhoneV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Ten digits, North American numbering: no country code, no punctuation.
    number: str = classified(DataClass.PII, pattern=r"^[2-9][0-9]{2}[2-9][0-9]{6}$")
    kind: Literal["home", "cell", "work", "other"] = classified(DataClass.PII)


ETHNICITIES = ("not_hispanic", "mexican", "puerto_rican", "cuban", "other_hispanic")
RACES = (
    "white",
    "black",
    "american_indian_alaska_native",
    "asian_indian",
    "chinese",
    "filipino",
    "japanese",
    "korean",
    "vietnamese",
    "other_asian",
    "native_hawaiian",
    "guamanian_chamorro",
    "samoan",
    "other_pacific_islander",
    "other",
)
# Races CMS asks to be described in words (RACE-OTHER requirement 2).
RACES_DESCRIBED = frozenset({"other_asian", "other_pacific_islander", "other"})


@REGISTRY.fact_type(
    "race_ethnicity",
    1,
    "Ethnicity and race as the person describes them, in the categories of the HHS data "
    "collection standards under section 4302 of the Affordable Care Act (42 U.S.C. 300kk; HHS "
    "Implementation Guidance, October 2011). Always voluntary: an answer left out is None, and "
    "is reported as 'unspecified'. ``american_indian_alaska_native_definition``: whether the "
    "person is an Indian as 42 CFR 447.50 defines it (a member of a federally recognized tribe, "
    "or eligible for Indian Health Service care), which is not the same as the race.",
)
class RaceEthnicityV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ethnicity: (
        list[Literal["not_hispanic", "mexican", "puerto_rican", "cuban", "other_hispanic"]] | None
    ) = classified(DataClass.PII, default=None, min_length=1, max_length=5)
    ethnicity_other: Annotated[Text, StringConstraints(max_length=25)] | None = classified(
        DataClass.PII, default=None
    )
    race: (
        list[
            Literal[
                "white",
                "black",
                "american_indian_alaska_native",
                "asian_indian",
                "chinese",
                "filipino",
                "japanese",
                "korean",
                "vietnamese",
                "other_asian",
                "native_hawaiian",
                "guamanian_chamorro",
                "samoan",
                "other_pacific_islander",
                "other",
            ]
        ]
        | None
    ) = classified(DataClass.PII, default=None, min_length=1, max_length=15)
    race_other: Annotated[Text, StringConstraints(max_length=25)] | None = classified(
        DataClass.PII, default=None
    )
    american_indian_alaska_native_definition: bool | None = classified(DataClass.PII, default=None)

    @model_validator(mode="after")
    def _described(self) -> Self:
        ethnicity, race = self.ethnicity or [], self.race or []
        if len(set(ethnicity)) != len(ethnicity) or len(set(race)) != len(race):
            raise ValueError("each answer once")
        if "not_hispanic" in ethnicity and len(ethnicity) > 1:
            raise ValueError("not Hispanic, or one or more Hispanic origins")
        if ("other_hispanic" in ethnicity) != (self.ethnicity_other is not None):
            raise ValueError("ethnicity_other describes another Hispanic origin, and only that")
        if bool(RACES_DESCRIBED & set(race)) != (self.race_other is not None):
            raise ValueError("race_other describes another race, and only that")
        return self


@REGISTRY.fact_type(
    "race_ethnicity",
    2,
    "Version 1, and ``declined``: they were asked and chose not to say, which is not the same as "
    "nobody having asked or answered (None). SNAP asks the applicant (7 CFR 272.6(g)), Medicaid "
    "everyone. Answering is voluntary, never by observation, and no rule reads it.",
)
class RaceEthnicityV2(RaceEthnicityV1):
    # Each is one more answer than version 1 has.
    ethnicity: (
        list[
            Literal[
                "not_hispanic", "mexican", "puerto_rican", "cuban", "other_hispanic", "declined"
            ]
        ]
        | None
    ) = classified(DataClass.PII, default=None, min_length=1, max_length=5)  # type: ignore[assignment]
    race: (
        list[
            Literal[
                "white",
                "black",
                "american_indian_alaska_native",
                "asian_indian",
                "chinese",
                "filipino",
                "japanese",
                "korean",
                "vietnamese",
                "other_asian",
                "native_hawaiian",
                "guamanian_chamorro",
                "samoan",
                "other_pacific_islander",
                "other",
                "declined",
            ]
        ]
        | None
    ) = classified(DataClass.PII, default=None, min_length=1, max_length=15)  # type: ignore[assignment]

    @model_validator(mode="after")
    def _declined(self) -> Self:
        if any(
            "declined" in said and len(said) > 1 for said in (self.ethnicity or [], self.race or [])
        ):
            raise ValueError("someone who chose not to say gave no other answer")
        return self


@REGISTRY.fact_type(
    "race_ethnicity",
    3,
    "Version 2, and ``asked_by``: the programs that asked. What SNAP obtained may be given only to "
    "those 7 CFR 272.1(c)(1) lists, so whoever sends the answer on has to know. None: recorded "
    "before that was kept, and never taken to be Medicaid's.",
)
class RaceEthnicityV3(RaceEthnicityV2):
    asked_by: list[Literal["medicaid", "snap"]] | None = classified(
        DataClass.PII, default=None, min_length=1, max_length=2
    )

    @model_validator(mode="after")
    def _asked(self) -> Self:
        if self.asked_by is None:
            return self
        if len(set(self.asked_by)) != len(self.asked_by):
            raise ValueError("each program once")
        if not (self.race or self.ethnicity) and (
            self.american_indian_alaska_native_definition is None
        ):
            raise ValueError("an answer, not only who asked for it")
        return self


@REGISTRY.fact_type(
    "functional_disability",
    1,
    "The six disability questions of the HHS data collection standards under section 4302 of the "
    "Affordable Care Act (42 U.S.C. 300kk; HHS Implementation Guidance, October 2011, from the "
    "American Community Survey): serious difficulty hearing, seeing, concentrating or deciding, "
    "walking, dressing or bathing, doing errands alone. Always voluntary, each answer None until "
    "given. A disability finding for eligibility is `disability`, a separate record.",
)
class FunctionalDisabilityV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hearing: bool | None = classified(DataClass.PHI, default=None)
    seeing: bool | None = classified(DataClass.PHI, default=None)
    cognitive: bool | None = classified(DataClass.PHI, default=None)
    # The last three are asked of people 5 or older (and errands, 15 or older), as in the ACS.
    walking: bool | None = classified(DataClass.PHI, default=None)
    self_care: bool | None = classified(DataClass.PHI, default=None)
    errands: bool | None = classified(DataClass.PHI, default=None)


PLAN_TYPES = (
    "comprehensive_mco",
    "traditional_pccm",
    "pccm_entity",
    "health_insuring_organization",
    "medical_pihp",
    "medical_pahp",
    "long_term_care_pihp",
    "mental_health_pihp",
    "mental_health_pahp",
    "substance_use_pihp",
    "substance_use_pahp",
    "mental_health_substance_use_pihp",
    "mental_health_substance_use_pahp",
    "dental_pahp",
    "transportation_pahp",
    "disease_management_pahp",
    "pace",
    "pharmacy_pahp",
    "ltss_mental_health_pihp",
    "other",
    "accountable_care_organization",
    "integrated_care_for_dual_eligibles",
)


@REGISTRY.fact_type(
    "managed_care_enrollment",
    1,
    "Enrollment in a managed care plan, from the day it starts to the day after it ends (42 CFR "
    "438.2, 438.54; RI Comprehensive Demonstration 11-W-00242/1). ``plan_id``: the State's "
    "number for the plan, as the managed care plan file reports it; ``plan_type``: the kind of "
    "plan in 42 CFR 438.2's terms, as CMS lists them for MANAGED-CARE-PLAN-TYPE.",
)
class ManagedCareEnrollmentV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: Annotated[Text, StringConstraints(max_length=12)] = classified(DataClass.PHI)
    plan_type: Literal[
        "comprehensive_mco",
        "traditional_pccm",
        "pccm_entity",
        "health_insuring_organization",
        "medical_pihp",
        "medical_pahp",
        "long_term_care_pihp",
        "mental_health_pihp",
        "mental_health_pahp",
        "substance_use_pihp",
        "substance_use_pahp",
        "mental_health_substance_use_pihp",
        "mental_health_substance_use_pahp",
        "dental_pahp",
        "transportation_pahp",
        "disease_management_pahp",
        "pace",
        "pharmacy_pahp",
        "ltss_mental_health_pihp",
        "other",
        "accountable_care_organization",
        "integrated_care_for_dual_eligibles",
    ] = classified(DataClass.PHI)


CHRONIC_CONDITIONS = (
    "mental_health",
    "substance_use",
    "asthma",
    "diabetes",
    "heart_disease",
    "overweight",
    "hiv_aids",
    "other",
)


@REGISTRY.fact_type(
    "health_home",
    1,
    "Participation in a health home under a State plan amendment (Social Security Act 1945): the "
    "amendment's name, the health home that serves the person and since when, its provider "
    "number if one is assigned, and the chronic conditions that qualify the person "
    "(1945(h)(2)), as CMS lists them for HEALTH-HOME-CHRONIC-CONDITION.",
)
class HealthHomeV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spa_name: Annotated[Text, StringConstraints(max_length=100)] = classified(DataClass.PHI)
    entity_name: Annotated[Text, StringConstraints(max_length=100)] = classified(DataClass.PHI)
    provider_number: Annotated[Text, StringConstraints(max_length=30)] | None = classified(
        DataClass.PHI, default=None
    )
    conditions: list[
        Literal[
            "mental_health",
            "substance_use",
            "asthma",
            "diabetes",
            "heart_disease",
            "overweight",
            "hiv_aids",
            "other",
        ]
    ] = classified(DataClass.PHI, min_length=1, max_length=8)
    other_condition: Annotated[Text, StringConstraints(max_length=50)] | None = classified(
        DataClass.PHI, default=None
    )

    @model_validator(mode="after")
    def _described(self) -> Self:
        if len(set(self.conditions)) != len(self.conditions):
            raise ValueError("each condition once")
        if ("other" in self.conditions) != (self.other_condition is not None):
            raise ValueError("other_condition describes another condition, and only that")
        return self


@REGISTRY.fact_type(
    "pharmacy_lock_in",
    1,
    "A restriction of the person to one provider for some services, after finding they used "
    "them more than medically necessary (42 CFR 431.54(e)): the provider's number, its type and "
    "the services restricted, as CMS's provider type and type of service codes "
    "(LOCKIN-PROV-TYPE, LOCKED-IN-SRVCS). The codes are checked against CMS's lists when "
    "recorded; CMS ended every type of service code on September 30, 2026, so a lock-in from "
    "then on names no services.",
)
class PharmacyLockInV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_number: Annotated[Text, StringConstraints(max_length=30)] = classified(DataClass.PHI)
    provider_type: str = classified(DataClass.PHI, pattern=r"^[0-9]{2}$")
    services: list[Annotated[str, StringConstraints(pattern=r"^[0-9]{3}$")]] = classified(
        DataClass.PHI, default=[], max_length=20
    )

    @model_validator(mode="after")
    def _once(self) -> Self:
        if len(set(self.services)) != len(self.services):
            raise ValueError("each service once")
        return self


@REGISTRY.fact_type(
    "money_follows_the_person",
    1,
    "Participation in the Money Follows the Person demonstration (Deficit Reduction Act of 2005, "
    "section 6071, as extended): the institution the person moved from, the residence they "
    "moved to, whether they live with family, and when it ends, why, and if they went back to "
    "an institution, the reason. The values are CMS's for the MFP-* elements.",
)
class MoneyFollowsThePersonV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lives_with_family: bool = classified(DataClass.PHI)
    institution: Literal["nursing_facility", "icf_iid", "imd", "hospital", "other"] = classified(
        DataClass.PHI
    )
    residence: Literal[
        "home_owned_by_participant",
        "home_owned_by_family",
        "apartment",
        "assisted_living_apartment",
        "group_home",
    ] = classified(DataClass.PHI)
    ended_reason: (
        Literal[
            "completed_365_days",
            "suspended_eligibility",
            "reinstitutionalized",
            "died",
            "moved",
            "no_longer_needed",
            "other",
        ]
        | None
    ) = classified(DataClass.PHI, default=None)
    reinstitutionalized_reason: (
        Literal[
            "hospitalization_then_rehabilitation",
            "cognitive_decline",
            "health_decline",
            "mental_health_decline",
            "lost_housing",
            "lost_caregiver",
            "requested",
            "lacked_community_services",
        ]
        | None
    ) = classified(DataClass.PHI, default=None)

    @model_validator(mode="after")
    def _why(self) -> Self:
        back = self.ended_reason == "reinstitutionalized"
        if self.reinstitutionalized_reason is not None and not back:
            raise ValueError("a reason to go back to an institution only if the person did")
        return self


@REGISTRY.fact_type(
    "demonstration_1115a",
    1,
    "Participation in a model of the Center for Medicare and Medicaid Innovation (Social "
    "Security Act 1115A): the model's name.",
)
class Demonstration1115aV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_name: Annotated[Text, StringConstraints(max_length=100)] = classified(DataClass.PHI)


HCBS_CONDITIONS = (
    "aged",
    "physical_disability",
    "intellectual_disability",
    "autism",
    "developmental_disability",
    "mental_illness",
    "brain_injury",
    "hiv_aids",
    "medically_fragile",
    "other_disability",
)


@REGISTRY.fact_type(
    "hcbs_condition",
    1,
    "The target groups through which the person gets home and community-based services outside "
    "a health home (Social Security Act 1915(c), (i), (j), (k); 42 CFR 441.301(b)(6), 441.710), "
    "as CMS lists them for HCBS-CHRONIC-CONDITION-NON-HEALTH-HOME-CODE.",
)
class HcbsConditionV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conditions: list[
        Literal[
            "aged",
            "physical_disability",
            "intellectual_disability",
            "autism",
            "developmental_disability",
            "mental_illness",
            "brain_injury",
            "hiv_aids",
            "medically_fragile",
            "other_disability",
        ]
    ] = classified(DataClass.PHI, min_length=1, max_length=10)

    @model_validator(mode="after")
    def _once(self) -> Self:
        if len(set(self.conditions)) != len(self.conditions):
            raise ValueError("each condition once")
        return self


@REGISTRY.fact_type(
    "rhp_category",
    1,
    "Which Rhody Health Partners rate cell an adult with a disability belongs to, as the State's "
    "assessment found: an intellectual disability, a severe and persistent mental illness, or "
    "another disability (Milliman, SFY 2024 Capitation Rate Certification, Figure 4: RHP - ID, "
    "RHP - SPMI, RHP - Other Disabled; 210-RICR-30-05-2 section 2.18). Sent to the plan only as "
    "the pay level of the Rhody Health Partners 834 (#51). One at a time: a new finding replaces "
    "the one before it.",
)
class RhpCategoryV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Literal["intellectual_disability", "serious_mental_illness", "other"] = classified(
        DataClass.PHI
    )
