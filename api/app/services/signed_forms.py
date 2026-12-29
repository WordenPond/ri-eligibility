"""Who signed an application or a renewal form that a worker took in (#42):
docs/architecture/signed-forms.md.

An application and a renewal form are signed under penalty of perjury (42 CFR 435.907(f),
435.916(a)(3)(i)(B); 7 CFR 273.2(c)(7)), in writing, by telephone or electronically. Filed online,
the signature is part of the filing (``ApplicationSignature``). Taken in by a worker, it is the
fact ``signed_form``, about whoever applied or is renewed: once for all a filing opened, and
once for each person a month renews. It changes no decision by itself, and one that is missing never
holds up a filing.

A renewal form recorded counts as something sent on the day it came, so it keeps the 90 days to
reconsider open (renewal.md#reconsideration).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts.types import SIGNED_FORM, AuthorizedRepresentativeV1
from app.models.application import Application, ApplicationFiling, ApplicationPerson
from app.models.facts import PersonFact
from app.models.online_application import ApplicationSignature
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.schemas.signed_form import FormKind, SignedApplicationIn, SignedFormIn
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.medicaid_renewals import RenewalReader
from app.services.representatives import Designation, Representatives


class SignedFormRefusedError(Exception):
    """This can't be recorded: ``code`` says why, and ``field`` which answer."""

    def __init__(self, code: str, field: str, message: str) -> None:
        self.code, self.field = code, field
        super().__init__(message)


class SignedFormNotFoundError(LookupError):
    """There is no such application, or no such form on record for it."""


@dataclass(frozen=True)
class Signable:
    """An application, everyone on it or who filed it, and its signature if filed online."""

    application: Application
    people: tuple[uuid.UUID, ...]
    online: ApplicationSignature | None


