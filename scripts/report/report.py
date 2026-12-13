#!/usr/bin/env python3
"""Build progress reports for four audiences from live project data.

Usage (normally via ``make report``):
    python3 scripts/report/report.py --out reports/2026-12-11 \
        --api-report api/.report --fe-report frontend/.report \
        --scans reports/.scans --smoke reports/.smoke

Measured data (GitHub milestones/issues/PRs via ``gh``, tests, coverage, scans, smoke checks,
ADR statuses) is collected live; curated framing comes from docs/reports/context.toml.
Standard library only. Every report carries the independent-project disclaimer.
"""

import argparse
import json
import re
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
AUDIENCES = {
    "executive": "Executive and legislative summary",
    "state": "State agency program report",
    "federal": "Federal oversight report",
    "technical": "Technical report",
}
STATUS_MARK = {
    "implemented": "Implemented",
    "partial": "Partially implemented",
    "planned": "Planned",
    "pending-source": "Awaiting source document",
}

Runner = Callable[[list[str]], str]


def _run(cmd: list[str]) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout  # noqa: S603


# -- collection ------------------------------------------------------------------------------


def collect_github(run: Runner = _run) -> dict[str, Any]:
    milestones = json.loads(
        run(["gh", "api", "repos/{owner}/{repo}/milestones?state=all&per_page=100"])
    )
    issues = json.loads(
        run(
            [
                "gh",
                "issue",
                "list",
                "--state",
                "all",
                "--limit",
                "1000",
                "--json",
                "number,title,state,milestone,labels,closedAt",
            ]
        )
    )
    prs = json.loads(
        run(
            [
                "gh",
                "pr",
                "list",
                "--state",
                "merged",
                "--limit",
                "500",
                "--json",
                "number,title,mergedAt,url",
            ]
        )
    )
    return {
        "milestones": [
            {
                "number": m["number"],
                "title": m["title"],
                "state": m["state"],
                "open": m["open_issues"],
                "closed": m["closed_issues"],
            }
            for m in sorted(milestones, key=lambda m: m["number"])
        ],
        "issues": [
            {
                "number": i["number"],
                "title": i["title"],
                "state": i["state"].lower(),
                "milestone": (i.get("milestone") or {}).get("title"),
                "labels": sorted(label["name"] for label in i.get("labels", [])),
                "closedAt": i.get("closedAt"),
            }
            for i in issues
        ],
        "prs": sorted(
            (
                {
                    "number": p["number"],
                    "title": p["title"],
                    "mergedAt": p["mergedAt"],
                    "url": p["url"],
                }
                for p in prs
            ),
            key=lambda p: p["mergedAt"],
            reverse=True,
        ),
    }


def parse_junit(path: Path) -> dict[str, int] | None:
    if not path.exists():
        return None
    root = ET.parse(path).getroot()  # noqa: S314 - our own test output
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for suite in suites:
        for key in total:
            total[key] += int(suite.get(key, 0))
    return total


def parse_coverage_py(path: Path) -> dict[str, float] | None:
    if not path.exists():
        return None
    t = json.loads(path.read_text())["totals"]
    return {
        "line_pct": _pct(t["covered_lines"], t["num_statements"]),
        "branch_pct": _pct(t.get("covered_branches", 0), t.get("num_branches", 0)),
    }


def parse_vitest(results: Path, summary: Path) -> dict[str, Any] | None:
    if not results.exists():
        return None
    r = json.loads(results.read_text())
    out: dict[str, Any] = {
        "tests": r["numTotalTests"],
        "failures": r["numFailedTests"],
        "skipped": r.get("numPendingTests", 0) + r.get("numTodoTests", 0),
    }
    if summary.exists():
        total = json.loads(summary.read_text())["total"]
        out["line_pct"] = float(total["lines"]["pct"])
        out["branch_pct"] = float(total["branches"]["pct"])
    return out


