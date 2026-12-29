"""Queries of the National Accuracy Clearinghouse about the people on a SNAP application (#37).

A State queries the NAC at application, recertification and when someone joins the household,
once their Social Security number, the household's residency and the applicant's identity are
verified (7 CFR 272.18(c)(2)). Each query and each match is recorded as a ``nac_query`` fact from
the source ``nac``, unverified: nothing it says counts against anyone until it is verified
((c)(3)(ii)). Resolving a match starts the day it is found, when the other State is told so, well
within the 10 days of (c)(3)(i). See docs/architecture/nac.md.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application, ApplicationPerson, SnapJoined
from app.models.facts import PersonFact
from app.models.household import Residence, ResidenceType
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
)
from app.notices import Language, in_force, versions
from app.notices.snap import RHODE_ISLAND
from app.notices.snap_nac import NacContacts, SnapNacNotice
from app.params import ParameterError
from app.rules import Program
from app.schemas.notice import ContactOut
from app.schemas.snap_nac import NacNoticeOut
from app.services.evidence import Provenance, SameTransactionError
from app.services.facts import PersonFactService, current_attributes
from app.services.nac import NacClient, NacQuery, get_nac_client
from app.services.number_limit import BusyError, Limit, TooManyNumbersError, count_numbers
from app.services.parameters import parameter_set
from app.services.person import PersonService

QUERY = "nac_query"
NAC = Provenance(source=EvidenceSource.NAC)
WORKER = Provenance(source=EvidenceSource.CASEWORKER)  # who resolves a match
Event = Literal["application", "recertification", "member_add"]
Waiting = Literal["ssn", "identity", "residency"]
Resolution = Literal["not_duplicate", "duplicate"]

# What a query sends the NAC (272.18(b)(3)). Field names only, never values.
SENT: Sequence[str] = ("given_name", "family_name", "date_of_birth", "value_ciphertext")

log = get_logger(__name__)


DAYS = "snap.nac.days"
SNAP_WORDING = versions("snap")


def left_out_by_matches(
    session: Session,
    application_id: uuid.UUID,
    people: list[uuid.UUID],
    month: date,
    known_at: datetime,
) -> set[uuid.UUID]:
    """Who gets SNAP in another State in ``month`` by a NAC match, so takes no part here
    (7 CFR 273.3(a)). Only once all of this is so, as known at ``known_at``: a worker resolved the
    match as a duplicate from what they verified, the household was given the notice of match
    results, and its days to answer have passed (272.18(c)(3)(ii), (c)(3)(iii)(A)). If those days
    can't be read, nobody is left out: a match must never count against anyone too soon."""
    decided = known_at.astimezone(RHODE_ISLAND).date()
    try:
        params = parameter_set(session, allow_drafts=get_settings().demo_mode)
        days = int(params.get(DAYS, decided).number("respond_within"))
    except ParameterError:
        return set()
    rows = session.scalars(
        select(PersonFact).where(
            PersonFact.person_id.in_(people),
            PersonFact.fact_type_code == QUERY,
            PersonFact.attributes["application_id"].astext == str(application_id),
            PersonFact.recorded_period.contains(known_at),
        )
    )
    found: set[uuid.UUID] = set()
    for row in rows:
        for match in current_attributes(row)["matches"]:
            given = match.get("notice_given_on")
            if (
                match.get("resolution") == "duplicate"
                and given is not None
                and decided > date.fromisoformat(str(given)) + timedelta(days=days)
                and month.replace(day=1) in {date.fromisoformat(str(m)) for m in match["months"]}
            ):
                found.add(row.person_id)
    return found


class NacQueryError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class TooManyQueriesError(Exception):
    """This user had the NAC asked about as many people as they may lately: ``retry_after``
    seconds until this query's would fit, or ``None`` when it asks about more than ever may."""

    def __init__(self, retry_after: int | None) -> None:
        super().__init__("Too many people asked about lately")
        self.retry_after = retry_after


@dataclass
class PersonQueries:
    """Where the queries about one person stand. ``waiting_for``: what has to be verified
    before they can be queried, if they haven't been."""

    person_id: uuid.UUID
    event: Event
    query: PersonFact | None = None
    waiting_for: list[Waiting] = field(default_factory=list)


