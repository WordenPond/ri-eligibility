"""Coverage ends after a confirmed death, without a notice period, and comes back if the death was
reported in error (#52): docs/architecture/death.md."""

import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.determinations import Determination
from app.rules import Outcome
from app.services.death_endings import DeathEndings
from tests.test_medicaid_renewals import FIRST, RENEWAL, _give, _granted, _notice, _segments
from tests.test_msp_applications import registered, reviewed, worker

pytestmark = pytest.mark.db
__all__ = ["registered", "reviewed", "worker"]  # fixtures, used by name

DIED = date(2026, 11, 20)
DECEMBER = date(2026, 12, 1)  # the first month after the death


def _ann(session: Session, application: str) -> uuid.UUID:
    row = session.scalars(
        select(Determination).where(Determination.application_id == uuid.UUID(application))
    ).first()
    assert row is not None
    return row.person_id


def _die(api: TestClient, worker: dict[str, str], person: uuid.UUID, source: str) -> Any:
    said = {"died_on": DIED.isoformat(), "reported_by": "vital_records", "source": source}
    response = api.post(f"/v1/people/{person}/death", json=said, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_confirmed_death_ends_coverage_from_the_next_month_once_its_notice_is_given(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
) -> None:
    application = _granted(api, worker, db_session)
    ann = _ann(db_session, application)

    died = _die(api, worker, ann, "document")
    (decided,) = died["decided"]
    assert (decided["application_id"], decided["month"], decided["waiting"]) == (
        application,
        DECEMBER.isoformat(),
        None,
    )
    (failed_id,) = decided["determination_ids"]
    failed = db_session.get(Determination, uuid.UUID(failed_id))
    assert failed is not None
    assert (failed.outcome, failed.reason_codes) == (Outcome.FAIL, ["MEDICAID-DECEASED"])
    # Nothing ends before its notice is given...
    assert _segments(db_session) == [("slmb", FIRST, RENEWAL)]
    row = {"determination_id": failed_id}
    notice = _notice(api, worker, row)
    assert notice["kind"] == "termination"
    # ...and then it ends from the month after the death, with no notice period (431.213(a)).
    _give(api, worker, row)
    db_session.expire_all()
    assert _segments(db_session) == [("slmb", FIRST, DECEMBER)]

    # Reported in error: the month is decided again, passes, and the coverage comes back.
    restored = api.post(
        f"/v1/people/{ann}/death/retraction", json={"source": "ssa_sves"}, headers=worker
    )
    assert restored.status_code == 200, restored.text
    (again,) = restored.json()["decided"]
    assert (again["month"], again["waiting"]) == (DECEMBER.isoformat(), None)
    passed = db_session.get(Determination, uuid.UUID(again["determination_ids"][0]))
    assert passed is not None and passed.outcome is Outcome.PASS
    db_session.expire_all()
    # What passes is granted again from the day it ended (Social Security Act 1902(ww)(1)(C)):
    # QMB, which begins the month after a decision, for a period counted from December.
    assert _segments(db_session) == [
        ("qmb", DECEMBER, date(2027, 12, 1)),
        ("slmb", FIRST, DECEMBER),
    ]


def test_an_unconfirmed_death_ends_nothing(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
) -> None:
    """A report from family or a facility is recorded, and decides nothing until confirmed."""
    application = _granted(api, worker, db_session)
    ann = _ann(db_session, application)
    assert _die(api, worker, ann, "collateral_contact")["decided"] == []
    # Even decided now, the month passes: the rule reads only a confirmed death.
    from tests.test_msp_applications import decide

    [december] = decide(api, worker, application, month=DECEMBER.isoformat())
    assert december["outcome"] == "pass"
    assert "MEDICAID-DECEASED" not in december["reason_codes"]
    assert max(end for _, _, end in _segments(db_session) if end) == RENEWAL


def test_a_death_after_the_coverage_ends_decides_nothing(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
) -> None:
    application = _granted(api, worker, db_session)
    ann = _ann(db_session, application)
    assert DeathEndings(db_session).end(ann, RENEWAL) == []


def test_a_month_that_cant_be_decided_is_reported_waiting(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import msp_applications
    from app.services.snap_determinations import CannotDecideError

    application = _granted(api, worker, db_session)
    ann = _ann(db_session, application)

    def refuse(*_: Any, **__: Any) -> Any:
        raise CannotDecideError("parameters_not_reviewed", "not yet")

    monkeypatch.setattr(msp_applications.MspApplicationService, "determine", refuse)
    (waiting,) = _die(api, worker, ann, "document")["decided"]
    assert (waiting["waiting"], waiting["determination_ids"]) == ("parameters_not_reviewed", [])
