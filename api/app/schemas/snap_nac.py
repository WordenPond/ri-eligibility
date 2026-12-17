"""National Accuracy Clearinghouse queries of a SNAP application (#37): docs/architecture/nac.md.

The other State is never part of a response: the household must never learn where the match is
(7 CFR 272.18(c)(3)(iii)), and what a worker sees can end up in a notice.
"""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.notices import Language
from app.schemas.notice import ContactOut, SectionOut


class NacMatchOut(BaseModel):
    match_id: str
    months: list[date]  # the months the other State approved them for
    vulnerable: bool  # the other State flagged them: protect what is shared (c)(9)
    initiated_on: date
    resolution: Literal["not_duplicate", "duplicate"] | None
    resolved_on: date | None
    shared_on: date | None
    notice_given_on: date | None  # the household was given the notice of match results


class NacPersonOut(BaseModel):
    person_id: uuid.UUID
    event: Literal["application", "recertification", "member_add"]
    queried_on: date | None  # None: not queried yet
    waiting_for: list[Literal["ssn", "identity", "residency"]]  # to be verified first
    matches: list[NacMatchOut]


class NacOut(BaseModel):
    people: list[NacPersonOut]


class NacResolutionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: Literal["not_duplicate", "duplicate"]
    resolved_on: date


class NacNoticeOut(BaseModel):
    """The notice of match results, in English or Spanish (7 CFR 272.18(c)(3)(iii)(A)). It never
    says where the match is."""

    application_id: uuid.UUID
    person_id: uuid.UUID  # whom it is about
    match_id: str
    language: Language
    wording_version: int
    draft: bool  # nobody has reviewed the wording
    given: bool  # recorded as given to the household; until then it is dated today
    dated: date
    respond_by: date  # the last day to answer
    addressee: str
    title: str
    disclaimers: list[str]
    sections: list[SectionOut]
    contacts: list[ContactOut]
