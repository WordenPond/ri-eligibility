"""``python -m app.demo [site]``: example SNAP decisions to look at in DEMO MODE (#136).

The application form does not ask all that the rules need, and no screen records the rest yet
(#124). So whatever is filed by hand ends with answers missing. This files applications for a few
generated households (``app.synthetic``), records the other answers as a worker would, decides,
and prints a link to each decision. Every run makes new ones, with the rules and figures of today.
See docs/architecture/demo-mode.md.
"""

import secrets
import sys
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_engine
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.determinations import Determination
from app.models.financial import Expense, Income, ResourceOwnership
from app.models.household import LivingArrangement, ResidenceType
from app.models.person import IdentifierType
from app.schemas.snap_application import SnapApplicationIn
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.household import AddressIn
from app.services.snap_applications import SnapApplicationService
from app.services.snap_determinations import SnapDeterminationService
from app.synthetic.generator import generate
from app.synthetic.schema import Household, ImmigrationStatus, Person, RelationshipType

ACTOR = AuditContext("demo-examples", ActorType.SYSTEM, Purpose.TESTING)
ADULT = 18


@dataclass(frozen=True)
class Example:
    title: str
    archetype: str  # of the generated household
    answered: bool = True  # whether a worker recorded what the form does not ask
    verified: bool = True  # whether income, bills and resources are verified
    identified: bool = False  # whether the identity of the applicant is
    tanf_service: bool = False  # whether they were authorized a TANF-funded service


EXAMPLES = (
    Example("Approved: a couple with two children", "two_parents_two_children"),
    Example("Approved for a child, not for the parents", "mixed_immigration_status"),
    Example("Approved, with expedited service: homeless, no income", "homeless_adult"),
    Example(
        "Approved for 36 months: an older couple with savings, authorized a TANF-funded service",
        "elderly_couple_medicare",
        tanf_service=True,
    ),
    Example("Denied: income over the limits", "adult_siblings_sharing_food"),
    Example("Denied: a student who works 15 hours a week", "college_student"),
    Example("Not decided: proof is missing", "single_low_wage_adult", verified=False),
    Example(
        "Approved before everything is verified: the same, but the identity is",
        "single_low_wage_adult",
        verified=False,
        identified=True,
    ),
    Example("Not decided: answers are missing", "multigenerational", answered=False),
)

# What the generator calls something other than the application does.
NAMES = {
    "annual": "annually",
    "lpr_under_5_years": "lawful_permanent_resident",
    "medical_out_of_pocket": "medical",
    "social_security_retirement": "social_security",
}


def application_of(home: Household, on: date) -> SnapApplicationIn:
    """What the form would send for this household."""
    kinds = (RelationshipType.SPOUSE, RelationshipType.PARENT)
    return SnapApplicationIn.model_validate(
        {
            "application_date": on,
            "applicant": home.people[0].person_ref,
            "people": [
                {
                    "ref": p.person_ref,
                    "given_name": p.given_name,
                    "family_name": p.family_name,
                    "birth_date": p.date_of_birth,
                    "citizenship_status": NAMES.get(p.immigration_status, p.immigration_status),
                    "disabled": p.disabled,
                }
                for p in home.people
            ],
            "relationships": [
                {"kind": r.type, "a": r.from_person, "b": r.to_person}
                for r in home.relationships
                if r.type in kinds
            ],
            "living_together": [[p.person_ref for p in home.people]],
            "purchase_and_prepare_together": home.meal_groups,
            "income": [
                {
                    "person": i.person_ref,
                    "type": NAMES.get(i.type, i.type),
                    "amount": str(i.amount),
                    "frequency": NAMES.get(i.frequency, i.frequency),
                }
                for i in home.income
            ],
            "expenses": [
                {
                    "type": NAMES.get(e.type, e.type),
                    "amount": str(e.amount),
                    "frequency": NAMES.get(e.frequency, e.frequency),
                    "paid_by": e.paid_by,
                }
                for e in home.expenses
            ],
            "resources": [
                {"owner": r.owners[0], "type": r.type, "value": str(r.value)}
                for r in home.resources
            ],
        }
    )


def _about_home(example: Example) -> Iterator[tuple[str, dict[str, Any]]]:
    """The registered facts about a household as a whole, recorded about the applicant."""
    household = {"tanf_funded_service": example.tanf_service, "farmworker": False}
    yield "snap_household", household | {"average_expenses": True}
    yield "energy_assistance", {"received": False}


def _about(person: Person, on: date) -> Iterator[tuple[str, dict[str, Any]]]:
    """The registered facts about someone that the rules may ask for."""
    yield "snap_disqualification", {"disqualifications": []}
    yield "snap_living_situation", {"arrangement": "none"}
    if person.full_time_student:
        no = ("work_study", "on_the_job_training", "training_program_placement")
        studies = {"enrollment": "full_time", "level": "post_secondary"}
        yield "student_status", studies | dict.fromkeys(no, False)
        yield "snap_work_status", {"pregnant": False, "unfit": False, "weekly_hours": 15}
    elif on.year - person.date_of_birth.year > ADULT:
        yield "student_status", {"enrollment": "not_enrolled"}
        yield "snap_work_status", {"pregnant": person.pregnant, "countable_months": []}
    if person.immigration_status is ImmigrationStatus.LPR_UNDER_5_YEARS:
        yield (
            "immigration_history",
            {
                "earlier_statuses": [],
                "qualified_since": None,
                "groups": [],
                "military_connection": False,
                "lawfully_residing_on_august_22_1996": False,
            },
        )


