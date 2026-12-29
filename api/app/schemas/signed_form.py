"""Who signed what a worker took in, as the API takes and shows it (#42):
docs/architecture/signed-forms.md."""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.models.facts import PersonFact
from app.services.facts import current_attributes

FormKind = Literal["application", "renewal"]
# 42 CFR 435.907(a): the applicant, an adult in their household or family, someone acting
# responsibly for a minor or incapacitated applicant, or an authorized representative. SNAP: an
# adult member of the household or a representative (7 CFR 273.2(c)(7)(iv)).
SignerKind = Literal["applicant", "household_member", "responsible", "representative"]
# 42 CFR 435.907(f); 7 CFR 273.2(c)(7)(ii), (iii).
Method = Literal["handwritten", "telephone", "electronic"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class SignedApplicationIn(BaseModel):
    """Who signed the application, their name, how, and the day they did."""

    model_config = ConfigDict(extra="forbid")

    signed_as: SignerKind
    name: Name
    method: Method
    signed_on: date


def refuse_signer(signed: SignedApplicationIn | None, *, snap: bool) -> None:
    """Raise the validation error of a signature that can't be: not made yet, or for SNAP by
    someone who is neither in the household nor its representative."""
    if signed is None:
        return
    problems = []
    if signed.signed_on > datetime.now(UTC).date():  # never behind Rhode Island
        problems.append(("date_in_future", "signed_on", "The date cannot be in the future"))
    if snap and signed.signed_as == "responsible":
        message = "For SNAP, an adult in the household or their representative signs"
        problems.append(("signer_not_for_snap", "signed_as", message))
    if problems:
        raise ValidationError.from_exception_data(
            "signed",
            [
                InitErrorDetails(
                    type=PydanticCustomError(code, message), loc=("signed", field), input=None
                )
                for code, field, message in problems
            ],
            hide_input=True,
        )


class SignedFormIn(SignedApplicationIn):
    """``month``, ``received_on``: only of a renewal form, the month it renews and the day it came.
    ``person_id``: whose renewal, when the month renews several people's; everyone's when left
    out."""

    form: FormKind
    month: date | None = None
    received_on: date | None = None
    person_id: uuid.UUID | None = None


class SignedFormOut(BaseModel):
    """``named``: only when a representative signed: whether somebody on the application had named
    them to sign it by that day. Worked out on each read, so a designation recorded later counts."""

    id: uuid.UUID
    person_id: uuid.UUID
    form: FormKind
    month: date | None
    signed_as: SignerKind
    name: str
    method: Method
    signed_on: date
    received_on: date | None
    named: bool | None

    @classmethod
    def of(cls, row: PersonFact, named: bool | None) -> Self:
        said = current_attributes(row)
        shown = {k: v for k, v in said.items() if k != "applications"}
        return cls(id=row.fact_id, person_id=row.person_id, named=named, **shown)


class MaySignOut(BaseModel):
    """A representative on record now, and what they may sign for this application."""

    name: str
    forms: list[FormKind] = Field(min_length=1)
