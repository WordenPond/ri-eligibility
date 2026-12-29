"""One application for several programs (#42): docs/architecture/one-application.md.

The household is described once. From it this contract makes the application of each program
asked for (``snap``, ``magi``, ``ssi``), and checks it as that program's own contract does, so
nothing is recorded here that contradicts itself. What a program can't count *yet* never holds up
the filing: its application is filed too, and waits. Errors point at the field of *this* contract,
and never repeat what was submitted.

As in the other contracts, an empty list is an answer, and an answer that may be left out stays
open when it is, and is never taken for a "no".
"""

import re
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from functools import cached_property
from typing import Any, Literal, Self

from pydantic import Field, SecretStr, StrictBool, ValidationError, field_validator, model_validator

from app.facts.enrollment import FunctionalDisabilityV1, PhoneV1, RaceEthnicityV2
from app.facts.types import AuthorizedRepresentativeV1
from app.models.financial import Frequency, IncomeType
from app.models.household import FilingStatus
from app.models.online_application import ApplicationSignature, SignatureLanguage, SignedAs
from app.models.status import CITIZEN_STATUSES, DisabilitySource, ImmigrationStatus
from app.rules.programs.ltss.transfers import CareSetting
from app.schemas.ead_application import EadApplicationIn, FindingIn
from app.schemas.ltss_application import LevelOfCareIn, LtssApplicationIn, ShareIn, TransferIn
from app.schemas.magi_application import (
    CommunityEngagementIn,
    MagiApplicationIn,
    MagiPersonIn,
    PregnancyIn,
)
from app.schemas.msp_application import (
    ApplicationIn,
    ApplyingPersonIn,
    MedicareIn,
    MspApplicationIn,
    MspIncomeItem,
    SsiApplicationIn,
)
from app.schemas.snap_application import (
    MAX_ITEMS,
    MAX_PEOPLE,
    Amount,
    ExpenseItem,
    IsoDate,
    Name,
    PersonRefOut,
    Ref,
    ResourceWorth,
    _Model,
    _Problem,
)
from app.schemas.snap_application_v2 import (
    Citizenship,
    HouseholdIn,
    SnapApplicationV2In,
    StudentIn,
    WorkIn,
    _refuse_all,
)

# A kind of Medicaid application each person may ask for.
MedicaidKind = Literal["magi", "ead", "ltss", "msp"]
SsiKind = Literal["ead", "ltss", "msp"]
Kind = Literal["snap", "magi", "ead", "ltss", "msp"]
SSI_KINDS: tuple[SsiKind, ...] = ("ead", "ltss", "msp")
SSI_MODELS: dict[SsiKind, type[SsiApplicationIn[Any]]] = {
    "ead": EadApplicationIn,
    "ltss": LtssApplicationIn,
    "msp": MspApplicationIn,
}
# What only one program asks about a person. Said for nobody who needs it, it is refused: an
# answer is never quietly dropped.
MAGI_ONLY = (
    "caretaker_relative",
    "taxes",
    "files_jointly_with",
    "claimed_by",
    "required_to_file",
    "indian_health_eligible",
    "community_engagement",
)
SNAP_ONLY = ("ssn_status", "receives_ri_works", "work")
MSP_ONLY = ("extra_help_filed_on", "objected_to_msp_application")
Loc = tuple[int | str, ...]


# A number shown masked from a saved draft, sent back as it was shown (the form drops the dashes).
MASKED_SSN = re.compile("\u2022{3}-?\u2022{2}-?[0-9\u2022]{4}")


class OneLtssIn(_Model):
    """What only long-term services and supports asks of someone who asks for it, as in its own
    contract (ltss-application.md). ``level_of_care``: what the State's assessment found, if it
    has. ``medical_expenses`` and ``transfers`` left out are what the person can't say yet: they
    stay open. When both spouses ask for it, each lists the assets they gave away themselves."""

    setting: CareSetting
    level_of_care: LevelOfCareIn | None = None
    medical_expenses: Amount | None = None
    transfers: list[TransferIn] | None = Field(default=None, max_length=MAX_ITEMS)
    retroactive_from: IsoDate | None = None
    share: ShareIn | None = None


