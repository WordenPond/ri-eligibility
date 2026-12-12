"""``python -m app.golden``: run the golden cases (``run [paths]``) or print their JSON Schema.

``run`` imports every program rule module, evaluates each case against the repository's
parameter files and prints one line per case; it exits 1 if any case fails. No database.
"""

import json
import sys
from pathlib import Path

from app.golden import (
    GOLDEN_DIR,
    GoldenCase,
    GoldenError,
    load_cases,
    repository_parameters,
    run_all,
)
from app.rules import REGISTRY, load_rules


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command == "schema":
        print(json.dumps(GoldenCase.model_json_schema(), indent=2))
        return 0
    if command != "run":
        print("usage: python -m app.golden {run [paths...]|schema}", file=sys.stderr)
        return 2
    load_rules()
    try:
        cases = load_cases(GOLDEN_DIR, [Path(p) for p in argv[1:]])
    except GoldenError as exc:
        print(f"golden case files are invalid:\n{exc}", file=sys.stderr)
        return 1
    results = run_all(cases, repository_parameters(), REGISTRY)
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        drafts = (
            f" (draft parameters: {', '.join(result.drafts_used)})" if result.drafts_used else ""
        )
        draft_case = " [llm-draft case]" if result.case.provenance.value == "llm-draft" else ""
        print(f"{status} {result.case.id}{draft_case}{drafts}")
        for mismatch in result.mismatches:
            print(f"  - {mismatch}")
    failed = sum(not r.passed for r in results)
    print(f"golden: {len(results) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
