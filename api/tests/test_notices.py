"""The wording of notices, and SNAP notices written from a determination (#114). The endpoint is
tested in test_snap_notice_api.py. Whole notices to read are in fixtures/notices/.
"""

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.golden import GoldenCase, load_cases
from app.models.determinations import Determination
from app.models.financial import ExpenseType, ResourceType
from app.notices import Language, Text, Wording, WordingError, in_force, versions
from app.notices.snap import KINDS, Change, SnapNotice
from app.notices.snap_expiration import SnapExpirationNotice
from app.notices.snap_missed_interview import SnapMissedInterviewNotice
from app.notices.snap_nac import SnapNacNotice
from app.notices.snap_reminder import SnapReminderNotice
from app.notices.snap_restoration import SnapRestorationNotice
from app.params import Provenance
from app.rules import REGISTRY, Outcome, Program, load_rules
from app.rules.programs.snap.eligibility import snap_eligibility
from app.rules.programs.snap.facts import FACTS
from app.schemas.notice import NoticeOut, PassageOut, SectionOut
from app.services.determinations import conclusions
from tests.notice_samples import (
    CHANGES,
    CONTACTS,
    EXPIRATIONS,
    MEDICAID_CHANGES,
    MEDICAID_SAMPLES,
    MISSED_INTERVIEWS,
    NAC_CONTACTS,
    NAC_MATCHES,
    NO_WORK_EXEMPTION,
    PARAMS,
    REMINDERS,
    RESTORATION_CONTACTS,
    RESTORATIONS,
    SAMPLES,
    WORDING,
    YEAR_END,
    bill,
    decided,
    notice,
    parent_without_work,
    path,
    recertified_on,
    written,
)
from tests.test_snap_eligibility import (
    VERIFIED,
    Raw,
    _case,
    _income,
    _owned,
    _person,
    _relation,
    _with_little,
    applications,
    applied_on,
)

EN, ES = Language.EN, Language.ES
# The time limit for adults who do not work never applies to them, and they are not disabled.
ANA = _person("ana", work={"unfit": True} | VERIFIED, benefits=[{"benefit": "none"} | VERIFIED])
CHILDREN = [_person(i, birth_date="2018-01-01", enrollment=None) for i in ("kim", "leo")]
WITH_CHILDREN = {"relationships": [_relation("parent", "ana", c["id"]) for c in CHILDREN]}
NO_HELP = {"energy_assistance": {"received": False} | VERIFIED}
# Every household has the TANF-funded service (C19), which lifts the limits of 130%, of net income
# and of resources unless the household is barred. Zed, disqualified for an intentional program
# violation, bars it (RICR 1.4(G)(1)(a)), and takes no part.
ZED = _person(
    "zed", disqualifications=["intentional_program_violation"], disqualification_record=VERIFIED
)
SERVICE_LIMIT = "Your household was authorized a service paid for with TANF money."


def _service(authorized: bool | None) -> Raw:
    return {"circumstances": {"farmworker": False, "tanf_funded_service": authorized}}


def _section(out: NoticeOut, id: str) -> SectionOut:
    return next(s for s in out.sections if s.id == id)


def _passages(out: NoticeOut) -> Iterator[PassageOut]:
    return (p for s in out.sections for p in s.passages)


def _texts(out: NoticeOut) -> list[str]:
    """Everything a notice says."""
    said = [out.title, *out.disclaimers, *(s.heading for s in out.sections)]
    for p in _passages(out):
        said += [p.text, *p.items, *(line.label for line in p.lines)]
    return said + [c.label for c in out.contacts]


def _says(out: NoticeOut, id: str) -> str:
    return " ".join(p.text for p in _section(out, id).passages)


def _lines(out: NoticeOut, id: str) -> list[tuple[str, str]]:
    return [(line.label, line.value) for p in _section(out, id).passages for line in p.lines]


def _noon(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 17, tzinfo=UTC)


def _approved(*people: Raw, applied: date = date(2026, 11, 2), **kw: Any) -> NoticeOut:
    at = kw.pop("at", _noon(applied))
    row = decided(_case(*(people or [ANA]), **NO_HELP | kw), applied, at)
    assert row.outcome is Outcome.PASS
    return notice(row, EN)


def _denied(*people: Raw, applied: date = date(2026, 12, 1), **kw: Any) -> NoticeOut:
    row = decided(_case(*(people or [ANA]), **NO_HELP | kw), applied, _noon(applied))
    assert row.outcome is Outcome.FAIL
    return notice(row, EN)


# -- the wording ---------------------------------------------------------------------------


@pytest.mark.parametrize("wording", WORDING, ids=lambda w: f"v{w.version}")
def test_every_reason_fact_bill_and_resource_is_worded_in_both_languages(wording: Wording) -> None:
    load_rules()
    codes = {c for r in REGISTRY.all() if r.program is Program.SNAP for c in r.reasons}
    assert len(codes) == 21
    assert set(wording.reasons) == codes
    assert set(wording.facts) == set(FACTS)
    assert set(wording.bills) == set(ExpenseType)
    assert set(wording.resources) == set(ResourceType)
    groups = (wording.texts, wording.reasons, wording.facts, wording.bills, wording.resources)
    for key, text in [item for group in groups for item in group.items()]:
        words = [re.sub(r"\{\w+\}", "", getattr(text, language)) for language in Language]
        # A text that is only details and punctuation is the same everywhere; no other is.
        if any(re.search(r"\w", w) for w in words):
            assert words[0] != words[1], key


@pytest.mark.parametrize("wording", WORDING, ids=lambda w: f"v{w.version}")
def test_every_reason_says_what_it_rests_on(wording: Wording) -> None:
    for code, text in wording.reasons.items():
        assert [c.source for c in text.cite if "RICR" in c.source], code
        assert [c.source for c in text.cite if " CFR " in c.source], code


