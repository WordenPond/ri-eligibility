"""What reports read of a determination (#399): ``determination_report``, written with each one by
``DeterminationService.determine``, and copied for those made before it by migration 0043. Both
have to give what ``report_of`` reads from the snapshot and the trace, or a report counts
differently for old decisions than for new ones."""

import importlib.util
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import demo
from app.core.audit import acting_as
from app.models.determinations import Determination, DeterminationReport
from app.reports.records import Concluded, Records
from app.rules import Outcome, Program
from app.services.determinations import REPORTED, report_of
from app.services.parameters import load_parameters
from tests.db_helpers import DemoMode
from tests.figures import draft_figures
from tests.test_reports import Office, _trace

pytestmark = pytest.mark.db

MIGRATION = (
    Path(__file__).parents[1] / "alembic" / "versions" / "20261231_0043_determination_report.py"
)
NOW = datetime(2026, 11, 4, 15, tzinfo=UTC)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0043", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _as_reported(row: DeterminationReport) -> tuple[Any, ...]:
    return (row.determination_id, row.person_id, row.recertifies, row.late, row.concluded)


def _copied(session: Session) -> dict[uuid.UUID, tuple[Any, ...]]:
    """Every determination's row as the migration copies it."""
    rows = session.execute(text(_migration().SELECT)).all()
    return {r[0]: tuple(r) for r in rows}


def _stored(session: Session, person: uuid.UUID, fti: bool = False, **held: Any) -> Determination:
    """A determination as the service stores it, with any snapshot and trace."""
    row = Determination(
        person_id=person,
        program=Program.SNAP,
        rule_id="snap.eligibility",
        rule_version=1,
        dates={"benefit_month": "2026-11-01"},
        evidence_as_of=NOW,
        params_as_of=NOW,
        param_snapshot_hash="0" * 64,
        draft_parameters=[],
        ruleset_fingerprint="0" * 64,
        input_type="tests.test_determination_report",
        fti=fti,
        outcome=Outcome.PASS,
        reason_codes=[],
        created_by="test",
        **held,
    )
    session.add(row)
    session.flush()
    return row


def _held(snapshot: dict[str, Any], trace: dict[str, Any]) -> dict[str, Any]:
    return {
        "public_input": snapshot,
        "public_input_hash": "0" * 64,
        "public_trace": trace,
        "public_trace_hash": "0" * 64,
    }


def test_the_copy_of_a_decision_made_before_is_what_a_new_one_gets(owner_session: Session) -> None:
    person = Office(owner_session).person()
    late = [
        {"fact": "income", "person_id": str(person), "given_on": "2026-11-20"},
        {"fact": "interview", "person_id": str(person)},  # never came: no given_on at all
    ]
    trace = _trace(expedited=True, certification_months=6, allotment="291", coverage_group=None)
    trace["inputs"] += [
        # Worked out from another: not a conclusion of the rule.
        {"name": "certification_type", "value": "esap", "source": "derived", "derived_from": ["x"]},
        {"name": "certification_months", "value": 12, "source": "derived", "derived_from": []},
        {"name": "expedited", "value": False, "source": "applicant", "derived_from": []},
    ]
    made = [
        _stored(
            owner_session,
            person,
            **_held(
                {
                    "recertifies": "2026-11-30",
                    "late_on_day_30": late,
                    "late_after_period": late[:1],
                },
                trace,
            ),
        ),
        _stored(owner_session, person, **_held({"late_on_day_30": None}, {"inputs": None})),
        _stored(owner_session, person, **_held({}, {})),
        _stored(owner_session, person, fti=True),
    ]
    copied = _copied(owner_session)
    for row in made:
        new = report_of(row, row.public_input or {}, row.public_trace or {})
        assert copied[row.id] == _as_reported(new)
    first = report_of(made[0], made[0].public_input or {}, made[0].public_trace or {})
    assert first.recertifies == date(2026, 11, 30)
    assert first.late == [
        {"fact": "income", "given_on": "2026-11-20"},
        {"fact": "interview", "given_on": None},
        {"fact": "income", "given_on": "2026-11-20"},
    ]
    # The last of a name, only what reports read, and nothing worked out from something else.
    assert first.concluded == {
        "expedited": True,
        "certification_months": 12,
        "coverage_group": None,
    }


def test_every_new_decision_has_its_row(
    db_session: Session, owner_session: Session, demo_mode: DemoMode
) -> None:
    """Real SNAP decisions, through the service, and what reports read of each."""
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    with acting_as(demo.ACTOR):
        made = demo.decide_examples(db_session, NOW.date(), seed=1)
    db_session.commit()
    rows = {r.determination_id: r for r in owner_session.scalars(select(DeterminationReport))}
    assert {row.id for _, row in made} <= rows.keys()
    copied = _copied(owner_session)
    for _, row in made:
        assert _as_reported(rows[row.id]) == _as_reported(
            report_of(row, row.input_snapshot, row.trace)
        )
        assert copied[row.id] == _as_reported(rows[row.id])
    found = {e.archetype: rows[row.id].concluded for e, row in made}
    assert found["homeless_adult"]["expedited"] is True
    assert found["elderly_couple_medicare"]["certification_months"] == 36
    assert all(set(c) <= set(REPORTED) for c in found.values())


def test_a_row_is_never_changed(owner_session: Session) -> None:
    person = Office(owner_session).person()
    row = _stored(owner_session, person, **_held({}, _trace()))
    owner_session.add(report_of(row, {}, _trace()))
    owner_session.commit()
    with pytest.raises(DBAPIError, match="immutable"):
        owner_session.execute(
            text("UPDATE determination_report SET late = '[]' WHERE determination_id = :i"),
            {"i": row.id},
        )
    owner_session.rollback()


def test_with_federal_tax_information_nothing_is_read_from_it() -> None:
    """Even when the service still holds the snapshot and trace that go to the ``fti`` schema."""
    row = Determination(id=uuid.uuid4(), person_id=uuid.uuid4(), fti=True)
    snapshot = {"recertifies": "2026-11-30", "late_on_day_30": [{"fact": "income"}]}
    found = report_of(row, snapshot, _trace(coverage_group="adult"))
    assert (found.recertifies, found.late, found.concluded) == (None, [], {})


def test_a_report_asks_only_for_what_is_kept(db_session: Session) -> None:
    kept = Concluded({"expedited": True})
    assert (kept.get("expedited"), kept["expedited"], kept.get("coverage_group")) == (
        True,
        True,
        None,
    )
    for asked in (lambda: kept.get("allotment"), lambda: kept["allotment"]):
        with pytest.raises(KeyError, match="add it to REPORTED"):
            asked()
    assert Records(db_session, NOW).concluded([]) == {}
