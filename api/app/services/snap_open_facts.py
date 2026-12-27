"""Where each open fact of a SNAP determination is settled (#124):
docs/architecture/snap-answers.md.

``REQUESTS`` says for every fact the rules can ask for which requests record its answer. What a
``fact_id`` stands for is read from the input the determination stored, because it is not always
the record that holds the answer: a bill raises the question whether bills are averaged, say.
"""

import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.db.temporal import VerificationStatus
from app.models.status import CITIZEN_STATUSES, DisabilitySource
from app.rules import ACCEPTED
from app.rules.programs.snap.reported import DisabilityBenefit
from app.schemas.snap_answers import RecordAction, RecordKind

K = RecordKind
# The requests that record or correct each fact, the usual one first. None: #148.
REQUESTS: dict[str, tuple[RecordKind, ...]] = {
    "birth_date": (K.BIRTH_DATE,),
    "homeless": (K.HOME,),
    "living_arrangement": (K.HOME, K.LIVING_SITUATION),
    **dict.fromkeys(
        ("arrangement", "pays_reasonable_board", "joins_household"), (K.LIVING_SITUATION,)
    ),
    "lives_together": (K.LIVES_TOGETHER,),
    "eats_together": (K.EATS_TOGETHER,),
    "relationship": (K.RELATIONSHIPS,),
    **dict.fromkeys(
        (
            "migrant_or_seasonal_farmworker",
            "destitute_migrant",
            "average_expenses",
        ),
        (K.HOUSEHOLD,),
    ),
    "receives_tanf": (K.RI_WORKS_COVERAGE,),
    "identity": (K.IDENTITY,),
    "disqualifications": (K.DISQUALIFICATIONS,),
    "ssn": (K.SSN,),
    # The household may choose not to give a status (7 CFR 273.4(b)(2)).
    "immigration_status": (K.IMMIGRATION_STATUS, K.STATUS_DECLINED),
    "work_quarters": (K.IMMIGRATION_STATUS,),
    "qualified_since": (K.IMMIGRATION_STATUS, K.IMMIGRATION_HISTORY),
    **dict.fromkeys(
        ("earlier_statuses", "military_connection"), (K.IMMIGRATION_HISTORY, K.IMMIGRATION_STATUS)
    ),
    **dict.fromkeys(
        ("exempt_groups", "lawfully_residing_on_august_22_1996"), (K.IMMIGRATION_HISTORY,)
    ),
    **dict.fromkeys(
        ("disability_benefit", "reported_disabled", "disability_finding"), (K.DISABILITY_BENEFITS,)
    ),
    **dict.fromkeys(
        (
            "enrolled_half_time",
            "in_elementary_or_high_school",
            "in_school_or_training_half_time",
            "work_study",
            "on_the_job_training",
            "training_program_placement",
            "adequate_child_care",
        ),
        (K.STUDENT_STATUS,),
    ),
    "weekly_work_hours": (K.WORK_STATUS, K.INCOME),
    **dict.fromkeys(
        (
            "unfit",
            "pregnant",
            "indian",
            "waived_area",
            "workfare",
            "unpaid_work_hours",
            "work_program_hours",
            "complying_with_tanf_work",
            "cares_for_incapacitated",
            "unemployment_compensation",
            "treatment_program",
            "countable_months_used",
            "worked_80_hours_in_30_days",
            "lost_regaining_work",
        ),
        (K.WORK_STATUS,),
    ),
    **dict.fromkeys(
        ("receives_ssi", "income", "weekly_earnings", "hours_per_week", "business_expenses"),
        (K.INCOME,),
    ),
    "monthly_amount": (K.INCOME, K.EXPENSES),  # whichever its record is
    **dict.fromkeys(("expense", "medical_expense_is_for", "utility_kind"), (K.EXPENSES,)),
    "heating_or_cooling_billed": (K.HEATING_OR_COOLING,),
    "energy_assistance_received": (K.ENERGY_ASSISTANCE,),
    "interview": (K.INTERVIEW,),
    **dict.fromkeys(("resource", "resource_ownership", "resource_use"), (K.RESOURCES,)),
}
# Asked, but by no decision, so there is nothing to prove, contradict or rule out either.
NO_DECISION_READS = frozenset({K.RACE_ETHNICITY})
ABOUT_HOUSEHOLD = NO_DECISION_READS | {
    *(K.HOUSEHOLD, K.ENERGY_ASSISTANCE, K.HEATING_OR_COOLING, K.INTERVIEW)
}
NO_REQUEST = frozenset(
    {K.STAY, K.DISABILITY_FINDING, K.PREGNANCY, K.JOB, K.RESOURCE_OWNERSHIP}
)  # of their own
# Nothing but its records can say that one of these is not so.
CAN_BE_RULED_OUT = NO_REQUEST - {K.RESOURCE_OWNERSHIP} | {K.DISABILITY_BENEFITS}


