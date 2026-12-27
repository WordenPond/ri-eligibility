"""The T-MSIS Eligible file's segments about a person beyond eligibility (#50):
docs/architecture/tmsis.md#beyond-eligibility.

Contact (ELG00004), health homes (00006-00008), lock-in (00009), Money Follows the Person
(00010), LTSS facilities (00013), managed care (00014), ethnicity, race and disability (00015-
00017), CMMI models (00018) and home and community-based services target groups (00020), each
from what is on record about the person, with its own dates. What can't be sent correctly is
left out and counted by a reason in ``app.tmsis.coding.REASONS``.
"""

import json
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.facts import PersonFact
from app.models.household import Address, LivingArrangement, Residence, ResidenceType
from app.models.status import (
    DisabilityFact,
    DisabilitySource,
    DisabilityType,
    FacilityType,
    InstitutionalStay,
)
from app.services.evidence import EvidenceRepository
from app.services.facts import current_attributes
from app.services.status import StatusEvidence
from app.tmsis.coding import Coded
from app.tmsis.layout import FOREVER, layout
from app.tmsis.spans import Span, coded_spans, dates, pieces

# ELIGIBLE-ADDR-TYPE: the home is "01", the address the eligibility was decided with, and must be
# in the State; a temporary place is a secondary residence ("03"); mail goes to "06".
ADDRESS_TYPE = {
    ResidenceType.HOME: "01",
    ResidenceType.TEMPORARY: "03",
    ResidenceType.MAILING: "06",
}
STATE_ABBREVIATION = "RI"
LIVING = {
    LivingArrangement.PRIVATE_RESIDENCE: "Private residence",
    LivingArrangement.NURSING_FACILITY: "Nursing facility",
    LivingArrangement.ICF_IID: "Intermediate care facility for individuals with ID",
    LivingArrangement.ASSISTED_LIVING: "Assisted living",
    LivingArrangement.GROUP_HOME: "Group home",
    LivingArrangement.HOSPITAL: "Hospital",
    LivingArrangement.SHELTER: "Shelter",
    LivingArrangement.HOMELESS: "Homeless",
    LivingArrangement.INCARCERATED: "Incarcerated",
    LivingArrangement.OTHER: "Other",
}
ETHNICITY = {
    "not_hispanic": "0",
    "mexican": "1",
    "puerto_rican": "2",
    "cuban": "3",
    "other_hispanic": "4",
}
ETHNICITY_UNSPECIFIED = "6"
RACE = {
    "white": "001",
    "black": "002",
    "american_indian_alaska_native": "003",
    "asian_indian": "004",
    "chinese": "005",
    "filipino": "006",
    "japanese": "007",
    "korean": "008",
    "vietnamese": "009",
    "other_asian": "010",
    "native_hawaiian": "012",
    "guamanian_chamorro": "013",
    "samoan": "014",
    "other_pacific_islander": "015",
    "other": "018",
}
RACE_UNSPECIFIED = "017"
RACE_DESCRIBED = frozenset({"010", "015", "018"})  # RACE-OTHER requirement 2
# DISABILITY-TYPE-CODE, the six questions in the order CMS numbers them.
DISABILITY = {
    "hearing": "01",
    "seeing": "02",
    "cognitive": "03",
    "walking": "04",
    "self_care": "05",
    "errands": "06",
}
DISABILITY_OTHER, DISABILITY_NONE = "07", "08"
# A disability found for eligibility, by whom the decision says (docs/architecture/tmsis.md).
FOUND_BY = frozenset({DisabilitySource.SSA, DisabilitySource.STATE_REVIEW_TEAM})
PLAN_TYPE = {
    "comprehensive_mco": "01",
    "traditional_pccm": "02",
    "pccm_entity": "03",
    "health_insuring_organization": "04",
    "medical_pihp": "05",
    "medical_pahp": "06",
    "long_term_care_pihp": "07",
    "mental_health_pihp": "08",
    "mental_health_pahp": "09",
    "substance_use_pihp": "10",
    "substance_use_pahp": "11",
    "mental_health_substance_use_pihp": "12",
    "mental_health_substance_use_pahp": "13",
    "dental_pahp": "14",
    "transportation_pahp": "15",
    "disease_management_pahp": "16",
    "pace": "17",
    "pharmacy_pahp": "18",
    "ltss_mental_health_pihp": "19",
    "other": "20",
    "accountable_care_organization": "60",
    "integrated_care_for_dual_eligibles": "80",
}
CHRONIC = {
    "mental_health": "A",
    "substance_use": "B",
    "asthma": "C",
    "diabetes": "D",
    "heart_disease": "E",
    "overweight": "F",
    "hiv_aids": "G",
    "other": "H",
}
INSTITUTION = {
    "nursing_facility": "01",
    "icf_iid": "02",
    "imd": "03",
    "hospital": "04",
    "other": "05",
}
RESIDENCE = {
    "home_owned_by_participant": "01",
    "home_owned_by_family": "02",
    "apartment": "03",
    "assisted_living_apartment": "04",
    "group_home": "05",
}
MFP_ENDED = {
    "completed_365_days": "01",
    "suspended_eligibility": "02",
    "reinstitutionalized": "03",
    "died": "04",
    "moved": "05",
    "no_longer_needed": "06",
    "other": "07",
}
REINSTITUTIONALIZED = {
    "hospitalization_then_rehabilitation": "01",
    "cognitive_decline": "02",
    "health_decline": "03",
    "mental_health_decline": "04",
    "lost_housing": "05",
    "lost_caregiver": "06",
    "requested": "07",
    "lacked_community_services": "08",
}
HCBS = {
    "aged": "001",
    "physical_disability": "002",
    "intellectual_disability": "003",
    "autism": "004",
    "developmental_disability": "005",
    "mental_illness": "006",
    "brain_injury": "007",
    "hiv_aids": "008",
    "medically_fragile": "009",
    "other_disability": "010",
}
# LTSS-LEVEL-CARE: a nursing facility is skilled care, 1 (OBRA 87 made Medicaid's skilled and
# intermediate care facilities one kind, the nursing facility: Social Security Act 1919(a),
# decision of 2026-12-23); an ICF/IID is intermediate care, 2.
FACILITY_LEVEL = {FacilityType.NURSING_FACILITY: "1", FacilityType.ICF_IID: "2"}
# The LTSS groups reported for care in a facility (app/tmsis/coding.py): on SSI, or in one.
IN_A_FACILITY = frozenset({"LTSSSI", "LTSSIN"})