def test_sources_link_to_where_they_are_published() -> None:
    cite = ["7 CFR 273.10(g)(1), 273.15(f)", "218-RICR-20-00-1 section 1.3.6(B)"]
    text = Text(en="a", es="b", cite=cite)  # type: ignore[arg-type]
    assert [(c.source, str(c.url)) for c in text.cite] == [
        (cite[0], "https://www.ecfr.gov/current/title-7/section-273.10"),
        (cite[1], "https://rules.sos.ri.gov/regulations/part/218-20-00-1"),
    ]
    with pytest.raises(ValueError, match="no link is known for the source 'my notes'"):
        Text(en="a", es="b", cite=["my notes"])  # type: ignore[list-item]


def test_the_languages_have_to_fill_in_the_same_details() -> None:
    text = Text(en="{name} gets {amount}", es="{amount} para {name}")
    assert text.details == {"name", "amount"}
    assert text.say(ES, name="Ana", amount="$5") == "$5 para Ana"
    for es in ("{name}", "{name} {amount} {date}"):
        with pytest.raises(ValueError, match="do not fill in the same details"):
            Text(en="{name} gets {amount}", es=es)


HEAD = "id: snap\nversion: 1\neffective: 2026-10-25\nprovenance: llm-draft\n"
MONTHS = (
    "months: {en: [a, b, c, d, e, f, g, h, i, j, k, l], es: [a, b, c, d, e, f, g, h, i, j, k, l]}\n"
)
REST = "texts: {}\nreasons: {}\nfacts: {}\nbills: {}\nresources: {}\n"


def _folder(root: Path, **files: str) -> Path:
    (root / "snap").mkdir()
    for name, content in files.items():
        (root / "snap" / f"{name}.yaml").write_text(content)
    return root


def test_the_version_in_force_on_the_day_is_used(tmp_path: Path) -> None:
    later = HEAD.replace("version: 1", "version: 2").replace("2026-10-25", "2027-04-01")
    reviewed = later.replace("llm-draft", "reviewed\napproved_by: A reviewer")
    root = _folder(tmp_path, v1=HEAD + MONTHS + REST, v2=reviewed + MONTHS + REST)
    found = versions("snap", root)
    assert [(w.version, w.draft) for w in found] == [(1, True), (2, False)]
    for day, version in (
        (date(2026, 10, 25), 1),
        (date(2027, 3, 31), 1),
        (date(2027, 4, 1), 2),
    ):
        assert in_force(found, day).version == version
    with pytest.raises(WordingError, match="no wording for 2026-10-24"):
        in_force(found, date(2026, 10, 24))


@pytest.mark.parametrize(
    ("files", "problem"),
    [
        ({}, "snap: there is no wording"),
        ({"v1": "id: ["}, r"snap/v1.yaml: not valid YAML \(ParserError\)"),
        ({"v1": HEAD + REST}, "snap/v1.yaml: months: Field required"),
        (
            {"v1": HEAD + MONTHS.replace(", l], es", "], es") + REST},
            "months.en: List should have at least 12 items",
        ),
        (
            {"v1": HEAD + MONTHS.replace(", l], es", ", l, m], es") + REST},
            "months.en: List should have at most 12 items",
        ),
        (
            {"v1": HEAD + re.sub(r", es: \[.*\]", "", MONTHS) + REST},
            "v1.yaml: file: .*name the months in every language",
        ),
        (
            {"v1": HEAD + MONTHS + REST.replace("texts: {}", "texts: {a: {en: one}}")},
            "texts.a.es: Field required",
        ),
        (
            {"v1": HEAD + MONTHS + REST.replace("bills: {}", "bills: {toys: {en: a, es: b}}")},
            "bills.toys",
        ),
        (
            {"v1": HEAD.replace("llm-draft", "reviewed") + MONTHS + REST},
            "approved_by names who reviewed the wording",
        ),
        (
            {"v1": HEAD + "approved_by: Me\n" + MONTHS + REST},
            "approved_by names who reviewed the wording",
        ),
        ({"v2": HEAD + MONTHS + REST}, "snap/v2.yaml: is version 1 of snap"),
        ({"v1": HEAD.replace("id: snap", "id: magi") + MONTHS + REST}, "is version 1 of magi"),
        (
            {
                "v1": HEAD + MONTHS + REST,
                "v2": HEAD.replace("version: 1", "version: 2") + MONTHS + REST,
            },
            "snap: each version must take effect after the one before it",
        ),
    ],
)
def test_a_wording_that_is_not_complete_is_refused(
    tmp_path: Path, files: dict[str, str], problem: str
) -> None:
    with pytest.raises(WordingError, match=problem):
        versions("snap", _folder(tmp_path, **files))


# -- whole notices ---------------------------------------------------------------------------


def _as_draft(wording: Wording) -> Wording:
    """Whatever the review state in the file, so that no test breaks once it has been reviewed."""
    return wording.model_copy(update={"provenance": Provenance.LLM_DRAFT, "approved_by": None})


@pytest.mark.parametrize("language", Language)
@pytest.mark.parametrize(
    "sample",
    [*SAMPLES, *CHANGES, *RESTORATIONS, *MEDICAID_SAMPLES, *MEDICAID_CHANGES, *NAC_MATCHES],
)
def test_the_samples_read_exactly_as_reviewed(sample: str, language: Language) -> None:
    """After a change made on purpose: ``python -m tests.notice_samples``."""
    assert written(sample, language) == path(sample, language).read_text()


