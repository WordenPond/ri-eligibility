"""ORM base conventions, verified against a real PostgreSQL database."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import ForeignKey, String, UniqueConstraint, create_engine, inspect
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.config import get_settings
from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin


class _Widget(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "zz_test_widget"
    __table_args__ = (UniqueConstraint("code"),)
    code: Mapped[str] = mapped_column(String(20), index=True)


class _Part(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "zz_test_part"
    widget_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("zz_test_widget.id"))


TABLES = [_Widget.__table__, _Part.__table__]


@pytest.fixture
def session() -> Iterator[Session]:
    url = str(get_settings().database_url).replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    Base.metadata.create_all(engine, tables=TABLES)
    try:
        with Session(engine) as s:
            yield s
    finally:
        Base.metadata.drop_all(engine, tables=list(reversed(TABLES)))
        engine.dispose()


def test_naming_convention_is_applied_to_constraint_names() -> None:
    names = {c.name for c in _Widget.__table__.constraints} | {
        c.name for c in _Part.__table__.constraints
    }
    assert "pk_zz_test_widget" in names
    assert "uq_zz_test_widget_code" in names
    assert "fk_zz_test_part_widget_id_zz_test_widget" in names
    assert {i.name for i in _Widget.__table__.indexes} == {"ix_zz_test_widget_code"}


@pytest.mark.db
def test_uuid_pk_and_server_created_at_are_populated(session: Session) -> None:
    before = datetime.now(UTC) - timedelta(seconds=5)
    w = _Widget(code="A1")
    session.add(w)
    session.commit()
    session.refresh(w)
    assert isinstance(w.id, uuid.UUID)
    assert w.id.version == 4
    assert w.created_at.tzinfo is not None
    assert before <= w.created_at <= datetime.now(UTC) + timedelta(seconds=5)
    insp = inspect(session.get_bind())
    assert insp.get_pk_constraint("zz_test_widget")["name"] == "pk_zz_test_widget"
    assert [c["name"] for c in insp.get_unique_constraints("zz_test_widget")] == [
        "uq_zz_test_widget_code"
    ]


@pytest.mark.db
def test_each_row_gets_a_distinct_uuid(session: Session) -> None:
    rows = [_Widget(code=f"C{i}") for i in range(5)]
    session.add_all(rows)
    session.commit()
    assert len({r.id for r in rows}) == 5