def parse_key_values(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
    return {k.strip(): v.strip() for k, v in pairs}


def parse_smoke(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    text = path.read_text()
    passed = re.search(r"All (\d+) smoke checks passed", text)
    if passed:
        return {"passed": int(passed.group(1)), "ok": True}
    return {"passed": text.count("✓"), "ok": False}


def parse_adrs(adr_dir: Path) -> list[dict[str, str]]:
    adrs = []
    for path in sorted(adr_dir.glob("[0-9][0-9][0-9][0-9]-*.md")):
        lines = path.read_text().splitlines()
        title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), path.stem)
        status = next(
            (ln.split(":", 1)[1].strip() for ln in lines if ln.startswith("- Status:")),
            "Unknown",
        )
        number = path.name[:4]
        if number == "0000":  # the ADR template, not a decision
            continue
        title = re.sub(rf"^(ADR )?{number}[.:]\s*", "", title)
        adrs.append({"number": number, "title": title, "status": status.split(" ")[0]})
    return adrs


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 2) if whole else 100.0


# -- shared rendering ----------------------------------------------------------------------


def _header(audience: str, data: dict[str, Any], ctx: dict[str, Any]) -> list[str]:
    p = ctx["project"]
    return [
        f"# {p['name']}: {AUDIENCES[audience]}",
        "",
        f"Report date: {data['generated_at'][:10]} · Source: [{p['repo']}]({p['repo']}) at "
        f"`{data['commit']}` · License: {p['license']}",
        "",
        f"> **{p['disclaimer']}**",
        "",
    ]


def phase_status(m: dict[str, Any]) -> str:
    if m["open"] == 0 and m["closed"] > 0:
        return "Complete"
    if m["closed"] > 0:
        return "In progress"
    return "Not started"


def _bar(done: int, total: int, width: int = 10) -> str:
    filled = round(width * done / total) if total else 0
    return "█" * filled + "░" * (width - filled)


def _phase_rows(data: dict[str, Any], ctx: dict[str, Any]) -> list[str]:
    rows = ["| Phase | What it delivers | Progress | Status |", "|---|---|---|---|"]
    for m in data["milestones"]:
        total = m["open"] + m["closed"]
        desc = ctx["phases"].get(m["title"], "")
        rows.append(
            f"| {m['title']} | {desc} | {_bar(m['closed'], total)} {m['closed']} of {total} "
            f"| {phase_status(m)} |"
        )
    return rows


def _open_in(data: dict[str, Any], milestone: str) -> list[dict[str, Any]]:
    return sorted(
        (i for i in data["issues"] if i["milestone"] == milestone and i["state"] == "open"),
        key=lambda i: i["number"],
    )


def current_phase(data: dict[str, Any]) -> dict[str, Any] | None:
    """The phase work is in now. Earlier phases may still hold parked or blocked items, so:
    the furthest started, unfinished phase after the last complete one; else the phase right
    after the last complete one; else the furthest started unfinished phase; else the first
    unfinished phase."""
    milestones = data["milestones"]
    complete = [i for i, m in enumerate(milestones) if phase_status(m) == "Complete"]
    later = milestones[complete[-1] + 1 :] if complete else []
    started_later = [m for m in later if m["closed"] > 0]
    if started_later:
        return started_later[-1]
    if later:
        return later[0]
    unfinished = [m for m in milestones if phase_status(m) != "Complete"]
    started = [m for m in unfinished if m["closed"] > 0]
    if started:
        return started[-1]
    return unfinished[0] if unfinished else None


def plain_title(title: str) -> str:
    """'feat(facts): versioned registry' -> 'Versioned registry' for non-technical readers."""
    text = re.sub(r"^[a-z]+(\([^)]*\))?!?:\s*", "", title)
    return text[:1].upper() + text[1:]


