"""Each record on file as a FHIR R4 resource (#49). Pure mappings: they read no database, decide
nothing, and leave out what FHIR has no place for. The table is in docs/architecture/fhir.md.

Every code is one of its system's own (HL7's package, ``definitions.py``). Where no code says what
the record says, the resource says it in words (``text``), never with a code that is nearly right.
"""

import uuid
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy.dialects.postgresql import Range

from app.core.audit import AuditAction, Outcome, Purpose
from app.db.temporal import EvidenceBase
from app.facts.types import AuthorizedRepresentativeV1
from app.interop.fhir.definitions import display, us_core_display
from app.interop.record import PROGRAM, SOURCE, allowed, described, words
from app.models.audit import AuditEvent
from app.models.determinations import EligibilitySegment
from app.models.household import Address, RelationshipType, Residence, ResidenceType
from app.models.person import NameUse, PersonDemographic, PersonName, SexAtBirth
from app.models.status import CoverageType, MedicareEntitlement, MedicarePart, OtherCoverage
from app.notices.snap import RHODE_ISLAND

type Resource = dict[str, Any]

HL7 = "http://terminology.hl7.org/CodeSystem/"
ROLE, ACT, REASON = f"{HL7}v3-RoleCode", f"{HL7}v3-ActCode", f"{HL7}v3-ActReason"
# FHIR R4 identifier registry (https://hl7.org/fhir/R4/identifier-registry.html).
MBI = "http://hl7.org/fhir/sid/us-mbi"
URI = "urn:ietf:rfc:3986"
DESIGNATION = "https://www.ecfr.gov/current/title-42/section-435.923"

GENDER = {
    SexAtBirth.FEMALE: "female",
    SexAtBirth.MALE: "male",
    SexAtBirth.UNKNOWN: "unknown",
}
NAME_USE = {NameUse.LEGAL: "official", NameUse.PREFERRED: "usual"}
ADDRESS_USE = {
    ResidenceType.HOME: {"use": "home"},
    ResidenceType.TEMPORARY: {"use": "temp"},
    ResidenceType.MAILING: {"type": "postal"},
}
PHONE_USE = {"home": "home", "cell": "mobile", "work": "work"}

# CDC's race and ethnicity codes, as US Core's two extensions use them. An answer with only a
# category has no code of its own there, and is said in words.
CDCREC = "urn:oid:2.16.840.1.113883.6.238"
US_CORE = "http://hl7.org/fhir/us/core/StructureDefinition/us-core-"
CATEGORY_AND_DETAIL: dict[str, dict[str, tuple[str, str | None]]] = {
    "ethnicity": {
        "not_hispanic": ("2186-5", None),
        "mexican": ("2135-2", "2148-5"),
        "puerto_rican": ("2135-2", "2180-8"),
        "cuban": ("2135-2", "2182-4"),
        "other_hispanic": ("2135-2", None),
    },
    "race": {
        "white": ("2106-3", None),
        "black": ("2054-5", None),
        "american_indian_alaska_native": ("1002-5", None),
        "asian_indian": ("2028-9", "2029-7"),
        "chinese": ("2028-9", "2034-7"),
        "filipino": ("2028-9", "2036-2"),
        "japanese": ("2028-9", "2039-6"),
        "korean": ("2028-9", "2040-4"),
        "vietnamese": ("2028-9", "2047-9"),
        "other_asian": ("2028-9", None),
        "native_hawaiian": ("2076-8", "2079-2"),
        "guamanian_chamorro": ("2076-8", "2086-7"),
        "samoan": ("2076-8", "2080-0"),
        "other_pacific_islander": ("2076-8", "2500-7"),
        "other": ("2131-1", None),
    },
}
CATEGORIES_AT_MOST = 5  # of race, in US Core 6.1.0

