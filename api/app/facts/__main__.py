"""``python -m app.facts sync`` registers fact types; ``list`` prints them."""

import sys

from sqlalchemy.orm import Session

from app.db.session import get_owner_engine
from app.facts import REGISTRY


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command == "list":
        for ft in REGISTRY.all():
            print(f"{ft.code} v{ft.version} [{ft.data_class.value}] {ft.description}")
        return 0
    if command == "sync":
        from app.services.facts import sync_registry

        with Session(get_owner_engine()) as session:
            result = sync_registry(session)
            session.commit()
        print(f"fact types: {len(result.added)} added, {result.unchanged} unchanged")
        for item in result.added:
            print(f"  + {item}")
        return 0
    print("usage: python -m app.facts {sync|list}", file=sys.stderr)
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