def _quality_line(data: dict[str, Any]) -> str:
    parts = []
    b, f = data.get("backend"), data.get("frontend")
    if b:
        ok = b["tests"] - b["failures"] - b["errors"] - b["skipped"]
        parts.append(f"{ok} of {b['tests']} backend tests passing")
    if f:
        parts.append(
            f"{f['tests'] - f['failures'] - f['skipped']} of {f['tests']} frontend tests passing"
        )
    mutation = data["mutation_totals"]
    if mutation["total"]:
        parts.append(
            f"{mutation['caught']} of {mutation['total']} deliberate code-breaks caught by tests"
        )
    smoke = data.get("smoke")
    if smoke:
        parts.append(
            f"local deployment smoke checks: {smoke['passed']} passed"
            + ("" if smoke["ok"] else " (with failures)")
        )
    return "; ".join(parts) + "." if parts else "Quality data not collected for this report."


def _recent_prs(data: dict[str, Any], days: int) -> list[dict[str, Any]]:
    cutoff = datetime.fromisoformat(data["generated_at"]) - timedelta(days=days)
    return [p for p in data["prs"] if datetime.fromisoformat(p["mergedAt"]) >= cutoff]


def _issue_ref(n: int, ctx: dict[str, Any]) -> str:
    return f"[#{n}]({ctx['project']['repo']}/issues/{n})"


# -- audiences -------------------------------------------------------------------------------


def render_executive(data: dict[str, Any], ctx: dict[str, Any]) -> str:
    out = _header("executive", data, ctx)
    done = sum(m["closed"] for m in data["milestones"])
    total = sum(m["open"] + m["closed"] for m in data["milestones"])
    cur = current_phase(data)
    out += ["## At a glance", "", ctx["project"]["summary"], ""]
    out.append(
        f"- **Overall:** {done} of {total} planned work items complete across "
        f"{len(data['milestones'])} phases."
    )
    if cur:
        out.append(f"- **Current phase:** {cur['title']}: {ctx['phases'].get(cur['title'], '')}")
    out.append(f"- **Quality:** {_quality_line(data)}")
    out += ["", "## Progress by phase", "", *_phase_rows(data, ctx), ""]
    recent = _recent_prs(data, 30)
    out += ["## Completed in the last 30 days", ""]
    out += [f"- {plain_title(p['title'])} ([#{p['number']}]({p['url']}))" for p in recent] or [
        "- No changes merged in this period."
    ]
    out += ["", "## Decisions needed", "", "| Decision | Why it matters | Issue |", "|---|---|---|"]
    out += [
        f"| {d['title']} | {d['why']} | {_issue_ref(d['issue'], ctx)} |" for d in ctx["decisions"]
    ]
    out += ["", "## Key risks", "", "| Risk | Mitigation |", "|---|---|"]
    out += [f"| {r['risk']} | {r['mitigation']} |" for r in ctx["risks"]]
    out += ["", "## Looking ahead", ""]
    for n in ctx["next"]:
        out += [f"**{n['horizon']}** (targets, not commitments)", ""]
        out += [f"- {item}" for item in n["items"]]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_state(data: dict[str, Any], ctx: dict[str, Any]) -> str:
    out = _header("state", data, ctx)
    out += [
        "## Program coverage",
        "",
        "No real eligibility determinations are produced yet. They need policy figures that a "
        "person has reviewed, and every figure is still an unreviewed draft. Demonstrations with "
        "made-up households use the drafts and are labeled DEMO MODE. What exists today is built "
        "to the cited requirements below.",
        "",
    ]
    milestones = {m["title"]: m for m in data["milestones"]}
    for prog in ctx["programs"]:
        m = milestones.get(prog["phase"])
        progress = f"{m['closed']} of {m['open'] + m['closed']} items" if m else "not scheduled"
        out += [f"### {prog['name']}", "", f"Delivery phase: {prog['phase']} ({progress}).", ""]
        out += ["**In place:**", ""] + [f"- {b}" for b in prog["built"]] + [""]
        out += ["**Next:**", ""] + [f"- {n}" for n in prog["next"]] + [""]
    research = sorted(
        (
            i
            for i in data["issues"]
            if "needs-policy-research" in i["labels"] and i["state"] == "open"
        ),
        key=lambda i: i["number"],
    )
    out += [
        "## Open policy questions",
        "",
        "The project codes no unsourced figure. Where public sources conflict or are missing, "
        "the question is tracked here until resolved with a citation.",
        "",
        "| Issue | Question |",
        "|---|---|",
    ]
    out += [f"| {_issue_ref(i['number'], ctx)} | {i['title']} |" for i in research] or [
        "| none | All policy questions resolved |"
    ]
    out += ["", "## Delivery schedule", "", *_phase_rows(data, ctx), ""]
    return "\n".join(out).rstrip() + "\n"


