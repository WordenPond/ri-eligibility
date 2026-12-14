"""The example decisions for DEMO MODE (``python -m app.demo``): each has to be what its title
says, or a person who reviews the pages looks at something else than they think."""

import re
import uuid
from datetime import UTC, datetime, tzinfo
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import demo
from app.core.audit import acting_as
from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment, Outcome
from app.models.person import PersonName
from app.services.determinations import conclusions
from app.services.facts import sync_registry
from app.services.parameters import load_parameters
from tests.db_helpers import DemoMode
from tests.figures import draft_figures

pytestmark = pytest.mark.db

NOW = datetime(2026, 11, 4, 15, tzinfo=UTC)
TITLES = {
    Outcome.PASS: "Approved",
    Outcome.FAIL: "Denied",
    Outcome.PENDING_VERIFICATION: "Not decided: proof",
    Outcome.UNKNOWN: "Not decided: answers",
}


@pytest.fixture
def figures(owner_session: Session) -> None:
    """What a deployment loads before the API starts."""
    sync_registry(owner_session, FACT_TYPES)
    load_parameters(owner_session, draft_figures())
    owner_session.commit()


def test_every_example_is_what_its_title_says(
    db_session: Session, figures: None, demo_mode: DemoMode
) -> None:
    with acting_as(demo.ACTOR):
        made = demo.decide_examples(db_session, NOW.date(), seed=1)
    for example, row in made:
        assert example.title.startswith(TITLES[row.outcome]), (example.title, row.reason_codes)
    found = {e.archetype: conclusions(row) for e, row in made}
    roles = sorted(found["mixed_immigration_status"]["member_roles"].values())
    assert roles == ["excluded_prorate", "excluded_prorate", "member"]
    assert found["homeless_adult"]["expedited"] is True
    assert found["homeless_adult"]["gross_income"] == "0"
    assert found["elderly_couple_medicare"]["certification_months"] == 36
    reasons = {e.archetype: row.reason_codes for e, row in made}
    assert reasons["adult_siblings_sharing_food"] == ["SNAP-GROSS-OVER", "SNAP-NET-OVER"]
    (student,) = found["college_student"]["ineligible_members"].values()
    assert student == ["SNAP-STUDENT-INELIGIBLE"]
    by_title = {e.title: conclusions(row) for e, row in made}
    waits = by_title["Not decided: proof is missing"]
    # With that, they would get benefits before the rest is verified. The next example has it.
    assert [f["fact"] for f in waits["facts_needed"]] == ["identity"]
    (sooner,) = [v for title, v in by_title.items() if "before everything" in title]
    assert (sooner["certification_months"], sooner["facts_needed"]) == (1, [])
    owed = [[f["fact"] for f in v["facts_to_verify"]] for v in (sooner, waits)]
    assert owed[0] == owed[1] != []
    assert len(found["multigenerational"]["facts_needed"]) > 1


def test_examples_are_marked_and_make_nobody_eligible(
    db_session: Session, figures: None, demo_mode: DemoMode
) -> None:
    with acting_as(demo.ACTOR):
        made = demo.decide_examples(db_session, NOW.date(), seed=1)
    assert len(made) == len(demo.EXAMPLES) == len({e.title for e in demo.EXAMPLES})
    assert all(row.demo for _, row in made)
    assert db_session.scalar(select(func.count()).select_from(EligibilitySegment)) == 0


class Clock(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> "Clock":
        return cls.fromtimestamp(NOW.timestamp(), tz)


@pytest.fixture
def log_levels(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The level main() asks for, without changing the log of the tests that follow."""
    levels: list[Any] = []
    monkeypatch.setattr(demo, "configure_logging", lambda level, json: levels.append(level))
    monkeypatch.setattr(demo, "datetime", Clock)
    return levels


def test_the_command_prints_a_link_to_each_decision(
    db_session: Session,
    figures: None,
    demo_mode: DemoMode,
    log_levels: list[Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert demo.main(["http://localhost:8080"]) == 0
    assert demo.main([]) == 0  # again: other people, with numbers of their own
    out = capsys.readouterr().out
    assert log_levels == ["WARNING"] * 2
    links = re.findall(r"^    (\S*)/determinations/(\S+)$", out, flags=re.MULTILINE)
    n = len(demo.EXAMPLES)
    assert [site for site, _ in links] == ["http://localhost:8080"] * n + [""] * n
    stored = db_session.scalars(select(Determination.id)).all()
    assert sorted(uuid.UUID(i) for _, i in links) == sorted(stored)
    assert (
        out.count("\n  Approved") + out.count("\n  Denied") + out.count("\n  Not decided") == 2 * n
    )
    assert db_session.scalar(select(Application.application_date).distinct()) == NOW.date()
    names = db_session.scalars(select(PersonName.family_name).distinct()).all()
    assert names
    assert not [name for name in names if name in out]


def test_the_command_refuses_outside_demo_mode(
    db_session: Session,
    figures: None,
    demo_mode: DemoMode,
    log_levels: list[Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    demo_mode(False)
    assert demo.main([]) == 1
    printed = capsys.readouterr()
    assert printed.out == ""
    assert "DEMO MODE is off" in printed.err
    assert db_session.scalar(select(func.count()).select_from(Application)) == 0