R = RelationshipType
# "The related person is the <code> of the patient", as our own relationships read. A type HL7 has
# no code for keeps the nearest code that is certainly true and says the rest in words: an aunt or
# uncle is extended family, a caretaker relative is a relative (42 CFR 435.4).
RELATIONSHIP = {
    R.SPOUSE: "SPS",
    R.DOMESTIC_PARTNER: "DOMPART",
    R.PARENT: "PRN",
    R.CHILD: "CHILD",
    R.STEP_PARENT: "STPPRN",
    R.STEP_CHILD: "STPCHLD",
    R.ADOPTIVE_PARENT: "ADOPTP",
    R.ADOPTED_CHILD: "CHLDADOPT",
    R.FOSTER_PARENT: "PRNFOST",
    R.FOSTER_CHILD: "CHLDFOST",
    R.SIBLING: "SIB",
    R.HALF_SIBLING: "HSIB",
    R.STEP_SIBLING: "STPSIB",
    R.GRANDPARENT: "GRPRN",
    R.GRANDCHILD: "GRNDCHILD",
    R.AUNT_UNCLE: "EXT",
    R.NIECE_NEPHEW: "NIENEPH",
    R.OTHER_RELATIVE: "FAMMEMB",
    R.LEGAL_GUARDIAN: "GUARD",
    R.CARETAKER_RELATIVE: "FAMMEMB",
}
# The legal basis of a representative's authority: who they are to the patient, where a code says
# so, and their role in the consent (HL7's "agent" is "authorized to act on behalf of another").
BASIS = {"guardianship": "GUARD", "power_of_attorney": "POWATT"}
ACTS_AS = {
    "designation": (f"{HL7}v3-RoleClass", "AGNT"),
    "guardianship": (f"{HL7}v3-RoleClass", "GUARD"),
    "power_of_attorney": (ROLE, "POWATT"),
    "other_legal_authority": (f"{HL7}v3-RoleClass", "AGNT"),
}
C = CoverageType
# None: said in words only, since no code covers it.
OTHER_COVERAGE = {
    C.EMPLOYER: "HIP",
    C.COBRA: "HIP",
    C.RETIREE: "HIP",
    C.INDIVIDUAL_MARKET: "HIP",
    C.MARKETPLACE: "HIP",
    C.MEDICARE_SUPPLEMENT: "HIP",
    C.STUDENT_HEALTH_PLAN: "HIP",
    C.TRICARE: "PUBLICPOL",
    C.VA_HEALTH_CARE: "PUBLICPOL",
    C.PEACE_CORPS: "PUBLICPOL",
    C.LONG_TERM_CARE: "LTC",
    C.DENTAL_VISION_ONLY: None,
    C.OTHER: None,
}

A = AuditAction
ACTION = {
    A.CREATE: "C",
    A.READ: "R",
    A.UPDATE: "U",
    A.DELETE: "D",
    A.SEARCH: "E",
    A.REVEAL: "R",
    A.EXPORT: "R",
    A.PRINT: "R",
    A.LOGIN: "E",
    A.DISCLOSE: "R",
}
P = Purpose
# None: HL7's purposes of use have no equal, so ours is given in words alone.
PURPOSE = {
    P.ELIGIBILITY_DETERMINATION: "ELIGDTRM",
    P.CASE_MANAGEMENT: "COVERAGE",
    P.CLIENT_REQUEST: "PATRQT",
    P.QUALITY_CONTROL: None,
    P.APPEAL: None,
    P.PROGRAM_INTEGRITY: None,
    P.AUDIT_REVIEW: None,
    P.REPORTING: None,
    P.SYSTEM_MAINTENANCE: "HSYSADMIN",
    P.BREAK_THE_GLASS: "BTG",
    P.TESTING: "HTEST",
}
OUTCOME = {Outcome.SUCCESS: "0", Outcome.DENIED: "4", Outcome.ERROR: "8"}


# -- data types ----------------------------------------------------------------------------


def given(**elements: Any) -> dict[str, Any]:
    """The elements that say something: FHIR allows no null and nothing empty."""
    return {name: value for name, value in elements.items() if value not in (None, "", [], {})}


def concept(system: str, code: str | None, text: str | None = None) -> dict[str, Any]:
    """A coded idea with its system's own display, and ours in words."""
    coding = None if code is None else [coded(system, code)]
    return given(coding=coding, text=text)


def coded(system: str, code: str) -> dict[str, Any]:
    return {"system": system, "code": code, "display": display(system, code)}


def period(held: Range[date]) -> dict[str, Any]:
    """A FHIR period includes its last day; ours ends on the day after it."""
    last = held.upper - timedelta(days=1) if held.upper is not None else None
    return given(
        start=held.lower.isoformat() if held.lower is not None else None,
        end=last.isoformat() if last is not None else None,
    )


def instant(when: datetime) -> str:
    return when.astimezone(RHODE_ISLAND).isoformat(timespec="seconds")


def url(resource_id: uuid.UUID) -> str:
    return f"urn:uuid:{resource_id}"


