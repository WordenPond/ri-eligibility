"""Immutable determinations, exact replay and eligibility segments (#23).

Toy rules in a private registry; real program rules arrive with their phases.
"""

import json
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application, ApplicationStatus
from app.models.audit import AuditEvent
from app.models.determinations import Determination, EligibilitySegment
from app.models.person import Person
from app.params import (
    Citation,
    ParameterError,
    ParameterValue,
    Provenance,
    Unit,
    UnreviewedParameterError,
)
from app.routes import determinations as determinations_route
from app.rules import (
    Criterion,
    EvaluationDates,
    InputUse,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    rule,
)
from app.services.determinations import (
    DeterminationError,
    DeterminationService,
    _dates_from,
    conclusions,
    differences,
    input_type,
)
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer as _bearer
from tests.db_helpers import DemoMode
from tests.figures import as_draft

pytestmark = pytest.mark.db

CITE = Citation(source="Test regulation 2.1", url="https://example.org/reg")
JAN, APR, JUL, OCT = (date(2026, m, 1) for m in (1, 4, 7, 10))
DATES = EvaluationDates(benefit_month=JAN, application_date=date(2025, 12, 15))
NOW = datetime(2026, 1, 5, tzinfo=UTC)


class Applicant(BaseModel):
    monthly_income: Decimal | None
    income_status: VerificationStatus = VerificationStatus.VERIFIED
    income_source: EvidenceSource = EvidenceSource.SELF_ATTESTED


def _limit(value: str, start: date = date(2020, 1, 1)) -> ParameterValue:
    return ParameterValue(
        parameter_id="toy.income_limit",
        description="Toy monthly income limit",
        unit=Unit.USD_PER_MONTH,
        start=start,
        end=None,
        value=Decimal(value),
        citation=CITE,
        provenance=Provenance.REVIEWED,
        approved_by="Test reviewer",
    )


def _registry(strict: bool = False) -> RuleRegistry:
    registry = RuleRegistry()
    declare = rule(
        id="toy.eligibility",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        reasons={"TOY-01": "Income over the limit"},
        registry=registry,
    )

    def income(ctx: RuleContext, a: Applicant) -> InputUse:
        return ctx.input(
            "monthly_income",
            a.monthly_income,
            a.income_source,
            verification=a.income_status,
            verify=True,
        )

    if strict:  # the same rule version with different logic: replay must notice

        @declare
        def eligibility_strict(ctx: RuleContext, a: Applicant) -> Criterion:
            """Income is within the limit"""
            limit = ctx.parameter("toy.income_limit")
            return ctx.compare(income(ctx, a), "<", limit, reason_fail="TOY-01")

    else:

        @declare
        def eligibility(ctx: RuleContext, a: Applicant) -> Criterion:
            """Income is within the limit"""
            limit = ctx.parameter("toy.income_limit")
            return ctx.compare(income(ctx, a), "<=", limit, reason_fail="TOY-01")

    return registry


@pytest.fixture
def setup(db_session: Session, owner_session: Session) -> tuple[DeterminationService, uuid.UUID]:
    load_parameters(owner_session, [_limit("1000")])
    owner_session.commit()
    person = Person()
    db_session.add(person)
    db_session.commit()
    return DeterminationService(db_session, _registry()), person.id


def _determine(
    service: DeterminationService,
    person: uuid.UUID,
    income: str | None = "900",
    *,
    people: Iterable[uuid.UUID] = (),
    application: uuid.UUID | None = None,
    **kw: object,
) -> Determination:
    rule_def = service.registry.select("toy.eligibility", JAN)
    subject = Applicant(monthly_income=Decimal(income) if income else None, **kw)  # type: ignore[arg-type]
    row = service.determine(
        rule_def,
        subject,
        person_id=person,
        dates=DATES,
        evidence_as_of=NOW,
        application_id=application,
        other_person_ids=people,
    )
    service.session.commit()
    return row


# -- recording --------------------------------------------------------------------------


