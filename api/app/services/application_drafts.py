"""Applications saved to finish later (#42): docs/architecture/application-drafts.md.

What was typed is kept encrypted, bound to its draft, until the application is filed or the draft
is discarded; then it is erased and only the row's dates and actors stay, for the audit trail. Staff
see every draft; an assister those they started or saved, those started in their organization, and
one handed to them by its key (#20). Social Security numbers in a draft are shown only to those who
may reveal identifiers; to anyone else as their last four digits, and a save or a filing that
sends that mask back keeps the number on record (``masked``, ``unmask``, ``number_on_draft``).
Nothing here is ever logged.
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, nulls_last, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.crypto import FieldCipher
from app.models.application_draft import ApplicationDraft, DraftClosed, DraftForm
from app.services.audit import audit_rows

SAVED_FIELDS = ("application_date", "content", "names", "version", "saved_by", "saved_at")
CLOSED_FIELDS = ("content", "names", "closed_at", "closed_as", "closed_by")


class DraftNotFoundError(Exception):
    """No draft has this key, or it was typed into the other form."""


class DraftClosedError(Exception):
    def __init__(self, closed_as: DraftClosed) -> None:
        super().__init__(closed_as.value)
        self.closed_as = closed_as


class DraftStaleError(Exception):
    """Someone saved it since the version the save started from."""


class DraftMaskedError(Exception):
    """A masked number came back that is not the mask of the one on record at its place."""

    def __init__(self, loc: list[str | int]) -> None:
        super().__init__("masked identifier")
        self.loc = loc


# The fields of a draft that hold a Social Security number, wherever they are in the form's JSON.
IDENTIFIER_KEYS = frozenset({"ssn"})
MASK = "\u2022"  # •, which no number has: a value with one is a mask
_HIDDEN = f"{MASK * 3}-{MASK * 2}-"


def mask_of(value: str) -> str:
    """What someone who may not reveal identifiers sees of a number: its last four digits, or
    nothing of one typed only in part. A value with no digit (blank) is shown as it is."""
    digits = re.sub(r"\D", "", value)
    if not digits:
        return value
    return _HIDDEN + (digits[-4:] if len(digits) >= 4 else MASK * 4)


def masked(content: Any) -> Any:
    """``content`` with every number in it masked (``mask_of``)."""
    if isinstance(content, dict):
        return {
            k: mask_of(v) if k in IDENTIFIER_KEYS and isinstance(v, str) else masked(v)
            for k, v in content.items()
        }
    if isinstance(content, list):
        return [masked(v) for v in content]
    return content


def unmask(content: Any, stored: Any, loc: list[str | int] | None = None) -> Any:
    """``content`` with each mask sent back replaced by the number on record at the same place,
    of which it is the mask. Raises ``DraftMaskedError`` for one that is not: never stored."""
    loc = loc or []
    if isinstance(content, dict):
        out = {}
        for k, v in content.items():
            was = stored.get(k) if isinstance(stored, dict) else None
            if k in IDENTIFIER_KEYS and isinstance(v, str) and MASK in v:
                if not (isinstance(was, str) and v != was and mask_of(was) == v):
                    raise DraftMaskedError([*loc, k])
                out[k] = was
            else:
                out[k] = unmask(v, was, [*loc, k])
        return out
    if isinstance(content, list):
        olds = stored if isinstance(stored, list) else []
        return [
            unmask(v, olds[i] if i < len(olds) else None, [*loc, i]) for i, v in enumerate(content)
        ]
    return content


@dataclass(frozen=True)
class Opened:
    row: ApplicationDraft
    names: list[dict[str, str]]
    content: dict[str, Any] | None  # none when only listed


def _content_context(key: uuid.UUID) -> str:
    return f"application_draft:{key}"


def _names_context(key: uuid.UUID) -> str:
    return f"application_draft_names:{key}"


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _erase(row: ApplicationDraft, closed_as: DraftClosed) -> None:
    row.content_ciphertext = None
    row.names_ciphertext = None
    row.content_digest = None
    row.closed_at = datetime.now(UTC)
    row.closed_as = closed_as
    # Whoever completes it is on the row as well as on its audit event (current_context fails
    # closed, so there is always one).
    row.closed_by = current_context().actor_id


def hold_key(session: Session, key: uuid.UUID) -> None:
    """Whoever has a draft's key may open it (#20): row-level security lets an assister see the
    drafts they saved, and the one whose key they give, which a colleague handed to them. The key
    is random and never logged; it is held for this transaction only."""
    session.execute(select(func.set_config("rie.draft_key", str(key), True)))


def close_filed(session: Session, key: uuid.UUID | None) -> None:
    """The application typed into the draft with this key was filed: erase what was typed. Called
    in the filing's own transaction, so a draft never outlives its application."""
    if key is None:
        return
    hold_key(session, key)
    row = session.get(ApplicationDraft, key, with_for_update=True)
    if row is None or row.closed_at is not None:
        return
    _erase(row, DraftClosed.FILED)
    session.flush()
    audit_rows(session, AuditAction.UPDATE, [row], fields=CLOSED_FIELDS)


