"""Applying online (#20, #42): docs/architecture/apply-online.md.

The applicant fills in the one application for several programs themself, and signs it: they type
their name and agree to the attestation (7 CFR 273.2(c)(1); 42 CFR 435.907(f)). It is filed on the
day it is received, in Rhode Island, whatever date the form says.
"""

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.models.online_application import SignatureLanguage
from app.schemas.application_drafts import MAX_CONTENT_CHARS, json_text
from app.schemas.one_application import FilingCreated, OneApplicationIn
from app.schemas.snap_application import _Model

# Each wording of the attestation the form has shown, by the day it was first shown. Its words are
# the form's (frontend/src/i18n/locales/{en,es}.json, ``applyOnline.sign.attestation``); a changed
# wording is a new entry, so what someone agreed to can always be read again.
Attestation = Literal["2026-12-22"]


class SignatureIn(_Model):
    """``name``: the applicant's name as they typed it, their signature. ``attested``: that they
    agreed to the attestation ``attestation``, shown in ``language``."""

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


class OnlineApplicationIn(OneApplicationIn):
    """The one application, signed. ``submission_key`` is required: a retry, and the draft saved
    with it, are the same filing."""

    submission_key: uuid.UUID
    signature: SignatureIn

    def as_filed(self, on: Any) -> OneApplicationIn:
        """What is filed: the application as of ``on``, the day it was received, checked again."""
        fields = self.model_dump(exclude={"signature"})
        return OneApplicationIn.model_validate(fields | {"application_date": on})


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
