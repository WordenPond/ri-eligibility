"""The notice of a SNAP decision through the API (#114): that it goes by what was decided and
never changes, whose names are in it, who may read it, and when there is none. What a notice says
is tested in test_notices.py.
"""

import json
import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.audit import Outcome as AuditOutcome
from app.core.config import get_settings
from app.models.audit import AuditEvent
from app.models.person import NameUse, PersonName
from app.params import ParameterValue
from app.rules import EvaluationDates
from app.rules.programs.snap.eligibility import SnapEligibilityFacts, snap_eligibility
from app.services.determinations import DeterminationService
from app.services.parameters import load_parameters
from app.services.person import NameIn
from tests.auth_helpers import bearer
from tests.db_helpers import DemoMode
from tests.figures import as_draft, draft_figures, reviewed_figures
from tests.test_determinations import _determine, _limit, _registry
from tests.test_snap_determinations import (
    DOUBTED,
    FILED,
    PROVED,
    Body,
    Family,
    Mint,
    _bill,
    family,
    registered,
    reviewed,
    without_ids,
)
from tests.test_snap_eligibility import _case, _person

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

ONLY_IN_NOTICES = ("snap.hearing.days", "snap.reporting.days", "snap.certification.deadlines")


def _url(shown: Body) -> str:
    return f"/v1/determinations/{shown['determination_id']}/notice"


