import json
import os

import pytest
from fastapi.testclient import TestClient
from hypothesis import settings

# The suite runs as the API's least-privilege role; the owner migrates and purges between tests.
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://rie_api:rie_api_local_dev@localhost:5432/rie_test",  # gitleaks:allow
)
os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql://rie:rie_local_dev@localhost:5432/rie_test",  # gitleaks:allow
)
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-used-anywhere-real-0123456789")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("LOG_JSON", "true")
# Test-only, deliberately non-secret keys (base64 of readable 32-byte strings). Two keys so
# rotation can be tested: "t-old" still decrypts, "t2" encrypts.
os.environ.update(
    {
        "PII_KEYS": json.dumps(
            {
                "t-old": "dGVzdC1vbmx5LW9sZC1rZXktbm90LXNlY3JldC0wMDE=",  # gitleaks:allow
                "t2": "dGVzdC1vbmx5LXBpaS1rZXktbm90LXNlY3JldC0wMDI=",  # gitleaks:allow
            }
        ),
        "PII_ACTIVE_KEY_ID": "t2",
        "BLIND_INDEX_KEY": "dGVzdC1vbmx5LWJsaW5kLWluZGV4LW5vdC1zZWNyZXQ=",  # gitleaks:allow
        "ALLOW_SYNTHETIC_IDENTIFIERS": "true",
        # The development stack sets it. A test that needs it turns it on (``demo_mode``).
        "DEMO_MODE": "false",
        # Tests verify tokens with their own key (tests/test_auth.py); these URLs are never
        # fetched.
        "OIDC_ISSUER": "https://idp.test.invalid/realms/ri-eligibility",
        "OIDC_JWKS_URL": "https://idp.test.invalid/realms/ri-eligibility/certs",
    }
)

import time
from collections.abc import Callable, Iterator
from itertools import islice
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import Connection, Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (register every model for db_session cleanup)
from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.auth import TokenVerifier
from app.core.config import get_settings
from app.db.base import Base
from app.facts import REGISTRY
from app.facts.registry import FactTypeRegistry
from app.main import create_app
from app.services import (
    asset_data,
    benefit_data,
    income_data,
    nac,
    state_benefit_data,
    status_data,
)
from app.services.facts import SyncResult, sync_registry
from app.services.parameters import load_parameters
from tests.auth_helpers import AUDIENCE, ISSUER
from tests.clock import wait_out_midnight
from tests.db_helpers import DemoMode, RegisterFacts

# Property tests: the same examples every run (no flaky CI) and no example database on disk.
settings.register_profile("repo", derandomize=True, database=None, deadline=None)
settings.load_profile("repo")


@pytest.fixture(autouse=True)
def audit_actor() -> Iterator[AuditContext]:
    """Audited operations fail closed, so tests act as a clearly-labeled test actor."""
    with acting_as(AuditContext("test-suite", ActorType.SYSTEM, Purpose.TESTING)) as ctx:
        yield ctx


@pytest.fixture(autouse=True)
def fresh_synthetic_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts with empty synthetic stand-ins for the outside services. They are module
    singletons, and a test that asked one without a fixture that empties it afterwards changed
    what the next test on the same worker counted (#363's CI: wage data asked twice)."""
    for module, client in (
        (asset_data, asset_data.SyntheticAssetData),
        (benefit_data, benefit_data.SyntheticBenefitData),
        (income_data, income_data.SyntheticIncomeData),
        (nac, nac.SyntheticNac),
        (state_benefit_data, state_benefit_data.SyntheticStateBenefitData),
        (status_data, status_data.SyntheticStatusData),
    ):
        monkeypatch.setattr(module, "_SYNTHETIC", client())


@pytest.fixture
def demo_mode(monkeypatch: pytest.MonkeyPatch) -> Iterator[DemoMode]:
    """The system in DEMO MODE. Call it to switch the mode off and on again."""

    def switch(on: bool) -> None:
        monkeypatch.setenv("DEMO_MODE", str(on).lower())
        get_settings.cache_clear()

    switch(True)
    yield switch
    switch(False)


@pytest.fixture
def client() -> TestClient:
    get_settings.cache_clear()
    return TestClient(create_app())


# A single advisory-lock key, shared by every worker, so only one clone runs at a time:
# ``CREATE DATABASE ... TEMPLATE`` fails while anyone is connected to the template.
_CLONE_LOCK = 4723


def _worker_id(config: pytest.Config) -> str | None:
    """The xdist worker id (``gw0``…) for this process, or ``None`` outside a parallel run.
    Only set on ``config.workerinput`` once the worker has started — not at import time, which
    is why the switch below happens in ``pytest_configure`` and not at module load."""
    worker = getattr(config, "workerinput", {}).get("workerid")
    return worker if isinstance(worker, str) else None


def _admin_engine() -> Engine:
    """Owner connection to the ``postgres`` maintenance database, for CREATE/DROP DATABASE."""
    owner = make_url(os.environ["MIGRATION_DATABASE_URL"])
    url = owner.set(drivername="postgresql+psycopg", database="postgres")
    return create_engine(url, isolation_level="AUTOCOMMIT")


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--shard",
        default=None,
        metavar="K/N",
        help="run only the K-th of N parts of the suite (1-based), as CI's parallel jobs do",
    )