class OnePersonIn(_Model):
    """Someone in the household. ``applying_for``: the kinds of Medicaid they ask for, if any
    (SNAP is asked for by the household together). The rest is as in each program's contract."""

    ref: Ref
    given_name: Name
    family_name: Name
    birth_date: IsoDate
    # "declined": only of someone who doesn't ask for Medicaid (42 CFR 435.406, 435.907(e)).
    citizenship_status: Citizenship
    disabled: StrictBool
    applying_for: list[MedicaidKind] = Field(max_length=4)
    ssn: SecretStr | None = None
    status_since: IsoDate | None = None
    prior_status: ImmigrationStatus | None = None
    military_connection: StrictBool = False
    findings: list[FindingIn] = Field(default=[], max_length=2)
    pregnancy: PregnancyIn | None = None
    school: StudentIn | None = None
    medicare: MedicareIn = MedicareIn()
    ltss: OneLtssIn | None = None
    caretaker_relative: StrictBool | None = None
    taxes: FilingStatus | Literal["not_filing"] | None = None
    files_jointly_with: Ref | None = None
    claimed_by: Ref | None = None
    required_to_file: StrictBool | None = None
    indian_health_eligible: StrictBool | None = None
    community_engagement: CommunityEngagementIn | None = None
    ssn_status: Literal["applied", "good_cause", "refused"] | None = None
    receives_ri_works: StrictBool | None = None
    work: WorkIn | None = None
    extra_help_filed_on: IsoDate | None = None
    objected_to_msp_application: StrictBool | None = None
    # Asked of everyone, answered only if they choose to, and never used to decide anything:
    # how to reach them, and the section 4302 questions (#50, docs/architecture/tmsis.md).
    phone: PhoneV1 | None = None
    race_ethnicity: RaceEthnicityV2 | None = None
    disability_questions: FunctionalDisabilityV1 | None = None
    # Sex assigned at birth, also voluntary: a managed care plan is paid by it for some rate
    # cells (#51, docs/architecture/x12-834.md), and T-MSIS reports it (SEX). Left out, it stays
    # unknown.
    sex_at_birth: Literal["female", "male"] | None = None

    @field_validator("ssn")
    @classmethod
    def _a_social_security_number(cls, ssn: SecretStr | None) -> SecretStr | None:
        """As each program refuses one, except the mask of a number in the saved draft this is
        filed from (``•••-••-1234``), which the route replaces with that number."""
        if ssn is not None and MASKED_SSN.fullmatch(ssn.get_secret_value()):
            return ssn
        return ApplyingPersonIn._a_social_security_number.__func__(cls, ssn)  # type: ignore[attr-defined,no-any-return]


class OneRelationship(_Model):
    """``parent`` and ``parental_control``: a of b, as for SNAP. The others go both ways."""

    kind: Literal["spouse", "parent", "sibling", "parental_control"]
    a: Ref
    b: Ref


class OneIncomeItem(MspIncomeItem):
    for_person: Ref | None = None  # whom a foster care payment is for, and only that


class OneResourceItem(ResourceWorth):
    """Owned by one person, or by two in equal shares."""

    owners: list[Ref] = Field(min_length=1, max_length=2)
    owed: Amount | None = None  # on it, such as a car loan; ``value`` is before subtracting it


class SnapPartIn(_Model):
    """What only SNAP asks. With it, the household applies for SNAP."""

    purchase_and_prepare_together: list[list[Ref]] = Field(max_length=MAX_PEOPLE)
    expenses: list[ExpenseItem] = Field(max_length=MAX_ITEMS)
    household: HouseholdIn | None = None


class _MagiOfAnySize(MagiApplicationIn):
    """The rules have no limit of people; only the form of MAGI's own application does."""

    people: list[MagiPersonIn] = Field(min_length=1, max_length=MAX_PEOPLE)