def _notice(family: Family, shown: Body, language: str = "en") -> Body:
    response = family.api.get(_url(shown), params={"language": language}, headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _why_none(family: Family, shown: Body) -> str:
    """The reason that a determination has no notice, the same in both languages."""
    responses = [
        family.api.get(_url(shown), params={"language": language}, headers=family.worker)
        for language in ("en", "es")
    ]
    assert [r.status_code for r in responses] == [409, 409], responses[0].text
    (problem,) = responses[0].json()["detail"]
    assert responses[1].json() == responses[0].json()
    assert set(problem) == {"type", "loc", "msg"}
    assert problem["loc"] == ["path", "determination_id"]
    return str(problem["type"])


def _section(notice: Body, id: str) -> list[Body]:
    return next(s["passages"] for s in notice["sections"] if s["id"] == id)


def _says(notice: Body, id: str) -> str:
    return " ".join(p["text"] for p in _section(notice, id))


def _values(passage: Body) -> list[str]:
    return [line["value"] for line in passage["lines"]]


def _earns(family: Family, amount: str) -> None:
    """A worker corrects what Ana earns a month."""
    (wages,) = family.money.income.as_of(FILED)
    family.money.income.correct(wages.fact_id, PROVED, amount=Decimal(amount))
    family.session.commit()


def _name(family: Family, ref: str) -> PersonName:
    (name,) = family.people.names.as_of(FILED, person_id=family.ids[ref], name_use=NameUse.LEGAL)
    return name


# -- what was decided ----------------------------------------------------------------------------


def test_the_notice_of_an_approval(family: Family) -> None:
    """The figures are those worked out by hand in test_an_eligible_household."""
    shown = family.file().complete().determine()
    en, es = _notice(family, shown), _notice(family, shown, "es")
    names = [f"{p['given_name']} {p['family_name']}" for p in family.home["people"]]
    decided = datetime.fromisoformat(shown["created_at"]).astimezone(ZoneInfo("America/New_York"))
    for notice, language in ((en, "en"), (es, "es")):
        assert notice["determination_id"] == shown["determination_id"]
        assert notice["application_id"] == family.application
        assert (notice["kind"], notice["language"]) == ("approval", language)
        assert notice["wording_version"] == 1
        assert (notice["dated"], notice["addressee"]) == (decided.date().isoformat(), names[0])
        assert len(notice["disclaimers"]) == 1 + notice["draft"]  # until the words are reviewed
        assert _section(notice, "people")[0]["items"] == names
        assert _values(_section(notice, "benefits")[0]) == ["$601", "$668"]
        minus = "\N{MINUS SIGN}"
        assert _values(_section(notice, "calculation")[0]) == [
            *("4", "$3,100"),
            *(f"{minus}$620", f"{minus}$229", f"{minus}$300", f"{minus}$769"),
            *("$1,182", "$1,023", f"{minus}$355", "$668"),
        ]
    assert en["title"] == "Your SNAP application is approved"
    assert es["title"] == "Su solicitud de SNAP fue aprobada"
    assert "You applied on November 4, 2026." in _says(en, "decision")
    assert "Usted la presentó el 4 de noviembre de 2026." in _says(es, "decision")
    last_day = decided.date() + timedelta(days=90)
    assert f"Ask for one by {last_day:%B} {last_day.day}, {last_day.year}," in _says(en, "hearing")


def test_the_notice_of_a_denial(family: Family) -> None:
    family.file().complete()
    _earns(family, "9000.00")
    denied = family.determine()
    notice = _notice(family, denied)
    assert (notice["kind"], notice["title"]) == ("denial", "Your SNAP application is denied")
    reasons = _section(notice, "reasons")
    # And over 200%, where the TANF-funded service every household has can't help (C19).
    assert [p["reason_code"] for p in reasons] == ["SNAP-GROSS-OVER", "SNAP-NET-OVER", None]
    assert "a service paid for with TANF money" in reasons[-1]["text"]
    assert "$9,000" in reasons[0]["text"] and "$3,575" in reasons[0]["text"]
    assert all(p["sources"] for p in reasons)

    # The worker finds that the amount was wrong. Nothing was approved before, so this is the
    # approval of the application.
    _earns(family, "3100.00")
    assert _notice(family, family.determine())["kind"] == "approval"
    assert _notice(family, denied) == notice


# -- it never changes ----------------------------------------------------------------------------


def test_a_notice_stays_what_it_was(family: Family, owner_session: Session) -> None:
    first = family.file().complete().determine()
    at_first = [_notice(family, first, language) for language in ("en", "es")]
    old = _name(family, "ben")
    old_name = f"{old.given_name} {old.family_name}"

    # A name and a policy figure turn out to have been wrong.
    family.people.names.correct(old.fact_id, PROVED, middle_name="Q", suffix="Jr.")
    family.session.commit()
    longer = [
        replace(v, value=v.value | {"request_within": Decimal(120)})  # type: ignore[operator]
        if v.parameter_id == "snap.hearing.days"
        else v
        for v in reviewed_figures()
    ]
    load_parameters(owner_session, longer)
    owner_session.commit()
    again = family.determine()
    assert again["values"] == first["values"]
    now = _notice(family, again)
    new_name = f"{old.given_name} Q {old.family_name} Jr."
    assert new_name in _section(now, "people")[0]["items"]
    assert "which is 120 days after the date of this notice" in _says(now, "hearing")

    # What the first decision was made from is still what its notice is written from.
    assert old_name in _section(at_first[0], "people")[0]["items"]
    assert "which is 90 days after" in _says(at_first[0], "hearing")
    _earns(family, "2600.00")
    family.determine()
    assert [_notice(family, first, language) for language in ("en", "es")] == at_first
    assert _notice(family, again) == now


def test_people_are_called_by_their_legal_name_on_the_day_of_the_decision(family: Family) -> None:
    family.file().complete()
    ben, kim = _name(family, "ben"), _name(family, "kim")
    married, adopted = FILED + timedelta(days=5), date.today() + timedelta(days=400)
    family.people.names.change(ben.lineage_id, married, PROVED, family_name="Newname")
    family.people.names.change(kim.lineage_id, adopted, PROVED, family_name="Later")
    preferred = NameIn("Nickname", kim.family_name, name_use=NameUse.PREFERRED)
    family.people.add_name(family.ids["kim"], PROVED, FILED, preferred)
    family.session.commit()
    (members, *_) = _section(_notice(family, family.determine()), "people")
    assert members["items"][1:3] == [
        f"{ben.given_name} Newname",
        f"{kim.given_name} {kim.family_name}",
    ]


# -- when there is none --------------------------------------------------------------------------


def _day(on: date) -> str:
    return f"{on:%B} {on.day}, {on.year}"


def test_an_application_not_decided_yet_is_told_what_is_missing_and_by_when(
    family: Family,
) -> None:
    """Answers first, and then proof: each by a day 15 days after the notice, with an offer of
    help and the day from which the application can be denied (#159)."""
    unknown = family.file().determine()
    assert unknown["outcome"] == "unknown"
    notice = _notice(family, unknown)
    assert (notice["kind"], notice["title"]) == (
        "pending",
        "Your SNAP application is not decided yet",
    )
    assert [s["id"] for s in notice["sections"]] == ["decision", "missing", "hearing", "help"]
    missing = _section(notice, "missing")
    asked, *_, due, help, denial = missing
    assert asked["text"] == "Please answer these questions:" and asked["items"]
    dated = date.fromisoformat(notice["dated"])
    assert _day(dated + timedelta(days=15)) in due["text"] and "15 days" in due["text"]
    assert "help you get it" in help["text"]
    deny_on = max(FILED + timedelta(days=60), dated + timedelta(days=15))
    assert _day(deny_on) in denial["text"]
    spanish = _notice(family, unknown, "es")
    assert [s["id"] for s in spanish["sections"]] == [s["id"] for s in notice["sections"]]

    waiting = family.complete("wages", "savings").determine()
    assert waiting["outcome"] == "pending_verification"
    proof, examples, *_ = _section(_notice(family, waiting), "missing")
    assert proof["text"] == "Please give us proof of these things:" and proof["items"]
    assert "pay stubs" in examples["text"]


def test_there_is_none_for_a_later_decision_that_waits_after_an_approval(family: Family) -> None:
    """Then the application was decided. What a change waits for is not a pending application."""
    family.file().complete().determine()
    (wages,) = family.money.income.as_of(FILED)
    family.money.income.correct(wages.fact_id, DOUBTED, amount=Decimal("2600.00"))
    family.session.commit()
    waiting = family.determine()
    assert waiting["outcome"] in ("unknown", "pending_verification")
    assert _why_none(family, waiting) == "not_decided"


def test_the_same_decision_again_needs_no_other_notice(family: Family) -> None:
    family.file().complete().determine()
    assert _notice(family, family.determine())["kind"] == "approval"
    _earns(family, "2600.00")
    assert _notice(family, family.determine())["kind"] == "change"
    assert _why_none(family, family.determine()) == "same_as_before"


def test_only_the_decision_on_an_application_for_snap_has_one(
    family: Family, owner_session: Session
) -> None:
    applicant = family.file().complete().ids["ana"]
    load_parameters(owner_session, [*reviewed_figures(), _limit("1000")])
    owner_session.commit()
    toy = DeterminationService(family.session, _registry())
    other = _determine(toy, applicant, application=uuid.UUID(family.application))

    # The SNAP rules, tried out on someone's facts without an application.
    family.session.commit()
    ana = str(applicant)
    facts = SnapEligibilityFacts.model_validate(_case(_person(ana), applicant=ana))
    tried = DeterminationService(family.session).determine(
        snap_eligibility,
        facts,
        person_id=applicant,
        dates=EvaluationDates(application_date=FILED, benefit_month=FILED.replace(day=1)),
        evidence_as_of=datetime.now(ZoneInfo("UTC")),
    )
    family.session.commit()
    assert (other.outcome, tried.outcome) == ("pass", "pass")
    for row in (other, tried):
        assert _why_none(family, {"determination_id": row.id}) == "not_a_snap_decision"


def test_everyone_on_it_needs_a_name(family: Family) -> None:
    """One recorded after the decision does not name people in the notice of it."""
    family.file().complete()
    leo = _name(family, "leo")
    family.people.names.retract(leo.fact_id)
    family.session.commit()
    nameless = family.determine()
    assert _why_none(family, nameless) == "name_missing"
    name = NameIn(leo.given_name, leo.family_name)
    family.people.add_name(family.ids["leo"], PROVED, FILED, name)
    family.session.commit()
    assert _why_none(family, nameless) == "name_missing"
    assert _notice(family, family.determine())["kind"] == "approval"


@pytest.mark.parametrize("figure", ONLY_IN_NOTICES)
def test_the_figures_in_it_must_have_been_reviewed_when_it_was_decided(
    family: Family, owner_session: Session, figure: str
) -> None:
    """The rules do not use these, so the application can be decided without them."""
    drafts = [as_draft(v) if v.parameter_id == figure else v for v in reviewed_figures()]
    without = [v for v in reviewed_figures() if v.parameter_id != figure]
    family.file().complete()
    decided = []
    for values in (drafts, without, reviewed_figures()):
        load_parameters(owner_session, values)
        owner_session.commit()
        decided.append(family.determine())
    draft, missing, complete = decided
    assert _why_none(family, draft) == "parameters_not_reviewed"
    assert _why_none(family, missing) == "parameters_missing"
    assert _notice(family, complete)["kind"] == "approval"


# -- in DEMO MODE ---------------------------------------------------------------------------------

DEMO = {"en": "DEMO MODE. This is not a real decision.", "es": "MODO DEMO. Esta no es una"}


def _load(owner_session: Session, values: list[ParameterValue]) -> None:
    load_parameters(owner_session, values)
    owner_session.commit()


def test_the_notice_of_a_decision_made_in_demo_mode_starts_by_saying_so(
    family: Family, owner_session: Session, demo_mode: DemoMode
) -> None:
    _load(owner_session, draft_figures())
    family.file().complete()
    approved = family.determine()
    _earns(family, "9000.00")
    denied = family.determine()
    _earns(family, "3100.00")
    for language, text in DEMO.items():
        notice = _notice(family, approved, language)
        assert (notice["demo"], len(notice["disclaimers"])) == (True, 2 + notice["draft"])
        assert notice["disclaimers"][0].startswith(text)
    assert _notice(family, denied)["kind"] == "termination"  # as for real decisions


def test_a_system_that_decides_for_real_gives_no_notice_of_a_demo(
    family: Family, owner_session: Session, demo_mode: DemoMode
) -> None:
    """Not even when the only draft is a figure that the notice doesn't use, nor once somebody has
    reviewed it."""
    one = "snap.work.registration"
    _load(owner_session, [as_draft(v) if v.parameter_id == one else v for v in reviewed_figures()])
    family.file().complete()
    decided = family.determine()
    assert decided["draft_parameters"] == [one]
    assert _notice(family, decided)["demo"] is True
    _load(owner_session, reviewed_figures())
    demo_mode(False)
    assert _why_none(family, decided) == "parameters_not_reviewed"


@pytest.mark.parametrize("figure", ONLY_IN_NOTICES)
def test_a_figure_that_only_the_notice_uses_makes_it_a_demo_too(
    family: Family, owner_session: Session, demo_mode: DemoMode, figure: str
) -> None:
    family.file().complete()
    _load(
        owner_session,
        [as_draft(v) if v.parameter_id == figure else v for v in reviewed_figures()],
    )
    decided = family.determine()
    assert decided["demo"] is False
    notice = _notice(family, decided)
    assert notice["demo"] is True
    assert notice["disclaimers"][0].startswith(DEMO["en"])


def test_a_decision_made_in_demo_mode_was_never_an_approval(
    family: Family, owner_session: Session, demo_mode: DemoMode
) -> None:
    """So a later real one with other benefits changes nothing that the household was told."""
    _load(owner_session, draft_figures())
    family.file().complete()
    demo = family.determine()
    _load(owner_session, reviewed_figures())
    _earns(family, "2600.00")
    real = family.determine()
    assert real["values"]["monthly_allotment"] != demo["values"]["monthly_allotment"]
    notice = _notice(family, real)
    assert (notice["kind"], notice["demo"]) == ("approval", False)
    assert len(notice["disclaimers"]) == 1 + notice["draft"]

    # And a demo is not a change to what was approved for real.
    _load(owner_session, draft_figures())
    _earns(family, "2000.00")
    again = family.determine()
    _load(owner_session, reviewed_figures())
    _earns(family, "1500.00")
    assert _notice(family, family.determine())["kind"] == "change"
    assert _notice(family, again)["kind"] == "change"  # compared with the first demo


# -- who may read it -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role", ["applicant", "authorized_representative", "assister", "auditor", "policy_admin"]
)
def test_only_staff_who_decide_cases_may_read_one(family: Family, mint: Mint, role: str) -> None:
    url = _url(family.file().complete().determine())
    other = bearer(mint(sub="other-0001", roles=(role,)))
    assert family.api.get(url, params={"language": "en"}, headers=other).status_code == 403
    assert family.api.get(url, params={"language": "en"}).status_code == 401
    (refused,) = family.session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "other-0001")
    ).all()
    assert (refused.outcome, refused.fields) == (
        AuditOutcome.DENIED,
        ["GET /v1/determinations/{determination_id}/notice", "determination:read"],
    )


