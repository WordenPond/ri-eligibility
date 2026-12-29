"""Authentication (OIDC bearer tokens) and role-based authorization, as code (#18).

The API trusts any standard OIDC provider: Keycloak locally, the State's Entra ID or Okta in a
real deployment. Tokens must be signed (RS256/ES256), unexpired, from the configured issuer
and for this API's audience. Roles come from the token's ``roles`` claim.

What each role may do (``ROLE_PERMISSIONS``) and why it may look (``ROLE_PURPOSES``) live here,
reviewed like any other code and covered by tests. Whose records each role may see
(``ROLE_SCOPES``) is enforced by row-level security (#20, docs/architecture/record-scope.md).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import jwt

from app.core.audit import EVERYONE, Purpose, RecordScope
from app.core.config import SECOND_FACTORS


class Role(StrEnum):
    APPLICANT = "applicant"
    AUTHORIZED_REPRESENTATIVE = "authorized_representative"
    ASSISTER = "assister"  # navigator / certified application counselor
    ELIGIBILITY_WORKER = "eligibility_worker"
    SUPERVISOR = "supervisor"
    POLICY_ADMIN = "policy_admin"
    AUDITOR = "auditor"
    # Decides a fair hearing (#47): reads and replays determinations, but is never the worker
    # whose decision is under appeal (42 CFR 431.10(b)), so HEARING_DECIDE stays off _WORKER.
    HEARING_OFFICER = "hearing_officer"
    # Manages organizations and who belongs to them (docs/architecture/organizations.md).
    ACCOUNT_ADMIN = "account_admin"


class Permission(StrEnum):
    PROFILE_READ = "profile:read"  # one's own sign-in identity
    OWN_RECORD_READ = "own_record:read"  # an applicant's own household (scoped in #20)
    # Link one's sign-in to a person with the code a worker gave (#20).
    OWN_RECORD_LINK = "own_record:link"
    # File an application online, signed, and save one's own to finish later (#20, #42).
    OWN_APPLICATION_FILE = "own_application:file"
    # Give someone a code that links their sign-in to a person, and end such a link (#20).
    ACCOUNT_LINK = "account:link"
    PERSON_READ = "person:read"
    PERSON_WRITE = "person:write"
    IDENTIFIER_REVEAL = "identifier:reveal"  # decrypt SSNs, account and document numbers
    # Federal tax information (IRS Pub 1075), only for FTI_PURPOSES. Deployments must also
    # require current disclosure-awareness training and a background check (PS-3, AT-2/3).
    FTI_READ = "fti:read"
    AUDIT_READ = "audit:read"
    # See every worker's activity, statewide: workload counts and, audited, what they did on which
    # records (ADR 0011). Not audit:read, which is about people's records.
    WORKER_ACTIVITY_READ = "worker_activity:read"
    # Run the statewide reports and metrics (ADR 0012): totals only, never a person.
    REPORT_RUN = "report:run"
    # Decide an application, and see a determination: everyone's facts and how they were used.
    DETERMINATION_CREATE = "determination:create"
    DETERMINATION_READ = "determination:read"
    # Re-run a stored determination and compare (appeals, quality control); returns no data.
    DETERMINATION_REPLAY = "determination:replay"
    # Record that a household was given a notice (#130).
    NOTICE_RECORD = "notice:record"
    # Record answers and proof after an application is filed, and what another source contradicts.
    EVIDENCE_RECORD = "evidence:record"
    POLICY_MANAGE = "policy:manage"  # rules and parameters, never people's data
    # A fair hearing (#47): ask for one and schedule it (a worker or supervisor's authority) vs.
    # decide it (a hearing officer's, kept separate: 42 CFR 431.10(b)).
    HEARING_RECORD = "hearing:record"
    HEARING_DECIDE = "hearing:decide"
    # Organizations (navigator and counselor agencies) and their members; never case data.
    ACCOUNT_MANAGE = "account:manage"


_WORKER = frozenset(
    {
        Permission.PROFILE_READ,
        Permission.PERSON_READ,
        Permission.PERSON_WRITE,
        Permission.IDENTIFIER_REVEAL,
        Permission.FTI_READ,
        Permission.DETERMINATION_CREATE,
        Permission.DETERMINATION_READ,
        Permission.DETERMINATION_REPLAY,
        Permission.NOTICE_RECORD,
        Permission.EVIDENCE_RECORD,
        Permission.ACCOUNT_LINK,
        Permission.HEARING_RECORD,
    }
)

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.APPLICANT: frozenset(
        {
            Permission.PROFILE_READ,
            Permission.OWN_RECORD_READ,
            Permission.OWN_RECORD_LINK,
            Permission.OWN_APPLICATION_FILE,
        }
    ),
    Role.AUTHORIZED_REPRESENTATIVE: frozenset(
        {
            Permission.PROFILE_READ,
            Permission.OWN_RECORD_READ,
            Permission.OWN_RECORD_LINK,
            # For someone who named them, signed as their representative (apply-online.md).
            Permission.OWN_APPLICATION_FILE,
        }
    ),
    # Assisters help people apply; they never see decrypted identifiers or determinations, and
    # never vouch for the proof of those they help.
    Role.ASSISTER: frozenset(
        {Permission.PROFILE_READ, Permission.PERSON_READ, Permission.PERSON_WRITE}
    ),
    Role.ELIGIBILITY_WORKER: _WORKER,
    # Supervisors review their staff's access (research 05 §B5) and their workload (ADR 0011).
    Role.SUPERVISOR: _WORKER
    | {Permission.AUDIT_READ, Permission.WORKER_ACTIVITY_READ, Permission.REPORT_RUN},
    # Least privilege: policy admins manage rules, not people; auditors read the audit log.
    Role.POLICY_ADMIN: frozenset({Permission.PROFILE_READ, Permission.POLICY_MANAGE}),
    Role.AUDITOR: frozenset(
        {Permission.PROFILE_READ, Permission.AUDIT_READ, Permission.DETERMINATION_REPLAY}
    ),
    # Reads and replays the determination under appeal, and decides the hearing; never records
    # one (that's the worker's or supervisor's act) and never the broader worker bundle.
    Role.HEARING_OFFICER: frozenset(
        {
            Permission.PROFILE_READ,
            Permission.DETERMINATION_READ,
            Permission.DETERMINATION_REPLAY,
            Permission.HEARING_DECIDE,
        }
    ),
    # Separation of duties (AC-5): whoever decides who shares what sees no case data.
    Role.ACCOUNT_ADMIN: frozenset({Permission.PROFILE_READ, Permission.ACCOUNT_MANAGE}),
}

# Purposes of use each role may claim; the first is its default.
ROLE_PURPOSES: dict[Role, tuple[Purpose, ...]] = {
    Role.APPLICANT: (Purpose.CLIENT_REQUEST,),
    Role.AUTHORIZED_REPRESENTATIVE: (Purpose.CLIENT_REQUEST,),
    Role.ASSISTER: (Purpose.CASE_MANAGEMENT,),
    Role.ELIGIBILITY_WORKER: (
        Purpose.CASE_MANAGEMENT,
        Purpose.ELIGIBILITY_DETERMINATION,
        Purpose.APPEAL,
        Purpose.BREAK_THE_GLASS,
    ),
    Role.SUPERVISOR: (
        Purpose.CASE_MANAGEMENT,
        Purpose.ELIGIBILITY_DETERMINATION,
        Purpose.APPEAL,
        Purpose.QUALITY_CONTROL,
        Purpose.AUDIT_REVIEW,
        Purpose.REPORTING,
        Purpose.BREAK_THE_GLASS,
    ),
    Role.POLICY_ADMIN: (Purpose.SYSTEM_MAINTENANCE,),
    Role.AUDITOR: (Purpose.AUDIT_REVIEW, Purpose.QUALITY_CONTROL, Purpose.PROGRAM_INTEGRITY),
    Role.HEARING_OFFICER: (Purpose.APPEAL,),
    Role.ACCOUNT_ADMIN: (Purpose.SYSTEM_MAINTENANCE,),
}

# Whose records each role may see (#20). A user's scope is the union over their roles. Applicants
# and representatives see the person their sign-in is linked to (none until it is); policy
# administrators manage rules, never people.
ROLE_SCOPES: dict[Role, frozenset[RecordScope]] = {
    # Applicants also see what they filed themself online, as assisters do (apply-online.md).
    Role.APPLICANT: frozenset({RecordScope.OWN, RecordScope.FILED}),
    Role.AUTHORIZED_REPRESENTATIVE: frozenset({RecordScope.OWN}),
    # The people on the applications they filed, and nobody else (research 04 §6.5).
    Role.ASSISTER: frozenset({RecordScope.FILED}),
    Role.ELIGIBILITY_WORKER: EVERYONE,
    Role.SUPERVISOR: EVERYONE,
    Role.POLICY_ADMIN: frozenset(),
    Role.AUDITOR: EVERYONE,
    # Decides a hearing on any program's determination, for whoever appealed (42 CFR 431.10(b));
    # never the worker's narrower scope, since the hearing officer has no prior relationship to
    # the person under appeal.
    Role.HEARING_OFFICER: EVERYONE,
    Role.ACCOUNT_ADMIN: frozenset(),
}

# Staff whose work the supervisor's dashboard shows (ADR 0011): those who do casework. Assisters,
# applicants and representatives are not staff; auditors and policy administrators do no casework.
STAFF_ROLES = frozenset({Role.ELIGIBILITY_WORKER, Role.SUPERVISOR})

# When a user holds several roles, the default purpose comes from the first of these they hold.
ROLE_PRIORITY = (
    Role.ELIGIBILITY_WORKER,
    Role.SUPERVISOR,
    Role.HEARING_OFFICER,
    Role.ASSISTER,
    Role.AUDITOR,
    Role.POLICY_ADMIN,
    Role.ACCOUNT_ADMIN,
    Role.AUTHORIZED_REPRESENTATIVE,
    Role.APPLICANT,
)
ALGORITHMS = ["RS256", "ES256"]


class AuthError(Exception):
    """The request is not authenticated (missing, malformed, expired or untrusted token)."""


class SecondFactorRequiredError(AuthError):
    """Signed in without a second factor: the token's ``amr`` names none (RFC 9470)."""