def test_a_determination_stores_everything_needed_to_reproduce_it(
    setup: tuple[DeterminationService, uuid.UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "release_ref", "abc1234")
    service, person = setup
    row = _determine(service, person, "1000")  # exactly at the limit passes
    assert (row.outcome, row.reason_codes, row.program) == (Outcome.PASS, [], Program.SNAP)
    assert (row.rule_id, row.rule_version, row.release_ref) == ("toy.eligibility", 1, "abc1234")
    assert row.dates == {
        "benefit_month": "2026-01-01",
        "application_date": "2025-12-15",
        "renewal_date": None,
        "service_month": None,
        "decision_date": None,
    }
    # One stored before there was a decision date reads back the same.
    older = {k: v for k, v in row.dates.items() if k != "decision_date"}
    assert _dates_from(older) == _dates_from(row.dates)
    assert row.evidence_as_of == NOW
    assert row.input_type == "tests.test_determinations.Applicant"
    assert row.input_snapshot == {
        "monthly_income": "1000",
        "income_status": "verified",
        "income_source": "self_attested",
    }
    assert row.ruleset_fingerprint == service.registry.fingerprint()
    assert row.trace["rule"]["id"] == "toy.eligibility"
    assert row.trace["parameters"][0]["value"] == "1000"
    assert len({row.input_hash, row.trace_hash, row.param_snapshot_hash}) == 3
    assert row.created_by == "test-suite"
    failed = _determine(service, person, "1000.01")
    assert (failed.outcome, failed.reason_codes) == (Outcome.FAIL, ["TOY-01"])
    pending = _determine(service, person, income_status=VerificationStatus.PENDING)
    assert pending.outcome is Outcome.PENDING_VERIFICATION
    unknown = _determine(service, person, None)
    assert unknown.outcome is Outcome.UNKNOWN
    created = service.session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "determination")
    ).all()
    assert len(created) == 4
    assert {(e.action, tuple(e.subject_person_ids), tuple(e.data_classes)) for e in created} == {
        (AuditAction.CREATE, (person,), ("pii", "phi"))
    }


@pytest.fixture
def unreviewed(
    setup: tuple[DeterminationService, uuid.UUID], owner_session: Session
) -> tuple[DeterminationService, uuid.UUID]:
    load_parameters(owner_session, [as_draft(_limit("1000"))])
    owner_session.commit()
    return setup


def test_only_demo_mode_decides_with_a_figure_nobody_has_reviewed(
    unreviewed: tuple[DeterminationService, uuid.UUID], demo_mode: DemoMode
) -> None:
    service, person = unreviewed
    demo_mode(False)
    with pytest.raises(UnreviewedParameterError):
        _determine(service, person)
    service.session.rollback()
    demo_mode(True)
    row = _determine(service, person)
    assert (row.outcome, row.demo) == (Outcome.PASS, True)
    assert row.draft_parameters == ["toy.income_limit"]
    assert row.trace["parameters"][0]["provenance"] == "llm-draft"

    # It stays what it is, also for a system that no longer runs in DEMO MODE.
    demo_mode(False)
    service.session.expire_all()
    assert service.get(row.id).demo
    assert service.replay(row.id).identical
    with pytest.raises(DeterminationError, match="made in DEMO MODE grants no eligibility"):
        service.grant(row, JAN)
    assert _periods(service, person) == []


def test_demo_mode_changes_nothing_about_a_decision_with_reviewed_figures(
    setup: tuple[DeterminationService, uuid.UUID], demo_mode: DemoMode
) -> None:
    service, person = setup
    row = _determine(service, person)
    assert (row.demo, row.draft_parameters) == (False, [])
    service.grant(row, JAN, JUL)
    service.session.commit()
    assert _periods(service, person) == [(JAN, JUL, row.id)]


def test_a_draft_that_the_explanation_does_not_show_still_counts(
    unreviewed: tuple[DeterminationService, uuid.UUID], demo_mode: DemoMode
) -> None:
    """A rule can use the result of another one without showing its steps."""
    service, person = unreviewed
    hidden = _registry()

    @rule(
        id="toy.summary",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=hidden,
    )
    def summary(ctx: RuleContext, a: Applicant) -> Criterion:
        """Only says how it ended"""
        (inner,) = hidden.versions("toy.eligibility")
        return Criterion("Income is low enough", ctx.apply(inner, a).outcome)

    row = DeterminationService(service.session, hidden).determine(
        summary,
        Applicant(monthly_income=Decimal(900)),
        person_id=person,
        dates=DATES,
        evidence_as_of=NOW,
    )
    assert "toy.income_limit" not in json.dumps(row.trace)
    assert row.draft_parameters == ["toy.income_limit"]


