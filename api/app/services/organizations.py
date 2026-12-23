"""Organizations and who belongs to them (#20, #42): docs/architecture/organizations.md.

An account admin creates organizations, renames them and deactivates them, and starts and ends
memberships of people who have signed in. Colleagues share the drafts their organization starts;
the database decides whose that is (``rie_org()``, migration 0034), so nothing here is trusted to.
Memberships are never deleted: one ends, and someone has at most one open. Ending one, or
deactivating an organization (which ends all of its), is final. Nothing here is ever logged.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.models.organization import AppUser, Organization, OrganizationMembership
from app.services.audit import audit_rows

MAX_USERS_LISTED = 50

# Who has signed in, not every request: the row changes only when the username does, or at most
# once an hour.
_UPSERT_USER = text(
    "INSERT INTO app_user (id, subject, username) VALUES (:id, :subject, :username) "
    "ON CONFLICT (subject) DO UPDATE SET username = EXCLUDED.username, last_seen_at = now() "
    "WHERE app_user.username IS DISTINCT FROM EXCLUDED.username "
    "OR app_user.last_seen_at < now() - interval '1 hour'"
)


class OrganizationNotFoundError(Exception):
    pass


class MembershipNotFoundError(Exception):
    pass


class CodeTakenError(Exception):
    pass


class DeactivatedError(Exception):
    """The organization was deactivated: final, so it can't be renamed or joined."""


class MembershipEndedError(Exception):
    pass


class UnknownUserError(Exception):
    """Nobody with this subject has signed in, so there is nobody to add."""


class AlreadyMemberError(Exception):
    def __init__(self, organization: Organization) -> None:
        super().__init__("already a member")
        self.organization = organization


@dataclass(frozen=True)
class Listed:
    organization: Organization
    members: int  # open memberships


@dataclass(frozen=True)
class Member:
    membership: OrganizationMembership
    username: str | None


@dataclass(frozen=True)
class KnownUser:
    user: AppUser
    organization: Organization | None


def record_sign_in(session: Session, subject: str, username: str | None) -> None:
    """Note that ``subject`` signed in with a role, so an account admin can find them. Their own
    sign-in name, kept as bookkeeping: not audited as a write about anyone (the identity provider
    logs sign-ins)."""
    session.execute(_UPSERT_USER, {"id": uuid.uuid4(), "subject": subject, "username": username})
    session.commit()