def _proved(on: date) -> Provenance:
    return Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=on)


def _answer(
    session: Session, example: Example, home: Household, ids: dict[str, uuid.UUID], on: date
) -> None:
    """Records what the form does not ask, as a worker would after checking it."""
    proved = _proved(on)
    applications, facts = SnapApplicationService(session), PersonFactService(session)
    graph, status = applications.graph, applications.status
    at = home.address and graph.address(
        AddressIn(home.address.line1, home.address.city, home.address.state, home.address.zip)
    )
    arrangement = LivingArrangement.PRIVATE_RESIDENCE if at else LivingArrangement.HOMELESS
    if example.identified:
        who = ids[home.people[0].person_ref]
        facts.record(who, "identity", {"confirmed": True}, proved, on)
    for code, attributes in _about_home(example):
        facts.record(ids[home.people[0].person_ref], code, attributes, proved, on)
    for person in home.people:
        who = ids[person.person_ref]
        graph.set_residence(who, at.id if at else None, ResidenceType.HOME, arrangement, proved, on)
        if person.ssn:
            applications.people.add_identifier(who, IdentifierType.SSN, person.ssn, proved, on)
        for code, attributes in _about(person, on):
            facts.record(who, code, attributes, proved, on)
        if person.immigration_status is ImmigrationStatus.LPR_UNDER_5_YEARS:
            (row,) = status.immigration.as_of(on, person_id=who)
            status.immigration.correct(
                row.fact_id,
                proved,
                status_granted_on=on - timedelta(days=700),
                qualifying_quarters=6,
            )


def _interviewed(
    session: Session, application_id: uuid.UUID, applicant: uuid.UUID, on: date
) -> None:
    """The worker interviewed the household by phone on the day it applied (7 CFR 273.2(e))."""
    held = {"application_id": str(application_id), "outcome": "held", "on": on.isoformat()}
    worker = Provenance(EvidenceSource.CASEWORKER, VerificationStatus.VERIFIED, reported_on=on)
    attributes = held | {"method": "telephone"}
    PersonFactService(session).record(applicant, "snap_interview", attributes, worker, on)


def _verify(session: Session, ids: dict[str, uuid.UUID], on: date) -> None:
    """A worker has seen proof of every income, bill and resource."""
    money, who = SnapApplicationService(session).finances, list(ids.values())
    for income in money.income.as_of(on, where=[Income.person_id.in_(who)]):
        money.income.correct(income.fact_id, _proved(on))
    for bill in money.expenses.as_of(on, where=[Expense.person_id.in_(who)]):
        money.expenses.correct(bill.fact_id, _proved(on))
    for owned in money.ownership.as_of(on, where=[ResourceOwnership.person_id.in_(who)]):
        (value,) = money.valuations.as_of(on, resource_id=owned.resource_id)
        money.valuations.correct(value.fact_id, _proved(on))


def decide(session: Session, example: Example, home: Household, on: date) -> Determination:
    """Files, completes and decides one application, each step in its own transaction."""
    application, listed, _ = SnapApplicationService(session).submit(application_of(home, on))
    session.commit()
    ids = {p.ref: p.person_id for p in listed}
    if example.answered:
        _answer(session, example, home, ids, on)
        _interviewed(session, application.id, application.applicant_person_id, on)
    if example.verified:
        _verify(session, ids, on)
    session.commit()
    row = SnapDeterminationService(session).determine(application.id)
    session.commit()
    return row


def decide_examples(session: Session, on: date, seed: int) -> list[tuple[Example, Determination]]:
    """One decision per example, for households generated from ``seed``. Two examples never share
    one, because its people would be on record twice."""
    made, used = [], Counter[str]()
    for example in EXAMPLES:
        kind = example.archetype
        homes = generate(seed + used[kind], on).households
        used[kind] += 1
        home = next(h for h in homes if h.archetype == kind)
        made.append((example, decide(session, example, home, on)))
    return made


def main(argv: list[str]) -> int:
    settings = get_settings()
    if not settings.demo_mode:
        print("DEMO MODE is off, so there are no example decisions", file=sys.stderr)
        return 1
    configure_logging("WARNING", settings.log_json)  # so that the links stand out
    site = argv[0] if argv else ""
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(ACTOR):
        # A new seed each time: a Social Security number can only be one person's.
        made = decide_examples(session, datetime.now(UTC).date(), secrets.randbelow(10**9))
    print("DEMO MODE: example decisions for made-up households. Sign in as worker1 to see them.")
    for example, row in made:
        print(f"  {example.title}\n    {site}/determinations/{row.id}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