def test_reading_one_is_audited_without_what_it_says(
    family: Family, mint: Mint, capsys: pytest.CaptureFixture[str]
) -> None:
    shown = family.file().complete().determine()
    reader = bearer(mint(sub="supervisor-0001", roles=("supervisor",)))
    capsys.readouterr()
    response = family.api.get(_url(shown), params={"language": "es"}, headers=reader)
    assert response.status_code == 200
    logged = capsys.readouterr()
    events = family.session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "supervisor-0001").order_by(AuditEvent.seq)
    ).all()
    everyone = set(family.ids.values())
    assert {e.action for e in events} == {AuditAction.READ}
    assert {p for e in events for p in e.subject_person_ids} == everyone
    decision, *names = events
    assert decision.resource_type == "determination"
    assert decision.resource_ids == [uuid.UUID(shown["determination_id"])]
    assert set(decision.subject_person_ids) == everyone
    assert {e.resource_type for e in names} == {"person_name"}
    read = {i for e in names for i in e.resource_ids}
    assert read == {_name(family, ref).id for ref in family.ids}
    fields = {"given_name", "middle_name", "family_name", "suffix"}
    assert {f for e in names for f in e.fields or []} == fields

    # Neither the log nor the audit trail repeats a name or a figure. A hash or a sequence number
    # can have its digits by chance.
    columns = set(AuditEvent.__table__.columns.keys()) - {"seq", "hash", "prev_hash"}
    recorded = json.dumps([[str(getattr(e, c)) for c in sorted(columns)] for e in events])
    written = without_ids(logged.out + logged.err + recorded)
    people = family.home["people"]
    for private in (*(p["given_name"] for p in people), people[0]["family_name"], "3100", "668"):
        assert private not in written, private


