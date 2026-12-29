"""Applying online (#20, #42): docs/architecture/apply-online.md.

The applicant fills in the one application for several programs themself, and signs it: they type
their name and agree to the attestation (7 CFR 273.2(c)(1); 42 CFR 435.907(f)). So may someone the
applicant named to sign for them, who says so on the same form (435.907(a), 435.923; 7 CFR
273.2(n)(1)). It is filed on the day it is received, in Rhode Island, whatever date the form says.
"""

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.models.online_application import SignatureLanguage, SignedAs
from app.schemas.application_drafts import MAX_CONTENT_CHARS, json_text
from app.schemas.one_application import FilingCreated, OneApplicationIn
from app.schemas.snap_application import _Model

# Each wording of the attestation the form has shown, by the day it was first shown. Its words are
# the form's (frontend/src/i18n/locales/{en,es}.json, ``applyOnline.sign.attestation``); a changed
# wording is a new entry, so what someone agreed to can always be read again.
Attestation = Literal["2026-12-22", "2026-12-29-rep"]
# The wordings a representative agrees to: that the applicant named them, and that what they say is
# true as far as they know (``applyOnline.sign.representative.attestation``).
BY_REPRESENTATIVE = frozenset({"2026-12-29-rep"})


class SignatureIn(_Model):
    """``name``: the name of whoever signs, as they typed it: their signature. ``attested``: that
    they agreed to the attestation ``attestation``, shown in ``language``. Which wording it is
    says whether the applicant signed or their representative."""

    name: str = Field(min_length=1, max_length=200)
    attested: Literal[True]
    attestation: Attestation
    language: SignatureLanguage

    @field_validator("name")
    @classmethod
    def _typed(cls, value: str) -> str:
        if not value.strip():
            raise PydanticCustomError("signature_needed", "Type your name to sign")
        return value.strip()

    @property
    def signed_as(self) -> SignedAs:
        by_representative = self.attestation in BY_REPRESENTATIVE
        return SignedAs.REPRESENTATIVE if by_representative else SignedAs.APPLICANT


def _same_name(one: str, other: str) -> bool:
    return one.casefold().split() == other.casefold().split()


class OnlineApplicationIn(OneApplicationIn):
    """The one application, signed. ``submission_key`` is required: a retry, and the draft saved
    with it, are the same filing."""

    submission_key: uuid.UUID
    signature: SignatureIn
    signed: None = None  # only what a worker enters for someone else

    def as_filed(self, on: Any) -> OneApplicationIn:
        """What is filed: the application as of ``on``, the day it was received, checked again."""
        fields = self.model_dump(exclude={"signature"})
        return OneApplicationIn.model_validate(fields | {"application_date": on})

    def not_designated_for(self) -> list[Literal["medicaid", "snap"]]:
        """The programs asked for that whoever signed is not named to sign for. SNAP: named to
        apply for the household (7 CFR 273.2(n)(1)). Medicaid: named to sign, or for all matters,
        by one of the people applying (42 CFR 435.923(b)(1), (4)): an adult of a household may
        apply for the rest of it (435.907(a)), so whoever acts for them may, too."""
        named = {
            rep.program
            for rep in self.representatives
            if _same_name(rep.name, self.signature.name)
            and (rep.for_application or rep.sign_application or rep.all_matters)
        }
        asked: list[Literal["medicaid", "snap"]] = []
        if any(p.applying_for for p in self.people):
            asked.append("medicaid")
        if self.snap is not None:
            asked.append("snap")
        return [program for program in asked if program not in named]


class OnlineFiledOut(FilingCreated):
    """``linked``: whether this sign-in now sees the applicant's records under My records. It does
    only when the filing recorded them as someone new; otherwise a worker checks who they are and
    gives them a code."""

    linked: bool


class OwnDraftIn(_Model):
    """A save. ``version``: the one it was opened at, or 0 for a draft never saved.
    ``content``: what the form holds, as the form's own JSON; the API never reads it."""

    version: int = Field(ge=0)
    content: dict[str, Any]

    @model_validator(mode="after")
    def _not_too_large(self) -> Self:
        if len(json_text(self.content)) > MAX_CONTENT_CHARS:
            raise PydanticCustomError("too_large", "Too much to save")
        return self


class OwnDraftSavedOut(_Model):
    submission_key: uuid.UUID
    version: int
    saved_at: datetime


class OwnDraftOut(OwnDraftSavedOut):
    content: dict[str, Any]