class AuthUnavailableError(Exception):
    """The identity provider's signing keys could not be fetched."""


@dataclass(frozen=True)
class Principal:
    subject: str  # the IdP's stable user id: the audit actor (never a name or email)
    username: str | None
    roles: frozenset[Role]

    @property
    def permissions(self) -> frozenset[Permission]:
        return frozenset().union(*(ROLE_PERMISSIONS[r] for r in self.roles))

    @property
    def purposes(self) -> tuple[Purpose, ...]:
        allowed: dict[Purpose, None] = {}
        for role in ROLE_PRIORITY:
            if role in self.roles:
                allowed.update(dict.fromkeys(ROLE_PURPOSES[role]))
        return tuple(allowed)

    @property
    def scope(self) -> frozenset[RecordScope]:
        return frozenset().union(*(ROLE_SCOPES[r] for r in self.roles))

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions


# Given a token, return the key that verifies it.
KeyResolver = Callable[[str], Any]


def jwks_resolver(jwks_url: str) -> KeyResolver:
    """Keys from the IdP's JWKS endpoint, cached and refreshed when an unknown kid appears."""
    client = jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=300, timeout=5)

    def resolve(token: str) -> Any:
        try:
            return client.get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientConnectionError as exc:
            raise AuthUnavailableError("identity provider keys unavailable") from exc

    return resolve


