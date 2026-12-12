"""Row-level security: deny by default without a context; FTI only with FTI access."""

import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.core import audit as core_audit
from app.core.audit import ActorType, AuditContext, AuditContextError, Purpose, acting_as
from app.db.privileges import CONTEXT_POLICY, FTI_POLICY, FTI_TABLES, TABLE_PRIVILEGES
from app.db.temporal import EvidenceSource
from app.facts import REGISTRY
from app.models.financial import Frequency, IncomeType
from app.models.person import Person
from app.services.evidence import Provenance
from app.services.financial import FinancialError, FinancialEvidence
from tests.db_helpers import RegisterFacts, fti_access

pytestmark = pytest.mark.db

START = date(2026, 1, 1)
IRS = Provenance(source=EvidenceSource.FDSH_IRS)
SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)


@pytest.fixture
def fin(db_session: Session, register_facts: RegisterFacts) -> FinancialEvidence:
    register_facts(REGISTRY)
    return FinancialEvidence(db_session)


def _person(session: Session) -> uuid.UUID:
    person = Person()
    session.add(person)
    session.flush()
    return person.id


def _count(session: Session, table: str) -> int:
    return int(session.scalar(text(f"SELECT count(*) FROM {table}")))


@pytest.fixture
def no_context() -> Iterator[None]:
    token = core_audit._context.set(None)
    yield
    core_audit._context.reset(token)


# -- the policies themselves ------------------------------------------------------------


def test_every_api_table_has_rls_and_exactly_one_policy(db_session: Session) -> None:
    for table in TABLE_PRIVILEGES:
        enabled, forced = db_session.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE oid = CAST(:t AS regclass)"
            ),
            {"t": table},
        ).one()
        # Not forced: the schema owner (migrations, retention) is deliberately not bound.
        assert (enabled, forced) == (True, False), table
        schema, _, name = table.rpartition(".")
        policies = db_session.execute(
            text(
                "SELECT policyname, roles::text[], cmd FROM pg_policies "
                "WHERE schemaname = :s AND tablename = :n"
            ),
            {"s": schema or "public", "n": name},
        ).all()
        expected = FTI_POLICY if table in FTI_TABLES else CONTEXT_POLICY
        assert [(p, r, c) for p, r, c in policies] == [(expected, ["rie_app"], "ALL")], table


# -- deny by default --------------------------------------------------------------------


def test_without_a_context_the_api_role_sees_and_writes_nothing(
    db_session: Session, no_context: None
) -> None:
    with acting_as(AuditContext("w", ActorType.USER, Purpose.CASE_MANAGEMENT)):
        _person(db_session)
        db_session.commit()
        assert _count(db_session, "person") == 1
    # Same session, context gone: the row is still there but invisible, and writes fail.
    assert _count(db_session, "person") == 0
    assert _count(db_session, "audit_event") == 0
    with pytest.raises(DBAPIError, match="row-level security"):
        db_session.execute(
            text("INSERT INTO person (id, status) VALUES (gen_random_uuid(), 'active')")
        )
    db_session.rollback()


# -- federal tax information ------------------------------------------------------------


def test_fti_is_stored_apart_and_visible_only_with_fti_access(fin: FinancialEvidence) -> None:
    person = _person(fin.session)
    fin.record_income(person, IncomeType.WAGES, Decimal("900"), Frequency.MONTHLY, SELF, START)
    with fti_access():
        irs = fin.record_income(
            person, IncomeType.INTEREST, Decimal("40"), Frequency.ANNUALLY, IRS, START
        )
        fin.session.commit()
        assert irs.__table__.fullname == "fti.fti_income"  # type: ignore[attr-defined]
        with_fti = fin.incomes_of(person, START)
        assert _count(fin.session, "fti.fti_income") == 1
    assert sorted(i.income_type for i in with_fti) == [IncomeType.INTEREST, IncomeType.WAGES]
    # The ordinary test context has no FTI access: the service leaves it out, and the database
    # hides it even from a direct query.
    assert [i.income_type for i in fin.incomes_of(person, START)] == [IncomeType.WAGES]
    assert _count(fin.session, "fti.fti_income") == 0
    assert _count(fin.session, "income") == 1


def test_recording_fti_needs_fti_access(fin: FinancialEvidence) -> None:
    person = _person(fin.session)
    with pytest.raises(FinancialError, match="needs federal tax information access"):
        fin.record_income(person, IncomeType.INTEREST, Decimal("1"), Frequency.ANNUALLY, IRS, START)
    fin.session.rollback()
    # Bypassing the service does not help: the policy's WITH CHECK refuses the row.
    person = _person(fin.session)
    fin.session.commit()
    with pytest.raises(DBAPIError, match="row-level security"):
        fin.fti_income.record(
            IRS,
            START,
            None,
            person_id=person,
            income_type=IncomeType.INTEREST,
            amount=Decimal("1"),
            frequency=Frequency.ANNUALLY,
            attributes={},
        )
    fin.session.rollback()


def test_leaving_fti_access_revokes_it_within_the_same_transaction(
    fin: FinancialEvidence,
) -> None:
    person = _person(fin.session)
    with fti_access():
        fin.record_income(person, IncomeType.INTEREST, Decimal("3"), Frequency.ANNUALLY, IRS, START)
        assert _count(fin.session, "fti.fti_income") == 1
    # No commit in between: the context switch alone must change what the database shows.
    assert _count(fin.session, "fti.fti_income") == 0
    with fti_access():
        assert _count(fin.session, "fti.fti_income") == 1


