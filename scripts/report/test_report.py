"""Tests for the progress-report generator (run: make report-test)."""

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

import report

CONTEXT = report.ROOT / "docs/reports/context.toml"


def _mutation_totals() -> str:
    rows = tomllib.loads(CONTEXT.read_text())["mutation"]
    return f"{sum(r['caught'] for r in rows)} of {sum(r['total'] for r in rows)}"
NOW = "2026-12-11T12:00:00+00:00"


def _ctx() -> dict[str, Any]:
    return tomllib.loads(CONTEXT.read_text())


def _github() -> dict[str, Any]:
    return {
        "milestones": [
            {"number": 1, "title": "Phase 0: Foundation", "state": "open", "open": 0, "closed": 4},
            {"number": 2, "title": "Phase 1: People core", "state": "open", "open": 2, "closed": 2},
            {
                "number": 3,
                "title": "Phase 2: Rules engine",
                "state": "open",
                "open": 3,
                "closed": 0,
            },
        ],
        "issues": [
            {
                "number": 14,
                "title": "Income evidence",
                "state": "open",
                "milestone": "Phase 1: People core",
                "labels": ["in-progress"],
                "closedAt": None,
            },
            {
                "number": 19,
                "title": "Audit logging",
                "state": "open",
                "milestone": "Phase 1: People core",
                "labels": [],
                "closedAt": None,
            },
            {
                "number": 53,
                "title": "Confirm ABD resource limit",
                "state": "open",
                "milestone": None,
                "labels": ["needs-policy-research"],
                "closedAt": None,
            },
            {
                "number": 99,
                "title": "Resolved question",
                "state": "closed",
                "milestone": None,
                "labels": ["needs-policy-research"],
                "closedAt": "2026-12-01T00:00:00Z",
            },
        ],
        "prs": [
            {
                "number": 75,
                "title": "feat(facts): registry",
                "mergedAt": "2026-12-11T10:00:00Z",
                "url": "https://example.test/pull/75",
            },
            {
                "number": 3,
                "title": "chore: scaffold",
                "mergedAt": "2026-10-01T10:00:00Z",
                "url": "https://example.test/pull/3",
            },
        ],
    }


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, Path]:
    api = tmp_path / "api"
    fe = tmp_path / "fe"
    (fe / "coverage").mkdir(parents=True)
    api.mkdir()
    (api / "junit.xml").write_text(
        '<testsuites><testsuite tests="247" failures="0" errors="0" skipped="1"/></testsuites>'
    )
    (api / "coverage.json").write_text(
        json.dumps(
            {
                "totals": {
                    "covered_lines": 990,
                    "num_statements": 1000,
                    "covered_branches": 180,
                    "num_branches": 200,
                }
            }
        )
    )
    (fe / "vitest.json").write_text(
        json.dumps(
            {"numTotalTests": 16, "numFailedTests": 0, "numPendingTests": 0, "numTodoTests": 0}
        )
    )
    (fe / "coverage" / "coverage-summary.json").write_text(
        json.dumps({"total": {"lines": {"pct": 100}, "branches": {"pct": 97.5}}})
    )
    scans = tmp_path / "scans"
    scans.write_text("dependency_audit=pass\nsecret_scan=pass\n")
    smoke = tmp_path / "smoke"
    smoke.write_text("✓ a\n✓ b\nAll 13 smoke checks passed against http://127.0.0.1:8080\n")
    gh = tmp_path / "github.json"
    gh.write_text(json.dumps(_github()))
    return {"api": api, "fe": fe, "scans": scans, "smoke": smoke, "gh": gh, "out": tmp_path / "out"}


def _argv(i: dict[str, Path]) -> list[str]:
    return [
        "--out",
        str(i["out"]),
        "--api-report",
        str(i["api"]),
        "--fe-report",
        str(i["fe"]),
        "--scans",
        str(i["scans"]),
        "--smoke",
        str(i["smoke"]),
        "--github-json",
        str(i["gh"]),
        "--now",
        NOW,
        "--commit",
        "abc1234",
    ]


def _build(i: dict[str, Path]) -> dict[str, str]:
    assert report.main(_argv(i)) == 0
    return {a: (i["out"] / f"{a}.md").read_text() for a in report.AUDIENCES}


# -- every report ----------------------------------------------------------------------------


def test_writes_four_reports_index_and_data(inputs: dict[str, Path]) -> None:
    _build(inputs)
    assert sorted(p.name for p in inputs["out"].iterdir()) == [
        "README.md",
        "data.json",
        "executive.md",
        "federal.md",
        "state.md",
        "technical.md",
    ]
    data = json.loads((inputs["out"] / "data.json").read_text())
    assert data["commit"] == "abc1234"
    assert data["backend"] == {"tests": 247, "failures": 0, "errors": 0, "skipped": 1}
    assert data["backend_coverage"] == {"line_pct": 99.0, "branch_pct": 90.0}
    assert "executive.md" in (inputs["out"] / "README.md").read_text()


