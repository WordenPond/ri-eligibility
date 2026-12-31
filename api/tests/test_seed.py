"""What every test starts with: the fact-type registry and the reviewed figures (tests/conftest.py).
A test that changes them is followed by a purge that plants them again, and ``db_session`` fails a
test that would start without them exactly as planted."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.facts import REGISTRY
from app.models.facts import FactTypeRecord
from app.models.parameters import ParameterValueRecord
from app.services.parameters import load_parameters, parameter_set
from tests import conftest
from tests.figures import draft_figures, reviewed_figures


def _registered(session: Session) -> set[tuple[str, int]]:
    return {(r.code, r.version) for r in session.scalars(select(FactTypeRecord))}


def _seeded(session: Session) -> bool:
    held = {v.content_hash for v in parameter_set(session, allow_drafts=True).values()}
    return held == {v.content_hash for v in reviewed_figures()} and _registered(session) == {
        (f.code, f.version) for f in REGISTRY.all()
    }


def test_a_test_starts_with_every_fact_type_and_every_figure_as_reviewed(
    owner_session: Session,
) -> None:
    assert _seeded(owner_session)


def test_after_a_test_that_changed_them_they_are_planted_again(owner_session: Session) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    assert not _seeded(owner_session)
    owner_session.rollback()  # end its reading transaction, or the purge would wait for it
    owner = owner_session.get_bind()
    conftest._purge(owner)  # type: ignore[arg-type]
    assert _seeded(owner_session)
    with owner.connect() as conn:  # type: ignore[union-attr]
        assert conftest._fingerprint(conn) == conftest._planted["print"]


def test_a_change_to_them_shows_in_the_fingerprint(owner_session: Session) -> None:
    with owner_session.get_bind().connect() as conn:  # type: ignore[union-attr]
        before = conftest._fingerprint(conn)
    # Closing one value in recorded time, as a load does, changes no count but must still show.
    owner_session.execute(
        text(
            "UPDATE parameter_value SET recorded_period = tstzrange(lower(recorded_period), now())"
            " WHERE id = (SELECT min(id::text)::uuid FROM parameter_value)"
        )
    )
    owner_session.commit()
    with owner_session.get_bind().connect() as conn:  # type: ignore[union-attr]
        assert conftest._fingerprint(conn) != before


def test_empty_stores_are_empty(empty_stores: None, owner_session: Session) -> None:
    assert _registered(owner_session) == set()
    assert owner_session.scalar(select(func.count()).select_from(ParameterValueRecord)) == 0