COUNTIES = Path(__file__).with_name("zip_county.json")


@cache
def _counties() -> dict[str, list[str]]:
    counties: dict[str, list[str]] = json.loads(COUNTIES.read_text())["counties"]
    return counties


def county_of(zip5: str) -> str | None:
    """The county (state and county code) a ZIP code area lies wholly in, from the Census
    Bureau's 2020 relationship file (``make tmsis-counties``); None if several or unknown."""
    found = _counties().get(zip5, [])
    return found[0] if len(found) == 1 else None


@dataclass
class Participation:
    """One person's records beyond eligibility, the rows they come from, and what was left out."""

    records: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    disclosed: list[Base] = field(default_factory=list)
    left_out: Counter[str] = field(default_factory=Counter)


Held = tuple[date | None, date | None, Any]


class PersonRecords:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.status = StatusEvidence(session)
        self.residences = EvidenceRepository(session, Residence)
        self.facts = EvidenceRepository(session, PersonFact)

    def records(
        self, msis: str, people: set[uuid.UUID], first: date, last: date, coded: list[Coded]
    ) -> Participation:
        """Everything about ``people`` (one person's records, merged) from ``first``, the first
        day they are reported, on, in a file whose period ends on ``last``."""
        out = Participation()
        self._contact(msis, people, first, out)
        self._ltss(msis, people, coded, out)
        self._demographics(msis, people, first, out)
        for code in (
            "health_home",
            "pharmacy_lock_in",
            "money_follows_the_person",
            "managed_care_enrollment",
            "demonstration_1115a",
            "hcbs_condition",
        ):
            for row in self._facts(people, code, first):
                out.disclosed.append(row)
                out.records += [
                    (record_id, {"MSIS-IDENTIFICATION-NUM": msis, **values})
                    for record_id, values in ENROLLMENT[code](row, current_attributes(row), last)
                ]
        return out

    def _facts(self, people: set[uuid.UUID], code: str, first: date) -> list[PersonFact]:
        rows = self.facts.during(
            first,
            FOREVER,
            where=(PersonFact.person_id.in_(people),),
            fact_type_code=code,
        )
        return sorted(rows, key=lambda r: (r.valid_period.lower or first, str(r.lineage_id)))

    # -- contact ---------------------------------------------------------------------------

    def _contact(self, msis: str, people: set[uuid.UUID], first: date, out: Participation) -> None:
        phones = self._facts(people, "phone", first)
        homes = self.residences.during(first, FOREVER, where=(Residence.person_id.in_(people),))
        for residence in sorted(homes, key=lambda r: r.valid_period.lower or first):
            address = (
                self.session.get(Address, residence.address_id)
                if residence.address_id is not None
                else None
            )
            if address is None:  # homeless, with no address on record: nothing to report
                continue
            kind = ADDRESS_TYPE[residence.residence_type]
            if kind == "01" and address.state != STATE_ABBREVIATION:
                out.left_out["home_outside_state"] += 1
                continue
            county = address.county_fips or county_of(address.zip5)
            if county is None:
                out.left_out["no_county"] += 1
                continue
            start = max(residence.valid_period.lower or first, first)
            ends = residence.valid_period.upper
            held: list[Held] = [(p.valid_period.lower, p.valid_period.upper, p) for p in phones]
            missing = False
            for lower, upper, on in pieces(held, start):
                if ends is not None and lower >= ends:
                    break
                if ends is not None and (upper is None or upper > ends):
                    upper = ends
                phone = current_attributes(on[0])["number"] if on else None
                if kind == "01" and phone is None:
                    missing = True
                    continue
                out.disclosed += on[:1]
                line2 = address.line2 if address.line2 != address.line1 else None
                values = {
                    "MSIS-IDENTIFICATION-NUM": msis,
                    "ELIGIBLE-ADDR-TYPE": kind,
                    "ELIGIBLE-ADDR-LN1": address.line1[:60],
                    "ELIGIBLE-ADDR-LN2": (line2 or "")[:60] or None,
                    "ELIGIBLE-CITY": address.city[:28],
                    "ELIGIBLE-STATE": address.state,
                    "ELIGIBLE-ZIP-CODE": address.zip5 + (address.zip4 or ""),
                    "ELIGIBLE-COUNTY-CODE": county[2:],
                    "ELIGIBLE-PHONE-NUM": phone,
                    "TYPE-OF-LIVING-ARRANGEMENT": LIVING[residence.living_arrangement],
                }
                span = Span(lower, upper, ())
                out.records.append(("ELG00004", values | dates(span, "ELIGIBLE-ADDR")))
            if missing:
                out.left_out["no_phone"] += 1
            out.disclosed += [residence, address]

    # -- long-term care facilities ---------------------------------------------------------

    def _ltss(
        self, msis: str, people: set[uuid.UUID], coded: list[Coded], out: Participation
    ) -> None:
        for c in coded:
            if c.state_group not in IN_A_FACILITY:
                continue
            stays = self.status.stays.during(
                c.start,
                c.end or FOREVER,
                where=(
                    InstitutionalStay.person_id.in_(people),
                    InstitutionalStay.facility_type.in_(tuple(FACILITY_LEVEL)),
                ),
            )
            for stay in stays:
                if stay.facility_npi is None:
                    out.left_out["no_facility_number"] += 1
                    continue
                lower = max(stay.valid_period.lower or c.start, c.start)
                ends = [e for e in (stay.valid_period.upper, c.end) if e is not None]
                values = {
                    "MSIS-IDENTIFICATION-NUM": msis,
                    "LTSS-LEVEL-CARE": FACILITY_LEVEL[stay.facility_type],
                    "LTSS-PROV-NUM": stay.facility_npi,
                }
                span = Span(lower, min(ends) if ends else None, ())
                out.records.append(("ELG00013", values | dates(span, "LTSS-ELIGIBILITY")))
                out.disclosed.append(stay)

    # -- ethnicity, race and disability ----------------------------------------------------

    def _demographics(
        self, msis: str, people: set[uuid.UUID], first: date, out: Participation
    ) -> None:
        answers = self._facts(people, "race_ethnicity", first)
        held: list[Held] = [(r.valid_period.lower, r.valid_period.upper, r) for r in answers]
        out.disclosed += answers
        for record_id, codes, prefix in (
            ("ELG00015", _ethnicities, "ETHNICITY-DECLARATION"),
            ("ELG00016", _races, "RACE-DECLARATION"),
        ):
            for span in coded_spans(held, first, codes):
                values = {"MSIS-IDENTIFICATION-NUM": msis, **dict(span.values)}
                out.records.append((record_id, values | dates(span, prefix)))
        disabilities = self._facts(people, "functional_disability", first)
        found = self.status.disability.during(
            first,
            FOREVER,
            where=(
                DisabilityFact.person_id.in_(people),
                DisabilityFact.determined_by.in_(tuple(FOUND_BY)),
            ),
        )
        out.disclosed += [*disabilities, *found]
        held = [(r.valid_period.lower, r.valid_period.upper, r) for r in [*disabilities, *found]]
        for span in coded_spans(held, first, _disability_types):
            values = {"MSIS-IDENTIFICATION-NUM": msis, **dict(span.values)}
            out.records.append(("ELG00017", values | dates(span, "DISABILITY-TYPE")))