def test_every_report_is_labelled_independent(inputs: dict[str, Path]) -> None:
    for audience, text in _build(inputs).items():
        assert "Independent open-source project. Not an official product" in text, audience
        assert "All data in the system is synthetic" in text, audience
        assert text.startswith(f"# ri-eligibility: {report.AUDIENCES[audience]}")
        assert "`abc1234`" in text


# -- executive -------------------------------------------------------------------------------


def test_executive_summary(inputs: dict[str, Path]) -> None:
    text = _build(inputs)["executive"]
    assert "6 of 11 planned work items complete across 3 phases" in text
    assert "**Current phase:** Phase 1: People core" in text
    assert "247" in text and "246 of 247 backend tests passing" in text
    assert "16 of 16 frontend tests passing" in text
    assert f"{_mutation_totals()} deliberate code-breaks caught" in text  # from context.toml
    assert "local deployment smoke checks: 13 passed." in text
    assert "| Phase 0: Foundation |" in text and "| Complete |" in text
    assert "██████████ 4 of 4" in text and "█████░░░░░ 2 of 4" in text
    # Only PRs from the last 30 days appear under recent work.
    recent = text.split("## Completed in the last 30 days")[1].split("##")[0]
    assert "- Registry ([#75]" in recent and "#3" not in recent
    assert "| Hosting platform |" in text and "/issues/10)" in text
    assert "(targets, not commitments)" in text


def test_executive_handles_quiet_periods_and_missing_data(inputs: dict[str, Path]) -> None:
    gh = _github()
    gh["prs"] = []
    inputs["gh"].write_text(json.dumps(gh))
    for name in ("junit.xml", "coverage.json"):
        (inputs["api"] / name).unlink()
    (inputs["fe"] / "vitest.json").unlink()
    inputs["smoke"].unlink()
    text = _build(inputs)["executive"]
    assert "- No changes merged in this period." in text
    assert "backend tests" not in text
    assert f"{_mutation_totals()} deliberate code-breaks caught by tests." in text


# -- state -----------------------------------------------------------------------------------


def test_state_report_programs_and_policy_questions(inputs: dict[str, Path]) -> None:
    text = _build(inputs)["state"]
    assert "No real eligibility determinations are produced yet" in text
    for program in ("### MAGI Medicaid", "### SNAP", "### Medicare Savings Programs"):
        assert program in text
    assert "42 CFR 435.603(f)" in text and "7 CFR 273.1(a)" in text
    assert "Delivery phase: Phase 3: MAGI Medicaid (not scheduled)." in text
    questions = text.split("## Open policy questions")[1].split("## Delivery")[0]
    assert "Confirm ABD resource limit" in questions
    assert "Resolved question" not in questions  # closed questions drop off


def test_state_report_when_all_questions_resolved(inputs: dict[str, Path]) -> None:
    gh = _github()
    gh["issues"] = [i for i in gh["issues"] if i["number"] != 53]
    inputs["gh"].write_text(json.dumps(gh))
    assert "| none | All policy questions resolved |" in _build(inputs)["state"]


# -- federal ---------------------------------------------------------------------------------


def test_federal_report_controls_and_evidence(inputs: dict[str, Path]) -> None:
    text = _build(inputs)["federal"]
    assert "**self-assessment**" in text and "not a CMS certification" in text
    assert (
        "| NIST SP 800-53 (Moderate) | SC-28 Protection of information at rest | "
        "Partially implemented |" in text
    )
    assert (
        "| CMS ARC-AMPE | Exchange/Medicaid E&E security and privacy baseline | "
        "Partially implemented |" in text
    )
    assert "42 CFR 433.112(b)" in text
    assert "| Backend tests (real PostgreSQL) | 247 run, 0 failed, 0 errors, 1 skipped |" in text
    assert "| Backend coverage (gate 95%) | 99.0% lines, 90.0% branches |" in text
    assert "| Frontend coverage (gate 95%) | 100.0% lines, 97.5% branches |" in text
    assert "| Dependency audit (pip-audit, npm audit) | pass |" in text
    assert "| Local deployment smoke checks | 13 passed |" in text
    ctx = _ctx()
    implemented = sum(1 for c in ctx["controls"] if c["status"] == "implemented")
    assert f"Implemented: {implemented}" in text


def test_federal_report_without_measurements(inputs: dict[str, Path]) -> None:
    inputs["scans"].unlink()
    inputs["smoke"].unlink()
    (inputs["fe"] / "coverage" / "coverage-summary.json").unlink()
    text = _build(inputs)["federal"]
    assert "| Secret scan (gitleaks, full history) | not run |" in text
    assert "| Local deployment smoke checks | not run |" in text
    assert "Frontend coverage" not in text
    assert "| Frontend tests (incl. axe-core accessibility) | 16 run, 0 failed |" in text


