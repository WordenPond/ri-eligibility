"""Reads the layout of the T-MSIS Eligible file from CMS's T-MSIS Data Guide (#50).

    make tmsis-layout
    python scripts/tmsis_layout.py api/app/tmsis/layout.json ELG00011   # one segment again

Writes api/app/tmsis/layout.json: for each segment the file writes, every data element in order,
with its size, fixed-length positions, coding requirements and valid values, as the Data Guide's
own pages give them. The pages fill their value tables in the browser, so this reads them in
Chromium (the Playwright image the browser checks use). Run it when CMS publishes a new Data Guide
version, then read the diff: a changed position or value is a change to the file we send.

Only CMS's public pages are read; nothing about anyone is sent.
"""

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

GUIDE = "https://www.medicaid.gov/tmsis/dataguide/v4"
# Every segment of the Eligible file, by its layout page (docs/architecture/tmsis.md).
SEGMENTS = {
    "ELG00001": "file-header-record-eligibility",
    "ELG00002": "primary-demographics-eligibility",
    "ELG00003": "variable-demographics-eligibility",
    "ELG00004": "eligible-contact-information",
    "ELG00005": "eligibility-determinants",
    "ELG00006": "health-home-spa-participation-information",
    "ELG00007": "health-home-spa-providers",
    "ELG00008": "health-home-chronic-conditions",
    "ELG00009": "lock-in-information",
    "ELG00010": "mfp-information",
    "ELG00011": "state-plan-option-participation",
    "ELG00012": "waiver-participation",
    "ELG00013": "ltss-participation",
    "ELG00014": "managed-care-participation",
    "ELG00015": "ethnicity-information",
    "ELG00016": "race-information",
    "ELG00017": "disability-information",
    "ELG00018": "1115a-demonstration-information",
    "ELG00020": "hcbs-chronic-conditions-non-health-home",
    "ELG00021": "enrollment-time-span-segment",
    "ELG00022": "elg-identifiers",
}
ALL_ROWS = (
    "t => window.jQuery && jQuery.fn.dataTable && jQuery.fn.dataTable.isDataTable(t)"
    " ? jQuery(t).DataTable().rows().data().toArray()"
    ".map(r => Array.isArray(r) ? r : Object.values(r)) : null"
)
# A list longer than this (the ZIP code list, about 43,000) is not kept; its element's format is
# checked where the value is written.
LONGEST_LIST = 2000
TABLES_LOADED = (
    "() => [...document.querySelectorAll('div.dataTables_info, .dt-info')]"
    ".some(e => /Showing|No entries|0 to 0/.test(e.textContent))"
)


def _layout(page: Page, slug: str) -> tuple[str, int, list[tuple[str, str, str]]]:
    """The segment's Data Guide version, its length, and its elements in order: (number, name,
    element page code)."""
    page.goto(f"{GUIDE}/file-segment-layouts/elg-eligible/{slug}/", wait_until="domcontentloaded")
    page.wait_for_function(TABLES_LOADED, timeout=60000)
    body = page.locator("body").inner_text()
    version = re.search(r"Version:?\s*([\d.]+)", body)
    # Not shown on the page, but in its markup.
    length = re.search(r"File Segment Length\D{0,80}?(\d+)", re.sub(r"<[^>]+>", " ", page.content()))
    elements = []
    for row in page.locator("table tbody tr").all():
        link = row.locator("a[href*='/data-elements/elg']").first
        if not link.count():
            continue
        code = re.search(r"(elg\d{6})", link.get_attribute("href") or "")
        # DE number, system DE number, name, definition, valid values
        cells = [c.strip() for c in row.locator("td").all_inner_texts()]
        if code and len(cells) >= 3 and re.fullmatch(r"ELG\d{3}", cells[0]):
            elements.append((cells[0], cells[2], code.group(1)))
    return (version.group(1) if version else ""), int(length.group(1)) if length else 0, elements


def _element(page: Page, code: str) -> dict[str, object]:
    url = f"{GUIDE}/data-elements/{code}/"
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_function(TABLES_LOADED, timeout=60000)
    for select in page.locator("select[name$='_length'], select.dt-input").all():
        if select.is_visible():  # the changelog's table has one too, hidden in a tab
            select.select_option("100")
    page.wait_for_timeout(500)
    info: dict[str, str] = {}
    for row in page.locator("table").first.locator("tr").all():
        cells = [c.strip() for c in row.locator("th,td").all_inner_texts()]
        if len(cells) >= 2:
            info[cells[0]] = cells[1]
    values = []
    entries = 0
    for table in page.locator("table").all():
        if "Valid Value Code" not in table.inner_text():
            continue
        # Every row, not only the page shown: through the page's own table.
        rows = table.evaluate(ALL_ROWS) or [
            row.locator("td").all_inner_texts() for row in table.locator("tbody tr").all()
        ]
        cells_of = [[re.sub(r"<[^>]+>", "", str(c)).strip() for c in r] for r in rows]
        entries = len(cells_of)
        if entries <= LONGEST_LIST:
            values = [
                {"code": c[1], "name": c[2], "start": c[4], "end": c[5]}
                for c in cells_of
                if len(c) >= 6
            ]
        break
    position = (info.get("FLF Start Position", ""), info.get("FLF Stop Position", ""))
    return {
        "url": url,
        "size": info.get("Size", ""),
        "start": int(position[0]) if position[0].isdigit() else None,
        "stop": int(position[1]) if position[1].isdigit() else None,
        "requirements": [r for r in info.get("Coding Requirements", "").splitlines() if r],
        "values": values,
        # A list too long to keep (ZIP codes): how many entries it has, its values left out.
        **({"value_list_entries": entries} if entries > LONGEST_LIST else {}),
    }


def main(out: Path, only: list[str]) -> None:
    """Read every segment, or only those named, keeping the rest of ``out`` as it is."""
    kept = json.loads(out.read_text()) if only else {"segments": {}}
    segments: dict[str, object] = {}
    versions = {v for v in kept.get("data_guide_version", "").split(", ") if v}
    with sync_playwright() as p:
        page = p.chromium.launch().new_page()
        page.set_default_timeout(60000)
        for record_id, slug in SEGMENTS.items():
            if only and record_id not in only:
                segments[record_id] = kept["segments"][record_id]
                continue
            version, length, elements = _layout(page, slug)
            versions.add(version)
            segments[record_id] = {
                "url": f"{GUIDE}/file-segment-layouts/elg-eligible/{slug}/",
                "length": length,
                "elements": [
                    {"number": number, "name": name, **_element(page, code)}
                    for number, name, code in elements
                ],
            }
            print(record_id, len(elements), "elements", file=sys.stderr, flush=True)
    layout = {
        "source": f"{GUIDE}/",
        "data_guide_version": ", ".join(sorted(v for v in versions if v)),
        "retrieved": datetime.now(UTC).date().isoformat(),
        "segments": segments,
    }
    out.write_text(json.dumps(layout, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