def actions(
    kind: RecordKind, verification: VerificationStatus, about: Mapping[str, Any]
) -> list[RecordAction]:
    """What can be done with a record as it is. ``about``: what it says, by name."""
    if kind is K.STATUS_DECLINED:  # nothing to prove or correct; it may be a mistake
        return [RecordAction.RULE_OUT]
    if kind in NO_DECISION_READS:
        return [RecordAction.ANSWER]
    found = [] if kind in NO_REQUEST else [RecordAction.ANSWER]
    if about.get("determined_by") == DisabilitySource.SELF_REPORTED:
        return found  # what the person says shows no disability either way
    if kind is K.SSN and not about.get("status"):
        return found  # whether SSA confirms a number holds nothing up (7 CFR 273.2(f)(1)(v))
    checking = kind is K.IMMIGRATION_STATUS and verification is VerificationStatus.PENDING
    if verification not in ACCEPTED and kind not in (K.RESOURCES, K.RESOURCE_OWNERSHIP):
        found.append(RecordAction.VERIFY)
    if not checking:
        found.append(RecordAction.CONTRADICT)
    if kind in CAN_BE_RULED_OUT and about.get("benefit") != DisabilityBenefit.NONE:
        found.append(RecordAction.RULE_OUT)
    noncitizen = kind is K.IMMIGRATION_STATUS and about.get("status") not in CITIZEN_STATUSES
    if noncitizen and not checking and verification not in ACCEPTED:
        found.append(RecordAction.USCIS_CHECK)
    return found


@dataclass(frozen=True)
class Settled:
    """Where to go with an open fact."""

    answer_with: list[dict[str, Any]] = field(default_factory=list)
    record_actions: list[RecordAction] = field(default_factory=list)
    not_recordable_yet: bool = False


def records_in(snapshot: Mapping[str, Any]) -> dict[str, tuple[RecordKind, Mapping[str, Any]]]:
    """The records in the input of ``snap.eligibility``, by ``fact_id``: which kind each is, and
    what it says."""

    def each() -> Iterator[tuple[RecordKind, Mapping[str, Any] | None]]:
        for p in snapshot["people"]:
            work = p.get("work")
            yield K.BIRTH_DATE, p.get("birth_record")
            yield K.STAY if p.get("stay") else K.HOME, p.get("place_record")
            yield K.LIVING_SITUATION, p.get("living")
            yield K.LIVES_TOGETHER, p.get("lives_with_record")
            yield K.EATS_TOGETHER, p.get("eats_with_record")
            if said := p.get("ssn_record"):
                yield K.SSN, said | {"status": p["ssn"]}
            yield K.IMMIGRATION_STATUS, p.get("status")
            yield K.STATUS_DECLINED, p.get("status_declined")
            yield K.IMMIGRATION_HISTORY, p.get("conditions")
            yield K.DISQUALIFICATIONS, p.get("disqualification_record")
            yield K.STUDENT_STATUS, p.get("enrollment")
            yield K.PREGNANCY, p.get("pregnancy_record")  # or the answer about work, just below
            yield K.WORK_STATUS, work
            yield K.RI_WORKS_COVERAGE, p.get("ri_works")
            yield from ((K.DISABILITY_FINDING, f) for f in p["findings"])
            yield from ((K.DISABILITY_BENEFITS, b) for b in p["benefits"])
        yield from ((K.RELATIONSHIPS, r) for r in snapshot["relationships"])
        for item in snapshot["income"]:
            yield K.JOB, item.get("hours_record")
            yield K.INCOME, item
        yield from ((K.EXPENSES, e) for e in snapshot["expenses"])
        for thing in snapshot["resources"]:
            yield K.RESOURCES, thing
            for owner in thing["owners"]:
                yield K.RESOURCE_OWNERSHIP, owner | {"resource": thing["fact_id"]}
        yield K.IDENTITY, snapshot.get("identity")
        yield K.HOUSEHOLD, snapshot["circumstances"]
        yield K.HEATING_OR_COOLING, snapshot.get("heating_or_cooling")
        yield K.ENERGY_ASSISTANCE, snapshot.get("energy_assistance")
        yield K.INTERVIEW, (snapshot.get("interview") or {}).get("held")

    return {r["fact_id"]: (kind, r) for kind, r in each() if r and r.get("fact_id")}


def settle(
    fact: str,
    person: str | None,
    fact_id: str | None,
    applicant: str,
    records: Mapping[str, tuple[RecordKind, Mapping[str, Any]]],
) -> Settled:
    """Which requests record the answer to an open fact, and what can be done with its record."""
    kind, about = records.get(fact_id or "", (None, {}))
    of_request = about.get("resource", fact_id)  # an ownership is corrected with its resource
    requests = REQUESTS.get(fact, ())
    if not requests:
        return Settled(not_recordable_yet=True)
    if fact == "monthly_amount":
        requests = tuple(r for r in requests if r is kind)
    elif fact == "living_arrangement" and kind is not None:
        if about["verification"] == VerificationStatus.DISCREPANT:  # settled on that record
            requests = tuple(r for r in requests if r is kind)
        elif kind is K.STAY:  # the home address does not say what kind of place this is
            requests = (K.LIVING_SITUATION,)
    answer_with = []
    for request in requests:
        same = kind is request or (request is K.RESOURCES and kind is K.RESOURCE_OWNERSHIP)
        answer_with.append(
            {
                "request": request,
                "person_id": None
                if request in ABOUT_HOUSEHOLD
                else person or _whose(applicant, request),
                "record_id": of_request if same else None,
            }
        )
    done = [] if kind is None else actions(kind, VerificationStatus(about["verification"]), about)
    return Settled(answer_with, [a for a in done if a is not RecordAction.ANSWER])


def _whose(applicant: str, request: RecordKind) -> uuid.UUID | None:
    """Where the household lives is recorded about the applicant. Nobody else is meant by a fact
    without a person, such as something with several owners."""
    return uuid.UUID(applicant) if request is K.HOME else None
