"""A report that was run, as a worksheet to enter it from (ADR 0012, #334):
docs/architecture/reports.md. CSV, with the form's own line numbers: CMS's and FNS's portals are
typed into, and no file format to upload was found (research 07 section 8)."""

import csv
import io
from datetime import datetime
from typing import Literal

from app.models.report_run import ReportRun
from app.notices.snap import RHODE_ISLAND
from app.reports.forms import FORMS, Form
from app.reports.small_counts import hidden
from app.schemas.reports import FormOut

type Copy = Literal["agency", "others"]
NOT_SHOWN = "not shown"
DEMO = "DEMO: run on figures nobody has reviewed. Not to be submitted."
FOR_AGENCY = (
    "For the agency the report is for only. It shows small counts, which can point to someone."
)
FOR_OTHERS = (
    "Counts of 1 to {largest} are not shown, nor what they could be worked out from. Don't "
    "give out copies of two reports on one period: what differs between them can be a small count."
)


def form_of(run: ReportRun) -> FormOut:
    return FormOut.model_validate(run.content)


def worksheet(run: ReportRun, largest: int | None) -> str:
    """``largest``: the largest count not to show, for a copy for others. None: the agency's own
    copy, with everything."""
    out, form = form_of(run), FORMS[run.report]
    secret = _secret(out, form, largest) if largest is not None else frozenset()
    texts = {**out.explanations, **(form.notes if largest is not None else {})}
    written = io.StringIO()
    rows = csv.writer(written)
    if run.demo:
        rows.writerow([DEMO])
    rows.writerow([out.disclaimer])
    rows.writerow([FOR_AGENCY if largest is None else FOR_OTHERS.format(largest=largest)])
    rows.writerow([])
    rows.writerow(["Report", form.title])
    rows.writerow(["Edition", out.edition])
    rows.writerow(["Source", out.source])
    rows.writerow(["Period", f"{out.since} to {out.until}"])
    rows.writerow(["Counts what was recorded by", _moment(out.as_of)])
    rows.writerow(["Run", str(run.id)])
    rows.writerow(["Run at", _moment(run.created_at)])
    if run.updates_id is not None:
        rows.writerow(["In place of run", str(run.updates_id)])
    rows.writerow([])
    rows.writerow(["Line", "Title", "Value", "Note"])
    for f in out.figures:
        value = NOT_SHOWN if f.line in secret else "" if f.value is None else f.value
        why = f.blank or f.note
        rows.writerow([f.line, f.title, value, texts[why] if why else ""])
    return written.getvalue()


def _moment(moment: datetime) -> str:
    return f"{moment.astimezone(RHODE_ISLAND):%Y-%m-%d %H:%M %Z}"


def _secret(out: FormOut, form: Form, largest: int) -> frozenset[str]:
    counts: dict[str, int] = {}
    for f in out.figures:
        if f.value is None or f.line in form.not_counts or f.line in form.medians:
            continue
        if not isinstance(f.value, int):
            raise ValueError(f"line {f.line} is not a count, and the form doesn't say so")
        counts[f.line] = f.value
    found = hidden(counts, form.sums, largest)
    few = {
        median
        for median, of in form.medians.items()
        if 1 <= sum(counts.get(line, 0) for line in of) <= largest
    }
    return found | few