def _seconds(item: pytest.Item) -> float:
    """How long a test takes, roughly: its ``slow`` mark's seconds, or one."""
    mark = item.get_closest_marker("slow")
    return float(mark.kwargs.get("seconds", 1)) if mark else 1.0


def shard(weights: list[float], k: int, n: int) -> list[int]:
    """The indexes of the K-th of N parts (1-based): each test, longest first, to the part with
    the least so far (ties to the first), so the parts take about as long. Every part works
    this out from the same collection, so each test is in exactly one."""
    if not 1 <= k <= n:
        raise pytest.UsageError(f"--shard {k}/{n}: K must be from 1 to N")
    loads = [0.0] * n
    mine: list[int] = []
    for index in sorted(range(len(weights)), key=lambda i: -weights[i]):
        least = loads.index(min(loads))
        loads[least] += weights[index]
        if least == k - 1:
            mine.append(index)
    return sorted(mine)


def _keep_shard(config: pytest.Config, items: list[pytest.Item]) -> None:
    option = config.getoption("--shard")
    if not option:
        return
    k, _, n = str(option).partition("/")
    if not (k.isdigit() and n.isdigit()):
        raise pytest.UsageError(f"--shard {option}: give it as K/N, such as 2/4")
    keep = set(shard([_seconds(i) for i in items], int(k), int(n)))
    config.hook.pytest_deselected(items=[i for x, i in enumerate(items) if x not in keep])
    items[:] = [i for x, i in enumerate(items) if x in keep]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """With ``--shard K/N``, only that part of the suite (``shard``). Then start the long tests
    (``@pytest.mark.slow(seconds=…)``) first, spread over the workers.

    ``--dist worksteal`` gives each worker one block of the collection in order and lets idle
    workers steal from the end of the others' blocks (xdist/scheduler/worksteal.py). A long test
    deep in a block starts late, and the other workers wait for it. So the longest go first, each
    to the worker with the least slow work so far, at the head of that worker's block. Every
    worker collects the same order. Were xdist to split differently, the tests would only be
    slower, never different."""
    _keep_shard(config, items)
    marked = [i for i in items if i.get_closest_marker("slow")]
    if not marked:
        return
    seconds = _seconds

    workers = int(getattr(config, "workerinput", {}).get("workercount", 1))
    heads: list[list[pytest.Item]] = [[] for _ in range(workers)]
    loads = [0.0] * workers
    for item in sorted(marked, key=seconds, reverse=True):
        least = loads.index(min(loads))
        heads[least].append(item)
        loads[least] += seconds(item)
    rest = iter([i for i in items if not i.get_closest_marker("slow")])
    ordered: list[pytest.Item] = []
    remaining = len(items)
    for k, head in enumerate(heads):
        size = max(remaining // (workers - k), len(head))  # as worksteal divides them
        block = head + list(islice(rest, size - len(head)))
        ordered += block
        remaining -= len(block)
    ordered += list(rest)
    items[:] = ordered


def pytest_configure(config: pytest.Config) -> None:
    """Under ``pytest -n`` (xdist) the workers run concurrently, but the suite truncates every
    table between tests and the audit log takes a chain lock — so workers cannot share a database.
    Clone the migrated test database the controller prepared (``rie_test``, or whatever
    ``MIGRATION_DATABASE_URL`` names) into ``<it>_<worker>`` and point this worker there. A
    non-parallel run keeps the configured database.

    Nothing else may be connected to the template while it is cloned. Then the clone fails and
    says so: other sessions on a shared server are never cut off."""
    worker = _worker_id(config)
    if not worker:
        return
    template = make_url(os.environ["MIGRATION_DATABASE_URL"]).database
    if not template:
        raise pytest.UsageError("MIGRATION_DATABASE_URL names no database to clone")
    name = f"{template}_{worker}"
    admin = _admin_engine()
    try:
        with admin.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _CLONE_LOCK})
            try:
                conn.execute(text(f"DROP DATABASE IF EXISTS {_quoted(name)} WITH (FORCE)"))
                conn.execute(text(f"CREATE DATABASE {_quoted(name)} TEMPLATE {_quoted(template)}"))
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _CLONE_LOCK})
    finally:
        admin.dispose()

    for var in ("DATABASE_URL", "MIGRATION_DATABASE_URL"):
        url = make_url(os.environ[var]).set(database=name)
        os.environ[var] = url.render_as_string(hide_password=False)
    # Nothing has read the settings or an engine yet, but clear the caches so the new URLs win.
    from app.db.session import (
        get_audit_engine,
        get_engine,
        get_owner_engine,
        get_readiness_engine,
    )

    get_settings.cache_clear()
    get_engine.cache_clear()
    get_audit_engine.cache_clear()
    get_readiness_engine.cache_clear()
    get_owner_engine.cache_clear()