# -- technical -------------------------------------------------------------------------------


def test_technical_report(inputs: dict[str, Path]) -> None:
    text = _build(inputs)["technical"]
    assert "## Open work in Phase 1: People core" in text
    assert "Income evidence (in progress)" in text
    assert "Audit logging\n" in text
    assert "| 0005 | Person-centric, bitemporal data model" in text  # real ADRs from docs/adr
    assert "| 0000 |" not in text
    assert "| [#75](https://example.test/pull/75) | feat(facts): registry | 2026-12-11 |" in text
    assert "| [#72](https://github.com/WordenPond/ri-eligibility/pull/72) |" in text


def test_technical_report_when_every_phase_is_complete(inputs: dict[str, Path]) -> None:
    gh = _github()
    for m in gh["milestones"]:
        m["closed"], m["open"] = m["closed"] + m["open"], 0
    inputs["gh"].write_text(json.dumps(gh))
    texts = _build(inputs)
    assert "## Open work" not in texts["technical"]
    assert "Current phase" not in texts["executive"]


# -- parsers ---------------------------------------------------------------------------------


def test_phase_status() -> None:
    assert report.phase_status({"open": 0, "closed": 3}) == "Complete"
    assert report.phase_status({"open": 1, "closed": 3}) == "In progress"
    assert report.phase_status({"open": 4, "closed": 0}) == "Not started"
    assert report.phase_status({"open": 0, "closed": 0}) == "Not started"


def test_junit_single_suite_and_missing(tmp_path: Path) -> None:
    path = tmp_path / "j.xml"
    path.write_text('<testsuite tests="5" failures="1" errors="0" skipped="2"/>')
    assert report.parse_junit(path) == {"tests": 5, "failures": 1, "errors": 0, "skipped": 2}
    assert report.parse_junit(tmp_path / "missing.xml") is None


def test_coverage_without_branches(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"totals": {"covered_lines": 1, "num_statements": 3}}))
    assert report.parse_coverage_py(path) == {"line_pct": 33.33, "branch_pct": 100.0}


def test_smoke_failure_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "s"
    path.write_text("✓ one\n✓ two\n✗ three\n")
    assert report.parse_smoke(path) == {"passed": 2, "ok": False}


def test_adr_without_status(tmp_path: Path) -> None:
    (tmp_path / "0009-thing.md").write_text("# ADR 0009: Thing\n\nNo status line.\n")
    (tmp_path / "README.md").write_text("# index\n")
    (tmp_path / "0000-template.md").write_text("# NNNN. Title\n\n- Status: Proposed\n")
    (tmp_path / "0010-other.md").write_text("# 0010. Other thing\n\n- Status: Accepted (2026)\n")
    assert report.parse_adrs(tmp_path) == [
        {"number": "0009", "title": "Thing", "status": "Unknown"},
        {"number": "0010", "title": "Other thing", "status": "Accepted"},
    ]