class ApplicationDrafts:
    def __init__(self, session: Session, cipher: FieldCipher | None = None) -> None:
        self.session = session
        self.cipher = cipher or FieldCipher()

    def save(
        self,
        key: uuid.UUID,
        form: DraftForm,
        version: int,
        application_date: date | None,
        names: list[dict[str, str]],
        content: dict[str, Any],
    ) -> tuple[ApplicationDraft, bool]:
        """Save what was typed, over ``version`` (0 for a draft never saved). Returns the row and
        whether this save changed anything: a save resent with the same content, after its answer
        was lost, changes nothing and is no conflict."""
        hold_key(self.session, key)
        row = self.session.get(ApplicationDraft, key, with_for_update=True)
        if row is not None and row.form != form:
            raise DraftNotFoundError
        if row is not None and row.closed_as is not None:
            raise DraftClosedError(row.closed_as)
        # A number shown masked and sent back unchanged keeps the one on record.
        stored = None if row is None else self._content(row)
        content = unmask(content, stored)
        text = _canonical(content)
        digest = self.cipher.blind_index(text, _content_context(key))
        if row is not None and version != row.version:
            if digest == row.content_digest:
                return row, False
            raise DraftStaleError
        if row is None and version != 0:
            raise DraftNotFoundError
        actor, now = current_context().actor_id, datetime.now(UTC)
        if row is None:
            # Its organization is stamped by the database, from the starter's membership.
            row = ApplicationDraft(submission_key=key, form=form, version=0, created_by=actor)
            self.session.add(row)
        row.application_date = application_date
        row.content_ciphertext = self.cipher.encrypt(text, _content_context(key))
        row.names_ciphertext = self.cipher.encrypt(_canonical(names), _names_context(key))
        row.content_digest = digest
        row.version += 1
        row.saved_by, row.saved_at = actor, now
        self.session.flush()
        action = AuditAction.CREATE if row.version == 1 else AuditAction.UPDATE
        audit_rows(self.session, action, [row], fields=SAVED_FIELDS)
        return row, True

    def open(self, key: uuid.UUID) -> Opened:
        """Everything that was typed, to finish it."""
        row = self._open_row(key)
        return Opened(row, self._names(row), self._content(row))

    def number_on_draft(self, key: uuid.UUID, path: list[str], shown: str) -> str | None:
        """The number at ``path`` in the open draft with this key, if ``shown`` is its mask: what
        a filing from that draft meant. None if there is no such draft, number or match."""
        try:
            content: Any = self._content(self._open_row(key))
        except (DraftNotFoundError, DraftClosedError):
            return None
        for part in path:
            content = content.get(part) if isinstance(content, dict) else None
        if isinstance(content, str) and mask_of(content).replace("-", "") == shown.replace("-", ""):
            return content
        return None

    def listed(self) -> list[Opened]:
        """Every draft still open that the caller may see, the oldest application date first: the
        household's days run from it. Staff see everyone's; an assister, those they started or
        saved, and those started in their organization (#20)."""
        rows = self.session.scalars(
            select(ApplicationDraft)
            .where(ApplicationDraft.closed_at.is_(None))
            .order_by(
                nulls_last(ApplicationDraft.application_date.asc()),
                ApplicationDraft.saved_at,
            )
        )
        return [Opened(row, self._names(row), None) for row in rows]

    def discard(self, key: uuid.UUID) -> ApplicationDraft:
        """Throw it away: what was typed is erased. Nothing was filed, so nothing else changes."""
        row = self._open_row(key, lock=True)
        _erase(row, DraftClosed.DISCARDED)
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, [row], fields=CLOSED_FIELDS)
        return row

    def _open_row(self, key: uuid.UUID, *, lock: bool = False) -> ApplicationDraft:
        hold_key(self.session, key)
        row = self.session.get(ApplicationDraft, key, with_for_update=lock)
        if row is None:
            raise DraftNotFoundError
        if row.closed_as is not None:
            raise DraftClosedError(row.closed_as)
        return row

    def _content(self, row: ApplicationDraft) -> Any:
        return json.loads(
            self._decrypt(row.content_ciphertext, _content_context(row.submission_key))
        )

    def _names(self, row: ApplicationDraft) -> list[dict[str, str]]:
        found: list[dict[str, str]] = json.loads(
            self._decrypt(row.names_ciphertext, _names_context(row.submission_key))
        )
        return found

    def _decrypt(self, token: str | None, context: str) -> str:
        if token is None:  # the database keeps an open draft from having none
            raise DraftNotFoundError
        return self.cipher.decrypt(token, context)