def _answer(on: list[Any]) -> dict[str, Any]:
    return current_attributes(on[0]) if on else {}


def _ethnicities(on: list[Any]) -> Iterable[tuple[tuple[str, Any], ...]]:
    """ETHNICITY-CODE for each origin said, 'unspecified' (6) when none was, or they chose not to
    say."""
    said = _answer(on)
    given = [e for e in said.get("ethnicity") or () if e != "declined"]
    for ethnicity in given:
        other = said.get("ethnicity_other") if ethnicity == "other_hispanic" else None
        yield (("ETHNICITY-CODE", ETHNICITY[ethnicity]), ("ETHNICITY-OTHER", other))
    if not given:
        yield (("ETHNICITY-CODE", ETHNICITY_UNSPECIFIED), ("ETHNICITY-OTHER", None))


def _races(on: list[Any]) -> Iterable[tuple[tuple[str, Any], ...]]:
    """RACE for each race said, 'unspecified' (017) when none was, or they chose not to say, with
    whether the person is an American Indian or Alaska Native as 42 CFR 447.50 defines it, if they
    said."""
    said = _answer(on)
    indian = said.get("american_indian_alaska_native_definition")
    indicator = None if indian is None else "1" if indian else "0"
    codes = [RACE[r] for r in said.get("race") or () if r != "declined"] or [RACE_UNSPECIFIED]
    for code in codes:
        other = said.get("race_other") if code in RACE_DESCRIBED else None
        yield (
            ("RACE", code),
            ("RACE-OTHER", other),
            ("AMERICAN-INDIAN-ALASKA-NATIVE-INDICATOR", indicator),
        )


