"""python -m loadtest examples | copy | measure (docs/architecture/load-test.md)."""

import argparse
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from app.core.logging import configure_logging
from loadtest import copies, examples, measure, office


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m loadtest", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("examples", help="file and decide the example households")
    one.add_argument("--on", type=date.fromisoformat, default=date(2026, 12, 3))
    commands.add_parser("empty", help="empty the load test's database")
    two = commands.add_parser("copy", help="copy them: households FIRST up to LAST")
    two.add_argument("first", type=int)
    two.add_argument("last", type=int)
    two.add_argument("--audited", type=int, default=0, help="households below this bring events")
    two.add_argument("--processes", type=int, default=4)
    three = commands.add_parser("measure", help="ask for every page, then many workers at once")
    three.add_argument("--url", default="http://api:8000")
    three.add_argument("--only", action="append", default=[], help="pages whose name has this")
    three.add_argument("--skip", action="append", default=[], help="and not these")
    three.add_argument("--workers", type=int, nargs="*", default=[8, 32])
    three.add_argument("--seconds", type=float, default=20)
    three.add_argument("--copies", type=int, help="how many copies of the API there are, to note")
    three.add_argument("--crowds-only", action="store_true", help="not one page at a time")
    args = parser.parse_args(argv)
    configure_logging("ERROR", False)
    work = Path(os.environ.get("LOAD_WORK", "/load"))
    office.owner_dsn()  # refuses any database but its own, before anything else
    if args.command == "examples":
        for e in examples.make(work, office.signing_key(work), args.on):
            size = {t: len(r) for t, r in e["rows"].items()}
            print(
                f"{e['name']:<22} people {e['people']} applications {e['applications']} "
                f"rows {sum(r.count(chr(10)) for r in e['rows'].values()):>4} "
                f"KB {sum(size.values()) // 1024:>5} due {e['renewal_due']} "
                f"{','.join(e['outcomes'])}"
            )
    elif args.command == "empty":
        with office.connect() as db:
            examples.empty(db)
    elif args.command == "copy":
        copies.load(
            work, args.first, args.last, args.audited, args.processes, datetime.now(UTC).date()
        )
    elif args.command == "measure":
        measure.measure(
            work,
            args.url,
            args.only,
            args.skip,
            args.workers,
            args.seconds,
            args.copies,
            args.crowds_only,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
