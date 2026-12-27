"""Reads which county each Rhode Island ZIP code area lies in, for the T-MSIS Eligible file (#50).

    make tmsis-counties

Writes api/app/tmsis/zip_county.json from the Census Bureau's 2020 ZIP Code Tabulation Area to
county relationship file: for each ZIP code area with land in Rhode Island, every county it has
land in. ELIGIBLE-COUNTY-CODE is taken from it only for a ZIP in one county; one in several is
left out, never guessed. Only the Census Bureau's public file is read.
"""

import csv
import io
import json
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

SOURCE = (
    "https://www2.census.gov/geo/docs/maps-data/data/rel2020/zcta520/"
    "tab20_zcta520_county20_natl.txt"
)
STATE = "44"  # Rhode Island's ANSI code


def main(out: Path) -> None:
    with urllib.request.urlopen(SOURCE, timeout=120) as response:  # noqa: S310 (a fixed https URL)
        text = response.read().decode("utf-8-sig")
    counties: dict[str, set[str]] = {}
    for row in csv.DictReader(io.StringIO(text), delimiter="|"):
        zcta, county = row["GEOID_ZCTA5_20"], row["GEOID_COUNTY_20"]
        if zcta and int(row["AREALAND_PART"] or 0) > 0:
            counties.setdefault(zcta, set()).add(county)
    found = {z: sorted(c) for z, c in counties.items() if any(x[:2] == STATE for x in c)}
    out.write_text(
        json.dumps(
            {
                "source": SOURCE,
                "retrieved": datetime.now(UTC).date().isoformat(),
                "counties": dict(sorted(found.items())),
            },
            indent=1,
        )
        + "\n"
    )
    print(len(found), "ZIP code areas", file=sys.stderr)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
