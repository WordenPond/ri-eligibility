"""The policy manual: a static site generated from parameters, rules and golden cases (#27).

For people who review policy but do not read code. Every figure appears as a decision table
(DMN-style: one row per effective period, one column per key such as household size or region)
with its citation and review status. Every rule shows its versions, effective periods, the date
it is judged on, its citation, its reason codes and the golden cases that pin it down.

``render_site`` is pure: same inputs, same pages, so the output can be tested and diffed. The
site has no JavaScript and loads nothing from elsewhere; it is served read-only at ``/manual/``.
"""

import inspect
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from html import escape
from typing import Any

from app.golden import GoldenCase
from app.params import (
    ParameterFile,
    ParameterValue,
    Provenance,
    Unit,
    format_value,
    periods,
)
from app.rules import Program, RuleDef, RuleRegistry

PROGRAM_NAMES = {
    Program.MAGI_MEDICAID: "Medicaid and CHIP (MAGI)",
    Program.NON_MAGI_MEDICAID: "Medicaid (aged, blind and disabled; long-term care)",
    Program.MSP: "Medicare Savings Programs",
    Program.PART_D_LIS: "Part D Extra Help",
    Program.SNAP: "SNAP",
    Program.COMMON: "Shared building blocks",
}
NOTICE = (
    "This manual is generated from the ri-eligibility open-source project. It is independent "
    "and is not an official publication of the State of Rhode Island, CMS or FNS. Figures marked "
    "<strong>DEMO MODE</strong> are drafts that no person has checked against their source yet. "
    "They are for demonstrations only, and no real decision may use them."
)
# Look and feel after the RI.gov portal, darkened where it fails WCAG AA (#288, ADR 0009;
# docs/style-guides/ri-gov/). Same values as frontend/src/index.css.
STYLE = """
body{font-family:sans-serif;max-width:72rem;margin:0 auto;padding:1rem 1.5rem;
color:#222527;line-height:1.7;letter-spacing:.01em}
h1,h2,h3{font-family:"Open Sans",Verdana,Helvetica,sans-serif;font-weight:600;color:#0f3b61;
line-height:1.5}
h1{border-bottom:2px solid #03355e;padding-bottom:.25rem}
a{color:#06478c}
a:hover{color:#b9342f}
:focus-visible{outline:3px solid #12768e;outline-offset:2px}
nav{font-size:.95rem;margin-bottom:1rem}
.notice{border-left:4px solid #8a5a00;background:#fff8e6;padding:.5rem 1rem}
table{border-collapse:collapse;margin:.5rem 0 1.5rem;font-variant-numeric:tabular-nums}
caption{text-align:left;font-weight:600;padding:.25rem 0}
th,td{border:1px solid #9a9a9a;padding:.3rem .6rem;text-align:left;vertical-align:top}
thead th{background:#eaeaea}
td.num{text-align:right}
.draft{background:#fde2e1;color:#7a1a14;padding:0 .4rem;border-radius:.25rem;font-size:.85rem}
.demo{background:#4c1d95;color:#fff;font-weight:700;padding:0 .4rem;border-radius:.25rem;
font-size:.85rem;white-space:nowrap}
.reviewed{background:#e3f4e1;color:#1d5a17;padding:0 .4rem;border-radius:.25rem;font-size:.85rem}
code{font-size:.9em}
footer{margin-top:3rem;font-size:.85rem;color:#4a4a4a}
"""


@dataclass(frozen=True)
class Site:
    pages: dict[str, str]  # path under the site root -> HTML


def _page(title: str, body: str, depth: int, ref: str | None) -> str:
    up = "../" * depth
    built = f"Built from commit <code>{escape(ref)}</code>. " if ref else ""
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escape(title)} · Policy manual</title>\n"
        f'<link rel="stylesheet" href="{up}manual.css">\n</head>\n<body>\n'
        f'<nav aria-label="Manual"><a href="{up}index.html">Policy manual</a> · '
        f'<a href="{up}parameters/index.html">Figures</a> · '
        f'<a href="{up}rules/index.html">Rules</a></nav>\n'
        f'<main>\n<h1>{escape(title)}</h1>\n<p class="notice" role="note">{NOTICE}</p>\n'
        f"{body}\n</main>\n<footer>{built}Generated from the parameter files, rule "
        "declarations and golden cases in the repository.</footer>\n</body>\n</html>\n"
    )


# -- formatting --------------------------------------------------------------------------


