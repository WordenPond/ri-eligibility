"""``python -m app.oracle [REPORT]``: compare the golden cases with PolicyEngine-US (#26).

Off unless ``POLICYENGINE_ORACLE`` is true, and refused in production by the settings. Writes
the report in Markdown to ``REPORT`` or prints it. Differences fail nothing: the exit status is
1 only when PolicyEngine could not be asked. See docs/architecture/policyengine-oracle.md.
"""

import sys
from pathlib import Path

from app.core.config import get_settings
from app.golden import load_cases
from app.oracle.policyengine import HttpCalculator, OracleError, compare, known_divergences

USAGE = "usage: python -m app.oracle [REPORT.md]"


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        print(USAGE, file=sys.stderr)
        return 2
    settings = get_settings()
    if not settings.policyengine_oracle:
        print("The PolicyEngine oracle is off (POLICYENGINE_ORACLE): nothing was compared.")
        return 0
    try:
        report = compare(
            load_cases(), HttpCalculator(settings.policyengine_url), known_divergences()
        )
    except OracleError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    text = report.markdown()
    if argv:
        Path(argv[0]).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
