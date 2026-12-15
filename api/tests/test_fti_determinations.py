"""Determinations that use federal tax information keep their snapshot and trace in the ``fti``
schema (#88, IRS Pub 1075): docs/architecture/determinations.md.
"""

import json
import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.temporal import EvidenceSource
from app.models.audit import AuditEvent
from app.models.determinations import Determination, FtiDetermination, FtiNotVisibleError
from app.routes import determinations as determinations_route
from app.services.determinations import DeterminationError, DeterminationService, conclusions
from tests.auth_helpers import bearer
from tests.db_helpers import fti_access
from tests.test_determinations import _determine, setup  # noqa: F401 (setup is a fixture)

pytestmark = pytest.mark.db

IRS = EvidenceSource.FDSH_IRS
Setup = tuple[DeterminationService, uuid.UUID]


def _with_fti(service: DeterminationService, person: uuid.UUID) -> uuid.UUID:
    """A determination whose income came from the IRS. Its id: read it again to see what a
    context can see."""
    with fti_access():
        row = _determine(service, person, "900", income_source=IRS)
    service.session.expunge_all()  # so nothing read with access is kept for later reads
    return row.id


def _purpose(token: str, purpose: str) -> dict[str, str]:
    return bearer(token, **{"X-Purpose-Of-Use": purpose})


def test_its_snapshot_and_trace_are_only_in_the_fti_schema(
    setup: Setup,  # noqa: F811
    owner_session: Session,
) -> None:
    service, person = setup
    determination_id = _with_fti(service, person)
    public = owner_session.execute(
        text(
            "SELECT fti, input_snapshot, input_hash, trace, trace_hash, outcome "
            "FROM determination WHERE id = :id"
        ),
        {"id": determination_id},
    ).one()
    assert tuple(public) == (True, None, None, None, None, "pass")
    apart = owner_session.get_one(FtiDetermination, determination_id)
    assert apart.input_snapshot["income_source"] == "fdsh_irs"
    assert '"fdsh_irs"' in json.dumps(apart.trace)
    assert len(apart.input_hash) == len(apart.trace_hash) == 64

    with fti_access():
        row = service.get(determination_id)
        assert (row.input_snapshot, row.trace) == (apart.input_snapshot, apart.trace)
        assert row.trace_hash == apart.trace_hash
        assert conclusions(row) == {}


def test_a_determination_without_fti_keeps_everything_in_its_own_row(
    setup: Setup,  # noqa: F811
    owner_session: Session,
) -> None:
    service, person = setup
    row = _determine(service, person, "900")
    assert row.fti is False
    assert row.trace == row.public_trace
    assert owner_session.get(FtiDetermination, row.id) is None


def test_without_fti_access_it_can_be_neither_recorded_nor_read(
    setup: Setup,  # noqa: F811
) -> None:
    service, person = setup
    with pytest.raises(DeterminationError, match="needs FTI access"):
        _determine(service, person, income_source=IRS)
    service.session.rollback()

    determination_id = _with_fti(service, person)
    row = service.get(determination_id)
    # What doesn't hold FTI stays readable: who, when, the outcome.
    assert (row.fti, row.outcome.value, row.person_id) == (True, "pass", person)
    for name in ("input_snapshot", "input_hash", "trace", "trace_hash"):
        with pytest.raises(FtiNotVisibleError):
            getattr(row, name)
    # Row-level security hides the FTI part even from a direct query.
    assert service.session.scalars(select(FtiDetermination)).all() == []
    with pytest.raises(FtiNotVisibleError):
        service.replay(determination_id)


def test_replay_reads_the_fti_part_with_access(setup: Setup) -> None:  # noqa: F811
    service, person = setup
    determination_id = _with_fti(service, person)
    with fti_access():
        result = service.replay(determination_id)
    assert (result.identical, result.differences) == (True, [])


def test_its_events_carry_the_fti_data_class(setup: Setup) -> None:  # noqa: F811
    service, person = setup
    determination_id = _with_fti(service, person)
    created = service.session.scalars(
        select(AuditEvent).where(
            AuditEvent.action == AuditAction.CREATE,
            AuditEvent.resource_ids.contains([determination_id]),
        )
    ).one()
    assert created.data_classes == ["pii", "phi", "fti"]
    other = _determine(service, person, "900")
    plain = service.session.scalars(
        select(AuditEvent).where(AuditEvent.resource_ids.contains([other.id]))
    ).one()
    assert plain.data_classes == ["pii", "phi"]


