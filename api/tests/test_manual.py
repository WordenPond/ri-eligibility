"""The generated policy manual (#27)."""

import posixpath
import re
import textwrap
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel

from app.golden import load_cases
from app.manual import __main__ as cli
from app.manual import parameter_table, render_site
from app.params import (
    Citation,
    DecimalLoader,
    ParameterFile,
    Provenance,
    Unit,
    format_value,
    load_tree,
)
from app.rules import (
    Criterion,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    rule,
)

CITE = Citation(source="Test regulation <5>", url="https://example.org/reg?a=1&b=2")


class Household(BaseModel):
    size: int


def _registry() -> RuleRegistry:
    registry = RuleRegistry()
    common = {
        "id": "toy.gross",
        "program": Program.SNAP,
        "citation": CITE,
        "relevant_date": RelevantDate.BENEFIT_MONTH,
        "reasons": {"TOY-2": "Second reason", "TOY-1": "Income over the <limit>"},
        "registry": registry,
    }

    @rule(version=1, effective=date(2020, 1, 1), until=date(2024, 10, 1), **common)  # type: ignore[arg-type]
    def gross_v1(ctx: RuleContext, hh: Household) -> Criterion:
        """Gross income test (before 2024)"""
        return Criterion("x", Outcome.PASS)

    @rule(version=2, effective=date(2024, 10, 1), **common)  # type: ignore[arg-type]
    def gross_v2(ctx: RuleContext, hh: Household) -> Criterion:
        """Gross income test

        Compares gross monthly income with 130 percent of the poverty guideline.

        Households with an elderly or disabled member skip this test & go to <net>.
        """
        return Criterion("x", Outcome.PASS)

    @rule(
        id="toy.size",
        version=1,
        program=Program.COMMON,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.APPLICATION_DATE,
        registry=registry,
    )
    def size(ctx: RuleContext, hh: Household) -> Criterion:
        """Household size"""
        return Criterion("x", Outcome.PASS)

    return registry


def _parameter(text: str) -> ParameterFile:
    raw = yaml.load(textwrap.dedent(text), Loader=DecimalLoader)  # noqa: S506 (SafeLoader)
    return ParameterFile.model_validate(raw)


KEYED = """
    id: toy.limits
    description: Toy limit by household size
    unit: usd_per_month
    values:
      - effective: 2025-10-01
        value: {1: 1000, 2: 1350.5, 10: 4000}
        citation: {source: "7 CFR 273.9 <a>", url: "https://example.org/x?a=1&b=2"}
        provenance: llm-draft
      - effective: 2026-10-01
        value: 1500
        citation: {source: "7 CFR 273.9", url: "https://example.org/x"}
        provenance: reviewed
        approved_by: Policy <Office>
"""


def test_values_read_the_way_reviewers_write_them() -> None:
    assert format_value(Unit.RATIO, Decimal("0.05")) == "5%"
    assert format_value(Unit.RATIO, Decimal("1.30")) == "130%"
    assert format_value(Unit.RATIO, Decimal("0.075")) == "7.50%"
    assert format_value(Unit.USD_PER_MONTH, Decimal("202.90")) == "$202.90"
    assert format_value(Unit.USD_PER_YEAR, Decimal("15960")) == "$15,960"
    assert format_value(Unit.USD, Decimal("1130000.00")) == "$1,130,000"
    assert format_value(Unit.COUNT, Decimal("3")) == "3"
    assert format_value(Unit.BOOLEAN, True) == "yes"
    assert format_value(Unit.BOOLEAN, False) == "no"
    assert format_value(Unit.TEXT, "monthly") == "monthly"


def test_a_parameter_is_a_decision_table_with_sources_and_status() -> None:
    table = parameter_table(_parameter(KEYED))
    heads = re.findall(r'<th scope="col">([^<]*)</th>', table)
    assert heads == ["From", "Through", "1", "2", "10", "Source", "Status"]  # numeric order
    rows = re.findall(r"<tr><th scope=\"row\">.*?</tr>", table)
    assert len(rows) == 2
    assert rows[0].startswith('<tr><th scope="row">2025-10-01</th><td>2026-09-30</td>')
    assert re.findall(r'<td class="num">([^<]*)</td>', rows[0]) == ["$1,000", "$1,350.50", "$4,000"]
    assert '<a href="https://example.org/x?a=1&amp;b=2" rel="noreferrer">' in rows[0]
    assert "7 CFR 273.9 &lt;a&gt;" in rows[0]
    # A figure that nobody has reviewed carries the same mark as the decisions made with it.
    assert (
        '<td><span class="demo">DEMO MODE</span> '
        '<span class="draft">draft, not reviewed</span></td>'
    ) in rows[0]
    # A single value in a keyed table spans every key; reviewed values name the reviewer.
    assert '<td>until changed</td><td class="num" colspan="3">$1,500</td>' in rows[1]
    assert '<span class="reviewed">reviewed</span> by Policy &lt;Office&gt;' in rows[1]
    assert "DEMO MODE" not in rows[1]
    assert "<caption>toy.limits (dollars a month)</caption>" in table