UNIT_NAMES = {
    Unit.RATIO: "percentage",
    Unit.USD: "dollars",
    Unit.USD_PER_MONTH: "dollars a month",
    Unit.USD_PER_YEAR: "dollars a year",
    Unit.COUNT: "count",
    Unit.MONTHS: "months",
    Unit.DAYS: "days",
    Unit.BOOLEAN: "yes or no",
    Unit.TEXT: "text",
}


def _key_order(key: str) -> tuple[int, Decimal | int, str]:
    try:
        return (0, Decimal(key), key)
    except ArithmeticError:
        return (1, 0, key)


def _period(start: date, end: date | None) -> tuple[str, str]:
    last = (end - timedelta(days=1)).isoformat() if end else "until changed"
    return start.isoformat(), last


def _status(value: ParameterValue | GoldenCase) -> str:
    if value.provenance is Provenance.LLM_DRAFT:
        demo = '<span class="demo">DEMO MODE</span> ' if isinstance(value, ParameterValue) else ""
        return f'{demo}<span class="draft">draft, not reviewed</span>'
    return f'<span class="reviewed">reviewed</span> by {escape(value.approved_by or "")}'


def _link(source: str, url: str | None) -> str:
    if not url:
        return escape(source)
    return f'<a href="{escape(url)}" rel="noreferrer">{escape(source)}</a>'


# -- parameters --------------------------------------------------------------------------


def parameter_table(parameter: ParameterFile) -> str:
    """One parameter as a decision table: a row per effective period."""
    held = periods(parameter)
    keys = sorted(
        {k for v in held if isinstance(v.value, Mapping) for k in v.value}, key=_key_order
    )
    value_heads = (
        "".join(f'<th scope="col">{escape(k)}</th>' for k in keys)
        if keys
        else '<th scope="col">Value</th>'
    )
    rows = []
    for v in held:
        first, last = _period(v.start, v.end)
        if keys and isinstance(v.value, Mapping):
            cells = "".join(
                f'<td class="num">{format_value(parameter.unit, v.value[k])}</td>'
                if k in v.value
                else "<td>—</td>"
                for k in keys
            )
        else:  # one value (for every key, if other periods are keyed)
            span = f' colspan="{len(keys)}"' if keys else ""
            cells = f'<td class="num"{span}>{format_value(parameter.unit, v.value)}</td>'
        rows.append(
            f'<tr><th scope="row">{first}</th><td>{last}</td>{cells}'
            f"<td>{_link(v.citation.source, str(v.citation.url))}</td><td>{_status(v)}</td></tr>"
        )
    return (
        f"<table>\n<caption>{escape(parameter.id)} ({UNIT_NAMES[parameter.unit]})</caption>\n"
        '<thead><tr><th scope="col">From</th><th scope="col">Through</th>'
        f'{value_heads}<th scope="col">Source</th><th scope="col">Status</th></tr></thead>\n'
        f"<tbody>\n{chr(10).join(rows)}\n</tbody>\n</table>"
    )


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _group(parameter_id: str) -> str:
    return parameter_id.rsplit(".", 1)[0]


def _anchor(text: str) -> str:
    return text.replace(".", "-")


# -- rules -------------------------------------------------------------------------------


def _description(rule_def: RuleDef[Any]) -> str:
    doc = inspect.getdoc(rule_def.func) or ""
    rest = doc.split("\n", 1)[1].strip() if "\n" in doc else ""
    return "".join(f"<p>{escape(p.strip())}</p>" for p in rest.split("\n\n") if p.strip())