def test_every_text_is_used_in_a_sample() -> None:
    """Nothing in the file is left over, and a reviewer sees nearly all of it in the samples. The
    rest is tested further down."""

    class Used(dict[str, Text]):
        keys_read: set[str]

        def __getitem__(self, key: str) -> Text:
            self.keys_read.add(key)
            return super().__getitem__(key)

    wording = WORDING[-1]
    texts, reasons = Used(wording.texts), Used(wording.reasons)
    texts.keys_read, reasons.keys_read = set(), set()
    recording = _as_draft(wording).model_copy(update={"texts": texts, "reasons": reasons})
    unchanged = [(make(), None) for make in SAMPLES.values()]
    for row, change in (*unchanged, *(make() for make in CHANGES.values())):
        names = dict.fromkeys((p["id"] for p in row.input_snapshot["people"]), "A")
        SnapNotice(row, names, PARAMS, recording, EN, change).out(CONTACTS)
    for expiring in EXPIRATIONS.values():
        row, end, dated = expiring()
        names = dict.fromkeys((p["id"] for p in row.input_snapshot["people"]), "A")
        address = CONTACTS.office_address
        expiration = SnapExpirationNotice(
            row, names, PARAMS, recording, EN, end=end, dated=dated, address=address
        )
        expiration.out(CONTACTS)
    for reminding in REMINDERS.values():
        row, end, dated = reminding()
        names = dict.fromkeys((p["id"] for p in row.input_snapshot["people"]), "A")
        SnapReminderNotice(row, names, PARAMS, recording, EN, end=end, dated=dated).out(CONTACTS)
    for missing in MISSED_INTERVIEWS.values():
        row, missed_on, dated, due, deny_on, day_30 = missing()
        names = dict.fromkeys((p["id"] for p in row.input_snapshot["people"]), "A")
        SnapMissedInterviewNotice(
            row,
            names,
            PARAMS,
            recording,
            EN,
            missed_on=missed_on,
            dated=dated,
            due=due,
            deny_on=deny_on,
            day_30=day_30,
        ).out(CONTACTS)
    for make in RESTORATIONS.values():
        written_restoration = SnapRestorationNotice(
            make(), recording.month(EN, date(2026, 11, 1)), "A", recording, EN
        )
        written_restoration.title()
        written_restoration.disclaimers()
        written_restoration.sections()
        written_restoration.contacts(RESTORATION_CONTACTS)
    for match in NAC_MATCHES.values():
        written_match = SnapNacNotice(match(), "A", date(2027, 1, 15), recording, EN)
        written_match.title()
        written_match.disclaimers()
        written_match.sections()
        written_match.contacts(NAC_CONTACTS)
    late = {"proof.postponed_soon", "apply_again.after_proof_late"}  # tested further down
    assert set(wording.texts) - texts.keys_read == late
    alone = {"SNAP-HH-RESIDENCE", "SNAP-HH-BOARDER", "SNAP-NO-BENEFIT"}  # one reason, no figures
    assert set(wording.reasons) - reasons.keys_read == alone


def test_what_a_notice_is() -> None:
    out = notice(SAMPLES["approval-family"](), ES)
    assert (out.kind, out.language, out.wording_version) == ("approval", "es", 1)
    assert (out.dated, out.addressee) == (date(2026, 12, 13), "Ana Synthetic")
    assert out.disclaimers[0].startswith("Un proyecto independiente")
    assert [(c.label, c.name, c.phone) for c in out.contacts] == [
        ("Oficina de SNAP", None, "401-555-0100"),
        ("Ayuda legal gratuita", "Example Legal Aid (fictional)", "401-555-0101"),
    ]
    assert notice(SAMPLES["denial-family"](), EN).kind == "denial"


def test_a_wording_is_called_a_draft_until_somebody_has_reviewed_it() -> None:
    row = SAMPLES["denial-family"]()
    names = dict.fromkeys((p["id"] for p in row.input_snapshot["people"]), "A")
    draft = _as_draft(WORDING[-1])
    reviewed = draft.model_copy(
        update={"provenance": Provenance.REVIEWED, "approved_by": "Someone"}
    )
    for wording, says_so in ((draft, True), (reviewed, False)):
        out = SnapNotice(row, names, PARAMS, wording, EN).out(CONTACTS)
        assert (out.draft, len(out.disclaimers)) == (says_so, 1 + says_so)


# -- a change of what was approved ---------------------------------------------------------------


def _changed(sample: str, language: Language = EN) -> NoticeOut:
    row, change = CHANGES[sample]()
    return notice(row, language, change)


@pytest.mark.parametrize(
    "sample", ["reduction-family", "reduction-longer-period", "termination-family"]
)
def test_a_reduction_or_an_end_says_everything_the_law_asks_for(sample: str) -> None:
    """7 CFR 273.13(a)(2): what, why, the hearing, whom to call, continued benefits, paying back
    and free legal help."""
    row, change = CHANGES[sample]()
    out = notice(row, EN, change)
    assert (out.kind, out.effective_on) == (change.kind, date(2027, 1, 1))
    assert "January 1, 2027" in _says(out, "decision")
    before = _lines(out, "benefits")[0]
    assert before[0] == "Each month before this change"
    reasons = _section(out, "reasons")
    assert reasons.heading == "Why this is changing"
    assert reasons.passages
    hearing = _says(out, "hearing")
    assert "You have the right to a fair hearing" in hearing
    asked = f"If you ask for a hearing by December 31, 2026, your benefits will stay at {before[1]}"
    assert asked in hearing
    assert "you will have to pay back the benefits" in hearing
    assert "free legal help" in hearing
    assert [c.phone for c in out.contacts] == ["401-555-0100", "401-555-0101"]


