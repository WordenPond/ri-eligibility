"""Organizations and their members, for account admins (#20): docs/architecture/organizations.md.

Every route needs ``account:manage``, which only account admins hold and which shows no case data.
Changes are audited by the service; lists of people who have signed in, and of members, are
recorded as disclosures.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.models.organization import Organization
from app.routes.security import authorize
from app.schemas.organizations import (
    MemberIn,
    MemberListOut,
    MemberOut,
    OrganizationIn,
    OrganizationListOut,
    OrganizationOut,
    OrganizationRefOut,
    RenameIn,
    UserListOut,
    UserOut,
)
from app.services.audit import default_audit_log
from app.services.organizations import (
    AlreadyMemberError,
    CodeTakenError,
    DeactivatedError,
    Listed,
    Member,
    MembershipEndedError,
    MembershipNotFoundError,
    OrganizationNotFoundError,
    Organizations,
    UnknownUserError,
)

router = APIRouter(tags=["organizations"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[Principal, Depends(authorize(Permission.ACCOUNT_MANAGE))]
ORGS = "/v1/organizations"


def _problem(
    code: int, kind: str, msg: str, loc: list[str] | None = None, **extra: object
) -> HTTPException:
    problem: dict[str, object] = {"type": kind, "loc": loc or ["path"], "msg": msg, **extra}
    return HTTPException(code, detail=[problem])


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="not found")


def _deactivated() -> HTTPException:
    return _problem(status.HTTP_409_CONFLICT, "deactivated", "This organization was deactivated")


def _org(found: Listed | Organization, members: int | None = None) -> OrganizationOut:
    org = found.organization if isinstance(found, Listed) else found
    count = found.members if isinstance(found, Listed) else members or 0
    return OrganizationOut(
        id=org.id,
        code=org.code,
        name=org.name,
        active=org.deactivated_at is None,
        deactivated_at=org.deactivated_at,
        members=count,
    )


def _member(found: Member) -> MemberOut:
    m = found.membership
    return MemberOut(
        id=m.id,
        subject=m.subject,
        username=found.username,
        started_at=m.started_at,
        ended_at=m.ended_at,
    )


@router.get(ORGS)
async def list_organizations(_: Admin, session: Db) -> OrganizationListOut:
    """Every organization, active ones first, with how many belong now."""

    def run() -> OrganizationListOut:
        return OrganizationListOut(organizations=[_org(x) for x in Organizations(session).listed()])

    return await run_in_threadpool(run)


@router.post(ORGS, status_code=status.HTTP_201_CREATED)
async def create_organization(body: OrganizationIn, _: Admin, session: Db) -> OrganizationOut:
    """409 ``code_taken`` if another organization has the code."""

    def run() -> OrganizationOut:
        try:
            org = Organizations(session).create(body.code, body.name)
        except CodeTakenError:
            raise _problem(
                status.HTTP_409_CONFLICT,
                "code_taken",
                "Another organization has this code",
                ["body", "code"],
            ) from None
        session.commit()
        return _org(org, 0)

    return await run_in_threadpool(run)


@router.patch(ORGS + "/{organization_id}")
async def rename_organization(
    organization_id: uuid.UUID, body: RenameIn, _: Admin, session: Db
) -> OrganizationOut:
    """404 if unknown; 409 ``deactivated``."""

    def run() -> OrganizationOut:
        orgs = Organizations(session)
        try:
            orgs.rename(organization_id, body.name)
        except OrganizationNotFoundError:
            raise _not_found() from None
        except DeactivatedError:
            raise _deactivated() from None
        session.commit()
        return _org(orgs.one(organization_id))

    return await run_in_threadpool(run)


@router.post(ORGS + "/{organization_id}/deactivate")
async def deactivate_organization(
    organization_id: uuid.UUID, _: Admin, session: Db
) -> OrganizationOut:
    """Final: nobody shares through it any more, and every membership in it ends. 404; 409."""

    def run() -> OrganizationOut:
        orgs = Organizations(session)
        try:
            orgs.deactivate(organization_id)
        except OrganizationNotFoundError:
            raise _not_found() from None
        except DeactivatedError:
            raise _deactivated() from None
        session.commit()
        return _org(orgs.one(organization_id))

    return await run_in_threadpool(run)


@router.get(ORGS + "/{organization_id}/members")
async def list_members(organization_id: uuid.UUID, _: Admin, session: Db) -> MemberListOut:
    """Who belongs now, then who did. 404 if unknown."""

    def run() -> MemberListOut:
        try:
            found = Organizations(session).members(organization_id)
        except OrganizationNotFoundError:
            raise _not_found() from None
        if found:
            default_audit_log().record_disclosure(
                session, [m.membership for m in found], fields=("subject", "username")
            )
        return MemberListOut(members=[_member(m) for m in found])

    return await run_in_threadpool(run)


@router.post(ORGS + "/{organization_id}/members", status_code=status.HTTP_201_CREATED)
async def add_member(
    organization_id: uuid.UUID, body: MemberIn, _: Admin, session: Db
) -> MemberOut:
    """Someone who has signed in. 422 ``unknown_user``; 409 ``already_member`` (with the
    organization they belong to now) or ``deactivated``; 404 if the organization is unknown."""

    def run() -> MemberOut:
        try:
            added = Organizations(session).add_member(organization_id, body.subject)
        except OrganizationNotFoundError:
            raise _not_found() from None
        except DeactivatedError:
            raise _deactivated() from None
        except UnknownUserError:
            raise _problem(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "unknown_user",
                "Nobody with this id has signed in",
                ["body", "subject"],
            ) from None
        except AlreadyMemberError as error:
            org = error.organization
            raise _problem(
                status.HTTP_409_CONFLICT,
                "already_member",
                "They belong to an organization now; end that membership first",
                ["body", "subject"],
                organization={"id": str(org.id), "name": org.name},
            ) from None
        session.commit()
        return _member(added)

    return await run_in_threadpool(run)


@router.post(ORGS + "/{organization_id}/members/{membership_id}/end")
async def end_membership(
    organization_id: uuid.UUID, membership_id: uuid.UUID, _: Admin, session: Db
) -> MemberOut:
    """Final: from now on they share nothing through this organization. 404; 409 ``ended``."""

    def run() -> MemberOut:
        try:
            ended = Organizations(session).end_membership(organization_id, membership_id)
        except MembershipNotFoundError:
            raise _not_found() from None
        except MembershipEndedError:
            raise _problem(status.HTTP_409_CONFLICT, "ended", "This membership has ended") from None
        session.commit()
        return _member(ended)

    return await run_in_threadpool(run)


@router.get("/v1/users")
async def list_users(
    _: Admin, session: Db, q: Annotated[str, Query(max_length=200)] = ""
) -> UserListOut:
    """People who have signed in whose username contains ``q``, with where they belong now."""

    def run() -> UserListOut:
        found = Organizations(session).users(q)
        if found:
            default_audit_log().record_disclosure(
                session, [u.user for u in found], fields=("subject", "username")
            )
        return UserListOut(
            users=[
                UserOut(
                    subject=u.user.subject,
                    username=u.user.username,
                    organization=OrganizationRefOut(id=u.organization.id, name=u.organization.name)
                    if u.organization
                    else None,
                )
                for u in found
            ]
        )

    return await run_in_threadpool(run)