@dataclass
class Queried:
    people: list[PersonQueries]
    rows: list[Base]  # what the response discloses, for the audit log
    sent: list[Base]  # what was sent to the NAC, for the audit log


class NacQueries:
    def __init__(self, session: Session, client: NacClient) -> None:
        self.session = session
        self.client = client
        self.people = PersonService(session)
        self.facts = PersonFactService(session)

    def _application(self, application_id: uuid.UUID) -> Application:
        found = self.session.get(Application, application_id)
        if found is None or found.program is not Program.SNAP:
            raise NacQueryError("not_found", "No such SNAP application")
        return found

    def _events(self, application: Application) -> list[tuple[uuid.UUID, Event]]:
        """Everyone on the application, then everyone who joined, in order. An application from
        a household still in a certification period on the day it applies is its recertification
        (273.14; see ``SnapDeterminationService.certified_until``)."""
        # Imported here: the decision imports this module for ``left_out_by_matches``.
        from app.services.snap_determinations import SnapDeterminationService

        now = datetime.now(UTC)
        again = SnapDeterminationService(self.session).certified_until(application, now)
        filed: Event = "recertification" if again is not None else "application"
        listed = self.session.scalars(
            select(ApplicationPerson.person_id)
            .where(ApplicationPerson.application_id == application.id)
            .order_by(ApplicationPerson.position)
        )
        joined = self.session.scalars(
            select(SnapJoined.person_id)
            .where(SnapJoined.application_id == application.id)
            .order_by(SnapJoined.since, SnapJoined.created_at)
        )
        events: list[tuple[uuid.UUID, Event]] = [(p, filed) for p in listed]
        events += [(p, "member_add") for p in joined]
        return events

    def _recorded(self, application: Application) -> dict[tuple[uuid.UUID, str], PersonFact]:
        rows = self.session.scalars(
            select(PersonFact).where(
                PersonFact.fact_type_code == QUERY,
                PersonFact.attributes["application_id"].astext == str(application.id),
                func.upper_inf(PersonFact.recorded_period),
            )
        )
        return {(r.person_id, str(current_attributes(r)["event"])): r for r in rows}

    def _household_waits_for(self, application: Application, on: date) -> list[Waiting]:
        """What has to be verified about the household before anyone is queried: the
        applicant's identity (273.2(f)(1)(vii)) and residency ((f)(1)(vi))."""
        applicant = application.applicant_person_id
        verified = VerificationStatus.VERIFIED
        identity = self.session.scalars(
            select(PersonFact).where(
                PersonFact.person_id == applicant,
                PersonFact.fact_type_code == "identity",
                PersonFact.valid_period.contains(on),
                func.upper_inf(PersonFact.recorded_period),
            )
        ).all()
        homes = self.session.scalars(
            select(Residence).where(
                Residence.person_id == applicant,
                Residence.residence_type == ResidenceType.HOME,
                Residence.valid_period.contains(on),
                func.upper_inf(Residence.recorded_period),
            )
        ).all()
        waits: list[Waiting] = []
        if not any(f.verification_status is verified for f in identity):
            waits.append("identity")
        if not any(h.verification_status is verified for h in homes):
            waits.append("residency")
        return waits

    def status(self, application_id: uuid.UUID, on: date) -> Queried:
        """Where the queries about everyone on the application stand, without querying."""
        return self._run(application_id, on, ask=False)

    def query(self, application_id: uuid.UUID, on: date) -> Queried:
        """Query the NAC about everyone on the application who can be and hasn't been."""
        return self._run(application_id, on, ask=True)

    def _run(self, application_id: uuid.UUID, on: date, *, ask: bool) -> Queried:
        application = self._application(application_id)
        recorded = self._recorded(application)
        household = self._household_waits_for(application, on)
        found: list[PersonQueries] = []
        asking: list[tuple[PersonQueries, PersonIdentifier, PersonName, PersonDemographic]] = []
        for person, event in self._events(application):
            standing = PersonQueries(person, event, recorded.get((person, event)))
            if standing.query is None:
                number = self._verified_number(person, on)
                standing.waiting_for = household + ([] if number else ["ssn"])
                if ask and not standing.waiting_for and number is not None:
                    about = self._matchable(person, on)
                    if about is not None:
                        asking.append((standing, number, *about))
            found.append(standing)
        if asking:
            self._count(len(asking))
        sent: list[Base] = []
        for standing, number, name, birth in asking:
            standing.query = self._ask(application, standing, number, name, birth, on)
            sent += [name, birth, number]
        rows: list[Base] = [s.query for s in found if s.query is not None]
        return Queried(found, rows, sent)

    def _count(self, people: int) -> None:
        """Count everyone about to be asked about against the user's limit, before anything is
        sent, all of them or none (``app.services.number_limit``)."""
        settings = get_settings()
        window = timedelta(minutes=settings.nac_query_window_minutes)
        try:
            count_numbers(
                self.session,
                IdentifierType.SSN,
                Limit(settings.nac_query_limit, window),
                how_many=people,
                how=QUERY,  # marked in the audit log as the query's own fact is
            )
        except BusyError:
            raise SameTransactionError from None  # the same user, at once: ``alone`` tries again
        except TooManyNumbersError as refused:
            log.warning("nac.query_limited")
            raise TooManyQueriesError(refused.retry_after) from None

    def _verified_number(self, person: uuid.UUID, on: date) -> PersonIdentifier | None:
        numbers = self.people.identifiers.as_of(
            on,
            where=(PersonIdentifier.person_id == person,),
            id_type=IdentifierType.SSN,
        )
        return next(
            (n for n in numbers if n.verification_status is VerificationStatus.VERIFIED), None
        )

    def _matchable(
        self, person: uuid.UUID, on: date
    ) -> tuple[PersonName, PersonDemographic] | None:
        """The legal name and date of birth a query needs. Someone without them can't be matched,
        so is not queried."""
        names = self.people.names.as_of(on, person_id=person, name_use=NameUse.LEGAL)
        births = self.people.demographics.as_of(on, where=(PersonDemographic.person_id == person,))
        if not names or not births:
            return None
        return names[-1], births[-1]

    def _ask(
        self,
        application: Application,
        standing: PersonQueries,
        number: PersonIdentifier,
        name: PersonName,
        birth: PersonDemographic,
        on: date,
    ) -> PersonFact:
        """Query about one person and record what came back."""
        person, event = standing.person_id, standing.event
        matches = self.client.query(
            NacQuery(
                participant_id=str(person),
                given_name=name.given_name,
                family_name=name.family_name,
                ssn=self.people.reveal_identifier(number),
                date_of_birth=birth.date_of_birth,
            )
        )
        for match in matches:
            self.client.initiated(match.match_id, on)
        row = self.facts.record(
            person,
            QUERY,
            {
                "application_id": str(application.id),
                "event": event,
                "queried_on": on.isoformat(),
                "matches": [
                    {
                        "match_id": m.match_id,
                        "state": m.state,
                        "months": [month.isoformat() for month in m.months],
                        "vulnerable": m.vulnerable,
                        "initiated_on": on.isoformat(),
                    }
                    for m in matches
                ],
            },
            NAC,
            on,
        )
        return row

    def resolve(
        self,
        application_id: uuid.UUID,
        person_id: uuid.UUID,
        match_id: str,
        resolution: Resolution,
        resolved_on: date,
        today: date,
    ) -> PersonFact:
        """Record how a match was resolved, and share it with the other State at once
        (272.18(c)(3)(iv)). Whether it is a duplicate is for the worker to find, from what they
        verified; this records it and nothing more. A resolution can be corrected."""
        application = self._application(application_id)
        queries = [r for (p, _), r in self._recorded(application).items() if p == person_id]
        for row in queries:
            attributes = current_attributes(row)
            matches = attributes["matches"]
            match = next((m for m in matches if m["match_id"] == match_id), None)
            if match is None:
                continue
            if resolved_on < date.fromisoformat(str(attributes["queried_on"])):
                raise NacQueryError("before_query", "A match can't be resolved before it was found")
            if resolved_on > today:
                raise NacQueryError("in_future", "Say when it was resolved, not when it will be")
            self.client.share(match_id, resolution, today)
            match |= {
                "resolution": resolution,
                "resolved_on": resolved_on.isoformat(),
                "shared_on": today.isoformat(),
            }
            return self.facts.correct(row.fact_id, attributes, WORKER)
        raise NacQueryError("not_found", "No such match about this person on this application")


