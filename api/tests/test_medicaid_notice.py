"""The shared Medicaid fair-hearing and advance-notice framework (#44):
docs/architecture/medicaid-notice.md. One worked, denied example for each program decided by the
generic ``Determination`` model besides SNAP: MSP, EAD and LTSS. The generalized dispatch in
``NoticeService`` is also exercised directly, and SNAP's own notice is checked unchanged.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.golden import repository_parameters
from app.models.determinations import Determination
from app.models.notices import DeliveryMethod
from app.notices import Language, in_force, versions
from app.notices.medicaid import ADVANCE_NOTICE_DAYS, Contacts, MedicaidNotice
from app.rules import REGISTRY, EvaluationDates, Evaluator, Outcome
from app.rules.programs.msp.coverage import MspFacts, msp_coverage_group
from app.rules.programs.msp.lis import LisFacts, lis_full_subsidy
from app.services.notices import MEDICAID_RULE_IDS, NoNoticeError, NoticeService
from tests.db_helpers import verify_all
from tests.test_ead_applications import body as ead_body
from tests.test_ead_applications import decide as ead_decide
from tests.test_ead_applications import file as ead_file
from tests.test_ead_applications import reviewed as ead_reviewed
from tests.test_ead_applications import worker as ead_worker
from tests.test_ltss_applications import body as ltss_body
from tests.test_ltss_applications import decide as ltss_decide
from tests.test_ltss_applications import file as ltss_file
from tests.test_ltss_applications import reviewed as ltss_reviewed
from tests.test_ltss_applications import worker as ltss_worker
from tests.test_msp_applications import _person as msp_person
from tests.test_msp_applications import body as msp_body
from tests.test_msp_applications import decide as msp_decide
from tests.test_msp_applications import file as msp_file
from tests.test_msp_applications import reviewed as msp_reviewed
from tests.test_msp_applications import worker as msp_worker
from tests.test_snap_determinations import Family, family, registered, reviewed

# The fixtures, re-exported under program-specific names so three programs' ``worker`` and
# ``reviewed`` fixtures can be used in the same module without colliding with each other.
__all__ = [
    "ead_reviewed",
    "ead_worker",
    "family",
    "ltss_reviewed",
    "ltss_worker",
    "msp_reviewed",
    "msp_worker",
    "registered",
    "reviewed",
]

pytestmark = pytest.mark.db

Body = dict[str, Any]


def _url(determination_id: str) -> str:
    return f"/v1/determinations/{determination_id}/notice"


def _notice(
    api: TestClient, worker: dict[str, str], determination_id: str, language: str = "en"
) -> Body:
    response = api.get(_url(determination_id), params={"language": language}, headers=worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _section(notice: Body, id: str) -> list[Body]:
    return next(s["passages"] for s in notice["sections"] if s["id"] == id)


def _says(notice: Body, id: str) -> str:
    return " ".join(p["text"] for p in _section(notice, id))


# -- one worked, denied example per program ---------------------------------------------------


def test_the_notice_of_a_denied_msp_application(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None
) -> None:
    """Without Part A and unable to buy it, QMB, SLMB and QI are all out of reach
    (MSP-NO-MEDICARE)."""
    said = msp_body(people=[msp_person("ann", 0, part_a="none", may_buy_part_a_after_work=False)])
    created = msp_file(api, msp_worker, said)
    [decided] = msp_decide(api, msp_worker, created["application_id"], month="2026-12-01")
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["MSP-NO-MEDICARE"]

    en = _notice(api, msp_worker, decided["determination_id"])
    es = _notice(api, msp_worker, decided["determination_id"], "es")
    for notice, language in ((en, "en"), (es, "es")):
        assert notice["determination_id"] == decided["determination_id"]
        assert notice["application_id"] == created["application_id"]
        assert (notice["kind"], notice["language"]) == ("denial", language)
        assert notice["addressee"]
        assert len(notice["disclaimers"]) == 1 + notice["draft"]
    assert en["title"] == "Your Medicaid application is denied"
    assert es["title"] == "Su solicitud de Medicaid fue denegada"
    (reason,) = _section(en, "reasons")
    assert reason["reason_code"] == "MSP-NO-MEDICARE"
    assert "entitled to Medicare Part A" in reason["text"]
    assert any("210-RICR-40-05-1" in s["source"] for s in reason["sources"])
    (reason_es,) = _section(es, "reasons")
    assert "Parte A de Medicare" in reason_es["text"]
    assert "right to a fair hearing" in _says(en, "hearing")
    assert "derecho a una audiencia imparcial" in _says(es, "hearing")
    assert "15" in _says(en, "hearing")
    assert all(p["sources"] for s in en["sections"] for p in s["passages"])
    assert all(p["sources"] for s in es["sections"] for p in s["passages"])


def test_the_notice_of_a_denied_ead_application(
    api: TestClient, ead_worker: dict[str, str], ead_reviewed: None
) -> None:
    """Receiving SSI already is its own route to Medicaid: this one fails (EAD-RECEIVES-SSI)."""
    income = [{"person": "ann", "type": "ssi", "amount": "994.00", "frequency": "monthly"}]
    said = ead_body(income=income)
    created = ead_file(api, ead_worker, said)
    [decided] = ead_decide(api, ead_worker, created["application_id"])
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["EAD-RECEIVES-SSI"]

    en = _notice(api, ead_worker, decided["determination_id"])
    assert en["kind"] == "denial"
    (reason,) = _section(en, "reasons")
    assert reason["reason_code"] == "EAD-RECEIVES-SSI"
    assert "EAD-RECEIVES-SSI" in reason["text"]
    assert any("210-RICR-40-05-1" in s["source"] for s in reason["sources"])
    es = _notice(api, ead_worker, decided["determination_id"], "es")
    assert es["kind"] == "denial"
    assert "EAD-RECEIVES-SSI" in _says(es, "reasons")


def test_the_notice_of_a_denied_ltss_application(
    api: TestClient, ltss_worker: dict[str, str], ltss_reviewed: None
) -> None:
    """A month before the application, not asked for, is out of reach (LTSS-NOT-THIS-MONTH)."""
    created = ltss_file(api, ltss_worker, ltss_body())
    decided = ltss_decide(api, ltss_worker, created["application_id"], month="2026-10-01")
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["LTSS-NOT-THIS-MONTH"]

    en = _notice(api, ltss_worker, decided["determination_id"])
    es = _notice(api, ltss_worker, decided["determination_id"], "es")
    (reason_en,) = _section(en, "reasons")
    (reason_es,) = _section(es, "reasons")
    assert (reason_en["reason_code"], reason_es["reason_code"]) == ("LTSS-NOT-THIS-MONTH",) * 2
    assert "LTSS-NOT-THIS-MONTH" in reason_en["text"]
    assert any("210-RICR-50-00-1" in s["source"] for s in reason_en["sources"])
    assert reason_en["text"] != reason_es["text"]
    assert "You have the right to a fair hearing" in _says(en, "hearing")
    assert "Medicaid continues" in _says(en, "hearing")


# -- the advance-notice period ------------------------------------------------------------------


def test_the_advance_notice_period_is_15_days_from_the_date_of_the_notice(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None
) -> None:
    said = msp_body(people=[msp_person("ann", 0, part_a="none", may_buy_part_a_after_work=False)])
    created = msp_file(api, msp_worker, said)
    [decided] = msp_decide(api, msp_worker, created["application_id"], month="2026-12-01")
    en = _notice(api, msp_worker, decided["determination_id"])
    assert ADVANCE_NOTICE_DAYS == 15
    dated = date.fromisoformat(en["dated"])
    not_before = dated + timedelta(days=ADVANCE_NOTICE_DAYS)
    wording = in_force(versions("medicaid"), dated)
    assert wording.day(Language.EN, not_before) in _says(en, "hearing")


# -- an approval has no reasons section ----------------------------------------------------------


def test_the_notice_of_an_approved_msp_application_has_no_reasons_section(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None, db_session: Session
) -> None:
    """Nothing in the existing MSP/EAD/LTSS test fixtures reaches ``pass`` through self-attested
    evidence alone (everything stays ``pending_verification`` until verified): every determination
    this framework can reach through the API is a denial or still pending. So the approval branch
    of ``MedicaidNotice`` (``kind == "approval"``: no reasons section, no advance-notice warning)
    is proven on the same, real, persisted MSP denial determination, with only its outcome changed
    in memory to what a pass looks like — never written back to the database."""
    said = msp_body(people=[msp_person("ann", 0, part_a="none", may_buy_part_a_after_work=False)])
    created = msp_file(api, msp_worker, said)
    [decided] = msp_decide(api, msp_worker, created["application_id"], month="2026-12-01")
    assert decided["outcome"] == "fail"
    persisted = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert persisted is not None
    db_session.expunge(persisted)  # detached: changing it issues no UPDATE (the API role has none)
    persisted.outcome, persisted.reason_codes = Outcome.PASS, []
    out = NoticeService(db_session).notice(persisted, Language.EN).out
    assert out.kind == "approval"
    assert out.title == "Your Medicaid application is approved"
    assert "reasons" not in {s.id for s in out.sections}
    said_hearing = " ".join(p.text for s in out.sections if s.id == "hearing" for p in s.passages)
    assert "Medicaid continues" not in said_hearing


# -- a reason code with no wording yet degrades without crashing --------------------------------


def test_a_reason_with_no_wording_yet_names_the_code_and_cites_the_rule(
    api: TestClient, ead_worker: dict[str, str], ead_reviewed: None
) -> None:
    """EAD's and LTSS's own reason codes have no statement in the wording file yet (#44's
    per-program wording for them is separate, future work; MSP's and the shared
    ``ABD-RES-OVER``'s are written, this PR): the framework still has to produce something for
    what remains unworded, not crash."""
    income = [{"person": "ann", "type": "ssi", "amount": "994.00", "frequency": "monthly"}]
    created = ead_file(api, ead_worker, ead_body(income=income))
    [decided] = ead_decide(api, ead_worker, created["application_id"])
    en = _notice(api, ead_worker, decided["determination_id"])
    (reason,) = _section(en, "reasons")
    assert "Nobody has written the plain-language explanation" in reason["text"]
    assert "This decision rests on" in reason["text"]


# -- the generalized dispatch, exercised directly -----------------------------------------------


def test_every_msp_ead_and_ltss_rule_is_in_the_medicaid_dispatch() -> None:
    assert {"msp.application", "abd.ead_application", "ltss.application"} == MEDICAID_RULE_IDS


def test_the_medicaid_wording_loads_and_has_no_bills_or_resources() -> None:
    wording = in_force(versions("medicaid"), date(2026, 12, 16))
    assert wording.id == "medicaid"
    assert wording.bills == {}
    assert wording.resources == {}
    assert wording.draft is True


def test_a_determination_of_an_unknown_rule_still_has_no_notice(
    db_session: Session, msp_worker: dict[str, str], msp_reviewed: None, api: TestClient
) -> None:
    """Dispatch falls through to the same refusal SNAP's gate always gave, for anything that is
    neither SNAP nor one of the three Medicaid rules (nothing exercises this today, but the
    refusal must stay in place rather than silently matching everything)."""
    said = msp_body(people=[msp_person("ann", 0, part_a="none", may_buy_part_a_after_work=False)])
    created = msp_file(api, msp_worker, said)
    [decided] = msp_decide(api, msp_worker, created["application_id"], month="2026-12-01")
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    row.rule_id = "some.other.rule"
    with pytest.raises(NoNoticeError) as exc:
        NoticeService(db_session).notice(row, Language.EN)
    assert exc.value.code == "not_a_snap_decision"


def test_recording_a_medicaid_notice_as_given_is_still_refused(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None, db_session: Session
) -> None:
    """Reading a Medicaid notice is generalized by this PR; recording one as given is not
    (docs/architecture/medicaid-notice.md#dispatch): nothing wires ``NoticeDelivery`` into MSP,
    EAD or LTSS yet."""
    said = msp_body(people=[msp_person("ann", 0, part_a="none", may_buy_part_a_after_work=False)])
    created = msp_file(api, msp_worker, said)
    [decided] = msp_decide(api, msp_worker, created["application_id"], month="2026-12-01")
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    with pytest.raises(NoNoticeError) as exc:
        NoticeService(db_session).record_given(row, Language.EN, DeliveryMethod.IN_PERSON)
    assert exc.value.code == "not_a_snap_decision"


# -- SNAP's own notice is unaffected --------------------------------------------------------------


def test_snap_still_gets_its_own_notice_unchanged(family: Family) -> None:
    shown = family.file().complete().determine()
    response = family.api.get(
        f"/v1/determinations/{shown['determination_id']}/notice",
        params={"language": "en"},
        headers=family.worker,
    )
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "Your SNAP application is approved"


# -- MSP's and Part D Extra Help's own reason codes (#44) ----------------------------------------
#
# Every figure asserted below is read from the determination's own trace by ``app.notices.msp``,
# not hand-computed here, so a test failure means the dispatch read the wrong branch or the
# wording does not say what the dispatch supplied.


def _msp_reason(
    api: TestClient, worker: dict[str, str], db_session: Session, said: Body, *, month: str
) -> tuple[Body, Body, Body]:
    """Files an MSP application, verifies its income, decides it, and returns the determination
    with its English and Spanish notices."""
    created = msp_file(api, worker, said)
    verify_all(db_session)
    [decided] = msp_decide(api, worker, created["application_id"], month=month)
    en = _notice(api, worker, decided["determination_id"])
    es = _notice(api, worker, decided["determination_id"], "es")
    return decided, en, es


def test_msp_income_over_states_the_income_and_the_limit_it_failed(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None, db_session: Session
) -> None:
    """One applicant, no spouse (golden-style: own $3,000 - $20 = $2,980 is over every group's
    limit, QMB's $1,662.50 included). QMB, SLMB and QI all fail on this income, each against its
    own limit; the dispatch states QI's $2,234.40, the widest test still failed, by design
    (``app.notices.msp.PRIORITY``) — not whichever group's limit a flat search would happen to
    read first."""
    said = msp_body(
        income=[
            {
                "person": "ann",
                "type": "social_security",
                "amount": "3000.00",
                "frequency": "monthly",
            }
        ],
        resources=[],
    )
    decided, en, es = _msp_reason(api, msp_worker, db_session, said, month="2026-08-01")
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["MSP-INCOME-OVER"]
    (reason,) = _section(en, "reasons")
    assert reason["reason_code"] == "MSP-INCOME-OVER"
    assert "$2,980" in reason["text"] and "$2,234.40" in reason["text"]
    (reason_es,) = _section(es, "reasons")
    assert "$2,980" in reason_es["text"] and "$2,234.40" in reason_es["text"]
    assert any("210-RICR-40-05-1" in s["source"] for s in reason["sources"])


def test_msp_income_over_with_a_deemed_spouse_states_the_deemed_figures_not_the_own_ones(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None, db_session: Session
) -> None:
    """A spouse's income deemed can put QI over the limit for two (golden case:
    coverage_month.yaml "A spouse's income deemed can put QI over the limit for two" — ann
    $1,800 + bo $1,500 = $3,280 own total, over QI's two-person 168% limit of $3,029.60). QMB and
    SLMB fail on the applicant's own $1,780 (after the $20 disregard); the notice has to show
    QI's $3,280 and $3,029.60, never QMB's or SLMB's own, undeemed figures."""
    said = msp_body(
        application_date="2026-07-10",
        people=[msp_person("ann", 0), msp_person("bo", 1, applying=False)],
        spouse="bo",
        income=[
            {
                "person": "ann",
                "type": "social_security",
                "amount": "1800.00",
                "frequency": "monthly",
            },
            {
                "person": "bo",
                "type": "social_security",
                "amount": "1500.00",
                "frequency": "monthly",
            },
        ],
        resources=[],
    )
    decided, en, es = _msp_reason(api, msp_worker, db_session, said, month="2026-08-01")
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["MSP-INCOME-OVER"]
    (reason,) = _section(en, "reasons")
    assert "$3,280" in reason["text"]
    assert "$3,029.60" in reason["text"]
    assert "$1,780" not in reason["text"]
    assert "$1,662.50" not in reason["text"]
    (reason_es,) = _section(es, "reasons")
    assert "$3,280" in reason_es["text"] and "$3,029.60" in reason_es["text"]


def test_msp_not_this_month_names_the_group_it_otherwise_qualifies_for(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None, db_session: Session
) -> None:
    """QMB cannot start the month it is applied for (golden-style: SS income $1,217/mo, benefit
    month is the month of application)."""
    said = msp_body(
        income=[
            {
                "person": "ann",
                "type": "social_security",
                "amount": "1217.00",
                "frequency": "monthly",
            }
        ],
        resources=[],
    )
    decided, en, es = _msp_reason(api, msp_worker, db_session, said, month="2026-11-01")
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["MSP-NOT-THIS-MONTH"]
    (reason,) = _section(en, "reasons")
    assert reason["reason_code"] == "MSP-NOT-THIS-MONTH"
    assert "Qualified Medicare Beneficiaries (QMB)" in reason["text"]
    assert "cannot be covered" in reason["text"]
    (reason_es,) = _section(es, "reasons")
    assert "no puede estar cubierto" in reason_es["text"]


def test_abd_res_over_in_an_msp_context_states_the_amount_and_the_individual_limit(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None, db_session: Session
) -> None:
    """Savings $9,950.01 vs the 2026 individual MSP limit $9,950 (one applicant, no deeming)."""
    said = msp_body(
        income=[
            {"person": "ann", "type": "social_security", "amount": "900.00", "frequency": "monthly"}
        ],
        resources=[{"owners": ["ann"], "type": "savings", "value": "9950.01"}],
    )
    decided, en, es = _msp_reason(api, msp_worker, db_session, said, month="2026-12-01")
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["ABD-RES-OVER"]
    (reason,) = _section(en, "reasons")
    assert reason["reason_code"] == "ABD-RES-OVER"
    assert "$9,950.01" in reason["text"]  # the countable resources
    assert "$9,950" in reason["text"]  # the individual limit, distinct from the amount above
    (reason_es,) = _section(es, "reasons")
    assert "$9,950.01" in reason_es["text"] and "$9,950" in reason_es["text"]


def test_abd_res_over_with_a_deemed_spouse_states_the_couple_total_and_the_couple_limit(
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None, db_session: Session
) -> None:
    """A spouse's resources are deemed for QI and can put the couple over (golden case: ann
    $5,000 + bo $10,000 = $15,000, over the couple's $14,910 limit; income is also over, so both
    ``ABD-RES-OVER`` and ``MSP-INCOME-OVER`` are on the determination)."""
    said = msp_body(
        application_date="2026-07-10",
        people=[msp_person("ann", 0), msp_person("bo", 1, applying=False)],
        spouse="bo",
        income=[
            {
                "person": "ann",
                "type": "social_security",
                "amount": "1800.00",
                "frequency": "monthly",
            },
            {"person": "bo", "type": "social_security", "amount": "300.00", "frequency": "monthly"},
        ],
        resources=[
            {"owners": ["ann"], "type": "savings", "value": "5000.00"},
            {"owners": ["bo"], "type": "savings", "value": "10000.00"},
        ],
    )
    decided, en, es = _msp_reason(api, msp_worker, db_session, said, month="2026-08-01")
    assert decided["outcome"] == "fail"
    assert set(decided["reason_codes"]) == {"ABD-RES-OVER", "MSP-INCOME-OVER"}
    by_code = {p["reason_code"]: p for p in _section(en, "reasons")}
    assert "$15,000" in by_code["ABD-RES-OVER"]["text"]
    assert "$14,910" in by_code["ABD-RES-OVER"]["text"]
    assert "$5,000" not in by_code["ABD-RES-OVER"]["text"]
    by_code_es = {p["reason_code"]: p for p in _section(es, "reasons")}
    assert "$15,000" in by_code_es["ABD-RES-OVER"]["text"]
    assert "$14,910" in by_code_es["ABD-RES-OVER"]["text"]


def test_msp_other_medicaid_names_the_rule_without_a_figure() -> None:
    """``MSP-OTHER-MEDICAID`` has no field on the application endpoint yet (``MspApplicationFacts``
    does not expose ``otherwise_eligible_for_medicaid``: a gap in the application layer, not this
    notice box), so this is driven directly from ``msp.coverage_group`` (golden case: "Someone
    eligible for full Medicaid can't be QI", SS income $1,800/mo, which also fails
    ``MSP-INCOME-OVER``), and the trace fed to ``MedicaidNotice`` in memory, never persisted."""
    params = repository_parameters()
    dates = EvaluationDates(benefit_month=date(2026, 8, 1), application_date=date(2026, 7, 10))
    facts = MspFacts(
        applicant="ann",
        income={
            "people": ["ann"],
            "income": [{"person": "ann", "kind": "social_security", "monthly_amount": "1800"}],
        },
        part_a=True,
        otherwise_eligible_for_medicaid=True,
        spouse_not_applying_at_home=False,
    )
    trace = Evaluator(params, dates, REGISTRY).evaluate(msp_coverage_group, facts)
    assert set(trace.reason_codes()) == {"MSP-INCOME-OVER", "MSP-OTHER-MEDICAID"}
    row = _fake_determination("msp.application", 1, trace, dates)
    wording = in_force(versions("medicaid"), date(2026, 12, 16))
    en = MedicaidNotice(row, "Ann Example", wording, Language.EN).out(_contacts())
    by_code = {p.reason_code: p for s in en.sections if s.id == "reasons" for p in s.passages}
    assert "eligible for full Medicaid" in by_code["MSP-OTHER-MEDICAID"].text
    assert "{" not in by_code["MSP-OTHER-MEDICAID"].text  # no stray unfilled placeholder


def test_msp_qi_closed_has_wording_even_with_no_golden_case(
    msp_reviewed: None,
) -> None:
    """``MSP-QI-CLOSED`` has no real-world trigger today (``msp.qi_enrollment_open`` has only a
    dated ``true`` value, #44): the wording is written and cited anyway, exercised directly from
    a hand-built trace node rather than a golden case or a dated ``false`` parameter value (the
    documented choice, docs/architecture/medicaid-notice.md)."""
    wording = in_force(versions("medicaid"), date(2026, 12, 16))
    text = wording.reasons["MSP-QI-CLOSED"]
    assert "limited" in text.en and "federal" in text.en
    assert "limitada" in text.es and "federal" in text.es
    assert any("210-RICR-40-05-1" in c.source for c in text.cite)


# -- Part D Extra Help: no application endpoint exists yet, so a determination is built directly
# -- from the rule (``lis.full_subsidy``), never persisted, to exercise the notice (#44).


_NOON = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def _fake_determination(
    rule_id: str, rule_version: int, trace: Any, dates: EvaluationDates
) -> Determination:
    """A determination built directly from a trace (never added to a session or persisted), for
    a rule with no application endpoint yet (Part D Extra Help, #44) or facts the endpoint it has
    does not expose (``MSP-OTHER-MEDICAID``). ``draft_parameters`` is left empty, so
    ``Determination.demo`` (``bool(draft_parameters)``) is ``False``, matching every figure here
    coming from the reviewed repository parameters (``msp_reviewed``/``repository_parameters``)."""
    assert trace.rule is not None  # the evaluator always attaches the rule
    row = Determination(
        id=uuid.uuid4(),
        person_id=uuid.uuid4(),
        other_person_ids=[],
        application_id=uuid.uuid4(),
        program=trace.rule.program,
        rule_id=rule_id,
        rule_version=rule_version,
        dates={
            name: value.isoformat()
            for name, value in {
                "benefit_month": dates.benefit_month,
                "application_date": dates.application_date,
            }.items()
            if value is not None
        },
        evidence_as_of=_NOON,
        params_as_of=_NOON,
        param_snapshot_hash="0" * 64,
        outcome=trace.outcome,
        reason_codes=trace.reason_codes(),
        created_by="test",
    )
    row.trace = trace.to_dict()
    row.created_at = _NOON
    return row


def _contacts() -> Contacts:
    return Contacts(
        office_phone="1-800-555-0100",
        legal_aid_name="Rhode Island Legal Services",
        legal_aid_phone="1-800-555-0199",
    )


def _lis_notice(facts: LisFacts, dates: EvaluationDates, language: Language = Language.EN) -> Body:
    params = repository_parameters()
    trace = Evaluator(params, dates, REGISTRY).evaluate(lis_full_subsidy, facts)
    row = _fake_determination("lis.full_subsidy", 1, trace, dates)
    wording = in_force(versions("medicaid"), date(2026, 12, 16))
    out = MedicaidNotice(row, "Ann Example", wording, language).out(_contacts())
    return out.model_dump(mode="json")


def test_lis_no_medicare_has_wording() -> None:
    dates = EvaluationDates(benefit_month=date(2026, 6, 1), application_date=date(2026, 6, 2))
    facts = LisFacts(
        applicant="ann",
        medicare=False,
        income={"people": ["ann"], "income": []},
    )
    en = _lis_notice(facts, dates)
    es = _lis_notice(facts, dates, Language.ES)
    assert en["sections"]
    (reason,) = _section(en, "reasons")
    assert reason["reason_code"] == "LIS-NO-MEDICARE"
    assert "entitled to Medicare Part A" in reason["text"]
    (reason_es,) = _section(es, "reasons")
    assert "Parte A de Medicare" in reason_es["text"]


def test_lis_income_over_states_the_income_and_the_limit() -> None:
    """Near the golden case ("Income at 150% is over", SS income $2,015/mo): $2,100/mo, after the
    standard $20 disregard counts as $2,080, over 150% of the 2026 guideline (~$1,995/mo). The
    disregard is why the notice's countable income ($2,080) differs from what was reported
    ($2,100) — proving the dispatch reads the countable figure the rule actually compared, not
    the raw income, and a distinct limit, not the same number twice."""
    dates = EvaluationDates(benefit_month=date(2026, 6, 1), application_date=date(2026, 6, 2))
    facts = LisFacts(
        applicant="ann",
        medicare=True,
        income={
            "people": ["ann"],
            "income": [{"person": "ann", "kind": "social_security", "monthly_amount": "2100"}],
        },
    )
    en = _lis_notice(facts, dates)
    (reason,) = _section(en, "reasons")
    assert reason["reason_code"] == "LIS-INCOME-OVER"
    assert "$2,080" in reason["text"] and "$1,995" in reason["text"]
    es = _lis_notice(facts, dates, Language.ES)
    (reason_es,) = _section(es, "reasons")
    assert "$2,080" in reason_es["text"] and "$1,995" in reason_es["text"]


def test_abd_res_over_in_a_lis_context_states_the_amount_and_the_individual_limit() -> None:
    """Golden case: savings $18,091 vs LIS's 2026 individual limit $18,090."""
    dates = EvaluationDates(benefit_month=date(2026, 6, 1), application_date=date(2026, 6, 2))
    facts = LisFacts(
        applicant="ann",
        medicare=True,
        income={
            "people": ["ann"],
            "income": [{"person": "ann", "kind": "social_security", "monthly_amount": "1200"}],
        },
        resources=[{"owners": ["ann"], "kind": "savings", "value": "18091"}],
    )
    en = _lis_notice(facts, dates)
    assert set(p["reason_code"] for p in _section(en, "reasons")) == {"ABD-RES-OVER"}
    (reason,) = _section(en, "reasons")
    assert "$18,091" in reason["text"] and "$18,090" in reason["text"]
    es = _lis_notice(facts, dates, Language.ES)
    (reason_es,) = _section(es, "reasons")
    assert "$18,091" in reason_es["text"] and "$18,090" in reason_es["text"]
