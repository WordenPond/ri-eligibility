"""The shared Medicaid fair-hearing and advance-notice framework (#44):
docs/architecture/medicaid-notice.md. One worked, denied example for each program decided by the
generic ``Determination`` model besides SNAP: MSP, EAD and LTSS. The generalized dispatch in
``NoticeService`` is also exercised directly, and SNAP's own notice is checked unchanged.
"""

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.determinations import Determination
from app.models.notices import DeliveryMethod
from app.notices import Language, in_force, versions
from app.notices.medicaid import ADVANCE_NOTICE_DAYS
from app.rules import Outcome
from app.services.notices import MEDICAID_RULE_IDS, NoNoticeError, NoticeService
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
    assert "MSP-NO-MEDICARE" in reason["text"]
    assert any("210-RICR-40-05-1" in s["source"] for s in reason["sources"])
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
    api: TestClient, msp_worker: dict[str, str], msp_reviewed: None
) -> None:
    """Every MSP, EAD and LTSS reason code has no statement in the wording file yet (#44's
    per-program wording is future work): the framework still has to produce something, not
    crash."""
    said = msp_body(people=[msp_person("ann", 0, part_a="none", may_buy_part_a_after_work=False)])
    created = msp_file(api, msp_worker, said)
    [decided] = msp_decide(api, msp_worker, created["application_id"], month="2026-12-01")
    en = _notice(api, msp_worker, decided["determination_id"])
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