def test_it_is_not_given_when_the_disclosure_cannot_be_recorded(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = family.file().complete().determine()

    def refuse(*_: Any, **__: Any) -> None:
        raise RuntimeError("audit log unavailable")

    monkeypatch.setattr("app.services.audit.AuditLog.record_disclosure", refuse)
    with pytest.raises(RuntimeError, match="audit log unavailable"):
        _notice(family, shown)


def test_what_is_asked_for_must_exist(family: Family) -> None:
    missing = {"determination_id": uuid.uuid4()}
    response = family.api.get(_url(missing), params={"language": "en"}, headers=family.worker)
    assert (response.status_code, response.json()) == (404, {"detail": "determination not found"})
    for params in ({}, {"language": "pt"}, {"language": "EN"}):
        response = family.api.get(_url(missing), params=params, headers=family.worker)
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["query", "language"]


def test_whom_to_call_is_as_it_is_set_up_now(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = family.file().complete().determine()
    before = _notice(family, shown)
    assert before["contacts"] == [
        {"label": "SNAP office", "name": None, "phone": "401-555-0100"},
        {
            "label": "Free legal help",
            "name": "Example Legal Aid (fictional)",
            "phone": "401-555-0101",
        },
    ]
    moved = get_settings().model_copy(
        update={
            "notice_office_phone": "401-555-0198",
            "notice_legal_aid_name": "Another Legal Aid (fictional)",
            "notice_legal_aid_phone": "401-555-0199",
        }
    )
    monkeypatch.setattr("app.services.notices.get_settings", lambda: moved)
    after = _notice(family, shown)
    contacts = [(c["name"], c["phone"]) for c in after.pop("contacts")]
    assert contacts == [
        (None, "401-555-0198"),
        ("Another Legal Aid (fictional)", "401-555-0199"),
    ]
    assert after == {k: v for k, v in before.items() if k != "contacts"}


def test_a_bill_that_makes_no_difference_is_named(family: Family) -> None:
    """Child support of $1 makes net income 1,181 instead of 1,182. 30% of either is 355 when it
    is rounded up, so nobody has to wait for proof (#144)."""
    bills = [*family.body()["expenses"], _bill("child_support_paid", "1.00")]
    family.file(expenses=bills)
    family.complete("wages", "savings", "rent", "dependent_care", "heating_cooling")
    shown = family.determine()
    assert (shown["outcome"], shown["facts_to_verify"]) == ("pass", [])
    assert Decimal(shown["values"]["monthly_allotment"]) == 668
    assert family.needed(shown, "facts_without_effect") == {("expense", "ana")}
    assert "facts_without_effect" not in shown["values"]
    first, _ = _section(_notice(family, shown), "proof")
    (named,) = first["items"]
    assert named.endswith("($1)")