def test_a_reduction_says_what_is_different_and_who_is_left_out() -> None:
    row, change = CHANGES["reduction-family"]()
    out = notice(row, EN, change)
    was, now = (conclusions(r)["monthly_allotment"] for r in (change.before, row))
    assert Decimal(now) < Decimal(was)
    assert [(label, _amounts(value)) for label, value in _lines(out, "benefits")] == [
        ("Each month before this change", Decimal(was)),
        ("Each month from January 2027 to October 2027", Decimal(now)),
    ]
    why = dict(_lines(out, "reasons"))
    assert "2 (it was 3)" in why.values()
    assert "$2,100 (it was $1,500)" in why.values()
    (barred,) = [p for p in _section(out, "people").passages if p.reason_code]
    assert (barred.reason_code, barred.text.split()[0]) == ("SNAP-DISQ-IPV", "Ben")


def test_the_end_of_benefits_gives_the_reasons_and_no_new_amount() -> None:
    out = _changed("termination-family")
    assert out.title == "Your SNAP benefits will end"
    assert len(_lines(out, "benefits")) == 1
    assert "There are no payments from January 1, 2027 on." in _says(out, "benefits")
    reasons = _section(out, "reasons").passages
    # 6,200 is over 185% too, where the TANF-funded service every household has can't help (C19).
    assert [p.reason_code for p in reasons] == ["SNAP-GROSS-OVER", "SNAP-NET-OVER", None]
    assert reasons[-1].text.startswith(SERVICE_LIMIT)
    assert not {"calculation", "reporting", "apply_again"} & {s.id for s in out.sections}


def test_more_benefits_come_without_the_warnings_of_a_reduction() -> None:
    out = _changed("change-more")
    assert (out.kind, out.title) == ("change", "Your SNAP benefits are changing")
    said = " ".join(_texts(out))
    assert "pay back" not in said and "will stay at" not in said
    assert "does not say whether you should have got more in earlier months" in said


def test_a_period_that_gets_longer_says_both_ends() -> None:
    out = _changed("reduction-longer-period")
    said = _says(out, "reasons")
    assert "now ends on October 31, 2029. Before, it ended on October 31, 2027." in said
    assert "stop after October 31, 2029 unless you apply again" in _says(out, "apply_again")


def test_a_period_is_never_told_to_be_shorter() -> None:
    """The decision alone would give 12 months, and the household was given 36."""
    again, change = CHANGES["reduction-longer-period"]()
    end = change.end
    out = notice(change.before, EN, Change("change", again, date(2027, 1, 1), end, end))
    assert "certification period" not in _says(out, "reasons")
    assert _lines(out, "benefits")[1][0] == "Each month from January 2027 to October 2029"
    assert "stop after October 31, 2029 unless you apply again" in _says(out, "apply_again")


def test_benefits_that_start_again_after_an_end() -> None:
    """Nothing is compared with a decision that gave nothing."""
    ended, _ = CHANGES["termination-family"]()
    again = CHANGES["termination-family"]()[1].before
    out = notice(again, EN, Change("change", ended, date(2027, 1, 1), YEAR_END, YEAR_END))
    assert _lines(out, "benefits")[0] == ("Each month before this change", "$0")
    assert "reasons" not in {s.id for s in out.sections}


def test_a_change_in_the_last_month_names_only_that_month() -> None:
    row, change = CHANGES["change-more"]()
    out = notice(row, EN, Change("change", change.before, date(2027, 10, 1), YEAR_END, YEAR_END))
    assert [label for label, _ in _lines(out, "benefits")][1:] == ["October 2027"]


@pytest.mark.parametrize("sample", CHANGES)
def test_a_change_is_the_same_in_both_languages(sample: str) -> None:
    en, es = _changed(sample), _changed(sample, ES)
    for said, dicho in zip(_texts(en), _texts(es), strict=True):
        assert not re.search(r"None|[{}]|  ", said + dicho)
    assert [(s.id, len(s.passages)) for s in en.sections] == [
        (s.id, len(s.passages)) for s in es.sections
    ]
    assert all(p.sources for p in _passages(en))


# -- every decision ----------------------------------------------------------------------------


@st.composite
def _with_gaps(draw: st.DrawFn) -> Raw:
    """A small household that is decided without what is not verified about it."""
    facts = draw(_with_little())
    checked = st.sampled_from(["verified", "unverified", "discrepant"])
    for n, record in enumerate(facts["expenses"], 1):
        record |= {"fact_id": str(uuid.UUID(int=n)), "verification": draw(checked)}
    facts["energy_assistance"]["verification"] = draw(checked)
    statuses = ["us_citizen", "lawful_permanent_resident", "undocumented"]
    for person in facts["people"]:
        person["work"] = {"unfit": True} | VERIFIED
        status = {"status": draw(st.sampled_from(statuses)), "granted_on": "2010-01-15"}
        person["status"] = status | {"verification": draw(checked)}
        person["ssn"] = draw(st.sampled_from(["provided", "applied", "good_cause", "refused"]))
    return facts | {"leave_out_unverified": True}


DECIDED_CASES = [
    case
    for case in load_cases()
    if case.rule == snap_eligibility.id and case.expect.outcome in KINDS
]


def _amounts(text: str) -> Decimal:
    return Decimal(re.sub(r"[$,]", "", text).replace("\N{MINUS SIGN}", "-"))


@pytest.mark.slow(seconds=12)
@settings(max_examples=600, suppress_health_check=[HealthCheck.too_slow])
@given(st.one_of(applications(), _with_gaps()), applied_on, st.integers(0, 120), st.booleans())
def test_every_decision_has_a_complete_notice_that_is_the_same_in_both_languages(
    facts: Raw, applied: date, days: int, known: bool
) -> None:
    facts |= {"identity": VERIFIED} if known else {}
    row = decided(facts, applied, _noon(applied + timedelta(days=days)))
    if row.outcome in KINDS:
        _check(row)