def _disability_types(on: list[Any]) -> Iterable[tuple[tuple[str, Any], ...]]:
    """DISABILITY-TYPE-CODE for each difficulty said; blind (02) or other (07) for a disability
    SSA or the State found, when no difficulty said is one; none (08) when all six were
    answered no and none was found."""
    said: dict[str, Any] = {}
    found = []
    for row in on:
        if isinstance(row, PersonFact):
            said = current_attributes(row)
        else:
            found.append(row.disability_type)
    codes = {DISABILITY[q] for q, yes in said.items() if yes}
    if DisabilityType.BLIND in found:
        codes.add(DISABILITY["seeing"])
    if DisabilityType.DISABLED in found and not codes:
        codes.add(DISABILITY_OTHER)
    if (
        not codes
        and not found
        and len(said) == len(DISABILITY)
        and all(v is False for v in said.values())
    ):
        codes.add(DISABILITY_NONE)
    for code in sorted(codes):
        yield (("DISABILITY-TYPE-CODE", code),)


# -- enrollment the State runs outside eligibility -----------------------------------------


def _span(row: PersonFact) -> Span:
    return Span(row.valid_period.lower or date.min, row.valid_period.upper, ())


def _health_home(
    row: PersonFact, said: dict[str, Any], _: date
) -> Iterable[tuple[str, dict[str, Any]]]:
    span, since = _span(row), _span(row).start
    named = {
        "HEALTH-HOME-SPA-NAME": said["spa_name"],
        "HEALTH-HOME-ENTITY-NAME": said["entity_name"],
    }
    yield (
        "ELG00006",
        named
        | {"HEALTH-HOME-ENTITY-EFF-DATE": since}
        | dates(span, "HEALTH-HOME-SPA-PARTICIPATION"),
    )
    if said.get("provider_number") is not None:
        yield (
            "ELG00007",
            named
            | {
                "HEALTH-HOME-PROV-NUM": said["provider_number"],
                "HEALTH-HOME-ENTITY-EFF-DATE": since,
            }
            | dates(span, "HEALTH-HOME-SPA-PROVIDER"),
        )
    for condition in said["conditions"]:
        other = said.get("other_condition") if condition == "other" else None
        yield (
            "ELG00008",
            {
                "HEALTH-HOME-CHRONIC-CONDITION": CHRONIC[condition],
                "HEALTH-HOME-CHRONIC-CONDITION-OTHER-EXPLANATION": other,
            }
            | dates(span, "HEALTH-HOME-CHRONIC-CONDITION"),
        )