def test_determinations_are_immutable(
    setup: tuple[DeterminationService, uuid.UUID], owner_session: Session
) -> None:
    service, person = setup
    row = _determine(service, person)
    for statement in (
        "UPDATE determination SET outcome = 'fail'",
        "DELETE FROM determination",
    ):
        with pytest.raises(DBAPIError, match="rows are immutable"):
            owner_session.execute(text(statement))
        owner_session.rollback()
    # The API role has no UPDATE or DELETE right at all.
    with pytest.raises(DBAPIError, match="permission denied"):
        service.session.execute(text("UPDATE determination SET outcome = 'fail'"))
    service.session.rollback()
    assert service.get(row.id).outcome is Outcome.PASS


def test_what_cannot_be_recorded(setup: tuple[DeterminationService, uuid.UUID]) -> None:
    service, person = setup
    # One that uses federal tax information needs FTI access: tests/test_fti_determinations.py.
    rule_def = service.registry.select("toy.eligibility", JAN)

    class Other(BaseModel):
        x: int = 1

    with pytest.raises(DeterminationError, match=r"toy\.eligibility takes Applicant"):
        service.determine(rule_def, Other(), person_id=person, dates=DATES, evidence_as_of=NOW)
    registry = RuleRegistry()

    @rule(
        id="toy.two",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=registry,
    )
    def two(ctx: RuleContext, a: Applicant, b: Applicant) -> Criterion:
        """Takes two inputs"""
        return Criterion("x", Outcome.PASS)

    @rule(
        id="toy.plain",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=registry,
    )
    def plain(ctx: RuleContext, n: int) -> Criterion:
        """Takes a number"""
        return Criterion("x", Outcome.PASS)

    for bad in (two, plain):
        with pytest.raises(DeterminationError, match="takes one Pydantic model"):
            input_type(bad)
    with pytest.raises(LookupError, match="not found"):
        service.get(uuid.uuid4())


def test_a_determination_about_several_people_names_each_of_them(
    setup: tuple[DeterminationService, uuid.UUID],
) -> None:
    service, applicant = setup
    family = [Person(), Person(), Person()]
    service.session.add_all(family)
    service.session.commit()
    spouse, child, stranger = (p.id for p in family)
    row = _determine(service, applicant, people=[spouse, applicant, child])
    assert (row.person_id, row.other_person_ids) == (applicant, [spouse, child])
    (event,) = service.session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "determination")
    )
    assert event.subject_person_ids == [applicant, spouse, child]

    service.grant(row, JAN, JUL, person_id=child)
    service.grant(row, JAN, APR)
    service.session.commit()
    assert _periods(service, child) == [(JAN, JUL, row.id)]
    assert _periods(service, applicant) == [(JAN, APR, row.id)]
    assert _periods(service, spouse) == []
    with pytest.raises(DeterminationError, match="not about this person"):
        service.grant(row, JAN, JUL, person_id=stranger)


def test_a_determination_can_say_which_application_it_decides(
    setup: tuple[DeterminationService, uuid.UUID],
) -> None:
    service, person = setup
    application = Application(
        program=Program.SNAP,
        applicant_person_id=person,
        application_date=JAN,
        status=ApplicationStatus.SUBMITTED,
        created_by="test-suite",
    )
    service.session.add(application)
    service.session.commit()
    assert _determine(service, person).application_id is None
    row = _determine(service, person, application=application.id)
    assert row.application_id == application.id
    with pytest.raises(DBAPIError, match="fk_determination_application_id_application"):
        _determine(service, person, application=uuid.uuid4())


def test_conclusions_are_what_the_rule_worked_out_at_the_top(
    setup: tuple[DeterminationService, uuid.UUID],
) -> None:
    service, person = setup
    registry = RuleRegistry()

    @rule(
        id="toy.eligibility",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=registry,
    )
    def concluding(ctx: RuleContext, a: Applicant) -> Criterion:
        """Concludes"""
        income = ctx.input("monthly_income", a.monthly_income, a.income_source)
        yearly = ctx.derive("yearly_income", lambda v: v * 12, income)
        ctx.derive("allotment", lambda: Decimal("291.00"))
        ctx.derive("facts_needed", lambda: [{"fact": "income"}])
        return ctx.establish("Income", yearly)

    row = _determine(DeterminationService(service.session, registry), person)
    # As the trace stores them: neither what was reported nor a step on the way.
    assert conclusions(row) == {"allotment": "291.00", "facts_needed": [{"fact": "income"}]}