def test_savepoint_rollback_does_not_leave_stale_access(fin: FinancialEvidence) -> None:
    person = _person(fin.session)
    with fti_access():
        fin.record_income(person, IncomeType.INTEREST, Decimal("3"), Frequency.ANNUALLY, IRS, START)
    fin.session.commit()
    savepoint = fin.session.begin_nested()
    # SAVEPOINT is emitted lazily: open it under the ordinary context first, so the FTI
    # setting below is made inside the savepoint and the rollback really discards it.
    assert _count(fin.session, "fti.fti_income") == 0
    with fti_access():
        assert _count(fin.session, "fti.fti_income") == 1
        savepoint.rollback()  # Postgres reverts the FTI setting made inside the savepoint
        assert _count(fin.session, "fti.fti_income") == 1  # re-applied, not assumed


_INSERT_INCOME = (
    "INSERT INTO {table} (id, fact_id, lineage_id, valid_period, source, verification_status, "
    "person_id, income_type, amount, frequency) VALUES (gen_random_uuid(), gen_random_uuid(), "
    "gen_random_uuid(), '[2026-01-01,)', :s, 'unverified', :p, 'interest', 1, 'annually')"
)


def test_irs_data_cannot_be_commingled(owner_session: Session) -> None:
    person = _person(owner_session)
    owner_session.commit()
    # Even the owner cannot put IRS-sourced rows in a public evidence table ...
    with pytest.raises(IntegrityError, match="ck_income_no_fti"):
        owner_session.execute(
            text(_INSERT_INCOME.format(table="income")), {"p": person, "s": "fdsh_irs"}
        )
    owner_session.rollback()
    # ... nor anything else in the FTI table.
    with pytest.raises(IntegrityError, match="ck_fti_income_only_fti"):
        owner_session.execute(
            text(_INSERT_INCOME.format(table="fti.fti_income")), {"p": person, "s": "self_attested"}
        )
    owner_session.rollback()


def test_fti_access_is_limited_to_fti_purposes() -> None:
    for purpose in (Purpose.ELIGIBILITY_DETERMINATION, Purpose.APPEAL, Purpose.TESTING):
        assert AuditContext("w", ActorType.USER, purpose, fti_access=True).fti_access
    for purpose in (Purpose.CASE_MANAGEMENT, Purpose.QUALITY_CONTROL, Purpose.AUDIT_REVIEW):
        with pytest.raises(AuditContextError, match="not available for this purpose"):
            AuditContext("w", ActorType.USER, purpose, fti_access=True)
    with pytest.raises(AuditContextError, match="not available for this purpose"):
        AuditContext(
            "w", ActorType.USER, Purpose.BREAK_THE_GLASS, reason="on call", fti_access=True
        )


# -- the migration moves existing FTI ---------------------------------------------------


def test_migration_moves_irs_income_out_and_back(
    fin: FinancialEvidence, owner_session: Session
) -> None:
    person = _person(fin.session)
    fin.record_income(person, IncomeType.WAGES, Decimal("5"), Frequency.MONTHLY, SELF, START)
    with fti_access():
        fin.record_income(person, IncomeType.INTEREST, Decimal("7"), Frequency.ANNUALLY, IRS, START)
    fin.session.commit()
    fin.session.close()
    # No ini file: alembic's logging config would otherwise silence loggers other tests read.
    config = Config()
    config.set_main_option("script_location", "alembic")
    try:
        command.downgrade(config, "0009")
        rows = owner_session.execute(
            text("SELECT source, amount FROM income ORDER BY amount")
        ).all()
        owner_session.commit()
        assert [(s, int(a)) for s, a in rows] == [("self_attested", 5), ("fdsh_irs", 7)]
    finally:
        command.upgrade(config, "head")
    assert owner_session.execute(text("SELECT source FROM income")).scalars().all() == [
        "self_attested"
    ]
    assert owner_session.execute(text("SELECT amount FROM fti.fti_income")).scalars().all() == [
        Decimal("7")
    ]
    owner_session.commit()


def test_the_service_filters_fti_even_where_rls_does_not_bind(
    fin: FinancialEvidence, owner_session: Session
) -> None:
    """Two layers: as the owner (no RLS), the service itself still leaves FTI out."""
    person = _person(fin.session)
    with fti_access():
        fin.record_income(person, IncomeType.INTEREST, Decimal("2"), Frequency.ANNUALLY, IRS, START)
    fin.session.commit()
    as_owner = FinancialEvidence(owner_session)
    assert as_owner.incomes_of(person, START) == []
    with fti_access():
        assert [i.amount for i in as_owner.incomes_of(person, START)] == [Decimal("2")]


def test_only_workers_and_supervisors_may_read_fti() -> None:
    from app.core.auth import ROLE_PERMISSIONS, Permission, Role

    holders = {role for role, perms in ROLE_PERMISSIONS.items() if Permission.FTI_READ in perms}
    assert holders == {Role.ELIGIBILITY_WORKER, Role.SUPERVISOR}