@dataclass(frozen=True)
class Part:
    """One program's application, made from the household: its ``people``, the applicant, and
    the ``body`` of its own contract. The ``body`` is for checking, and for the answers only that
    program asks; the household's facts are recorded once, from ``OneApplicationIn``."""

    kind: Kind
    applicant: str
    people: list[str]
    model: type[Any]
    payload: dict[str, Any]
    # Where each entry of a list came from, and what a field is called here.
    places: dict[str, list[int]] = field(default_factory=dict)
    renamed: dict[str, Loc] = field(default_factory=dict)
    # What it can't count yet, found while it was made (a resource shared beyond the couple).
    set_aside: tuple[_Problem, ...] = ()

    @cached_property
    def _checked(self) -> tuple[Any, list[_Problem], list[_Problem]]:
        """The program's own application, what it refuses, and what it doesn't take *yet*. An
        income it can't count yet is no mistake of the household, so it is set aside and the rest
        is checked without it: the application is filed, and waits (``waiting``)."""
        payload = self.payload
        refused: list[_Problem] = []
        waiting = list(self.set_aside)
        places = self.places | {
            "income": self.places.get("income", list(range(len(payload["income"]))))
        }
        while True:
            try:
                return self.model.model_validate(payload), refused, waiting
            except ValidationError as error:
                later: set[int] = set()
                for found in error.errors(include_url=False, include_context=False):
                    code, loc, message = found["type"], found["loc"], found["msg"]
                    if code == "enum" and loc[-1] == "frequency":
                        code, message = "not_taken_yet", "Not income paid this often"
                    problem = (code, self._here(loc, places), message)
                    if code == "not_taken_yet":
                        waiting.append(problem)
                        later.add(int(loc[1]))
                    else:
                        refused.append(problem)
                if not later:
                    return None, refused, waiting
                kept = [n for n in range(len(payload["income"])) if n not in later]
                payload = payload | {"income": [payload["income"][n] for n in kept]}
                places = places | {"income": [places["income"][n] for n in kept]}

    @property
    def body(self) -> Any:
        return self._checked[0]

    @property
    def problems(self) -> list[_Problem]:
        return self._checked[1]

    @property
    def waiting(self) -> list[_Problem]:
        """Why it can't be decided yet, though it is filed and keeps its date."""
        return self._checked[2]

    def _here(self, loc: Loc, places: dict[str, list[int]]) -> Loc:
        name, *rest = loc
        if rest and name in places:
            rest = [places[str(name)][int(rest[0])], *rest[1:]]
        if rest and name == "people" and rest[1:2] == ["student"]:
            rest[1] = "school"
        if rest and name == "resources" and rest[1:] == ["owner"]:
            rest[1:] = ["owners", 0]
        return (*self.renamed.get(str(name), (name,)), *rest)


class OneRepresentativeIn(AuthorizedRepresentativeV1):
    """Someone who acts for ``person`` (#42), as the fact type ``authorized_representative``
    holds it. For SNAP, the household's: recorded about the applicant, who names them with the
    spouse (7 CFR 273.2(n)(1); 218-RICR-20-00-1 section 1.2.11(A)(1)). For Medicaid, the
    person's own, who applies for it (42 CFR 435.923(a)). ``disqualified_for_fraud`` is not kept:
    it only refuses a SNAP designation (section 1.2.11(D)(2))."""

    person: Ref
    disqualified_for_fraud: bool = False


