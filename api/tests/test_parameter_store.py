"""Loading parameters into Postgres, bitemporally, and reading them back (#21)."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core import audit as core_audit
from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.models.parameters import ParameterLoad, ParameterValueRecord
from app.params import (
    Citation,
    ParameterError,
    ParameterValue,
    Provenance,
    Unit,
    load_tree,
    periods,
)
from app.services.parameters import load_parameters, parameter_set

# Tests of the store itself: it starts empty, not with the seed (tests/conftest.py).
pytestmark = [pytest.mark.db, pytest.mark.usefixtures("empty_stores")]

CITE = Citation(
    source="7 CFR 273.9(a)(1)", url="https://www.ecfr.gov/current/title-7/section-273.9"
)  # type: ignore[arg-type]


def _value(
    start: date, value: object, end: date | None = None, pid: str = "snap.gross_limit"
) -> ParameterValue:
    return ParameterValue(
        parameter_id=pid,
        description="SNAP gross income limit",
        unit=Unit.RATIO,
        start=start,
        end=end,
        value=value,  # type: ignore[arg-type]
        citation=CITE,
        provenance=Provenance.REVIEWED,
        approved_by="Test reviewer",
    )


def _now(session: Session) -> datetime:
    moment = session.scalar(select(func.clock_timestamp()))
    assert moment is not None
    return moment


V1 = _value(date(2008, 10, 1), Decimal("1.30"), date(2026, 10, 1))
V2 = _value(date(2026, 10, 1), Decimal("1.40"))


def test_loading_is_idempotent_and_records_each_load(owner_session: Session) -> None:
    first = load_parameters(owner_session, [V1, V2], source_ref="abc1234")
    owner_session.commit()
    assert (first.added, first.retired, first.unchanged) == (2, 0, 0)
    again = load_parameters(owner_session, [V2, V1])
    owner_session.commit()
    assert (again.added, again.retired, again.unchanged) == (0, 0, 2)
    assert again.snapshot_hash == first.snapshot_hash
    loads = owner_session.scalars(select(ParameterLoad).order_by(ParameterLoad.loaded_at)).all()
    assert [(x.source_ref, x.added, x.unchanged) for x in loads] == [
        ("abc1234", 2, 0),
        (None, 0, 2),
    ]
    rows = owner_session.scalars(select(ParameterValueRecord)).all()
    assert len(rows) == 2
    assert {r.load_id for r in rows} == {loads[0].id}
    assert all(r.value in ("1.30", "1.40") for r in rows)  # stored as exact text


def test_a_correction_is_recorded_beside_the_old_value_and_replayable(
    owner_session: Session,
) -> None:
    load_parameters(owner_session, [V1, V2])
    owner_session.commit()
    before = _now(owner_session)
    owner_session.commit()
    corrected = _value(date(2026, 10, 1), Decimal("1.45"))
    withdrawn_later = _value(date(2030, 1, 1), Decimal("2"), pid="snap.other")
    result = load_parameters(owner_session, [V1, corrected])
    owner_session.commit()
    assert (result.added, result.retired, result.unchanged) == (1, 1, 1)
    assert withdrawn_later.parameter_id not in parameter_set(owner_session).ids()

    on = date(2027, 1, 1)
    now = parameter_set(owner_session)
    then = parameter_set(owner_session, as_of=before)
    assert now.get("snap.gross_limit", on).value == Decimal("1.45")
    assert then.get("snap.gross_limit", on).value == Decimal("1.40")
    assert then.get("snap.gross_limit", date(2020, 1, 1)).citation == CITE
    assert now.snapshot_hash() == result.snapshot_hash
    assert then.snapshot_hash() != now.snapshot_hash()
    # Nothing was overwritten: three rows, the superseded one closed in recorded time.
    rows = owner_session.execute(
        text("SELECT value, upper_inf(recorded_period) FROM parameter_value ORDER BY value")
    ).all()
    assert [tuple(r) for r in rows] == [("1.30", True), ("1.40", False), ("1.45", True)]


def test_a_value_removed_from_the_files_is_retired(owner_session: Session) -> None:
    load_parameters(owner_session, [V1, V2])
    owner_session.commit()
    result = load_parameters(owner_session, [V1])
    owner_session.commit()
    assert (result.added, result.retired, result.unchanged) == (0, 1, 1)
    with pytest.raises(ParameterError, match="no value on 2027-01-01"):
        parameter_set(owner_session).get("snap.gross_limit", date(2027, 1, 1))


def test_values_are_append_only_and_cannot_overlap(owner_session: Session) -> None:
    load_parameters(owner_session, [V1])
    owner_session.commit()
    with pytest.raises(DBAPIError, match="only recorded_period may change"):
        owner_session.execute(text("UPDATE parameter_value SET value = '\"9\"'"))
    owner_session.rollback()
    with pytest.raises(DBAPIError, match="append-only"):
        owner_session.execute(text("DELETE FROM parameter_value"))
    owner_session.rollback()
    load_id = owner_session.scalar(select(ParameterLoad.id))
    with pytest.raises(DBAPIError, match="ex_parameter_value_no_overlap"):
        owner_session.execute(
            text(
                "INSERT INTO parameter_value (id, parameter_id, description, unit, valid_period, "
                "value, citation_source, citation_url, provenance, approved_by, content_hash, "
                "load_id) VALUES (gen_random_uuid(), 'snap.gross_limit', 'd', 'ratio', "
                "'[2020-01-01,2021-01-01)', '\"1\"', 's', 'https://example.org', 'reviewed', "
                "'r', 'h', :load)"
            ),
            {"load": load_id},
        )
    owner_session.rollback()


@pytest.mark.parametrize(
    ("url", "provenance", "approved_by", "constraint"),
    [
        ("http://example.org", "reviewed", "r", "ck_parameter_value_citation_https"),
        ("https://example.org", "reviewed", None, "ck_parameter_value_approval_matches"),
        ("https://example.org", "llm-draft", "r", "ck_parameter_value_approval_matches"),
    ],
)
def test_the_database_enforces_citations_and_review(
    owner_session: Session, url: str, provenance: str, approved_by: str | None, constraint: str
) -> None:
    load_parameters(owner_session, [])
    load_id = owner_session.scalar(select(ParameterLoad.id))
    with pytest.raises(DBAPIError, match=constraint):
        owner_session.execute(
            text(
                "INSERT INTO parameter_value (id, parameter_id, description, unit, valid_period, "
                "value, citation_source, citation_url, provenance, approved_by, content_hash, "
                "load_id) VALUES (gen_random_uuid(), 'x.y', 'd', 'ratio', '[2020-01-01,)', "
                "'\"1\"', 's', :url, :prov, :appr, 'h', :load)"
            ),
            {"url": url, "prov": provenance, "appr": approved_by, "load": load_id},
        )
    owner_session.rollback()


def test_the_api_role_reads_parameters_with_a_context_but_cannot_write(
    db_session: Session, owner_session: Session
) -> None:
    load_parameters(owner_session, [V1, V2])
    owner_session.commit()
    with acting_as(AuditContext("rules", ActorType.SYSTEM, Purpose.ELIGIBILITY_DETERMINATION)):
        params = parameter_set(db_session)
        assert params.get("snap.gross_limit", date(2026, 10, 1)).value == Decimal("1.40")
        with pytest.raises(DBAPIError, match="permission denied"):
            load_parameters(db_session, [V1])
        db_session.rollback()
    # Without a context, row-level security hides them like everything else.
    token = core_audit._context.set(None)
    try:
        assert parameter_set(db_session).ids() == []
    finally:
        core_audit._context.reset(token)
    db_session.rollback()


def test_the_cli_loads_the_repository_parameters(
    owner_session: Session, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings
    from app.params.__main__ import main

    monkeypatch.setattr(get_settings(), "release_ref", "deadbee")
    held = sum(len(periods(f)) for f in load_tree())
    assert held >= 64  # the MAGI disregard and the federal reference figures (#24)
    assert main(["load"]) == 0
    # The last line is the summary (the structured log line may precede it).
    first = capsys.readouterr().out.splitlines()[-1]
    assert first.startswith(f"parameters: {held} added, 0 retired, 0 unchanged; snapshot ")
    assert main(["load"]) == 0
    again = capsys.readouterr().out.splitlines()[-1]
    assert again.startswith(f"parameters: 0 added, 0 retired, {held} unchanged; ")
    refs = owner_session.scalars(select(ParameterLoad.source_ref)).all()
    assert refs == ["deadbee", "deadbee"]
    stored = parameter_set(owner_session, allow_drafts=True)
    assert stored.get("magi.income_disregard_pct_fpl", date(2026, 1, 1)).value == Decimal("0.05")
    assert len(stored.values()) == held