class SignedForms:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.facts = PersonFactService(session)
        self.representatives = Representatives(session)

    # -- with a filing ------------------------------------------------------------------

    def with_filing(
        self,
        signed: SignedApplicationIn | None,
        opened: Sequence[Application],
        filed: Application | ApplicationFiling,
    ) -> None:
        """The signature a worker entered with the application, if they did: one for everything
        it opened, about whoever filed it."""
        if signed is not None:
            applications = [a.id for a in opened]
            self._record(filed.applicant_person_id, applications, "application", signed)

    # -- on an application on file ------------------------------------------------------

    def of_application(self, application_id: uuid.UUID) -> Signable:
        application = self.session.get(Application, application_id)
        if application is None:
            raise SignedFormNotFoundError(f"no application {application_id}")
        listed = self.session.scalars(
            select(ApplicationPerson.person_id)
            .where(ApplicationPerson.application_id == application_id)
            .order_by(ApplicationPerson.position)
        )
        people = list(listed)
        online = None
        if application.filing_id is not None:
            filing = self.session.get_one(ApplicationFiling, application.filing_id)
            people.append(filing.applicant_person_id)
            online = self.session.get(ApplicationSignature, application.filing_id)
        return Signable(application, tuple(dict.fromkeys(people)), online)

    def on_record(self, of: Signable) -> list[PersonFact]:
        """The forms signed for it, the earliest first."""
        records = {r for p in of.people for r in self.representatives.people.records_of(p)}
        rows = self.session.scalars(
            select(PersonFact)
            .where(
                PersonFact.person_id.in_(records),
                PersonFact.fact_type_code == SIGNED_FORM,
                PersonFact.attributes["applications"].contains([str(of.application.id)]),
                func.upper_inf(PersonFact.recorded_period),
            )
            .order_by(func.lower(PersonFact.valid_period), func.lower(PersonFact.recorded_period))
        )
        return list(rows)

    def record(self, of: Signable, body: SignedFormIn) -> None:
        """Record who signed the application, or a renewal form of it."""
        today = _today()
        if body.signed_on > today:
            raise SignedFormRefusedError("future_date", "signed_on", "It is not signed yet")
        if body.form == "application":
            self._record_application(of, body)
        else:
            self._record_renewal(of, body, today)

    def _record_application(self, of: Signable, body: SignedFormIn) -> None:
        if body.month is not None or body.received_on is not None or body.person_id is not None:
            message = "Only a renewal form has a month, a day it came and whose it is"
            raise SignedFormRefusedError("only_renewal", "form", message)
        if of.online is not None or any(
            current_attributes(row)["form"] == "application" for row in self.on_record(of)
        ):
            message = "Its signature is on record: withdraw that one first if it is wrong"
            raise SignedFormRefusedError("already_signed", "form", message)
        if of.application.program is Program.SNAP and body.signed_as == "responsible":
            message = "For SNAP, an adult in the household or their representative signs"
            raise SignedFormRefusedError("signer_not_for_snap", "signed_as", message)
        about = of.application.applicant_person_id
        self._record(about, [of.application.id], "application", body)

    def _record_renewal(self, of: Signable, body: SignedFormIn, today: date) -> None:
        month, came = body.month, body.received_on
        if month is None or month.day != 1:
            raise SignedFormRefusedError("month_needed", "month", "Say which month it renews")
        if came is None:
            raise SignedFormRefusedError("received_needed", "received_on", "Say the day it came")
        if came > today:
            raise SignedFormRefusedError("future_date", "received_on", "It has not come yet")
        if came < body.signed_on:
            message = "It came before it was signed"
            raise SignedFormRefusedError("received_before_signed", "received_on", message)
        renewed = [p for p in of.people if self._renews(of.application, p, month)]
        if body.person_id is not None:
            renewed = [p for p in renewed if p == body.person_id]
        if not renewed:
            message = "This month renews nobody's coverage on this application"
            raise SignedFormRefusedError("not_a_renewal", "month", message)
        for person in renewed:
            self._record(person, [of.application.id], "renewal", body, month, came)

    def _renews(self, application: Application, person: uuid.UUID, month: date) -> bool:
        """Whether the month renews the person's coverage, or a renewal form for it was given
        them: the coverage may have ended since."""
        if application.program is Program.SNAP:  # recertified by another application
            return False
        reader = RenewalReader(self.session)
        return bool(
            reader.renewed(application.id, person, application.program, month)
            or reader.forms_given(application.id, person, month)
        )

    def retract(self, of: Signable, form_id: uuid.UUID) -> None:
        """It was recorded in error. What was believed stays in its history."""
        if form_id not in {row.fact_id for row in self.on_record(of)}:
            raise SignedFormNotFoundError(f"no signed form {form_id} on record here")
        EvidenceRepository(self.session, PersonFact).retract(form_id, _worker(_today()))

    def _record(
        self,
        about: uuid.UUID,
        applications: list[uuid.UUID],
        form: FormKind,
        signed: SignedApplicationIn,
        month: date | None = None,
        received_on: date | None = None,
    ) -> None:
        said = {
            "applications": [str(a) for a in applications],
            "form": form,
            "month": month.isoformat() if month else None,
            "signed_as": signed.signed_as,
            "name": signed.name,
            "method": signed.method,
            "signed_on": signed.signed_on.isoformat(),
            "received_on": received_on.isoformat() if received_on else None,
        }
        # A renewal form is something the person sent, on the day it came.
        by = _worker(received_on or _today())
        self.facts.record(about, SIGNED_FORM, said, by, signed.signed_on)

    # -- representatives ----------------------------------------------------------------

    def named(self, of: Signable, row: PersonFact) -> bool | None:
        """When a representative signed: whether anyone on it had named them, by that name, to
        sign this form by the day they did. None for anyone else."""
        said = current_attributes(row)
        if said["signed_as"] != "representative":
            return None
        on = date.fromisoformat(said["signed_on"])
        return any(
            _same_name(d.value.name, said["name"]) and said["form"] in may_sign(of, d.value)
            for d in self.representatives.in_force(set(of.people), on)
        )

    def may_sign(self, of: Signable) -> list[tuple[Designation, list[FormKind]]]:
        """The representatives named now who may sign something of this application."""
        found = self.representatives.in_force(set(of.people), _today())
        return [(d, forms) for d in found if (forms := may_sign(of, d.value))]


def may_sign(of: Signable, named: AuthorizedRepresentativeV1) -> list[FormKind]:
    """What a designation lets someone sign: a SNAP application (7 CFR 273.2(n)(1)); a Medicaid
    application or renewal form, each only as chosen, or all matters (42 CFR 435.923(b))."""
    if of.application.program is Program.SNAP:
        return ["application"] if named.program == "snap" and named.for_application else []
    if named.program != "medicaid":
        return []
    may: list[tuple[FormKind, bool]] = [
        ("application", named.sign_application),
        ("renewal", named.renewals),
    ]
    return [form for form, chosen in may if chosen or named.all_matters]


def _same_name(one: str, other: str) -> bool:
    return one.casefold().split() == other.casefold().split()


def _today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def _worker(reported_on: date) -> Provenance:
    return Provenance(source=EvidenceSource.CASEWORKER, reported_on=reported_on)
