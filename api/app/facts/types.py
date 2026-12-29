"""Built-in fact types. Import this module to register them on :data:`REGISTRY`.

Facts that are queried heavily or used across programs get typed tables instead
(income, resources, immigration status, ...: #14, #15). These are the generic ones.

In the SNAP types (#113), an answer nobody has given is ``None`` or has no fact at all, never a
"no". Values are spelled out here rather than taken from an enum the rules use: a registered
version must not change when the rules do.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.facts.classification import DataClass, classified
from app.facts.registry import REGISTRY


@REGISTRY.fact_type(
    "pregnancy",
    1,
    "Pregnancy. A pregnant woman's MAGI household counts her plus the number of children "
    "expected (42 CFR 435.603(b)).",
)
class PregnancyV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_due_date: date = classified(DataClass.PHI)
    number_expected: int = classified(DataClass.PHI, default=1, ge=1, le=8)


@REGISTRY.fact_type(
    "student_status",
    1,
    "School enrollment. Used by SNAP student eligibility (7 CFR 273.5) and the MAGI "
    "full-time-student age option (42 CFR 435.603(f)(3)(iv)).",
)
class StudentStatusV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["secondary", "post_secondary"] = classified(DataClass.PII)
    enrollment: Literal["full_time", "half_time", "less_than_half_time"] = classified(DataClass.PII)
    school_name: str | None = classified(DataClass.PII, default=None, max_length=200)


@REGISTRY.fact_type(
    "student_status",
    2,
    "School, college or training, or that the person is not enrolled, with what exempts a "
    "student from the SNAP student rule. Used by SNAP student eligibility (7 CFR 273.5; "
    "218-RICR-20-00-1 section 1.4.13), the SNAP work rules (7 CFR 273.7(b)(1)(viii)) and the "
    "MAGI full-time-student age option (42 CFR 435.603(f)(3)(iv)).",
)
class StudentStatusV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enrollment: Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"] = (
        classified(DataClass.PII)
    )
    level: Literal["secondary", "post_secondary"] | None = classified(DataClass.PII, default=None)
    school_name: str | None = classified(DataClass.PII, default=None, max_length=200)
    work_study: bool | None = classified(DataClass.PII, default=None)
    on_the_job_training: bool | None = classified(DataClass.PII, default=None)
    # Placed there by an employment and training program.
    training_program_placement: bool | None = classified(DataClass.PII, default=None)
    adequate_child_care: bool | None = classified(DataClass.PII, default=None)

    @model_validator(mode="after")
    def _level_when_enrolled(self) -> Self:
        if (self.level is None) != (self.enrollment == "not_enrolled"):
            raise ValueError("give the level of someone enrolled, and only then")
        return self


@REGISTRY.fact_type(
    "immigration_history",
    1,
    "What a lawful permanent resident answered about earlier statuses and the conditions under "
    "which SNAP lets a permanent resident take part (8 U.S.C. 1612(a)(2); 7 CFR 273.4(a)(6); "
    "218-RICR-20-00-1 section 1.4.2(D)). An empty list, no date or false means they were asked "
    "and it does not apply.",
)
class ImmigrationHistoryV1(BaseModel):
    """Every field is required, so that nothing left out is taken for a "no"."""

    model_config = ConfigDict(extra="forbid")

    earlier_statuses: list[
        Literal[
            "refugee",
            "asylee",
            "withholding_of_removal",
            "cuban_haitian_entrant",
            "cofa_migrant",
            "parolee",
            "conditional_entrant",
            "battered_noncitizen",
            "trafficking_victim",
            "amerasian",
            "special_immigrant_visa",
            "american_indian_born_abroad",
            "temporary_protected_status",
            "deferred_action",
            "nonimmigrant",
            "other_lawfully_present",
            "undocumented",
        ]
    ] = classified(DataClass.PII)
    # In a qualified status since then, when it began before permanent residence.
    qualified_since: date | None = classified(DataClass.PII)
    groups: list[Literal["american_indian_born_abroad", "hmong_or_highland_lao"]] = classified(
        DataClass.PII
    )
    # Themselves, a spouse or (for a child) a parent: a veteran or on active duty.
    military_connection: bool = classified(DataClass.PII)
    lawfully_residing_on_august_22_1996: bool = classified(DataClass.PII)


@REGISTRY.fact_type(
    "immigration_status_declined",
    1,
    "The household chose not to give this person's citizenship or immigration status. They "
    "cannot take part in SNAP, nobody asks again, and the others can still get it (7 CFR "
    "273.4(b)(2), 273.2(f)(1)(ii)(A); 218-RICR-20-00-1 section 1.4.2(B), (D)(5)). A status "
    "itself is never a fact of this kind.",
)
class ImmigrationStatusDeclinedV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declined: Literal[True] = classified(DataClass.PII)


@REGISTRY.fact_type(
    "ssn_status",
    1,
    "Why a person has no Social Security number on record: they applied for one, have good "
    "cause, or would not give or apply for one (7 CFR 273.6; 218-RICR-20-00-1 section 1.4.12). "
    "A number itself is a person identifier, never a fact of this kind.",
)
class SsnStatusV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["applied", "good_cause", "refused"] = classified(DataClass.PII)


@REGISTRY.fact_type(
    "disability_benefit",
    1,
    "A benefit or finding that makes a person disabled for SNAP (7 CFR 271.2; 218-RICR-20-00-1 "
    "section 1.4.11(A)). 'none' means they were asked and receive none of them.",
)
class DisabilityBenefitV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    benefit: Literal[
        "none",
        "ssi",
        "social_security_disability",
        "state_supplement",
        "disability_medicaid",
        "disability_gpa",
        "government_disability_retirement",
        "va_total_disability",
        "va_aid_and_attendance",
        "va_survivor_with_disability",
        "railroad_disability",
    ] = classified(DataClass.PHI)


@REGISTRY.fact_type(
    "snap_living_situation",
    1,
    "How a person lives with the others in the home, and in what kind of place, for the SNAP "
    "household (7 CFR 273.1(b); 218-RICR-20-00-1 section 1.2). 'institution': it provides most "
    "of their meals. 'exempt_facility': one of the kinds whose residents may still take part "
    "(273.1(b)(7)(vi)). Never record which kind: it can reveal treatment or a shelter.",
)
class SnapLivingSituationV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arrangement: Literal[
        "none", "boarder", "foster", "roomer", "live_in_attendant", "commercial_boarding_house"
    ] = classified(DataClass.PII)
    pays_reasonable_board: bool | None = classified(DataClass.PII, default=None)
    # The household has asked to include a boarder or a foster child.
    joins_household: bool = classified(DataClass.PII, default=False)
    place: Literal["home", "institution", "exempt_facility"] | None = classified(
        DataClass.PII, default=None
    )


@REGISTRY.fact_type(
    "snap_living_situation",
    2,
    "How a person lives with the others in the home, and in what kind of place, for the SNAP "
    "household (7 CFR 273.1(b); 218-RICR-20-00-1 section 1.2). 'institution': it provides most "
    "of their meals. 'exempt_facility': one of the kinds whose residents may still take part "
    "(273.1(b)(7)(vi)). Never record which kind: it can reveal treatment or a shelter. "
    "'joins_household': whether the household asks to include a boarder or someone in foster "
    "care (273.1(b)(3)(ii), (4)). Null: nobody has asked it.",
)
class SnapLivingSituationV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arrangement: Literal[
        "none", "boarder", "foster", "roomer", "live_in_attendant", "commercial_boarding_house"
    ] = classified(DataClass.PII)
    pays_reasonable_board: bool | None = classified(DataClass.PII, default=None)
    joins_household: bool | None = classified(DataClass.PII, default=None)
    place: Literal["home", "institution", "exempt_facility"] | None = classified(
        DataClass.PII, default=None
    )


@REGISTRY.upgrade("snap_living_situation", 2)
def _a_no_may_be_no_answer(attributes: dict[str, Any]) -> dict[str, Any]:
    """Version 1 held ``false`` as well when nobody had asked the household."""
    return attributes | {"joins_household": attributes.get("joins_household") or None}


@REGISTRY.fact_type(
    "snap_disqualification",
    1,
    "The result of checking whether a person is disqualified from SNAP (7 CFR 273.11(c)(1), "
    "273.16(i)(4)(i); 218-RICR-20-00-1 sections 1.2.5(A)(2), 1.9). An empty list means they "
    "were checked and are not.",
)
class SnapDisqualificationV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    disqualifications: list[
        Literal[
            "intentional_program_violation",
            "work_requirement",
            "fleeing_felon",
            "felony_not_in_compliance",
        ]
    ] = classified(DataClass.PII)


@REGISTRY.fact_type(
    "snap_work_status",
    1,
    "Answers the SNAP work rules need beyond the income on record (7 U.S.C. 2015(d)(2), (o); "
    "7 CFR 273.7(b), 273.24; 218-RICR-20-00-1 sections 1.11.1, 1.11.9). 'other_exemption' "
    "covers treatment programs among others. Never record which: it can reveal treatment.",
)
class SnapWorkStatusV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unfit: bool | None = classified(DataClass.PHI, default=None)
    pregnant: bool | None = classified(DataClass.PHI, default=None)
    complying_with_ri_works: bool | None = classified(DataClass.PII, default=None)
    cares_for_incapacitated: bool | None = classified(DataClass.PII, default=None)
    # Receives unemployment benefits, or applied and is meeting their work rules.
    unemployment_claim: bool | None = classified(DataClass.PII, default=None)
    other_exemption: bool | None = classified(DataClass.PHI, default=None)
    # Weekly averages over the month: hours of paid work, of unpaid work or work for goods or
    # services (7 CFR 273.24(a)(2)(ii), (iii)), and in a work program.
    weekly_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=168)
    unpaid_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=168)
    program_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=168)
    workfare: bool | None = classified(DataClass.PII, default=None)
    indian: bool | None = classified(DataClass.PII, default=None)
    waived_area: bool | None = classified(DataClass.PII, default=None)
    # First days of the months used so far, here or in another State.
    countable_months: list[date] | None = classified(DataClass.PII, default=None)
    worked_80_hours_in_30_days: bool | None = classified(DataClass.PII, default=None)
    lost_regaining_work: bool | None = classified(DataClass.PII, default=None)
    extension_months: list[date] = classified(DataClass.PII, default_factory=list)

    @model_validator(mode="after")
    def _extension_answered(self) -> Self:
        if self.lost_regaining_work and "extension_months" not in self.model_fields_set:
            raise ValueError("say which months were already extended, or give an empty list")
        return self


@REGISTRY.fact_type(
    "snap_work_status",
    2,
    "Answers the SNAP work rules need beyond the income on record (7 U.S.C. 2015(d)(2), (o); "
    "7 CFR 273.7, 273.24; 218-RICR-20-00-1 sections 1.11.1, 1.11.5, 1.11.8, 1.11.9). "
    "'other_exemption' covers treatment programs among others. Never record which: it can "
    "reveal treatment. 'sanctioned', 'sanction_kind', 'sanction_occurrence' and "
    "'sanction_violation_date' are a work sanction found on checking (7 CFR 273.7(f), (j)); "
    "null means nobody has checked.",
)
class SnapWorkStatusV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unfit: bool | None = classified(DataClass.PHI, default=None)
    pregnant: bool | None = classified(DataClass.PHI, default=None)
    complying_with_ri_works: bool | None = classified(DataClass.PII, default=None)
    cares_for_incapacitated: bool | None = classified(DataClass.PII, default=None)
    # Receives unemployment benefits, or applied and is meeting their work rules.
    unemployment_claim: bool | None = classified(DataClass.PII, default=None)
    other_exemption: bool | None = classified(DataClass.PHI, default=None)
    # Weekly averages over the month: hours of paid work, of unpaid work or work for goods or
    # services (7 CFR 273.24(a)(2)(ii), (iii)), and in a work program.
    weekly_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=168)
    unpaid_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=168)
    program_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=168)
    workfare: bool | None = classified(DataClass.PII, default=None)
    indian: bool | None = classified(DataClass.PII, default=None)
    waived_area: bool | None = classified(DataClass.PII, default=None)
    # First days of the months used so far, here or in another State.
    countable_months: list[date] | None = classified(DataClass.PII, default=None)
    worked_80_hours_in_30_days: bool | None = classified(DataClass.PII, default=None)
    lost_regaining_work: bool | None = classified(DataClass.PII, default=None)
    extension_months: list[date] = classified(DataClass.PII, default_factory=list)
    # A work sanction (273.7(f), (j); RICR 1.11.5, 1.11.8). ``sanctioned=False``: checked, none
    # found. ``sanction_occurrence``: 1st, 2nd, 3rd or later time this has happened.
    sanctioned: bool | None = classified(DataClass.PII, default=None)
    sanction_kind: Literal["noncompliance", "voluntary_quit", "reduced_hours"] | None = classified(
        DataClass.PII, default=None
    )
    sanction_occurrence: int | None = classified(DataClass.PII, default=None, ge=1)
    sanction_violation_date: date | None = classified(DataClass.PII, default=None)
    sanction_compliance_date: date | None = classified(DataClass.PII, default=None)
    sanction_good_cause: bool | None = classified(DataClass.PII, default=None)
    sanction_exempt: bool | None = classified(DataClass.PII, default=None)

    @model_validator(mode="after")
    def _extension_answered(self) -> Self:
        if self.lost_regaining_work and "extension_months" not in self.model_fields_set:
            raise ValueError("say which months were already extended, or give an empty list")
        return self


@REGISTRY.upgrade("snap_work_status", 2)
def _no_sanction_fields_yet(attributes: dict[str, Any]) -> dict[str, Any]:
    """Version 1 held no work sanction answers."""
    return attributes | {
        "sanctioned": None,
        "sanction_kind": None,
        "sanction_occurrence": None,
        "sanction_violation_date": None,
        "sanction_compliance_date": None,
        "sanction_good_cause": None,
        "sanction_exempt": None,
    }


@REGISTRY.fact_type(
    "energy_assistance",
    1,
    "Whether the household received more than $20 under the Low-Income Home Energy Assistance "
    "Act or a similar program, at its current address, in the month of application or the 12 "
    "months before (7 U.S.C. 2014(e)(6)(C)(iv); 218-RICR-20-00-1 section 1.5.7(C)(2)(c)(1)). "
    "Recorded about the applicant.",
)
class EnergyAssistanceV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    received: bool = classified(DataClass.PII)


@REGISTRY.fact_type(
    "energy_assistance",
    2,
    "Whether the household received more than $20 under the Low-Income Home Energy Assistance "
    "Act or a similar program, at any address, in the month of application or the 12 months "
    'before (7 U.S.C. 2014(e)(6)(C)(iv); 7 CFR 273.9(d)(6)(iii)(D)(3): "regardless of changes '
    'in residence or address"). RICR 1.5.7(C)(1)(a) asks for the current address, which brings '
    "less (C18, #152). Recorded about the applicant.",
)
class EnergyAssistanceV2(BaseModel):
    """The same answer as version 1, about any address. A "no" of version 1 was about the
    current address only; it stays a "no", as nothing was in use then."""

    model_config = ConfigDict(extra="forbid")

    received: bool = classified(DataClass.PII)


@REGISTRY.fact_type(
    "heating_or_cooling",
    1,
    "Whether the household is billed on a regular basis for heat or air conditioning, apart from "
    "its rent or mortgage, when no bill of its own shows that: an electric bill can be for "
    "either (7 CFR 273.9(d)(6)(iii)(D); 218-RICR-20-00-1 section 1.5.7(C)(2)). Recorded about "
    "the applicant.",
)
class HeatingOrCoolingV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    billed: bool = classified(DataClass.PII)


@REGISTRY.fact_type(
    "ri_works_coverage",
    1,
    "Whether the family's RI Works grant covers a person, whoever it is paid to (7 CFR "
    "273.2(j)(2)(i); 218-RICR-20-00-1 section 1.5.1(A)). It still does while the grant is "
    "suspended, being recouped or too small to be paid.",
)
class RiWorksCoverageV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    covered: bool = classified(DataClass.PII)


@REGISTRY.fact_type(
    "identity",
    1,
    "That someone is who they say they are. SNAP verifies it for the person who applies (7 CFR "
    "273.2(f)(1)(vii); 218-RICR-20-00-1 section 1.6.7(A)), and before expedited service nothing "
    "else (273.2(i)(4)(i)(A)). Any document that reasonably shows it will do, so which one it "
    "was is not asked.",
)
class IdentityV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: Literal[True] = classified(DataClass.PII)


@REGISTRY.fact_type(
    "snap_interview",
    1,
    "A SNAP household's interview for an application, held or missed, recorded about the "
    "applicant (#45). An interview is needed before certification and at least every 12 months "
    "(7 CFR 273.2(e)(1), 273.14(b)(3); 218-RICR-20-00-1 sections 1.3.4(A), 1.7(D)(1)); it is by "
    "telephone unless the household asks to come in (1.3.4(A)(4)(a)(1)). A missed one is the "
    "household's to reschedule (273.2(e)(3); 1.3.4(A)(1)). Never what was said in it.",
)
class SnapInterviewV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: uuid.UUID = classified(DataClass.PUBLIC)
    outcome: Literal["held", "missed"] = classified(DataClass.PII)
    on: date = classified(DataClass.PII)
    method: Literal["telephone", "in_person", "home"] = classified(DataClass.PII)


@REGISTRY.fact_type(
    "snap_interview",
    2,
    "A SNAP household's interview for an application, held or missed, or the household getting "
    "in touch after missing one, recorded about the applicant (#45). A household that misses its "
    "interview is told so, and that rescheduling is its to do; if it gets in touch within the 30 "
    "days, a second interview is scheduled, and an application is denied on day 30 for a missed "
    "interview only without such contact (7 CFR 273.2(e)(3), (g)(3), (h)(1)(i)(D); "
    "218-RICR-20-00-1 sections 1.3.4(A)(1), 1.3.7(B), 1.3.8(B)(1)(d)). ``method`` is how an "
    "interview was held or was to be held, and none for a contact. Never what was said.",
)
class SnapInterviewV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: uuid.UUID = classified(DataClass.PUBLIC)
    outcome: Literal["held", "missed", "contacted"] = classified(DataClass.PII)
    on: date = classified(DataClass.PII)
    method: Literal["telephone", "in_person", "home"] | None = classified(
        DataClass.PII, default=None
    )


@REGISTRY.fact_type(
    "snap_household",
    1,
    "Answers about a SNAP household as a whole, recorded about the applicant: a TANF-funded "
    "service it has been authorized (7 CFR 273.2(j)(2); 218-RICR-20-00-1 section 1.5.1(A)(7)), "
    "migrant or seasonal farm work (273.10(f)), whether it is destitute (273.10(e)(3)) "
    "and whether it wants bills averaged (273.10(d)(3)).",
)
class SnapHouseholdV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tanf_funded_service: bool | None = classified(DataClass.PII, default=None)
    farmworker: bool | None = classified(DataClass.PII, default=None)
    destitute: bool | None = classified(DataClass.PII, default=None)
    average_expenses: bool | None = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "msp_answers",
    1,
    "What a Medicare Savings Program application says beyond the Medicare parts on record (#231): "
    "whether the person applies (both spouses may, 210-RICR-40-05-1 section 1.7.2(A)(1)(d)); that "
    "they have no Part A, which no Medicare record can say; that they may buy Part A after "
    "losing it on returning to work (QDWI, Social Security Act 1818A, 1905(s)); that their Part B "
    "is for immunosuppressive drugs only (QMB, 1905(p)(1)(A)); and when they applied for Part D "
    "Extra Help and whether they objected to that being an application for these programs "
    "(1935(a)(4); section 1.7.3(A)(2)).",
)
class MspAnswersV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applying: bool = classified(DataClass.PII)
    without_part_a: bool | None = classified(DataClass.PHI, default=None)
    may_buy_part_a_after_work: bool | None = classified(DataClass.PHI, default=None)
    part_b_immunosuppressive_only: bool | None = classified(DataClass.PHI, default=None)
    extra_help_filed_on: date | None = classified(DataClass.PII, default=None)
    objected_to_msp_application: bool | None = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "msp_answers",
    2,
    "Version 1, and whether an application SSA sent as an Extra Help lead reported no income or "
    "resources (#215): the person stopped at question 3, saying their resources are too high, or "
    "Extra Help was denied because they didn't give SSA what it asked for (CMS SMDL #10-003, "
    "Appendix A). Those figures are then still to be asked, never taken as none.",
)
class MspAnswersV2(MspAnswersV1):
    figures_not_reported: bool | None = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "ead_answers",
    1,
    "What an application for Medicaid for elders and adults with disabilities says beyond the "
    "facts that have their own records (#231): whether the person applies. A spouse living with "
    "the applicant is in the group whether or not they apply (210-RICR-40-05-1 section "
    "1.11.2(A)(2)), and only those who apply are decided.",
)
class EadAnswersV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applying: bool = classified(DataClass.PII)


@REGISTRY.fact_type(
    "ltss_answers",
    1,
    "What an application for Medicaid long-term services and supports says beyond the facts that "
    "have their own records (#231): the setting of the care sought (210-RICR-50-00-1 section "
    "1.4), and the first month before the month of application the applicant asks to cover, if "
    "any (sections 1.9(A)(1)(d), (2)(c)(1), (3)(d)); and that they have neither Part A nor Part "
    "B, which no Medicare record can say (section 1.9(A)(2)(b)(1)). Kept for the applicant; the "
    "spouse, who isn't applying, has ``applying`` false.",
)
class LtssAnswersV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applying: bool = classified(DataClass.PII)
    setting: (
        Literal["nursing_facility", "icf_idd", "long_term_hospital", "home_and_community"] | None
    ) = classified(DataClass.PHI, default=None)
    retroactive_from: date | None = classified(DataClass.PII, default=None)
    without_medicare: bool | None = classified(DataClass.PHI, default=None)


@REGISTRY.fact_type(
    "level_of_care",
    1,
    "The level of care the State's assessment of clinical and functional need found for long-term "
    "services and supports, and who assessed it: EOHHS for nursing facility and hospital levels "
    "and care at home in their place, BHDDH for the ICF/IID level (210-RICR-50-00-1 sections "
    "1.4, 1.8(A)(3)(b)). A finding, not an eligibility flag: the rules decide what it allows.",
)
class LevelOfCareV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["highest", "high", "preventive", "icf_iid", "long_term_hospital"] = classified(
        DataClass.PHI
    )
    assessed_by: Literal["eohhs", "bhddh"] = classified(DataClass.PHI)
    assessed_on: date | None = classified(DataClass.PHI, default=None)


@REGISTRY.fact_type(
    "asset_transfer",
    1,
    "An asset the person gave away or sold, for the transfer-of-assets review of long-term "
    "services and supports (Social Security Act 1917(c); 210-RICR-50-00-6 section 6.6): its equity "
    "value (fair market value less what was owed, 6.3(A)(6), (7)), what was received for it, what "
    "has been given back since (6.6.1(F)), and why it causes no penalty, if a reason was found "
    "(1917(c)(2); 6.6(B)(1)). Valid from the day of the transfer.",
)
class AssetTransferV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    equity_value: Decimal = classified(DataClass.PII, ge=0, max_digits=12, decimal_places=2)
    received: Decimal = classified(
        DataClass.PII, default=Decimal(0), ge=0, max_digits=12, decimal_places=2
    )
    returned: Decimal = classified(
        DataClass.PII, default=Decimal(0), ge=0, max_digits=12, decimal_places=2
    )
    exemption: (
        Literal[
            "home_to_spouse",
            "home_to_child_under_21",
            "home_to_blind_or_disabled_child",
            "home_to_sibling_with_equity",
            "home_to_caregiver_child",
            "to_spouse",
            "to_blind_or_disabled_child",
            "trust_for_disabled_under_65",
            "intended_fair_value",
            "not_to_qualify",
        ]
        | None
    ) = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "ltss_answers",
    2,
    "Version 1, and what the patient share needs that has no record of its own (#231; "
    "210-RICR-50-00-8): whether the application answered those questions; where someone at "
    "home lives and whether they share a room in assisted living (8.6(B)); working with SSI "
    "1619(b) status (8.3); dependent family at home (8.6(D)); an allowance for the community "
    "spouse a court or a hearing ordered (8.6(C)); special needs a court or a taxing authority "
    "approved or ordered, monthly (8.6(A)(2)); and, for a single person in an institution, a "
    "physician's certificate of a likely return home and whether someone lived there at "
    "admission (8.8(A)).",
)
class LtssAnswersV2(LtssAnswersV1):
    share_answered: bool | None = classified(DataClass.PII, default=None)
    hcbs_household: Literal["own", "anothers", "assisted_living"] | None = classified(
        DataClass.PII, default=None
    )
    double_room: bool | None = classified(DataClass.PII, default=None)
    ssi_1619b: bool | None = classified(DataClass.PII, default=None)
    dependent_family: bool | None = classified(DataClass.PII, default=None)
    ordered_spousal_allowance: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    therapeutic_earnings: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    therapeutic_deductions: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    guardianship: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    guardianship_legal: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    guardian_ad_litem: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    settlement_legal_fee: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    settlement: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    ordered_payments: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    home_return_certified: bool | None = classified(DataClass.PHI, default=None)
    someone_at_home: bool | None = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "ltss_answers",
    3,
    "Version 2, for an application filed together with other programs' (#42), whose costs are on "
    "record as those programs count them: the monthly amounts this one asked for itself. Allowable "
    "medical expenses for a spend-down (210-RICR-50-00-2 section 2.6); the applicant's health "
    "insurance premiums, deductibles and co-payments; the shelter costs of the spouse at home and "
    "whether they pay utilities (50-00-8 section 8.6(C)); and the costs of the applicant's own "
    "home (8.8(A)). And what the person couldn't say yet: ``medical_open`` and ``transfers_open`` "
    "are true until someone says what the medical expenses are, or whether assets were given "
    "away. "
    "Neither is ever taken for none.",
)
class LtssAnswersV3(LtssAnswersV2):
    own_costs: bool | None = classified(DataClass.PUBLIC, default=None)
    medical_expenses: Decimal | None = classified(
        DataClass.PHI, default=None, ge=0, max_digits=12, decimal_places=2
    )
    health_coverage_costs: Decimal | None = classified(
        DataClass.PHI, default=None, ge=0, max_digits=12, decimal_places=2
    )
    spouse_shelter_costs: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    spouse_pays_utilities: bool | None = classified(DataClass.PII, default=None)
    home_costs: Decimal | None = classified(
        DataClass.PII, default=None, ge=0, max_digits=12, decimal_places=2
    )
    medical_open: bool | None = classified(DataClass.PII, default=None)
    transfers_open: bool | None = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "snap_resource_use",
    1,
    "What a resource is used for, which decides whether it counts for SNAP (#183; "
    "218-RICR-20-00-1 section 1.5.5(D), (F), (H), (M), (N); 7 CFR 273.8(e), (h)). Stored with the "
    "resource's valuation. Which uses go with which kind of resource, and how each counts, is the "
    "parameter snap.resource_use. 'none': it has none of the uses that kind of resource can have. "
    "'licensed' is asked of vehicles only. A use can reveal a disability or work, so it is PHI.",
)
class SnapResourceUseV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use: (
        Literal[
            "none",
            "lot_for_home",
            "produces_income",
            "essential_to_work",
            "installment_sale",
            "vehicle_upkeep",
            "for_sale",
            "in_probate",
            "vacation_home",
            "farm_vehicle_recent",
            "work_travel",
            "home",
            "transports_disabled",
            "carries_fuel_or_water",
            "minor_commutes",
            "inaccessible_trust",
            "retirement_plan",
            "cannot_be_cashed",
            "funeral_agreement",
            "irrevocable",
            "personal_effects",
            "work_equipment",
            "not_accessible",
            "business_lien",
        ]
        | None
    ) = classified(DataClass.PHI, default=None)
    licensed: bool | None = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "nac_vulnerable_individual",
    1,
    "Whether someone is a vulnerable individual for the National Accuracy Clearinghouse: one who "
    "would be endangered if their information were shared, including someone who says they are "
    "fleeing domestic violence and a resident of a shelter for battered women and children (#37; "
    "7 CFR 272.18(b)(4)(i), (c)(9); 7 CFR 271.2). The person can say so, or the State decides for "
    "someone who doesn't. It never says why: the reason is not asked for. 'vulnerable' false: "
    "asked, and they are not.",
)
class NacVulnerableIndividualV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vulnerable: bool = classified(DataClass.PHI)
    found_by: Literal["self_identified", "state"] | None = classified(DataClass.PHI, default=None)


class NacMatchV1(BaseModel):
    """One match the NAC found: another State where the same person gets SNAP."""

    model_config = ConfigDict(extra="forbid")

    match_id: str = Field(min_length=1, max_length=64)
    state: str = Field(pattern=r"^[A-Z]{2}$")  # never shown or sent to the household (c)(3)(iii)
    months: list[date]  # the first day of each month the other State approved them for
    vulnerable: bool  # the other State flagged them (c)(9)
    initiated_on: date  # resolution started, and the other State told so (c)(3)(i)
    resolution: Literal["not_duplicate", "duplicate"] | None = None
    resolved_on: date | None = None
    shared_on: date | None = None  # the resolution was shared with the other State (c)(3)(iv)
    # The household was given the notice of match results that day; its days to answer run from
    # it (c)(3)(iii)(A). Set by the notice, never by the resolution.
    notice_given_on: date | None = None


@REGISTRY.fact_type(
    "nac_query",
    1,
    "A query of the National Accuracy Clearinghouse about someone on a SNAP application, at "
    "application or when they joined, and the matches it found, each with how it was resolved "
    "(#37; 7 CFR 272.18(c)(2)-(3), (c)(6)). Made only once their Social Security number, the "
    "household's residency and the applicant's identity are verified. The other State is kept "
    "for the record and never shown to the household.",
)
class NacQueryV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: uuid.UUID = classified(DataClass.PUBLIC)
    event: Literal["application", "recertification", "member_add"] = classified(DataClass.PUBLIC)
    queried_on: date = classified(DataClass.PII)
    matches: list[NacMatchV1] = classified(DataClass.PHI)


@REGISTRY.fact_type(
    "magi_answers",
    1,
    "What a MAGI Medicaid application says beyond the facts that have their own records (#42): "
    "whether the person applies (anyone in the household may, 42 CFR 435.907(a)); whether they "
    "care for a dependent child as a caretaker relative (435.4, 435.110); that they have no "
    "Medicare, which no Medicare record can say (435.119(b)(3)); whether they expect to be "
    "required to file a tax return, which decides whether a child's or a dependent's income "
    "counts (435.603(d)(2)); and whether they are an Indian eligible for services from the Indian "
    "Health Service, a tribe or an urban Indian organization, which keeps an adult's 12-month "
    "renewal (Social Security Act 1902(e)(14)(L)(ii), 1902(xx)(9)(A)(ii)(II)).",
)
class MagiAnswersV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applying: bool = classified(DataClass.PII)
    caretaker_relative: bool | None = classified(DataClass.PII, default=None)
    without_medicare: bool | None = classified(DataClass.PHI, default=None)
    required_to_file: bool | None = classified(DataClass.PII, default=None)
    indian_health_eligible: bool | None = classified(DataClass.PII, default=None)


@REGISTRY.fact_type(
    "income_data",
    1,
    "A person's monthly income as an electronic data source found it when asked during a MAGI, "
    "MSP, EAD, LTSS or SNAP application (42 CFR 435.948, 435.949; 210-RICR-30-00-5.9(A); 7 CFR "
    "272.8(a)(1)(i), 273.2(f)(9)): 0 when it found none. Kept "
    "apart from the income the person reported, so nothing is counted twice; the rules compare "
    "the two (magi.income_compatibility). The source is the evidence source of the record "
    "(state wage data, The Work Number); federal tax information is never kept here.",
)
class IncomeDataV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monthly_amount: Decimal = classified(DataClass.PII, ge=0, max_digits=12, decimal_places=2)
    asked_on: date = classified(DataClass.PII)


@REGISTRY.fact_type(
    "income_explanation",
    1,
    "The reasonable explanation a person gave for a difference between the income they reported "
    "and the income electronic data found, one of those Rhode Island accepts "
    "(210-RICR-30-00-5.10(B)); with it, eligibility is based on what they reported.",
)
class IncomeExplanationV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explanation: Literal[
        "lost_job",
        "decrease_in_hours",
        "multiple_employers",
        "self_employed",
        "do_not_file_taxes",
        "have_not_filed_taxes_yet",
        "homeless",
        "domestic_violence",
        "natural_disaster",
        "fluctuating_income",
        "commissions",
        "capital_gains",
        "dividends",
        "royalties",
        "seasonal_worker",
        "divorce_or_marriage",
        "death_in_family",
        "identity_theft",
    ] = classified(DataClass.PII)


@REGISTRY.fact_type(
    "status_check",
    1,
    "When a person's citizenship or immigration status was checked electronically during a MAGI "
    "application (SSA for citizens, SAVE through VLP for others; 42 CFR 435.956(a); "
    "210-RICR-10-00-3 section 3.7(G)), and whether the sources confirmed the status said. A status "
    "not confirmed has a reasonable opportunity period to be proved, counted from the day it was "
    "checked (section 3.7.1).",
)
class StatusCheckV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asked_on: date = classified(DataClass.PII)
    found: Literal["confirmed", "not_confirmed", "no_record"] = classified(DataClass.PII)


RENEWAL_CHECK = "renewal_check"


@REGISTRY.fact_type(
    RENEWAL_CHECK,
    1,
    "That an electronic data source was asked in order to renew a person's Medicaid: the "
    "application it was asked on, the month that renews their period (the first after it), and "
    "what was asked about (#365). A renewal is initiated when the agency first begins the ex "
    "parte process, typically when it begins to check reliable data sources (42 CFR "
    "435.916(a)(2); CMS Eligibility Processing Data Report Specifications, version 5, metric 4). "
    "Never what the source found, which is its own fact.",
)
class RenewalCheckV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: uuid.UUID = classified(DataClass.PUBLIC)
    month: date = classified(DataClass.PII)
    data: Literal["income", "assets", "status"] = classified(DataClass.PII)
    asked_on: date = classified(DataClass.PII)


DEADLINE_DELAY = "deadline_delay"


@REGISTRY.fact_type(
    DEADLINE_DELAY,
    1,
    "Why the agency could not keep a time limit in the law, and from when until when (#367): for "
    "deciding a Medicaid application (42 CFR 435.912(e), (f)), or a fair hearing "
    "(``hearing_request_id``; 42 CFR 431.244(f)(4); 7 CFR 273.15(c)(4)). Only the reasons the law "
    "excuses, a closed list for each kind of deadline (app/services/delays.py). Without "
    "``ended_on`` the delay goes on. It changes no decision and nothing anyone is entitled to.",
)
class DeadlineDelayV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: uuid.UUID = classified(DataClass.PUBLIC)
    hearing_request_id: uuid.UUID | None = classified(DataClass.PUBLIC, default=None)
    reason: Literal[
        "applicant_action",
        "physician_action",
        "delay_requested",
        "appellant_action",
        "postponement",
        "emergency",
    ] = classified(DataClass.PHI)
    # Recorded about the applicant, and true of everyone applying.
    everyone: bool = classified(DataClass.PUBLIC, default=False)
    began_on: date = classified(DataClass.PII)
    ended_on: date | None = classified(DataClass.PII, default=None)


INFORMATION_REQUEST = "information_request"


@REGISTRY.fact_type(
    INFORMATION_REQUEST,
    1,
    "Something the agency asked for in order to decide an EAD or LTSS application, and the day it "
    "was received, if it was (#366). Such an application is complete when all information "
    "requested is received, and Rhode Island's time to decide it runs from that day "
    "(210-RICR-40-00-2 section 2.6(A)(5), (9)). It is no evidence of what a document says.",
)
class InformationRequestV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: uuid.UUID = classified(DataClass.PUBLIC)
    item: Literal["identity_or_status", "income", "resources", "coverage", "health", "form"] = (
        classified(DataClass.PHI)
    )
    # Recorded about the applicant, and true of everyone applying.
    everyone: bool = classified(DataClass.PUBLIC, default=False)
    asked_on: date = classified(DataClass.PII)
    received_on: date | None = classified(DataClass.PII, default=None)


SIGNED_FORM = "signed_form"


@REGISTRY.fact_type(
    SIGNED_FORM,
    1,
    "Who signed an application or a Medicaid renewal form that a worker took in on paper, by "
    "telephone or by another electronic means, under penalty of perjury, how and when (#42; "
    "42 CFR 435.907(a), (f), 435.916(a)(3)(i)(B); 7 CFR 273.2(c)(7)). One filed online keeps its "
    "signature in application_signature instead. Recorded about the person who applied or whose "
    "coverage is renewed. It is no evidence of what the form says.",
)
class SignedFormV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # One signature covers every application one filing opened.
    applications: list[uuid.UUID] = classified(DataClass.PUBLIC, min_length=1)
    form: Literal["application", "renewal"] = classified(DataClass.PII)
    month: date | None = classified(DataClass.PII, default=None)  # the month a renewal is for
    # "responsible": someone acting responsibly for a minor or incapacitated applicant
    # (435.907(a)); never for SNAP (273.2(c)(7)(iv)).
    signed_as: Literal["applicant", "household_member", "responsible", "representative"] = (
        classified(DataClass.PII)
    )
    name: str = classified(DataClass.PII, min_length=1, max_length=200)
    method: Literal["handwritten", "telephone", "electronic"] = classified(DataClass.PII)
    signed_on: date = classified(DataClass.PII)
    received_on: date | None = classified(DataClass.PII, default=None)  # a renewal form

    @model_validator(mode="after")
    def _of_its_form(self) -> Self:
        renewal = self.form == "renewal"
        if renewal != (self.month is not None) or renewal != (self.received_on is not None):
            raise ValueError("a renewal has the month it is for and the day it came; only it does")
        return self


@REGISTRY.fact_type(
    "snap_status_check",
    1,
    "When SAVE was asked about a noncitizen's immigration status during a SNAP application, and "
    "whether it confirmed the status said (7 CFR 273.2(f)(10), (v)). Apart from status_check, "
    "which begins a Medicaid reasonable opportunity period. A status not confirmed is sent to "
    "USCIS on Form G-845, and nobody is delayed or denied over it meanwhile ((f)(10)(iii)).",
)
class SnapStatusCheckV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asked_on: date = classified(DataClass.PII)
    found: Literal["confirmed", "not_confirmed", "no_record"] = classified(DataClass.PII)


Account = Annotated[str, StringConstraints(min_length=1, max_length=64)]
Balance = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


@REGISTRY.fact_type(
    "asset_data",
    1,
    "The accounts at financial institutions an asset verification system found for a person when "
    "asked during an MSP, EAD or LTSS application (Social Security Act 1940; 42 CFR 435.948(a)): "
    "each account's balance, by the source's own reference for it, never an account number; none "
    "found is an empty map. Kept apart from the resources the person reported, so nothing is "
    "counted twice; the rules compare the two (abd.resource_compatibility).",
)
class AssetDataV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    balances: dict[Account, Balance] = classified(DataClass.PII, max_length=100)
    asked_on: date = classified(DataClass.PII)


@REGISTRY.fact_type(
    "benefit_data",
    1,
    "What the Social Security Administration said it pays a person a month, Social Security and "
    "SSI, when asked during an MSP, EAD, LTSS or SNAP application (42 CFR 435.948(a)(2), 435.949; "
    "7 CFR 272.8(a)(1)(ii), 273.2(f)(9)(iii)): 0 "
    "for what it pays none of. Kept apart from the income the person reported, so nothing is "
    "counted twice; the rules compare the two (abd.income_compatibility).",
)
class BenefitDataV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    social_security: Decimal = classified(DataClass.PII, ge=0, max_digits=12, decimal_places=2)
    ssi: Decimal = classified(DataClass.PII, ge=0, max_digits=12, decimal_places=2)
    asked_on: date = classified(DataClass.PII)


@REGISTRY.fact_type(
    "state_benefit_data",
    1,
    "What the agencies that administer unemployment insurance and TANF said they pay a person, "
    "unemployment a week and TANF a month, when asked during a SNAP application (7 CFR "
    "272.8(a)(1)(iv), (2)(i), 273.2(f)(9)(iii)): 0 for what is not paid. The evidence source is "
    "the agency, with one record for each. Kept beside the income on record, so nothing is "
    "counted twice.",
)
class StateBenefitDataV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    benefit: Literal["unemployment", "tanf"] = classified(DataClass.PII)
    amount: Decimal = classified(DataClass.PII, ge=0, max_digits=12, decimal_places=2)
    asked_on: date = classified(DataClass.PII)


@REGISTRY.fact_type(
    "community_engagement",
    1,
    "What a person in the Medicaid adult group did in one month toward community engagement "
    "(Social Security Act 1902(xx)(2); 42 CFR 435.552), recorded for that month: hours of work, "
    "of community service and of a work program; whether and how much they were in school "
    "(credit hours, or hours in class for a program without them, count only less than half "
    "time); and the short-term hardships they had in it (435.555(d)). A field left out was not "
    "asked. Income comes from the income records, never from here (#46).",
)
class CommunityEngagementV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    work_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=744)
    community_service_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=744)
    work_program_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=744)
    education: Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"] | None = (
        classified(DataClass.PII, default=None)
    )
    credit_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=60)
    class_hours: Decimal | None = classified(DataClass.PII, default=None, ge=0, le=744)
    # Inpatient care and travel for medical care say something about health.
    hardship: list[Literal["inpatient", "disaster", "high_unemployment", "medical_travel"]] = (
        classified(DataClass.PHI, default_factory=list)
    )


@REGISTRY.fact_type(
    "community_engagement_exclusion",
    1,
    "Whether a person is a specified excluded individual, who need not show community engagement "
    "(42 CFR 435.554(c)), for the exclusions no other record says: a former foster youth (c)(1); "
    "a parent, guardian, caretaker relative or family caregiver of a child 13 or under or of a "
    "disabled person, as 435.554(a) defines each (c)(3); a veteran with a disability rated as "
    "total (c)(4); medically frail (c)(5); complying with RI Works work requirements (c)(6); in a "
    "drug or alcohol treatment and rehabilitation program (c)(8); postpartum (c)(10). And whether "
    "they are a seasonal worker (26 U.S.C. 45R(d)(5)(B)), whose income is averaged (435.552(g)). "
    "A field left out was not asked (#46).",
)
class CommunityEngagementExclusionV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    former_foster_youth: bool | None = classified(DataClass.PII, default=None)
    caregiver: bool | None = classified(DataClass.PII, default=None)
    disabled_veteran: bool | None = classified(DataClass.PHI, default=None)
    medically_frail: bool | None = classified(DataClass.PHI, default=None)
    tanf_compliant: bool | None = classified(DataClass.PII, default=None)
    treatment_program: bool | None = classified(DataClass.PHI, default=None)
    postpartum: bool | None = classified(DataClass.PHI, default=None)
    seasonal_worker: bool | None = classified(DataClass.PII, default=None)


# Why a designation is refused: a code, the fields that show it, and a message without values.
Refusal = tuple[str, tuple[str, ...], str]


class RepresentativeAddressV1(BaseModel):
    """Where a representative's copies of notices are mailed."""

    model_config = ConfigDict(extra="forbid")

    line1: str = Field(min_length=1, max_length=100)
    line2: str | None = Field(default=None, max_length=100)
    city: str = Field(min_length=1, max_length=60)
    state: str = Field(pattern=r"^[A-Z]{2}$")
    zip5: str = Field(pattern=r"^\d{5}$")