# -- replay ------------------------------------------------------------------------------


def test_replay_reproduces_the_determination_exactly(
    setup: tuple[DeterminationService, uuid.UUID], owner_session: Session
) -> None:
    service, person = setup
    row = _determine(service, person, "950")
    # The limit is corrected afterwards: a new determination uses it, a replay does not.
    load_parameters(owner_session, [_limit("900")])
    owner_session.commit()
    result = service.replay(row.id)
    assert (result.identical, result.differences, result.code_changed) == (True, [], False)
    assert result.outcome is result.original_outcome is Outcome.PASS
    assert _determine(service, person, "950").outcome is Outcome.FAIL


def test_replay_names_what_changed_when_the_code_did(
    setup: tuple[DeterminationService, uuid.UUID],
) -> None:
    service, person = setup
    row = _determine(service, person, "1000")
    stricter = DeterminationService(service.session, _registry(strict=True))
    result = stricter.replay(row.id)
    assert (result.identical, result.code_changed) == (False, True)
    assert (result.original_outcome, result.outcome) == (Outcome.PASS, Outcome.FAIL)
    assert result.differences == [
        "$.children[0].detail",
        "$.children[0].label",
        "$.children[0].outcome",
        "$.children[0].reason_code",
        "$.outcome",
    ]


def test_replay_flags_a_changed_release_and_lost_parameters(
    setup: tuple[DeterminationService, uuid.UUID],
    owner_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings

    service, person = setup
    row = _determine(service, person)
    monkeypatch.setattr(get_settings(), "release_ref", "newer99")
    result = service.replay(row.id)
    assert (result.identical, result.code_changed) == (True, True)
    # If the parameters held then were altered behind the store's back (only the owner,
    # with the purge flag, could), replay says so rather than silently matching.
    owner_session.execute(text("SET LOCAL rie.allow_purge = 'on'"))
    for statement in (
        "CREATE TEMP TABLE held AS SELECT * FROM parameter_value",
        "DELETE FROM parameter_value",
        "INSERT INTO parameter_value SELECT gen_random_uuid(), parameter_id, description, unit, "
        "valid_period, tstzrange('2000-01-01', NULL, '[)'), value, 'Altered source', "
        "citation_url, provenance, approved_by, change_ref, 'x', load_id FROM held",
    ):
        owner_session.execute(text(statement))
    owner_session.commit()
    altered = service.replay(row.id)
    assert altered.identical is False
    assert altered.differences == [
        "parameters",
        "$.children[0].parameters[0].citation.source",
        "$.parameters[0].citation.source",
    ]
    owner_session.execute(text("SET LOCAL rie.allow_purge = 'on'"))
    owner_session.execute(text("DELETE FROM parameter_value"))
    owner_session.commit()
    with pytest.raises(ParameterError, match=r"unknown parameter toy\.income_limit"):
        service.replay(row.id)


def test_differences_reports_paths_only() -> None:
    old = {"a": 1, "b": [1, 2], "c": {"d": "x"}, "e": [1]}
    new = {"a": 1, "b": [1, 3], "c": {"d": "y"}, "e": [1, 2], "f": None}
    assert differences(old, new) == ["$.b[1]", "$.c.d", "$.e"]
    assert differences([1], [1]) == []


# -- eligibility segments ----------------------------------------------------------------


def _periods(service: DeterminationService, person: uuid.UUID, **kw: object) -> list[tuple]:
    return [
        (s.period.lower, s.period.upper, s.determination_id)
        for s in service.segments(person, Program.SNAP, **kw)  # type: ignore[arg-type]
    ]


def test_a_later_determination_trims_earlier_segments_without_losing_them(
    setup: tuple[DeterminationService, uuid.UUID],
) -> None:
    service, person = setup
    first = _determine(service, person)
    service.grant(first, JAN, JUL, eligibility_group="toy-group")
    service.session.commit()
    before = service.session.scalar(select(text("clock_timestamp()")))
    service.session.commit()
    second = _determine(service, person)
    segment = service.grant(second, APR, OCT)
    service.session.commit()
    assert segment.eligibility_group is None
    assert _periods(service, person) == [(JAN, APR, first.id), (APR, OCT, second.id)]
    assert _periods(service, person, as_of=before) == [(JAN, JUL, first.id)]
    kept = service.segments(person, Program.SNAP)[0]
    assert kept.eligibility_group == "toy-group"  # the remainder keeps its details
    # Inside an existing segment: it splits around the new one.
    third = _determine(service, person)
    service.grant(third, date(2026, 2, 1), date(2026, 3, 1))
    service.session.commit()
    assert _periods(service, person) == [
        (JAN, date(2026, 2, 1), first.id),
        (date(2026, 2, 1), date(2026, 3, 1), third.id),
        (date(2026, 3, 1), APR, first.id),
        (APR, OCT, second.id),
    ]
    audited = service.session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "eligibility_segment")
    ).all()
    assert all(e.action is AuditAction.CREATE and e.subject_person_ids == [person] for e in audited)
    assert len(audited) == 3