def pytest_unconfigure(config: pytest.Config) -> None:
    """Drop this worker's cloned database at the end of its session."""
    worker = _worker_id(config)
    if not worker:
        return
    name = make_url(os.environ["MIGRATION_DATABASE_URL"]).database or ""
    if not name.endswith(f"_{worker}"):
        return  # the clone never happened, so there is nothing of this worker's to drop
    admin = _admin_engine()
    try:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {_quoted(name)} WITH (FORCE)"))
    finally:
        admin.dispose()


# -- what every test starts with: the fact types and the reviewed figures --------------------
#
# Every test starts with the whole fact-type registry and the repository's figures as reviewed
# (tests/figures.py) on record, as a deployment has them. They are planted once a process and
# kept: loading them for each test took a quarter of a second, in hundreds of tests. A test
# that changes them (loads drafts or figures of its own, registers types of its own) is followed
# by a purge of everything and a new planting, so the next test starts with them all the same.
# A test that needs the stores empty asks for ``empty_stores``.

_SEEDED = frozenset({"fact_type", "parameter_load", "parameter_value"})
_planted: dict[str, str] = {}  # the fingerprint of the seeded tables as this process planted them


def _tables(*, keep: frozenset[str] = frozenset()) -> str:
    return ", ".join(
        t.fullname
        for t in Base.metadata.sorted_tables
        if not t.name.startswith("zz_test_") and t.name not in keep
    )


def _fingerprint(conn: Connection) -> str:
    """Everything in the seeded tables, rows and all, as one hash: any insert or change shows."""
    parts = " || '|' || ".join(
        f"coalesce((SELECT string_agg(t::text, ',' ORDER BY t::text) FROM {name} t), '')"
        for name in sorted(_SEEDED)
    )
    found = conn.execute(text(f"SELECT md5({parts})")).scalar_one()
    return str(found)


def _purge_and_plant(owner: Engine) -> None:
    """Empty every table, then plant the fact types and the reviewed figures, as the owner."""
    from tests.figures import reviewed_figures

    with owner.begin() as conn:
        conn.execute(text("SET LOCAL rie.allow_purge = 'on'"))
        conn.execute(text(f"TRUNCATE {_tables()}"))
        # No audit context: neither writes an audit event, and a test that left the settings in
        # production (some do, to see a command refuse) would have a testing one refused.
        with Session(bind=conn) as s:
            sync_registry(s, REGISTRY)
            load_parameters(s, reviewed_figures(), source_ref="test-seed")
            s.flush()
        _planted["print"] = _fingerprint(conn)