@REGISTRY.fact_type(
    "authorized_representative",
    1,
    "Someone the person, or for SNAP the household, named to act for them (#42); a designation, "
    "never a person on record, and never in a program household. Medicaid (42 CFR 435.923; "
    "210-RICR-10-00-3 sections 3.5, 3.7): an individual or organization designated with the "
    "applicant's signature, in any form 435.923(f) accepts, or holding legal authority such as "
    "guardianship or a power of attorney (a)(2); it may sign the application, complete renewals, "
    "receive copies of notices, or act in all other matters, as chosen (b); a provider, staff "
    "member or volunteer affirms confidentiality (e); it lasts until ended (c). SNAP (7 CFR "
    "273.2(n); 218-RICR-20-00-1 section 1.2.11): an adult aware of the household's circumstances "
    "named in writing by the head of household or spouse, for the application (n)(1) or to "
    "obtain benefits (n)(2), recorded about the applicant.",
)
class AuthorizedRepresentativeV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    program: Literal["medicaid", "snap"] = classified(DataClass.PII)
    name: str = classified(DataClass.PII, min_length=1, max_length=200)
    organization: str | None = classified(DataClass.PII, default=None, max_length=200)
    address: RepresentativeAddressV1 | None = classified(DataClass.PII, default=None)
    basis: Literal["designation", "guardianship", "power_of_attorney", "other_legal_authority"] = (
        classified(DataClass.PII)
    )
    # The day it was signed, or the legal authority shown.
    signed_on: date = classified(DataClass.PII)
    # Medicaid: what it may do (435.923(b)(1)-(4)); "all matters" includes the others.
    sign_application: bool = classified(DataClass.PII, default=False)
    renewals: bool = classified(DataClass.PII, default=False)
    notices: bool = classified(DataClass.PII, default=False)
    all_matters: bool = classified(DataClass.PII, default=False)
    # Medicaid: a provider, staff member or volunteer, and their affirmation (435.923(e)).
    provider_or_staff: bool = classified(DataClass.PII, default=False)
    confidentiality_affirmed: bool = classified(DataClass.PII, default=False)
    # SNAP: for which purposes (273.2(n)(1), (2)).
    for_application: bool = classified(DataClass.PII, default=False)
    for_benefits: bool = classified(DataClass.PII, default=False)
    # SNAP: an agency employee in certification or issuance, or an authorized retailer, and the
    # designated official's written approval that no one else is available (273.2(n)(4)(i)(A);
    # 218-RICR-20-00-1 section 1.2.11(D)(1)).
    agency_employee_or_retailer: bool = classified(DataClass.PII, default=False)
    written_approval: bool = classified(DataClass.PII, default=False)

    @model_validator(mode="after")
    def _one_program(self) -> Self:
        medicaid = (self.sign_application, self.renewals, self.notices, self.all_matters)
        medicaid_only = (*medicaid, self.provider_or_staff, self.confidentiality_affirmed)
        snap = (self.for_application, self.for_benefits)
        snap_only = (*snap, self.agency_employee_or_retailer, self.written_approval)
        if self.program == "medicaid" and (any(snap_only) or not any(medicaid)):
            raise ValueError("a Medicaid representative may do one thing at least, and no SNAP")
        if self.program == "snap" and (any(medicaid_only) or not any(snap)):
            raise ValueError("a SNAP representative acts for one purpose at least, and no Medicaid")
        return self

    def refusals(self, disqualified: bool, today: date) -> list["Refusal"]:
        """What the law doesn't allow, by the field that shows it; nothing about who is named.
        ``disqualified``: the representative is disqualified for fraud, which isn't kept."""
        found: list[Refusal] = []
        if self.signed_on > today:
            found.append(("future_date", ("signed_on",), "Not signed yet"))
        if self.provider_or_staff and not self.confidentiality_affirmed:
            # 42 CFR 435.923(e).
            message = "A provider, staff member or volunteer affirms confidentiality first"
            found.append(("confidentiality_not_affirmed", ("confidentiality_affirmed",), message))
        if self.agency_employee_or_retailer and not self.written_approval:
            # 7 CFR 273.2(n)(4)(i)(A); 218-RICR-20-00-1 section 1.2.11(D)(1).
            message = "Only with an official's written approval that no one else is available"
            found.append(("written_approval_needed", ("written_approval",), message))
        if disqualified and self.program == "snap":
            # 218-RICR-20-00-1 section 1.2.11(D)(2): during the disqualification, without the
            # exception 7 CFR 273.2(n)(4)(i)(B) leaves to the State.
            message = "Disqualified for fraud: cannot act as a representative while it lasts"
            found.append(("representative_disqualified", ("disqualified_for_fraud",), message))
        return found

    @property
    def gets_notices(self) -> bool:
        """Receives copies of the person's notices (435.923(b)(3), and (b)(4) includes it)."""
        return self.program == "medicaid" and (self.notices or self.all_matters)


@REGISTRY.fact_type(
    "death",
    1,
    "That the person died, valid from the day of death and never ending; who reported it (#52). "
    "Someone is eligible for nothing after the month they died in: the MMA file reports nobody "
    "dual after it (MAPD State User Guide v13.0 sections 5.2, 7: one record a person and month), "
    "and Medicare premium buy-in ends with the month of death, sent to CMS as a code 53 deletion "
    "whose 'effective date ... must be the month and year of death' (CMS Pub. 100-24 ch. 2 "
    "section 2.6.2.1; ch. 4 section 4.7.1). A report of death can be wrong, so it is retracted, "
    "never written over, when the person turns out to be alive.",
)
class DeathV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Where the State learned of it: SSA's data, a death certificate from vital records, the
    # facility the person lived in, family, or someone else. The source of the evidence (a
    # document, a collateral contact, SSA) is its provenance.
    reported_by: Literal["ssa", "vital_records", "facility", "family", "other"] = classified(
        DataClass.PHI
    )