@pytest.mark.parametrize("case", DECIDED_CASES, ids=lambda case: case.name)
def test_so_does_every_golden_case_that_is_decided(case: GoldenCase) -> None:
    applied = case.dates.application_date
    assert applied is not None
    month = case.dates.benefit_month  # a later month only when the case is decided for one
    later = month if month is not None and month > applied.replace(day=1) else None
    row = decided(case.input, applied, _noon(applied), month=later)
    assert (row.outcome, row.reason_codes) == (case.expect.outcome, case.expect.reason_codes)
    _check(row)


def _check(row: Determination) -> None:
    en, es = (notice(row, language) for language in Language)
    for said, dicho in zip(_texts(en), _texts(es), strict=True):
        assert not re.search(r"None|[{}]|  ", said + dicho)

    def shape(out: NoticeOut) -> list[Any]:
        return [
            (s.id, [(len(p.items), [x.value for x in p.lines], p.reason_code) for p in s.passages])
            for s in out.sections
        ]

    assert shape(en) == shape(es)
    assert [p.sources for p in _passages(en)] == [p.sources for p in _passages(es)]
    assert all(p.sources for p in _passages(en))

    # It gives each reason once: the household's, and those of each person, with their name.
    found = conclusions(row)
    why = found.get("ineligible_members", {})
    given_for_people = [
        (p.text.split()[0].lower(), p.reason_code)
        for p in _passages(en)
        if p.reason_code and " Synthetic " in p.text
    ]
    listed = [p["id"] for p in row.input_snapshot["people"]]
    assert given_for_people == [(who, c) for who in listed for c in why.get(who, [])]
    # Someone left out until something is verified is told what that is.
    # When it was denied for what it did not give, the reason lists that instead (#159).
    lists = "reasons" if "SNAP-PROOF-NOT-GIVEN" in row.reason_codes else "proof"
    left_out = [item for s in en.sections if s.id == lists for p in s.passages for item in p.items]
    for person, codes in why.items():
        if "SNAP-NOT-VERIFIED" in codes:
            assert [x for x in left_out if x.startswith(f"{person.title()} Synthetic: ")]
    # What was left out is there, except what the State has to verify.
    listed = [*found["facts_to_verify"], *found.get("facts_without_effect", [])]
    postponed = "postponed_proof_due_by" in found
    if postponed:  # a number that nobody gave yet is owed as well
        listed += found["facts_needed"]
        assert "facts_without_effect" not in found
    assert bool(left_out) is any(f["fact"] != "disqualifications" for f in listed)
    if row.outcome is Outcome.FAIL:
        reasons = [p.reason_code for p in _section(en, "reasons").passages if p.reason_code]
        assert reasons == row.reason_codes != []
        return

    # The figures add up.
    size, gross, *deductions, net, maximum, share, monthly = [
        _amounts(value) for _, value in _lines(en, "calculation")
    ]
    assert size == found["snap_household_size"]
    assert net == max(gross + sum(deductions), Decimal(0))
    least = "that is the least that" in _says(en, "calculation")
    assert (monthly > max(maximum + share, Decimal(0))) is least
    assert monthly == Decimal(found["monthly_allotment"])
    first, *rest = [_amounts(value) for _, value in _lines(en, "benefits")]
    # After the household's delay, the period starts with the next month, in full (#132).
    late = bool(row.input_snapshot.get("late_on_day_30"))
    # A later month, or a recertification's first, is not an initial month: it is paid in full.
    initial = Decimal(found.get("initial_month_allotment", monthly))
    assert first == (monthly if late else initial)
    assert ("There is no payment for" in _says(en, "benefits")) is (late or not first)
    only_one = first == monthly or found["certification_months"] == 1
    assert rest in ([monthly], [] if only_one else [monthly])
    ends = " ".join(_texts(en))
    assert ("did not wait for proof" in ends) is postponed
    assert ("Interim Report" in ends and postponed) is False


# -- dates and amounts ----------------------------------------------------------------------------


def test_a_notice_is_dated_the_day_it_is_in_rhode_island() -> None:
    late = datetime(2026, 12, 14, 4, 59, tzinfo=UTC)  # 11:59 p.m. in Providence
    assert _approved(at=late).dated == date(2026, 12, 13)
    assert _approved(at=late + timedelta(minutes=1)).dated == date(2026, 12, 14)
    summer = datetime(2027, 7, 2, 3, 59, tzinfo=UTC)
    assert _approved(at=summer).dated == date(2027, 7, 1)


@pytest.mark.parametrize(
    ("applied", "at", "first", "covers"),
    [
        # The first month in full, and nothing else to pay yet.
        ("2026-12-01", "2026-12-20", None, None),
        # Decided in the month of application, filed by the 15th and after it.
        ("2026-11-15", "2026-11-30", "$163", None),
        ("2026-11-16", "2026-11-30", "$153", "November 2026 to December 2026, which come to $459"),
        # Decided later: every month up to then.
        ("2026-11-15", "2026-12-01", "$163", "November 2026 to December 2026, which come to $469"),
        ("2026-11-15", "2027-01-31", "$163", "November 2026 to January 2027, which come to $775"),
        ("2026-11-16", "2027-01-31", "$153", "November 2026 to January 2027, which come to $765"),
        ("2026-12-01", "2027-02-01", None, "December 2026 to February 2027, which come to $918"),
        # Never past the end of the certification period.
        ("2026-12-01", "2028-03-01", None, "December 2026 to November 2027, which come to $3,672"),
    ],
)
def test_the_first_payment_covers_the_months_up_to_the_decision(
    applied: str, at: str, first: str | None, covers: str | None
) -> None:
    out = _approved(applied=date.fromisoformat(applied), at=_noon(date.fromisoformat(at)))
    if first:
        assert _lines(out, "benefits") == [
            ("November 2026, from the day you applied", first),
            ("Each month from December 2026 to October 2027", "$306"),
        ]
    else:
        assert _lines(out, "benefits") == [
            ("Each month from December 2026 to November 2027", "$306")
        ]
    said = _says(out, "benefits")
    assert ("only part of a month" in said) is bool(first)
    assert ("more than one month" in said) is bool(covers)
    assert covers is None or f"It is for all of your benefits from {covers}." in said