def reference(kind: str, resource_id: uuid.UUID) -> dict[str, Any]:
    """To a resource in the same bundle."""
    return {"reference": url(resource_id), "type": kind}


def record_number(person_id: uuid.UUID) -> dict[str, Any]:
    """This system's own id of a person, by which a bundle can name one it says nothing of."""
    return {"system": URI, "value": url(person_id)}


# -- people --------------------------------------------------------------------------------


def human_name(row: PersonName) -> dict[str, Any]:
    return given(
        use=NAME_USE[row.name_use],
        family=row.family_name,
        given=[n for n in (row.given_name, row.middle_name) if n],
        suffix=[row.suffix] if row.suffix else None,
    )


def address(residence: Residence, at: Address) -> dict[str, Any]:
    return given(
        **ADDRESS_USE[residence.residence_type],
        line=[line for line in (at.line1, at.line2) if line],
        city=at.city,
        state=at.state,
        postalCode=f"{at.zip5}-{at.zip4}" if at.zip4 else at.zip5,
        country="US",
        period=period(residence.valid_period),
    )


def phone(said: dict[str, Any]) -> dict[str, Any]:
    return given(system="phone", value=said["number"], use=PHONE_USE.get(said["kind"]))


def own_answer(said: dict[str, Any], question: Literal["ethnicity", "race"]) -> list[Resource]:
    """What they said of their ethnicity or race, as US Core's extension: the category and, where
    CDC has one, the detailed code of each answer, and all of it in words. Someone who chose not
    to say was asked and has no answer (``ASKU``); nobody having answered is nothing at all."""
    given_answers = said.get(question) or []
    if not given_answers:
        return []
    declined = given_answers == ["declined"]
    pairs = [] if declined else [CATEGORY_AND_DETAIL[question][a] for a in given_answers]
    categories = list(dict.fromkeys(category for category, _ in pairs))
    if len(categories) > CATEGORIES_AT_MOST:  # all five and another race, which the words say
        categories.remove("2131-1")
    codes = [("ombCategory", CDCREC, code) for code in categories]
    codes += [("detailed", CDCREC, code) for _, code in pairs if code is not None]
    if declined:
        codes = [("ombCategory", f"{HL7}v3-NullFlavor", "ASKU")]
    url = f"{US_CORE}{question}"
    text = "Asked, and chose not to say" if declined else "; ".join(described(said, question))
    return [
        {
            "url": url,
            "extension": [
                *(
                    {
                        "url": part,
                        "valueCoding": {
                            "system": system,
                            "code": code,
                            "display": us_core_display(url, part, system, code),
                        },
                    }
                    for part, system, code in codes
                ),
                {"url": "text", "valueString": text},
            ],
        }
    ]


def patient(
    person_id: uuid.UUID,
    medicaid_id: str,
    names: Iterable[PersonName],
    demographic: PersonDemographic,
    homes: Iterable[tuple[Residence, Address]],
    phones: Iterable[dict[str, Any]],
    died: date | None,
    race_ethnicity: dict[str, Any],
) -> Resource:
    """No Social Security number: US Core says it "SHOULD NOT be used as a patient identifier in
    Patient.identifier.value". ``gender`` is what the agency keeps for administration, which is
    how FHIR defines it: the sex on the person's record."""
    return given(
        resourceType="Patient",
        id=str(person_id),
        extension=[*own_answer(race_ethnicity, "race"), *own_answer(race_ethnicity, "ethnicity")],
        identifier=[
            # No system: the State publishes no address for its numbers, and none is made up.
            {
                "type": concept(f"{HL7}v2-0203", "MA"),
                "value": medicaid_id,
                "assigner": {"display": "Rhode Island Medicaid"},
            },
            record_number(person_id),
        ],
        name=[human_name(row) for row in names],
        telecom=[phone(said) for said in phones],
        gender=GENDER[demographic.sex_at_birth],
        birthDate=demographic.date_of_birth.isoformat(),
        deceasedDateTime=died.isoformat() if died is not None else None,
        address=[address(residence, at) for residence, at in homes],
    )


def related_person(
    resource_id: uuid.UUID,
    of: uuid.UUID,
    kind: RelationshipType,
    name: PersonName,
    held: Range[date],
) -> Resource:
    """Someone in the patient's family or who has charge of them: who they are to the patient,
    and their name. Nothing else about them is the patient's to give."""
    return given(
        resourceType="RelatedPerson",
        id=str(resource_id),
        active=True,
        patient=reference("Patient", of),
        relationship=[concept(ROLE, RELATIONSHIP[kind], words(kind))],
        name=[human_name(name)],
        period=period(held),
    )


