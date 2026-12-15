"""The facts a SNAP determination can ask for, or want verified.

``snap.eligibility`` reports them by these names, with the person each is about. They are the
terms a worker's task list, a notice or a screen translates, so the list is closed: a test
checks that nothing else is ever reported.
"""

FACTS: dict[str, str] = {
    # The household
    "birth_date": "Date of birth",
    "homeless": "Whether the household is homeless",
    "living_arrangement": "Where they live, and whether it is an institution that provides most "
    "of their meals",
    "arrangement": "Whether they are a member of the household, a boarder, a roomer, a live-in "
    "attendant or a foster child",
    "lives_together": "Whether they live in the home",
    "eats_together": "Whether they buy and prepare food with the others in the home",
    "relationship": "How they are related to the others in the home",
    "pays_reasonable_board": "Whether a boarder pays a reasonable amount for meals",
    "joins_household": "Whether the household wants to include a foster child or a boarder",
    "migrant_or_seasonal_farmworker": "Whether anyone does migrant or seasonal farm work",
    "destitute_migrant": "Whether a farmworker household is destitute",
    "tanf_funded_service": "Whether the household has been authorized a TANF-funded service",
    "receives_tanf": "Whether the household's RI Works grant covers them",
    # Who can take part
    "identity": "Proof of who they are",
    "disqualifications": "A check of the disqualification records",
    "ssn": "A Social Security number, or an application for one",
    "immigration_status": "Citizenship or immigration status",
    "qualified_since": "Since when they have had a qualified immigration status",
    "work_quarters": "How many quarters of work they can be credited with",
    "earlier_statuses": "Immigration statuses before becoming a permanent resident",
    "exempt_groups": "Whether they belong to a group the conditions for permanent residents "
    "do not apply to",
    "military_connection": "Whether they, a spouse or a parent served in the military",
    "lawfully_residing_on_august_22_1996": "Whether they lived here lawfully on August 22, 1996",
    "disability_benefit": "Which disability benefit they receive, if any",
    "disability_finding": "The finding of disability",
    "receives_ssi": "Receipt of SSI",
    "reported_disabled": "Whether they receive any disability benefit",
    # School and work
    "enrolled_half_time": "Whether they are in higher education at least half time",
    "in_elementary_or_high_school": "Whether they are in elementary or high school, or GED classes",
    "in_school_or_training_half_time": "Whether they are in school or training at least half time",
    "work_study": "Whether they are in a work-study program",
    "on_the_job_training": "Whether they are in on-the-job training",
    "training_program_placement": "Whether a training program placed them in school",
    "adequate_child_care": "Whether they have adequate child care",
    "unfit": "Whether they are physically or mentally unfit for work",
    "weekly_work_hours": "How many hours a week they work",
    "weekly_earnings": "How much they earn in a week",
    "unpaid_work_hours": "How many hours a week they work without pay, or for goods or services",
    "work_program_hours": "How many hours a week they take part in a work program",
    "workfare": "Whether they take part in workfare",
    "complying_with_tanf_work": "Whether they are meeting the RI Works work rules",
    "unemployment_compensation": "Whether they receive or have applied for unemployment benefits",
    "cares_for_incapacitated": "Whether they care for someone who is incapacitated",
    "treatment_program": "Whether another exemption from the work rules applies",
    "pregnant": "Whether they are pregnant",
    "indian": "Whether they are an Indian, Urban Indian or California Indian",
    "waived_area": "Whether they live in an area where the time limit is waived",
    "countable_months_used": "In which months they have used the three-month time limit",
    "worked_80_hours_in_30_days": "Whether they have worked 80 hours in 30 days since losing SNAP",
    "lost_regaining_work": "Whether they lost the work that let them get SNAP again",
    # Money
    "income": "Income",
    "business_expenses": "The costs of the business or rental",
    "hours_per_week": "How many hours a week they are paid for",
    "monthly_amount": "The monthly amount of something that does not come every month",
    "expense": "A bill",
    "medical_expense_is_for": "Whose medical bill it is",
    "utility_kind": "What kind of utility the bill is for",
    "average_expenses": "Whether the household wants bills averaged over the months they cover",
    "heating_or_cooling_billed": "Whether the household pays for heat or air conditioning, apart "
    "from its rent",
    "energy_assistance_received": "Whether the household received energy assistance in the past "
    "12 months",
    "resource": "Something the household owns",
    "resource_use": "What a property, trust or other resource is used for or allows",
    "resource_ownership": "What share of a resource is theirs, and whether they can get at it",
}

__all__ = ["FACTS"]