def _purge(owner: Engine) -> None:
    """After a test: every table but the seeded ones, unless the test changed those too."""
    with owner.begin() as conn:
        if _fingerprint(conn) == _planted.get("print"):
            conn.execute(text("SET LOCAL rie.allow_purge = 'on'"))
            conn.execute(text(f"TRUNCATE {_tables(keep=_SEEDED)}"))
            return
    _purge_and_plant(owner)


@pytest.fixture(scope="session", autouse=True)
def planted() -> None:
    """Plant the seed in this process's database before its first test."""
    owner = create_engine(_psycopg(get_settings().owner_database_url))
    try:
        _purge_and_plant(owner)
    finally:
        owner.dispose()


@pytest.fixture
def empty_stores(owner_session: Session) -> None:
    """No fact types and no figures on record, for a test of the stores themselves or of what
    happens without them. ``db_session``'s purge plants them again afterwards."""
    owner_session.execute(text("SET LOCAL rie.allow_purge = 'on'"))
    owner_session.execute(text(f"TRUNCATE {_tables()}"))
    owner_session.commit()


@pytest.fixture
def db_session() -> Iterator[Session]:
    """A session on the migrated test database **as the API's least-privilege role**, so a
    missing grant fails a test. Tests commit freely (evidence needs distinct transaction times);
    afterwards the owner purges every model table (the API role cannot), and the seeded fact
    types and figures are as they were at the start (``_purge``)."""
    settings = get_settings()
    engine = create_engine(_psycopg(settings.database_url))
    owner = create_engine(_psycopg(settings.owner_database_url))
    with owner.connect() as conn:
        if _fingerprint(conn) != _planted.get("print"):
            engine.dispose()
            owner.dispose()
            pytest.fail("the seeded fact types and figures are not as planted (tests/conftest.py)")
    try:
        with Session(engine, expire_on_commit=False) as s:
            yield s
            s.rollback()
    finally:
        _purge(owner)
        engine.dispose()
        owner.dispose()


def _psycopg(url: object) -> str:
    return str(url).replace("postgresql://", "postgresql+psycopg://", 1)


@pytest.fixture
def owner_session(db_session: Session) -> Iterator[Session]:
    """A session as the schema owner, for what only deploy steps and migrations may do
    (registering fact types) and for testing the triggers that guard against the owner itself.
    Cleaned up by ``db_session``'s purge."""
    engine = create_engine(_psycopg(get_settings().owner_database_url))
    try:
        with Session(engine, expire_on_commit=False) as s:
            yield s
            s.rollback()
    finally:
        engine.dispose()


@pytest.fixture
def register_facts(owner_session: Session) -> RegisterFacts:
    """Register fact types the way a deployment does: as the owner, committed."""

    def register(registry: FactTypeRegistry) -> SyncResult:
        result = sync_registry(owner_session, registry)
        owner_session.commit()
        return result

    return register


@pytest.fixture(autouse=True)
def one_day_a_test() -> None:
    """No test straddles midnight in Rhode Island: one that would start within minutes of it
    waits until it has passed (tests/clock.py). Tests read today when they run, never at import."""
    wait_out_midnight()


# -- signed-in API calls (tokens from a throwaway key; see tests/auth_helpers.py) -------


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def mint(key: rsa.RSAPrivateKey) -> Callable[..., str]:
    def make(sub: str = "user-0001", roles: Any = ("eligibility_worker",), **claims: Any) -> str:
        now = int(time.time())
        payload = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": sub,
            "iat": now,
            # An hour: a test reuses its token throughout, and on a loaded machine one test has
            # taken over 5 minutes, failing with 401s once a 5-minute token expired. Tests of
            # expiry set their own exp.
            "exp": now + 3600,
            "roles": list(roles) if isinstance(roles, tuple | list) else roles,
            "preferred_username": "synthetic-user",
            "amr": ["pwd", "otp"],  # signed in with a second factor, as every sign-in must
            **claims,
        }
        return jwt.encode(
            {k: v for k, v in payload.items() if v is not None}, key, algorithm="RS256"
        )

    return make


@pytest.fixture
def verifier(key: rsa.RSAPrivateKey) -> TokenVerifier:
    return TokenVerifier(ISSUER, AUDIENCE, lambda _token: key.public_key())


@pytest.fixture
def api(verifier: TokenVerifier) -> TestClient:
    get_settings.cache_clear()
    app = create_app()
    app.state.token_verifier = verifier
    return TestClient(app)