class Organizations:
    def __init__(self, session: Session) -> None:
        self.session = session

    # -- organizations ----------------------------------------------------------------------

    def listed(self) -> list[Listed]:
        """Every organization, active ones first, by name, with how many belong now."""
        open_count = (
            select(func.count())
            .where(OrganizationMembership.organization_id == Organization.id)
            .where(OrganizationMembership.ended_at.is_(None))
            .scalar_subquery()
        )
        rows = self.session.execute(
            select(Organization, open_count).order_by(
                Organization.deactivated_at.is_not(None), func.lower(Organization.name)
            )
        ).all()
        return [Listed(org, count) for org, count in rows]

    def one(self, organization_id: uuid.UUID) -> Listed:
        found = [x for x in self.listed() if x.organization.id == organization_id]
        if not found:
            raise OrganizationNotFoundError
        return found[0]

    def create(self, code: str, name: str) -> Organization:
        org = Organization(code=code, name=name, created_by=current_context().actor_id)
        try:
            with self.session.begin_nested():
                self.session.add(org)
                self.session.flush()
        except IntegrityError:
            raise CodeTakenError from None
        audit_rows(self.session, AuditAction.CREATE, [org], fields=("code", "name"))
        return org

    def rename(self, organization_id: uuid.UUID, name: str) -> Organization:
        org = self._active(organization_id)
        org.name = name
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, [org], fields=("name",))
        return org

    def deactivate(self, organization_id: uuid.UUID) -> Organization:
        """Final: its members stop sharing through it at once, and their memberships end."""
        org = self._active(organization_id)
        actor, now = current_context().actor_id, datetime.now(UTC)
        org.deactivated_at, org.deactivated_by = now, actor
        ended = list(self._open_memberships(organization_id))
        for membership in ended:
            membership.ended_at, membership.ended_by = now, actor
        self.session.flush()
        audit_rows(
            self.session, AuditAction.UPDATE, [org], fields=("deactivated_at", "deactivated_by")
        )
        if ended:
            audit_rows(self.session, AuditAction.UPDATE, ended, fields=("ended_at", "ended_by"))
        return org

    # -- members ----------------------------------------------------------------------------

    def members(self, organization_id: uuid.UUID) -> list[Member]:
        """Who belongs now, then who did, the latest to leave first."""
        self._get(organization_id)
        rows = self.session.execute(
            select(OrganizationMembership, AppUser.username)
            .join(AppUser, AppUser.subject == OrganizationMembership.subject)
            .where(OrganizationMembership.organization_id == organization_id)
            .order_by(
                OrganizationMembership.ended_at.is_not(None),
                OrganizationMembership.ended_at.desc(),
                func.lower(AppUser.username),
            )
        ).all()
        return [Member(m, username) for m, username in rows]

    def add_member(self, organization_id: uuid.UUID, subject: str) -> Member:
        org = self._active(organization_id)
        user = self.session.scalar(select(AppUser).where(AppUser.subject == subject))
        if user is None:
            raise UnknownUserError
        current = self._membership_of(subject)
        if current is not None:
            raise AlreadyMemberError(self._get(current.organization_id))
        membership = OrganizationMembership(
            organization_id=org.id, subject=subject, started_by=current_context().actor_id
        )
        try:
            with self.session.begin_nested():
                self.session.add(membership)
                self.session.flush()
        except IntegrityError:
            # Added somewhere else at the same moment: the open-membership index refused this.
            raced = self._membership_of(subject)
            raise AlreadyMemberError(
                self._get(raced.organization_id if raced else org.id)
            ) from None
        self.session.refresh(membership)
        audit_rows(self.session, AuditAction.CREATE, [membership], fields=("organization_id",))
        return Member(membership, user.username)

    def end_membership(self, organization_id: uuid.UUID, membership_id: uuid.UUID) -> Member:
        membership = self.session.get(OrganizationMembership, membership_id, with_for_update=True)
        if membership is None or membership.organization_id != organization_id:
            raise MembershipNotFoundError
        if membership.ended_at is not None:
            raise MembershipEndedError
        membership.ended_at, membership.ended_by = datetime.now(UTC), current_context().actor_id
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, [membership], fields=("ended_at", "ended_by"))
        username = self.session.scalar(
            select(AppUser.username).where(AppUser.subject == membership.subject)
        )
        return Member(membership, username)

    # -- people who have signed in ----------------------------------------------------------

    def users(self, query: str) -> list[KnownUser]:
        """People who have signed in whose username contains ``query``, with where they belong."""
        pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        users = self.session.scalars(
            select(AppUser)
            .where(AppUser.username.ilike(pattern, escape="\\"))
            .order_by(func.lower(AppUser.username))
            .limit(MAX_USERS_LISTED)
        ).all()
        out = []
        for user in users:
            current = self._membership_of(user.subject)
            out.append(KnownUser(user, self._get(current.organization_id) if current else None))
        return out

    # -- helpers ----------------------------------------------------------------------------

    def _get(self, organization_id: uuid.UUID) -> Organization:
        org = self.session.get(Organization, organization_id)
        if org is None:
            raise OrganizationNotFoundError
        return org

    def _active(self, organization_id: uuid.UUID) -> Organization:
        org = self.session.get(Organization, organization_id, with_for_update=True)
        if org is None:
            raise OrganizationNotFoundError
        if org.deactivated_at is not None:
            raise DeactivatedError
        return org

    def _open_memberships(self, organization_id: uuid.UUID) -> list[OrganizationMembership]:
        return list(
            self.session.scalars(
                select(OrganizationMembership)
                .where(OrganizationMembership.organization_id == organization_id)
                .where(OrganizationMembership.ended_at.is_(None))
                .with_for_update()
            )
        )

    def _membership_of(self, subject: str) -> OrganizationMembership | None:
        return self.session.scalar(
            select(OrganizationMembership)
            .where(OrganizationMembership.subject == subject)
            .where(OrganizationMembership.ended_at.is_(None))
        )