class TokenVerifier:
    """Checks a token's signature, issuer, audience and times, and that whoever it names signed
    in with a second factor: its ``amr`` names one of ``second_factors`` (SECOND_FACTORS unless
    the provider names them differently). Never empty: there is no way to switch this off."""

    def __init__(
        self,
        issuer: str,
        audience: str,
        keys: KeyResolver,
        second_factors: Iterable[str] = SECOND_FACTORS,
    ) -> None:
        self.issuer = issuer
        self.audience = audience
        self.keys = keys
        self.second_factors = frozenset(second_factors)
        if not self.second_factors:
            raise ValueError("a token must show a second factor: name at least one method")

    def verify(self, token: str) -> Principal:
        try:
            claims = jwt.decode(
                token,
                self.keys(token),
                algorithms=ALGORITHMS,
                audience=self.audience,
                issuer=self.issuer,
                leeway=30,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthError("invalid token") from exc
        methods = claims.get("amr")
        if not isinstance(methods, list) or self.second_factors.isdisjoint(map(str, methods)):
            raise SecondFactorRequiredError("signed in without a second factor")
        raw_roles = claims.get("roles", [])
        if not isinstance(raw_roles, list):
            raise AuthError("invalid token")
        known = {r.value for r in Role}
        return Principal(
            subject=str(claims["sub"]),
            username=claims.get("preferred_username"),
            roles=frozenset(Role(r) for r in raw_roles if r in known),
        )