def rule_section(versions: list[RuleDef[Any]], cases: list[GoldenCase]) -> str:
    latest = versions[-1]
    rows = "".join(
        f'<tr><th scope="row">{r.version}</th><td>{_period(r.effective, r.until)[0]}</td>'
        f"<td>{_period(r.effective, r.until)[1]}</td><td>{escape(r.title)}</td>"
        f"<td>{_link(r.citation.source, str(r.citation.url))}</td></tr>"
        for r in versions
    )
    reasons = "".join(
        f'<tr><th scope="row"><code>{escape(code)}</code></th><td>{escape(text)}</td></tr>'
        for code, text in sorted(latest.reasons.items())
    )
    reason_table = (
        f'<table><caption>Reason codes</caption><thead><tr><th scope="col">Code</th>'
        f'<th scope="col">Meaning</th></tr></thead><tbody>{reasons}</tbody></table>'
        if reasons
        else "<p>This rule gives no reason codes of its own.</p>"
    )
    case_rows = "".join(
        f"<tr><td>{escape(c.name)}</td><td>{escape(c.expect.outcome.value.replace('_', ' '))}</td>"
        f"<td>{escape(', '.join(sorted(c.expect.reason_codes)) or '—')}</td>"
        f"<td>{_link(c.source.reference, str(c.source.url) if c.source.url else None)}</td>"
        f"<td>{_status(c)}</td></tr>"
        for c in cases
    )
    case_table = (
        '<table><caption>Golden cases</caption><thead><tr><th scope="col">Case</th>'
        '<th scope="col">Expected outcome</th><th scope="col">Reason codes</th>'
        f'<th scope="col">Source of the expectation</th><th scope="col">Status</th></tr></thead>'
        f"<tbody>{case_rows}</tbody></table>"
        if cases
        else "<p>No golden cases yet.</p>"
    )
    judged = latest.relevant_date.value.replace("_", " ")
    return (
        f'<section id="{_anchor(latest.id)}">\n<h2>{escape(latest.title)}</h2>\n'
        f"<p><code>{escape(latest.id)}</code> · judged on the {escape(judged)}</p>\n"
        f"{_description(latest)}\n"
        '<table><caption>Versions</caption><thead><tr><th scope="col">Version</th>'
        '<th scope="col">From</th><th scope="col">Through</th><th scope="col">Title</th>'
        f'<th scope="col">Source</th></tr></thead><tbody>{rows}</tbody></table>\n'
        f"{reason_table}\n{case_table}\n</section>"
    )


# -- the site ----------------------------------------------------------------------------


def render_site(
    parameters: Iterable[ParameterFile],
    registry: RuleRegistry,
    cases: Iterable[GoldenCase] = (),
    release_ref: str | None = None,
) -> Site:
    pages: dict[str, str] = {"manual.css": STYLE.lstrip()}
    files = sorted(parameters, key=lambda f: f.id)
    groups: dict[str, list[ParameterFile]] = defaultdict(list)
    for f in files:
        groups[_group(f.id)].append(f)
    for group, members in groups.items():
        body = "".join(
            f'<section id="{_anchor(f.id)}">\n<h2>{escape(f.description)}</h2>\n'
            f"{parameter_table(f)}\n</section>\n"
            for f in members
        )
        pages[f"parameters/{group}.html"] = _page(f"Figures: {group}", body, 1, release_ref)
    drafts = sum(1 for f in files for v in periods(f) if v.provenance is Provenance.LLM_DRAFT)
    total = sum(len(f.values) for f in files)
    listing = "".join(
        f'<li><a href="{escape(g)}.html">{escape(g)}</a> ({_count(len(m), "figure")})</li>'
        for g, m in groups.items()
    )
    pages["parameters/index.html"] = _page(
        "Figures",
        f"<p>{len(files)} figures with {total} dated values. {drafts} of the values are drafts "
        'that no person has reviewed, marked <span class="demo">DEMO MODE</span>.</p>'
        f"<ul>{listing}</ul>",
        1,
        release_ref,
    )
    by_rule: dict[str, list[GoldenCase]] = defaultdict(list)
    for case in cases:
        by_rule[case.rule].append(case)
    by_program: dict[Program, dict[str, list[RuleDef[Any]]]] = defaultdict(dict)
    for r in registry.all():
        by_program[r.program].setdefault(r.id, []).append(r)
    program_links = []
    for program in Program:
        rules = by_program.get(program)
        if not rules:
            continue
        body = "\n".join(
            rule_section(sorted(v, key=lambda r: r.version), by_rule.get(rid, []))
            for rid, v in sorted(rules.items())
        )
        pages[f"rules/{program.value}.html"] = _page(PROGRAM_NAMES[program], body, 1, release_ref)
        program_links.append(
            f'<li><a href="{program.value}.html">{escape(PROGRAM_NAMES[program])}</a> '
            f"({_count(len(rules), 'rule')})</li>"
        )
    rules_body = (
        f"<ul>{''.join(program_links)}</ul>"
        if program_links
        else "<p>No program rules have been written yet. They arrive program by program; "
        "each will appear here with its versions, citations, reason codes and golden cases.</p>"
    )
    pages["rules/index.html"] = _page("Rules", rules_body, 1, release_ref)
    pages["index.html"] = _page(
        "Policy manual",
        "<p>What the eligibility rules decide, the figures they use, and where each comes "
        'from.</p><ul><li><a href="parameters/index.html">Figures</a>: every threshold, '
        "percentage and amount, by effective period, with its source.</li>"
        '<li><a href="rules/index.html">Rules</a>: each rule, its versions, the law it '
        "implements and the cases that test it.</li></ul>",
        0,
        release_ref,
    )
    return Site(pages)


__all__ = ["Site", "parameter_table", "render_site", "rule_section"]