def test_open_ended_segments_and_refusals(
    setup: tuple[DeterminationService, uuid.UUID], owner_session: Session
) -> None:
    service, person = setup
    first = _determine(service, person)
    service.grant(first, JAN)
    service.session.commit()
    second = _determine(service, person)
    service.grant(second, APR, JUL)
    service.session.commit()
    assert _periods(service, person) == [
        (JAN, APR, first.id),
        (APR, JUL, second.id),
        (JUL, None, first.id),
    ]
    fourth = _determine(service, person)
    service.grant(fourth, date(2025, 12, 1))  # starts earlier and never ends: replaces all
    service.session.commit()
    assert _periods(service, person) == [(date(2025, 12, 1), None, fourth.id)]
    failed = _determine(service, person, "5000")
    with pytest.raises(DeterminationError, match="only a determination that passed"):
        service.grant(failed, JAN)
    for end in (JAN, APR):
        with pytest.raises(DeterminationError, match="must end after it starts"):
            service.grant(first, APR, end)
    # The database itself refuses overlapping current segments.
    with pytest.raises(DBAPIError, match="ex_eligibility_segment_no_overlap"):
        owner_session.execute(
            text(
                "INSERT INTO eligibility_segment (id, person_id, program, period, "
                "determination_id) VALUES (gen_random_uuid(), :p, 'snap', '[2026-02-01,)', :d)"
            ),
            {"p": person, "d": first.id},
        )
    owner_session.rollback()
    with pytest.raises(DBAPIError, match="only recorded_period may change"):
        owner_session.execute(text("UPDATE eligibility_segment SET program = 'msp'"))
    owner_session.rollback()


# -- the replay endpoint -----------------------------------------------------------------


def test_the_replay_endpoint(
    setup: tuple[DeterminationService, uuid.UUID],
    api: TestClient,
    mint: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, person = setup
    row = _determine(service, person)
    registry = service.registry
    monkeypatch.setattr(
        determinations_route, "DeterminationService", lambda s: DeterminationService(s, registry)
    )
    url = f"/v1/determinations/{row.id}/replay"
    response = api.post(url, headers=_bearer(mint(sub="auditor-0003", roles=("auditor",))))
    assert response.status_code == 200
    assert response.json() == {
        "determination_id": str(row.id),
        "identical": True,
        "outcome": "pass",
        "original_outcome": "pass",
        "code_changed": False,
        "differences": [],
    }
    shown = service.session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "auditor-0003")
    ).one()
    assert (shown.action, shown.resource_ids, shown.subject_person_ids, shown.fields) == (
        AuditAction.READ,
        [row.id],
        [person],
        ["outcome"],
    )
    missing = api.post(
        f"/v1/determinations/{uuid.uuid4()}/replay", headers=_bearer(mint(sub="worker-0001"))
    )
    assert (missing.status_code, missing.json()) == (404, {"detail": "determination not found"})
    denied = api.post(url, headers=_bearer(mint(roles=("applicant",))))
    assert denied.status_code == 403
    assert service.session.scalar(select(Determination.id).where(Determination.id == row.id))
    assert service.session.scalars(select(EligibilitySegment)).all() == []
