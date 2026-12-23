"""The notices someone signed in was given (#42): docs/architecture/account-links.md#notices.

Only notices recorded as given (``notice_delivery``) are listed: someone never reads a notice
online before it was given to them, so a change waiting on its notice can't be learned of early.
Each is written again from its decision, in the language it was given in, and shown only when
its words are the version that was given; otherwise it is refused, never shown in other words.
Row-level security decides whose notices a sign-in may read ([record-scope.md](record-scope.md)).

Not yet: the notice that a SNAP period ends and the notice of missed interview. They are dated
the day they are given and written from the application as it stands, so they can't be written
again exactly as given.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.determinations import Determination
from app.models.notices import NoticeDelivery
from app.models.person import Person
from app.notices import Language
from app.schemas.notice import NOT_A_DECISIONS
from app.services.notices import NoNoticeError, Notice, NoticeService
from app.services.person import PersonService
from app.services.person_case import PersonNotFoundError


class MyNoticeNotFoundError(LookupError):
    """No such notice given to this person, or none this sign-in may read."""


@dataclass(frozen=True)
class Given:
    """A notice that was given, and the decision it is the notice of."""

    delivery: NoticeDelivery
    decision: Determination


@dataclass(frozen=True)
class Written:
    given: Given
    notice: Notice


class MyNotices:
    """Raises ``PersonNotFoundError`` (from the case view) for someone this sign-in can't see."""

    def __init__(self, session: Session, person_id: uuid.UUID) -> None:
        if session.get(Person, person_id) is None:
            raise PersonNotFoundError(str(person_id))
        self.session = session
        self.records = PersonService(session).records_of(person_id)

    def given(self) -> list[Given]:
        """Every notice of a decision given about this person, the latest first."""
        rows = self.session.execute(
            select(NoticeDelivery, Determination)
            .join(Determination, Determination.id == NoticeDelivery.determination_id)
            .where(
                NoticeDelivery.person_id.in_(self.records),
                NoticeDelivery.kind.not_in(NOT_A_DECISIONS),
            )
            .order_by(NoticeDelivery.given_on.desc(), NoticeDelivery.created_at.desc())
        )
        return [Given(delivery, decision) for delivery, decision in rows]

    def written(self, delivery_id: uuid.UUID) -> Written:
        """The notice as it was given. Raises ``MyNoticeNotFoundError``, or ``NoNoticeError``
        when it can't be written again as given: ``wording_changed`` when its words are no longer
        the version given, or a reason of the notice's own (``name_missing`` when someone named
        in it isn't someone this sign-in may see)."""
        found = next((g for g in self.given() if g.delivery.id == delivery_id), None)
        if found is None:
            raise MyNoticeNotFoundError(str(delivery_id))
        delivery = found.delivery
        notice = NoticeService(self.session).notice(
            found.decision, Language(delivery.language), delivery.representative_lineage_id
        )
        if (notice.out.wording_version, notice.out.kind) != (
            delivery.wording_version,
            delivery.kind,
        ):
            raise NoNoticeError(
                "wording_changed", "This notice can't be written again in the words given"
            )
        return Written(found, notice)


__all__ = ["Given", "MyNoticeNotFoundError", "MyNotices", "Written"]