class OneApplicationIn(ApplicationIn):
    """``resources``: required unless only MAGI Medicaid, which has no resource test, is asked
    for. ``living_together``: who lives with whom; someone in no group lives alone."""

    applicant: Ref
    people: list[OnePersonIn] = Field(min_length=1, max_length=MAX_PEOPLE)
    relationships: list[OneRelationship] = Field(max_length=MAX_ITEMS)
    living_together: list[list[Ref]] = Field(max_length=MAX_PEOPLE)
    income: list[OneIncomeItem] = Field(max_length=MAX_ITEMS)
    resources: list[OneResourceItem] | None = Field(default=None, max_length=MAX_ITEMS)
    snap: SnapPartIn | None = None
    representatives: list[OneRepresentativeIn] = Field(default_factory=list, max_length=MAX_PEOPLE)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        """What the household's description gets wrong by itself comes first: the programs'
        applications can't be made from one that doesn't hold together."""
        _refuse_all(_each_once(self._own_problems()))
        _refuse_all(_each_once(p for part in self.parts for p in part.problems))
        return self

    # -- what each program's application is made of -------------------------------------

    @cached_property
    def parts(self) -> list[Part]:
        """The application of each program asked for: one for SNAP, one for MAGI, for EAD and MSP
        one for each person applying, together with the spouse who lives with them, and for LTSS
        one for each person applying, whose spouse is on it wherever they live."""
        parts = []
        if self.snap is not None:
            parts.append(self._snap(self.snap))
        if any("magi" in p.applying_for for p in self.people):
            parts.append(self._magi())
        for kind in SSI_KINDS:
            parts += [self._ssi(kind, couple) for couple in self._couples(kind)]
        return parts

    def _first_applying(self, kind: MedicaidKind, among: Iterable[str]) -> str:
        """The applicant if they apply, or else the first person listed who does."""
        people = self._by_ref()
        applying = [r for r in among if kind in people[r].applying_for]
        return self.applicant if self.applicant in applying else applying[0]

    def _by_ref(self) -> dict[str, OnePersonIn]:
        return {p.ref: p for p in self.people}

    def spouses_at_home(self, ref: str) -> list[str]:
        """The spouses of someone who live with them."""
        home = next((set(g) for g in self.living_together if ref in g), set())
        return [r for r in self.spouses(ref) if r in home]

    def spouses(self, ref: str) -> list[str]:
        """The spouses of someone, wherever they live."""
        pairs = [{r.a, r.b} for r in self.relationships if r.kind == "spouse"]
        return [p.ref for p in self.people if {ref, p.ref} in pairs]

    def spouses_on(self, kind: SsiKind, ref: str) -> list[str]:
        """The spouses who are on someone's application of ``kind`` with them."""
        return self.spouses(ref) if kind == "ltss" else self.spouses_at_home(ref)

    def _couples(self, kind: SsiKind) -> list[list[str]]:
        """Who is on each application of ``kind``, the applicant first: for LTSS each spouse who
        applies has their own."""
        found: list[list[str]] = []
        for person in self.people:
            if kind == "ltss":
                if "ltss" in person.applying_for:
                    found.append([person.ref, *self.spouses(person.ref)])
            elif kind in person.applying_for and not any(person.ref in c for c in found):
                found.append([person.ref, *self.spouses_at_home(person.ref)])
        return found

    @staticmethod
    def _person(person: OnePersonIn) -> dict[str, Any]:
        """What every program asks about a person. A status that was declined can't be said in
        the Medicaid contracts, which check here only what else was said; it is recorded from
        ``OnePersonIn`` as declined, never as a status."""
        said = person.model_dump(
            mode="json",
            include={"ref", "given_name", "family_name", "birth_date", "disabled"},
        )
        declined = person.citizenship_status == "declined"
        status = ImmigrationStatus.US_CITIZEN if declined else person.citizenship_status
        return said | {"citizenship_status": status}

    def _snap(self, snap: SnapPartIn) -> Part:
        people = [
            self._person(p)
            | p.model_dump(mode="json", include=set(SNAP_ONLY))
            | {
                "citizenship_status": p.citizenship_status,
                "student": p.school.model_dump(mode="json") if p.school else None,
            }
            for p in self.people
        ]
        related = [n for n, r in enumerate(self.relationships) if r.kind != "sibling"]
        payload = self._shared(related, range(len(self.income))) | snap.model_dump(mode="json")
        for item in payload["income"]:
            item.pop("business_expenses")  # recorded, and read by the rules; not in its contract
        for item in (resources := payload["resources"]):
            item["owner"] = item.pop("owners")[0]
            del item["owed"]
        return Part(
            kind="snap",
            applicant=self.applicant,
            people=[p.ref for p in self.people],
            model=SnapApplicationV2In,
            payload=payload
            | {"applicant": self.applicant, "people": people, "resources": resources},
            places={"relationships": related},
            renamed={name: ("snap", name) for name in SnapPartIn.model_fields},
        )

    def _magi(self) -> Part:
        everyone = [p.ref for p in self.people]
        asked = {"status_since", "prior_status", "military_connection", "pregnancy", *MAGI_ONLY}
        people = [
            self._person(p)
            | p.model_dump(mode="json", include=asked)
            | {
                "applying": "magi" in p.applying_for,
                "school": p.school.model_dump(mode="json", include={"enrollment", "level"})
                if p.school
                else None,
                "medicare": p.medicare.model_dump(mode="json", include={"part_a", "part_b"}),
            }
            for p in self.people
        ]
        related = [n for n, r in enumerate(self.relationships) if r.kind != "parental_control"]
        together = [n for n, g in enumerate(self.living_together) if len(g) != 1]
        payload = self._shared(related, range(len(self.income)))
        del payload["resources"]
        for item in payload["income"]:
            item.pop("for_person")
        return Part(
            kind="magi",
            applicant=self._first_applying("magi", everyone),
            people=everyone,
            model=_MagiOfAnySize,
            payload=payload
            | {
                "applicant": self._first_applying("magi", everyone),
                "people": people,
                "living_together": [self.living_together[n] for n in together],
            },
            places={"relationships": related, "living_together": together},
        )

    def _ssi(self, kind: SsiKind, couple: list[str]) -> Part:
        by_ref = self._by_ref()
        listed = [n for n, p in enumerate(self.people) if p.ref in couple]
        people = []
        for n in listed:
            person = self.people[n]
            asked = {"status_since", "prior_status", "military_connection"}
            said = self._person(person) | {"applying": kind in person.applying_for}
            said |= person.model_dump(mode="json", include=asked)
            if kind == "msp":
                said["medicare"] = person.medicare.model_dump(mode="json")
            elif kind == "ead":
                said["findings"] = [f.model_dump(mode="json") for f in person.findings]
            people.append(said)
        income = [n for n, i in enumerate(self.income) if i.person in couple]
        owned, set_aside = [], []
        for n, resource in enumerate(self.resources or []):
            if set(resource.owners) <= set(couple):
                owned.append(n)
            elif not set(couple).isdisjoint(resource.owners):
                message = "Owned together with someone other than a spouse on the application"
                set_aside.append(("not_taken_yet", ("resources", n, "owners"), message))
        shared = self._shared([], income, owned)
        for item in shared["income"]:
            item.pop("for_person")
        for item in shared["resources"]:
            del item["use"], item["licensed"], item["owed"]
        applicant = couple[0] if kind == "ltss" else self._first_applying(kind, couple)
        payload = {name: shared[name] for name in ("application_date", "income", "resources")} | {
            "applicant": applicant,
            "people": people,
            "spouse": next((r for r in couple if r != applicant), None),
        }
        if kind == "msp":
            mine = by_ref[applicant]
            payload |= mine.model_dump(mode="json", include=set(MSP_ONLY))
        at: Loc = ("people", self.people.index(by_ref[applicant]))
        renamed: dict[str, Loc] = {name: (*at, name) for name in MSP_ONLY}
        if kind == "ltss" and (asked_ltss := by_ref[applicant].ltss) is not None:
            payload |= asked_ltss.model_dump(mode="json")
            payload["medicare"] = by_ref[applicant].medicare.model_dump(
                mode="json", include={"part_a", "part_b"}
            )
            renamed = {name: (*at, "ltss", name) for name in OneLtssIn.model_fields}
            renamed["medicare"] = (*at, "medicare")
        return Part(
            kind=kind,
            applicant=applicant,
            people=[self.people[n].ref for n in listed],
            model=SSI_MODELS[kind],
            payload=payload,
            places={"people": listed, "income": income, "resources": owned},
            renamed=renamed,
            set_aside=tuple(set_aside),
        )

    def _shared(
        self, related: Iterable[int], income: Iterable[int], owned: Iterable[int] | None = None
    ) -> dict[str, Any]:
        said = self.model_dump(
            mode="json",
            include={
                *("application_date", "relationships", "living_together", "income", "resources"),
            },
        )
        resources = said["resources"] or []
        return said | {
            "relationships": [said["relationships"][n] for n in related],
            "income": [said["income"][n] for n in income],
            "resources": resources if owned is None else [resources[n] for n in owned],
        }

    # -- what is refused before any program's contract sees it ---------------------------

    def _own_problems(self) -> Iterator[_Problem]:
        yield from self._refs()
        yield from self._people()
        yield from self._asked()
        yield from self._long_term_care()
        yield from self._representatives()
        if self.resources is None and (
            self.snap is not None or any({*SSI_KINDS} & {*p.applying_for} for p in self.people)
        ):
            yield "answer_needed", ("resources",), "List what they own; an empty list is none"
        for n, item in enumerate(self.income):
            foster = item.type is IncomeType.FOSTER_CARE
            if foster and item.for_person is None:
                where = ("income", n, "for_person")
                yield "for_person_required", where, "Say whom the payment is for"
            elif not foster and item.for_person is not None:
                message = "Only a foster care payment is for someone"
                yield "for_person_not_foster_care", ("income", n, "for_person"), message
            elif item.for_person is not None and item.for_person == item.person:
                message = "Choose someone other than who gets the payment"
                yield "same_person", ("income", n, "for_person"), message
            # Checked here, because an income a program sets aside is not checked by it.
            hourly, hours = item.frequency is Frequency.HOURLY, item.hours_per_week is not None
            at: Loc = ("income", n, "hours_per_week")
            if hourly and not hours:
                yield "hours_required", at, "Enter how many hours a week are paid"
            elif hours and not hourly:
                yield "hours_not_hourly", at, "Hours go only with pay by the hour"
            if item.business_expenses is not None:
                at = ("income", n, "business_expenses")
                if item.type is not IncomeType.SELF_EMPLOYMENT:
                    yield "answers_conflict", at, "Only self-employment has business expenses"
                elif hourly:
                    message = "Business expenses are for a pay period, not an hour"
                    yield "answers_conflict", at, message

    def _long_term_care(self) -> Iterator[_Problem]:
        """The answers of whoever asks for LTSS, and only theirs. When both spouses do, each
        answers for themself, and one home is kept for both (210-RICR-50-00-8 section 8.8(A))."""
        people = self._by_ref()
        for i, person in enumerate(self.people):
            at: Loc = ("people", i, "ltss")
            asks, said = "ltss" in person.applying_for, person.ltss
            if asks and said is None:
                yield "answer_needed", at, "Answer the questions about long-term care"
            elif said is not None and not asks:
                yield "not_asked", at, "They don't ask for long-term care"
            if said is None or not asks:
                continue
            both = [r for r in self.spouses(person.ref) if "ltss" in people[r].applying_for]
            for j, t in enumerate(said.transfers or []):
                if t.by in both:
                    message = "What the spouse gave away goes with the spouse's own answers"
                    yield "answers_conflict", (*at, "transfers", j, "by"), message
            home = said.share is not None and said.share.home is not None
            theirs = [people[r].ltss for r in both if r < person.ref]
            if home and any(t and t.share and t.share.home for t in theirs):
                message = "Only one of a couple keeps an allowance for their home"
                yield "answers_conflict", (*at, "share", "home"), message

    def _representatives(self) -> Iterator[_Problem]:
        """Whom each representative acts for, and what the law doesn't allow (``refusals``). One
        signed after the application date is not part of it: a worker records it later."""
        people = self._by_ref()
        for n, rep in enumerate(self.representatives):
            at: Loc = ("representatives", n)
            whom = people.get(rep.person)
            if whom is None:
                yield "unknown_ref", (*at, "person"), "Choose someone on the application"
            elif rep.program == "snap" and (self.snap is None or rep.person != self.applicant):
                message = "A SNAP representative is the household's, named by the applicant"
                yield "not_applying", (*at, "person"), message
            elif rep.program == "medicaid" and not whom.applying_for:
                yield "not_applying", (*at, "person"), "They don't apply for Medicaid"
            for code, fields, message in rep.refusals(
                rep.disqualified_for_fraud, self.application_date
            ):
                code = "after_application" if code == "future_date" else code
                yield code, (*at, *fields), message

    def _refs(self) -> Iterator[_Problem]:
        seen: set[str] = set()
        for i, person in enumerate(self.people):
            if person.ref in seen:
                yield "duplicate_ref", ("people", i, "ref"), "Each person needs a different ref"
            seen.add(person.ref)
        used: list[tuple[Loc, str]] = [(("applicant",), self.applicant)]
        pairs: set[tuple[bool, frozenset[str]]] = set()
        for i, rel in enumerate(self.relationships):
            used += [(("relationships", i, "a"), rel.a), (("relationships", i, "b"), rel.b)]
            pair = (rel.kind == "parental_control", frozenset((rel.a, rel.b)))
            if rel.a == rel.b:
                yield "same_person", ("relationships", i, "b"), "Choose two different people"
            elif pair in pairs:
                message = "These two people already have a relationship of this kind"
                yield "duplicate_relationship", ("relationships", i), message
            pairs.add(pair)
        placed: set[str] = set()
        for i, group in enumerate(self.living_together):
            if not group:
                yield "empty_group", ("living_together", i), "A group needs at least one person"
            for j, ref in enumerate(group):
                used.append((("living_together", i, j), ref))
                if ref in placed:
                    message = "A person can be listed only once"
                    yield "already_in_group", ("living_together", i, j), message
                placed.add(ref)
        for i, item in enumerate(self.income):
            used.append((("income", i, "person"), item.person))
            if item.for_person is not None:
                used.append((("income", i, "for_person"), item.for_person))
        for i, owned in enumerate(self.resources or []):
            used += [(("resources", i, "owners", j), r) for j, r in enumerate(owned.owners)]
            if len(set(owned.owners)) != len(owned.owners):
                yield "same_person", ("resources", i, "owners"), "Name each owner once"
        for where, ref in used:
            if ref not in seen:
                yield "unknown_ref", where, "Not one of the people on the application"

    def _people(self) -> Iterator[_Problem]:
        numbers: set[str] = set()
        for i, person in enumerate(self.people):
            at: Loc = ("people", i)
            declined = person.citizenship_status == "declined"
            if declined and person.applying_for:
                message = "Someone asking for Medicaid gives their citizenship or status"
                yield "answer_needed", (*at, "citizenship_status"), message
            about_status = (person.status_since, person.prior_status)
            if (declined or person.citizenship_status in CITIZEN_STATUSES) and (
                any(a is not None for a in about_status) or person.military_connection
            ):
                message = "Only someone who gives a noncitizen's status is asked about it"
                yield "answers_conflict", (*at, "citizenship_status"), message
            elif (
                person.prior_status is not None
                and person.citizenship_status != ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
            ):
                message = "Only a permanent resident is asked what status they held before"
                yield "answers_conflict", (*at, "prior_status"), message
            elif person.prior_status in {
                *CITIZEN_STATUSES,
                ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT,
            }:
                message = "A status held before being a permanent resident"
                yield "answers_conflict", (*at, "prior_status"), message
            if person.status_since is not None and person.status_since > self.application_date:
                message = "After the application date"
                yield "date_after_application", (*at, "status_since"), message
            if person.pregnancy is not None:
                if person.pregnancy.due_date < self.application_date:
                    where = (*at, "pregnancy", "due_date")
                    yield "date_before_application", where, "Due before the application date"
                if person.work is not None and person.work.pregnant is False:
                    message = "They are said to be pregnant above"
                    yield "answers_conflict", (*at, "work", "pregnant"), message
            if person.ssn is not None:
                if person.ssn_status is not None:
                    message = "Why there is no number, of someone who gives one"
                    yield "answers_conflict", (*at, "ssn_status"), message
                if (number := person.ssn.get_secret_value()) in numbers:
                    yield "duplicate_ssn", (*at, "ssn"), "Two people can't have one number"
                numbers.add(number)
            if len(set(person.applying_for)) != len(person.applying_for):
                yield "duplicate_kind", (*at, "applying_for"), "Name each program once"
            yield from self._findings(i, person)
            yield from self._extra_help(i, person)

    @staticmethod
    def _findings(i: int, person: OnePersonIn) -> Iterator[_Problem]:
        seen: set[str] = set()
        for j, finding in enumerate(person.findings):
            at: Loc = ("people", i, "findings", j)
            if finding.type in seen:
                yield "duplicate_finding", (*at, "type"), "One finding of each kind"
            seen.add(finding.type)
            if finding.found_by is DisabilitySource.SELF_REPORTED:
                message = "What the person says themselves is 'disabled' on the person"
                yield "answers_conflict", (*at, "found_by"), message

    def _extra_help(self, i: int, person: OnePersonIn) -> Iterator[_Problem]:
        """As the Medicare Savings Program contract, which takes only the applicant's answers."""
        filed = person.extra_help_filed_on
        if filed is not None and filed > self.application_date:
            message = "Extra Help applied for after this application"
            yield "date_after_application", ("people", i, "extra_help_filed_on"), message
        if person.objected_to_msp_application is not None and filed is None:
            where = ("people", i, "objected_to_msp_application")
            yield "answers_conflict", where, "Only someone who applied for Extra Help can object"

    def _asked(self) -> Iterator[_Problem]:
        """Whether something is applied for, and each person and answer is for a program that
        asks about it."""
        magi = any("magi" in p.applying_for for p in self.people)
        if self.snap is None and not any(p.applying_for for p in self.people):
            yield "nothing_applied_for", ("people",), "Choose at least one program"
            return
        on_ssi: dict[SsiKind, set[str]] = {
            kind: {r for c in self._couples(kind) for r in c} for kind in SSI_KINDS
        }
        for i, person in enumerate(self.people):
            for kind in SSI_KINDS:
                if kind in person.applying_for and len(self.spouses_on(kind, person.ref)) > 1:
                    message = "Only one spouse can be on someone's application"
                    yield "several_spouses", ("people", i, "applying_for"), message
            msp = person.ref in on_ssi["msp"]
            if not (self.snap or magi or any(person.ref in on for on in on_ssi.values())):
                message = "Nobody applies for a program that asks about this person"
                yield "not_asked", ("people", i), message
                continue
            needless: list[str] = []
            if not magi:
                needless += MAGI_ONLY
            if self.snap is None:
                needless += SNAP_ONLY
            if not msp:
                needless += MSP_ONLY
            for name in needless:
                if getattr(person, name) is not None:
                    message = "Nobody applies for a program that asks this"
                    yield "not_asked", ("people", i, name), message
            parts = magi or msp or "ltss" in person.applying_for
            yield from self._medicare(i, person, parts=parts, msp=msp)

    @staticmethod
    def _medicare(i: int, person: OnePersonIn, *, parts: bool, msp: bool) -> Iterator[_Problem]:
        said = person.medicare.model_dump(exclude_none=True)
        for name in said:
            if not (msp or (parts and name in {"part_a", "part_b"})):
                message = "Nobody applies for a program that asks this"
                yield "not_asked", ("people", i, "medicare", name), message