def test_the_fti_part_is_insert_only(
    setup: Setup,  # noqa: F811
    owner_session: Session,
) -> None:
    service, person = setup
    _with_fti(service, person)
    for statement in (
        "UPDATE fti.fti_determination SET trace_hash = 'x'",
        "DELETE FROM fti.fti_determination",
    ):
        with pytest.raises(DBAPIError, match="rows are immutable"):
            owner_session.execute(text(statement))
        owner_session.rollback()
    with fti_access(), pytest.raises(DBAPIError, match="permission denied"):
        service.session.execute(text("UPDATE fti.fti_determination SET trace_hash = 'x'"))
    service.session.rollback()


def test_the_public_row_can_hold_neither_both_nor_none(
    setup: Setup,  # noqa: F811
    owner_session: Session,
) -> None:
    service, person = setup
    determination_id = _with_fti(service, person)
    copy = (
        "INSERT INTO determination (id, person_id, program, rule_id, rule_version, dates, "
        "evidence_as_of, params_as_of, param_snapshot_hash, ruleset_fingerprint, input_type, "
        "outcome, reason_codes, created_by, fti{extra}) SELECT gen_random_uuid(), person_id, "
        "program, rule_id, rule_version, dates, evidence_as_of, params_as_of, "
        "param_snapshot_hash, ruleset_fingerprint, input_type, outcome, reason_codes, "
        "created_by, {fti}{values} FROM determination WHERE id = :id"
    )
    for fti, extra, values in (
        ("true", ", trace", ", '{}'::jsonb"),  # FTI, yet a trace in the public table
        ("false", "", ""),  # no FTI, and no trace anywhere
    ):
        statement = copy.format(fti=fti, extra=extra, values=values)
        with pytest.raises(DBAPIError, match="ck_determination_fti_apart"):
            owner_session.execute(text(statement), {"id": determination_id})
        owner_session.rollback()


# -- the endpoints --------------------------------------------------------------------------


def test_only_a_request_that_may_read_fti_sees_it(
    setup: Setup,  # noqa: F811
    api: TestClient,
    mint: Callable[..., str],
) -> None:
    service, person = setup
    determination_id = _with_fti(service, person)
    url = f"/v1/determinations/{determination_id}"

    shown = api.get(url, headers=_purpose(mint(sub="worker-0001"), "eligibility_determination"))
    assert shown.status_code == 200
    assert shown.json()["trace"]["outcome"] == "pass"
    event = service.session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "worker-0001")
    ).one()
    assert (event.action, event.data_classes) == (AuditAction.READ, ["pii", "phi", "fti"])

    # A worker, for a purpose that FTI may not be used for.
    refused = api.get(url, headers=_purpose(mint(sub="worker-0002"), "case_management"))
    assert refused.status_code == 403
    assert "federal tax information" in refused.json()["detail"]
    assert (
        service.session.scalars(
            select(AuditEvent).where(AuditEvent.actor_id == "worker-0002")
        ).all()
        == []
    )  # nothing was shown, so nothing is recorded as shown


def test_an_auditor_cannot_replay_it(
    setup: Setup,  # noqa: F811
    api: TestClient,
    mint: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, person = setup
    determination_id = _with_fti(service, person)
    registry = service.registry
    monkeypatch.setattr(
        determinations_route, "DeterminationService", lambda s: DeterminationService(s, registry)
    )
    url = f"/v1/determinations/{determination_id}/replay"
    refused = api.post(url, headers=bearer(mint(sub="auditor-0003", roles=("auditor",))))
    assert refused.status_code == 403
    worker = _purpose(mint(sub="worker-0001"), "appeal")
    replayed = api.post(url, headers=worker)
    assert (replayed.status_code, replayed.json()["identical"]) == (200, True)


def test_no_notice_repeats_it(
    setup: Setup,  # noqa: F811
    api: TestClient,
    mint: Callable[..., str],
) -> None:
    service, person = setup
    determination_id = _with_fti(service, person)
    response = api.get(
        f"/v1/determinations/{determination_id}/notice?language=en",
        headers=_purpose(mint(), "eligibility_determination"),
    )
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "uses_federal_tax_information"
    assert service.session.get(Determination, determination_id) is not None