def test_a_first_month_that_is_not_paid() -> None:
    # 306 for the month is 10 from the 31st on, which counts as the 30th, and 10 is paid.
    out = _approved(applied=date(2026, 12, 31), at=_noon(date(2027, 2, 10)))
    assert _lines(out, "benefits")[0][1] == "$10"
    assert "from December 2026 to February 2027, which come to $622" in _says(out, "benefits")
    # With 24 a month less, it would be 9: nothing is paid, and nothing is part of a payment.
    income = [_income("ana", "social_security", 297)]
    out = _approved(applied=date(2026, 12, 31), at=_noon(date(2027, 2, 10)), income=income)
    assert _lines(out, "benefits")[0][1] == "$0"
    said = _says(out, "benefits")
    assert "There is no payment for December 2026" in said and "less than $10" in said
    assert "only part of a month" not in said
    assert "from January 2027 to February 2027, which come to $564" in said


def test_the_least_a_small_household_gets_does_not_count_for_the_first_month() -> None:
    """1,200 less 217 is 983, and 306 less 30% of that, rounded up, is 11."""
    income = [_income("ana", "social_security", 1200)]
    applied = date(2026, 12, 1)
    row = decided(_case(ANA, **NO_HELP, income=income), applied, _noon(applied))
    least = int(Decimal(conclusions(row)["monthly_allotment"]))
    assert least > 11
    out = notice(row, EN)
    assert _lines(out, "benefits") == [
        ("December 2026", "$11"),
        ("Each month from January 2027 to November 2027", f"${least}"),
    ]
    assert _says(out, "calculation").endswith(
        f"Your household gets ${least} a month because that is the least that a household of up to "
        "2 people gets after the first month."
    )


# -- why not --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("about", "code", "says"),
    [
        (
            {"living_arrangement": "nursing_facility"},
            "SNAP-HH-RESIDENCE",
            "You live in an institution that gives you most of your meals",
        ),
        (
            {"living": {"arrangement": "boarder", "pays_reasonable_board": True}},
            "SNAP-HH-BOARDER",
            "You pay the people you live with for your meals",
        ),
    ],
)
def test_someone_who_cannot_be_a_household_is_told_why(about: Raw, code: str, says: str) -> None:
    out = _denied(ANA | about)
    (reason,) = _section(out, "reasons").passages
    assert (reason.reason_code, reason.text[: len(says)]) == (code, says)
    # Nobody was counted, and no income or assistance would change it.
    assert [s.id for s in out.sections] == ["decision", "reasons", "next", "hearing", "help"]
    assert len(_section(out, "next").passages) == 1


def test_a_household_for_which_nothing_is_left() -> None:
    """All three are on RI Works, so no limit applies: 3,730 less 20% of 3,630 and the standard
    deduction of 217 is 2,787. 30% of that, rounded up, is 837."""
    family = [p | {"ri_works": {"covered": True} | VERIFIED} for p in (ANA, *CHILDREN)]
    income = [_income("ana", "wages", 3630), _income("ana", "tanf", 100)]
    out = _denied(*family, income=income, **WITH_CHILDREN)
    assert [p.text for p in _section(out, "reasons").passages] == [
        "Your household's income is too high to get a benefit. The most that a household of 3 "
        "people can get is $808 a month. We take off 30% of your income after deductions, which is "
        "$837, and nothing is left."
    ]
    # They have RI Works, so they are not told to come back with it.
    assert len(_section(out, "next").passages) == 1


def test_a_household_over_a_limit_is_told_of_the_help_that_would_lift_it() -> None:
    """2,500 is over 130% of the poverty line for one person, 1,729, and over 185%, 2,461, where
    the TANF-funded service every household has can't help (C19). RI Works, SSI or GPA would lift
    the limits."""
    out = _denied(income=[_income("ana", "unemployment", 2500)], **_service(False))
    reasons = _section(out, "reasons").passages
    assert [p.reason_code for p in reasons] == ["SNAP-GROSS-OVER", "SNAP-NET-OVER", None]
    assert reasons[-1].text.startswith(SERVICE_LIMIT)
    again, help = (p.text for p in _section(out, "next").passages)
    assert "apply again at any time" in again
    assert "approved for RI Works, Supplemental Security Income (SSI)" in help


@pytest.mark.parametrize(("unemployment", "said"), [(4212, False), (4213, True)])
def test_the_limit_for_the_service_every_household_has_is_given_to_those_over_it(
    unemployment: int, said: bool
) -> None:
    """Every household has the TANF-funded service (RICR 1.5.1(A)(7), (H)(1)(a); C19), so whatever
    a household said about one, it is told of the limit of 185% (4,212 for three) once it is over
    it. Zed keeps the household that is within it under the other limits, to be denied."""
    income = [_income("ana", "unemployment", unemployment)]
    for authorized in (True, None, False):
        people = (ANA, *CHILDREN, *([] if said else [ZED]))
        out = _denied(*people, income=income, **WITH_CHILDREN, **_service(authorized))
        limit = "before deductions were $4,212 a month or less. It is $4,213."
        assert (limit in _says(out, "reasons")) is said
        assert (SERVICE_LIMIT in _says(out, "reasons")) is said