def test_collect_github_shapes_gh_output() -> None:
    calls: list[list[str]] = []

    def fake(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[1] == "api":
            return json.dumps(
                [
                    {
                        "number": 2,
                        "title": "B",
                        "state": "open",
                        "open_issues": 1,
                        "closed_issues": 0,
                    },
                    {
                        "number": 1,
                        "title": "A",
                        "state": "closed",
                        "open_issues": 0,
                        "closed_issues": 3,
                    },
                ]
            )
        if cmd[1] == "issue":
            return json.dumps(
                [
                    {
                        "number": 5,
                        "title": "x",
                        "state": "OPEN",
                        "milestone": None,
                        "labels": [{"name": "z"}, {"name": "a"}],
                        "closedAt": None,
                    },
                ]
            )
        return json.dumps(
            [
                {"number": 1, "title": "old", "mergedAt": "2026-01-01T00:00:00Z", "url": "u1"},
                {"number": 2, "title": "new", "mergedAt": "2026-02-01T00:00:00Z", "url": "u2"},
            ]
        )

    gh = report.collect_github(fake)
    assert [m["title"] for m in gh["milestones"]] == ["A", "B"]
    assert gh["milestones"][0] == {
        "number": 1,
        "title": "A",
        "state": "closed",
        "open": 0,
        "closed": 3,
    }
    assert gh["issues"] == [
        {
            "number": 5,
            "title": "x",
            "state": "open",
            "milestone": None,
            "labels": ["a", "z"],
            "closedAt": None,
        }
    ]
    assert [p["number"] for p in gh["prs"]] == [2, 1]
    assert [c[:2] for c in calls] == [["gh", "api"], ["gh", "issue"], ["gh", "pr"]]


def test_main_collects_live_when_no_saved_data(inputs: dict[str, Path]) -> None:
    gh = _github()

    def fake(cmd: list[str]) -> str:
        if cmd[0] == "git":
            return "def5678\n"
        if cmd[1] == "api":
            return json.dumps(
                [
                    {
                        "number": m["number"],
                        "title": m["title"],
                        "state": m["state"],
                        "open_issues": m["open"],
                        "closed_issues": m["closed"],
                    }
                    for m in gh["milestones"]
                ]
            )
        if cmd[1] == "issue":
            return json.dumps(
                [
                    {
                        **i,
                        "state": i["state"].upper(),
                        "milestone": {"title": i["milestone"]} if i["milestone"] else None,
                        "labels": [{"name": n} for n in i["labels"]],
                    }
                    for i in gh["issues"]
                ]
            )
        return json.dumps(gh["prs"])

    argv = [
        a
        for a in _argv(inputs)
        if a not in ("--github-json", str(inputs["gh"]), "--commit", "abc1234", "--now", NOW)
    ]
    assert report.main(argv, fake) == 0
    data = json.loads((inputs["out"] / "data.json").read_text())
    assert data["commit"] == "def5678"
    assert data["generated_at"].endswith("+00:00")
    assert len(data["issues"]) == 4


def test_context_file_is_complete() -> None:
    ctx = _ctx()
    assert set(ctx) >= {
        "project",
        "phases",
        "programs",
        "controls",
        "federal_conditions",
        "decisions",
        "risks",
        "next",
        "mutation",
    }
    for c in ctx["controls"] + ctx["federal_conditions"]:
        assert c["status"] in report.STATUS_MARK
    for prog in ctx["programs"]:
        assert prog["phase"] in ctx["phases"]


def test_current_phase_skips_parked_items_in_earlier_phases() -> None:
    data = {"milestones": [
        {"title": "P0", "open": 1, "closed": 10},  # one blocked item left
        {"title": "P1", "open": 3, "closed": 5},
        {"title": "P2", "open": 4, "closed": 0},
    ]}
    cur = report.current_phase(data)
    assert cur is not None and cur["title"] == "P1"
    data["milestones"][1]["closed"] = 0
    cur = report.current_phase(data)
    assert cur is not None and cur["title"] == "P0"
    fresh = {"milestones": [{"title": "A", "open": 2, "closed": 0},
                            {"title": "B", "open": 2, "closed": 0}]}
    cur = report.current_phase(fresh)
    assert cur is not None and cur["title"] == "A"
    assert report.current_phase({"milestones": [{"title": "A", "open": 0, "closed": 1}]}) is None


def test_current_phase_moves_past_a_completed_phase() -> None:
    # Phase 1 just finished while Phase 0 keeps a parked item: the next phase is current.
    data = {"milestones": [
        {"title": "P0", "open": 2, "closed": 11},
        {"title": "P1", "open": 0, "closed": 14},
        {"title": "P2", "open": 7, "closed": 0},
        {"title": "P3", "open": 4, "closed": 0},
    ]}
    cur = report.current_phase(data)
    assert cur is not None and cur["title"] == "P2"
    data["milestones"][3]["closed"] = 1  # work already under way further on
    cur = report.current_phase(data)
    assert cur is not None and cur["title"] == "P3"
    # The last phase complete with an earlier one parked: fall back to the parked one.
    tail = {"milestones": [{"title": "A", "open": 1, "closed": 3},
                           {"title": "B", "open": 0, "closed": 2}]}
    cur = report.current_phase(tail)
    assert cur is not None and cur["title"] == "A"


@pytest.mark.parametrize(
    ("title", "plain"),
    [
        ("feat(facts): versioned registry", "Versioned registry"),
        ("fix!: urgent change", "Urgent change"),
        ("chore(deps)!: bump", "Bump"),
        ("Plain title already", "Plain title already"),
        ("docs: ", ""),
    ],
)
def test_plain_title(title: str, plain: str) -> None:
    assert report.plain_title(title) == plain


def test_technical_lists_open_work_in_every_active_phase(inputs: dict[str, Path]) -> None:
    gh = _github()
    gh["milestones"][0]["open"] = 1
    gh["issues"].append({"number": 10, "title": "Hosting decision", "state": "open",
                         "milestone": "Phase 0: Foundation", "labels": ["blocked"],
                         "closedAt": None})
    inputs["gh"].write_text(json.dumps(gh))
    texts = _build(inputs)
    assert "## Open work in Phase 0: Foundation" in texts["technical"]
    assert "Hosting decision (blocked)" in texts["technical"]
    assert "## Open work in Phase 1: People core" in texts["technical"]
    assert "**Current phase:** Phase 1: People core" in texts["executive"]