def _each_once(problems: Iterable[_Problem]) -> list[_Problem]:
    """Two programs may refuse the same thing at the same place: say it once."""
    found: dict[tuple[str, Loc], _Problem] = {}
    for problem in problems:
        found.setdefault(problem[:2], problem)
    return list(found.values())


def share_of(owners: list[str]) -> Decimal:
    """Each owner's share of something owned by one person, or by two together."""
    return Decimal(1) / len(owners)


class FiledApplicationOut(_Model):
    """An application the filing opened. ``kind`` says which endpoints decide it:
    ``/v1/{kind}/applications/{application_id}``. ``people``: who is on it."""

    kind: Kind
    application_id: uuid.UUID
    applicant: uuid.UUID
    people: list[uuid.UUID]


class WaitingOut(_Model):
    """Something said that the program can't count yet, shaped like an error: ``loc`` is its place
    in the request. The application is on file with its date, and can't be decided until the
    program takes it, or the record is corrected."""

    type: str
    loc: list[int | str]
    msg: str


class FiledNowOut(FiledApplicationOut):
    waiting: list[WaitingOut]


class FilingCreated(_Model):
    filing_id: uuid.UUID
    people: list[PersonRefOut]
    applications: list[FiledNowOut]


class SignatureOut(_Model):
    """How what was filed online was signed (apply-online.md): by the applicant or by someone they
    named to sign for them, the name typed, the wording of the attestation agreed to and its
    language, and when."""

    signed_as: SignedAs
    name: str
    attestation: str
    language: SignatureLanguage
    signed_at: datetime

    @classmethod
    def of(cls, row: ApplicationSignature) -> Self:
        return cls(
            signed_as=row.signed_as,
            name=row.signed_name,
            attestation=row.attestation,
            language=row.language,
            signed_at=row.signed_at,
        )


class FilingOut(_Model):
    """``signature``: only for an application filed online."""

    filing_id: uuid.UUID
    people: list[PersonRefOut]
    applications: list[FiledApplicationOut]
    application_date: IsoDate
    submitted_at: datetime
    signature: SignatureOut | None = None