def test_rules_show_versions_reasons_description_and_cases(tmp_path: Path) -> None:
    (tmp_path / "snap").mkdir()
    (tmp_path / "snap" / "gross.yaml").write_text(
        textwrap.dedent(
            """
            rule: toy.gross
            cases:
              - name: Over the limit <b>
                dates: {benefit_month: 2026-01-01}
                input: {size: 1}
                expect: {outcome: pending_verification, reason_codes: [TOY-2, TOY-1]}
                source: {kind: worked_example, reference: Manual example 3, url: "https://example.org/m"}
                provenance: reviewed
                approved_by: Policy reviewer
              - name: Plain
                dates: {benefit_month: 2026-01-01}
                input: {size: 1}
                expect: {outcome: pass}
                source: {kind: reviewer, reference: Reviewer reading}
                provenance: llm-draft
            """
        ),
        encoding="utf-8",
    )
    site = render_site([], _registry(), load_cases(tmp_path), "abc1234")
    page = site.pages["rules/snap.html"]
    assert '<section id="toy-gross">' in page and "<h2>Gross income test</h2>" in page
    assert "<code>toy.gross</code> · judged on the benefit month" in page
    assert (
        "<p>Compares gross monthly income with 130 percent of the poverty guideline.</p>"
        "<p>Households with an elderly or disabled member skip this test &amp; go to "
        "&lt;net&gt;.</p>"
    ) in page
    versions = re.findall(r'<tr><th scope="row">(\d)</th><td>([^<]*)</td><td>([^<]*)</td>', page)
    assert versions == [("1", "2020-01-01", "2024-09-30"), ("2", "2024-10-01", "until changed")]
    assert "<td>Gross income test (before 2024)</td>" in page
    codes = re.findall(r"<th scope=\"row\"><code>([^<]*)</code></th><td>([^<]*)</td>", page)
    assert codes == [("TOY-1", "Income over the &lt;limit&gt;"), ("TOY-2", "Second reason")]
    assert (
        "<tr><td>Over the limit &lt;b&gt;</td><td>pending verification</td>"
        '<td>TOY-1, TOY-2</td><td><a href="https://example.org/m" rel="noreferrer">'
        'Manual example 3</a></td><td><span class="reviewed">reviewed</span> by Policy '
        "reviewer</td></tr>"
    ) in page
    assert (
        "<tr><td>Plain</td><td>pass</td><td>—</td><td>Reviewer reading</td>"
        '<td><span class="draft">draft, not reviewed</span></td></tr>'
    ) in page
    common = site.pages["rules/common.html"]
    assert "judged on the application date" in common
    assert "This rule gives no reason codes of its own." in common
    assert "No golden cases yet." in common
    index = site.pages["rules/index.html"]
    assert re.findall(r'<li><a href="([a-z_]+)\.html">', index) == ["snap", "common"]
    assert "SNAP</a> (1 rule)</li>" in index and "blocks</a> (1 rule)</li>" in index
    assert "Built from commit <code>abc1234</code>." in index
    assert "rules/msp.html" not in site.pages


def test_the_repository_manual() -> None:
    files = load_tree()
    site = render_site(files, RuleRegistry())
    assert render_site(files, RuleRegistry()).pages == site.pages  # deterministic
    values = [v.provenance for f in files for v in f.values]
    drafts = values.count(Provenance.LLM_DRAFT)
    figures = site.pages["parameters/index.html"]
    assert (
        f"<p>{len(files)} figures with {len(values)} dated values. {drafts} of the values are "
        "drafts that no person has reviewed, marked "
        '<span class="demo">DEMO MODE</span>.</p>'
    ) in figures
    assert '<li><a href="federal.ssi.html">federal.ssi</a> (4 figures)</li>' in figures
    assert '<li><a href="federal.msp.html">federal.msp</a> (1 figure)</li>' in figures
    ssi = site.pages["parameters/federal.ssi.html"]
    assert '<section id="federal-ssi-federal_benefit_rate">' in ssi
    assert '<td class="num">$1,544</td><td class="num">$1,029</td>' in ssi  # couple, individual
    magi = site.pages["parameters/magi.html"]
    assert '<td class="num">5%</td>' in magi
    assert "No program rules have been written yet." in site.pages["rules/index.html"]
    assert "Built from commit" not in site.pages["index.html"]
    for path, page in site.pages.items():
        if not path.endswith(".html"):
            continue
        assert page.startswith('<!DOCTYPE html>\n<html lang="en">'), path
        assert "is not an official publication of the State of Rhode Island" in page, path
        assert "<script" not in page and "style=" not in page, path  # strict CSP holds
        # Every link inside the manual resolves to a page that exists.
        for href in re.findall(r'href="([^"#]+)"', page):
            if href.startswith("https://"):
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), href))
            assert target in site.pages, (path, href)


def test_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "site"
    monkeypatch.setenv("RELEASE_REF", "f00dfee")
    for name in ("DATABASE_URL", "SECRET_KEY", "PII_KEYS", "BLIND_INDEX_KEY"):
        monkeypatch.delenv(name, raising=False)  # rendering needs no secrets
    assert cli.main(["build", str(out)]) == 0
    assert capsys.readouterr().out.startswith("manual: ")
    index = (out / "index.html").read_text(encoding="utf-8")
    assert index.startswith("<!DOCTYPE html>") and "<code>f00dfee</code>" in index
    assert (out / "parameters" / "federal.fpl.html").is_file()
    assert (out / "manual.css").is_file()
    assert cli.main(["build"]) == 2
    assert "usage: python -m app.manual build OUT" in capsys.readouterr().err