@pytest.mark.parametrize(
    ("birth_date", "limit"), [("1990-05-01", "$3,000"), ("1950-01-15", "$4,750")]
)
def test_the_resource_limit_is_the_one_for_the_household(birth_date: str, limit: str) -> None:
    ana = ANA | {"birth_date": birth_date}
    out = _denied(ana, ZED, resources=[_owned("savings", "8000.50")], **_service(False))
    assert _says(out, "reasons").endswith(
        f"What counts for SNAP comes to $8,000.50. The limit for your household is {limit}."
    )


# -- what is left out until it is proved -------------------------------------------------------


def _proof(*people: Raw, language: Language = EN, **kw: Any) -> tuple[list[str], str]:
    """What is listed as not proved yet, and the rest of what that section says."""
    facts = _case(*people, leave_out_unverified=True, **NO_HELP | kw)
    row = decided(facts, date(2026, 11, 2), _noon(date(2026, 11, 2)))
    assert row.outcome is Outcome.PASS
    listed, *more = _section(notice(row, language), "proof").passages
    return listed.items, " ".join(p.text for p in more)


def test_a_bill_is_named_once_with_its_amount_whatever_is_open_about_it() -> None:
    """Of the second one, both what it comes to and whose it is wait for proof."""
    ruth = ANA | {"id": "ruth", "birth_date": "1950-01-15"}
    income = [_income("ruth", "social_security", 1000)]
    hers = {"paid_by": "ruth", "for_person": "ruth"}
    bills = [
        bill("medical", 250, 1, **hers, verification="unverified"),
        bill("medical", "90.50", 2, **hers, verification="discrepant"),
    ]
    listed, more = _proof(ruth, income=income, expenses=bills)
    assert listed == [
        "Ruth Synthetic: medical costs ($250)",
        "Ruth Synthetic: medical costs ($90.50)",
    ]
    # 1,000 - 217 = 783, and 306 - 235 = 71. The costs less 35 are a deduction of 306, which
    # leaves 477, and 306 - 144 = 162.
    assert "your household would get $162 a month instead of $71" in more


def test_something_owned_is_named_with_its_value_and_not_its_owners() -> None:
    """RI Works covers Ana only. With Ben, who is elderly, the two have 3,700, over 200% of the
    poverty line for two, where the TANF-funded service every household has can't help (C19). Then
    there is a limit on resources, so what the two own would have to be proved as well. Their net
    income, 3,700 - 217 - 1,965 for Ben's medical costs, is 1,518, within the limit."""
    ana = ANA | {"ri_works": {"covered": True} | VERIFIED}
    resident = {"status": "lawful_permanent_resident", "granted_on": "2010-01-15"}
    status = resident | {"verification": "unverified"}
    ben = ANA | {"id": "ben", "birth_date": "1950-01-15", "status": status}
    both = [{"person": p, "fact_id": str(uuid.UUID(int=n))} for n, p in ((6, "ana"), (7, "ben"))]
    savings = _owned("savings", 900, fact_id=str(uuid.UUID(int=5)), verification="unverified")
    household = {
        "relationships": [_relation("spouse", "ana", "ben")],
        "income": [_income("ana", "tanf", 300), _income("ben", "social_security", 3400)],
        "expenses": [bill("medical", 2000, 1, paid_by="ben", for_person="ben") | VERIFIED],
        "resources": [savings | {"owners": both}],
    }
    assert _proof(ana, ben, **household)[0] == [
        "Ben Synthetic: citizenship or immigration status",
        "savings account ($900)",
    ]
    assert _proof(ana, ben, **household, language=ES)[0] == [
        "Ben Synthetic: ciudadanía o estatus migratorio",
        "cuenta de ahorros ($900)",
    ]


def test_proof_that_would_not_change_the_amount_is_asked_for_without_promising_more() -> None:
    """Ana gets the least there is: 900 and half of Ben's 1,115, less 217, is 1,241 net, and 30% of
    that is more than 306. The two would get it too: 1,798 net, and 562 - 540 is 22."""
    resident = {"status": "lawful_permanent_resident", "granted_on": "2010-01-15"}
    ben = ANA | {"id": "ben", "status": resident | {"verification": "unverified"}}
    couple = {"relationships": [_relation("spouse", "ana", "ben")]}
    income = [_income("ana", "unemployment", 900), _income("ben", "unemployment", 1115)]
    listed, more = _proof(ANA, ben, **couple, income=income)
    assert listed == ["Ben Synthetic: citizenship or immigration status"]
    assert more == "When you send us proof, we will work out your benefits again."


@pytest.mark.parametrize("language", Language)
def test_a_disqualification_that_is_not_verified_is_not_mentioned(language: Language) -> None:
    """The State has to verify it (7 CFR 273.2(f)(11)(iii)), and the whole household reads this."""
    match = {"disqualifications": ["fleeing_felon"], "disqualification_record": {}}
    ben = ANA | {"id": "ben"} | match
    couple = {"relationships": [_relation("spouse", "ana", "ben")], "leave_out_unverified": True}
    facts = _case(ANA, ben, income=[_income("ana", "unemployment", 900)], **NO_HELP | couple)
    heating = bill("heating_cooling", 90, 1, verification="unverified")
    for expenses in ([], [heating]):
        row = decided(facts | {"expenses": expenses}, date(2026, 11, 2), _noon(date(2026, 11, 2)))
        assert row.outcome is Outcome.PASS
        assert conclusions(row)["facts_to_verify"][-1]["fact"] == "disqualifications"
        out = notice(row, language)
        listed = [item for p in _passages(out) for item in p.items if " Synthetic: " in item]
        assert len(listed) == len(expenses)
        assert not re.search("(?i)disqualif|descalific|felon|delito", " ".join(_texts(out)))


