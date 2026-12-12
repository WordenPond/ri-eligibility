"""``python -m app.params``: ``check`` the files, ``list`` them, or ``load`` them into Postgres.

``check`` needs no database and is what CI runs. ``load`` runs as the schema owner at deploy
time, like ``python -m app.facts sync``, recording the release commit (``RELEASE_REF``).
"""

import sys
from pathlib import Path

from app.params import PARAMS_DIR, ParameterError, ParameterSet, load_tree


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    root = Path(argv[1]) if len(argv) > 1 else PARAMS_DIR
    if command not in {"check", "list", "load"}:
        print("usage: python -m app.params {check|list|load} [params-dir]", file=sys.stderr)
        return 2
    try:
        files = load_tree(root)
    except ParameterError as exc:
        print(f"parameter files are invalid:\n{exc}", file=sys.stderr)
        return 1
    params = ParameterSet.from_files(files, allow_drafts=True)
    if command == "check":
        drafts = sum(1 for v in params.values() if v.provenance.value == "llm-draft")
        print(
            f"parameters: {len(files)} files, {len(params.values())} values valid "
            f"({drafts} unreviewed llm-draft); snapshot {params.snapshot_hash()[:12]}"
        )
        return 0
    if command == "list":
        for v in params.values():
            end = v.end.isoformat() if v.end else "open"
            print(
                f"{v.parameter_id} [{v.start.isoformat()}, {end}) {v.provenance.value}: "
                f"{v.citation.source}"
            )
        return 0
    from sqlalchemy.orm import Session

    from app.core.config import get_settings
    from app.db.session import get_owner_engine
    from app.services.parameters import load_parameters

    with Session(get_owner_engine()) as session:
        result = load_parameters(session, params.values(), get_settings().release_ref)
        session.commit()
    print(
        f"parameters: {result.added} added, {result.retired} retired, "
        f"{result.unchanged} unchanged; snapshot {result.snapshot_hash[:12]}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