def _lock_in(
    row: PersonFact, said: dict[str, Any], last: date
) -> Iterable[tuple[str, dict[str, Any]]]:
    """One record a service restricted, of those CMS still lists on the period's last day; one
    without a service if none is (CMS ended every type of service code on September 30, 2026)."""
    listed = layout()["ELG00009"].element("LOCKED-IN-SRVCS")
    services = [s for s in said.get("services", []) if listed.allows(s, last)] or [None]
    for service in services:
        yield (
            "ELG00009",
            {
                "LOCKIN-PROV-NUM": said["provider_number"],
                "LOCKIN-PROV-TYPE": said["provider_type"],
                "LOCKED-IN-SRVCS": service,
            }
            | dates(_span(row), "LOCKIN"),
        )


def _mfp(row: PersonFact, said: dict[str, Any], _: date) -> Iterable[tuple[str, dict[str, Any]]]:
    ended = said.get("ended_reason")
    back = said.get("reinstitutionalized_reason")
    yield (
        "ELG00010",
        {
            "MFP-LIVES-WITH-FAMILY": "1" if said["lives_with_family"] else "0",
            "MFP-QUALIFIED-INSTITUTION": INSTITUTION[said["institution"]],
            "MFP-QUALIFIED-RESIDENCE": RESIDENCE[said["residence"]],
            # Only once it has ended (MFP-REASON-PARTICIPATION-ENDED requirements 4 and 5).
            "MFP-REASON-PARTICIPATION-ENDED": (
                MFP_ENDED[ended] if ended and row.valid_period.upper is not None else None
            ),
            "MFP-REINSTITUTIONALIZED-REASON": REINSTITUTIONALIZED[back] if back else None,
        }
        | dates(_span(row), "MFP-ENROLLMENT"),
    )


def _managed_care(
    row: PersonFact, said: dict[str, Any], _: date
) -> Iterable[tuple[str, dict[str, Any]]]:
    yield (
        "ELG00014",
        {
            "MANAGED-CARE-PLAN-ID": said["plan_id"],
            "MANAGED-CARE-PLAN-TYPE": PLAN_TYPE[said["plan_type"]],
        }
        | dates(_span(row), "MANAGED-CARE-PLAN-ENROLLMENT"),
    )


def _cmmi(row: PersonFact, said: dict[str, Any], _: date) -> Iterable[tuple[str, dict[str, Any]]]:
    yield ("ELG00018", {"1115A-DEMONSTRATION-IND": "1"} | dates(_span(row), "1115A"))


def _hcbs(row: PersonFact, said: dict[str, Any], _: date) -> Iterable[tuple[str, dict[str, Any]]]:
    for condition in said["conditions"]:
        yield (
            "ELG00020",
            {"HCBS-CHRONIC-CONDITION-NON-HEALTH-HOME-CODE": HCBS[condition]}
            | dates(_span(row), "HCBS-CHRONIC-CONDITION-NON-HEALTH-HOME"),
        )


ENROLLMENT = {
    "health_home": _health_home,
    "pharmacy_lock_in": _lock_in,
    "money_follows_the_person": _mfp,
    "managed_care_enrollment": _managed_care,
    "demonstration_1115a": _cmmi,
    "hcbs_condition": _hcbs,
}
