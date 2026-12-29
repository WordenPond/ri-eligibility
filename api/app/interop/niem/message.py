"""A Medicaid record as a NIEM 6.0 message in JSON (#49). Pure mappings: they read no database,
decide nothing, and leave out what NIEM has no place for. The table is in docs/architecture/niem.md.

A name is NIEM's own wherever its model has one that means the same (``nc`` is NIEM core, ``hs``
its human services domain); ours (``rie``) are defined in ``message.xsd``. The message is JSON-LD:
the order of a list says nothing, and objects with the same ``@id`` are the same object.
"""

import uuid
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any, cast

from sqlalchemy.dialects.postgresql import Range

from app.db.temporal import EvidenceBase
from app.facts.types import AuthorizedRepresentativeV1
from app.interop.niem.schema import message_schema
from app.interop.record import (
    PROGRAM,
    SOURCE,
    MedicaidRecord,
    Relative,
    allowed,
    described,
    words,
)
from app.models.determinations import EligibilitySegment
from app.models.facts import PersonFact
from app.models.household import Address, RelationshipType, Residence, ResidenceType
from app.models.person import NameUse, PersonName
from app.models.status import MedicarePart
from app.notices.snap import RHODE_ISLAND
from app.services.facts import current_attributes

type Said = dict[str, Any]

MESSAGE = "rie:MedicaidRecord"
AGENCY = "Rhode Island Medicaid"
R = RelationshipType
# Which association a parent and a child are in, and which of them the related person is.
PARENT_CHILD = {
    R.PARENT: ("hs:ParentChildAssociation", "hs:Parent"),
    R.CHILD: ("hs:ParentChildAssociation", "hs:Child"),
    R.STEP_PARENT: ("hs:StepParentChildAssociation", "hs:Parent"),
    R.STEP_CHILD: ("hs:StepParentChildAssociation", "hs:Child"),
    R.ADOPTIVE_PARENT: ("hs:AdoptiveParentChildAssociation", "hs:Parent"),
    R.ADOPTED_CHILD: ("hs:AdoptiveParentChildAssociation", "hs:Child"),
    R.FOSTER_PARENT: ("hs:FosterParentChildAssociation", "hs:Parent"),
    R.FOSTER_CHILD: ("hs:FosterParentChildAssociation", "hs:Child"),
}
# None: which kind of union a couple's is isn't on record.
UNION = {R.SPOUSE: None, R.DOMESTIC_PARTNER: "domestic partnership"}


# -- data types ----------------------------------------------------------------------------


def given(said: Said) -> Said:
    """The properties that say something: what isn't known is left out, never empty."""
    return {name: value for name, value in said.items() if value not in (None, "", [], {})}


def thing(of: uuid.UUID) -> Said:
    return {"@id": f"urn:uuid:{of}"}


def day(when: date | None) -> Said | None:
    return None if when is None else {"nc:Date": when.isoformat()}


def moment(when: datetime) -> Said:
    return {"nc:DateTime": when.astimezone(RHODE_ISLAND).isoformat(timespec="seconds")}


def dates(held: Range[date]) -> Said:
    """The first and the last day; ours end on the day after the last."""
    last = held.upper - timedelta(days=1) if held.upper is not None else None
    return given({"nc:StartDate": day(held.lower), "nc:EndDate": day(last)})


def source(*rows: EvidenceBase) -> list[Said]:
    """Where each record came from, when it was reported and recorded, and how far it is
    verified."""
    return [
        given(
            {
                "nc:DescriptionText": words(
                    row.fact_type_code if isinstance(row, PersonFact) else row.__tablename__
                ),
                "nc:LastUpdatedDate": moment(cast(datetime, row.recorded_period.lower)),
                "nc:ReportedDate": day(row.reported_on),
                "nc:SourceIDText": str(row.id),
                "nc:SourceText": SOURCE[row.source],
                "rie:VerificationStatusText": words(row.verification_status),
            }
        )
        for row in rows
    ]


def number(value: str, kind: str, issuer: str) -> Said:
    return {
        "nc:IdentificationID": value,
        "nc:IdentificationCategoryText": kind,
        "nc:IdentificationIssuerText": issuer,
    }


def address(at: Address) -> Said:
    return given(
        {
            # One line, since a list has no order in JSON-LD.
            "nc:AddressDeliveryPointText": ", ".join(x for x in (at.line1, at.line2) if x),
            "nc:AddressCityName": at.city,
            "nc:AddressState": {"usps:StateCode": at.state},
            "nc:AddressCountry": {"iso_3166:CountryAlpha2Code": "US"},
            "nc:AddressPostalCode": at.zip5,
            "nc:AddressPostalExtensionCode": at.zip4,
        }
    )


