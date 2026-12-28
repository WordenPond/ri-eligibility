"""Example households, filed and decided through the real services, whose rows are then copied.

Each is made alone in an empty database, so every row in it is that household's.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import psycopg
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (every table)
from app import demo
from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.auth import TokenVerifier
from app.db.base import Base
from app.db.session import get_engine
from app.facts import REGISTRY
from app.main import create_app
from app.services.facts import sync_registry
from app.services.parameters import load_parameters
from app.services.snap_applications import SnapApplicationService
from app.synthetic.generator import generate
from app.synthetic.schema import Household
from loadtest.office import AUDIENCE, ISSUER, WORKER, bearer, connect, owner_dsn
from tests.db_helpers import verify_all
from tests.figures import reviewed_figures
from tests.test_ltss_applications import body as ltss_body
from tests.test_ltss_applications import with_spouse as ltss_couple
from tests.test_magi_applications import body as magi_body
from tests.test_msp_applications import body as msp_body
from tests.test_msp_applications import couple as msp_couple
from tests.test_one_application import household as one_application

# The latest month whose following month still has every figure on record.
MEDICAID_FILED = date(2026, 11, 4)
ACTOR = AuditContext(WORKER, ActorType.USER, Purpose.ELIGIBILITY_DETERMINATION)
# Kept as they are, whatever is copied: what every household shares.
SHARED = frozenset(
    {
        "fact_type",
        "parameter_load",
        "parameter_value",
        "staff_member",
        "app_user",
        "organization",
        "organization_membership",
        "managed_care_plan",
    }
)
COLUMNS_OF_THE_CHAIN = frozenset({"seq", "prev_hash", "hash"})  # the database fills them in


@dataclass(frozen=True)
class Example:
    """``weight``: how common it is among the copies. ``open``: still being worked on, so its
    copies are all recent."""

    name: str
    weight: float
    make: Callable[["Desk"], None]
    open: bool = False


class Desk:
    """A worker who files and decides through the API, as the browser would."""

    def __init__(self, key: rsa.RSAPrivateKey, on: date) -> None:
        self.on = on
        made = create_app()
        made.state.token_verifier = TokenVerifier(ISSUER, AUDIENCE, lambda _: key.public_key())
        self.api = TestClient(made)
        self.headers = bearer(key, WORKER)

    def post(self, url: str, body: Any = None) -> Any:
        response = self.api.post(url, json=body, headers=self.headers)
        if response.status_code >= 300:
            raise RuntimeError(f"POST {url}: {response.status_code} {response.text[:400]}")
        return response.json() if response.content else None

    def give_notice(self, determination: str) -> None:
        url = f"/v1/determinations/{determination}/notice/given"
        self.post(url, {"language": "en", "method": "in_person"})

    def session(self) -> Session:
        return Session(get_engine(), expire_on_commit=False)


def _home(archetype: str, seed: int, on: date) -> Household:
    return next(h for h in generate(seed, on).households if h.archetype == archetype)


def _snap(example: demo.Example, seed: int, *, notice: bool) -> Callable[[Desk], None]:
    def make(desk: Desk) -> None:
        with desk.session() as session:
            row = demo.decide(session, example, _home(example.archetype, seed, desk.on), desk.on)
        if notice:
            desk.give_notice(str(row.id))

    return make


def _snap_filed(archetype: str) -> Callable[[Desk], None]:
    def make(desk: Desk) -> None:
        with desk.session() as session:
            sent = demo.application_of(_home(archetype, 7, desk.on), desk.on)
            SnapApplicationService(session).submit(sent)
            session.commit()

    return make


def _medicaid(kind: str, said: Callable[..., Any], *, notice: bool) -> Callable[[Desk], None]:
    """Filed, everything verified, and decided for the month after it was filed."""

    def make(desk: Desk) -> None:
        body = said() | {"application_date": MEDICAID_FILED.isoformat()}
        application = desk.post(f"/v1/{kind}/applications", body)["application_id"]
        _decide(desk, [(kind, application)], notice=notice)

    return make


def _together(*, notice: bool) -> Callable[[Desk], None]:
    def make(desk: Desk) -> None:
        body = one_application() | {"application_date": MEDICAID_FILED.isoformat()}
        filed = desk.post("/v1/applications", body)["applications"]
        _decide(desk, [(a["kind"], a["application_id"]) for a in filed], notice=notice)

    return make


def _decide(desk: Desk, applications: list[tuple[str, str]], *, notice: bool) -> None:
    with desk.session() as session:
        verify_all(session)
    following = (MEDICAID_FILED.replace(day=1) + timedelta(days=32)).replace(day=1).isoformat()
    for kind, application in applications:
        # QMB begins the month after it is asked for; the others can be decided for the same one.
        how = {"month": following} if kind != "snap" else None
        made = desk.post(f"/v1/{kind}/applications/{application}/determine", how)
        if notice:
            for row in made.get("determinations", [made]):
                with suppress(RuntimeError):  # one still open has no notice to give
                    desk.give_notice(row["determination_id"])


def examples() -> list[Example]:
    """The mix: most cases are decided and their notices given; a few are being worked on. The
    shares are a guess at a caseload, not a measurement of one."""
    decided = [e for e in demo.EXAMPLES if "Not decided" not in e.title]
    waiting = [e for e in demo.EXAMPLES if "Not decided" in e.title]
    found = [
        Example(f"snap-{n}-{seed}", 5, _snap(e, seed, notice=True))
        for n, e in enumerate(decided)
        for seed in (1, 2)
    ]
    found += [
        Example(f"snap-no-notice-{n}", 0.4, _snap(e, 3, notice=False), open=True)
        for n, e in enumerate(decided)
    ]
    found += [
        Example(f"snap-waiting-{n}", 1, _snap(e, 4, notice=False), open=True)
        for n, e in enumerate(waiting)
    ]
    found.append(Example("snap-filed", 1.5, _snap_filed("two_parents_two_children"), open=True))
    for name, kind, said, weight in (
        ("msp", "msp", msp_body, 6),
        ("msp-couple", "msp", msp_couple, 4),
        ("ltss", "ltss", ltss_body, 3),
        ("ltss-couple", "ltss", ltss_couple, 2),
        ("magi", "magi", magi_body, 25),
    ):
        found.append(Example(name, weight, _medicaid(kind, said, notice=True)))
    found.append(
        Example("magi-no-notice", 1, _medicaid("magi", magi_body, notice=False), open=True)
    )
    # Its SNAP application still waits for answers, so it is one being worked on.
    found.append(Example("one-application", 3, _together(notice=True), open=True))
    return found


# The work queue's index (ADR 0013). The database marks each copy itself, as any other write.
DERIVED = ("work_item", "work_mark")


def tables() -> Iterator[Any]:
    """Every table a household has rows in, each after those it refers to."""
    for table in Base.metadata.sorted_tables:
        if table.name not in {*SHARED, *DERIVED} and not table.name.startswith("zz_"):
            yield table


def empty(db: psycopg.Connection[Any]) -> None:
    names = ", ".join([*(t.fullname for t in tables()), *DERIVED])
    with db.transaction():
        db.execute("SET LOCAL rie.allow_purge = 'on'")
        db.execute(f"TRUNCATE {names}")


def columns(table: Any) -> list[str]:
    left_out = COLUMNS_OF_THE_CHAIN if table.name == "audit_event" else frozenset()
    return [c.name for c in table.columns if c.name not in left_out]


def listed(table: Any) -> str:
    return ", ".join(f'"{c}"' for c in columns(table))


def _rows(db: psycopg.Connection[Any], table: Any) -> str:
    query = f"COPY (SELECT {listed(table)} FROM {table.fullname}) TO STDOUT"  # noqa: S608
    with db.cursor().copy(query) as out:
        return b"".join(bytes(part) for part in out).decode()


def make(work: Path, key: rsa.RSAPrivateKey, on: date) -> list[dict[str, Any]]:
    """Makes every example and keeps its rows in ``work``. Leaves the database empty."""
    owner = create_engine(owner_dsn().replace("postgresql://", "postgresql+psycopg://", 1))
    with Session(owner) as session, acting_as(ACTOR):
        sync_registry(session, REGISTRY)
        load_parameters(session, reviewed_figures())  # this database only
        session.commit()
    owner.dispose()
    made = []
    with connect() as db, acting_as(ACTOR):
        db.autocommit = True
        desk = Desk(key, on)
        for example in examples():
            empty(db)
            example.make(desk)
            rows = {t.fullname: _rows(db, t) for t in tables()}
            due = db.execute("SELECT min(renewal_due_date) FROM eligibility_case").fetchone()
            made.append(
                {
                    "name": example.name,
                    "weight": example.weight,
                    "open": example.open,
                    "renewal_due": due[0].isoformat() if due and due[0] else None,
                    "applications": rows["application"].count("\n"),
                    "people": rows["person"].count("\n"),
                    "outcomes": sorted(
                        str(r[0]) for r in db.execute("SELECT outcome FROM determination")
                    ),
                    "rows": {name: text for name, text in rows.items() if text},
                }
            )
        empty(db)
    (work / "examples.json").write_text(json.dumps(made))
    return made
