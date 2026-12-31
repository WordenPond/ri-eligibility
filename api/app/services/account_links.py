"""Link a sign-in to the person it is, or acts for (#20): docs/architecture/account-links.md.

A worker who has checked who someone is issues a one-time code (``issue``), shown once and never
kept: only its keyed digest is. Signed in, the person types it (``claim``); from then on row-level
security lets their sign-in see that person's records. A worker ends a link (``end``), used or not.
"""

import secrets
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome, current_context
from app.core.config import get_settings
from app.core.crypto import FieldCipher
from app.models.account_link import AccountLink, LinkKind
from app.models.audit import AuditEvent
from app.services.audit import audit_rows, default_audit_log
from app.services.person import LINK_ENDED_FIELDS, PersonService
from app.services.representatives import Representatives

# Letters and digits that can't be read as one another (no I, L, O, U, 0 or 1): 12 of them are
# about 59 bits, shown in three groups of four.
ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
LENGTH = 12
DOMAIN = "account_link"
RESOURCE = "account_link"
ISSUED_FIELDS = ("person_id", "kind", "representative_lineage_id", "expires_at")
CLAIMED_FIELDS = ("subject", "linked_at")
ENDED_FIELDS = LINK_ENDED_FIELDS


class LinkError(Exception):
    """A link can't be issued, claimed or ended as asked."""


class LinkNotFoundError(LinkError):
    """No such link of this person, still in force."""


class NotARepresentativeError(LinkError):
    """No designation of this person in force under that lineage."""


class CodeNotUsableError(LinkError):
    """Wrong, used, ended or expired: the same answer for each, so a guess learns nothing."""


class TooManyTriesError(LinkError):
    """This sign-in typed too many wrong codes today."""


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    return "-".join(raw[i : i + 4] for i in range(0, LENGTH, 4))


def normalized(code: str) -> str:
    """As typed, with case, spaces and dashes ignored."""
    return "".join(c for c in code.upper() if c.isalnum())


class AccountLinks:
    def __init__(self, session: Session, cipher: FieldCipher | None = None) -> None:
        self.session = session
        self.cipher = cipher or FieldCipher()
        self.people = PersonService(session, self.cipher)

    def _digest(self, code: str) -> str:
        return self.cipher.blind_index(normalized(code), DOMAIN)

    # -- staff --------------------------------------------------------------------------

    def issue(
        self,
        person_id: uuid.UUID,
        kind: LinkKind,
        today: date,
        representative: uuid.UUID | None = None,
    ) -> tuple[AccountLink, str]:
        """A link waiting to be claimed, and its code: the only time the code exists."""
        self.people.get(person_id)
        linked = person_id
        if kind is LinkKind.REPRESENTATIVE:
            found = [
                d.row
                for d in Representatives(self.session).in_force({person_id}, today)
                if d.row.lineage_id == representative
            ]
            if not found:
                raise NotARepresentativeError(str(representative))
            linked = found[0].person_id
        elif representative is not None:
            raise NotARepresentativeError(str(representative))
        code = new_code()
        row = AccountLink(
            person_id=linked,
            kind=kind,
            representative_lineage_id=representative,
            code_digest=self._digest(code),
            expires_at=datetime.now(UTC) + timedelta(days=get_settings().account_link_code_days),
            issued_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row], fields=ISSUED_FIELDS)
        return row, code

    def listed(self, person_id: uuid.UUID) -> list[AccountLink]:
        """Every link of this person and the records merged into it, the newest first."""
        self.people.get(person_id)
        return list(
            self.session.scalars(
                select(AccountLink)
                .where(AccountLink.person_id.in_(self.people.records_of(person_id)))
                .order_by(AccountLink.created_at.desc(), AccountLink.id)
            )
        )

    def end(self, person_id: uuid.UUID, link_id: uuid.UUID) -> AccountLink:
        """From now on it gives nothing, and its code can't be used."""
        row = next(
            (r for r in self.listed(person_id) if r.id == link_id and r.ended_at is None), None
        )
        if row is None:
            raise LinkNotFoundError(str(link_id))
        row.ended_at, row.ended_by = datetime.now(UTC), current_context().actor_id
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, [row], fields=ENDED_FIELDS)
        return row

    # -- the signed-in person -----------------------------------------------------------

    def _wrong_today(self) -> int:
        since = datetime.now(UTC) - timedelta(days=1)
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.actor_id == current_context().actor_id)
                .where(AuditEvent.resource_type == RESOURCE)
                .where(AuditEvent.outcome == Outcome.DENIED)
                .where(AuditEvent.occurred_at >= since)
            )
            or 0
        )

    def claim(self, code: str) -> AccountLink:
        """Link the signed-in user to the person the code was issued for."""
        if self._wrong_today() >= get_settings().account_link_tries_per_day:
            raise TooManyTriesError
        found = self.session.scalar(select(func.rie_link_account(self._digest(code))))
        if found is None:
            # Recorded, with nothing of what was typed: it counts against the day's tries.
            default_audit_log().record(
                AuditAction.UPDATE, RESOURCE, [], fields=CLAIMED_FIELDS, outcome=Outcome.DENIED
            )
            raise CodeNotUsableError
        row = self.session.get_one(AccountLink, found, populate_existing=True)
        audit_rows(self.session, AuditAction.UPDATE, [row], fields=CLAIMED_FIELDS)
        return row

    def mine(self) -> list[AccountLink]:
        """The links of the signed-in user still in force, the oldest first."""
        return list(
            self.session.scalars(
                select(AccountLink)
                .where(AccountLink.subject == current_context().actor_id)
                .where(AccountLink.ended_at.is_(None))
                .order_by(AccountLink.linked_at, AccountLink.id)
            )
        )