# -- people --------------------------------------------------------------------------------


def name(row: PersonName) -> Said:
    legal = row.name_use is NameUse.LEGAL
    return given(
        {
            "nc:PersonGivenName": row.given_name,
            "nc:PersonMiddleName": row.middle_name,
            "nc:PersonSurName": row.family_name,
            "nc:PersonNameSuffixText": row.suffix,
            "nc:PersonNameCategoryCode": "Legal" if legal else None,
            "nc:PersonNameCategoryText": None if legal else words(row.name_use),
            "nc:Metadata": source(row),
        }
    )


def subject(record: MedicaidRecord) -> Said:
    """The person the record is of. No Social Security number, though NIEM has a place for one:
    whoever administers the coverage knows them by the Medicaid number."""
    numbers = [number(record.medicaid_id, "MSIS identification number", AGENCY)]
    if record.medicare_number:
        issuer = "Centers for Medicare & Medicaid Services"
        numbers.append(number(record.medicare_number, "Medicare Beneficiary Identifier", issuer))
    died = day(record.died)
    own = record.race_ethnicity
    said = current_attributes(own) if own else {}
    return given(
        {
            **thing(record.person_id),
            "nc:PersonBirthDate": {
                **cast(Said, day(record.born.date_of_birth)),
                "nc:Metadata": source(record.born),
            },
            "nc:PersonContactInformation": [*phones(record), *mail(record)],
            "nc:PersonDeathDate": died and {**died, "nc:Metadata": source(*record.deaths)},
            "nc:PersonEthnicityText": described(said, "ethnicity"),
            "nc:PersonName": [name(row) for row in record.names],
            "nc:PersonOtherIdentification": numbers,
            "nc:PersonRaceText": described(said, "race"),
            "nc:PersonSexText": words(record.born.sex_at_birth),
            "hs:HealthInsurance": insurance(record),
            # Of the race and ethnicity, which are plain words with no place for it.
            "nc:Metadata": source(own) if own else None,
        }
    )


def phones(record: MedicaidRecord) -> Iterable[Said]:
    for row in record.phones:
        said = current_attributes(row)
        yield {
            "nc:ContactTelephoneNumber": {
                "nc:FullTelephoneNumber": {"nc:TelephoneNumberFullID": said["number"]},
                "nc:TelephoneNumberCategoryText": words(said["kind"]),
            },
            "nc:Metadata": source(row),
        }


def mail(record: MedicaidRecord) -> Iterable[Said]:
    """A mailing address is a way to reach someone, not where they live."""
    for home, at in record.homes:
        if home.residence_type is ResidenceType.MAILING:
            yield {"nc:ContactMailingAddress": address(at), "nc:Metadata": source(home)}


def residence(of: uuid.UUID, home: Residence, at: Address) -> Said:
    return {
        "nc:Person": thing(of),
        "nc:Location": {"nc:Address": address(at)},
        "nc:AssociationDateRange": dates(home.valid_period),
        "nc:AssociationDescriptionText": words(home.residence_type),
        "nc:Metadata": source(home),
    }


def relationship(of: uuid.UUID, other: Relative) -> tuple[str, Said]:
    """Which association two people are in, and what it says. NIEM names parents and children, and
    couples; for the rest it has only "an association between people", which can't say who is whose
    grandparent, so ours does. Its guardian and ward are a minor's only, so ours says those too."""
    said = {
        "nc:AssociationDateRange": dates(other.row.valid_period),
        "nc:AssociationDescriptionText": words(other.kind),
        "nc:Metadata": source(other.row),
    }
    me, them = thing(of), thing(other.person_id)
    if other.kind in PARENT_CHILD:
        association, they_are = PARENT_CHILD[other.kind]
        i_am = "hs:Child" if they_are == "hs:Parent" else "hs:Parent"
        # Whose child or parent is said by the two properties.
        said.pop("nc:AssociationDescriptionText")
        return association, {**said, they_are: them, i_am: me}
    if other.kind in UNION:
        union = given({"nc:PersonUnionCategoryCode": UNION[other.kind]})
        return "nc:PersonUnionAssociation", {**said, "nc:Person": [me, them], **union}
    return "rie:RelatedPersonAssociation", {**said, "nc:Person": me, "rie:RelatedPerson": them}


def applied_together(application_id: uuid.UUID, people: Iterable[uuid.UUID]) -> Said:
    """The people on one Medicaid application. Not a household: program households are derived for
    each person and program, and never stored."""
    return {
        **thing(application_id),
        "nc:Person": [thing(person) for person in people],
        "nc:AssociationDescriptionText": "people on one Medicaid application",
    }