def _status_counts(rows: list[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return ", ".join(f"{STATUS_MARK[s]}: {n}" for s, n in sorted(counts.items()))


def render_federal(data: dict[str, Any], ctx: dict[str, Any]) -> str:
    out = _header("federal", data, ctx)
    out += [
        "This is a maintainer **self-assessment**. It is not a CMS certification, an FNS "
        "approval, or a security authorization.",
        "",
        "## Development progress",
        "",
        "| Phase | Progress | Status |",
        "|---|---|---|",
    ]
    for m in data["milestones"]:
        out.append(
            f"| {m['title']} | {m['closed']} of {m['open'] + m['closed']} | {phase_status(m)} |"
        )
    out += [
        "",
        "## Security and privacy controls",
        "",
        f"Summary: {_status_counts(ctx['controls'])}.",
        "",
        "| Framework | Control | Status | Evidence |",
        "|---|---|---|---|",
    ]
    out += [
        f"| {c['framework']} | {c['control']} | {STATUS_MARK[c['status']]} | {c['evidence']} |"
        for c in ctx["controls"]
    ]
    out += [
        "",
        "## Enhanced-funding conditions for Medicaid IT (42 CFR 433.112(b))",
        "",
        "| Condition | Status | Evidence |",
        "|---|---|---|",
    ]
    out += [
        f"| {c['condition']} | {STATUS_MARK[c['status']]} | {c['evidence']} |"
        for c in ctx["federal_conditions"]
    ]
    out += ["", "## Test evidence", "", *_quality_table(data), ""]
    return "\n".join(out).rstrip() + "\n"


def _quality_table(data: dict[str, Any]) -> list[str]:
    rows = ["| Measure | Result |", "|---|---|"]
    b, f = data.get("backend"), data.get("frontend")
    if b:
        rows.append(
            f"| Backend tests (real PostgreSQL) | {b['tests']} run, {b['failures']} "
            f"failed, {b['errors']} errors, {b['skipped']} skipped |"
        )
    if data.get("backend_coverage"):
        c = data["backend_coverage"]
        rows.append(
            f"| Backend coverage (gate 95%) | {c['line_pct']}% lines, {c['branch_pct']}% branches |"
        )
    if f:
        rows.append(
            f"| Frontend tests (incl. axe-core accessibility) | {f['tests']} run, "
            f"{f['failures']} failed |"
        )
        if "line_pct" in f:
            rows.append(
                f"| Frontend coverage (gate 95%) | {f['line_pct']}% lines, "
                f"{f['branch_pct']}% branches |"
            )
    mt = data["mutation_totals"]
    if mt["total"]:
        rows.append(
            f"| Mutation checks (deliberate code breaks caught) | {mt['caught']} of {mt['total']} |"
        )
    for key, label in (
        ("dependency_audit", "Dependency audit (pip-audit, npm audit)"),
        ("secret_scan", "Secret scan (gitleaks, full history)"),
    ):
        rows.append(f"| {label} | {data['scans'].get(key, 'not run')} |")
    smoke = data.get("smoke")
    rows.append(
        "| Local deployment smoke checks | "
        + (
            f"{smoke['passed']} passed" + ("" if smoke["ok"] else ", with failures")
            if smoke
            else "not run"
        )
        + " |"
    )
    return rows


def render_technical(data: dict[str, Any], ctx: dict[str, Any]) -> str:
    out = _header("technical", data, ctx)
    out += ["## Quality", "", *_quality_table(data), ""]
    out += ["### Mutation checks by pull request", "", "| PR | Area | Caught |", "|---|---|---|"]
    out += [
        f"| [#{m['pr']}]({ctx['project']['repo']}/pull/{m['pr']}) | {m['area']} | "
        f"{m['caught']} of {m['total']} |"
        for m in ctx.get("mutation", [])
    ]
    for m in data["milestones"]:
        if phase_status(m) != "In progress":
            continue
        out += ["", f"## Open work in {m['title']}", ""]
        for i in _open_in(data, m["title"]):
            tag = " (in progress)" if "in-progress" in i["labels"] else ""
            blocked = " (blocked)" if "blocked" in i["labels"] else ""
            out.append(f"- {_issue_ref(i['number'], ctx)} {i['title']}{tag}{blocked}")
    out += ["", "## Architecture decisions", "", "| ADR | Title | Status |", "|---|---|---|"]
    out += [f"| {a['number']} | {a['title']} | {a['status']} |" for a in data["adrs"]]
    out += ["", "## Merged pull requests", "", "| PR | Title | Merged |", "|---|---|---|"]
    out += [
        f"| [#{p['number']}]({p['url']}) | {p['title']} | {p['mergedAt'][:10]} |"
        for p in data["prs"]
    ]
    return "\n".join(out).rstrip() + "\n"


RENDERERS = {
    "executive": render_executive,
    "state": render_state,
    "federal": render_federal,
    "technical": render_technical,
}


# -- assembly --------------------------------------------------------------------------------


def build_data(args: argparse.Namespace, ctx: dict[str, Any], run: Runner = _run) -> dict[str, Any]:
    data: dict[str, Any] = (
        json.loads(Path(args.github_json).read_text()) if args.github_json else collect_github(run)
    )
    api, fe = Path(args.api_report), Path(args.fe_report)
    data["backend"] = parse_junit(api / "junit.xml")
    data["backend_coverage"] = parse_coverage_py(api / "coverage.json")
    data["frontend"] = parse_vitest(fe / "vitest.json", fe / "coverage" / "coverage-summary.json")
    data["scans"] = parse_key_values(Path(args.scans))
    data["smoke"] = parse_smoke(Path(args.smoke))
    data["adrs"] = parse_adrs(Path(args.adr_dir))
    mutation = ctx.get("mutation", [])
    data["mutation_totals"] = {
        "caught": sum(m["caught"] for m in mutation),
        "total": sum(m["total"] for m in mutation),
    }
    data["generated_at"] = args.now or datetime.now(UTC).isoformat(timespec="seconds")
    data["commit"] = args.commit or run(["git", "rev-parse", "--short", "HEAD"]).strip()
    return data


def write_reports(out_dir: Path, data: dict[str, Any], ctx: dict[str, Any]) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for audience, render in RENDERERS.items():
        path = out_dir / f"{audience}.md"
        path.write_text(render(data, ctx))
        written.append(path)
    (out_dir / "data.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    index = [f"# Progress reports {data['generated_at'][:10]}", ""]
    index += [f"- [{AUDIENCES[a]}]({a}.md)" for a in RENDERERS]
    (out_dir / "README.md").write_text("\n".join(index) + "\n")
    return written


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", required=True)
    p.add_argument("--context", default=str(ROOT / "docs/reports/context.toml"))
    p.add_argument("--adr-dir", default=str(ROOT / "docs/adr"))
    p.add_argument("--api-report", default=str(ROOT / "api/.report"))
    p.add_argument("--fe-report", default=str(ROOT / "frontend/.report"))
    p.add_argument("--scans", default=str(ROOT / "reports/.scans"))
    p.add_argument("--smoke", default=str(ROOT / "reports/.smoke"))
    p.add_argument("--github-json", help="use saved GitHub data instead of calling gh")
    p.add_argument("--now", help=argparse.SUPPRESS)
    p.add_argument("--commit", help=argparse.SUPPRESS)
    return p.parse_args(argv)


def main(argv: list[str], run: Runner = _run) -> int:
    args = parse_args(argv)
    ctx = tomllib.loads(Path(args.context).read_text())
    data = build_data(args, ctx, run)
    for path in write_reports(Path(args.out), data, ctx):
        print(path)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