@dataclass(frozen=True)
class MatchNotice:
    out: NacNoticeOut
    names: list[PersonName]  # the records the names in it come from, for the audit log
    row: PersonFact


class NacNotices:
    """The notice of match results (272.18(c)(3)(iii)(A)), and the day it was given."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.queries = NacQueries(session, get_nac_client())
        self.people = PersonService(session)

    def _find(
        self, application_id: uuid.UUID, person_id: uuid.UUID, match_id: str
    ) -> tuple[Application, PersonFact, dict[str, Any], dict[str, Any]]:
        application = self.queries._application(application_id)
        for (person, _), row in self.queries._recorded(application).items():
            if person != person_id:
                continue
            attributes = current_attributes(row)
            for match in attributes["matches"]:
                if match["match_id"] == match_id:
                    if match.get("resolution") == "not_duplicate":
                        # Resolved with nothing to do: a word, not a notice (c)(3)(iii)(B).
                        raise NacQueryError("no_notice_needed", "This match needs no notice")
                    return application, row, attributes, match
        raise NacQueryError("not_found", "No such match about this person on this application")

    def _due(self, dated: date) -> date:
        try:
            params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
            days = int(params.get(DAYS, dated).number("respond_within"))
        except ParameterError:
            raise NacQueryError(
                "figures_not_reviewed", "The days to answer are not on record or not reviewed"
            ) from None
        return dated + timedelta(days=days)

    def _name(self, person: uuid.UUID, on: date) -> PersonName:
        names = self.people.names.as_of(on, person_id=person, name_use=NameUse.LEGAL)
        if not names:
            raise NacQueryError("name_missing", "Someone the notice is about has no name on record")
        return names[-1]

    def notice(
        self,
        application_id: uuid.UUID,
        person_id: uuid.UUID,
        match_id: str,
        language: Language,
        today: date,
    ) -> MatchNotice:
        """The notice, in ``language``. Dated the day it was given, or today if it hasn't been."""
        application, row, _, match = self._find(application_id, person_id, match_id)
        given = match.get("notice_given_on")
        dated = date.fromisoformat(str(given)) if given else today
        wording = in_force(SNAP_WORDING, dated)
        addressee = self._name(application.applicant_person_id, dated)
        about = self._name(person_id, dated)
        written = SnapNacNotice(match, _full(about), self._due(dated), wording, language)
        out = NacNoticeOut(
            application_id=application.id,
            person_id=person_id,
            match_id=match_id,
            language=language,
            wording_version=wording.version,
            draft=wording.draft,
            given=given is not None,
            dated=dated,
            respond_by=written.due,
            addressee=_full(addressee),
            title=written.title(),
            disclaimers=written.disclaimers(),
            sections=written.sections(),
            contacts=[
                ContactOut(label=c.label, name=c.name, phone=c.phone)
                for c in written.contacts(NacContacts(get_settings().notice_office_phone))
            ],
        )
        return MatchNotice(out, [addressee, about], row)

    def given(
        self, application_id: uuid.UUID, person_id: uuid.UUID, match_id: str, today: date
    ) -> PersonFact:
        """Record that the household was given the notice today: its days to answer start."""
        _, row, attributes, match = self._find(application_id, person_id, match_id)
        if match.get("notice_given_on"):
            raise NacQueryError("already_given", "This notice was given already")
        self._due(today)  # refused if the days can't be read
        match["notice_given_on"] = today.isoformat()
        return PersonFactService(self.session).correct(row.fact_id, attributes, WORKER)


def _full(name: PersonName) -> str:
    parts = (name.given_name, name.middle_name, name.family_name, name.suffix)
    return " ".join(part for part in parts if part)