# -- coverage ------------------------------------------------------------------------------


def program(of: uuid.UUID, segment: EligibilitySegment, goes_on: bool) -> Said:
    """Medicaid or a Medicare Savings Program, from the decision that granted it, named by its id.
    ``goes_on``: its term is over and it continues until its renewal is decided (42 CFR
    435.930(b)), so it has no last day yet."""
    held = dates(segment.period)
    return given(
        {
            **thing(segment.id),
            "nc:ActivityName": PROGRAM[segment.program],
            "nc:ProgramPerson": thing(of),
            "nc:ProgramAdministrator": {"nc:EntityOrganization": {"nc:OrganizationName": AGENCY}},
            "hs:ProgramEligibleStartDate": held["nc:StartDate"],
            "hs:ProgramEligibleEndDate": None if goes_on else held.get("nc:EndDate"),
            "rie:EligibilityGroupText": segment.eligibility_group,
            "nc:Metadata": [
                {
                    "nc:DescriptionText": "eligibility determination",
                    "nc:LastUpdatedDate": moment(cast(datetime, segment.recorded_period.lower)),
                    "nc:SourceIDText": str(segment.determination_id),
                    "nc:SourceText": AGENCY,
                }
            ],
        }
    )


def insurance(record: MedicaidRecord) -> list[Said]:
    """Managed care, Medicare and coverage from others. A policy number is never sent."""

    def policy(row: EvidenceBase, carrier: str, kind: str, plan: str | None = None) -> Said:
        return given(
            {
                "nc:InsuranceCarrierName": carrier,
                "nc:InsuranceCoverageCategoryText": kind,
                "nc:InsuranceEffectiveDateRange": dates(row.valid_period),
                "rie:HealthPlanID": plan,
                "nc:Metadata": source(row),
            }
        )

    found = []
    for row, plan in record.managed_care:
        said = current_attributes(row)
        kind = f"Medicaid managed care: {words(said['plan_type'])}"
        found.append(policy(row, plan or f"Plan {said['plan_id']}", kind, said["plan_id"]))
    for part in record.medicare:
        kind = f"Medicare Part {MedicarePart(part.part).upper()}"
        found.append(policy(part, "Medicare", kind, part.plan_id))
    for held, _ in record.other_coverage:
        found.append(policy(held, held.carrier_name, words(held.coverage_type)))
    return found


# -- representatives -----------------------------------------------------------------------


def representative(of: uuid.UUID, row: EvidenceBase, value: AuthorizedRepresentativeV1) -> Said:
    """An authorized representative, who is never a person on record, and what the person, or the
    law, lets them do (42 CFR 435.923(b)). NIEM has nothing for consent."""
    return {
        "nc:Person": thing(of),
        "rie:RepresentativeName": value.name,
        "rie:RepresentativeBasisText": words(value.basis),
        "rie:RepresentativeAuthorityText": allowed(value),
        "rie:RepresentativeSignedDate": day(value.signed_on),
        "nc:AssociationDateRange": dates(row.valid_period),
        "nc:Metadata": source(row),
    }


# -- the message ---------------------------------------------------------------------------


def message(record: MedicaidRecord, on: date, made: datetime) -> Said:
    me = record.person_id
    said: Said = {
        "rie:TestDataIndicator": True,
        "nc:DocumentCreationDate": moment(made),
        "rie:RecordDate": day(on),
        "rie:RecordSubjectPerson": subject(record),
        # Someone who is both a grandparent and a guardian is named once.
        "nc:Person": list(
            {
                r.person_id: {**thing(r.person_id), "nc:PersonName": [name(r.name)]}
                for r in record.relatives
            }.values()
        ),
        "nc:PersonResidenceAssociation": [
            residence(me, home, at)
            for home, at in record.homes
            if home.residence_type is not ResidenceType.MAILING
        ],
        "nc:PersonAssociation": [applied_together(*each) for each in record.applications],
    }
    for relative in record.relatives:
        association, about = relationship(me, relative)
        said.setdefault(association, []).append(about)
    said["hs:SocialServiceProgram"] = [program(me, s, goes_on) for s, goes_on in record.segments]
    said["rie:AuthorizedRepresentativeAssociation"] = [
        representative(me, row, value) for row, value in record.representatives
    ]
    prefixes = message_schema()["properties"]["@context"]["properties"]
    context = {prefix: namespace["const"] for prefix, namespace in prefixes.items()}
    return {"@context": context, MESSAGE: given(said)}