def group(application_id: uuid.UUID, people: Iterable[uuid.UUID], of: uuid.UUID) -> Resource:
    """The people on one Medicaid application. Not a household: program households are derived for
    each person and program, and never stored. Those the bundle says nothing of are named by
    this system's id alone."""
    listed = list(people)
    return given(
        resourceType="Group",
        id=str(application_id),
        type="person",
        actual=True,
        code={"text": "People on one Medicaid application"},
        quantity=len(listed),
        member=[
            {
                "entity": reference("Patient", person)
                if person == of
                else {"type": "Patient", "identifier": record_number(person)}
            }
            for person in listed
        ],
    )


# -- coverage ------------------------------------------------------------------------------


def _coverage(
    resource_id: uuid.UUID,
    of: uuid.UUID,
    kind: dict[str, Any],
    payor: str,
    held: dict[str, Any],
    **more: Any,
) -> Resource:
    return given(
        resourceType="Coverage",
        id=str(resource_id),
        status="active",
        type=kind,
        beneficiary=reference("Patient", of),
        period=held,
        payor=[{"type": "Organization", "display": payor}],
        **more,
    )


def _class(code: str, value: str, name: str | None = None) -> dict[str, Any]:
    return given(type=concept(f"{HL7}coverage-class", code), value=value, name=name)


SELF = concept(f"{HL7}subscriber-relationship", "self")


def medicaid(
    segment: EligibilitySegment, of: uuid.UUID, medicaid_id: str, goes_on: bool
) -> Resource:
    """Medicaid or a Medicare Savings Program, from the decision that granted it. ``goes_on``: its
    term is over and it continues until its renewal is decided (42 CFR 435.930(b)), so it has no
    last day yet."""
    held = period(segment.period)
    if goes_on:
        held.pop("end")
    return _coverage(
        segment.id,
        of,
        concept(ACT, "SUBSIDIZ", PROGRAM[segment.program]),
        "Rhode Island Medicaid",
        held,
        subscriberId=medicaid_id,
        relationship=SELF,
        **{"class": [_class("group", segment.eligibility_group)]}
        if segment.eligibility_group
        else {},
    )


def managed_care(
    fact_id: uuid.UUID, of: uuid.UUID, said: dict[str, Any], plan: str | None, held: Range[date]
) -> Resource:
    """Enrollment in a managed care plan, with its own dates."""
    return _coverage(
        fact_id,
        of,
        concept(ACT, "SUBSIDMC", words(said["plan_type"])),
        plan or f"Plan {said['plan_id']}",
        period(held),
        relationship=SELF,
        **{"class": [_class("plan", said["plan_id"], plan)]},
    )


def medicare(row: MedicareEntitlement, of: uuid.UUID, number: str | None) -> Resource:
    return _coverage(
        row.fact_id,
        of,
        concept(ACT, "PUBLICPOL", f"Medicare Part {MedicarePart(row.part).upper()}"),
        "Medicare",
        period(row.valid_period),
        identifier=[{"type": concept(f"{HL7}v2-0203", "MC"), "system": MBI, "value": number}]
        if number
        else None,
        relationship=SELF,
        **{"class": [_class("plan", row.plan_id)]} if row.plan_id else {},
    )


def other_coverage(row: OtherCoverage, of: uuid.UUID, holds_it: bool) -> Resource:
    """Coverage from someone else. Its policy number is never sent; ``holds_it``: the patient is
    the policy holder on record."""
    return _coverage(
        row.fact_id,
        of,
        concept(ACT, OTHER_COVERAGE[row.coverage_type], words(row.coverage_type)),
        row.carrier_name,
        period(row.valid_period),
        relationship=SELF if holds_it else None,
    )


# -- representatives -----------------------------------------------------------------------


def _said(value: AuthorizedRepresentativeV1) -> str:
    return f"authorized representative: {words(value.basis)}"


def representative(
    lineage: uuid.UUID, of: uuid.UUID, value: AuthorizedRepresentativeV1, held: Range[date]
) -> Resource:
    """An authorized representative, who is never a person on record."""
    return given(
        resourceType="RelatedPerson",
        id=str(lineage),
        active=True,
        patient=reference("Patient", of),
        relationship=[concept(ROLE, BASIS.get(value.basis), _said(value))],
        name=[{"text": value.name}],
        period=period(held),
    )