def test_proof_is_not_asked_for_by_a_day_that_has_passed() -> None:
    """Expedited benefits that are late are no reason to give the household less time."""
    facts = _case(
        ANA,
        **NO_HELP,
        income=[_income("ana", "wages", 100, verification="unverified")],
        identity=VERIFIED,
    )
    applied = date(2026, 11, 20)
    for day, dated in ((date(2026, 12, 20), True), (date(2026, 12, 21), False)):
        row = decided(facts, applied, _noon(day))
        assert conclusions(row)["postponed_proof_due_by"] == "2026-12-20"
        out = notice(row, EN)
        for id in ("proof", "apply_again"):
            assert ("December 20, 2026" in _says(out, id)) is dated


# -- what comes after -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("applied", "form", "due", "last", "end", "again"),
    [
        (
            date(2026, 11, 20),
            *("March 2027", "April 5, 2027", "April 30, 2027"),
            *("October 31, 2027", "October 15, 2027"),
        ),
        (  # over a year's end, in a leap year
            date(2027, 9, 10),
            *("January 2028", "February 5, 2028", "February 29, 2028"),
            *("August 31, 2028", "August 15, 2028"),
        ),
    ],
)
def test_the_dates_of_a_certification_period(
    applied: date, form: str, due: str, last: str, end: str, again: str
) -> None:
    out = _approved(applied=applied)
    assert (
        f"We will mail you an Interim Report form in {form}. Fill it in and send it back by {due} "
        "with the proof it asks for, even if nothing has changed. If we do not get it, your "
        f"benefits will stop after {last}."
    ) in _says(out, "reporting")
    assert f"stop after {end} unless you apply again" in _says(out, "apply_again")
    assert f"Apply by {again} so that" in _says(out, "apply_again")


def test_a_farmworker_household_reports_every_change_and_gets_no_interim_report() -> None:
    income = [_income("ana", "wages", 900)]
    season = {"circumstances": {"farmworker": True, "destitute": False}}
    out = _approved(income=income, **season)
    assert "Your certification period is 24 months long." in _says(out, "decision")
    changes, how = _section(out, "reporting").passages
    assert "within 10 days of learning of it" in changes.text
    assert "in person, by phone or by mail" in how.text
    assert len(changes.items) == 9
    said = " ".join(changes.items)
    assert "Income that is not from work changes by more than $150 a month" in said
    # The limit for a household with nobody who is elderly or disabled. Winnings always count
    # from the higher one (7 CFR 273.11(r)).
    assert "Your cash, bank accounts, stocks and bonds reach $3,000 in all" in said
    assert "wins $4,750 or more, before taxes" in said


def test_income_is_reported_over_130_percent_of_poverty_for_the_households_size() -> None:
    """Also when a service allows more: the limit to report by is the same (RICR 1.13.1(A)(2))."""
    for people, limit in (([ANA], "$1,729"), ([ANA, *CHILDREN], "$2,960")):
        relations = WITH_CHILDREN if len(people) > 1 else {}
        out = _approved(*people, **relations, **_service(True))
        assert f"income for a month, before deductions, over {limit}." in _says(out, "reporting")


def test_the_last_day_to_ask_for_a_hearing_counts_from_the_decision() -> None:
    applied = date(2026, 11, 2)
    for decided_on, until in (
        (date(2026, 11, 2), "January 31, 2027"),
        (date(2027, 11, 30), "February 28, 2028"),
        (date(2027, 12, 1), "February 29, 2028"),
    ):
        out = _approved(applied=applied, at=_noon(decided_on))
        assert f"Ask for one by {until}, which is 90 days" in _says(out, "hearing")


def test_only_the_decision_shapes_a_notice() -> None:
    """The trace also has an assessment of everything that was reported, proved or not, which comes
    to other amounts. Nothing is taken from it."""
    row = SAMPLES["approval-family"]()
    said = notice(row, EN)
    (eligibility,) = row.trace["children"]
    decision, *beside = eligibility["children"]
    assert [step["label"] for step in beside] == ["What was reported, if it is verified"]
    row.trace = row.trace | {"children": [eligibility | {"children": [decision]}]}
    assert notice(row, EN) == said


def _helped_to_work(facts: Raw) -> list[str] | None:
    """Who an approval tells of employment and training services; None when it tells nobody."""
    out = notice(recertified_on(facts), EN)
    found = [s for s in out.sections if s.heading == "Help finding work"]
    return found[0].passages[0].items if found else None


def test_a_recertified_household_with_someone_to_register_for_work_is_told_of_e_and_t() -> None:
    # 7 CFR 273.14(b)(5): a member subject to 273.7(a), an adult, nobody elderly or disabled
    # and no earned income, as the household last reported.
    assert _helped_to_work(parent_without_work()) == ["Leo Synthetic"]


@pytest.mark.parametrize(
    ("facts", "why"),
    [
        (
            parent_without_work(cares_for_incapacitated=True),
            "exempt from work registration under 7 U.S.C. 2015(d)(2)",
        ),
        (parent_without_work(unfit=True), "unfit to work"),
        (
            parent_without_work(
                _person("tom", birth_date="2010-06-01", work=NO_WORK_EXEMPTION | VERIFIED),
                cares_for_incapacitated=True,
            ),
            "16 or 17, not the head and not in school: exempt by age (273.7(b)(1)(ii))",
        ),
        (
            parent_without_work(_person("ida", birth_date="1955-02-02")),
            "an elderly member (273.14(b)(5)(ii)(C))",
        ),
        (
            parent_without_work(income=[_income("leo", "wages", 900)]),
            "earned income (273.14(b)(5)(ii)(D))",
        ),
    ],
)
def test_no_e_and_t_when_the_household_does_not_qualify(facts: Raw, why: str) -> None:
    assert _helped_to_work(facts) is None, why


def test_e_and_t_is_told_only_at_recertification() -> None:
    first = parent_without_work()
    first.pop("recertifies")
    assert _helped_to_work(first) is None
