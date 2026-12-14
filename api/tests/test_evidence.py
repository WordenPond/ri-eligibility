"""Bitemporal evidence: repository semantics and database-enforced immutability.

Uses a test-only evidence table with the production DDL installed, against real Postgres.
Each test commits between steps so every operation gets its own transaction time.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Numeric, String, create_engine, func, select, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db.base import Base
from app.db.temporal import EvidenceBase, EvidenceSource, VerificationStatus, valid_range
from app.db.temporal_ddl import bitemporal_ddl
from app.services.evidence import (
    EvidenceRepository,
    FactNotFoundError,
    Provenance,
    TemporalConflictError,
)
from tests.db_helpers import owner_url

pytestmark = pytest.mark.db

TABLE = "zz_test_income"


class Income(EvidenceBase):
    __tablename__ = TABLE
    person_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    frequency: Mapped[str] = mapped_column(String(20))


SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
WORKER = Provenance(
    source=EvidenceSource.CASEWORKER,
    verification_status=VerificationStatus.VERIFIED,
    change_reason="pay stub",
)
PERSON = uuid.UUID("00000000-0000-4000-8000-000000000001")


@pytest.fixture
def session() -> Iterator[Session]:
    url = owner_url()
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {TABLE}"))
    Base.metadata.create_all(engine, tables=[Income.__table__])  # type: ignore[list-item]
    with engine.begin() as conn:
        for stmt in bitemporal_ddl(TABLE):
            conn.execute(text(stmt))
    try:
        with Session(engine, expire_on_commit=False) as s:
            yield s
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP TABLE IF EXISTS {TABLE}"))
        engine.dispose()


@pytest.fixture
def repo(session: Session) -> EvidenceRepository[Income]:
    return EvidenceRepository(session, Income)


def _now(session: Session) -> datetime:
    """A transaction time strictly between the last commit and the next operation."""
    t = session.scalar(select(func.now()))
    session.commit()
    assert t is not None
    return t


def _amounts(rows: list[Income]) -> list[Decimal]:
    return [r.amount for r in rows]


def _wage(
    repo: EvidenceRepository[Income], start: date, end: date | None = None, amount: str = "520.00"
) -> Income:
    row = repo.record(
        SELF, start, end, person_key=PERSON, amount=Decimal(amount), frequency="biweekly"
    )
    repo.session.commit()
    return row


# -- record / read -------------------------------------------------------------------------


def test_record_creates_fact_visible_only_in_its_valid_period(
    repo: EvidenceRepository[Income],
) -> None:
    row = _wage(repo, date(2026, 3, 1), date(2026, 9, 1))
    assert row.fact_id != row.lineage_id
    assert row.source is EvidenceSource.SELF_ATTESTED
    assert row.verification_status is VerificationStatus.UNVERIFIED
    assert _amounts(repo.as_of(date(2026, 3, 1))) == [Decimal("520.00")]
    assert _amounts(repo.as_of(date(2026, 8, 31))) == [Decimal("520.00")]
    assert repo.as_of(date(2026, 2, 28)) == []
    assert repo.as_of(date(2026, 9, 1)) == []  # end date is exclusive


def test_open_ended_fact_is_valid_indefinitely(repo: EvidenceRepository[Income]) -> None:
    _wage(repo, date(2026, 3, 1))
    assert _amounts(repo.as_of(date(2099, 1, 1))) == [Decimal("520.00")]


def test_as_of_filters_by_payload_columns(repo: EvidenceRepository[Income]) -> None:
    _wage(repo, date(2026, 1, 1))
    other = uuid.uuid4()
    repo.record(
        SELF, date(2026, 1, 1), person_key=other, amount=Decimal("99.00"), frequency="weekly"
    )
    repo.session.commit()
    assert _amounts(repo.as_of(date(2026, 6, 1), person_key=other)) == [Decimal("99.00")]
    assert len(repo.as_of(date(2026, 6, 1))) == 2


def test_payload_columns_exclude_temporal_metadata() -> None:
    assert sorted(Income.payload_columns()) == ["amount", "frequency", "person_key"]


def test_fact_is_invisible_before_it_was_recorded(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    before = _now(session)
    _wage(repo, date(2026, 1, 1))
    assert repo.as_of(date(2026, 6, 1), known_at=before) == []
    assert len(repo.as_of(date(2026, 6, 1))) == 1


# -- correct -------------------------------------------------------------------------------


def test_correction_replaces_belief_but_preserves_what_was_known(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1))
    known_before_correction = _now(session)

    corrected = repo.correct(original.fact_id, WORKER, amount=Decimal("560.00"))
    session.commit()

    assert corrected.fact_id == original.fact_id
    assert corrected.lineage_id == original.lineage_id
    assert corrected.id != original.id
    assert corrected.frequency == "biweekly"  # carried forward
    assert corrected.source is EvidenceSource.CASEWORKER
    assert corrected.verification_status is VerificationStatus.VERIFIED
    assert corrected.change_reason == "pay stub"
    assert _amounts(repo.as_of(date(2026, 6, 1))) == [Decimal("560.00")]
    # Replaying a past determination sees what was believed then.
    past = repo.as_of(date(2026, 6, 1), known_at=known_before_correction)
    assert _amounts(past) == [Decimal("520.00")]

    versions = repo.history(original.fact_id)
    assert _amounts(versions) == [Decimal("520.00"), Decimal("560.00")]
    assert versions[0].recorded_period.upper is not None  # superseded
    assert versions[1].recorded_period.upper is None  # current


def test_correction_can_move_and_open_the_valid_period(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1), date(2026, 6, 1))
    moved = repo.correct(original.fact_id, WORKER, valid_from=date(2025, 12, 1))
    session.commit()
    assert (moved.valid_period.lower, moved.valid_period.upper) == (
        date(2025, 12, 1),
        date(2026, 6, 1),
    )
    opened = repo.correct(original.fact_id, WORKER, valid_to=None)
    session.commit()
    assert opened.valid_period.upper is None
    assert _amounts(repo.as_of(date(2030, 1, 1))) == [Decimal("520.00")]


def test_correcting_a_superseded_or_unknown_fact_fails(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    with pytest.raises(FactNotFoundError):
        repo.correct(uuid.uuid4(), WORKER, amount=Decimal("1"))
    original = _wage(repo, date(2026, 1, 1))
    repo.retract(original.fact_id)
    session.commit()
    with pytest.raises(FactNotFoundError):
        repo.correct(original.fact_id, WORKER, amount=Decimal("1"))


def test_what_shows_that_a_fact_was_never_so_is_kept_and_never_believed(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1))
    recorded = session.scalars(select(func.now())).one()
    session.commit()
    repo.retract(original.fact_id, WORKER)
    session.commit()
    session.expire_all()
    for known_at in (None, recorded, datetime.now(UTC) + timedelta(days=1)):
        believed = [row.id for row in repo.as_of(date(2026, 2, 1), known_at)]
        assert believed == ([original.id] if known_at == recorded else [])
    assert repo.timeline(original.lineage_id) == []
    old, closing = repo.history(original.fact_id)
    assert (old.id, closing.recorded_period.isempty) == (original.id, True)
    assert (closing.source, closing.verification_status) == (
        WORKER.source,
        WORKER.verification_status,
    )
    assert closing.amount == old.amount
    with pytest.raises(FactNotFoundError):
        repo.correct(original.fact_id, WORKER)


# -- change (succession) -------------------------------------------------------------------


def test_change_splits_the_timeline_at_the_effective_date(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1), date(2027, 1, 1))
    successor = repo.change(original.lineage_id, date(2026, 7, 1), WORKER, amount=Decimal("600.00"))
    session.commit()

    assert successor.fact_id != original.fact_id
    assert successor.lineage_id == original.lineage_id
    assert (successor.valid_period.lower, successor.valid_period.upper) == (
        date(2026, 7, 1),
        date(2027, 1, 1),  # successor inherits the original end
    )
    assert _amounts(repo.as_of(date(2026, 6, 30))) == [Decimal("520.00")]
    assert _amounts(repo.as_of(date(2026, 7, 1))) == [Decimal("600.00")]

    timeline = repo.timeline(original.lineage_id)
    assert [(r.valid_period.lower, r.valid_period.upper, r.amount) for r in timeline] == [
        (date(2026, 1, 1), date(2026, 7, 1), Decimal("520.00")),
        (date(2026, 7, 1), date(2027, 1, 1), Decimal("600.00")),
    ]
    # The truncated original keeps its own provenance; only the successor is the worker's.
    assert timeline[0].source is EvidenceSource.SELF_ATTESTED
    assert timeline[1].source is EvidenceSource.CASEWORKER


def test_change_on_first_day_is_a_correction(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1))
    result = repo.change(original.lineage_id, date(2026, 1, 1), WORKER, amount=Decimal("1.00"))
    session.commit()
    assert result.fact_id == original.fact_id
    assert len(repo.timeline(original.lineage_id)) == 1


def test_change_outside_any_fact_fails(repo: EvidenceRepository[Income]) -> None:
    original = _wage(repo, date(2026, 1, 1), date(2026, 2, 1))
    with pytest.raises(FactNotFoundError):
        repo.change(original.lineage_id, date(2026, 5, 1), WORKER, amount=Decimal("1"))


def test_timeline_as_known_before_a_change(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1))
    before = _now(session)
    repo.change(original.lineage_id, date(2026, 7, 1), WORKER, amount=Decimal("600.00"))
    session.commit()
    assert len(repo.timeline(original.lineage_id)) == 2
    assert _amounts(repo.timeline(original.lineage_id, known_at=before)) == [Decimal("520.00")]


# -- end / retract -------------------------------------------------------------------------


def test_end_shortens_the_fact(repo: EvidenceRepository[Income], session: Session) -> None:
    original = _wage(repo, date(2026, 1, 1))
    ended = repo.end(original.lineage_id, date(2026, 4, 1), WORKER)
    session.commit()
    assert ended is not None
    assert ended.valid_period.upper == date(2026, 4, 1)
    assert len(repo.as_of(date(2026, 3, 31))) == 1
    assert repo.as_of(date(2026, 4, 1)) == []


def test_end_on_first_day_retracts(repo: EvidenceRepository[Income], session: Session) -> None:
    original = _wage(repo, date(2026, 1, 1))
    assert repo.end(original.lineage_id, date(2026, 1, 1), WORKER) is None
    session.commit()
    assert repo.as_of(date(2026, 1, 1)) == []
    assert len(repo.history(original.fact_id)) == 1


def test_retract_hides_the_fact_but_keeps_history(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1))
    before = _now(session)
    repo.retract(original.fact_id)
    session.commit()
    assert repo.as_of(date(2026, 6, 1)) == []
    assert len(repo.as_of(date(2026, 6, 1), known_at=before)) == 1
    (only,) = repo.history(original.fact_id)
    assert only.recorded_period.upper is not None


# -- consistency constraints ---------------------------------------------------------------


def test_overlapping_facts_in_one_lineage_are_rejected(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1), date(2026, 6, 1))
    with pytest.raises(TemporalConflictError):
        repo.record(
            SELF,
            date(2026, 5, 1),
            lineage_id=original.lineage_id,
            person_key=PERSON,
            amount=Decimal("1"),
            frequency="weekly",
        )
    session.rollback()
    # Adjacent periods are fine ([) ranges), and so are overlaps in different lineages.
    repo.record(
        SELF,
        date(2026, 6, 1),
        lineage_id=original.lineage_id,
        person_key=PERSON,
        amount=Decimal("2"),
        frequency="weekly",
    )
    repo.record(SELF, date(2026, 1, 1), person_key=PERSON, amount=Decimal("3"), frequency="weekly")
    session.commit()
    assert len(repo.timeline(original.lineage_id)) == 2


def test_other_integrity_errors_are_not_masked(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    with pytest.raises(IntegrityError) as exc:
        repo.record(SELF, date(2026, 1, 1), person_key=PERSON, amount=None, frequency="weekly")
    assert not isinstance(exc.value, TemporalConflictError)
    assert "amount" in str(exc.value.orig)
    session.rollback()


def test_valid_range_rejects_empty_or_inverted_periods() -> None:
    with pytest.raises(ValueError, match="must be after start"):
        valid_range(date(2026, 1, 1), date(2026, 1, 1))
    with pytest.raises(ValueError, match="must be after start"):
        valid_range(date(2026, 2, 1), date(2026, 1, 1))
    r = valid_range(date(2026, 1, 1))
    assert (r.lower, r.upper, r.bounds) == (date(2026, 1, 1), None, "[)")


def test_database_requires_a_start_date(session: Session) -> None:
    with pytest.raises(IntegrityError, match="valid_period_has_start"):
        session.execute(
            text(
                f"INSERT INTO {TABLE} (id, fact_id, lineage_id, valid_period, source, "
                "verification_status, person_key, amount, frequency) VALUES "
                "(gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), "
                "daterange(NULL, '2026-01-01'), 'synthetic', 'unverified', "
                "gen_random_uuid(), 1, 'weekly')"
            )
        )
    session.rollback()


# -- database guard (append-only) ----------------------------------------------------------


def _guard_violation(session: Session, sql: str) -> str:
    with pytest.raises(DBAPIError) as exc:
        session.execute(text(sql))
        session.flush()
    session.rollback()
    return str(exc.value.orig)


def test_guard_blocks_payload_updates(repo: EvidenceRepository[Income], session: Session) -> None:
    _wage(repo, date(2026, 1, 1))
    msg = _guard_violation(session, f"UPDATE {TABLE} SET amount = 1")
    assert "only recorded_period may change" in msg
    assert _amounts(repo.as_of(date(2026, 6, 1))) == [Decimal("520.00")]


def test_guard_blocks_deletes_unless_purge_is_enabled(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    _wage(repo, date(2026, 1, 1))
    assert "delete forbidden" in _guard_violation(session, f"DELETE FROM {TABLE}")
    assert len(repo.as_of(date(2026, 6, 1))) == 1
    session.execute(text("SET LOCAL rie.allow_purge = 'on'"))
    session.execute(text(f"DELETE FROM {TABLE}"))
    session.commit()
    assert session.scalar(text(f"SELECT count(*) FROM {TABLE}")) == 0


def test_guard_blocks_rewriting_superseded_versions(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1))
    repo.retract(original.fact_id)
    session.commit()
    msg = _guard_violation(
        session,
        f"UPDATE {TABLE} SET recorded_period = tstzrange(lower(recorded_period), now())",
    )
    assert "superseded versions are immutable" in msg


def test_guard_blocks_reopening_or_moving_recorded_start(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    _wage(repo, date(2026, 1, 1))
    msg = _guard_violation(
        session, f"UPDATE {TABLE} SET recorded_period = tstzrange(now() - interval '1 day', NULL)"
    )
    assert "may only close recorded_period" in msg


def test_fact_cannot_have_two_current_versions(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    original = _wage(repo, date(2026, 1, 1))
    with pytest.raises(IntegrityError, match="fact_single_version"):
        session.add(
            Income(
                fact_id=original.fact_id,
                lineage_id=uuid.uuid4(),
                valid_period=valid_range(date(2027, 1, 1)),
                source=EvidenceSource.SYNTHETIC,
                person_key=PERSON,
                amount=Decimal("1"),
                frequency="weekly",
            )
        )
        session.flush()
    session.rollback()


def test_keep_sentinel_is_distinct_from_none() -> None:
    from app.services.evidence import KEEP

    assert KEEP is not None
    assert repr(KEEP) == "KEEP"


def test_migrated_guard_function_matches_code(session: Session) -> None:
    """Editing GUARD_FUNCTION requires a new migration; this catches drift between them."""
    from app.db.temporal_ddl import GUARD_FUNCTION

    deployed = session.scalar(
        text("SELECT prosrc FROM pg_proc WHERE proname = 'rie_bitemporal_guard'")
    )
    assert deployed is not None
    expected = GUARD_FUNCTION.split("$$", 2)[1]
    assert deployed.strip() == expected.strip()


def test_guard_blocks_truncate_unless_purge_is_enabled(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    _wage(repo, date(2026, 1, 1))
    assert "delete forbidden" in _guard_violation(session, f"TRUNCATE {TABLE}")
    assert len(repo.as_of(date(2026, 6, 1))) == 1
    session.execute(text("SET LOCAL rie.allow_purge = 'on'"))
    session.execute(text(f"TRUNCATE {TABLE}"))
    session.commit()
    assert session.scalar(text(f"SELECT count(*) FROM {TABLE}")) == 0


def test_superseding_in_the_recording_transaction_is_a_clear_error(
    repo: EvidenceRepository[Income], session: Session
) -> None:
    from app.services.evidence import SameTransactionError

    row = repo.record(
        SELF, date(2026, 1, 1), person_key=PERSON, amount=Decimal("1"), frequency="weekly"
    )
    with pytest.raises(SameTransactionError, match="recorded in this transaction"):
        repo.correct(row.fact_id, WORKER, amount=Decimal("2"))
    session.rollback()


def test_migration_helpers_match_the_mixin() -> None:
    from app.db.temporal import BitemporalMixin
    from app.db.temporal_ddl import (
        bitemporal_columns,
        bitemporal_indexes,
        bitemporal_table_args,
    )

    assert {c.name for c in bitemporal_columns()} == set(BitemporalMixin.TEMPORAL_COLUMNS)
    names = {a.name for a in bitemporal_table_args("t")}  # type: ignore[attr-defined]
    assert names == {"pk_t", "ck_t_valid_period_not_empty", "ck_t_valid_period_has_start"}
    assert bitemporal_indexes("t") == [
        "CREATE INDEX ix_t_fact_id ON t (fact_id)",
        "CREATE INDEX ix_t_lineage_id ON t (lineage_id)",
    ]
    ddl = " ".join(bitemporal_ddl("t"))
    assert "BEFORE UPDATE OR DELETE ON t FOR EACH ROW" in ddl
    assert "BEFORE TRUNCATE ON t FOR EACH STATEMENT" in ddl