def consent(
    resource_id: uuid.UUID,
    of: uuid.UUID,
    lineage: uuid.UUID,
    value: AuthorizedRepresentativeV1,
    held: Range[date],
) -> Resource:
    """What the person, or the law, lets the representative do (42 CFR 435.923(b))."""
    return given(
        resourceType="Consent",
        id=str(resource_id),
        status="active",
        scope=concept(f"{HL7}consentscope", "patient-privacy"),
        category=[{"text": "Authorized representative for Medicaid"}],
        patient=reference("Patient", of),
        dateTime=value.signed_on.isoformat(),
        policy=[{"uri": DESIGNATION}],
        provision=given(
            type="permit",
            period=period(held),
            actor=[
                {
                    "role": concept(*ACTS_AS[value.basis], _said(value)),
                    "reference": reference("RelatedPerson", lineage),
                }
            ],
            action=[{"text": text} for text in allowed(value)],
        ),
    )


# -- where it came from --------------------------------------------------------------------


def _provenance(
    resource_id: uuid.UUID,
    about: tuple[str, uuid.UUID],
    recorded: datetime,
    activity: str,
    agent: dict[str, Any],
    **more: Any,
) -> Resource:
    return given(
        resourceType="Provenance",
        id=str(resource_id),
        target=[reference(*about)],
        recorded=instant(recorded),
        activity={"text": activity},
        agent=[agent],
        **more,
    )


def evidence_source(row: EvidenceBase, about: tuple[str, uuid.UUID]) -> Resource:
    """Where one record came from, when it was recorded and how far it is verified: the record's
    own id, and which kind of record it is, since FHIR says it of a whole resource."""
    held = cast(Range[datetime], row.recorded_period)
    assert held.lower is not None  # noqa: S101 (a recorded row always has its time)
    said = words(row.verification_status)
    return _provenance(
        row.id,
        about,
        held.lower,
        f"{words(row.__tablename__)}: {said}",
        {
            "type": concept(f"{HL7}provenance-participant-type", "informant"),
            "who": {"display": SOURCE[row.source]},
        },
        occurredDateTime=row.reported_on.isoformat() if row.reported_on is not None else None,
    )


def decision_source(resource_id: uuid.UUID, segment: EligibilitySegment) -> Resource:
    """Coverage comes from a decision, named by its id: what it read isn't sent."""
    held = segment.recorded_period
    assert held.lower is not None  # noqa: S101
    return _provenance(
        resource_id,
        ("Coverage", segment.id),
        held.lower,
        "eligibility determination",
        {
            "type": concept(f"{HL7}provenance-participant-type", "author"),
            "who": {"type": "Organization", "display": "Rhode Island Medicaid"},
        },
        entity=[
            {
                "role": "source",
                "what": {"identifier": {"system": URI, "value": url(segment.determination_id)}},
            }
        ],
    )


# -- the audit log -------------------------------------------------------------------------


def audit_event(row: AuditEvent, of: uuid.UUID) -> Resource:
    """One entry of a person's access history: who did what, when and why, and which kinds of
    data, never a value. Others whose records the same event touched are not named."""
    purpose = concept(REASON, PURPOSE[row.purpose], words(row.purpose))
    details = [("data class", c) for c in row.data_classes] + [("field", f) for f in row.fields]
    return given(
        resourceType="AuditEvent",
        id=str(row.event_id),
        # DICOM's "Patient Record", of FHIR's own list for this element.
        type={"system": "http://dicom.nema.org/resources/ontology/DCM", "code": "110110"},
        subtype=[{"display": words(row.action)}],
        action=ACTION[row.action],
        recorded=instant(row.occurred_at),
        outcome=OUTCOME[row.outcome],
        purposeOfEvent=[purpose],
        agent=[
            given(
                who={"identifier": {"value": row.actor_id}},
                requestor=True,
                network={"address": row.client_ip, "type": "2"} if row.client_ip else None,
            )
        ],
        source={"observer": {"display": "ri-eligibility"}},
        entity=[
            given(
                what={"type": "Patient", "identifier": record_number(of)},
                description=words(row.resource_type),
                detail=[{"type": name, "valueString": value} for name, value in details],
            )
        ],
    )
